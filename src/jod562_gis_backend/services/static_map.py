import hashlib
import io
import json
import logging
import math
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends
from PIL import Image, ImageColor, ImageDraw
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.clients.valhalla import decode_polyline6
from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.static_map import (
    ParsedMarker,
    ParsedPath,
)
from jod562_gis_backend.services.base import BaseGISService

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATIC_SPRITES_DIR = STATIC_DIR / "sprites"
_SPRITE_DATA_CACHE: dict[int, tuple[dict[str, Any], Image.Image]] = {}


def _get_sprite_data(
    scale: int = 1,
) -> tuple[dict[str, Any], Image.Image] | tuple[None, None]:
    target_scale = 2 if scale == 2 else 1
    if target_scale in _SPRITE_DATA_CACHE:
        return _SPRITE_DATA_CACHE[target_scale]

    json_name = "sprite@2x.json" if target_scale == 2 else "sprite.json"
    img_name = "sprite@2x.png" if target_scale == 2 else "sprite.png"

    json_path = STATIC_SPRITES_DIR / json_name
    img_path = STATIC_SPRITES_DIR / img_name

    if not json_path.is_file():
        json_path = STATIC_DIR / json_name
    if not img_path.is_file():
        img_path = STATIC_DIR / img_name

    if not json_path.is_file():
        json_path = STATIC_SPRITES_DIR / "sprite.json"
        if not json_path.is_file():
            json_path = STATIC_DIR / "sprite.json"
    if not img_path.is_file():
        img_path = STATIC_SPRITES_DIR / "sprite.png"
        if not img_path.is_file():
            img_path = STATIC_DIR / "sprite.png"

    if not json_path.is_file() or not img_path.is_file():
        return None, None

    try:
        with open(json_path, encoding="utf-8") as f:
            data = json.load(f)
        img = Image.open(img_path).convert("RGBA")
        _SPRITE_DATA_CACHE[target_scale] = (data, img)
        return data, img
    except Exception as e:
        logger.warning(
            "Failed to load sprite assets (%s, %s): %s", json_name, img_name, e
        )
        return None, None


def _crop_sprite_icon(icon_name: str, scale: int = 1) -> Image.Image | None:
    data, sprite_sheet = _get_sprite_data(scale)
    if not data or not sprite_sheet:
        return None

    clean_name = icon_name.strip()
    entry = (
        data.get(clean_name)
        or data.get(f"pin-{clean_name}")
        or data.get(f"badge-{clean_name}")
        or data.get(clean_name.lower())
        or data.get(f"pin-{clean_name.lower()}")
        or data.get(f"badge-{clean_name.lower()}")
    )
    if not entry:
        return None

    x = entry.get("x", 0)
    y = entry.get("y", 0)
    w = entry.get("width", 0)
    h = entry.get("height", 0)
    if w <= 0 or h <= 0:
        return None

    return sprite_sheet.crop((x, y, x + w, y + h))


COLOR_MAP: dict[str, str] = {
    "red": "#ef4444",
    "blue": "#3b82f6",
    "green": "#10b981",
    "yellow": "#f59e0b",
    "orange": "#f97316",
    "purple": "#8b5cf6",
    "pink": "#ec4899",
    "cyan": "#06b6d4",
    "gray": "#6b7280",
    "black": "#111827",
    "white": "#ffffff",
}

