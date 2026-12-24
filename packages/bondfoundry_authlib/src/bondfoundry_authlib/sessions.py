"""Signed-cookie sessions for the browser flow.

We don't run a database-backed session store. Sessions live in a single
encrypted cookie signed with ``itsdangerous`` — fast, stateless, and
revocation is "rotate the secret to log everyone out."

Schema:

    cookie name:   bondfoundry_session
    cookie value:  itsdangerous-signed JSON of {actor_id, display_name,
                   issued_at, expires_at, raw_claims, tenant_id}
    max age:       configurable, default 8 hours

The cookie is HttpOnly + Secure (in prod) + SameSite=Lax.
"""

from __future__ import annotations

import logging
from dataclasses import asdict

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from bondfoundry_authlib.oidc import OIDCSession
from bondfoundry_authlib.secret_files import read_secret

logger = logging.getLogger("bondfoundry_authlib.sessions")

SESSION_COOKIE_NAME = "bondfoundry_session"
DEFAULT_MAX_AGE_SECONDS = 8 * 60 * 60  # 8 hours; a workday


def _serializer() -> URLSafeTimedSerializer:
    """Lazy-load the serializer using ``BONDFOUNDRY_SESSION_SECRET``.

    The secret can also come from the file ``BONDFOUNDRY_SESSION_SECRET_FILE``
    names (see :mod:`bondfoundry_authlib.secret_files`).

    Rotate the secret to invalidate every active session (deploy a new
    value + restart). Generate one with::

        python -c "import secrets; print(secrets.token_hex(32))"
    """
    secret = read_secret("BONDFOUNDRY_SESSION_SECRET")
    if not secret:
        raise RuntimeError(
            "BONDFOUNDRY_SESSION_SECRET not set. Generate one with "
            "`python -c 'import secrets; print(secrets.token_hex(32))'` "
            "and add it to your .env, or put it in a file and set "
            "BONDFOUNDRY_SESSION_SECRET_FILE. Rotate to log everyone out."
        )
    return URLSafeTimedSerializer(secret, salt="bondfoundry-session")


def encode_session(session: OIDCSession) -> str:
    """Serialize + sign a session for the cookie value."""
    payload = asdict(session)
    return _serializer().dumps(payload)


def decode_session(token: str, max_age: int = DEFAULT_MAX_AGE_SECONDS) -> OIDCSession:
    """Verify + decode a cookie value. Raises HTTPException(401) on failure."""
    try:
        data = _serializer().loads(token, max_age=max_age)
    except SignatureExpired as exc:
        raise HTTPException(status_code=401, detail="session expired") from exc
    except BadSignature as exc:
        raise HTTPException(status_code=401, detail="invalid session signature") from exc
    return OIDCSession(**data)


def set_session_cookie(
    response: Response,
    session: OIDCSession,
    *,
    secure: bool = True,
    max_age: int = DEFAULT_MAX_AGE_SECONDS,
) -> None:
    """Stamp the session cookie onto an HTTP response."""
    response.set_cookie(
        SESSION_COOKIE_NAME,
        encode_session(session),
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Wipe the session cookie. Called by /auth/logout."""
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")


def get_session_from_request(request: Request) -> OIDCSession | None:
    """Read + decode the session cookie. Returns None if missing or invalid."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    try:
        return decode_session(token)
    except HTTPException:
        return None


__all__ = [
    "DEFAULT_MAX_AGE_SECONDS",
    "SESSION_COOKIE_NAME",
    "clear_session_cookie",
    "decode_session",
    "encode_session",
    "get_session_from_request",
    "set_session_cookie",
]
