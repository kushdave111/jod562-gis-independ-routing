import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.models.fleet import Trip
from jod562_gis_backend.schemas.fleet import TelemetryPoint
from jod562_gis_backend.services.fleet.telemetry_stream import (
    flush_telemetry_batch,
    push_telemetry_to_stream,
)


@pytest.mark.asyncio
async def test_push_telemetry_to_stream():
    """Verify that push_telemetry_to_stream updates Redis GEO/hash and appends to Redis Stream."""
    mock_redis = MagicMock()
    mock_redis.hget = AsyncMock(return_value=None)
    mock_redis.geoadd = AsyncMock(return_value=1)
    mock_redis.hset = AsyncMock(return_value=1)
    mock_redis.publish = AsyncMock(return_value=1)
    mock_redis.xadd = AsyncMock(return_value="1700000000000-0")

    driver_id = uuid.uuid4()
    org_id = "org_stream_test"
    now = datetime.now(UTC)

    points = [
        TelemetryPoint(
            latitude=28.6139,
            longitude=77.2090,
            speed_mps=12.0,
            heading_deg=90.0,
            accuracy_meters=4.0,
            timestamp=now,
        )
    ]

    result = await push_telemetry_to_stream(
        redis=mock_redis,
        org_id=org_id,
        driver_id=driver_id,
        points=points,
    )

    assert result["ingested_count"] == 1
    assert result["status"] == "buffered"

    # Verify Redis GEO was updated
    mock_redis.geoadd.assert_called_once()
    # Verify Redis Position Hash was updated
    mock_redis.hset.assert_called_once()
    # Verify PubSub was published for local WebSockets
    mock_redis.publish.assert_called_once()
    # Verify Stream XADD was invoked
    mock_redis.xadd.assert_called_once()


@pytest.mark.asyncio
async def test_flush_telemetry_batch():
    """Verify that flush_telemetry_batch persists TripBreadcrumb records for active trips."""
    mock_session = MagicMock()
    mock_session.execute = AsyncMock()
    mock_session.flush = AsyncMock()
    mock_session.commit = AsyncMock()
    mock_session.add_all = MagicMock()

    mock_redis = MagicMock()

    driver_id = uuid.uuid4()
    trip_id = uuid.uuid4()
    org_id = "org_stream_flush"

    active_trip = Trip(id=trip_id, driver_id=driver_id, status="in_progress")
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = active_trip
    mock_session.execute.return_value = trip_res

    batch_records = [
        {
            "org_id": org_id,
            "driver_id": str(driver_id),
            "points": [
                {
                    "latitude": 28.6139,
                    "longitude": 77.2090,
                    "speed_mps": 10.0,
                    "heading_deg": 45.0,
                    "accuracy_meters": 5.0,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                {
                    "latitude": 28.6145,
                    "longitude": 77.2095,
                    "speed_mps": 11.0,
                    "heading_deg": 50.0,
                    "accuracy_meters": 4.5,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
            ],
        }
    ]

    flushed_count = await flush_telemetry_batch(
        session=mock_session,
        redis=mock_redis,
        batch_records=batch_records,
    )

    assert flushed_count == 2
    mock_session.add_all.assert_called_once()
    mock_session.flush.assert_called_once()
    mock_session.commit.assert_called_once()
