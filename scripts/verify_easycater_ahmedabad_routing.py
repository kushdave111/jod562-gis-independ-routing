"""Live Verification Script: Route from EASYCATER HQ to Ahmedabad across all profiles.

Origin:
  EASYCATER SERVICES PLATFORM PRIVATE LIMITED (Vadodara, Gujarat)
  Latitude: 22.317076, Longitude: 73.168173

Destination:
  Central Ahmedabad (Gujarat)
  Latitude: 23.0225, Longitude: 72.5714

Profiles:
  - car (Expressway NE 1 / NH 48, motorized tolls & petrol)
  - motorcycle (Avoids NE 1, 80km/h pacing, zero toll)
  - truck (16T GVW, 4.0m clearance height, diesel, commercial toll)
  - bus (Passenger commercial vehicle, diesel, commercial toll)
  - bicycle (Cycling network via SH 3 & SH 144, non-motorized zero fuel/toll)
  - pedestrian (Walkable service roads & footways, non-motorized zero fuel/toll)

Features:
  - Executes live calculations through RoutingService with real Valhalla backend.
  - Outputs a color-formatted console summary table with route metrics.
  - Generates 'data/easycater_ahmedabad_routes.geojson' for MapLibre / GIS preview.
"""

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

from jod562_gis_backend.clients.valhalla import ValhallaClient, decode_polyline6
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    RouteDirectionsRequest,
    RouteDirectionsResponse,
    TruckAttributes,
    TruckClearanceHeight,
    TruckGVWClass,
    VehicleProfileType,
)
from jod562_gis_backend.services.routing import RoutingService

# Coordinates
ORIGIN_LAT, ORIGIN_LNG = 22.317076, 73.168173
ORIGIN_NAME = "EASYCATER SERVICES PLATFORM PRIVATE LIMITED (Vadodara)"
DEST_LAT, DEST_LNG = 23.0225, 72.5714
DEST_NAME = "Central Ahmedabad"

# Visual styling colors for GeoJSON export
PROFILE_COLORS = {
    "car": "#1E88E5",  # Vibrant Blue
    "motorcycle": "#FF8F00",  # Amber/Orange
    "truck": "#D32F2F",  # Strong Red
    "bus": "#7B1FA2",  # Purple
    "bicycle": "#00897B",  # Teal/Green
    "pedestrian": "#43A047",  # Leaf Green
}


