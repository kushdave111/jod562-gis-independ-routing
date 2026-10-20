import math
from typing import Any

from jod562_gis_backend.repositories.traffic import TrafficRepository
from jod562_gis_backend.schemas.traffic import GPSObservationCreate


class MapMatcherService:
    """Multi-factor map-matching engine linking raw GPS observations to road network segments."""

    def __init__(
        self,
        traffic_repo: TrafficRepository,
        search_radius_meters: float = 50.0,
        sigma_distance: float = 20.0,
    ) -> None:
        self.repo = traffic_repo
        self.search_radius_meters = search_radius_meters
        self.sigma_distance = sigma_distance

    def compute_distance_score(self, distance_m: float) -> float:
        """Gaussian distance decay score: exp(-d^2 / (2 * sigma^2))."""
        if distance_m > self.search_radius_meters:
            return 0.0
        return math.exp(-(distance_m**2) / (2 * (self.sigma_distance**2)))

    def compute_heading_score(
        self,
        vehicle_heading: float | None,
        road_azimuth: float,
        oneway: str,
    ) -> float:
        """Calculate alignment between vehicle bearing and road azimuth (0.0 to 1.0).

        Honors one-way restrictions: opposite travel on one-way roads is penalized.
        """
        if vehicle_heading is None:
            return 0.8  # Neutral fallback when vehicle bearing is missing

        # Difference in degrees
        diff1 = abs(vehicle_heading - road_azimuth) % 360.0
        diff1 = min(diff1, 360.0 - diff1)

        is_oneway = oneway.lower() in ("yes", "true", "1")

        if is_oneway:
            # One-way road: must follow direction of road
            if diff1 > 90.0:
                return 0.05  # Severe penalty for driving against traffic on one-way
            return max(0.0, math.cos(math.radians(diff1)))

        # Two-way road: check both forward and reverse directions
        diff2 = abs(vehicle_heading - ((road_azimuth + 180.0) % 360.0)) % 360.0
        diff2 = min(diff2, 360.0 - diff2)
        min_diff = min(diff1, diff2)
        return max(0.0, math.cos(math.radians(min_diff)))

    async def match_observation(
        self,
        observation: GPSObservationCreate,
        previous_road_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Match a single GPS observation to the most probable road_id using multi-factor scoring."""
        candidates = await self.repo.find_candidate_roads_for_point(
            lng=observation.longitude,
            lat=observation.latitude,
            radius_meters=self.search_radius_meters,
        )
        if not candidates:
            return None

        best_candidate: dict[str, Any] | None = None
        best_score = -1.0

        for cand in candidates:
            dist_score = self.compute_distance_score(cand["distance_m"])
            heading_score = self.compute_heading_score(
                vehicle_heading=observation.heading,
                road_azimuth=cand["road_azimuth_deg"],
                oneway=cand["oneway"],
            )

            # Base composite score: 60% distance, 40% heading alignment
            composite_score = (0.60 * dist_score) + (0.40 * heading_score)

            # Continuity bonus if candidate matches previous point's road
            if previous_road_id and cand["road_id"] == previous_road_id:
                composite_score *= 1.25

            if composite_score > best_score:
                best_score = composite_score
                best_candidate = {**cand, "match_score": composite_score}

        # Gating threshold: reject matches with extremely low likelihood
        if best_candidate and best_score >= 0.20:
            return best_candidate

        return None

    async def match_batch(
        self,
        observations: list[GPSObservationCreate],
    ) -> list[tuple[GPSObservationCreate, dict[str, Any] | None]]:
        """Map-match a sequence of observations with trajectory tracking across devices."""
        # Group or track consecutive points per device_id
        device_last_road: dict[str, str] = {}
        matched_pairs: list[tuple[GPSObservationCreate, dict[str, Any] | None]] = []

        # Sort observations by timestamp to maintain trajectory order
        sorted_obs = sorted(observations, key=lambda x: x.timestamp)

        for obs in sorted_obs:
            prev_road = device_last_road.get(obs.device_id)
            match = await self.match_observation(obs, previous_road_id=prev_road)
            if match and match.get("road_id"):
                device_last_road[obs.device_id] = match["road_id"]
            matched_pairs.append((obs, match))

        return matched_pairs
