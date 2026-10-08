import logging
import uuid
from datetime import UTC, datetime

import orjson
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.schemas.fleet import SOSAlertRequest, SOSAlertResponse
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.fleet.registries import get_driver
from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

logger = logging.getLogger(__name__)


async def trigger_sos_alert(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    data: SOSAlertRequest,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> SOSAlertResponse:
    """Handle high-priority driver SOS emergency signal with instant multi-channel fan-out."""
    driver = await get_driver(session, data.driver_id)
    alert_id = uuid.uuid4()
    now = datetime.now(UTC)

    payload = {
        "alert_id": str(alert_id),
        "event": "sos.triggered",
        "driver_id": str(driver.id),
        "driver_name": driver.name,
        "driver_phone": driver.phone,
        "vehicle_id": str(driver.current_vehicle_id)
        if driver.current_vehicle_id
        else None,
        "incident_type": data.incident_type,
        "latitude": data.latitude,
        "longitude": data.longitude,
        "details": data.details,
        "timestamp": now.isoformat(),
    }

    # 1. Immediate Redis Pub/Sub Broadcast to emergency channel and fleet tracking
    payload_str = orjson.dumps(payload).decode("utf-8")
    await redis.publish(f"fleet:{org_id}:sos", payload_str)
    await redis.publish(f"fleet:{org_id}:tracking", payload_str)

    # 2. Immutable Audit Log with emergency severity
    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="sos_triggered",
        actor_id=actor_id or str(driver.id),
        actor_role=actor_role or "driver",
        details={
            "alert_id": str(alert_id),
            "incident_type": data.incident_type,
            "latitude": data.latitude,
            "longitude": data.longitude,
            "details": data.details,
        },
    )

    # 3. Asynchronous Webhook Dispatch
    await dispatch_webhook_event(session, org_id, "sos.triggered", payload)

    return SOSAlertResponse(
        alert_id=alert_id,
        driver_id=driver.id,
        status="dispatched",
        incident_type=data.incident_type,
        acknowledged_at=now,
        dispatched_channels=["websocket", "webhooks", "audit_log"],
    )