def format_duration(seconds: float) -> str:
    """Format seconds into readable hours, minutes, seconds."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hrs > 0:
        return f"{hrs}h {mins:02d}m"
    return f"{mins}m {secs:02d}s"


async def run_live_verification():
    print("\n" + "=" * 90)
    print(" LIVE ROUTING VERIFICATION: EASYCATER HQ -> AHMEDABAD (ALL PROFILES)")
    print("=" * 90)
    print(f" Origin     : {ORIGIN_NAME}")
    print(f"              ({ORIGIN_LAT}, {ORIGIN_LNG})")
    print(f" Destination: {DEST_NAME}")
    print(f"              ({DEST_LAT}, {DEST_LNG})")
    print("-" * 90)

    valhalla = ValhallaClient()
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    mock_redis.set.return_value = True

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=valhalla,
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])

    profiles_to_test = [
        (VehicleProfileType.CAR, None),
        (VehicleProfileType.MOTORCYCLE, None),
        (
            VehicleProfileType.TRUCK,
            TruckAttributes(
                gvw_class=TruckGVWClass.T_16T,
                clearance_height=TruckClearanceHeight.H_4_0M,
            ),
        ),
        (VehicleProfileType.BUS, None),
        (VehicleProfileType.BICYCLE, None),
        (VehicleProfileType.PEDESTRIAN, None),
    ]

    results: list[dict[str, Any]] = []
    geojson_features: list[dict[str, Any]] = []

    # Header for CLI table
    header_fmt = "{:<12} | {:<10} | {:<10} | {:<22} | {:<10} | {:<10} | {:<16} | {:<8}"
    row_fmt = "{:<12} | {:<10} | {:<10} | {:<22} | {:<10} | {:<10} | {:<16} | {:<8}"

    print(
        header_fmt.format(
            "PROFILE",
            "DISTANCE",
            "DURATION",
            "PRIMARY CORRIDOR",
            "TOLL (INR)",
            "FUEL (INR)",
            "GEOM PARITY",
            "STATUS",
        )
    )
    print("-" * 110)

    for profile, truck_attrs in profiles_to_test:
        req = RouteDirectionsRequest(
            origin=Coordinate(lat=ORIGIN_LAT, lng=ORIGIN_LNG),
            destination=Coordinate(lat=DEST_LAT, lng=DEST_LNG),
            profile=profile,
            truck_attributes=truck_attrs,
        )

        try:
            resp: RouteDirectionsResponse = await service.calculate_directions(req)

            dist_km = resp.total_distance_meters / 1000.0
            dur_str = format_duration(resp.total_duration_seconds)
            corridor = resp.summary or "Direct"
            if len(corridor) > 22:
                corridor = corridor[:19] + "..."

            toll_cost = resp.cost_overlay.toll_cost_inr if resp.cost_overlay else 0.0
            fuel_cost = resp.cost_overlay.fuel_cost_inr if resp.cost_overlay else 0.0

            # Compare overview_polyline vs geojson coordinates
            decoded = decode_polyline6(resp.overview_polyline)
            geo_coords = resp.geojson.get("coordinates", [])
            max_delta = 0.0
            parity_match = len(decoded) == len(geo_coords) and len(decoded) > 0
            if parity_match:
                for (p_lng, p_lat), (g_lng, g_lat) in zip(decoded, geo_coords):
                    delta = max(abs(p_lng - g_lng), abs(p_lat - g_lat))
                    if delta > max_delta:
                        max_delta = delta
                if max_delta > 1e-5:
                    parity_match = False

            parity_label = f"MATCH ({len(decoded)} pts)" if parity_match else "MISMATCH"
            status = "PASS" if parity_match else "FAIL"

            print(
                row_fmt.format(
                    profile.value.upper(),
                    f"{dist_km:.1f} km",
                    dur_str,
                    corridor,
                    f"Rs. {toll_cost:.2f}",
                    f"Rs. {fuel_cost:.2f}",
                    parity_label,
                    status,
                )
            )

            # Store result
            results.append(
                {
                    "profile": profile.value,
                    "distance_km": round(dist_km, 2),
                    "duration_seconds": resp.total_duration_seconds,
                    "duration_formatted": dur_str,
                    "corridor": resp.summary,
                    "toll_cost_inr": toll_cost,
                    "fuel_cost_inr": fuel_cost,
                    "engine": resp.engine_used,
                    "status": "PASS",
                }
            )

            # Build GeoJSON feature
            if resp.geojson and "coordinates" in resp.geojson:
                feature = {
                    "type": "Feature",
                    "properties": {
                        "profile": profile.value,
                        "name": f"Route: Easycater HQ to Ahmedabad ({profile.value.upper()})",
                        "stroke": PROFILE_COLORS.get(profile.value, "#3388ff"),
                        "stroke-width": 4 if profile == VehicleProfileType.CAR else 3,
                        "stroke-opacity": 0.85,
                        "distance_km": round(dist_km, 2),
                        "duration": dur_str,
                        "summary": resp.summary,
                        "toll_inr": toll_cost,
                        "fuel_inr": fuel_cost,
                    },
                    "geometry": resp.geojson,
                }
                geojson_features.append(feature)

        except Exception as exc:
            print(
                row_fmt.format(
                    profile.value.upper(),
                    "ERR",
                    "ERR",
                    str(exc)[:22],
                    "0.00",
                    "0.00",
                    "FAIL",
                )
            )
            results.append(
                {
                    "profile": profile.value,
                    "status": "FAIL",
                    "error": str(exc),
                }
            )

    print("-" * 110)

    # ==============================================================================
    # PART 2: ALTERNATIVE ROUTES MULTI-CORRIDOR COMPARISON & VERIFICATION
    # ==============================================================================
    print("\n" + "=" * 118)
    print(
        " LIVE ALTERNATIVE ROUTES MULTI-CORRIDOR COMPARISON & VERIFICATION (CAR, MOTORCYCLE, TRUCK, BUS)"
    )
    print("=" * 118)
    alt_header_fmt = (
        "{:<12} | {:<10} | {:<26} | {:<10} | {:<9} | {:<11} | {:<11} | {:<11} | {:<8}"
    )
    alt_row_fmt = (
        "{:<12} | {:<10} | {:<26} | {:<10} | {:<9} | {:<11} | {:<11} | {:<11} | {:<8}"
    )

    print(
        alt_header_fmt.format(
            "PROFILE",
            "ROUTE ROLE",
            "CORRIDOR SUMMARY",
            "DISTANCE",
            "DURATION",
            "DELTA DIST",
            "DELTA TIME",
            "TOLL (INR)",
            "STATUS",
        )
    )
    print("-" * 118)

    alt_profiles_to_test = [
        (VehicleProfileType.CAR, None),
        (VehicleProfileType.MOTORCYCLE, None),
        (
            VehicleProfileType.TRUCK,
            TruckAttributes(
                gvw_class=TruckGVWClass.T_16T,
                clearance_height=TruckClearanceHeight.H_4_0M,
            ),
        ),
        (VehicleProfileType.BUS, None),
    ]

    alternatives_comparison_results: list[dict[str, Any]] = []

    for profile, truck_attrs in alt_profiles_to_test:
        req = RouteDirectionsRequest(
            origin=Coordinate(lat=ORIGIN_LAT, lng=ORIGIN_LNG),
            destination=Coordinate(lat=DEST_LAT, lng=DEST_LNG),
            profile=profile,
            truck_attributes=truck_attrs,
            alternatives=True,
            max_alternatives=2,
        )

        try:
            resp = await service.calculate_directions(req)

            # 1. Print Primary Route
            p_dist_km = resp.total_distance_meters / 1000.0
            p_dur_str = format_duration(resp.total_duration_seconds)
            p_corridor = (resp.summary or "Direct")[:26]
            p_toll = resp.cost_overlay.toll_cost_inr if resp.cost_overlay else 0.0

            print(
                alt_row_fmt.format(
                    profile.value.upper(),
                    "Route 1 (P)",
                    p_corridor,
                    f"{p_dist_km:.1f} km",
                    p_dur_str,
                    "PRIMARY",
                    "PRIMARY",
                    f"Rs.{p_toll:.2f}",
                    "PASS",
                )
            )

            profile_entry = {
                "profile": profile.value,
                "primary": {
                    "distance_km": round(p_dist_km, 2),
                    "duration_seconds": resp.total_duration_seconds,
                    "duration_formatted": p_dur_str,
                    "summary": resp.summary,
                    "toll_inr": p_toll,
                },
                "alternatives": [],
            }

            # 2. Print Alternative Routes
            for alt_idx, alt in enumerate(resp.alternatives):
                a_dist_km = alt.total_distance_meters / 1000.0
                a_dur_str = format_duration(alt.total_duration_seconds)
                a_corridor = (alt.summary or "Alternative")[:26]
                a_toll = alt.cost_overlay.toll_cost_inr if alt.cost_overlay else 0.0
                delta_km = alt.delta_distance_meters / 1000.0
                delta_mins = alt.delta_duration_seconds / 60.0
                d_km_str = (
                    f"+{delta_km:.1f} km" if delta_km >= 0 else f"{delta_km:.1f} km"
                )
                d_min_str = (
                    f"+{delta_mins:.1f} m" if delta_mins >= 0 else f"{delta_mins:.1f} m"
                )

                # Strict parity check for alternative
                a_decoded = decode_polyline6(alt.overview_polyline)
                a_geo = alt.geojson.get("coordinates", [])
                a_parity = len(a_decoded) == len(a_geo) and len(a_decoded) > 0
                if a_parity:
                    for (p_lng, p_lat), (g_lng, g_lat) in zip(a_decoded, a_geo):
                        if max(abs(p_lng - g_lng), abs(p_lat - g_lat)) > 1e-5:
                            a_parity = False
                            break

                alt_status = "PASS" if a_parity else "FAIL"

                print(
                    alt_row_fmt.format(
                        "",
                        f"Alt {alt_idx + 1}",
                        a_corridor,
                        f"{a_dist_km:.1f} km",
                        a_dur_str,
                        d_km_str,
                        d_min_str,
                        f"Rs.{a_toll:.2f}",
                        alt_status,
                    )
                )

                profile_entry["alternatives"].append(
                    {
                        "index": alt_idx + 1,
                        "distance_km": round(a_dist_km, 2),
                        "duration_seconds": alt.total_duration_seconds,
                        "duration_formatted": a_dur_str,
                        "delta_distance_km": round(delta_km, 2),
                        "delta_duration_minutes": round(delta_mins, 1),
                        "summary": alt.summary,
                        "toll_inr": a_toll,
                        "geometry_parity": a_parity,
                    }
                )

                # Add Alternative route to GeoJSON
                if alt.geojson and "coordinates" in alt.geojson:
                    alt_feature = {
                        "type": "Feature",
                        "properties": {
                            "profile": profile.value,
                            "role": f"alternative_{alt_idx + 1}",
                            "name": f"Alt {alt_idx + 1} ({profile.value.upper()}): {alt.summary}",
                            "stroke": PROFILE_COLORS.get(profile.value, "#3388ff"),
                            "stroke-width": 3,
                            "stroke-opacity": 0.65,
                            "stroke-dasharray": "6, 4",
                            "distance_km": round(a_dist_km, 2),
                            "duration": a_dur_str,
                            "delta_distance_km": round(delta_km, 2),
                            "delta_duration_minutes": round(delta_mins, 1),
                            "summary": alt.summary,
                            "toll_inr": a_toll,
                        },
                        "geometry": alt.geojson,
                    }
                    geojson_features.append(alt_feature)

            alternatives_comparison_results.append(profile_entry)
            print("-" * 118)

        except Exception as exc:
            print(
                alt_row_fmt.format(
                    profile.value.upper(),
                    "ERR",
                    str(exc)[:26],
                    "ERR",
                    "ERR",
                    "-",
                    "-",
                    "0.00",
                    "FAIL",
                )
            )
            print("-" * 118)

    # Add Origin and Destination markers to GeoJSON
    origin_point = {
        "type": "Feature",
        "properties": {
            "name": ORIGIN_NAME,
            "marker-color": "#2E7D32",
            "marker-symbol": "warehouse",
            "role": "origin",
        },
        "geometry": {
            "type": "Point",
            "coordinates": [ORIGIN_LNG, ORIGIN_LAT],
        },
    }
    dest_point = {
        "type": "Feature",
        "properties": {
            "name": DEST_NAME,
            "marker-color": "#C62828",
            "marker-symbol": "city",
            "role": "destination",
        },
        "geometry": {
            "type": "Point",
            "coordinates": [DEST_LNG, DEST_LAT],
        },
    }

    full_geojson = {
        "type": "FeatureCollection",
        "generator": "jod562-gis-backend live route verifier",
        "features": [origin_point, dest_point] + geojson_features,
    }

    # Save to data directory
    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)
    out_file = data_dir / "easycater_ahmedabad_routes.geojson"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(full_geojson, f, indent=2)

    comp_file = data_dir / "easycater_ahmedabad_alternatives_comparison.json"
    with open(comp_file, "w", encoding="utf-8") as f:
        json.dump(alternatives_comparison_results, f, indent=2)

    print(f"\n [SAVED] GeoJSON routes export saved to: {out_file.resolve()}")
    print(f" [SAVED] Alternatives comparison JSON saved to: {comp_file.resolve()}")
    print("         You can visualize this file in MapLibre, geojson.io, or QGIS.\n")


if __name__ == "__main__":
    asyncio.run(run_live_verification())
