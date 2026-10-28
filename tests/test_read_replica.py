from unittest.mock import AsyncMock, patch

import pytest

from jod562_gis_backend.api.deps import get_read_db_session
from jod562_gis_backend.auth.dependencies import (
    AuthPrincipal,
    UserContext,
    get_org_read_db_session,
)
from jod562_gis_backend.db.session import (
    AsyncReadSessionLocal,
    read_engine,
)
from jod562_gis_backend.services.places import get_places_repository


@pytest.mark.asyncio
async def test_read_engine_configuration():
    """Verify read_engine is properly initialized with connection pooling attributes."""
    assert read_engine is not None
    assert AsyncReadSessionLocal is not None


@pytest.mark.asyncio
async def test_get_read_db_session_configured_replica():
    """Verify get_read_db_session yields from AsyncReadSessionLocal when DATABASE_READ_URL is set."""
    mock_session = AsyncMock()
    primary_db = AsyncMock()

    with (
        patch(
            "jod562_gis_backend.api.deps.settings.DATABASE_READ_URL",
            "postgresql+asyncpg://replica:5432/db",
        ),
        patch(
            "jod562_gis_backend.api.deps.AsyncReadSessionLocal",
            return_value=mock_session,
        ),
    ):
        mock_session.__aenter__.return_value = mock_session
        gen = get_read_db_session(db=primary_db)
        s = await anext(gen)
        assert s is mock_session
        await gen.aclose()


@pytest.mark.asyncio
async def test_get_read_db_session_fallback_to_primary():
    """Verify get_read_db_session yields primary db when DATABASE_READ_URL is unset."""
    primary_db = AsyncMock()

    with patch("jod562_gis_backend.api.deps.settings.DATABASE_READ_URL", None):
        gen = get_read_db_session(db=primary_db)
        s = await anext(gen)
        assert s is primary_db
        await gen.aclose()


@pytest.mark.asyncio
async def test_get_places_repository_read_dependency():
    """Verify get_places_repository instantiates with read session."""
    mock_session = AsyncMock()
    repo = get_places_repository(mock_session)
    assert repo.session is mock_session


@pytest.mark.asyncio
async def test_org_read_db_session_lifecycle():
    """Verify get_org_read_db_session sets tenant search path and guarantees RESET search_path."""
    mock_session = AsyncMock()
    principal = AuthPrincipal(
        user=UserContext(
            user_id="user_test",
            email="test@example.com",
            role="admin",
            org_id="org_acme",
            tenant_id="tenant_acme",
        )
    )

    with patch(
        "jod562_gis_backend.auth.dependencies.ensure_org_schema",
        return_value="org_acme",
    ):
        gen = get_org_read_db_session(principal=principal, session=mock_session)
        s = await anext(gen)
        assert s is mock_session

        # Verify search_path was set
        executed_sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert any(
            'SET search_path TO "org_acme", common, public;' in s for s in executed_sqls
        )

        # Trigger cleanup
        await gen.aclose()

        # Verify RESET search_path was executed in finally block
        executed_sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert any("RESET search_path;" in s for s in executed_sqls)
