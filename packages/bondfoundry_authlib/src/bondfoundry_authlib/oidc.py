"""OIDC backend — validates IdP tokens, maps to a BondFoundry actor_id.

The browser flow (``/auth/login`` → IdP → ``/auth/callback``) is handled
in :mod:`bondfoundry_authlib.routes`. This module owns the *validation*
half: given an ID token or session payload, return an :class:`AuthResult`
with the actor_id.

Claim-to-actor-id mapping:

- Default: ``human:oidc:{sub}`` — uses the IdP's stable user identifier.
- Configurable via ``BONDFOUNDRY_OIDC_ACTOR_CLAIM`` (e.g. ``email``,
  ``preferred_username``, ``upn`` for Entra ID).
- The ``human:`` prefix is preserved so the SoD model continues to work.

Claim-to-tenant mapping:

- ``BONDFOUNDRY_OIDC_TENANT_CLAIM`` names the claim that carries the
  user's tenant id (for example ``tenant``, or a custom claim such as
  ``bondfoundry_tenant``). Unset by default: no tenant is taken from the
  token, and the engine falls back to the actor's existing row or
  ``BONDFOUNDRY_HUMAN_DEFAULT_TENANT``.
- The value is only read from a token whose signature, issuer, audience
  and expiry have been verified, so the client cannot choose it.

Tested IdPs:

- Microsoft Entra ID — issuer ``https://login.microsoftonline.com/{tenant}/v2.0``
- Okta — issuer ``https://{org}.okta.com/oauth2/default``
- Auth0 — issuer ``https://{tenant}.auth0.com/``
- Google Workspace — issuer ``https://accounts.google.com``
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any

from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.jose import JsonWebKey
from authlib.jose.errors import JoseError

from bondfoundry_authlib.backend import (
    AuthError,
    AuthResult,
    register_auth_backend,
)
from bondfoundry_authlib.jwks import JWKSCache, validate_with_rotation
from bondfoundry_authlib.secret_files import read_secret

logger = logging.getLogger("bondfoundry_authlib.oidc")


@dataclass(frozen=True)
class OIDCConfig:
    """Runtime configuration for the OIDC backend."""

    issuer: str
    client_id: str
    # Kept out of repr so logging the config never prints the secret.
    client_secret: str = field(repr=False)
    redirect_uri: str
    scopes: list[str] = field(default_factory=lambda: ["openid", "profile", "email"])
    actor_claim: str = "sub"
    tenant_claim: str | None = None

    @property
    def authorize_endpoint(self) -> str:
        return f"{self.issuer.rstrip('/')}/authorize"

    @property
    def token_endpoint(self) -> str:
        return f"{self.issuer.rstrip('/')}/oauth/token"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer.rstrip('/')}/.well-known/jwks.json"


@dataclass(frozen=True)
class OIDCSession:
    """Session payload stored in the signed cookie."""

    actor_id: str
    display_name: str
    issued_at: float
    expires_at: float
    raw_claims: dict[str, Any]
    # Tenant from the verified tenant claim at sign-in; None when no
    # tenant claim is configured. Defaulted so older cookies still decode.
    tenant_id: str | None = None


def load_oidc_config() -> OIDCConfig:
    """Load OIDC config from env. Raises if anything required is missing."""
    issuer = os.environ.get("BONDFOUNDRY_OIDC_ISSUER", "")
    client_id = os.environ.get("BONDFOUNDRY_OIDC_CLIENT_ID", "")
    client_secret = read_secret("BONDFOUNDRY_OIDC_CLIENT_SECRET")
    redirect_uri = os.environ.get("BONDFOUNDRY_OIDC_REDIRECT_URI", "")
    missing = [
        name
        for name, value in [
            ("BONDFOUNDRY_OIDC_ISSUER", issuer),
            ("BONDFOUNDRY_OIDC_CLIENT_ID", client_id),
            ("BONDFOUNDRY_OIDC_REDIRECT_URI", redirect_uri),
        ]
        if not value
    ]
    if missing:
        raise AuthError(
            "OIDC backend is enabled but required env vars are missing: "
            + ", ".join(missing)
            + ". See documentation/integrations/sso-entra-id.md (or sso-okta.md, "
            "sso-google-workspace.md) for the per-IdP wiring guide."
        )
    scopes_raw = os.environ.get("BONDFOUNDRY_OIDC_SCOPES", "openid profile email")
    actor_claim = os.environ.get("BONDFOUNDRY_OIDC_ACTOR_CLAIM", "sub")
    tenant_claim = os.environ.get("BONDFOUNDRY_OIDC_TENANT_CLAIM", "").strip() or None
    return OIDCConfig(
        issuer=issuer,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scopes=scopes_raw.split(),
        actor_claim=actor_claim,
        tenant_claim=tenant_claim,
    )


class OIDCBackend:
    """Validate IdP-issued tokens; map claims to ``actor_id``."""

    name = "oidc"

    def __init__(self, config: OIDCConfig):
        self.config = config
        self._jwks_cache = JWKSCache(jwks_url=config.jwks_url)

    def resolve(self, request_headers: dict[str, str]) -> AuthResult:
        """Resolve from a Bearer token (server-to-server / API clients)."""
        normalized = {k.lower(): v for k, v in request_headers.items()}
        auth = normalized.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            raise AuthError(
                "missing Authorization: Bearer header — browser users should "
                "instead hit /auth/login to start an OIDC session."
            )
        token = auth.split(" ", 1)[1].strip()
        claims = self.validate_token(token)
        return self.claims_to_result(claims)

    def claims_to_actor_id(self, claims: dict[str, Any]) -> str:
        """Map IdP claims to ``human:oidc:<value>``."""
        claim = self.config.actor_claim
        value = claims.get(claim)
        if not value:
            raise AuthError(
                f"OIDC token does not contain claim {claim!r}; cannot derive "
                "actor_id. Set BONDFOUNDRY_OIDC_ACTOR_CLAIM to a claim the "
                "IdP actually issues."
            )
        return f"human:oidc:{value}"

    def claims_to_tenant_id(self, claims: dict[str, Any]) -> str | None:
        """Return the tenant named by the configured tenant claim, if any.

        Returns None when ``BONDFOUNDRY_OIDC_TENANT_CLAIM`` is unset. When it
        is set, the claim must be present and hold one non-empty string;
        anything else is refused rather than guessed at.
        """
        claim = self.config.tenant_claim
        if not claim:
            return None
        value = claims.get(claim)
        if not isinstance(value, str) or not value.strip():
            raise AuthError(
                f"OIDC token does not carry a single tenant id in claim {claim!r}. "
                "Configure the IdP to issue it, or unset BONDFOUNDRY_OIDC_TENANT_CLAIM."
            )
        return value.strip()

    def validate_token(self, token: str) -> dict[str, Any]:
        try:
            return validate_with_rotation(
                token,
                cache=self._jwks_cache,
                issuer=self.config.issuer,
                audience=self.config.client_id,
            )
        except JoseError as exc:
            raise AuthError(f"OIDC token validation failed: {exc}") from exc

    def claims_to_result(self, claims: dict[str, Any]) -> AuthResult:
        actor_id = self.claims_to_actor_id(claims)
        display = (
            claims.get("name")
            or claims.get("email")
            or claims.get("preferred_username")
            or claims.get("upn")
            or actor_id
        )
        return AuthResult(
            actor_id=actor_id,
            display_name=display,
            claims=claims,
            tenant_id=self.claims_to_tenant_id(claims),
        )

    def _get_jwks(self) -> JsonWebKey:
        # Retained for backwards compatibility with callers that haven't
        # migrated to validate_with_rotation yet. Tests + the OIDC routes
        # go through validate_token() which uses the cache.
        return self._jwks_cache.get()


def build_oidc_backend(config: OIDCConfig | None = None) -> OIDCBackend:
    """Build + register the OIDC backend. Idempotent."""
    cfg = config or load_oidc_config()
    backend = OIDCBackend(cfg)
    register_auth_backend("oidc", backend)
    return backend


def oauth_client(config: OIDCConfig) -> AsyncOAuth2Client:
    """Return an authlib OAuth2 client wired with the OIDC config."""
    return AsyncOAuth2Client(
        client_id=config.client_id,
        client_secret=config.client_secret,
        scope=" ".join(config.scopes),
        redirect_uri=config.redirect_uri,
    )


__all__ = [
    "OIDCBackend",
    "OIDCConfig",
    "OIDCSession",
    "build_oidc_backend",
    "load_oidc_config",
    "oauth_client",
]
