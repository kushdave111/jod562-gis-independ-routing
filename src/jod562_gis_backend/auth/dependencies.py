import logging
from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Header, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbReadSessionDep, DbSessionDep, RedisDep
from jod562_gis_backend.auth.api_key import ApiKeyContext, verify_api_key
from jod562_gis_backend.auth.jwt import verify_gis_token, verify_user_token
from jod562_gis_backend.auth.principal import AuthPrincipal, UserContext
from jod562_gis_backend.auth.rate_limiter import (
    RateLimitInfo,
    check_org_quota,
    check_user_rate_limit,
)
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InsufficientPermissionsError,
    InvalidAPIKeyError,
    MissingAuthError,
)
from jod562_gis_backend.core.logging import org_id_ctx
from jod562_gis_backend.db.tenant import ensure_org_schema, set_tenant_search_path

logger = logging.getLogger(__name__)


def verify_internal_secret(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Secret")] = None,
    x_internal_key: Annotated[str | None, Header(alias="X-Internal-Key")] = None,
    internal_key: Annotated[str | None, Query(alias="internal_key")] = None,
    internal_secret: Annotated[str | None, Query(alias="internal_secret")] = None,
) -> None:
    """Validate internal service secret for service-to-service internal calls."""
    secret = x_internal_secret or x_internal_key or internal_key or internal_secret
    if not secret or secret != settings.INTERNAL_SERVICE_SECRET:
        raise InsufficientPermissionsError(
            "Invalid or missing 'X-Internal-Secret' header"
        )


def _set_rate_limit_headers(response: Response, rate_info: RateLimitInfo) -> None:
    response.headers["X-RateLimit-Limit"] = str(rate_info.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_info.remaining)
    response.headers["X-RateLimit-Reset"] = str(rate_info.reset)


def check_client_restrictions(
    ctx: ApiKeyContext,
    request: Request,
) -> None:
    """Validate client web origins and mobile bundle IDs in Log/Warn monitoring mode."""
    # 1. Allowed Web Origins
    if ctx.allowed_web_origins:
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        caller_origin = origin or (
            referer.split("/")[2] if referer and "//" in referer else referer
        )
        if not caller_origin:
            logger.warning(
                "API key %s has web origin restrictions %s, but request is missing Origin/Referer headers",
                ctx.key_id,
                ctx.allowed_web_origins,
            )
        elif not any(
            allowed == "*"
            or caller_origin == allowed
            or caller_origin.endswith(f".{allowed.lstrip('*.')}")
            for allowed in ctx.allowed_web_origins
        ):
            logger.warning(
                "API key %s origin mismatch: presented '%s', allowed: %s",
                ctx.key_id,
                caller_origin,
                ctx.allowed_web_origins,
            )

    # 2. Allowed Mobile App IDs (iOS bundle IDs & Android packages)
    if ctx.allowed_ios_bundle_ids:
        bundle_id = request.headers.get("x-bundle-id")
        if not bundle_id:
            logger.warning(
                "API key %s requires iOS bundle ID %s, but X-Bundle-ID header is missing",
                ctx.key_id,
                ctx.allowed_ios_bundle_ids,
            )
        elif bundle_id not in ctx.allowed_ios_bundle_ids:
            logger.warning(
                "API key %s iOS bundle ID mismatch: presented '%s', allowed: %s",
                ctx.key_id,
                bundle_id,
                ctx.allowed_ios_bundle_ids,
            )

    if ctx.allowed_android_apps:
        package_name = request.headers.get("x-package-name")
        allowed_pkgs = [
            app if isinstance(app, str) else app.get("package_name")
            for app in ctx.allowed_android_apps
            if app
        ]
        if not package_name:
            logger.warning(
                "API key %s requires Android package %s, but X-Package-Name header is missing",
                ctx.key_id,
                allowed_pkgs,
            )
        elif package_name not in allowed_pkgs:
            logger.warning(
                "API key %s Android package mismatch: presented '%s', allowed: %s",
                ctx.key_id,
                package_name,
                allowed_pkgs,
            )


