"""BondFoundry auth library — shared between engine and agent services."""

from bondfoundry_authlib.backend import (
    AuthBackend,
    AuthError,
    AuthResult,
    HeaderTrustBackend,
    get_auth_backend,
    register_auth_backend,
)
from bondfoundry_authlib.environment import Environment, environment
from bondfoundry_authlib.middleware import install_auth_middleware
from bondfoundry_authlib.oidc import (
    OIDCBackend,
    OIDCConfig,
    OIDCSession,
    build_oidc_backend,
    load_oidc_config,
)
from bondfoundry_authlib.routes import install_auth_routes
from bondfoundry_authlib.sessions import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    decode_session,
    encode_session,
    get_session_from_request,
    set_session_cookie,
)

__all__ = [
    "SESSION_COOKIE_NAME",
    "AuthBackend",
    "AuthError",
    "AuthResult",
    "Environment",
    "HeaderTrustBackend",
    "OIDCBackend",
    "OIDCConfig",
    "OIDCSession",
    "build_oidc_backend",
    "clear_session_cookie",
    "decode_session",
    "encode_session",
    "environment",
    "get_auth_backend",
    "get_session_from_request",
    "install_auth_middleware",
    "install_auth_routes",
    "load_oidc_config",
    "register_auth_backend",
    "set_session_cookie",
]
