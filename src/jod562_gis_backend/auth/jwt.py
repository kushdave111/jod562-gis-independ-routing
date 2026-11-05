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

TokenType = Literal["user", "org", "sdk", "driver_app"]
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
        headers={
            "ngrok-skip-browser-warning": "true",
            "User-Agent": "JOD562-GIS-Backend/1.0",
        },
        cooldown_duration=1,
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
        "leeway": settings.JWT_LEEWAY_SECONDS,
        "options": {
            "verify_exp": True,
            "verify_signature": True,
            "verify_aud": verify_aud,
            "verify_iss": verify_iss,
            "verify_iat": False,
            "verify_nbf": False,
        },
    }
    if settings.JWT_AUDIENCE:
        decode_kwargs["audience"] = (
            [settings.JWT_AUDIENCE, "jod-gis"]
            if settings.JWT_AUDIENCE != "jod-gis"
            else "jod-gis"
        )
    if settings.JWT_ISSUER:
        decode_kwargs["options"]["verify_iss"] = False

    claims: dict[str, Any] | None = None

    # Step 2a: Attempt verification with JWKS URL discovery if configured
    jwks_client = get_jwks_client()
    if jwks_client:
        try:
            signing_key = jwks_client.get_signing_key_from_jwt(cleaned_token)
        except (PyJWKClientError, jwt.PyJWTError) as e:
            logger.warning(
                "JWKS validation did not resolve key for token (kid: '%s'): %s. Falling back to static keys if configured.",
                kid,
                e,
            )
            signing_key = None

        if signing_key is not None:
            try:
                claims = jwt.decode(cleaned_token, signing_key.key, **decode_kwargs)
            except jwt.ExpiredSignatureError as e:
                raise InvalidTokenError("Authentication token has expired") from e
            except jwt.ImmatureSignatureError as e:
                raise InvalidTokenError(
                    f"Authentication token is not yet valid: {e}"
                ) from e
            except jwt.PyJWTError as e:
                logger.warning(
                    "JWT signature verification failed with discovered JWKS key: %s. Attempting static key fallback.",
                    e,
                )

    # Step 2b: Fall back to static public keys / key rotation mapping
    if claims is None:
        public_key = get_public_key_for_kid(kid)
        try:
            claims = jwt.decode(cleaned_token, public_key, **decode_kwargs)
        except jwt.ExpiredSignatureError as e:
            raise InvalidTokenError("Authentication token has expired") from e
        except jwt.ImmatureSignatureError as e:
            raise InvalidTokenError(
                f"Authentication token is not yet valid: {e}"
            ) from e
        except jwt.PyJWTError as e:
            raise InvalidTokenError(
                f"Invalid authentication token signature: {e}"
            ) from e

    if kid:
        claims["_kid"] = kid
    return claims


def _validate_driver_sdk_token(
    claims: dict[str, Any], kid: str | None = None
) -> UserContext:
    """Validate a first-party JOD driver SDK token.

    Rules:
    - aud: jod-gis
    - iss: jod-app-backend
    - token_type: sdk
    - role: driver
    - lifetime: max 1 hour (exp - iat <= 3600)
    - required claims: org_id, gis_driver_id
    """
    # 1. aud=jod-gis
    aud = claims.get("aud")
    if aud != "jod-gis":
        raise InvalidTokenError(
            f"Driver token has invalid audience: expected 'jod-gis', got '{aud}'"
        )

    # 2. iss=jod-app-backend
    iss = claims.get("iss")
    if iss != "jod-app-backend":
        raise InvalidTokenError(
            f"Driver token has invalid issuer: expected 'jod-app-backend', got '{iss}'"
        )

    # 3. token_type in ("sdk", "driver_app")
    token_type = claims.get("token_type")
    if token_type not in ("sdk", "driver_app"):
        raise InvalidTokenError(
            f"Driver token has invalid token_type: expected 'sdk' or 'driver_app', got '{token_type}'"
        )

    # 4. role=driver
    role = claims.get("role")
    if role != "driver":
        raise InvalidTokenError(
            f"Driver token has invalid role: expected 'driver', got '{role}'"
        )

    # 5. max 1 hour lifetime: exp - iat <= 3600
    iat = claims.get("iat")
    exp = claims.get("exp")
    if iat is None or exp is None:
        raise InvalidTokenError(
            "Driver token is missing required 'iat' or 'exp' claims"
        )
    try:
        duration = int(exp) - int(iat)
    except ValueError, TypeError:
        raise InvalidTokenError(
            "Driver token contains non-integer 'iat' or 'exp' claims"
        )
    if duration > 3600:
        raise InvalidTokenError(
            f"Driver token lifetime exceeds maximum allowed 1 hour ({duration}s > 3600s)"
        )
    if duration <= 0:
        raise InvalidTokenError(
            "Driver token expiration is not strictly greater than issued timestamp"
        )

    # 6. Required claims: org_id, gis_driver_id
    org_id = claims.get("org_id")
    if not org_id:
        raise InvalidTokenError("Driver token is missing required 'org_id' claim")

    gis_driver_id = claims.get("gis_driver_id")
    if not gis_driver_id:
        raise InvalidTokenError(
            "Driver token is missing required 'gis_driver_id' claim"
        )

    user_id = str(claims.get("sub") or claims.get("user_id") or gis_driver_id)
    key_id = str(claims.get("key_id")) if claims.get("key_id") else None

    return UserContext(
        token_type=token_type or "sdk",
        user_id=user_id,
        org_id=str(org_id),
        role="driver",
        gis_driver_id=str(gis_driver_id),
        key_id=key_id,
        email=claims.get("email"),
        tenant_id=claims.get("tenant_id") or str(org_id),
        jti=claims.get("jti"),
        issued_at=claims.get("iat"),
        expires_at=claims.get("exp"),
        kid=kid,
    )