async def get_current_api_key(
    request: Request,
    redis: RedisDep,
    db: DbSessionDep,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> ApiKeyContext:
    if not x_api_key:
        raise InvalidAPIKeyError("X-API-Key header is missing")
    ctx = await verify_api_key(redis, x_api_key, db=db)
    request.state.api_key_ctx = ctx
    request.state.org_id = ctx.org_id
    org_id_ctx.set(ctx.org_id)

    check_client_restrictions(ctx, request)

    return ctx


async def get_current_user(
    redis: RedisDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> UserContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise MissingAuthError("Authorization header with Bearer token is required")

    raw_token = authorization.split("Bearer ", 1)[1].strip()
    user = await verify_user_token(redis, raw_token)
    org_id_ctx.set(user.org_id)

    # Apply sliding-window rate limit
    rate_info = await check_user_rate_limit(redis, user.user_id, role=user.role)
    _set_rate_limit_headers(response, rate_info)

    return user


async def get_current_principal(
    request: Request,
    redis: RedisDep,
    db: DbSessionDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    api_key: Annotated[str | None, Query(description="API Key for GIS clients")] = None,
) -> AuthPrincipal:
    resolved_api_key = x_api_key or api_key
    api_key_ctx: ApiKeyContext | None = None
    if resolved_api_key and resolved_api_key.strip():
        api_key_ctx = await verify_api_key(redis, resolved_api_key.strip(), db=db)
        request.state.api_key_ctx = api_key_ctx
        check_client_restrictions(api_key_ctx, request)

    # 1. Check for Bearer token first
    if authorization and authorization.startswith("Bearer "):
        user = await get_current_user(redis, response, authorization)
        if api_key_ctx:
            # First-party platform key check: platform keys waive tenant mismatch requirement
            is_platform_or_first_party = (
                api_key_ctx.is_platform_key
                or getattr(user, "key_id", None) == "jod-driver-app"
                or getattr(api_key_ctx, "key_id", None) == "jod-driver-app"
                or getattr(api_key_ctx, "app_key_id", None) == "jod-driver-app"
            )
            # If token lacks org_id, inherit from API key
            if not user.org_id and api_key_ctx.org_id:
                user = user.model_copy(
                    update={
                        "org_id": api_key_ctx.org_id,
                        "tenant_id": user.tenant_id or api_key_ctx.tenant_id,
                    }
                )
            elif (
                user.org_id
                and api_key_ctx.org_id
                and user.org_id != api_key_ctx.org_id
                and not is_platform_or_first_party
            ):
                raise InsufficientPermissionsError(
                    f"Organization token tenant ('{user.org_id}') does not match presenting API key tenant ('{api_key_ctx.org_id}')"
                )

        request.state.user = user
        effective_org = user.org_id or (api_key_ctx.org_id if api_key_ctx else None)
        request.state.org_id = effective_org
        org_id_ctx.set(effective_org)
        return AuthPrincipal(user=user, api_key=api_key_ctx)

    # 2. Check for API key
    if api_key_ctx:
        request.state.org_id = api_key_ctx.org_id
        org_id_ctx.set(api_key_ctx.org_id)
        return AuthPrincipal(api_key=api_key_ctx)

    raise MissingAuthError(
        "Either 'Authorization: Bearer <token>' or 'X-API-Key / '?api_key=' is required"
    )


CurrentApiKey = Annotated[ApiKeyContext, Depends(get_current_api_key)]
CurrentUser = Annotated[UserContext, Depends(get_current_user)]
CurrentPrincipal = Annotated[AuthPrincipal, Depends(get_current_principal)]


async def get_optional_principal(
    request: Request,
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
            request=request,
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


async def get_dual_auth_principal(
    request: Request,
    redis: RedisDep,
    db: DbSessionDep,
    response: Response,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    api_key: Annotated[str | None, Query(description="API Key for GIS clients")] = None,
) -> AuthPrincipal:
    """Enforce Dual-Auth: both static App Key (X-API-Key) AND RS256 JWT (Authorization: Bearer) required.

    Validates:
    1. Static API key hash against Redis replica / DB.
    2. JWT cryptographic signature (RS256) statelessly using public key with kid rotation.
    3. Expiry and claims (user vs org).
    4. For org tokens, enforces strict cross-check: token.org_id == api_key.org_id (403 on mismatch).
    5. Applies Redis sliding-window user rate limit (user tokens) or tenant quota (org tokens).
    """
    # 1. Validate API Key
    resolved_api_key = x_api_key or api_key
    if not resolved_api_key or not resolved_api_key.strip():
        raise InvalidAPIKeyError(
            "X-API-Key header or '?api_key=' query parameter is required"
        )

    api_key_ctx = await verify_api_key(redis, resolved_api_key.strip(), db=db)
    request.state.api_key_ctx = api_key_ctx

    check_client_restrictions(api_key_ctx, request)

    # 2. Validate Bearer Token
    if not authorization or not authorization.startswith("Bearer "):
        raise MissingAuthError(
            "Authorization header with Bearer token is required for dual authentication"
        )

    raw_token = authorization.split("Bearer ", 1)[1].strip()
    token_claims = verify_gis_token(raw_token)

    # 3. Branch on token_type and enforce tenant cross-validation
    is_platform_or_first_party = (
        api_key_ctx.is_platform_key
        or getattr(token_claims, "key_id", None) == "jod-driver-app"
        or getattr(api_key_ctx, "key_id", None) == "jod-driver-app"
        or getattr(api_key_ctx, "app_key_id", None) == "jod-driver-app"
    )

    if token_claims.token_type in ("org", "sdk", "driver_app"):
        if not is_platform_or_first_party and token_claims.org_id != api_key_ctx.org_id:
            raise InsufficientPermissionsError(
                f"Organization token tenant ('{token_claims.org_id}') does not match presenting API key tenant ('{api_key_ctx.org_id}')"
            )
        rate_info = await check_org_quota(redis, org_id=token_claims.org_id)
    else:
        rate_info = await check_user_rate_limit(
            redis, user_id=token_claims.user_id, role=token_claims.role
        )

    _set_rate_limit_headers(response, rate_info)

    user_ctx = token_claims.model_copy(
        update={
            "role": token_claims.role or "consumer",
            "org_id": token_claims.org_id or api_key_ctx.org_id,
            "tenant_id": token_claims.tenant_id or api_key_ctx.tenant_id,
        }
    )

    return AuthPrincipal(user=user_ctx, api_key=api_key_ctx)


DualAuthPrincipal = Annotated[AuthPrincipal, Depends(get_dual_auth_principal)]


async def get_org_principal(principal: CurrentPrincipal) -> AuthPrincipal:
    """Validate that the authenticated principal is bound to an organization."""
    if not principal.org_id:
        raise InsufficientPermissionsError(
            "Authenticated caller has no associated organization ('org_id')"
        )
    return principal


async def get_org_db_session(
    principal: Annotated[AuthPrincipal, Depends(get_org_principal)],
    session: DbSessionDep,
) -> AsyncGenerator[AsyncSession]:
    """Ensure organization schema exists and set search_path to the org's schema and public."""
    assert principal.org_id is not None
    schema_name = await ensure_org_schema(session, principal.org_id)
    await set_tenant_search_path(session, schema_name)
    try:
        yield session
    finally:
        try:
            await session.execute(text("RESET search_path;"))
        except Exception as exc:
            logger.debug("search_path reset on session checkin encountered: %s", exc)


async def get_org_read_db_session(
    principal: Annotated[AuthPrincipal, Depends(get_org_principal)],
    session: DbReadSessionDep,
) -> AsyncGenerator[AsyncSession]:
    """Ensure organization schema exists and set search_path on the read-replica session."""
    assert principal.org_id is not None
    schema_name = await ensure_org_schema(session, principal.org_id)
    await set_tenant_search_path(session, schema_name)
    try:
        yield session
    finally:
        try:
            await session.execute(text("RESET search_path;"))
        except Exception as exc:
            logger.debug(
                "search_path reset on read session checkin encountered: %s", exc
            )


OrgPrincipalDep = Annotated[AuthPrincipal, Depends(get_org_principal)]
OrgDbSessionDep = Annotated[AsyncSession, Depends(get_org_db_session)]
OrgDbReadSessionDep = Annotated[AsyncSession, Depends(get_org_read_db_session)]

__all__ = [
    "CurrentApiKey",
    "CurrentPrincipal",
    "CurrentUser",
    "DualAuthPrincipal",
    "OptionalPrincipal",
    "OrgDbReadSessionDep",
    "OrgDbSessionDep",
    "OrgPrincipalDep",
    "check_client_restrictions",
    "get_current_api_key",
    "get_current_principal",
    "get_current_user",
    "get_dual_auth_principal",
    "get_optional_principal",
    "get_org_db_session",
    "get_org_principal",
    "get_org_read_db_session",
    "verify_internal_secret",
]
