import json
import logging
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.schemas.map_tiles import LayerMetadata

logger = logging.getLogger(__name__)

LAYER_ALIASES: dict[str, str] = {
    "state_boundary": "states",
    "district_boundary": "districts",
    "rail_networks": "railways",
    "waterbody_line": "waterways",
    "waterbody_polygon": "waterbodies",
    "road_networks": "roads",
    "points_of_interest": "pois",
    "places_name": "places",
    "building_footprints": "buildings",
}


class LayerMappingsDict(dict[str, dict[str, Any]]):
    """Dictionary supporting transparent alias lookup while iterating only canonical layers."""

    def __getitem__(self, key: str) -> dict[str, Any]:
        return super().__getitem__(LAYER_ALIASES.get(key, key))

    def get(self, key: str, default: Any = None) -> Any:
        return super().get(LAYER_ALIASES.get(key, key), default)

    def __contains__(self, key: object) -> bool:
        return super().__contains__(key) or (
            isinstance(key, str) and key in LAYER_ALIASES
        )


_CANONICAL_LAYERS: dict[str, dict[str, Any]] = {
    "states": {
        "table": "state_boundary",
        "description": "State and Union Territory boundaries of India",
        "minzoom": 0,
        "maxzoom": 14,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "state": "String",
            "country": "String",
            "shape_area": "Number",
            "shape_length": "Number",
        },
    },
    "districts": {
        "table": "district_boundary",
        "description": "District administrative boundaries",
        "minzoom": 8,
        "maxzoom": 16,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "district": "String",
            "state_ut": "String",
            "shape_area": "Number",
            "shape_length": "Number",
        },
    },
    "railways": {
        "table": "rail_networks",
        "description": "Railway tracks and lines",
        "minzoom": 8,
        "maxzoom": 22,
        "geom_type": "MULTILINESTRING",
        "fields": {
            "id": "Number",
            "rail_id": "String",
            "name": "String",
            "class": "String",
            "bridge": "String",
            "tunnel": "String",
        },
    },
    "waterways": {
        "table": "waterbody_line",
        "description": "Linear waterways, rivers, and streams",
        "minzoom": 5,
        "maxzoom": 22,
        "geom_type": "MULTILINESTRING",
        "fields": {
            "id": "Number",
            "osm_id": "String",
            "name": "String",
            "fclass": "String",
            "width": "Number",
        },
    },
    "waterbodies": {
        "table": "waterbody_polygon",
        "description": "Areal waterbodies, lakes, and reservoirs",
        "minzoom": 5,
        "maxzoom": 22,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "osm_id": "String",
            "name": "String",
            "fclass": "String",
            "area_sq_m": "Number",
        },
    },
    "transport_areas": {
        "table": "transport_areas",
        "description": "Transportation hubs, depots, and terminals",
        "minzoom": 6,
        "maxzoom": 22,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "source_object_id": "Number",
            "name": "String",
            "fclass": "String",
            "area_sq_m": "Number",
        },
    },
    "lulc": {
        "table": "lulc",
        "description": "Land use and land cover classification zones",
        "minzoom": 3,
        "maxzoom": 22,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "name": "String",
            "lulc_class": "String",
            "lulc_type": "String",
            "state_code": "String",
        },
    },
    "roads": {
        "table": "road_networks",
        "description": "Road network edges with classification and routing attributes",
        "minzoom": 4,
        "maxzoom": 22,
        "geom_type": "MULTILINESTRING",
        "fields": {
            "id": "Number",
            "road_id": "String",
            "road_class": "String",
            "road_name": "String",
            "oneway": "String",
            "max_speed_kmh": "Number",
            "ref": "String",
            "surface": "String",
        },
    },
    "pois": {
        "table": "points_of_interest",
        "description": "Points of interest including amenities, dining, healthcare, transport",
        "minzoom": 11,
        "maxzoom": 22,
        "geom_type": "POINT",
        "fields": {
            "id": "Number",
            "name": "String",
            "type": "String",
            "category": "String",
            "place_name": "String",
            "place_type": "String",
            "category_group": "String",
            "min_zoom": "Number",
            "display_on_map": "Boolean",
            "priority": "Number",
        },
    },
    "places": {
        "table": "places_name",
        "description": "City, town, and village settlement place names",
        "minzoom": 4,
        "maxzoom": 22,
        "geom_type": "POINT",
        "fields": {
            "id": "Number",
            "text": "String",
            "roman": "String",
            "gujarati": "String",
            "feature": "String",
            "state_code": "String",
        },
    },
    "buildings": {
        "table": "building_footprints",
        "description": "Building footprints with area, perimeter, and usage classification",
        "minzoom": 14,
        "maxzoom": 22,
        "geom_type": "MULTIPOLYGON",
        "fields": {
            "id": "Number",
            "building_usage": "String",
            "building_type": "String",
            "area_sq_m": "Number",
            "perimeter_m": "Number",
            "state_code": "String",
        },
    },
}

