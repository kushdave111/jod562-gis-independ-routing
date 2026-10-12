import logging
import os
from functools import lru_cache
from typing import Any, Literal

import jwt
from jwt import PyJWKClient, PyJWKClientError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from jod562_gis_backend.auth.principal import UserContext
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import InvalidTokenError, TokenRevokedError

logger = logging.getLogger(__name__)

TokenType = Literal["user", "org"]
GISTokenClaims = UserContext


@lru_cache(maxsize=8)
def _get_jwks_client_for_url(
    url: str, max_cached_keys: int, lifespan: int
) -> PyJWKClient:
    return PyJWKClient(
        url,
        cache_keys=True,
        max_cached_keys=max_cached_keys,
        lifespan=lifespan,
    )


def get_jwks_client() -> PyJWKClient | None:
    """Return a cached PyJWKClient instance for dynamic JWKS key discovery if configured."""
    if settings.AUTH_JWKS_URL:
        return _get_jwks_client_for_url(
            settings.AUTH_JWKS_URL,
            settings.AUTH_JWKS_MAX_CACHED_KEYS,
            settings.AUTH_JWKS_CACHE_TTL_SECONDS,
        )
    return None


def _format_pem_key(raw_key: str) -> str:
    """Format a PEM key string handling escaped newlines or file paths."""
    if os.path.exists(raw_key):
        with open(raw_key, encoding="utf-8") as f:
            return f.read().strip()
    if "\\n" in raw_key:
        return raw_key.replace("\\n", "\n").strip()
    return raw_key.strip()


def get_public_key_for_kid(kid: str | None) -> str:
    """Resolve the appropriate RS256 public key for verification using kid or fallback.

    Supports zero-downtime key rotation via AUTH_PUBLIC_KEYS mapping.
    """
    if kid:
        if kid in settings.AUTH_PUBLIC_KEYS:
            return _format_pem_key(settings.AUTH_PUBLIC_KEYS[kid])
        if settings.AUTH_PUBLIC_KEYS or not settings.AUTH_PUBLIC_KEY:
            raise InvalidTokenError(
                f"No public key configured for key ID (kid): '{kid}'"
            )

    if settings.AUTH_PUBLIC_KEY:
        return _format_pem_key(settings.AUTH_PUBLIC_KEY)

    if settings.AUTH_PUBLIC_KEYS:
        return _format_pem_key(next(iter(settings.AUTH_PUBLIC_KEYS.values())))

    raise InvalidTokenError(
        "Authentication failed: No public key configured on GIS Platform"
    )


def decode_jwt_token(token: str) -> dict[str, Any]:
    """Decode and cryptographically verify an RS256 JWT token using JWKS or static public key."""
    if not token or not token.strip():
        raise InvalidTokenError("Authentication token is empty")

    cleaned_token = token.strip()
    if cleaned_token.lower().startswith("bearer "):
        cleaned_token = cleaned_token[7:].strip()

    # 1. Inspect unverified header for algorithm and kid
    try:
        unverified_header = jwt.get_unverified_header(cleaned_token)
    except jwt.PyJWTError as e:
        raise InvalidTokenError(f"Malformed authentication token header: {e}") from e

    alg = unverified_header.get("alg")
    if alg != settings.JWT_ALGORITHM:
        raise InvalidTokenError(
            f"Invalid token algorithm: expected '{settings.JWT_ALGORITHM}', got '{alg}'"
        )

    kid = unverified_header.get("kid")

    # 2. Cryptographic signature and claim verification parameters
    verify_aud = bool(settings.JWT_AUDIENCE)
    verify_iss = bool(settings.JWT_ISSUER)
    decode_kwargs: dict[str, Any] = {
        "algorithms": [settings.JWT_ALGORITHM],
        "options": {
            "verify_exp": True,
            "verify_signature": True,
            "verify_aud": verify_aud,
            "verify_iss": verify_iss,
        },
    }
    if settings.JWT_AUDIENCE:
        decode_kwargs["audience"] = settings.JWT_AUDIENCE
    if settings.JWT_ISSUER:
        decode_kwargs["issuer"] = settings.JWT_ISSUER

    claims: dict[str, Any] | None = None

    # Step 2a: Attempt verification with JWKS URL discovery if configured
    jwks_client = get_jwks_client()
    if jwks_client:
        try:
            signing_key = jwks_client.get_signing_key_from_jwt(cleaned_token)
            claims = jwt.decode(cleaned_token, signing_key.key, **decode_kwargs)
        except jwt.ExpiredSignatureError as e:
            raise InvalidTokenError("Authentication token has expired") from e
        except (PyJWKClientError, jwt.PyJWTError) as e:
            logger.debug(
                "JWKS validation did not resolve key: %s. Falling back to static keys if configured.",
                e,
            )

    # Step 2b: Fall back to static public keys / key rotation mapping
    if claims is None:
        public_key = get_public_key_for_kid(kid)
        try:
            claims = jwt.decode(cleaned_token, public_key, **decode_kwargs)
        except jwt.ExpiredSignatureError as e:
            raise InvalidTokenError("Authentication token has expired") from e
        except jwt.PyJWTError as e:
            raise InvalidTokenError(
                f"Invalid authentication token signature: {e}"
            ) from e

    if kid:
        claims["_kid"] = kid
    return claims


