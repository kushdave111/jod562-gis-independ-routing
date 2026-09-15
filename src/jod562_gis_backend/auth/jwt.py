import logging
import os
from functools import lru_cache
from typing import Any

import jwt
from jwt import PyJWKClient, PyJWKClientError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from jod562_gis_backend.auth.principal import UserContext
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import InvalidTokenError, TokenRevokedError

logger = logging.getLogger(__name__)


@lru_cache
def get_jwks_client() -> PyJWKClient | None:
    if settings.AUTH_JWKS_URL:
        return PyJWKClient(
            settings.AUTH_JWKS_URL,
            cache_keys=True,
            max_cached_keys=16,
            lifespan=3600,
        )
    return None


@lru_cache
def get_static_public_key() -> str | None:
    raw_key = settings.AUTH_PUBLIC_KEY
    if not raw_key:
        return None

    # Check if the setting is a file path pointing to a PEM file
    if os.path.exists(raw_key):
        with open(raw_key, encoding="utf-8") as f:
            return f.read()

    # Format PEM if newlines were escaped
    if "\\n" in raw_key:
        return raw_key.replace("\\n", "\n")

    return raw_key


def decode_jwt_token(token: str) -> dict[str, Any]:
    """Decode and cryptographically verify an RS256 JWT token using JWKS or static public key."""
    decode_kwargs: dict[str, Any] = {
        "algorithms": [settings.JWT_ALGORITHM],
        "options": {"verify_exp": True, "verify_signature": True},
    }
    if settings.JWT_AUDIENCE:
        decode_kwargs["audience"] = settings.JWT_AUDIENCE
    if settings.JWT_ISSUER:
        decode_kwargs["issuer"] = settings.JWT_ISSUER

    # 1. Attempt verification with JWKS if configured
    jwks_client = get_jwks_client()
    if jwks_client:
        try:
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            return jwt.decode(token, signing_key.key, **decode_kwargs)
        except (PyJWKClientError, jwt.PyJWTError) as e:
            logger.debug("JWKS validation failed or key not found: %s", e)
            # If static public key exists, fallback to it
            static_key = get_static_public_key()
            if not static_key:
                if isinstance(e, jwt.ExpiredSignatureError):
                    raise InvalidTokenError("Authentication token has expired") from e
                raise InvalidTokenError(f"Invalid authentication token: {e}") from e

    # 2. Fall back to static public key if configured
    static_key = get_static_public_key()
    if static_key:
        try:
            return jwt.decode(token, static_key, **decode_kwargs)
        except jwt.ExpiredSignatureError as e:
            raise InvalidTokenError("Authentication token has expired") from e
        except jwt.PyJWTError as e:
            raise InvalidTokenError(f"Invalid authentication token: {e}") from e

    raise InvalidTokenError(
        "Authentication verification failed: No public key or JWKS configured"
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