THEME_PALETTES: dict[str, dict[str, Any]] = {
    "light": {
        "bg": (250, 248, 245),  # Warm off-white #FAF8F5
        "grid": (226, 232, 240),
        "water": (191, 219, 254),
        "park": (220, 252, 231),
        "road_secondary": (120, 124, 130),  # Dark casing #787C82
        "road_primary": (230, 222, 201),  # Pale sand #E6DEC9
        "border": (203, 213, 225),
        "text": (30, 41, 59),
        "badge_bg": (255, 255, 255, 220),
        "badge_text": (71, 85, 105),
    },
    "dark": {
        "bg": (15, 23, 42),
        "grid": (30, 41, 59),
        "water": (23, 37, 84),
        "park": (6, 78, 59),
        "road_secondary": (51, 65, 85),
        "road_primary": (56, 189, 248),
        "border": (51, 65, 85),
        "text": (241, 245, 249),
        "badge_bg": (15, 23, 42, 220),
        "badge_text": (203, 213, 225),
    },
    "satellite-hybrid": {
        "bg": (17, 24, 39),
        "grid": (31, 41, 55),
        "water": (12, 74, 110),
        "park": (4, 120, 87),
        "road_secondary": (75, 85, 99),
        "road_primary": (250, 204, 21),
        "border": (75, 85, 99),
        "text": (249, 250, 251),
        "badge_bg": (17, 24, 39, 220),
        "badge_text": (229, 231, 235),
    },
    "topo": {
        "bg": (254, 250, 224),
        "grid": (233, 216, 166),
        "water": (96, 165, 250),
        "park": (183, 228, 199),
        "road_secondary": (212, 163, 115),
        "road_primary": (231, 111, 81),
        "border": (212, 163, 115),
        "text": (40, 54, 24),
        "badge_bg": (254, 250, 224, 220),
        "badge_text": (96, 108, 56),
    },
}


def parse_color(color_str: str, default: str = "#3b82f6") -> tuple[int, int, int, int]:
    """Parse color from named color, hex code (with/without # or 0x), and optional alpha."""
    clean = color_str.strip().lower()
    if clean in COLOR_MAP:
        clean = COLOR_MAP[clean]

    if clean.startswith("0x"):
        clean = "#" + clean[2:]

    if not clean.startswith("#"):
        clean = "#" + clean

    # Handle 8-digit hex (#RRGGBBAA)
    if len(clean) == 9:
        try:
            r = int(clean[1:3], 16)
            g = int(clean[3:5], 16)
            b = int(clean[5:7], 16)
            a = int(clean[7:9], 16)
            return (r, g, b, a)
        except ValueError:
            pass

    try:
        rgb = ImageColor.getrgb(clean)
        if len(rgb) == 3:
            return (rgb[0], rgb[1], rgb[2], 255)
        return (rgb[0], rgb[1], rgb[2], rgb[3])
    except ValueError:
        rgb_def = ImageColor.getrgb(default)
        return (rgb_def[0], rgb_def[1], rgb_def[2], 255)


def lat_lng_to_world_coords(lat: float, lng: float, zoom: int) -> tuple[float, float]:
    """Convert WGS84 (lat, lng) to Web Mercator pixel coordinates at zoom level."""
    lat_clamped = max(min(lat, 85.05112878), -85.05112878)
    lat_rad = math.radians(lat_clamped)
    n = 2.0**zoom
    x = (lng + 180.0) / 360.0 * 256.0 * n
    y = (
        (1.0 - math.log(math.tan(lat_rad) + (1.0 / math.cos(lat_rad))) / math.pi)
        / 2.0
        * 256.0
        * n
    )
    return x, y


def world_coords_to_lat_lng(x: float, y: float, zoom: int) -> tuple[float, float]:
    """Convert Web Mercator pixel coordinates at zoom level to WGS84 (lat, lng)."""
    n = 2.0**zoom
    lng = x / (256.0 * n) * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / (256.0 * n))))
    lat = math.degrees(lat_rad)
    return lat, lng


