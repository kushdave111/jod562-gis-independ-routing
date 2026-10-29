import logging
import urllib.parse
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import Depends
from PIL import Image, ImageDraw, ImageFont
from redis.asyncio import Redis

from jod562_gis_backend.api.deps import RedisDep

logger = logging.getLogger(__name__)

STATIC_FONTS_DIR = Path(__file__).parent.parent / "static" / "fonts"

# Pre-allocated memory cache for instant responses
_IN_MEMORY_FONT_CACHE: dict[str, bytes] = {}


def _encode_varint(val: int) -> bytes:
    res = bytearray()
    while val >= 0x80:
        res.append((val & 0x7F) | 0x80)
        val >>= 7
    res.append(val & 0x7F)
    return bytes(res)


def _encode_zigzag(val: int) -> bytes:
    zz = (val << 1) ^ (val >> 31)
    return _encode_varint(zz)


def _encode_glyph(
    char_code: int, font: ImageFont.ImageFont | ImageFont.FreeTypeFont, padding: int = 3
) -> bytes:
    try:
        char = chr(char_code)
    except ValueError:
        return b""

    # Use 4x resolution for exact signed distance transform (SDF)
    scale = 4
    high_font = font
    font_path = getattr(font, "path", None)
    if font_path:
        try:
            high_font = ImageFont.truetype(str(font_path), 24 * scale)
        except Exception:  # noqa: BLE001
            high_font = font

    # Apply bold stroke on arrow and math symbols so they are prominent on map roads
    stroke_w = 2 if char_code in (8644, 8596, 60, 62, 8250, 8249) else 0
    try:
        bbox = high_font.getbbox(char, stroke_width=stroke_w)
    except Exception:  # noqa: BLE001
        bbox = high_font.getbbox(char)
        stroke_w = 0

    if not bbox or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        return b""

    left, top, right, bottom = bbox
    w_high = right - left
    h_high = bottom - top

    pad_high = padding * scale
    img_w = w_high + 2 * pad_high
    img_h = h_high + 2 * pad_high

    img = Image.new("L", (img_w, img_h), 0)
    draw = ImageDraw.Draw(img)
    if stroke_w > 0:
        draw.text(
            (pad_high - left, pad_high - top),
            char,
            font=high_font,
            fill=255,
            stroke_width=stroke_w,
            stroke_fill=255,
        )
    else:
        draw.text((pad_high - left, pad_high - top), char, font=high_font, fill=255)

    out_w = int(round(w_high / scale))
    out_h = int(round(h_high / scale))
    grid_w = out_w + 2 * padding
    grid_h = out_h + 2 * padding

    arr = np.array(img) > 128
    if not np.any(arr):
        return b""

    # Contour boundary pixels
    up = np.roll(arr, 1, axis=0)
    down = np.roll(arr, -1, axis=0)
    left_m = np.roll(arr, 1, axis=1)
    right_m = np.roll(arr, -1, axis=1)
    boundary = arr & (~up | ~down | ~left_m | ~right_m)

    by, bx = np.where(boundary)
    if len(bx) == 0:
        return b""
    boundary_pts = np.stack([bx, by], axis=1).astype(np.float32)

    tx = (np.arange(grid_w) * scale + scale / 2.0).astype(np.float32)
    ty = (np.arange(grid_h) * scale + scale / 2.0).astype(np.float32)
    t_grid_x, t_grid_y = np.meshgrid(tx, ty)
    t_pts = np.stack([t_grid_x.ravel(), t_grid_y.ravel()], axis=1)

    diff = t_pts[:, np.newaxis, :] - boundary_pts[np.newaxis, :, :]
    dists = np.sqrt(np.min(np.sum(diff**2, axis=-1), axis=1)) / scale

    sample_x = np.clip(np.round(t_grid_x.ravel()).astype(int), 0, img_w - 1)
    sample_y = np.clip(np.round(t_grid_y.ravel()).astype(int), 0, img_h - 1)
    inside = arr[sample_y, sample_x]

    # Signed distance: positive inside, negative outside (3.0px Mapbox standard buffer)
    signed_dist = np.where(inside, dists, -dists)
    sdf = np.clip(128.0 + signed_dist * (128.0 / 3.0), 0, 255).astype(np.uint8)
    bitmap = sdf.tobytes()

    # Center metrics for line-placed road markers
    calc_left = -int(out_w / 2)
    calc_top = -int(out_h / 2)
    advance = int(out_w + 2)

    body = bytearray()
    body.extend(b"\x08" + _encode_varint(char_code))
    body.extend(b"\x12" + _encode_varint(len(bitmap)) + bitmap)
    body.extend(b"\x18" + _encode_varint(out_w))
    body.extend(b"\x20" + _encode_varint(out_h))
    body.extend(b"\x28" + _encode_zigzag(calc_left))
    body.extend(b"\x30" + _encode_zigzag(calc_top))
    body.extend(b"\x38" + _encode_varint(advance))
    return bytes(body)


