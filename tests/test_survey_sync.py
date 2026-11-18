from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.main import app
from jod562_gis_backend.models.survey import SurveyPlace, SurveySyncEvent
from jod562_gis_backend.repositories.survey import SurveyRepository
from jod562_gis_backend.services.survey import SurveyService
from tests.conftest import InMemoryFakeRedis


@pytest.fixture
def fake_redis() -> InMemoryFakeRedis:
    return InMemoryFakeRedis()


SAMPLE_PUSH_PAYLOAD = {
    "event_id": "8f1c2a7e-3b4d-4e5f-9a10-1b2c3d4e5f60",
    "event_type": "survey.places.sync",
    "sent_at": "2026-11-17T07:47:45.776Z",
    "source": "jod_app_backend",
    "places": [
        {
            "action": "upsert",
            "id": "36",
            "type": "building",
            "status": "confirmed",
            "name": "Sai Residency",
            "latitude": 12.9371,
            "longitude": 77.6251,
            "added_by_user_id": "1",
            "created_at": "2026-11-17T07:00:03.928Z",
            "updated_at": "2026-11-17T07:00:04.753Z",
            "details": {
                "main_entrance": {
                    "id": "4bab2ae4-55c5-4c91-81df-d76b6e27fa98",
                    "point_type": "main_entrance",
                    "latitude": 12.9371,
                    "longitude": 77.6251,
                },
                "other_entrances": [
                    {
                        "id": "a1b2c3d4-55c5",
                        "point_type": "vehicle_gate",
                        "label": None,
                        "latitude": 12.93702,
                        "longitude": 77.62498,
                    }
                ],
                "floors": [
                    {"name": "Ground", "sort_order": 0},
                    {"name": "1", "sort_order": 1},
                ],
                "corners": [
                    {"latitude": 12.93705, "longitude": 77.62505},
                    {"latitude": 12.93705, "longitude": 77.62515},
                    {"latitude": 12.93715, "longitude": 77.62515},
                    {"latitude": 12.93715, "longitude": 77.62505},
                ],
                "is_complex": False,
            },
            "photo_urls": [
                "https://storage.easycater.co.in/easycatering-generalbucket/JOD562Survey/1/front.jpg"
            ],
            "units": [
                {
                    "id": "40",
                    "type": "unit",
                    "status": "confirmed",
                    "name": "Sai Medicals",
                    "latitude": 12.9371,
                    "longitude": 77.6251,
                    "details": {
                        "floor": "Ground",
                        "unit_number": "G2",
                        "point_type": "shop_door",
                        "category": "Pharmacy",
                        "category_module": "health",
                        "directions": "Enter by the main entrance, unit G2.",
                    },
                    "photo_urls": [],
                }
            ],
        },
        {
            "action": "upsert",
            "id": "27",
            "type": "society",
            "status": "confirmed",
            "name": "Green Meadows",
            "latitude": 12.9361,
            "longitude": 77.6241,
            "added_by_user_id": "1",
            "created_at": "2026-11-17T07:00:02.305Z",
            "updated_at": "2026-11-17T07:00:03.795Z",
            "details": {
                "gates": [
                    {
                        "id": "cd4a679b-1234",
                        "point_type": "vehicle_gate",
                        "latitude": 12.9361,
                        "longitude": 77.6241,
                    },
                    {
                        "id": "c401f9ea-5678",
                        "point_type": "main_entrance",
                        "latitude": 12.9362,
                        "longitude": 77.6242,
                    },
                ],
                "lanes": [
                    {"id": "lane_3ca8913b", "kind": "lane", "name": "Lane 1"},
                    {
                        "id": "tower_927ef594",
                        "kind": "tower",
                        "name": "A",
                        "floors": 3,
                        "flats_per_floor": 2,
                        "flats": [
                            "A-101",
                            "A-102",
                            "A-201",
                            "A-202",
                            "A-301",
                            "A-302",
                        ],
                    },
                ],
            },
            "photo_urls": [],
            "houses": [
                {
                    "id": "31",
                    "type": "house",
                    "status": "confirmed",
                    "name": "House 1",
                    "latitude": 12.93615,
                    "longitude": 77.62415,
                    "details": {
                        "lane_id": "lane_3ca8913b",
                        "lane_name": "Lane 1",
                        "house_number": "1",
                        "point_type": "house_gate",
                    },
                },
                {
                    "id": "34",
                    "type": "house",
                    "status": "confirmed",
                    "name": "Tower A",
                    "latitude": 12.9363,
                    "longitude": 77.6243,
                    "details": {
                        "lane_id": "tower_927ef594",
                        "lane_name": "A",
                        "is_tower_entrance": True,
                        "point_type": "main_entrance",
                    },
                },
            ],
        },
        {
            "action": "upsert",
            "id": "29",
            "type": "standalone",
            "status": "confirmed",
            "name": "Ramu Tea Stall",
            "latitude": 12.93525,
            "longitude": 77.62325,
            "added_by_user_id": "1",
            "created_at": "2026-11-17T07:00:02.417Z",
            "updated_at": "2026-11-17T07:00:04.807Z",
            "details": {
                "point_type": "shop_door",
                "category": "Tea stall",
                "category_module": "food",
                "how_to_reach": "opposite the bus stop",
                "directions": "Go to the shop door, then opposite the bus stop.",
            },
            "photo_urls": [
                "https://storage.easycater.co.in/easycatering-generalbucket/JOD562Survey/1/door_front.jpg"
            ],
        },
        {
            "action": "upsert",
            "id": "39",
            "type": "report",
            "status": "confirmed",
            "name": None,
            "latitude": 12.9365,
            "longitude": 77.6249,
            "added_by_user_id": "3",
            "created_at": "2026-11-17T07:10:00.000Z",
            "updated_at": "2026-11-17T07:20:00.000Z",
            "details": {
                "report_type": "wrong_pin",
                "note": "Pin is on the wrong side of the road",
                "target_place_id": "29",
                "suggested_point": {"latitude": 12.93528, "longitude": 77.62331},
                "corners": [],
            },
            "photo_urls": [
                "https://storage.easycater.co.in/easycatering-generalbucket/JOD562Survey/3/pin.jpg"
            ],
        },
        {
            "action": "delete",
            "id": "26",
            "type": "building",
            "reason": "rejected",
            "updated_at": "2026-11-17T07:30:00.000Z",
        },
    ],
}


