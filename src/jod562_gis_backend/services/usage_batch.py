import asyncio
import hashlib
import hmac
import json
import logging
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.usage_reconciliation_log import UsageReconciliationLog
from jod562_gis_backend.services.usage_counter import extract_org_id_int

logger = logging.getLogger(__name__)

DRAIN_HASH_SCRIPT = """
local data = redis.call('HGETALL', KEYS[1])
if #data > 0 then
    redis.call('DEL', KEYS[1])
end
return data
"""

DRAIN_EVENTS_SCRIPT = """
local events = redis.call('LRANGE', KEYS[1], 0, tonumber(ARGV[1]) - 1)
if #events > 0 then
    redis.call('LTRIM', KEYS[1], #events, -1)
end
return events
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


async def drain_events_buffer(
    redis: Redis, key: str, max_count: int = 500
) -> list[dict[str, Any]]:
    """Atomically read and remove up to max_count events from the Redis pending events list."""
    try:
        raw_events = await redis.eval(DRAIN_EVENTS_SCRIPT, 1, key, max_count)
        if not raw_events:
            return []
        events: list[dict[str, Any]] = []
        for raw in raw_events:
            event_str = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            try:
                events.append(orjson.loads(event_str))
            except Exception:
                continue
        return events
    except RedisError as e:
        logger.warning("Error draining Redis pending events key %s: %s", key, e)
    return []


async def post_single_event_to_app_team(
    event_payload: dict,
    endpoint: str,
    secret: str,
    retry_delays: list[int],
    redis: Redis,
    client: httpx.AsyncClient | None = None,
) -> bool:
    """Send signed single event payload to App Team endpoint with backoff and DLQ fallback."""
    now_ts = int(time.time())
    outbound_payload = dict(event_payload)
    # Ensure service_route is present; derive from event_type if absent
    if "service_route" not in outbound_payload:
        ev_type = outbound_payload.get("event_type") or outbound_payload.get("event")
        if ev_type:
            if ev_type.startswith("billing."):
                outbound_payload["service_route"] = (
                    f"/v1/billing/{ev_type.split('.')[-1]}"
                )
            else:
                outbound_payload["service_route"] = (
                    f"/v1/fleet/{ev_type.replace('.', '/')}"
                )
    event_id = (
        outbound_payload.get("event_id")
        or outbound_payload.get("external_event_id")
        or str(uuid.uuid4())
    )
    outbound_payload["event_id"] = event_id
    if "event_type" not in outbound_payload:
        outbound_payload["event_type"] = "billing.api_request"
    if "event" not in outbound_payload:
        outbound_payload["event"] = "billing.api_request"

    payload_body = json.dumps(outbound_payload, sort_keys=True).encode("utf-8")
    signature = _sign_payload(payload_body, secret)
    from jod562_gis_backend.services.fleet.webhooks import generate_webhook_signature

    sig_with_ts = generate_webhook_signature(secret, payload_body, now_ts)

    headers = {
        "Content-Type": "application/json",
        "X-GIS-Auth-Key": secret,
        "x-gis-auth-key": secret,
        "X-GIS-Signature": f"t={now_ts},v1={sig_with_ts}",
        "x-gis-signature": f"t={now_ts},v1={sig_with_ts}",
        "X-HMAC-Signature": signature,
        "X-GIS-Event": outbound_payload["event_type"],
        "X-Fleet-Signature": f"t={now_ts},v1={sig_with_ts}",
        "X-Fleet-Event": outbound_payload["event_type"],
    }

    delays = [0] + retry_delays

    async def _send(c: httpx.AsyncClient) -> bool:
        for attempt, delay in enumerate(delays):
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                resp = await c.post(endpoint, json=outbound_payload, headers=headers)
                if resp.is_success:
                    logger.debug(
                        "Successfully synced event %s to App Team endpoint",
                        event_id,
                    )
                    return True
                logger.warning(
                    "App Team endpoint returned status %s for event %s on attempt %d: %s",
                    resp.status_code,
                    event_id,
                    attempt + 1,
                    resp.text,
                )
            except httpx.HTTPError as e:
                logger.warning(
                    "HTTP connection error to App Team endpoint for event %s on attempt %d: %s",
                    event_id,
                    attempt + 1,
                    e,
                )
        return False

    success = False
    if client is not None:
        success = await _send(client)
    else:
        async with httpx.AsyncClient(timeout=10.0) as local_client:
            success = await _send(local_client)

    if not success:
        # All retries failed -> move to Redis Dead Letter Queue
        event_payload_with_sig = dict(outbound_payload)
        event_payload_with_sig["hmac_sha256"] = signature
        event_payload_with_sig["gis_signature"] = f"t={now_ts},v1={sig_with_ts}"
        try:
            await redis.lpush(
                settings.USAGE_DLQ_KEY, json.dumps(event_payload_with_sig)
            )
            logger.error(
                "Exhausted retries for event %s; pushed to DLQ '%s'",
                event_id,
                settings.USAGE_DLQ_KEY,
            )
        except RedisError as e:
            logger.error("Failed to push event %s to DLQ: %s", event_id, e)
        return False

    return True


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

    # 2. Drain each key atomically if present
    entries: list[dict] = []
    key_2xx_deltas: dict[str, int] = defaultdict(int)

    if counter_keys:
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

    # 3. Update PostgreSQL: update api_keys.monthly_usage and insert audit records
    if entries:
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
                            "Skipping monthly_usage update for non-UUID key_id: %s",
                            key_id,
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

                # Dispatch billing.usage_batch event
                total_reqs = sum(e["count"] for e in entries)
                s_2xx = sum(e["count"] for e in entries if e["status"] == "2xx")
                s_4xx = sum(e["count"] for e in entries if e["status"] == "4xx")
                s_5xx = sum(e["count"] for e in entries if e["status"] == "5xx")
                cat_breakdown: dict[str, int] = defaultdict(int)
                for e in entries:
                    cat_breakdown[e["endpoint"]] += e["count"]

                distinct_orgs = list({e["org_id"] for e in entries if e.get("org_id")})
                batch_org_id = distinct_orgs[0] if len(distinct_orgs) == 1 else "system"
                int_org = extract_org_id_int(batch_org_id)
                org_identifier = (
                    int_org
                    if int_org is not None and int_org > 0
                    else getattr(settings, "DEFAULT_ORGANIZATION_ID", 1)
                )

                batch_summary = {
                    "batch_id": batch_id,
                    "org_id": batch_org_id,
                    "organization_id": org_identifier,
                    "service_route": "/v1/billing/usage_batch",
                    "status": "success",
                    "window_start": window_start.isoformat(),
                    "window_end": window_end.isoformat(),
                    "total_requests": total_reqs,
                    "status_2xx": s_2xx,
                    "status_4xx": s_4xx,
                    "status_5xx": s_5xx,
                    "breakdown_by_category": dict(cat_breakdown),
                }
                from jod562_gis_backend.services.fleet.webhooks import (
                    dispatch_system_webhook,
                )

                asyncio.create_task(
                    dispatch_system_webhook(
                        event_type="billing.usage_batch",
                        payload=batch_summary,
                        org_id=batch_org_id,
                    )
                )
            except Exception as e:
                await session.rollback()
                logger.error(
                    "Failed to commit usage batch %s to PostgreSQL: %s", batch_id, e
                )

    # 4. Outbound Event Sync to App Team endpoint
    events_buffer_key = settings.USAGE_EVENTS_BUFFER_KEY
    events = await drain_events_buffer(
        redis, events_buffer_key, max_count=settings.USAGE_EVENT_MAX_BATCH_SIZE
    )

    app_team_endpoint = settings.APP_TEAM_USAGE_ENDPOINT or getattr(
        settings, "APP_TEAM_WEBHOOK_ENDPOINT", None
    )
    if app_team_endpoint:
        if events:
            sem = asyncio.Semaphore(10)
            async with httpx.AsyncClient(timeout=10.0) as client:

                async def _dispatch_one(evt: dict[str, Any]) -> bool:
                    async with sem:
                        return await post_single_event_to_app_team(
                            event_payload=evt,
                            endpoint=app_team_endpoint,
                            secret=settings.APP_TEAM_HMAC_SECRET,
                            retry_delays=settings.USAGE_BATCH_RETRY_DELAYS,
                            redis=redis,
                            client=client,
                        )

                results = await asyncio.gather(*[_dispatch_one(evt) for evt in events])
                success_count = sum(1 for r in results if r)
                logger.info(
                    "Flushed %d usage events to App Team (%d succeeded, %d failed/DLQ)",
                    len(events),
                    success_count,
                    len(events) - success_count,
                )
    else:
        if events:
            logger.debug(
                "Neither APP_TEAM_WEBHOOK_ENDPOINT nor APP_TEAM_USAGE_ENDPOINT is configured; skipping external sync for %d event(s)",
                len(events),
            )


__all__ = [
    "drain_counter_key",
    "drain_events_buffer",
    "flush_usage_batch",
    "post_single_event_to_app_team",
    "post_to_app_team",
]