def _load_candidate_fonts(
    font_name: str,
) -> list[ImageFont.ImageFont | ImageFont.FreeTypeFont]:
    ttf_dir = STATIC_FONTS_DIR / "ttf"
    order = [
        "OpenSans.ttf",
        "DejaVuSans.ttf",
        "NotoSansDevanagari.ttf",
        "Nirmala.ttc",
        "segoeui.ttf",
        "arial.ttf",
        "calibri.ttf",
    ]
    fonts: list[ImageFont.ImageFont | ImageFont.FreeTypeFont] = []
    for candidate in order:
        p = ttf_dir / candidate
        if p.is_file():
            try:
                fonts.append(ImageFont.truetype(str(p), 24))
            except Exception:  # noqa: BLE001
                pass
    if not fonts:
        fonts.append(ImageFont.load_default())
    return fonts


def _load_best_font(font_name: str) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidate_list = _load_candidate_fonts(font_name)
    return candidate_list[0] if candidate_list else ImageFont.load_default()


class FontGlyphService:
    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis

    async def get_font_glyphs(self, fontstack: str, range_str: str) -> bytes | None:
        clean_stack = urllib.parse.unquote(fontstack).replace("%20", " ")
        cache_key = f"map:font:v4:{clean_stack}:{range_str}"

        # 1. In-memory check
        if cache_key in _IN_MEMORY_FONT_CACHE:
            return _IN_MEMORY_FONT_CACHE[cache_key]

        # 2. Redis check
        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    cached_bytes = (
                        cached.encode("latin1") if isinstance(cached, str) else cached
                    )
                    _IN_MEMORY_FONT_CACHE[cache_key] = cached_bytes
                    return cached_bytes
            except Exception:  # noqa: BLE001, S110
                pass

        # 3. Resolve candidate fonts from fontstack (handles comma-separated fallbacks)
        # e.g., "Open Sans Regular,Klokantech Noto Sans Regular" -> ["Open Sans Regular", "Klokantech Noto Sans Regular"]
        candidates = [f.strip() for f in clean_stack.split(",") if f.strip()]
        if not candidates:
            return None

        # Check bundled font directories on disk in order of preference
        font_path: Path | None = None
        for font_name in candidates:
            font_dir = STATIC_FONTS_DIR / font_name
            if font_dir.is_dir():
                candidate_path = font_dir / f"{range_str}.pbf"
                if candidate_path.is_file():
                    font_path = candidate_path
                    break

        if not font_path:
            return None

        try:
            pbf_bytes = font_path.read_bytes()
        except Exception:  # noqa: BLE001
            return None

        # Cache locally and in Redis (1 day TTL)
        _IN_MEMORY_FONT_CACHE[cache_key] = pbf_bytes
        if self.redis:
            try:
                await self.redis.set(cache_key, pbf_bytes, ex=86400)
            except Exception:  # noqa: BLE001, S110
                pass

        return pbf_bytes

    def _generate_font_range(self, fontstack: str, range_str: str) -> bytes:
        try:
            parts = range_str.split("-")
            start = int(parts[0])
            end = int(parts[1])
        except Exception:  # noqa: BLE001
            start, end = 0, 255

        fonts = _load_candidate_fonts(fontstack)
        glyphs_bytes = bytearray()

        # Generate glyphs for the requested range (capped at 256 characters per standard Mapbox spec)
        capped_end = min(end, start + 255)
        for code in range(start, capped_end + 1):
            for font in fonts:
                try:
                    g = _encode_glyph(code, font)
                    if g:
                        glyphs_bytes.extend(b"\x1a" + _encode_varint(len(g)) + g)
                        break
                except Exception:  # noqa: BLE001, S112
                    continue

        range_bytes = f"{start}-{end}".encode()
        name_bytes = fontstack.encode()

        # fontstack message
        stack = bytearray()
        stack.extend(b"\x0a" + _encode_varint(len(name_bytes)) + name_bytes)
        stack.extend(b"\x12" + _encode_varint(len(range_bytes)) + range_bytes)
        stack.extend(glyphs_bytes)

        # glyphs root message
        res = bytearray()
        res.extend(b"\x0a" + _encode_varint(len(stack)) + stack)
        return bytes(res)


def get_font_glyph_service(redis: RedisDep) -> FontGlyphService:
    return FontGlyphService(redis=redis)


FontGlyphServiceDep = Annotated[FontGlyphService, Depends(get_font_glyph_service)]
