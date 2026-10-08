import logging
import urllib.parse
from pathlib import Path
from typing import Annotated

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

    bbox = font.getbbox(char)
    if not bbox:
        return b""
    left, top, right, bottom = (round(v) for v in bbox)
    w = int(right - left)
    h = int(bottom - top)
    if w <= 0 or h <= 0:
        return b""

    img_w = int(w + 2 * padding)
    img_h = int(h + 2 * padding)
    img = Image.new("L", (img_w, img_h), 0)
    draw = ImageDraw.Draw(img)
    draw.text((padding - left, padding - top), char, font=font, fill=255)

    bitmap = img.tobytes()
    try:
        advance = round(font.getlength(char))
    except Exception:  # noqa: BLE001
        advance = int(w + 2)

    # Mapbox glyph proto field serialization
    # Note: MapLibre GL JS expects unpadded glyph metrics (w, h) in fields 3 & 4.
    # MapLibre adds 2 * border (6px) to both dimensions to calculate the expected
    # bitmap size (w + 6) * (h + 6), which matches len(bitmap).
    body = bytearray()
    body.extend(b"\x08" + _encode_varint(char_code))
    body.extend(b"\x12" + _encode_varint(len(bitmap)) + bitmap)
    body.extend(b"\x18" + _encode_varint(w))
    body.extend(b"\x20" + _encode_varint(h))
    body.extend(b"\x28" + _encode_zigzag(left - padding))
    body.extend(b"\x30" + _encode_zigzag(top + h + padding))
    body.extend(b"\x38" + _encode_varint(advance))
    return bytes(body)


def _load_best_font(font_name: str) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    ttf_dir = STATIC_FONTS_DIR / "ttf"
    candidates = [
        str(ttf_dir / "Nirmala.ttc"),
        str(ttf_dir / "NotoSansDevanagari.ttf"),
        str(ttf_dir / "OpenSans.ttf"),
        str(ttf_dir / "segoeui.ttf"),
        str(ttf_dir / "arial.ttf"),
        str(ttf_dir / "calibri.ttf"),
        str(ttf_dir / "DejaVuSans.ttf"),
        "segoeui.ttf",
        "arial.ttf",
        "calibri.ttf",
        "DejaVuSans.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, 24)
        except Exception:  # noqa: BLE001, S112
            continue
    return ImageFont.load_default()


class FontGlyphService:
    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis

    async def get_font_glyphs(self, fontstack: str, range_str: str) -> bytes | None:
        clean_stack = urllib.parse.unquote(fontstack).replace("%20", " ")
        cache_key = f"map:font:v3:{clean_stack}:{range_str}"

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

        font = _load_best_font(fontstack)
        glyphs_bytes = bytearray()

        # Generate glyphs for the requested range (capped at 256 characters per standard Mapbox spec)
        capped_end = min(end, start + 255)
        for code in range(start, capped_end + 1):
            try:
                g = _encode_glyph(code, font)
                if g:
                    glyphs_bytes.extend(b"\x1a" + _encode_varint(len(g)) + g)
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
