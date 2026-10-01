import logging
from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.schemas.timezone import TimezoneResponse

logger = logging.getLogger(__name__)


def _resolve_tz_name_for_coords(lat: float, lng: float) -> str:
    """Resolve an IANA timezone identifier from coordinates."""
    # Fast path: Indian Subcontinent (JOD562 operational focus)
    if 6.0 <= lat <= 38.0 and 68.0 <= lng <= 97.5:
        return "Asia/Kolkata"

    # Common regional bounds
    if 24.0 <= lat <= 50.0 and -125.0 <= lng <= -66.0:
        # Continental US bands
        if lng < -114.0:
            return "America/Los_Angeles"
        elif lng < -102.0:
            return "America/Denver"
        elif lng < -85.0:
            return "America/Chicago"
        else:
            return "America/New_York"

    if 35.0 <= lat <= 60.0 and -10.0 <= lng <= 30.0:
        if lng < 2.0:
            return "Europe/London"
        elif lng < 20.0:
            return "Europe/Paris"
        else:
            return "Europe/Athens"

    if 1.0 <= lat <= 7.0 and 103.0 <= lng <= 104.5:
        return "Asia/Singapore"

    if 30.0 <= lat <= 46.0 and 129.0 <= lng <= 146.0:
        return "Asia/Tokyo"

    if 21.0 <= lat <= 26.0 and 51.0 <= lng <= 57.0:
        return "Asia/Dubai"

    # Fallback based on longitude hour band
    hour_offset = round(lng / 15.0)
    if hour_offset == 0:
        return "UTC"
    elif hour_offset > 0:
        return f"Etc/GMT-{hour_offset}"
    else:
        return f"Etc/GMT+{abs(hour_offset)}"


class TimezoneService:
    """Service for resolving geographical timezones and daylight savings offsets."""

    def __init__(self, redis: RedisDep) -> None:
        self.redis = redis

    async def get_timezone(
        self, lat: float, lng: float, timestamp: float | None = None
    ) -> TimezoneResponse:
        """Resolve timezone metadata for coordinates, with Redis caching."""
        cache_key = f"tz:{round(lat, 2)}:{round(lng, 2)}"
        tz_id: str | None = None

        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    tz_id = (
                        cached.decode("utf-8")
                        if isinstance(cached, bytes)
                        else str(cached)
                    )
            except Exception as e:
                logger.debug("Timezone cache lookup failed: %s", e)

        if not tz_id:
            tz_id = _resolve_tz_name_for_coords(lat, lng)
            if self.redis:
                try:
                    await self.redis.set(cache_key, tz_id, ex=86400)
                except Exception as e:
                    logger.debug("Timezone cache write failed: %s", e)

        # Resolve ZoneInfo and offsets
        try:
            tz = ZoneInfo(tz_id)
        except Exception:
            tz = ZoneInfo("UTC")
            tz_id = "UTC"

        target_dt = (
            datetime.fromtimestamp(timestamp, tz=UTC)
            if timestamp is not None
            else datetime.now(UTC)
        )
        local_dt = target_dt.astimezone(tz)

        offset_td = local_dt.utcoffset()
        total_offset = int(offset_td.total_seconds()) if offset_td is not None else 0
        dst_td = local_dt.dst()
        dst = int(dst_td.total_seconds()) if dst_td is not None else 0
        raw_offset = total_offset - dst
        tz_name = local_dt.tzname() or tz_id

        return TimezoneResponse(
            time_zone_id=tz_id,
            time_zone_name=tz_name,
            raw_offset_seconds=raw_offset,
            dst_offset_seconds=dst,
            status="OK",
        )


TimezoneServiceDep = Annotated[TimezoneService, Depends(TimezoneService)]
