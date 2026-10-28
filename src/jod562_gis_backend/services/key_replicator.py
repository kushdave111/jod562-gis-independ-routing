import asyncio
import logging
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.db.tenant import ensure_org_schema
from jod562_gis_backend.models.api_key import ApiKey

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_stop_event = asyncio.Event()


async def replicate_key_data(
    db: AsyncSession,
    redis: Redis,
    data: dict[str, Any],
    ensure_schema_fn: Any = None,
) -> dict[str, Any]:
    """Idempotently sync an API key payload into PostgreSQL, Redis, and auto-provision schemas.

    Supports both REST (/v1/internal/api-keys) and Redis Streams (events:api_keys) payloads.
    """
    key_hash = data.get("key_hash", "")
    if not key_hash:
        raise ValueError("Missing 'key_hash' in API key replication data")

    org_id = data.get("org_id", "")
    org_name = data.get("org_name", org_id)
    tenant_id = data.get("tenant_id", f"tenant_{org_id}")
    monthly_quota = int(data.get("monthly_quota", 100_000))
    monthly_usage = int(data.get("monthly_usage", 0))
    is_revoked = bool(data.get("is_revoked", False))
    provision_schema = bool(data.get("provision_schema", not is_revoked))

    # 1. Upsert into PostgreSQL api_keys table
    stmt = select(ApiKey).where(ApiKey.key_hash == key_hash)
    result = await db.execute(stmt)
    record = result.scalar_one_or_none()

    if record is None:
        record = ApiKey(
            key_hash=key_hash,
            org_id=org_id,
            org_name=org_name,
            tenant_id=tenant_id,
            monthly_quota=monthly_quota,
            monthly_usage=monthly_usage,
            is_revoked=is_revoked,
        )
        db.add(record)
    else:
        record.org_id = org_id
        record.org_name = org_name
        record.tenant_id = tenant_id
        record.monthly_quota = monthly_quota
        record.monthly_usage = monthly_usage
        record.is_revoked = is_revoked

    await db.commit()
    try:
        await db.refresh(record)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)

    # 2. Synchronize Redis cache (zero-delay replication / instant invalidation)
    redis_key = f"apikey:{key_hash}"
    if is_revoked:
        await redis.delete(redis_key, f"api_key:{key_hash}")
        logger.info("Evicted revoked API key hash %s from Redis", key_hash[:12])
    else:
        ctx = ApiKeyContext(
            key_id=str(record.id),
            org_id=record.org_id,
            tenant_id=record.tenant_id,
            is_revoked=record.is_revoked,
            monthly_quota=record.monthly_quota,
            monthly_usage=record.monthly_usage,
        )
        await redis.set(redis_key, orjson.dumps(ctx.model_dump()), ex=86400)
        logger.info("Cached active API key hash %s in Redis", key_hash[:12])

    # 3. Best-effort proactive schema & fleet table provisioning
    schema_name: str | None = None
    schema_provisioned: bool = False
    if not is_revoked and provision_schema and org_id:
        try:
            fn = ensure_schema_fn or ensure_org_schema
            schema_name = await fn(db, org_id)
            schema_provisioned = True
            logger.info(
                "Proactively provisioned schema '%s' for org %s", schema_name, org_id
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to auto-provision schema for org %s: %s", org_id, e)

    return {
        "status": "synced",
        "key_id": str(record.id),
        "key_hash": record.key_hash,
        "org_id": record.org_id,
        "tenant_id": record.tenant_id,
        "is_revoked": record.is_revoked,
        "monthly_quota": record.monthly_quota,
        "schema_name": schema_name,
        "schema_provisioned": schema_provisioned,
    }


async def ensure_stream_group(redis: Redis) -> bool:
    """Ensure stream and consumer group exist for key replication."""
    stream_name = settings.KEY_REPLICATION_STREAM_NAME
    group_name = settings.KEY_REPLICATION_CONSUMER_GROUP
    try:
        await redis.xgroup_create(
            name=stream_name,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
        logger.info(
            "Created Redis consumer group '%s' for stream '%s'", group_name, stream_name
        )
        return True
    except ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.debug(
                "Consumer group '%s' already exists for stream '%s'",
                group_name,
                stream_name,
            )
            return True
        logger.warning("Error creating consumer group '%s': %s", group_name, e)
        return False
    except Exception as e:  # noqa: BLE001
        logger.warning("Redis stream init warning: %s", e)
        return False


async def _key_replication_worker_loop(
    redis: Redis,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Continuously consume API key lifecycle events from Redis Stream."""
    stream_name = settings.KEY_REPLICATION_STREAM_NAME
    group_name = settings.KEY_REPLICATION_CONSUMER_GROUP
    consumer_name = settings.KEY_REPLICATION_CONSUMER_NAME

    # Ensure stream and consumer group exist
    await ensure_stream_group(redis)

    logger.info("Started Redis Streams key replication worker (%s)", group_name)

    while not _stop_event.is_set():
        try:
            # Read new messages from the stream
            response = await redis.xreadgroup(
                groupname=group_name,
                consumername=consumer_name,
                streams={stream_name: ">"},
                count=settings.KEY_REPLICATION_BATCH_SIZE,
                block=settings.KEY_REPLICATION_BLOCK_MS,
            )

            if not response or not isinstance(response, list):
                await asyncio.sleep(0.1)
                continue

            for stream_entry in response:
                if (
                    not isinstance(stream_entry, (list, tuple))
                    or len(stream_entry) != 2
                ):
                    continue
                _stream_key, messages = stream_entry
                if not isinstance(messages, list):
                    continue
                for msg in messages:
                    if not isinstance(msg, (list, tuple)) or len(msg) != 2:
                        continue
                    msg_id, fields = msg
                    if not isinstance(fields, dict):
                        continue
                    # Normalize fields from bytes to str
                    msg_data: dict[str, Any] = {}
                    for k, v in fields.items():
                        key_str = k.decode("utf-8") if isinstance(k, bytes) else str(k)
                        val_str = v.decode("utf-8") if isinstance(v, bytes) else str(v)
                        # Attempt JSON parse if it looks like JSON
                        if val_str.startswith("{") and val_str.endswith("}"):
                            try:
                                msg_data.update(orjson.loads(val_str))
                                continue
                            except Exception:
                                pass
                        msg_data[key_str] = val_str

                    if "key_hash" in msg_data:
                        async with session_factory() as session:
                            try:
                                await replicate_key_data(session, redis, msg_data)
                                await redis.xack(stream_name, group_name, msg_id)
                                logger.debug(
                                    "Processed and acknowledged stream key event %s",
                                    msg_id,
                                )
                            except Exception as e:
                                logger.error(
                                    "Failed to process key stream message %s: %s",
                                    msg_id,
                                    e,
                                )
                    else:
                        # Malformed or unrecognized message, ack to avoid blocking consumer
                        await redis.xack(stream_name, group_name, msg_id)

        except asyncio.CancelledError:
            break
        except Exception as e:
            if _stop_event.is_set():
                break
            if "NOGROUP" in str(e):
                logger.info(
                    "Consumer group '%s' or stream '%s' missing (NOGROUP). Attempting recreation...",
                    group_name,
                    stream_name,
                )
                await ensure_stream_group(redis)
            else:
                logger.warning("Error in key replication worker loop: %s", e)
            await asyncio.sleep(1.0)

    logger.info("Stopped Redis Streams key replication worker (%s)", group_name)


def start_key_replication_worker(
    redis: Redis,
    session_factory: async_sessionmaker[AsyncSession],
) -> asyncio.Task[None] | None:
    """Launch asynchronous background key replication worker task if enabled."""
    global _worker_task, _stop_event
    if not settings.KEY_REPLICATION_STREAM_ENABLED:
        logger.info("Redis Streams key replication worker is disabled by configuration")
        return None

    _stop_event.clear()
    _worker_task = asyncio.create_task(
        _key_replication_worker_loop(redis, session_factory),
        name="key_replication_worker",
    )
    return _worker_task


async def stop_key_replication_worker() -> None:
    """Signal background key replication worker to stop and await shutdown."""
    global _worker_task, _stop_event
    _stop_event.set()
    if _worker_task is not None and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
        _worker_task = None
