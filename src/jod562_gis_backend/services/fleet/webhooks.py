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

from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.models.fleet import WebhookSubscription
from jod562_gis_backend.schemas.fleet import WebhookCreate, WebhookUpdate
from jod562_gis_backend.services.fleet.audit import record_audit_log

logger = logging.getLogger(__name__)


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
) -> list[WebhookSubscription]:
    """List webhook subscriptions in the organization."""
    stmt = (
        select(WebhookSubscription)
        .order_by(WebhookSubscription.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if is_active is not None:
        stmt = stmt.where(WebhookSubscription.is_active == is_active)

    res = await session.execute(stmt)
    return list(res.scalars().all())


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
    url: str,
    secret: str,
    org_id: str,
    event_type: str,
    payload_bytes: bytes,
) -> None:
    """Asynchronously post a signed webhook payload."""
    timestamp = int(time.time())
    sig = generate_webhook_signature(secret, payload_bytes, timestamp)
    headers = {
        "Content-Type": "application/json",
        "X-Fleet-Event": event_type,
        "X-Fleet-Org": org_id,
        "X-Fleet-Signature": f"t={timestamp},v1={sig}",
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(url, content=payload_bytes, headers=headers)
            if resp.status_code >= 400:
                logger.warning(
                    "Webhook endpoint %s returned HTTP %s for event %s",
                    url,
                    resp.status_code,
                    event_type,
                )
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to dispatch webhook to %s: %s", url, e)


async def dispatch_webhook_event(
    session: AsyncSession,
    org_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> int:
    """Find all matching active webhooks for this event and dispatch them asynchronously."""
    stmt = select(WebhookSubscription).where(WebhookSubscription.is_active.is_(True))
    res = await session.execute(stmt)
    subs = list(res.scalars().all())

    matching = [
        s
        for s in subs
        if event_type in s.subscribed_events or "*" in s.subscribed_events
    ]
    if not matching:
        return 0

    envelope = {
        "event": event_type,
        "org_id": org_id,
        "timestamp": int(time.time()),
        "data": payload,
    }
    payload_bytes = orjson.dumps(envelope)

    for sub in matching:
        asyncio.create_task(
            _send_single_webhook(
                url=sub.url,
                secret=sub.secret_token,
                org_id=org_id,
                event_type=event_type,
                payload_bytes=payload_bytes,
            )
        )

    return len(matching)