class MockSurveyDB:
    """In-memory mock database backing SurveyRepository for fast, isolated integration tests."""

    def __init__(self) -> None:
        self.events: dict[str, SurveySyncEvent] = {}
        self.places: dict[str, SurveyPlace] = {}
        self.pois: list[Any] = []
        self.footprints: list[Any] = []

    def add(self, obj: Any) -> None:
        if isinstance(obj, SurveySyncEvent):
            self.events[obj.event_id] = obj
        elif isinstance(obj, SurveyPlace):
            self.places[obj.id] = obj
        elif getattr(obj, "__tablename__", None) == "points_of_interest":
            if not getattr(obj, "id", None):
                obj.id = len(self.pois) + 100
            self.pois.append(obj)
        elif getattr(obj, "__tablename__", None) == "building_footprints":
            if not getattr(obj, "id", None):
                obj.id = len(self.footprints) + 200
            self.footprints.append(obj)

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def execute(self, stmt: Any) -> Any:
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_result.scalar_one.return_value = len(self.places)
        mock_result.scalars.return_value.all.return_value = list(self.places.values())
        mock_result.all.return_value = []
        mock_result.rowcount = 1

        try:
            params = stmt.compile().params
            stmt_str = str(stmt)
            if "survey_sync_events" in stmt_str:
                for v in params.values():
                    if isinstance(v, str) and v in self.events:
                        mock_result.scalar_one_or_none.return_value = self.events[v]
                        return mock_result
            elif "survey_places" in stmt_str:
                for v in params.values():
                    if isinstance(v, str) and v in self.places:
                        mock_result.scalar_one_or_none.return_value = self.places[v]
                        return mock_result
        except Exception:
            pass

        return mock_result


