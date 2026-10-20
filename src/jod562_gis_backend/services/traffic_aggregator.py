import math
import statistics
from datetime import UTC, datetime
from typing import Any

from jod562_gis_backend.schemas.traffic import CongestionLevel, GPSObservationCreate


class TrafficAggregatorService:
    """Outlier filtering, speed averaging, congestion classification, and confidence scoring."""

    def __init__(
        self,
        max_plausible_speed_kmh: float = 200.0,
        tau_decay_seconds: float = 60.0,
        min_samples_for_iqr: int = 4,
    ) -> None:
        self.max_plausible_speed_kmh = max_plausible_speed_kmh
        self.tau_decay_seconds = tau_decay_seconds
        self.min_samples_for_iqr = min_samples_for_iqr

    def filter_outliers(
        self,
        observations: list[GPSObservationCreate],
        reference_time: datetime | None = None,
    ) -> list[GPSObservationCreate]:
        """Remove invalid and statistical outlier observations using IQR and plausibility limits."""
        now = reference_time or datetime.now(UTC)
        valid: list[GPSObservationCreate] = []

        # 1. Hard plausibility filtering
        for obs in observations:
            if obs.speed_kmh < 0.0 or obs.speed_kmh > self.max_plausible_speed_kmh:
                continue
            if obs.accuracy_m is not None and obs.accuracy_m > 100.0:
                continue
            obs_time = (
                obs.timestamp
                if obs.timestamp.tzinfo
                else obs.timestamp.replace(tzinfo=UTC)
            )
            age = (now - obs_time).total_seconds()
            if age < -10.0 or age > 300.0:
                continue
            valid.append(obs)

        if len(valid) < self.min_samples_for_iqr:
            return valid

        # 2. Interquartile Range (IQR) filtering
        speeds = sorted([obs.speed_kmh for obs in valid])
        n = len(speeds)
        q1_idx = int(0.25 * n)
        q3_idx = int(0.75 * n)
        q1 = speeds[q1_idx]
        q3 = speeds[q3_idx]
        iqr = q3 - q1

        # If IQR is negligible, retain all valid points
        if iqr <= 1.0:
            return valid

        lower_bound = max(0.0, q1 - 1.5 * iqr)
        upper_bound = q3 + 1.5 * iqr

        filtered = [obs for obs in valid if lower_bound <= obs.speed_kmh <= upper_bound]
        return filtered if filtered else valid

    def calculate_representative_speed(
        self,
        observations: list[GPSObservationCreate],
        baseline_free_speed_kmh: float,
        historical_speed_kmh: float | None = None,
        reference_time: datetime | None = None,
    ) -> float:
        """Calculate weighted average speed based on accuracy and time-decay freshness."""
        if not observations:
            return historical_speed_kmh or baseline_free_speed_kmh

        now = reference_time or datetime.now(UTC)
        total_weight = 0.0
        weighted_speed_sum = 0.0

        for obs in observations:
            obs_time = (
                obs.timestamp
                if obs.timestamp.tzinfo
                else obs.timestamp.replace(tzinfo=UTC)
            )
            age_sec = max(0.0, (now - obs_time).total_seconds())
            acc = max(obs.accuracy_m if obs.accuracy_m is not None else 10.0, 5.0)

            # Weight = (1 / accuracy) * exp(-age / tau)
            weight = (1.0 / acc) * math.exp(-age_sec / self.tau_decay_seconds)
            total_weight += weight
            weighted_speed_sum += weight * obs.speed_kmh

        if total_weight <= 0.0:
            return historical_speed_kmh or baseline_free_speed_kmh

        rep_speed = weighted_speed_sum / total_weight

        # Sample size blending: when samples are few (< 3), blend with baseline
        sample_count = len(observations)
        baseline = historical_speed_kmh or baseline_free_speed_kmh
        alpha = min(1.0, sample_count / 3.0)
        final_speed = (alpha * rep_speed) + ((1.0 - alpha) * baseline)
        return round(max(0.0, final_speed), 1)

    def classify_congestion(
        self,
        live_speed_kmh: float,
        free_speed_kmh: float,
    ) -> tuple[float, CongestionLevel]:
        """Classify congestion into 5 tiers based on speed ratio."""
        baseline = max(free_speed_kmh, 5.0)
        speed_ratio = round(live_speed_kmh / baseline, 2)

        if speed_ratio >= 0.80:
            level = CongestionLevel.FREE
        elif speed_ratio >= 0.60:
            level = CongestionLevel.MODERATE
        elif speed_ratio >= 0.40:
            level = CongestionLevel.HEAVY
        elif speed_ratio >= 0.20:
            level = CongestionLevel.SEVERE
        else:
            level = CongestionLevel.JAM

        return speed_ratio, level

    def calculate_confidence(
        self,
        observations: list[GPSObservationCreate],
        reference_time: datetime | None = None,
    ) -> float:
        """Compute normalized confidence score (0.05 to 0.99) based on sample count, accuracy, and freshness."""
        if not observations:
            return 0.10

        now = reference_time or datetime.now(UTC)
        sample_count = len(observations)

        # 1. Sample count factor (asymptotes at ~8 samples)
        sample_factor = min(1.0, sample_count / 8.0)

        # 2. Average accuracy factor
        accuracies = [
            obs.accuracy_m if obs.accuracy_m is not None else 15.0
            for obs in observations
        ]
        avg_acc = sum(accuracies) / len(accuracies)
        acc_factor = max(0.3, 1.0 - (min(avg_acc, 80.0) / 100.0))

        # 3. Freshness factor
        ages = [
            max(
                0.0,
                (
                    now
                    - (
                        obs.timestamp
                        if obs.timestamp.tzinfo
                        else obs.timestamp.replace(tzinfo=UTC)
                    )
                ).total_seconds(),
            )
            for obs in observations
        ]
        min_age = min(ages)
        freshness_factor = max(0.2, math.exp(-min_age / 180.0))

        # 4. Variance consistency factor
        if sample_count > 1:
            speeds = [obs.speed_kmh for obs in observations]
            variance = statistics.pvariance(speeds)
            var_factor = max(0.5, 1.0 - (min(math.sqrt(variance), 40.0) / 60.0))
        else:
            var_factor = 0.70

        confidence = sample_factor * acc_factor * freshness_factor * var_factor
        # Clamp to [0.05, 0.99]
        return round(min(0.99, max(0.05, confidence)), 2)

    def aggregate_segment_observations(
        self,
        road_id: str,
        observations: list[GPSObservationCreate],
        baseline_free_speed_kmh: float,
        historical_speed_kmh: float | None = None,
        source: str = "navigation",
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        """Full aggregation pipeline for a grouped set of segment observations."""
        now = reference_time or datetime.now(UTC)
        filtered = self.filter_outliers(observations, reference_time=now)
        speed = self.calculate_representative_speed(
            filtered,
            baseline_free_speed_kmh=baseline_free_speed_kmh,
            historical_speed_kmh=historical_speed_kmh,
            reference_time=now,
        )
        ratio, level = self.classify_congestion(speed, baseline_free_speed_kmh)
        confidence = self.calculate_confidence(filtered, reference_time=now)

        return {
            "road_id": road_id,
            "timestamp": now,
            "live_speed_kmh": speed,
            "free_speed_kmh": baseline_free_speed_kmh,
            "speed_ratio": ratio,
            "congestion_level": level.value,
            "sample_count": len(filtered),
            "confidence": confidence,
            "source": source,
        }