for _cfg in _CANONICAL_LAYERS.values():
    _cfg["name"] = _cfg["table"]
    _cfg["properties"] = list(_cfg["fields"].keys())

LAYER_MAPPINGS = LayerMappingsDict(_CANONICAL_LAYERS)


def get_simplification_tolerance(z: int) -> float:
    """Return Douglas-Peucker simplification tolerance in degrees for EPSG:4326."""
    for max_z, tol in ((4, 0.02), (6, 0.008), (8, 0.002), (10, 0.0005)):
        if z <= max_z:
            return tol
    return 0.0


def _build_geom_expression(layer_key: str, tol: float) -> str:
    """Build geometry expression applying boundary extraction and simplification."""
    if layer_key in ("pois", "points_of_interest", "places", "places_name"):
        return "t.geom"
    is_border = layer_key in ("states", "districts")
    if tol > 0:
        if is_border:
            return f"ST_Boundary(ST_Simplify(t.geom, {tol}))"
        return f"ST_Simplify(t.geom, {tol})"
    if is_border:
        return "ST_Boundary(t.geom)"
    return "t.geom"


def _build_filter_clause(layer_key: str, z: int) -> str:
    """Apply zoom-level spatial and attribute optimizations for high-density layers as per Google-like specification."""
    if layer_key in ("waterways", "waterbody_line"):
        if z <= 6:
            return "AND (t.fclass IN ('river', 'major_river') OR t.width >= 20)"
        if z < 11:
            return "AND (t.fclass IS NULL OR t.fclass NOT IN ('stream', 'canal', 'drain', 'ditch'))"
        if z < 14:
            return "AND (t.fclass IS NULL OR t.fclass NOT IN ('drain', 'ditch'))"
        return ""

    if layer_key in ("waterbodies", "waterbody_polygon"):
        if z <= 6:
            return "AND ST_Area(t.geom) > 0.001"
        if z <= 8:
            return "AND ST_Area(t.geom) > 0.00005"
        if z < 14:
            return "AND ST_Area(t.geom) > 0.000005"
        return ""

    if layer_key == "transport_areas":
        if z < 10:
            return "AND t.fclass IN ('airport', 'aerodrome')"
        return ""

    if layer_key in ("roads", "road_networks"):
        clauses = ["AND (t.status IS NULL OR t.status != 'inactive')"]
        if z <= 5:
            clauses.append(
                "AND t.road_class IN ('motorway', 'motorway_link', 'trunk', 'trunk_link', 'expressway', 'national_highway')"
            )
        elif z == 6:
            clauses.append(
                "AND t.road_class IN ('motorway', 'motorway_link', 'trunk', 'trunk_link', 'expressway', 'national_highway', 'primary', 'primary_link', 'state_highway')"
            )
        elif z < 10:
            clauses.append(
                "AND t.road_class IN ('motorway', 'motorway_link', 'trunk', 'trunk_link', 'expressway', 'national_highway', 'primary', 'primary_link', 'state_highway', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link')"
            )
        elif z < 12:
            clauses.append(
                "AND (t.road_class IS NULL OR t.road_class NOT IN ('service', 'track', 'path', 'footway', 'cycleway', 'pedestrian', 'steps', 'residential', 'living_street'))"
            )
        elif z < 13:
            clauses.append(
                "AND (t.road_class IS NULL OR t.road_class NOT IN ('service', 'track', 'path', 'footway', 'cycleway', 'pedestrian', 'steps', 'residential', 'living_street'))"
            )
        elif z < 14:
            clauses.append(
                "AND (t.road_class IS NULL OR t.road_class NOT IN ('service', 'track', 'path', 'footway', 'cycleway', 'pedestrian', 'steps'))"
            )
        elif z < 16:
            clauses.append(
                "AND (t.road_class IS NULL OR t.road_class NOT IN ('track', 'path', 'footway', 'cycleway', 'pedestrian', 'steps'))"
            )
        return " ".join(clauses)

    if layer_key in ("pois", "points_of_interest"):
        if z < 11:
            return "AND 1=0"
        if z < 13:
            return "AND (t.category IN ('transport', 'healthcare') OR t.type IN ('Airport', 'Hospital', 'hospital', 'Railway Station'))"
        if z < 15:
            return "AND (t.category IN ('transport', 'healthcare', 'finance', 'leisure', 'education') OR t.type IN ('Bank', 'Hotel', 'Shopping mall', 'College', 'University'))"
        return ""

    if layer_key in ("places", "places_name"):
        if z < 6:
            return "AND t.feature IN ('DISTRICT HEADQUARTER', 'CITY')"
        if z < 9:
            return "AND t.feature IN ('DISTRICT HEADQUARTER', 'CITY', 'TOWN', 'SUB DIVISION/TAHSIL/TALUQ HEADQUARTER', 'ADMINISTRATIVE NAME')"
        if z < 12:
            return "AND (t.feature IS NULL OR t.feature NOT IN ('CANAL', 'DRAIN', 'RIVER', 'RESERVE FOREST PROTECTED OTHERS', 'RESERVE FOREST PROTECTED', 'RAILWAY BRANCH NAME', 'Level 35', 'Level 10', 'Level 7', 'Level 13', 'Level 37', 'Level 54', 'Level 5', 'Level 50', 'Level 32', 'Level 20', 'Level 9', 'Level 11', 'Level 6', 'Level 4', 'Level 38'))"
        return "AND (t.feature IS NULL OR t.feature NOT IN ('CANAL', 'DRAIN', 'RIVER'))"

    if layer_key in ("buildings", "building_footprints"):
        if z < 15:
            return "AND (t.area_sq_m IS NULL OR t.area_sq_m >= 100)"
        return ""

    return ""


