"""Who is calling (G2): access tokens with a key ring, sessions, Google sign-in, API keys."""

from app.gateway.identity.api_keys import ApiKeyFacts, NewKey, generate_key, hash_key, prefix_of
from app.gateway.identity.authenticate import (
    AccountSuspended,
    Authenticator,
    InsufficientScope,
    SessionEnded,
    authenticate,
    authenticator_of,
    credentials_of,
    require,
)
from app.gateway.identity.google import (
    GoogleIdentity,
    GoogleKeys,
    GoogleTokenInvalid,
    GoogleVerifier,
)
from app.gateway.identity.principal import Principal
from app.gateway.identity.sessions import ip_prefix, user_agent_summary
from app.gateway.identity.tokens import (
    Claims,
    KeyRing,
    SigningKey,
    TokenExpired,
    TokenInvalid,
    parse_keys,
)

__all__ = [
    "AccountSuspended",
    "ApiKeyFacts",
    "Authenticator",
    "Claims",
    "GoogleIdentity",
    "GoogleKeys",
    "GoogleTokenInvalid",
    "GoogleVerifier",
    "InsufficientScope",
    "KeyRing",
    "NewKey",
    "Principal",
    "SessionEnded",
    "SigningKey",
    "TokenExpired",
    "TokenInvalid",
    "authenticate",
    "authenticator_of",
    "credentials_of",
    "generate_key",
    "hash_key",
    "ip_prefix",
    "parse_keys",
    "prefix_of",
    "require",
    "user_agent_summary",
]
