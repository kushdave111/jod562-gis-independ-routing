import asyncio
import hashlib
import hmac
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.usage_reconciliation_log import UsageReconciliationLog

logger = logging.getLogger(__name__)

DRAIN_HASH_SCRIPT = """
local data = redis.call('HGETALL', KEYS[1])
if #data > 0 then
    redis.call('DEL', KEYS[1])
end
return data
"""


def _sign_payload(payload_bytes: bytes, secret: str) -> str:
    """Generate HMAC-SHA256 hex digest for signed payload."""
    return hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()


async def drain_counter_key(redis: Redis, key: str) -> dict[str, str]:
    """Atomically read and delete a Redis HASH counter."""
    try:
        raw = await redis.eval(DRAIN_HASH_SCRIPT, 1, key)
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
        if isinstance(raw, (list, tuple)):
            # Alternating keys and values
            d: dict[str, str] = {}
            for i in range(0, len(raw), 2):
                if i + 1 < len(raw):
                    k = (
                        raw[i].decode("utf-8")
                        if isinstance(raw[i], bytes)
                        else str(raw[i])
                    )
                    v = (
                        raw[i + 1].decode("utf-8")
                        if isinstance(raw[i + 1], bytes)
                        else str(raw[i + 1])
                    )
                    d[k] = v
            return d
    except RedisError as e:
        logger.warning("Error draining Redis key %s: %s", key, e)
    return {}


async def post_to_app_team(
    batch_payload: dict,
    endpoint: str,
    secret: str,
    retry_delays: list[int],
    redis: Redis,
) -> bool:
    """Send signed batch payload to App Team endpoint with exponential backoff and DLQ fallback."""
    payload_body = json.dumps(batch_payload, sort_keys=True).encode("utf-8")
    signature = _sign_payload(payload_body, secret)
    batch_payload["hmac_sha256"] = signature

    headers = {
        "Content-Type": "application/json",
        "X-HMAC-Signature": signature,
    }

    delays = [0] + retry_delays
    async with httpx.AsyncClient(timeout=10.0) as client:
        for attempt, delay in enumerate(delays):
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                resp = await client.post(endpoint, json=batch_payload, headers=headers)
                if resp.is_success:
                    logger.info(
                        "Successfully synced usage batch %s to App Team endpoint",
                        batch_payload["batch_id"],
                    )
                    return True
                logger.warning(
                    "App Team endpoint returned status %s on attempt %d: %s",
                    resp.status_code,
                    attempt + 1,
                    resp.text,
                )
            except httpx.HTTPError as e:
                logger.warning(
                    "HTTP connection error to App Team endpoint on attempt %d: %s",
                    attempt + 1,
                    e,
                )

    # All retries failed -> move to Redis Dead Letter Queue
    try:
        await redis.lpush(settings.USAGE_DLQ_KEY, json.dumps(batch_payload))
        logger.error(
            "Exhausted retries for usage batch %s; pushed to DLQ '%s'",
            batch_payload["batch_id"],
            settings.USAGE_DLQ_KEY,
        )
    except RedisError as e:
        logger.error("Failed to push batch %s to DLQ: %s", batch_payload["batch_id"], e)
    return False


