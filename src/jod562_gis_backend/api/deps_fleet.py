from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.core.exceptions import InsufficientPermissionsError
from jod562_gis_backend.db.tenant import ensure_org_schema, set_tenant_search_path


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
    yield session


OrgPrincipalDep = Annotated[AuthPrincipal, Depends(get_org_principal)]
OrgDbSessionDep = Annotated[AsyncSession, Depends(get_org_db_session)]

__all__ = [
    "OrgDbSessionDep",
    "OrgPrincipalDep",
    "get_org_db_session",
    "get_org_principal",
]