def verify_gis_token(token: str) -> UserContext:
    """Verify an RS256 JWT statelessly with zero database or proxy round-trips."""
    claims = decode_jwt_token(token)
    kid = claims.pop("_kid", None)

    token_type = claims.get("token_type") or claims.get("tokenType")
    # Check if this is a driver SDK or driver app token
    if token_type in ("sdk", "driver_app") or (
        token_type is None
        and claims.get("role") == "driver"
        and claims.get("aud") == "jod-gis"
    ):
        return _validate_driver_sdk_token(claims, kid=kid)

    # Validate required custom claims
    if token_type not in ("user", "org"):
        raise InvalidTokenError(
            "Token is missing or has invalid 'token_type' claim (must be 'user', 'org', or 'sdk')"
        )

    user_id = claims.get("user_id") or claims.get("sub") or claims.get("userId")
    if not user_id:
        raise InvalidTokenError(
            "Token is missing required user identifier ('user_id' or 'sub')"
        )

    org_id = claims.get("org_id") or claims.get("orgId")
    gis_driver_id = claims.get("gis_driver_id") or claims.get("gisDriverId")
    key_id = claims.get("key_id") or claims.get("keyId")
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
        gis_driver_id=str(gis_driver_id) if gis_driver_id else None,
        key_id=str(key_id) if key_id else None,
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
    kid = claims.pop("_kid", None)

    token_type = claims.get("token_type") or claims.get("tokenType")
    # Check if this is a driver SDK or driver app token
    if token_type in ("sdk", "driver_app") or (
        claims.get("role") == "driver"
        and claims.get("aud") == "jod-gis"
        and token_type != "user"
    ):
        return _validate_driver_sdk_token(claims, kid=kid)

    user_id = claims.get("sub") or claims.get("user_id") or claims.get("userId")
    if not user_id:
        raise InvalidTokenError("Token is missing subject claim ('sub')")

    org_id = claims.get("org_id") or claims.get("orgId")
    gis_driver_id = claims.get("gis_driver_id") or claims.get("gisDriverId")
    key_id = claims.get("key_id") or claims.get("keyId")

    return UserContext(
        token_type=token_type or "user",
        user_id=str(user_id),
        email=claims.get("email"),
        role=claims.get("role") or claims.get("user_type", "consumer"),
        org_id=str(org_id) if org_id else None,
        tenant_id=(
            str(claims.get("tenant_id") or claims.get("tenantId") or org_id)
            if (claims.get("tenant_id") or claims.get("tenantId") or org_id)
            else None
        ),
        gis_driver_id=str(gis_driver_id) if gis_driver_id else None,
        key_id=str(key_id) if key_id else None,
        jti=claims.get("jti"),
        issued_at=claims.get("iat"),
        expires_at=claims.get("exp"),
        kid=kid,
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
