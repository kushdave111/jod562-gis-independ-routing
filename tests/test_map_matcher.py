from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.schemas.traffic import GPSObservationCreate
from jod562_gis_backend.services.map_matcher import MapMatcherService


def test_distance_decay_score():
    matcher = MapMatcherService(
        traffic_repo=MagicMock(), search_radius_meters=50.0, sigma_distance=20.0
    )

    # 0 meters distance should have score = 1.0
    assert matcher.compute_distance_score(0.0) == 1.0

    # 20 meters distance (1 sigma) should have score = exp(-0.5) ≈ 0.606
    score_20m = matcher.compute_distance_score(20.0)
    assert 0.60 < score_20m < 0.61

    # Beyond search radius (e.g. 55m) should be 0.0
    assert matcher.compute_distance_score(55.0) == 0.0


def test_heading_score_oneway():
    matcher = MapMatcherService(traffic_repo=MagicMock())

    # Heading matching road azimuth (90 deg vehicle, 90 deg road) on one-way
    score_aligned = matcher.compute_heading_score(
        vehicle_heading=90.0, road_azimuth=90.0, oneway="yes"
    )
    assert score_aligned == 1.0

    # Reverse direction (270 deg vehicle, 90 deg road) on one-way road -> severe penalty
    score_reverse = matcher.compute_heading_score(
        vehicle_heading=270.0, road_azimuth=90.0, oneway="yes"
    )
    assert score_reverse <= 0.05


def test_heading_score_twoway():
    matcher = MapMatcherService(traffic_repo=MagicMock())

    # Driving reverse along a two-way road (270 deg vehicle, 90 deg road) is valid
    score_twoway_rev = matcher.compute_heading_score(
        vehicle_heading=270.0, road_azimuth=90.0, oneway="no"
    )
    assert score_twoway_rev == 1.0


@pytest.mark.asyncio
async def test_match_observation_selection():
    mock_repo = MagicMock()
    mock_repo.find_candidate_roads_for_point = AsyncMock(
        return_value=[
            {
                "road_id": "RD_FAR",
                "road_name": "Far Road",
                "road_class": "primary",
                "max_speed_kmh": 60,
                "oneway": "no",
                "access": "yes",
                "distance_m": 45.0,
                "road_azimuth_deg": 90.0,
            },
            {
                "road_id": "RD_NEAR",
                "road_name": "Near Road",
                "road_class": "secondary",
                "max_speed_kmh": 40,
                "oneway": "no",
                "access": "yes",
                "distance_m": 5.0,
                "road_azimuth_deg": 92.0,
            },
        ]
    )

    matcher = MapMatcherService(traffic_repo=mock_repo)
    obs = GPSObservationCreate(
        device_id="dev_1",
        timestamp=datetime.now(UTC),
        latitude=22.3072,
        longitude=73.1812,
        speed_kmh=35.0,
        heading=90.0,
    )

    result = await matcher.match_observation(obs)
    assert result is not None
    assert result["road_id"] == "RD_NEAR"
    assert result["match_score"] > 0.5


@pytest.mark.asyncio
async def test_match_batch_trajectory():
    mock_repo = MagicMock()
    mock_repo.find_candidate_roads_for_point = AsyncMock(
        return_value=[
            {
                "road_id": "RD_101",
                "road_name": "Highway",
                "road_class": "primary",
                "max_speed_kmh": 80,
                "oneway": "yes",
                "access": "yes",
                "distance_m": 10.0,
                "road_azimuth_deg": 45.0,
            }
        ]
    )

    matcher = MapMatcherService(traffic_repo=mock_repo)
    now = datetime.now(UTC)
    obs1 = GPSObservationCreate(
        device_id="dev_truck",
        timestamp=now,
        latitude=22.3072,
        longitude=73.1812,
        speed_kmh=50.0,
        heading=45.0,
    )
    obs2 = GPSObservationCreate(
        device_id="dev_truck",
        timestamp=now,
        latitude=22.3080,
        longitude=73.1820,
        speed_kmh=52.0,
        heading=46.0,
    )

    matches = await matcher.match_batch([obs1, obs2])
    assert len(matches) == 2
    assert matches[0][1]["road_id"] == "RD_101"
    assert matches[1][1]["road_id"] == "RD_101"
