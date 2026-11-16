"""Tests for the internal search export feed (GIS -> Typesense indexer)."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_read_db_session
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.main import app
from jod562_gis_backend.repositories.search_export import SearchExportRepository
from jod562_gis_backend.services.search_export import decode_cursor, encode_cursor

BASE = f"{settings.API_V1_PREFIX}/internal/search-export"
SNAPSHOT = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)


def _poi(i: int) -> dict[str, Any]:
    return {
        "id": f"poi_{i}",
        "source_id": i,
        "status": "active",
        "updated_at": f"2026-11-04T09:00:0{i}+00:00",
        "lat": 22.31,
        "lng": 73.17,
        "name": f"Place {i}",
    }


@pytest.fixture
def client_factory(monkeypatch: pytest.MonkeyPatch):
    """Yield an HTTP client whose DB sessions are fakes and whose repo calls are stubbed."""
    fake_session = AsyncMock()
    app.dependency_overrides[get_read_db_session] = lambda: fake_session
    app.dependency_overrides[get_db_session] = lambda: fake_session
    monkeypatch.setattr(
        SearchExportRepository, "snapshot_time", AsyncMock(return_value=SNAPSHOT)
    )

    def make() -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    yield make
    app.dependency_overrides.clear()


def _headers() -> dict[str, str]:
    return {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}


def test_cursor_round_trip() -> None:
    payload = {"i": 42, "t": "2026-11-04T09:00:00+00:00"}
    assert decode_cursor(encode_cursor(payload)) == payload


def test_bad_cursor_is_rejected() -> None:
    with pytest.raises(BadRequestError):
        decode_cursor("not-a-cursor!!")


@pytest.mark.asyncio
async def test_export_requires_internal_secret(client_factory) -> None:
    async with client_factory() as client:
        response = await client.get(f"{BASE}/pois")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_full_page_returns_next_cursor_when_page_is_full(
    client_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = AsyncMock(return_value=[_poi(1), _poi(2)])
    monkeypatch.setattr(SearchExportRepository, "fetch_table_page", fetch)

    async with client_factory() as client:
        response = await client.get(f"{BASE}/pois?limit=2", headers=_headers())

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["count"] == 2
    assert data["has_more"] is True
    assert decode_cursor(data["next_cursor"]) == {"i": 2}
    assert data["snapshot_time"].startswith("2026-11-04T10:00:00")


@pytest.mark.asyncio
async def test_last_page_has_no_cursor(client_factory, monkeypatch) -> None:
    monkeypatch.setattr(
        SearchExportRepository, "fetch_table_page", AsyncMock(return_value=[_poi(1)])
    )
    async with client_factory() as client:
        response = await client.get(f"{BASE}/pois?limit=5", headers=_headers())
    data = response.json()["data"]
    assert data["has_more"] is False
    assert data["next_cursor"] is None


@pytest.mark.asyncio
async def test_changes_mode_needs_updated_since(client_factory) -> None:
    async with client_factory() as client:
        response = await client.get(f"{BASE}/pois?mode=changes", headers=_headers())
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_changes_cursor_keeps_time_and_id(client_factory, monkeypatch) -> None:
    fetch = AsyncMock(return_value=[_poi(1), _poi(2)])
    monkeypatch.setattr(SearchExportRepository, "fetch_table_page", fetch)
    async with client_factory() as client:
        response = await client.get(
            f"{BASE}/pois",
            params={
                "mode": "changes",
                "limit": 2,
                "updated_since": "2026-11-04T08:00:00+00:00",
            },
            headers=_headers(),
        )
    assert response.status_code == 200
    cursor = decode_cursor(response.json()["data"]["next_cursor"])
    assert cursor == {"i": 2, "t": "2026-11-04T09:00:02+00:00"}
    # the repository got the parsed time, not the raw string
    assert fetch.await_args.args[4] == datetime(2026, 11, 4, 8, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_changes_rejects_time_without_offset(client_factory) -> None:
    async with client_factory() as client:
        response = await client.get(
            f"{BASE}/pois",
            params={"mode": "changes", "updated_since": "2026-11-04T08:00:00"},
            headers=_headers(),
        )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_view_sources_only_allow_full_mode(client_factory) -> None:
    async with client_factory() as client:
        response = await client.get(
            f"{BASE}/roads",
            params={"mode": "changes", "updated_since": "2026-11-04T08:00:00+00:00"},
            headers=_headers(),
        )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_unpopulated_view_returns_conflict(client_factory, monkeypatch) -> None:
    monkeypatch.setattr(
        SearchExportRepository, "view_populated", AsyncMock(return_value=False)
    )
    async with client_factory() as client:
        response = await client.get(f"{BASE}/bus-stops", headers=_headers())
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_refresh_reports_each_view(client_factory, monkeypatch) -> None:
    monkeypatch.setattr(
        SearchExportRepository,
        "refresh_views",
        AsyncMock(
            return_value=[
                {
                    "view": "search_road_names",
                    "rows": 5,
                    "seconds": 0.1,
                    "concurrently": True,
                },
                {
                    "view": "search_bus_stops",
                    "rows": 3,
                    "seconds": 0.1,
                    "concurrently": True,
                },
            ]
        ),
    )
    async with client_factory() as client:
        response = await client.post(f"{BASE}/refresh", headers=_headers())
    assert response.status_code == 200
    assert [r["view"] for r in response.json()["data"]] == [
        "search_road_names",
        "search_bus_stops",
    ]


@pytest.mark.asyncio
async def test_refresh_already_running_returns_conflict(
    client_factory, monkeypatch
) -> None:
    monkeypatch.setattr(
        SearchExportRepository, "refresh_views", AsyncMock(return_value=[])
    )
    async with client_factory() as client:
        response = await client.post(f"{BASE}/refresh", headers=_headers())
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_landuse_full_export_only_sends_named_areas() -> None:
    from jod562_gis_backend.schemas.search_export import (
        SearchExportMode,
        SearchExportSource,
    )

    session = AsyncMock()
    result = AsyncMock()
    result.mappings = lambda: type("M", (), {"all": staticmethod(lambda: [])})()
    session.execute = AsyncMock(return_value=result)
    repo = SearchExportRepository(session)

    await repo.fetch_table_page(
        SearchExportSource.LANDUSE, SearchExportMode.FULL, 10, 0, None
    )
    sql = str(session.execute.await_args_list[-1].args[0])
    assert "FROM lulc t" in sql
    assert "NULLIF(btrim(t.name), '') IS NOT NULL" in sql
    assert "t.status <> 'inactive'" in sql

    # changes mode sends every changed row (so removed names get deleted from search)
    await repo.fetch_table_page(
        SearchExportSource.LANDUSE, SearchExportMode.CHANGES, 10, 0, SNAPSHOT
    )
    sql = str(session.execute.await_args_list[-1].args[0])
    assert "btrim(t.name)" not in sql


def test_landuse_row_shape() -> None:
    from jod562_gis_backend.repositories.search_export import _shape_table_row
    from jod562_gis_backend.schemas.search_export import SearchExportSource

    item = _shape_table_row(
        SearchExportSource.LANDUSE,
        "lulc_",
        {
            "id": 7,
            "name": " Kamla Nehru Park ",
            "lulc_class": "park",
            "lulc_type": "landuse",
            "state_code": "GJ",
            "lat": 22.3,
            "lng": 73.1,
            "status": "live",
            "updated_at": SNAPSHOT,
            "locality": "Sayajiganj",
            "locality_state": "GJ",
        },
    )
    assert item["id"] == "lulc_7"
    assert item["name"] == "Kamla Nehru Park"
    assert item["place_type"] == "park"
    assert item["status"] == "active"
    assert item["locality"] == "Sayajiganj"
