from typing import Annotated

from fastapi import Depends, Header, Query, Response

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.api_key import ApiKeyContext, verify_api_key
from jod562_gis_backend.auth.jwt import verify_user_token
from jod562_gis_backend.auth.principal import AuthPrincipal, UserContext
from jod562_gis_backend.auth.rate_limiter import check_user_rate_limit
from jod562_gis_backend.core.exceptions import InvalidAPIKeyError, MissingAuthError


async def get_current_api_key(
    redis: RedisDep,
    db: DbSessionDep,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> ApiKeyContext:
    if not x_api_key:
        raise InvalidAPIKeyError("X-API-Key header is missing")
    return await verify_api_key(redis, x_api_key, db=db)


async def get_current_user(
    redis: RedisDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> UserContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise MissingAuthError("Authorization header with Bearer token is required")

    raw_token = authorization.split("Bearer ", 1)[1].strip()
    user = await verify_user_token(redis, raw_token)

    # Apply sliding-window rate limit
    rate_info = await check_user_rate_limit(redis, user.user_id, role=user.role)
    response.headers["X-RateLimit-Limit"] = str(rate_info.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_info.remaining)
    response.headers["X-RateLimit-Reset"] = str(rate_info.reset)

    return user


async def get_current_principal(
    redis: RedisDep,
    db: DbSessionDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    api_key: Annotated[
        str | None, Query(description="API Key for GIS clients")
    ] = None,  # <-- added
) -> AuthPrincipal:
    # 1. Check for Bearer token first
    if authorization and authorization.startswith("Bearer "):
        raw_token = authorization.split("Bearer ", 1)[1].strip()
        user = await verify_user_token(redis, raw_token)
        rate_info = await check_user_rate_limit(redis, user.user_id, role=user.role)
        response.headers["X-RateLimit-Limit"] = str(rate_info.limit)
        response.headers["X-RateLimit-Remaining"] = str(rate_info.remaining)
        response.headers["X-RateLimit-Reset"] = str(rate_info.reset)
        return AuthPrincipal(user=user)

    # 2. Check for API key
    resolved_api_key = x_api_key or api_key
    if resolved_api_key:
        api_key_ctx = await verify_api_key(redis, resolved_api_key.strip(), db=db)
        return AuthPrincipal(api_key=api_key_ctx)

    raise MissingAuthError(
        "Either 'Authorization: Bearer <token>' or 'X-API-Key / '?api_key=' is required"
    )


CurrentApiKey = Annotated[ApiKeyContext, Depends(get_current_api_key)]
CurrentUser = Annotated[UserContext, Depends(get_current_user)]
CurrentPrincipal = Annotated[AuthPrincipal, Depends(get_current_principal)]


async def get_optional_principal(
    redis: RedisDep,
    db: DbSessionDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    api_key: Annotated[str | None, Query(description="API Key for GIS clients")] = None,
) -> AuthPrincipal | None:
    """Return authenticated principal if credentials are valid; otherwise None without raising 401/403."""
    if not authorization and not x_api_key and not api_key:
        return None
    try:
        return await get_current_principal(
            redis=redis,
            db=db,
            response=response,
            authorization=authorization,
            x_api_key=x_api_key,
            api_key=api_key,
        )
    except Exception:  # noqa: BLE001
        return None


OptionalPrincipal = Annotated[AuthPrincipal | None, Depends(get_optional_principal)]
