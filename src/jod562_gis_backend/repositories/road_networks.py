import inspect
import logging
from typing import Any

from geoalchemy2.shape import to_shape
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.transportation import (
    RoadNetwork,
    TurnRestrictionRulePolygon,
)
from jod562_gis_backend.repositories.base import BaseRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import NearestRoadResponse

logger = logging.getLogger(__name__)


class RoadNetworkRepository(BaseRepository):
    """Data Access Layer for PostGIS road network geometries and restriction overlays."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session=session)

    async def find_nearest_road(
        self,
        lng: float,
        lat: float,
        radius_meters: float = 100.0,
    ) -> NearestRoadResponse | None:
        """Snap a point coordinate to the closest road network edge within radius_meters."""
        point_geom = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
        point_3857 = func.ST_Transform(point_geom, 3857)
        geom_3857 = func.ST_Transform(RoadNetwork.geom, 3857)

        closest_pt = func.ST_ClosestPoint(RoadNetwork.geom, point_geom)
        dist_expr = func.ST_Distance(geom_3857, point_3857)

        query = (
            select(
                RoadNetwork,
                func.ST_X(closest_pt).label("snapped_lng"),
                func.ST_Y(closest_pt).label("snapped_lat"),
                dist_expr.label("distance_m"),
            )
            .where(func.ST_DWithin(geom_3857, point_3857, radius_meters))
            .order_by(dist_expr.asc())
            .limit(1)
        )

        result = await self.session.execute(query)
        row = result.first()
        if not row:
            return None

        road, snapped_lng, snapped_lat, distance_m = row

        return NearestRoadResponse(
            snapped_coordinate=Coordinate(lat=snapped_lat, lng=snapped_lng),
            distance_meters=round(float(distance_m), 2),
            road_id=road.road_id or str(road.id),
            road_name=road.road_name,
            road_class=road.road_class,
            speed_limit_kmh=road.max_speed_kmh,
            surface=road.surface,
            oneway=road.oneway,
            access=road.access,
        )

    async def get_road_by_id(self, road_id: str) -> RoadNetwork | None:
        """Retrieve road attributes by unique road identifier."""
        query = select(RoadNetwork).where(RoadNetwork.road_id == road_id).limit(1)
        result = await self.session.execute(query)
        scalars_call = result.scalars() if hasattr(result, "scalars") else None
        if scalars_call and hasattr(scalars_call, "first"):
            first_val = scalars_call.first()
            return await first_val if inspect.isawaitable(first_val) else first_val
        return None

    async def find_active_truck_restrictions(
        self,
        corridor_coords: list[Coordinate],
        vehicle_height_m: float | None = None,
        vehicle_weight_tons: float | None = None,
        current_time_str: str | None = None,
    ) -> list[list[list[float]]]:
        """Find active restriction polygons along the route corridor to pass to Valhalla exclude_polygons.

        Returns coordinates in [[[lon, lat], ...]] format expected by Valhalla.
        """
        if len(corridor_coords) < 2:
            return []

        # Construct corridor line in WGS84
        point_elements = [f"{coord.lng} {coord.lat}" for coord in corridor_coords]
        wkt_line = f"LINESTRING({', '.join(point_elements)})"
        corridor_geom = func.ST_SetSRID(func.ST_GeomFromText(wkt_line), 4326)

        # Buffer corridor by 2000m (2km) to capture relevant nearby restriction zones
        corridor_3857 = func.ST_Transform(corridor_geom, 3857)
        buffered_corridor = func.ST_Transform(
            func.ST_Buffer(corridor_3857, 2000.0), 4326
        )

        query = (
            select(TurnRestrictionRulePolygon)
            .where(TurnRestrictionRulePolygon.status == "active")
            .where(
                func.ST_Intersects(TurnRestrictionRulePolygon.geom, buffered_corridor)
            )
        )

        result = await self.session.execute(query)
        scalars_call = result.scalars() if hasattr(result, "scalars") else None
        if scalars_call and hasattr(scalars_call, "all"):
            all_val = scalars_call.all()
            restrictions = await all_val if inspect.isawaitable(all_val) else all_val
        else:
            restrictions = []

        exclude_polygons: list[list[list[float]]] = []

        for rule in restrictions:
            # Check time-of-day window if specified
            if (
                rule.time_from
                and rule.time_to
                and current_time_str
                and not (rule.time_from <= current_time_str <= rule.time_to)
            ):
                continue

            # Convert MULTIPOLYGON to GeoJSON coordinate rings
            try:
                shape = to_shape(rule.geom)
                if shape.geom_type == "Polygon":
                    ring = [
                        [round(x, 6), round(y, 6)] for x, y in shape.exterior.coords
                    ]
                    exclude_polygons.append(ring)
                elif shape.geom_type == "MultiPolygon":
                    for poly in shape.geoms:
                        ring = [
                            [round(x, 6), round(y, 6)] for x, y in poly.exterior.coords
                        ]
                        exclude_polygons.append(ring)
            except (ValueError, TypeError, AttributeError) as exc:
                logger.warning(
                    "Failed to parse restriction polygon %s: %s", rule.id, exc
                )

        return exclude_polygons

    async def find_campus_outbound_gate(
        self,
        lng: float,
        lat: float,
        radius_degrees: float = 0.0006,
    ) -> dict[str, Any] | None:
        """Find the physical exit gate intersection between an internal campus service road

        and the adjacent public road network within ~65m, allowing vehicles starting inside
        parking lots or campuses to exit cleanly without navigating counter-intuitive
        one-way internal building loops.
        """
        from sqlalchemy import text

        query = text("""
            WITH origin_pt AS (
                SELECT ST_SetSRID(ST_MakePoint(:lng, :lat), 4326) AS geom
            ),
            nearby_service_roads AS (
                SELECT r.road_name, r.geom
                FROM road_networks r, origin_pt o
                WHERE r.road_class = 'service'
                  AND ST_DWithin(r.geom, o.geom, :radius)
            ),
            connecting_public_roads AS (
                SELECT p.road_name, p.geom
                FROM road_networks p, origin_pt o
                WHERE p.road_class != 'service'
                  AND ST_DWithin(p.geom, o.geom, :radius * 2.0)
            )
            SELECT
                s.road_name as service_name,
                p.road_name as public_name,
                ST_X(ST_ClosestPoint(ST_Intersection(s.geom, p.geom), o.geom)) as gate_lng,
                ST_Y(ST_ClosestPoint(ST_Intersection(s.geom, p.geom), o.geom)) as gate_lat,
                ST_Distance(
                    ST_Transform(o.geom, 3857),
                    ST_Transform(ST_ClosestPoint(ST_Intersection(s.geom, p.geom), o.geom), 3857)
                ) as dist_to_gate
            FROM nearby_service_roads s
            CROSS JOIN connecting_public_roads p
            CROSS JOIN origin_pt o
            WHERE ST_Intersects(s.geom, p.geom)
            ORDER BY dist_to_gate ASC
            LIMIT 1
        """)

        try:
            result = await self.session.execute(
                query, {"lng": lng, "lat": lat, "radius": radius_degrees}
            )
            row = result.first()
            if not row:
                return None

            return {
                "service_name": row[0] or "Campus Internal Road",
                "public_name": row[1] or "Public Road",
                "gate_lng": float(row[2]),
                "gate_lat": float(row[3]),
                "dist_to_gate": float(row[4]),
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Could not resolve campus outbound gate for (%s, %s): %s", lng, lat, exc
            )
            return None


__all__ = ["RoadNetworkRepository"]