@pytest.mark.asyncio
async def test_survey_push_auth_failure() -> None:
    """Verify endpoint rejects requests with missing or invalid X-Internal-Secret."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Missing secret
        resp_missing = await client.post(
            "/v1/internal/survey",
            json=SAMPLE_PUSH_PAYLOAD,
        )
        assert resp_missing.status_code == 401

        # Invalid secret
        resp_invalid = await client.post(
            "/v1/internal/survey",
            headers={"X-Internal-Secret": "wrong_secret_123"},
            json=SAMPLE_PUSH_PAYLOAD,
        )
        assert resp_invalid.status_code == 401


@pytest.mark.asyncio
async def test_survey_push_full_lifecycle(fake_redis: InMemoryFakeRedis) -> None:
    """Verify complete survey push endpoint contract matching the JOD App Backend specification."""
    db_store = MockSurveyDB()

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: db_store

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}

            # 1. First push: ingest all places
            resp = await client.post(
                "/v1/internal/survey",
                headers=headers,
                json=SAMPLE_PUSH_PAYLOAD,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert body["event_id"] == SAMPLE_PUSH_PAYLOAD["event_id"]

            results = {r["id"]: r for r in body["results"]}
            assert "36" in results
            assert results["36"]["status"] == "ok"
            assert results["36"]["gis_id"].startswith("bld_")

            assert "27" in results
            assert results["27"]["status"] == "ok"
            assert results["27"]["gis_id"].startswith("soc_")

            assert "29" in results
            assert results["29"]["status"] == "ok"
            assert results["29"]["gis_id"].startswith("sta_")

            assert "39" in results
            assert results["39"]["status"] == "ok"
            assert results["39"]["gis_id"].startswith("rep_")

            assert "26" in results
            assert results["26"]["status"] == "deleted"

            # 2. Idempotency test: Re-sending exact same payload returns identical cached response
            resp_idemp = await client.post(
                "/v1/internal/survey",
                headers=headers,
                json=SAMPLE_PUSH_PAYLOAD,
            )
            assert resp_idemp.status_code == 200
            assert resp_idemp.json() == body

    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_survey_review_and_publish_flow(fake_redis: InMemoryFakeRedis) -> None:
    """Verify Stage 2 GIS Desk review and two-step publishing flow."""
    # Seed a verified place in mock repo
    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    mock_session.commit = AsyncMock()

    service = SurveyService(
        db=mock_session, redis=fake_redis, repo=SurveyRepository(mock_session)
    )

    # Test review action
    mock_place = SurveyPlace(
        id="36",
        gis_id="bld_8f1c2a7e",
        type="building",
        status="confirmed",
        name="Sai Residency",
        latitude=12.9371,
        longitude=77.6251,
        details={"category": "Residential"},
        photo_urls=[],
        geom=MagicMock(),
        footprint_geom=None,
    )
    service.repo.get_place_by_id = AsyncMock(return_value=mock_place)
    service.repo.get_children = AsyncMock(return_value=[])

    review_res = await service.review_place(
        "36",
        MagicMock(action="verify", reviewer_id="admin_1", note="Photo verified"),
    )
    assert review_res["verification_status"] == "verified"
    assert review_res["reviewed_by"] == "admin_1"

    # Test publishing
    # Seed cache key
    await fake_redis.set("places:autocomplete:sai", b"cached_data")
    assert await fake_redis.get("places:autocomplete:sai") is not None

    pub_req = MagicMock(place_ids=["36"], all_verified=False, published_by="admin_1")
    pub_res = await service.publish_places(pub_req)

    assert pub_res.success is True
    assert pub_res.published_count >= 1
    # Verify cache key was invalidated
    assert await fake_redis.get("places:autocomplete:sai") is None


@pytest.mark.asyncio
async def test_survey_endpoints_inspection_and_geojson(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Verify GET inspection, stats, and GeoJSON export endpoints."""
    db_store = MockSurveyDB()
    mock_place = SurveyPlace(
        id="36",
        gis_id="bld_8f1c2a7e",
        type="building",
        status="confirmed",
        name="Sai Residency",
        latitude=12.9371,
        longitude=77.6251,
        details={"category": "Residential"},
        photo_urls=[],
        geom=MagicMock(),
        footprint_geom=None,
    )
    db_store.add(mock_place)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: db_store

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}

            # 1. Inspect place by ID
            resp_detail = await client.get("/v1/internal/survey/36", headers=headers)
            assert resp_detail.status_code == 200
            detail_body = resp_detail.json()
            assert detail_body["success"] is True
            assert detail_body["data"]["id"] == "36"
            assert detail_body["data"]["gis_id"] == "bld_8f1c2a7e"

            # 2. Stats endpoint
            resp_stats = await client.get("/v1/internal/survey/stats", headers=headers)
            assert resp_stats.status_code == 200
            stats_body = resp_stats.json()
            assert "total_places" in stats_body

            # 3. GeoJSON export endpoint
            resp_geojson = await client.get(
                "/v1/internal/survey/export-geojson", headers=headers
            )
            assert resp_geojson.status_code == 200
            geojson_body = resp_geojson.json()
            assert geojson_body["type"] == "FeatureCollection"
            assert "features" in geojson_body

            # 4. List endpoint
            resp_list = await client.get(
                "/v1/internal/survey?type=building", headers=headers
            )
            assert resp_list.status_code == 200
            list_body = resp_list.json()
            assert list_body["success"] is True
    finally:
        app.dependency_overrides.clear()
