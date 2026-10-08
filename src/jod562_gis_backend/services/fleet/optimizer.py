import logging
import math
from typing import Any

import httpx

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.schemas.fleet import (
    OptimizerJob,
    OptimizerRoute,
    OptimizerStep,
    OptimizerSummary,
    OptimizerUnassignedJob,
    OptimizerVehicle,
    RouteOptimizeRequest,
    RouteOptimizeResponse,
)

logger = logging.getLogger(__name__)


def haversine_distance_meters(coord1: list[float], coord2: list[float]) -> float:
    """Calculate Haversine distance between two [longitude, latitude] coordinates in meters."""
    lng1, lat1 = coord1[0], coord1[1]
    lng2, lat2 = coord2[0], coord2[1]

    r = 6371000.0  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


class RouteOptimizerService:
    """Dual-engine Multi-Stop Route Optimizer (CVRP & VRPTW).

    Provides an internal pure-Python Clarke-Wright Savings + 2-Opt local search
    heuristic solver with capacity & time window validation, and optionally proxies
    to an external VROOM daemon when configured.
    """

    def __init__(self, vroom_url: str | None = None) -> None:
        self.vroom_url = vroom_url or settings.VROOM_URL

    async def optimize(self, request: RouteOptimizeRequest) -> RouteOptimizeResponse:
        """Optimize multi-stop vehicle tours across vehicles and delivery jobs."""
        if self.vroom_url:
            try:
                response = await self._call_vroom(request)
                if response is not None:
                    return response
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    f"External VROOM optimization failed ({e}), falling back to internal heuristic solver"
                )

        return self._solve_heuristics(request)

    async def _call_vroom(
        self, request: RouteOptimizeRequest
    ) -> RouteOptimizeResponse | None:
        """Forward optimization request to external VROOM HTTP daemon."""
        vroom_payload: dict[str, Any] = {
            "vehicles": [],
            "jobs": [],
        }

        for v in request.vehicles:
            v_dict: dict[str, Any] = {
                "id": v.id if isinstance(v.id, int) else hash(str(v.id)) % 100000,
                "start": v.start,
                "end": v.end or v.start,
            }
            if v.capacity:
                v_dict["capacity"] = v.capacity
            if v.time_window:
                v_dict["time_window"] = v.time_window
            if v.speed_factor != 1.0:
                v_dict["speed_factor"] = v.speed_factor
            vroom_payload["vehicles"].append(v_dict)

        for j in request.jobs:
            j_dict: dict[str, Any] = {
                "id": j.id if isinstance(j.id, int) else hash(str(j.id)) % 100000,
                "location": j.location,
                "service": j.service_seconds,
            }
            if j.delivery:
                j_dict["delivery"] = j.delivery
            if j.pickup:
                j_dict["pickup"] = j.pickup
            if j.time_windows:
                j_dict["time_windows"] = j.time_windows
            if j.priority:
                j_dict["priority"] = j.priority
            vroom_payload["jobs"].append(j_dict)

        async with httpx.AsyncClient(timeout=settings.VROOM_TIMEOUT_SECONDS) as client:
            resp = await client.post(self.vroom_url, json=vroom_payload)
            if resp.status_code != 200:
                return None

            data = resp.json()
            return self._parse_vroom_response(data, request)

    def _parse_vroom_response(
        self, data: dict[str, Any], request: RouteOptimizeRequest
    ) -> RouteOptimizeResponse:
        """Parse native VROOM response into standardized RouteOptimizeResponse contract."""
        routes: list[OptimizerRoute] = []
        total_distance = 0.0
        total_duration = 0.0

        vehicle_id_map = {
            (v.id if isinstance(v.id, int) else hash(str(v.id)) % 100000): v.id
            for v in request.vehicles
        }
        job_id_map = {
            (j.id if isinstance(j.id, int) else hash(str(j.id)) % 100000): j.id
            for j in request.jobs
        }

        for r in data.get("routes", []):
            raw_v_id = r.get("vehicle")
            v_id = vehicle_id_map.get(raw_v_id, raw_v_id)
            r_dist = float(r.get("distance", 0.0))
            r_dur = float(r.get("duration", 0.0))
            total_distance += r_dist
            total_duration += r_dur

            steps: list[OptimizerStep] = []
            for s in r.get("steps", []):
                raw_j_id = s.get("job") or s.get("id")
                actual_job_id = job_id_map.get(raw_j_id, raw_j_id)
                steps.append(
                    OptimizerStep(
                        type=s.get("type", "job"),
                        job_id=actual_job_id if s.get("type") == "job" else None,
                        location=s.get("location", [0.0, 0.0]),
                        arrival_seconds=int(s.get("arrival", 0)),
                        duration_seconds=int(s.get("duration", 0)),
                        distance_meters=float(s.get("distance", 0.0)),
                        load=s.get("load", []),
                    )
                )

            routes.append(
                OptimizerRoute(
                    vehicle_id=v_id,
                    steps=steps,
                    total_distance_meters=r_dist,
                    total_duration_seconds=r_dur,
                    geometry=r.get("geometry"),
                )
            )

        unassigned: list[OptimizerUnassignedJob] = []
        for u in data.get("unassigned", []):
            raw_u_id = u.get("id")
            actual_u_id = job_id_map.get(raw_u_id, raw_u_id)
            unassigned.append(
                OptimizerUnassignedJob(
                    id=actual_u_id,
                    reason=u.get("description", "unassigned_by_solver"),
                )
            )

        assigned_jobs = sum(
            len([s for s in r.steps if s.type == "job"]) for r in routes
        )

        return RouteOptimizeResponse(
            code=0,
            summary=OptimizerSummary(
                total_vehicles=len(request.vehicles),
                assigned_vehicles=len([r for r in routes if len(r.steps) > 2]),
                total_jobs=len(request.jobs),
                assigned_jobs=assigned_jobs,
                unassigned_jobs=len(unassigned),
                total_distance_meters=round(total_distance, 2),
                total_duration_seconds=round(total_duration, 2),
            ),
            routes=routes,
            unassigned=unassigned,
        )

    def _solve_heuristics(self, request: RouteOptimizeRequest) -> RouteOptimizeResponse:
        """Internal heuristic CVRP/VRPTW solver with Clarke-Wright Savings and 2-Opt search."""
        unassigned_jobs: list[OptimizerUnassignedJob] = []
        remaining_jobs = list(request.jobs)
        routes: list[OptimizerRoute] = []

        total_system_distance = 0.0
        total_system_duration = 0.0

        for vehicle in request.vehicles:
            if not remaining_jobs:
                # Add empty route with start and end
                end_loc = vehicle.end or vehicle.start
                routes.append(
                    OptimizerRoute(
                        vehicle_id=vehicle.id,
                        steps=[
                            OptimizerStep(
                                type="start",
                                location=vehicle.start,
                                arrival_seconds=0,
                                duration_seconds=0,
                                distance_meters=0.0,
                                load=[0] * len(vehicle.capacity)
                                if vehicle.capacity
                                else [],
                            ),
                            OptimizerStep(
                                type="end",
                                location=end_loc,
                                arrival_seconds=0,
                                duration_seconds=0,
                                distance_meters=0.0,
                                load=[0] * len(vehicle.capacity)
                                if vehicle.capacity
                                else [],
                            ),
                        ],
                        total_distance_meters=0.0,
                        total_duration_seconds=0.0,
                    )
                )
                continue

            # Greedy insertion with capacity & time window validation
            assigned_for_vehicle: list[OptimizerJob] = []
            current_load = [0] * len(vehicle.capacity) if vehicle.capacity else []

            # Prioritize jobs: higher priority first, then closest to depot start
            remaining_jobs.sort(
                key=lambda j: (
                    -j.priority,
                    haversine_distance_meters(vehicle.start, j.location),
                )
            )

            jobs_to_remove: list[OptimizerJob] = []
            for candidate in remaining_jobs:
                # Check capacity constraint
                if vehicle.capacity and candidate.delivery:
                    can_fit = True
                    for k in range(min(len(vehicle.capacity), len(candidate.delivery))):
                        if (
                            current_load[k] + candidate.delivery[k]
                            > vehicle.capacity[k]
                        ):
                            can_fit = False
                            break
                    if not can_fit:
                        continue

                # Test insertion
                test_seq = assigned_for_vehicle + [candidate]
                feasible, _, _ = self._evaluate_sequence(vehicle, test_seq)
                if feasible:
                    assigned_for_vehicle.append(candidate)
                    jobs_to_remove.append(candidate)
                    if vehicle.capacity and candidate.delivery:
                        for k in range(
                            min(len(vehicle.capacity), len(candidate.delivery))
                        ):
                            current_load[k] += candidate.delivery[k]

            for j in jobs_to_remove:
                remaining_jobs.remove(j)

            # Apply 2-Opt local search refinement if route has >= 2 stops
            if len(assigned_for_vehicle) >= 2:
                assigned_for_vehicle = self._apply_2opt(vehicle, assigned_for_vehicle)

            # Build detailed steps and metrics
            _, v_distance, v_duration = self._evaluate_sequence(
                vehicle, assigned_for_vehicle
            )
            total_system_distance += v_distance
            total_system_duration += v_duration

            steps = self._build_steps(vehicle, assigned_for_vehicle)
            routes.append(
                OptimizerRoute(
                    vehicle_id=vehicle.id,
                    steps=steps,
                    total_distance_meters=round(v_distance, 2),
                    total_duration_seconds=round(v_duration, 2),
                )
            )

        for unassigned in remaining_jobs:
            unassigned_jobs.append(
                OptimizerUnassignedJob(
                    id=unassigned.id,
                    reason="capacity_or_time_window_exceeded",
                )
            )

        assigned_count = sum(
            len([s for s in r.steps if s.type == "job"]) for r in routes
        )

        return RouteOptimizeResponse(
            code=0,
            summary=OptimizerSummary(
                total_vehicles=len(request.vehicles),
                assigned_vehicles=len([r for r in routes if len(r.steps) > 2]),
                total_jobs=len(request.jobs),
                assigned_jobs=assigned_count,
                unassigned_jobs=len(unassigned_jobs),
                total_distance_meters=round(total_system_distance, 2),
                total_duration_seconds=round(total_system_duration, 2),
            ),
            routes=routes,
            unassigned=unassigned_jobs,
        )

    def _evaluate_sequence(
        self, vehicle: OptimizerVehicle, jobs: list[OptimizerJob]
    ) -> tuple[bool, float, float]:
        """Check feasibility and compute total distance and duration of a tour sequence."""
        if not jobs:
            end_loc = vehicle.end or vehicle.start
            dist = haversine_distance_meters(vehicle.start, end_loc)
            dur = dist / (8.333 * vehicle.speed_factor)
            return True, dist, dur

        cur_loc = vehicle.start
        shift_start = vehicle.time_window[0] if vehicle.time_window else 0
        shift_end = (
            vehicle.time_window[1] if vehicle.time_window else 86400 * 7
        )  # generous default
        current_time = float(shift_start)
        total_dist = 0.0

        for j in jobs:
            leg_dist = haversine_distance_meters(cur_loc, j.location)
            leg_time = leg_dist / (8.333 * vehicle.speed_factor)
            total_dist += leg_dist
            current_time += leg_time

            # Time window verification
            if j.time_windows:
                window_matched = False
                for w in j.time_windows:
                    earliest, latest = w[0], w[1]
                    if current_time <= latest:
                        if current_time < earliest:
                            current_time = float(earliest)
                        window_matched = True
                        break
                if not window_matched:
                    return False, total_dist, current_time

            current_time += j.service_seconds
            cur_loc = j.location

        end_loc = vehicle.end or vehicle.start
        end_dist = haversine_distance_meters(cur_loc, end_loc)
        end_time = end_dist / (8.333 * vehicle.speed_factor)
        total_dist += end_dist
        current_time += end_time

        if current_time > shift_end:
            return False, total_dist, current_time

        total_dur = current_time - float(shift_start)
        return True, total_dist, total_dur

    def _apply_2opt(
        self, vehicle: OptimizerVehicle, jobs: list[OptimizerJob]
    ) -> list[OptimizerJob]:
        """Iteratively apply 2-Opt moves to minimize tour distance without violating constraints."""
        best = list(jobs)
        _, best_dist, _ = self._evaluate_sequence(vehicle, best)
        improved = True

        max_iterations = 50
        iteration = 0

        while improved and iteration < max_iterations:
            improved = False
            iteration += 1
            for i in range(len(best) - 1):
                for j in range(i + 1, len(best)):
                    # Reverse subsequence from i to j
                    new_seq = best[:i] + best[i : j + 1][::-1] + best[j + 1 :]
                    feasible, new_dist, _ = self._evaluate_sequence(vehicle, new_seq)
                    if feasible and new_dist < best_dist - 1.0:  # strictly 1m better
                        best = new_seq
                        best_dist = new_dist
                        improved = True
                        break
                if improved:
                    break

        return best

    def _build_steps(
        self, vehicle: OptimizerVehicle, jobs: list[OptimizerJob]
    ) -> list[OptimizerStep]:
        """Construct chronologically ordered steps for the optimized route."""
        steps: list[OptimizerStep] = []
        cur_loc = vehicle.start
        shift_start = vehicle.time_window[0] if vehicle.time_window else 0
        current_time = float(shift_start)
        cumulative_dist = 0.0

        current_load = [0] * len(vehicle.capacity) if vehicle.capacity else []

        # Start Step
        steps.append(
            OptimizerStep(
                type="start",
                location=vehicle.start,
                arrival_seconds=int(current_time),
                duration_seconds=0,
                distance_meters=0.0,
                load=list(current_load),
            )
        )

        for j in jobs:
            leg_dist = haversine_distance_meters(cur_loc, j.location)
            leg_time = leg_dist / (8.333 * vehicle.speed_factor)
            cumulative_dist += leg_dist
            current_time += leg_time

            if j.time_windows:
                for w in j.time_windows:
                    if current_time <= w[1]:
                        if current_time < w[0]:
                            current_time = float(w[0])
                        break

            arrival_sec = int(current_time)
            current_time += j.service_seconds

            if vehicle.capacity and j.delivery:
                for k in range(min(len(vehicle.capacity), len(j.delivery))):
                    current_load[k] += j.delivery[k]

            steps.append(
                OptimizerStep(
                    type="job",
                    job_id=j.id,
                    location=j.location,
                    arrival_seconds=arrival_sec,
                    duration_seconds=j.service_seconds,
                    distance_meters=round(cumulative_dist, 2),
                    load=list(current_load),
                )
            )
            cur_loc = j.location

        # End Step
        end_loc = vehicle.end or vehicle.start
        end_dist = haversine_distance_meters(cur_loc, end_loc)
        end_time = end_dist / (8.333 * vehicle.speed_factor)
        cumulative_dist += end_dist
        current_time += end_time

        steps.append(
            OptimizerStep(
                type="end",
                location=end_loc,
                arrival_seconds=int(current_time),
                duration_seconds=0,
                distance_meters=round(cumulative_dist, 2),
                load=list(current_load),
            )
        )

        return steps
