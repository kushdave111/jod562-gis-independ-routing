import logging
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import AuditLog
from jod562_gis_backend.schemas.common import PaginationMeta

logger = logging.getLogger(__name__)


async def record_audit_log(
    session: AsyncSession,
    entity_type: str,
    entity_id: str,
    action: str,
    actor_id: str | None = None,
    actor_role: str | None = None,
    old_state: dict[str, Any] | None = None,
    new_state: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Record an operational audit log entry within the tenant's active schema."""
    entry = AuditLog(
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state=new_state,
        details=details,
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_audit_logs(
    session: AsyncSession,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], PaginationMeta]:
    """Retrieve chronological audit logs for the organization with pagination."""
    stmt = select(AuditLog).order_by(desc(AuditLog.created_at))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == str(entity_id))

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def get_audit_log(session: AsyncSession, log_id: int) -> AuditLog:
    """Fetch an audit log entry by ID."""
    stmt = select(AuditLog).where(AuditLog.id == log_id)
    res = await session.execute(stmt)
    log = res.scalar_one_or_none()
    if not log:
        raise NotFoundError(f"Audit log entry {log_id} not found")
    return log