async def flush_usage_batch(
    redis: Redis, session_factory: Callable[[], AsyncSession]
) -> None:
    """Drain 30-second Redis counters, update Postgres usage & audit log, and sync to App Team."""
    prefix = settings.USAGE_REDIS_KEY_PREFIX
    now = datetime.now(UTC)
    window_end = now
    window_start = now - timedelta(seconds=settings.USAGE_BATCH_INTERVAL_SECONDS)
    batch_id = str(uuid.uuid4())

    # 1. Discover all active key counter keys
    counter_keys: list[str] = []
    try:
        async for k in redis.scan_iter(match=f"{prefix}:key:*"):
            key_str = k.decode("utf-8") if isinstance(k, bytes) else str(k)
            counter_keys.append(key_str)
    except RedisError as e:
        logger.error("Failed to scan Redis counter keys: %s", e)
        return

    if not counter_keys:
        return

    # 2. Drain each key atomically
    entries: list[dict] = []
    key_2xx_deltas: dict[str, int] = defaultdict(int)

    for key_name in counter_keys:
        data = await drain_counter_key(redis, key_name)
        if not data or "count" not in data:
            continue

        try:
            count = int(data.get("count", 0))
        except ValueError:
            continue

        if count <= 0:
            continue

        org_id = data.get("org_id", "")
        key_id = data.get("key_id", "")
        endpoint = data.get("endpoint", "")
        status = data.get("status", "2xx")
        error_reason = data.get("error_reason")

        entries.append(
            {
                "org_id": org_id,
                "key_id": key_id,
                "endpoint": endpoint,
                "status": status,
                "error_reason": error_reason,
                "count": count,
            }
        )

        if status == "2xx" and key_id:
            key_2xx_deltas[key_id] += count

    # Clean up transient org totals
    try:
        org_keys = [
            k.decode("utf-8") if isinstance(k, bytes) else str(k)
            async for k in redis.scan_iter(match=f"{prefix}:org:*")
        ]
        if org_keys:
            await redis.delete(*org_keys)
    except RedisError as e:
        logger.warning("Failed to clean org counters in Redis: %s", e)

    if not entries:
        return

    # 3. Update PostgreSQL: update api_keys.monthly_usage and insert audit records
    async with session_factory() as session:
        try:
            # 3a. Update monthly_usage for 2xx callers
            for key_id, delta in key_2xx_deltas.items():
                try:
                    key_uuid = uuid.UUID(key_id)
                    await session.execute(
                        update(ApiKey)
                        .where(ApiKey.id == key_uuid)
                        .values(monthly_usage=ApiKey.monthly_usage + delta)
                    )
                except ValueError:
                    # Ignore dev / non-UUID keys
                    logger.debug(
                        "Skipping monthly_usage update for non-UUID key_id: %s", key_id
                    )

            # 3b. Insert reconciliation log rows
            log_records = [
                UsageReconciliationLog(
                    id=uuid.uuid4(),
                    org_id=e["org_id"],
                    key_id=e["key_id"],
                    endpoint=e["endpoint"],
                    window_start=window_start,
                    window_end=window_end,
                    count=e["count"],
                    batch_id=batch_id,
                    synced_at=now,
                    row_type="flush",
                    status=e["status"],
                    error_reason=e["error_reason"],
                )
                for e in entries
            ]
            session.add_all(log_records)
            await session.commit()
            logger.info(
                "Persisted usage batch %s: %d entries, %d total 2xx increments",
                batch_id,
                len(entries),
                sum(key_2xx_deltas.values()),
            )
        except Exception as e:
            await session.rollback()
            logger.error(
                "Failed to commit usage batch %s to PostgreSQL: %s", batch_id, e
            )
            return

    # 4. Outbound POST to App Team endpoint
    app_team_endpoint = settings.APP_TEAM_USAGE_ENDPOINT
    if app_team_endpoint:
        payload = {
            "batch_id": batch_id,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "entries": [
                {
                    "org_id": e["org_id"],
                    "key_id": e["key_id"],
                    "endpoint": e["endpoint"],
                    "status": e["status"],
                    "reason": e["error_reason"],
                    "count": e["count"],
                }
                for e in entries
            ],
        }
        await post_to_app_team(
            batch_payload=payload,
            endpoint=app_team_endpoint,
            secret=settings.APP_TEAM_HMAC_SECRET,
            retry_delays=settings.USAGE_BATCH_RETRY_DELAYS,
            redis=redis,
        )
    else:
        logger.debug(
            "APP_TEAM_USAGE_ENDPOINT is not configured; skipping external sync for batch %s",
            batch_id,
        )


__all__ = ["drain_counter_key", "flush_usage_batch", "post_to_app_team"]
