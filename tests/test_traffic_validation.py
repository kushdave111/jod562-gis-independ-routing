from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from jod562_gis_backend.schemas.traffic import (
    GPSBatchObservationCreate,
    GPSObservationCreate,
)


def test_valid_gps_observation():
    now = datetime.now(UTC)
    obs = GPSObservationCreate(
        device_id="anon_device_1",
        timestamp=now,
        latitude=22.3072,
        longitude=73.1812,
        speed_kmh=45.5,
        heading=92.0,
        accuracy_m=8.5,
        source="navigation",
    )
    assert obs.device_id == "anon_device_1"
    assert obs.latitude == 22.3072
    assert obs.longitude == 73.1812
    assert obs.speed_kmh == 45.5
    assert obs.heading == 92.0
    assert obs.accuracy_m == 8.5
    assert obs.source == "navigation"


def test_invalid_latitude():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        GPSObservationCreate(
            device_id="anon_device_1",
            timestamp=now,
            latitude=95.0,  # Invalid: > 90
            longitude=73.1812,
            speed_kmh=30.0,
        )


def test_invalid_longitude():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        GPSObservationCreate(
            device_id="anon_device_1",
            timestamp=now,
            latitude=22.3072,
            longitude=185.0,  # Invalid: > 180
            speed_kmh=30.0,
        )


def test_negative_speed_rejected():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        GPSObservationCreate(
            device_id="anon_device_1",
            timestamp=now,
            latitude=22.3072,
            longitude=73.1812,
            speed_kmh=-5.0,  # Invalid: negative
        )


def test_excessive_speed_rejected():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        GPSObservationCreate(
            device_id="anon_device_1",
            timestamp=now,
            latitude=22.3072,
            longitude=73.1812,
            speed_kmh=350.0,  # Invalid: exceeds max plausible speed
        )


def test_naive_timestamp_converted_to_timezone_aware():
    naive_dt = datetime(2026, 9, 11, 12, 3, 15)
    obs = GPSObservationCreate(
        device_id="anon_device_1",
        timestamp=naive_dt,
        latitude=22.3072,
        longitude=73.1812,
        speed_kmh=25.0,
    )
    assert obs.timestamp.tzinfo is not None
    assert obs.timestamp.tzinfo == UTC


def test_batch_observation_validation():
    now = datetime.now(UTC)
    obs1 = GPSObservationCreate(
        device_id="dev_1",
        timestamp=now,
        latitude=22.3072,
        longitude=73.1812,
        speed_kmh=20.0,
    )
    obs2 = GPSObservationCreate(
        device_id="dev_1",
        timestamp=now + timedelta(seconds=5),
        latitude=22.3075,
        longitude=73.1815,
        speed_kmh=22.0,
    )

    batch = GPSBatchObservationCreate(
        source="fleet",
        observations=[obs1, obs2],
    )
    assert batch.source == "fleet"
    assert len(batch.observations) == 2


def test_empty_batch_rejected():
    with pytest.raises(ValidationError):
        GPSBatchObservationCreate(
            source="fleet",
            observations=[],
        )