def _build_props_sql(layer_key: str, cfg: dict[str, Any]) -> str:
    """Build column projection SQL, supporting aliases for backward compatibility."""
    if layer_key in ("pois", "points_of_interest"):
        return (
            't."id", t."name", t."type", t."category", '
            't."name" AS place_name, t."type" AS place_type, t."category" AS category_group, '
            't."min_zoom", t."display_on_map", t."priority"'
        )
    return ", ".join(f't."{p}"' for p in cfg["properties"])


def _build_mvt_geom_sql(
    geom_expr: str, props_str: str, table: str, filter_clause: str
) -> str:
    return f"""
        SELECT ST_AsMVTGeom(
            ST_Transform({geom_expr}, 3857),
            bounds.tile_geom_3857,
            4096, 64, true
        ) AS geom, {props_str}
        FROM "{table}" t, bounds
        WHERE t.geom && bounds.query_geom_4326
          AND ST_Intersects(t.geom, bounds.query_geom_4326)
          {filter_clause}
    """


class MapTileRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_mvt_tile(self, layer_key: str, z: int, x: int, y: int) -> bytes:
        cfg = LAYER_MAPPINGS.get(layer_key)
        if not cfg or z < cfg["minzoom"] or z > cfg["maxzoom"]:
            return b""

        table = cfg["table"]
        props_str = _build_props_sql(layer_key, cfg)
        tol = get_simplification_tolerance(z)
        geom_expr = _build_geom_expression(layer_key, tol)
        filter_clause = _build_filter_clause(layer_key, z)

        query = text(
            f"""
            WITH bounds AS (
                SELECT ST_TileEnvelope(:z, :x, :y) AS tile_geom_3857,
                       ST_Transform(ST_TileEnvelope(:z, :x, :y, margin => 0.015625), 4326) AS query_geom_4326
            ),
            mvtgeom AS (
                {_build_mvt_geom_sql(geom_expr, props_str, table, filter_clause)}
            )
            SELECT COALESCE(ST_AsMVT(mvtgeom.*, :layer_name, 4096, 'geom'), ''::bytea)
            FROM mvtgeom;
            """
        )

        result = await self.db.execute(
            query,
            {
                "z": z,
                "x": x,
                "y": y,
                "layer_name": cfg["name"],
            },
        )

        tile_bytes = result.scalar()
        return bytes(tile_bytes) if tile_bytes else b""

    async def get_composite_mvt_tile(self, z: int, x: int, y: int) -> bytes:
        active_layers = [
            k for k, v in LAYER_MAPPINGS.items() if v["minzoom"] <= z <= v["maxzoom"]
        ]
        if not active_layers:
            return b""

        tol = get_simplification_tolerance(z)
        cte_defs: list[str] = []
        select_parts: list[str] = []

        for k in active_layers:
            cfg = LAYER_MAPPINGS[k]
            table = cfg["table"]
            props_str = _build_props_sql(k, cfg)
            geom_expr = _build_geom_expression(k, tol)
            filter_clause = _build_filter_clause(k, z)

            cte_defs.append(
                f"""
                layer_{k} AS (
                    {_build_mvt_geom_sql(geom_expr, props_str, table, filter_clause)}
                ),
                mvt_{k} AS (
                    SELECT COALESCE(ST_AsMVT(layer_{k}.*, '{cfg["name"]}', 4096, 'geom'), ''::bytea) AS tile
                    FROM layer_{k}
                )
                """
            )
            select_parts.append(f"(SELECT tile FROM mvt_{k})")

        combined_select = " || ".join(select_parts)
        combined_sql = f"""
        WITH bounds AS (
            SELECT ST_TileEnvelope(:z, :x, :y) AS tile_geom_3857,
                   ST_Transform(ST_TileEnvelope(:z, :x, :y, margin => 0.015625), 4326) AS query_geom_4326
        ),
        {", ".join(cte_defs)}
        SELECT {combined_select} AS full_tile;
        """

        try:
            result = await self.db.execute(text(combined_sql), {"z": z, "x": x, "y": y})
            tile_bytes = result.scalar()
            return bytes(tile_bytes) if tile_bytes else b""
        except Exception:  # noqa: BLE001
            mvt_parts: list[bytes] = []
            for key in active_layers:
                tile = await self.get_mvt_tile(key, z, x, y)
                if tile:
                    mvt_parts.append(tile)
            return b"".join(mvt_parts)

    async def get_mvt_watermark_tile(self, z: int, x: int, y: int) -> bytes:
        query = text(
            """
            WITH bounds AS (
                SELECT ST_TileEnvelope(:z, :x, :y) AS geom_3857
            ),
            geom_calc AS (
                SELECT
                    geom_3857,
                    ST_XMin(geom_3857) AS xmin,
                    ST_YMin(geom_3857) AS ymin,
                    ST_YMax(geom_3857) AS ymax,
                    (ST_XMax(geom_3857) - ST_XMin(geom_3857)) AS width,
                    (ST_YMax(geom_3857) - ST_YMin(geom_3857)) AS height
                FROM bounds
            ),
            wm_lines AS (
                SELECT
                    ST_AsMVTGeom(
                        ST_MakeLine(
                            ST_Point(xmin + i * width * 0.35, ymin),
                            ST_Point(xmin + (i + 1) * width * 0.35, ymax)
                        ),
                        geom_3857,
                        4096,
                        64,
                        true
                    ) AS geom,
                    'API KEY REQUIRED' AS text
                FROM geom_calc, generate_series(-2, 3) AS i
            ),
            wm_points AS (
                SELECT
                    ST_AsMVTGeom(
                        ST_Point(
                            xmin + (i + 0.5) * width * 0.35,
                            ymin + 0.5 * height
                        ),
                        geom_3857,
                        4096,
                        64,
                        true
                    ) AS geom,
                    'API KEY REQUIRED' AS text
                FROM geom_calc, generate_series(-2, 3) AS i
            ),
            combined_wm AS (
                SELECT geom, text FROM wm_lines
                UNION ALL
                SELECT geom, text FROM wm_points
            )
            SELECT COALESCE(ST_AsMVT(combined_wm.*, 'watermark', 4096, 'geom'), ''::bytea)
            FROM combined_wm;
            """
        )
        try:
            result = await self.db.execute(query, {"z": z, "x": x, "y": y})
            tile_bytes = result.scalar()
            return bytes(tile_bytes) if tile_bytes else b""
        except Exception as e:  # noqa: BLE001
            logger.warning(
                f"Failed to generate MVT watermark tile: {e}",
                extra={"z": z, "x": x, "y": y},
            )
            return b""

    async def get_layer_geojson(
        self,
        layer_key: str,
        bbox: tuple[float, float, float, float] | None = None,
        state_code: str | None = None,
        simplify: float | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Fetch GeoJSON FeatureCollection with bounding-box filtering and simplification."""
        cfg = LAYER_MAPPINGS.get(layer_key)
        if not cfg:
            return {"type": "FeatureCollection", "features": []}
        table = cfg["table"]
        props_str = ", ".join(f"'{p}', t.\"{p}\"" for p in cfg["properties"])
        geom_expr = "t.geom"
        if simplify and simplify > 0.0:
            geom_expr = f"ST_SimplifyPreserveTopology(t.geom, {float(simplify)})"
        where_clauses = ["t.geom IS NOT NULL"]
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if bbox:
            where_clauses.append(
                "t.geom && ST_MakeEnvelope(:min_lng, :min_lat, :max_lng, :max_lat, 4326)"
            )
            where_clauses.append(
                "ST_Intersects(t.geom, ST_MakeEnvelope(:min_lng, :min_lat, :max_lng, :max_lat, 4326))"
            )
            params.update(
                {
                    "min_lng": bbox[0],
                    "min_lat": bbox[1],
                    "max_lng": bbox[2],
                    "max_lat": bbox[3],
                }
            )
        if state_code:
            if "state_code" in cfg["properties"]:
                where_clauses.append("t.state_code = :state_code")
                params["state_code"] = state_code.upper()
            elif "state_ut" in cfg["properties"]:
                where_clauses.append("t.state_ut ILIKE :state_pattern")
                params["state_pattern"] = f"%{state_code}%"
            elif "state" in cfg["properties"]:
                where_clauses.append("t.state ILIKE :state_pattern")
                params["state_pattern"] = f"%{state_code}%"
        where_sql = " AND ".join(where_clauses)
        query = text(
            f"""
            SELECT jsonb_build_object(
                'type', 'FeatureCollection',
                'features', COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'type', 'Feature',
                            'id', t.id,
                            'geometry', ST_AsGeoJSON({geom_expr})::jsonb,
                            'properties', jsonb_build_object({props_str})
                        )
                    ),
                    '[]'::jsonb
                )
            )
            FROM (
                SELECT *
                FROM "{table}" t
                WHERE {where_sql}
                ORDER BY t.id
                LIMIT :limit OFFSET :offset
            ) t;
        """
        )
        result = await self.db.execute(query, params)
        data = result.scalar()
        if isinstance(data, str):
            parsed = json.loads(data)
            return (
                cast(dict[str, Any], parsed)
                if isinstance(parsed, dict)
                else {"type": "FeatureCollection", "features": []}
            )
        return (
            data
            if isinstance(data, dict)
            else {"type": "FeatureCollection", "features": []}
        )

    async def get_layers_catalog(self) -> list[LayerMetadata]:
        """Return catalog of all supported layers with live row counts."""
        catalog: list[LayerMetadata] = []
        for key, cfg in LAYER_MAPPINGS.items():
            table = cfg["table"]
            try:
                cnt_res = await self.db.execute(text(f'SELECT count(*) FROM "{table}"'))
                cnt = cnt_res.scalar() or 0
            except Exception:  # noqa: BLE001
                cnt = 0
            catalog.append(
                LayerMetadata(
                    layer_key=key,
                    table_name=table,
                    description=cfg["description"],
                    geometry_type=cfg["geom_type"],
                    feature_count=cnt,
                    minzoom=cfg["minzoom"],
                    maxzoom=cfg["maxzoom"],
                    bounds=[68.1, 6.7, 97.4, 35.5],
                    fields=cfg["fields"],
                )
            )
        return catalog
