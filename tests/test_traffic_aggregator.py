from datetime import UTC, datetime, timedelta

from jod562_gis_backend.schemas.traffic import CongestionLevel, GPSObservationCreate
from jod562_gis_backend.services.traffic_aggregator import TrafficAggregatorService


def test_filter_outliers_iqr():
    aggregator = TrafficAggregatorService(min_samples_for_iqr=4)
    now = datetime.now(UTC)

    # 4 realistic observations + 1 extreme outlier (165 km/h on a city road)
    obs_list = [
        GPSObservationCreate(
            device_id="d1", timestamp=now, latitude=22.3, longitude=73.1, speed_kmh=18.0
        ),
        GPSObservationCreate(
            device_id="d2", timestamp=now, latitude=22.3, longitude=73.1, speed_kmh=20.0
        ),
        GPSObservationCreate(
            device_id="d3", timestamp=now, latitude=22.3, longitude=73.1, speed_kmh=17.0
        ),
        GPSObservationCreate(
            device_id="d4", timestamp=now, latitude=22.3, longitude=73.1, speed_kmh=21.0
        ),
        GPSObservationCreate(
            device_id="d5",
            timestamp=now,
            latitude=22.3,
            longitude=73.1,
            speed_kmh=165.0,
        ),
    ]

    filtered = aggregator.filter_outliers(obs_list, reference_time=now)
    assert len(filtered) == 4
    speeds = [o.speed_kmh for o in filtered]
    assert 165.0 not in speeds
    assert 18.0 in speeds


def test_filter_stale_and_future_observations():
    aggregator = TrafficAggregatorService()
    now = datetime.now(UTC)

    stale_obs = GPSObservationCreate(
        device_id="d1",
        timestamp=now - timedelta(seconds=400),  # Stale (> 300s)
        latitude=22.3,
        longitude=73.1,
        speed_kmh=30.0,
    )
    future_obs = GPSObservationCreate(
        device_id="d2",
        timestamp=now + timedelta(seconds=20),  # Future (> 10s)
        latitude=22.3,
        longitude=73.1,
        speed_kmh=30.0,
    )
    valid_obs = GPSObservationCreate(
        device_id="d3",
        timestamp=now - timedelta(seconds=15),
        latitude=22.3,
        longitude=73.1,
        speed_kmh=30.0,
    )

    filtered = aggregator.filter_outliers(
        [stale_obs, future_obs, valid_obs], reference_time=now
    )
    assert len(filtered) == 1
    assert filtered[0].device_id == "d3"


def test_calculate_representative_speed_weighted():
    aggregator = TrafficAggregatorService(tau_decay_seconds=60.0)
    now = datetime.now(UTC)

    # obs1: fresh (0s ago) with high accuracy (5m), speed 20
    obs1 = GPSObservationCreate(
        device_id="d1",
        timestamp=now,
        latitude=22.3,
        longitude=73.1,
        speed_kmh=20.0,
        accuracy_m=5.0,
    )
    # obs2: older (60s ago) with low accuracy (25m), speed 40
    obs2 = GPSObservationCreate(
        device_id="d2",
        timestamp=now - timedelta(seconds=60),
        latitude=22.3,
        longitude=73.1,
        speed_kmh=40.0,
        accuracy_m=25.0,
    )
    # obs3: fresh (5s ago) with accuracy (5m), speed 22
    obs3 = GPSObservationCreate(
        device_id="d3",
        timestamp=now - timedelta(seconds=5),
        latitude=22.3,
        longitude=73.1,
        speed_kmh=22.0,
        accuracy_m=5.0,
    )

    rep_speed = aggregator.calculate_representative_speed(
        [obs1, obs2, obs3],
        baseline_free_speed_kmh=50.0,
        reference_time=now,
    )
    # Because obs1 and obs3 have much higher weight, speed should be pulled close to ~21 km/h
    assert 20.0 <= rep_speed <= 25.0


def test_congestion_classification_tiers():
    aggregator = TrafficAggregatorService()
    free_speed = 50.0

    # Speed ratio >= 0.80 -> Free
    ratio, level = aggregator.classify_congestion(45.0, free_speed)
    assert level == CongestionLevel.FREE
    assert ratio == 0.90

    # Speed ratio 0.60 - 0.79 -> Moderate
    ratio, level = aggregator.classify_congestion(35.0, free_speed)
    assert level == CongestionLevel.MODERATE
    assert ratio == 0.70

    # Speed ratio 0.40 - 0.59 -> Heavy
    ratio, level = aggregator.classify_congestion(25.0, free_speed)
    assert level == CongestionLevel.HEAVY
    assert ratio == 0.50

    # Speed ratio 0.20 - 0.39 -> Severe
    ratio, level = aggregator.classify_congestion(15.0, free_speed)
    assert level == CongestionLevel.SEVERE
    assert ratio == 0.30

    # Speed ratio < 0.20 -> Jam
    ratio, level = aggregator.classify_congestion(5.0, free_speed)
    assert level == CongestionLevel.JAM
    assert ratio == 0.10


def test_calculate_confidence_scoring():
    aggregator = TrafficAggregatorService()
    now = datetime.now(UTC)

    # 1 single noisy observation -> low confidence
    obs_single = [
        GPSObservationCreate(
            device_id="d1",
            timestamp=now - timedelta(seconds=120),
            latitude=22.3,
            longitude=73.1,
            speed_kmh=18.0,
            accuracy_m=45.0,
        )
    ]
    conf_low = aggregator.calculate_confidence(obs_single, reference_time=now)
    assert conf_low < 0.30

    # Multiple fresh, accurate, coherent observations -> high confidence
    obs_many = [
        GPSObservationCreate(
            device_id=f"d{i}",
            timestamp=now - timedelta(seconds=5),
            latitude=22.3,
            longitude=73.1,
            speed_kmh=20.0 + (i % 2),
            accuracy_m=5.0,
        )
        for i in range(8)
    ]
    conf_high = aggregator.calculate_confidence(obs_many, reference_time=now)
    assert conf_high > 0.75
