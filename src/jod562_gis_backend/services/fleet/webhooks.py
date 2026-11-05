import asyncio
import hashlib
import hmac
import logging
import time
import uuid
from typing import Any

import httpx
import orjson
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import WebhookSubscription
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import WebhookCreate, WebhookUpdate
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.usage_counter import extract_org_id_int

logger = logging.getLogger(__name__)


def _normalize_org_id(org_id: Any) -> int:
    """Normalize organization id to a positive integer required by App Backend.

    Extracts positive integer if digits are present (e.g. 'org_15' -> 15),
    or defaults to settings.DEFAULT_ORGANIZATION_ID (default: 1).
    """
    from jod562_gis_backend.core.config import settings

    int_val = extract_org_id_int(org_id)
    if int_val is not None and int_val > 0:
        return int_val
    return getattr(settings, "DEFAULT_ORGANIZATION_ID", 1)


def generate_webhook_signature(
    secret: str, payload_bytes: bytes, timestamp: int
) -> str:
    """Generate HMAC-SHA256 signature for webhook payload."""
    to_sign = f"{timestamp}.".encode() + payload_bytes
    return hmac.new(secret.encode("utf-8"), to_sign, hashlib.sha256).hexdigest()


async def create_webhook(
    session: AsyncSession,
    data: WebhookCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> WebhookSubscription:
    """Register a new webhook endpoint under the organization schema."""
    sub = WebhookSubscription(
        url=data.url.strip(),
        secret_token=data.secret_token,
        subscribed_events=data.subscribed_events,
        description=data.description,
        is_active=True,
    )
    session.add(sub)
    await session.flush()
    await session.refresh(sub)

    await record_audit_log(
        session,
        entity_type="webhook",
        entity_id=str(sub.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"url": sub.url, "events": sub.subscribed_events},
    )
    return sub


async def get_webhook(
    session: AsyncSession, webhook_id: uuid.UUID
) -> WebhookSubscription:
    """Fetch webhook subscription by ID."""
    stmt = select(WebhookSubscription).where(WebhookSubscription.id == webhook_id)
    res = await session.execute(stmt)
    sub = res.scalar_one_or_none()
    if not sub:
        raise NotFoundError(
            f"Webhook subscription {webhook_id} not found in this organization"
        )
    return sub


async def replace_webhook(
    session: AsyncSession,
    webhook_id: uuid.UUID,
    data: WebhookCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> WebhookSubscription:
    """Full update / replace of webhook subscription."""
    sub = await get_webhook(session, webhook_id)
    old_state = {
        "url": sub.url,
        "events": sub.subscribed_events,
        "is_active": sub.is_active,
    }

    sub.url = data.url.strip()
    sub.secret_token = data.secret_token
    sub.subscribed_events = data.subscribed_events
    sub.description = data.description

    await session.flush()
    await session.refresh(sub)
    await record_audit_log(
        session,
        entity_type="webhook",
        entity_id=str(sub.id),
        action="replace",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "url": sub.url,
            "events": sub.subscribed_events,
            "is_active": sub.is_active,
        },
    )
    return sub


async def update_webhook(
    session: AsyncSession,
    webhook_id: uuid.UUID,
    data: WebhookUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> WebhookSubscription:
    """Partial update of webhook subscription."""
    sub = await get_webhook(session, webhook_id)
    old_state = {
        "url": sub.url,
        "events": sub.subscribed_events,
        "is_active": sub.is_active,
    }

    if data.url is not None:
        sub.url = data.url.strip()
    if data.secret_token is not None:
        sub.secret_token = data.secret_token
    if data.subscribed_events is not None:
        sub.subscribed_events = data.subscribed_events
    if data.is_active is not None:
        sub.is_active = data.is_active
    if data.description is not None:
        sub.description = data.description

    await session.flush()
    await session.refresh(sub)
    await record_audit_log(
        session,
        entity_type="webhook",
        entity_id=str(sub.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "url": sub.url,
            "events": sub.subscribed_events,
            "is_active": sub.is_active,
        },
    )
    return sub


async def list_webhooks(
    session: AsyncSession,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[WebhookSubscription], PaginationMeta]:
    """List webhook subscriptions in the organization with pagination."""
    stmt = select(WebhookSubscription).order_by(WebhookSubscription.created_at.desc())
    if is_active is not None:
        stmt = stmt.where(WebhookSubscription.is_active == is_active)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def delete_webhook(
    session: AsyncSession,
    webhook_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> None:
    """Remove a webhook subscription."""
    sub = await get_webhook(session, webhook_id)
    await session.delete(sub)
    await session.flush()

    await record_audit_log(
        session,
        entity_type="webhook",
        entity_id=str(webhook_id),
        action="delete",
        actor_id=actor_id,
        actor_role=actor_role,
        details={"url": sub.url},
    )


async def _send_single_webhook(
    webhook_id: uuid.UUID,
    url: str,
    secret: str,
    org_id: str,
    event_type: str,
    payload_bytes: bytes,
    payload_dict: dict[str, Any],
) -> dict[str, Any]:
    """Asynchronously post a signed webhook payload and record delivery log."""
    start_time = time.perf_counter()
    timestamp = int(time.time())
    sig = generate_webhook_signature(secret, payload_bytes, timestamp)
    headers = {
        "Content-Type": "application/json",
        "X-GIS-Auth-Key": secret,
        "x-gis-auth-key": secret,
        "X-Fleet-Event": event_type,
        "X-Fleet-Org": org_id,
        "X-Fleet-Signature": f"t={timestamp},v1={sig}",
        "X-GIS-Event": event_type,
        "X-GIS-Org": org_id,
        "X-GIS-Signature": f"t={timestamp},v1={sig}",
        "x-gis-signature": f"t={timestamp},v1={sig}",
        "X-HMAC-Signature": sig,
    }

    status_code: int | None = None
    response_body: str | None = None
    error_msg: str | None = None
    is_success = False

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(url, content=payload_bytes, headers=headers)
            status_code = resp.status_code
            is_success = 200 <= status_code < 300
            response_body = resp.text[:1000] if resp.text else None
            if not is_success:
                logger.warning(
                    "Webhook endpoint %s returned HTTP %s for event %s",
                    url,
                    resp.status_code,
                    event_type,
                )
    except Exception as e:  # noqa: BLE001
        error_msg = str(e)[:500]
        logger.warning("Failed to dispatch webhook to %s: %s", url, e)

    duration_ms = int((time.perf_counter() - start_time) * 1000)

    # Persist delivery history log in organization schema
    try:
        from jod562_gis_backend.db.session import AsyncSessionLocal
        from jod562_gis_backend.db.tenant import (
            sanitize_schema_name,
            set_tenant_search_path,
        )
        from jod562_gis_backend.models.fleet import WebhookDeliveryLog

        async with AsyncSessionLocal() as bg_session:
            schema = sanitize_schema_name(org_id)
            await set_tenant_search_path(bg_session, schema)
            log_entry = WebhookDeliveryLog(
                webhook_id=webhook_id,
                event_type=event_type,
                target_url=url,
                status_code=status_code,
                is_success=is_success,
                execution_duration_ms=duration_ms,
                payload_json=payload_dict,
                response_body=response_body,
                error_message=error_msg,
            )
            bg_session.add(log_entry)
            await bg_session.commit()
    except Exception as log_err:  # noqa: BLE001
        logger.debug("Failed to record webhook delivery log: %s", log_err)

    return {
        "webhook_id": str(webhook_id),
        "event_type": event_type,
        "target_url": url,
        "status_code": status_code,
        "is_success": is_success,
        "execution_duration_ms": duration_ms,
        "response_body": response_body,
        "error_message": error_msg,
    }


async def _send_app_backend_webhook(
    url: str,
    secret: str,
    org_id: str,
    event_type: str,
    payload_bytes: bytes,
    payload_dict: dict[str, Any],
) -> dict[str, Any]:
    """Asynchronously post a signed webhook payload to central App Backend with backoff and DLQ."""
    start_time = time.perf_counter()
    timestamp = int(time.time())
    sig = generate_webhook_signature(secret, payload_bytes, timestamp)
    headers = {
        "Content-Type": "application/json",
        "X-GIS-Auth-Key": secret,
        "x-gis-auth-key": secret,
        "X-GIS-Event": event_type,
        "X-GIS-Org": org_id,
        "X-Organization-Id": str(org_id),
        "X-GIS-Signature": f"t={timestamp},v1={sig}",
        "x-gis-signature": f"t={timestamp},v1={sig}",
        "X-Fleet-Event": event_type,
        "X-Fleet-Org": org_id,
        "X-Fleet-Signature": f"t={timestamp},v1={sig}",
        "X-HMAC-Signature": sig,
    }

    from jod562_gis_backend.core.config import settings

    retry_delays = [0] + settings.USAGE_BATCH_RETRY_DELAYS
    status_code: int | None = None
    response_body: str | None = None
    error_msg: str | None = None
    is_success = False

    async with httpx.AsyncClient(timeout=10.0) as client:
        for attempt, delay in enumerate(retry_delays):
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                resp = await client.post(url, content=payload_bytes, headers=headers)
                status_code = resp.status_code
                is_success = 200 <= status_code < 300
                response_body = resp.text[:1000] if resp.text else None
                if is_success:
                    logger.debug(
                        "Dispatched webhook event %s to App Backend (%s)",
                        event_type,
                        url,
                    )
                    break
                logger.warning(
                    "App Backend %s returned HTTP %s for event %s on attempt %d: %s",
                    url,
                    status_code,
                    event_type,
                    attempt + 1,
                    resp.text[:500] if resp.text else "",
                )
            except Exception as e:  # noqa: BLE001
                error_msg = str(e)[:500]
                logger.warning(
                    "Error sending webhook to App Backend %s for event %s on attempt %d: %s",
                    url,
                    event_type,
                    attempt + 1,
                    e,
                )

    duration_ms = int((time.perf_counter() - start_time) * 1000)

    if not is_success:
        try:
            from jod562_gis_backend.db.redis import get_redis_client

            redis = get_redis_client()
            dlq_item = {
                "url": url,
                "event": event_type,
                "org_id": org_id,
                "timestamp": timestamp,
                "signature": sig,
                "payload": payload_dict,
                "error": error_msg or f"HTTP {status_code}",
            }
            await redis.lpush(settings.USAGE_DLQ_KEY, orjson.dumps(dlq_item))
            logger.error(
                "Exhausted retries for App Backend webhook %s; stored in DLQ '%s'",
                event_type,
                settings.USAGE_DLQ_KEY,
            )
        except Exception as dlq_err:  # noqa: BLE001
            logger.error("Failed to store failed App Backend event in DLQ: %s", dlq_err)

    return {
        "target_url": url,
        "event_type": event_type,
        "status_code": status_code,
        "is_success": is_success,
        "execution_duration_ms": duration_ms,
        "response_body": response_body,
        "error_message": error_msg,
    }


async def dispatch_webhook_event(
    session: AsyncSession,
    org_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> int:
    """Find all matching active webhooks for this event and dispatch them asynchronously.

    Also forwards to the central App Backend endpoint if configured in settings.
    """
    stmt = select(WebhookSubscription).where(WebhookSubscription.is_active.is_(True))
    res = await session.execute(stmt)
    subs = list(res.scalars().all())

    category_wildcard = f"{event_type.split('.')[0]}.*" if "." in event_type else None

    matching = [
        s
        for s in subs
        if event_type in s.subscribed_events
        or "*" in s.subscribed_events
        or (category_wildcard and category_wildcard in s.subscribed_events)
    ]

    event_id = str(uuid.uuid4())
    org_val = _normalize_org_id(org_id)
    service_route = payload.get("service_route") or (
        f"/v1/billing/{event_type.split('.')[-1]}"
        if event_type.startswith("billing.")
        else f"/v1/fleet/{event_type.replace('.', '/')}"
    )
    envelope = {
        "event_id": event_id,
        "event_type": event_type,
        "event": event_type,
        "service_route": service_route,
        "org_id": org_id,
        "organization_id": org_val,
        "status": payload.get("status", "success"),
        "timestamp": int(time.time()),
        "data": payload,
        **payload,
    }
    payload_bytes = orjson.dumps(envelope)

    for sub in matching:
        asyncio.create_task(
            _send_single_webhook(
                webhook_id=sub.id,
                url=sub.url,
                secret=sub.secret_token,
                org_id=org_id,
                event_type=event_type,
                payload_bytes=payload_bytes,
                payload_dict=envelope,
            )
        )

    # Global System Forwarder: Forward to App Backend if configured
    from jod562_gis_backend.core.config import settings

    app_backend_url = getattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", None)
    if app_backend_url:
        asyncio.create_task(
            _send_app_backend_webhook(
                url=app_backend_url,
                secret=settings.APP_TEAM_HMAC_SECRET,
                org_id=org_id,
                event_type=event_type,
                payload_bytes=payload_bytes,
                payload_dict=envelope,
            )
        )

    return len(matching)


async def dispatch_system_webhook(
    event_type: str,
    payload: dict[str, Any],
    org_id: str = "system",
) -> bool:
    """Dispatch an event directly to the central App Backend system webhook endpoint."""
    from jod562_gis_backend.core.config import settings

    app_backend_url = getattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", None)
    if not app_backend_url:
        return False

    event_id = str(uuid.uuid4())
    org_val = _normalize_org_id(org_id)
    service_route = payload.get("service_route") or (
        f"/v1/billing/{event_type.split('.')[-1]}"
        if event_type.startswith("billing.")
        else f"/v1/fleet/{event_type.replace('.', '/')}"
    )
    envelope = {
        "event_id": event_id,
        "event_type": event_type,
        "event": event_type,
        "service_route": service_route,
        "org_id": org_id,
        "organization_id": org_val,
        "status": payload.get("status", "success"),
        "timestamp": int(time.time()),
        "data": payload,
        **payload,
    }
    payload_bytes = orjson.dumps(envelope)

    asyncio.create_task(
        _send_app_backend_webhook(
            url=app_backend_url,
            secret=settings.APP_TEAM_HMAC_SECRET,
            org_id=org_id,
            event_type=event_type,
            payload_bytes=payload_bytes,
            payload_dict=envelope,
        )
    )
    return True


async def send_test_webhook(
    session: AsyncSession,
    webhook_id: uuid.UUID,
    org_id: str,
    event_type: str = "webhook.test",
    custom_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Manually dispatch a signed test ping event to verify webhook receiver endpoint."""
    sub = await get_webhook(session, webhook_id)
    payload_data = custom_payload or {
        "test": True,
        "message": "Ping event from JOD562 GIS Fleet Engine",
        "webhook_id": str(sub.id),
        "target_url": sub.url,
        "dispatched_at": int(time.time()),
        "service_route": "/v1/webhooks/test",
    }
    event_id = str(uuid.uuid4())
    org_val = _normalize_org_id(org_id)
    service_route = payload_data.get("service_route") or "/v1/webhooks/test"
    envelope = {
        "event_id": event_id,
        "event_type": event_type,
        "event": event_type,
        "service_route": service_route,
        "org_id": org_id,
        "organization_id": org_val,
        "status": "success",
        "timestamp": int(time.time()),
        "data": payload_data,
    }
    payload_bytes = orjson.dumps(envelope)
    return await _send_single_webhook(
        webhook_id=sub.id,
        url=sub.url,
        secret=sub.secret_token,
        org_id=org_id,
        event_type=event_type,
        payload_bytes=payload_bytes,
        payload_dict=envelope,
    )


async def list_webhook_deliveries(
    session: AsyncSession,
    webhook_id: uuid.UUID | None = None,
    is_success: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Any], PaginationMeta]:
    """Retrieve historical delivery attempts for a webhook or organization with pagination."""
    from jod562_gis_backend.models.fleet import WebhookDeliveryLog

    stmt = (
        select(WebhookDeliveryLog)
        .options(selectinload(WebhookDeliveryLog.subscription))
        .order_by(WebhookDeliveryLog.created_at.desc())
    )
    if webhook_id:
        stmt = stmt.where(WebhookDeliveryLog.webhook_id == webhook_id)
    if is_success is not None:
        stmt = stmt.where(WebhookDeliveryLog.is_success == is_success)

    return await paginate_query(session, stmt, limit=limit, offset=offset)