def verify_gis_token(token: str) -> UserContext:
    """Verify an RS256 JWT statelessly with zero database or proxy round-trips."""
    claims = decode_jwt_token(token)
    kid = claims.pop("_kid", None)

    # Validate required custom claims
    token_type = claims.get("token_type")
    if token_type not in ("user", "org"):
        raise InvalidTokenError(
            "Token is missing or has invalid 'token_type' claim (must be 'user' or 'org')"
        )

    user_id = claims.get("user_id") or claims.get("sub")
    if not user_id:
        raise InvalidTokenError(
            "Token is missing required user identifier ('user_id' or 'sub')"
        )

    org_id = claims.get("org_id")
    role = claims.get("role")

    if token_type == "org":
        if not org_id:
            raise InvalidTokenError(
                "Organization token ('org') is missing required 'org_id' claim"
            )
        if not role:
            raise InvalidTokenError(
                "Organization token ('org') is missing required 'role' claim"
            )

    return UserContext(
        token_type=token_type,
        user_id=str(user_id),
        org_id=str(org_id) if org_id else None,
        role=str(role) if role else ("consumer" if token_type == "user" else None),
        email=claims.get("email"),
        tenant_id=claims.get("tenant_id") or (str(org_id) if org_id else None),
        jti=claims.get("jti"),
        issued_at=claims.get("iat"),
        expires_at=claims.get("exp"),
        kid=kid,
    )


async def verify_revocation(redis: Redis, claims: dict[str, Any]) -> None:
    """Check Redis to ensure neither the specific token (jti) nor user has been revoked."""
    jti = claims.get("jti")
    user_id = claims.get("sub") or claims.get("user_id")
    iat = claims.get("iat")

    try:
        # Check specific token revocation (single session logout)
        if jti:
            is_revoked_jti = await redis.exists(f"revoked:jti:{jti}")
            if is_revoked_jti:
                raise TokenRevokedError("This session has been revoked.")

        # Check account-wide user revocation (user logout/ban timestamp)
        if user_id:
            user_revoked_ts = await redis.get(f"revoked:user:{user_id}")
            if user_revoked_ts is not None:
                revocation_epoch = int(user_revoked_ts)
                token_issued_at = int(iat) if iat else 0
                if token_issued_at <= revocation_epoch:
                    raise TokenRevokedError(
                        "All active sessions for this account have been revoked."
                    )
    except RedisError as e:
        logger.warning("Redis error during token revocation check: %s", e)


async def verify_user_token(redis: Redis, token: str) -> UserContext:
    """Decodes JWT, verifies signature, checks Redis revocation, and builds UserContext."""
    claims = decode_jwt_token(token)
    await verify_revocation(redis, claims)

    user_id = claims.get("sub") or claims.get("user_id")
    if not user_id:
        raise InvalidTokenError("Token is missing subject claim ('sub')")

    return UserContext(
        user_id=str(user_id),
        email=claims.get("email"),
        role=claims.get("role") or claims.get("user_type", "consumer"),
        org_id=claims.get("org_id"),
        tenant_id=claims.get("tenant_id"),
        jti=claims.get("jti"),
        issued_at=claims.get("iat"),
        expires_at=claims.get("exp"),
    )


__all__ = [
    "GISTokenClaims",
    "TokenType",
    "decode_jwt_token",
    "get_jwks_client",
    "get_public_key_for_kid",
    "verify_gis_token",
    "verify_revocation",
    "verify_user_token",
]