def decode_polyline5(encoded: str) -> list[list[float]]:
    """Decode standard 1e5 precision Google polyline into [lon, lat] pairs."""
    coords: list[list[float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)

    while index < length:
        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += delta_lat

        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += delta_lng

        coords.append([round(lng * 1e-5, 5), round(lat * 1e-5, 5)])

    return coords


class StaticMapService(BaseGISService):
    """High-performance server-side static map image renderer with PostGIS layers and Redis caching."""

    def __init__(self, db: AsyncSession, redis: Redis) -> None:
        super().__init__(db=db, redis=redis)
        self.settings = get_settings()

    def parse_markers(self, raw_markers: list[str]) -> list[ParsedMarker]:
        """Parse multiple markers parameters supporting standard Google Maps formatting:
        e.g. 'color:red|label:A|size:mid|28.6139,77.2090' or '28.6139,77.2090'
        """
        parsed: list[ParsedMarker] = []
        for raw in raw_markers:
            tokens = [t.strip() for t in raw.split("|") if t.strip()]
            color = "#ef4444"
            size = "mid"
            label = None
            icon = None
            coords: list[Coordinate] = []

            for token in tokens:
                token_lower = token.lower()
                if token_lower.startswith("color:"):
                    color = token[6:].strip()
                elif token_lower.startswith("size:"):
                    size = token_lower[5:].strip()
                elif token_lower.startswith("label:"):
                    label = token[6:].strip()[:1].upper()
                elif token_lower.startswith("icon:"):
                    icon = token[5:].strip()
                else:
                    # Attempt coordinate parse (lat,lng)
                    parts = token.split(",")
                    if len(parts) == 2:
                        try:
                            lat = float(parts[0].strip())
                            lng = float(parts[1].strip())
                            if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
                                coords.append(Coordinate(lat=lat, lng=lng))
                        except ValueError:
                            pass

            for coord in coords:
                parsed.append(
                    ParsedMarker(
                        coordinate=coord,
                        color=color,
                        size=size,
                        label=label,
                        icon=icon,
                    )
                )

        return parsed

    def parse_paths(self, raw_paths: list[str]) -> list[ParsedPath]:
        """Parse multiple path parameters supporting color, weight, fillcolor, coordinates, or encoded polylines."""
        parsed_paths: list[ParsedPath] = []
        for raw in raw_paths:
            tokens = [t.strip() for t in raw.split("|") if t.strip()]
            weight = 4
            color = "#3b82f6"
            fillcolor = None
            coords: list[Coordinate] = []

            for token in tokens:
                token_lower = token.lower()
                if token_lower.startswith("weight:"):
                    try:
                        weight = max(1, min(20, int(token[7:].strip())))
                    except ValueError:
                        pass
                elif token_lower.startswith("color:"):
                    color = token[6:].strip()
                elif token_lower.startswith("fillcolor:"):
                    fillcolor = token[10:].strip()
                elif token.startswith("enc:"):
                    enc_str = token[4:].strip()
                    # Try polyline6 then polyline5
                    try:
                        pts = decode_polyline6(enc_str)
                    except Exception:
                        pts = []
                    if not pts or len(pts) < 2:
                        try:
                            pts = decode_polyline5(enc_str)
                        except Exception:
                            pts = []
                    for pt in pts:
                        coords.append(Coordinate(lat=pt[1], lng=pt[0]))
                else:
                    parts = token.split(",")
                    if len(parts) == 2:
                        try:
                            lat = float(parts[0].strip())
                            lng = float(parts[1].strip())
                            if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
                                coords.append(Coordinate(lat=lat, lng=lng))
                        except ValueError:
                            pass

            if len(coords) >= 2:
                parsed_paths.append(
                    ParsedPath(
                        coordinates=coords,
                        weight=weight,
                        color=color,
                        fillcolor=fillcolor,
                    )
                )

        return parsed_paths

    def calculate_auto_viewport(
        self,
        center_str: str | None,
        zoom: int | None,
        width: int,
        height: int,
        markers: list[ParsedMarker],
        paths: list[ParsedPath],
    ) -> tuple[Coordinate, int]:
        """Auto-frame center and zoom based on markers/paths if omitted by caller."""
        # 1. If explicit center is given
        if center_str:
            parts = center_str.split(",")
            try:
                lat = float(parts[0].strip())
                lng = float(parts[1].strip())
                return Coordinate(lat=lat, lng=lng), zoom if zoom is not None else 12
            except ValueError, IndexError:
                pass

        # 2. Collect all points to fit
        all_coords: list[Coordinate] = [m.coordinate for m in markers]
        for p in paths:
            all_coords.extend(p.coordinates)

        if not all_coords:
            # Default to New Delhi if empty
            return Coordinate(
                lat=28.6139, lng=77.2090
            ), zoom if zoom is not None else 12

        if len(all_coords) == 1:
            return all_coords[0], zoom if zoom is not None else 14

        # Calculate bounding box
        min_lat = min(c.lat for c in all_coords)
        max_lat = max(c.lat for c in all_coords)
        min_lng = min(c.lng for c in all_coords)
        max_lng = max(c.lng for c in all_coords)

        center_lat = (min_lat + max_lat) / 2.0
        center_lng = (min_lng + max_lng) / 2.0

        if zoom is not None:
            return Coordinate(lat=center_lat, lng=center_lng), zoom

        # Calculate ideal zoom fitting within image with 40px margin
        target_w = max(width - 80, 50)
        target_h = max(height - 80, 50)

        best_zoom = 14
        for z in range(18, 0, -1):
            x1, y1 = lat_lng_to_world_coords(max_lat, min_lng, z)
            x2, y2 = lat_lng_to_world_coords(min_lat, max_lng, z)
            span_w = abs(x2 - x1)
            span_h = abs(y2 - y1)
            if span_w <= target_w and span_h <= target_h:
                best_zoom = z
                break
        else:
            best_zoom = 1

        return Coordinate(lat=center_lat, lng=center_lng), best_zoom

    async def fetch_postgis_features_for_bbox(
        self, min_lat: float, min_lng: float, max_lat: float, max_lng: float
    ) -> list[dict[str, Any]]:
        """Fetch intersecting road networks and waterbodies from PostGIS within viewport."""
        features: list[dict[str, Any]] = []
        try:
            # Query simplified road lines intersecting bbox
            road_sql = text(
                """
                SELECT
                    ST_AsGeoJSON(ST_Simplify(geom, 0.0001)) AS geojson,
                    COALESCE(road_class, 'unclassified') AS road_class
                FROM road_networks
                WHERE geom && ST_MakeEnvelope(:min_lng, :min_lat, :max_lng, :max_lat, 4326)
                LIMIT 300;
                """
            )
            res = await self.db.execute(
                road_sql,
                {
                    "min_lng": min_lng,
                    "min_lat": min_lat,
                    "max_lng": max_lng,
                    "max_lat": max_lat,
                },
            )
            for row in res.fetchall():
                if row[0]:
                    try:
                        geom = json.loads(row[0])
                        features.append(
                            {
                                "type": "road",
                                "geom": geom,
                                "class": row[1],
                            }
                        )
                    except Exception:
                        pass
        except Exception as exc:
            logger.debug("PostGIS spatial feature query skipped/failed: %s", exc)

        return features

    def render_static_map(
        self,
        center: Coordinate,
        zoom: int,
        width: int,
        height: int,
        scale: int,
        style: str,
        img_format: str,
        markers: list[ParsedMarker],
        paths: list[ParsedPath],
        spatial_features: list[dict[str, Any]] | None = None,
    ) -> bytes:
        """Render complete static map snapshot using Pillow."""
        canvas_w = width * scale
        canvas_h = height * scale
        theme = THEME_PALETTES.get(style, THEME_PALETTES["light"])

        # 1. Base Image
        img = Image.new("RGBA", (canvas_w, canvas_h), theme["bg"])
        draw = ImageDraw.Draw(img, "RGBA")

        # World Mercator origin for top-left
        cx, cy = lat_lng_to_world_coords(center.lat, center.lng, zoom)
        origin_x = cx - (width / 2.0)
        origin_y = cy - (height / 2.0)

        def to_pixel(lat: float, lng: float) -> tuple[float, float]:
            x, y = lat_lng_to_world_coords(lat, lng, zoom)
            px = (x - origin_x) * scale
            py = (y - origin_y) * scale
            return px, py

        # 2. Draw Cartographic Background Grid
        grid_step = 64 * scale
        for x in range(0, canvas_w, grid_step):
            draw.line([(x, 0), (x, canvas_h)], fill=theme["grid"], width=1)
        for y in range(0, canvas_h, grid_step):
            draw.line([(0, y), (canvas_w, y)], fill=theme["grid"], width=1)

        # 3. Draw PostGIS Spatial Features (if available)
        if spatial_features:
            for feat in spatial_features:
                if feat.get("type") == "road":
                    coords_list = feat["geom"].get("coordinates", [])
                    if feat["geom"].get("type") == "LineString":
                        lines = [coords_list]
                    elif feat["geom"].get("type") == "MultiLineString":
                        lines = coords_list
                    else:
                        lines = []

                    is_primary = feat.get("class") in (
                        "motorway",
                        "trunk",
                        "primary",
                        "secondary",
                    )
                    road_color = (
                        theme["road_primary"] if is_primary else theme["road_secondary"]
                    )
                    road_width = (3 if is_primary else 1) * scale

                    for line in lines:
                        pts = [to_pixel(pt[1], pt[0]) for pt in line]
                        if len(pts) >= 2:
                            draw.line(pts, fill=road_color, width=road_width)

        # 4. Draw Path Overlays
        for path in paths:
            pts = [to_pixel(c.lat, c.lng) for c in path.coordinates]
            if len(pts) < 2:
                continue

            # Optional Polygon Fill
            if path.fillcolor and len(pts) >= 3:
                fill_rgba = parse_color(path.fillcolor)
                draw.polygon(pts, fill=fill_rgba)

            # Casing Outline
            line_rgba = parse_color(path.color)
            casing_rgba = (0, 0, 0, 180) if style != "dark" else (255, 255, 255, 180)
            casing_w = (path.weight + 2) * scale
            draw.line(pts, fill=casing_rgba, width=casing_w, joint="curve")

            # Main Center Stroke
            path_w = path.weight * scale
            draw.line(pts, fill=line_rgba, width=path_w, joint="curve")

        # 5. Draw Marker Pins
        pin_radius = 12 * scale
        pin_height = 28 * scale

        for marker in markers:
            mx, my = to_pixel(marker.coordinate.lat, marker.coordinate.lng)

            # Check if marker has a sprite icon
            sprite_icon = (
                _crop_sprite_icon(marker.icon, scale=scale) if marker.icon else None
            )
            if sprite_icon:
                iw, ih = sprite_icon.size
                # Marker Drop Shadow under pin tip
                draw.ellipse(
                    [
                        (mx - 8 * scale, my - 2 * scale),
                        (mx + 8 * scale, my + 4 * scale),
                    ],
                    fill=(0, 0, 0, 90),
                )
                paste_x = int(mx - iw / 2)
                paste_y = int(my - ih)
                img.paste(sprite_icon, (paste_x, paste_y), mask=sprite_icon)
                continue

            pin_color_rgba = parse_color(marker.color)

            # Marker Drop Shadow
            draw.ellipse(
                [
                    (mx - 8 * scale, my - 2 * scale),
                    (mx + 8 * scale, my + 4 * scale),
                ],
                fill=(0, 0, 0, 80),
            )

            # Teardrop Pin Path
            head_center_y = my - pin_height + pin_radius
            draw.polygon(
                [
                    (mx, my),
                    (mx - pin_radius * 0.75, head_center_y + pin_radius * 0.4),
                    (mx + pin_radius * 0.75, head_center_y + pin_radius * 0.4),
                ],
                fill=pin_color_rgba,
            )
            draw.ellipse(
                [
                    (mx - pin_radius, head_center_y - pin_radius),
                    (mx + pin_radius, head_center_y + pin_radius),
                ],
                fill=pin_color_rgba,
                outline=(255, 255, 255, 240),
                width=max(1, 2 * scale),
            )

            # Inner Label or White Circle Dot
            if marker.label:
                # Text Label
                draw.text(
                    (mx, head_center_y),
                    marker.label,
                    fill=(255, 255, 255, 255),
                    anchor="mm",
                )
            else:
                inner_r = 4 * scale
                draw.ellipse(
                    [
                        (mx - inner_r, head_center_y - inner_r),
                        (mx + inner_r, head_center_y + inner_r),
                    ],
                    fill=(255, 255, 255, 240),
                )

        # 6. Watermark Pill
        watermark_text = "© JOD562 / Easy-Cater GIS"
        wm_pad_x = 8 * scale
        wm_pad_y = 4 * scale
        wm_x2 = canvas_w - 10 * scale
        wm_y2 = canvas_h - 10 * scale
        wm_w = 145 * scale
        wm_h = 18 * scale
        wm_x1 = wm_x2 - wm_w
        wm_y1 = wm_y2 - wm_h

        draw.rounded_rectangle(
            [(wm_x1, wm_y1), (wm_x2, wm_y2)],
            radius=4 * scale,
            fill=theme["badge_bg"],
            outline=theme["border"],
            width=1,
        )
        draw.text(
            (wm_x1 + wm_pad_x, wm_y1 + wm_pad_y / 2),
            watermark_text,
            fill=theme["badge_text"],
        )

        # 7. Convert & Encode to Format
        output = io.BytesIO()
        fmt_clean = img_format.lower()
        if fmt_clean in ("jpg", "jpeg"):
            rgb_img = img.convert("RGB")
            rgb_img.save(output, format="JPEG", quality=90, optimize=True)
        elif fmt_clean == "webp":
            img.save(output, format="WEBP", quality=90)
        else:
            img.save(output, format="PNG", optimize=True)

        return output.getvalue()

    async def get_static_map(
        self,
        center_str: str | None,
        zoom: int | None,
        size_str: str,
        scale: int,
        format_str: str,
        style_str: str,
        markers_raw: list[str] | None,
        paths_raw: list[str] | None,
    ) -> tuple[bytes, str, str]:
        """Generate static map image with Redis cache lookup and ETag computation.
        Returns: (image_bytes, mime_type, etag)
        """
        # Validate dimensions
        parts = size_str.lower().split("x")
        try:
            width = max(100, min(2048, int(parts[0])))
            height = max(100, min(2048, int(parts[1])))
        except ValueError, IndexError:
            width, height = 600, 400

        scale = 2 if scale == 2 else 1
        markers = self.parse_markers(markers_raw or [])
        paths = self.parse_paths(paths_raw or [])

        # Auto-viewport calculation
        center, computed_zoom = self.calculate_auto_viewport(
            center_str, zoom, width, height, markers, paths
        )

        # Build stable cache key
        cache_dict = {
            "c": f"{center.lat:.6f},{center.lng:.6f}",
            "z": computed_zoom,
            "w": width,
            "h": height,
            "s": scale,
            "st": style_str,
            "f": format_str,
            "m": [m.model_dump() for m in markers],
            "p": [p.model_dump() for p in paths],
        }
        cache_raw = json.dumps(cache_dict, sort_keys=True)
        etag = f'"{hashlib.sha256(cache_raw.encode("utf-8")).hexdigest()[:16]}"'
        redis_cache_key = f"static_map:{etag.strip('"')}:{format_str}"

        # 1. Check Redis Cache
        if self.redis:
            try:
                cached_data = await self.redis.get(redis_cache_key)
                if cached_data:
                    cached_bytes = (
                        cached_data.encode("latin1")
                        if isinstance(cached_data, str)
                        else cached_data
                    )
                    mime = (
                        "image/jpeg"
                        if format_str in ("jpg", "jpeg")
                        else f"image/{format_str}"
                    )
                    return cached_bytes, mime, etag
            except Exception as e:
                logger.warning("Redis static map cache get error: %s", e)

        # 2. Fetch PostGIS features within viewport bounding box
        cx, cy = lat_lng_to_world_coords(center.lat, center.lng, computed_zoom)
        origin_x = cx - (width / 2.0)
        origin_y = cy - (height / 2.0)
        min_lat, min_lng = world_coords_to_lat_lng(
            origin_x, origin_y + height, computed_zoom
        )
        max_lat, max_lng = world_coords_to_lat_lng(
            origin_x + width, origin_y, computed_zoom
        )

        spatial_features = await self.fetch_postgis_features_for_bbox(
            min_lat=min_lat, min_lng=min_lng, max_lat=max_lat, max_lng=max_lng
        )

        # 3. Render Image with Pillow
        img_bytes = self.render_static_map(
            center=center,
            zoom=computed_zoom,
            width=width,
            height=height,
            scale=scale,
            style=style_str,
            img_format=format_str,
            markers=markers,
            paths=paths,
            spatial_features=spatial_features,
        )

        # 4. Cache in Redis (TTL: 86400 seconds)
        if self.redis:
            try:
                await self.redis.setex(redis_cache_key, 86400, img_bytes)
            except Exception as e:
                logger.warning("Redis static map cache set error: %s", e)

        mime = "image/jpeg" if format_str in ("jpg", "jpeg") else f"image/{format_str}"
        return img_bytes, mime, etag


def get_static_map_service(db: DbSessionDep, redis: RedisDep) -> StaticMapService:
    return StaticMapService(db=db, redis=redis)


StaticMapServiceDep = Annotated[StaticMapService, Depends(get_static_map_service)]
