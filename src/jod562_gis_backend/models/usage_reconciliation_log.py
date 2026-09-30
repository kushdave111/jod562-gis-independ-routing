from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, UUIDPrimaryKeyMixin


class UsageReconciliationLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "usage_reconciliation_log"

    org_id: Mapped[str] = mapped_column(String(64), index=True)
    key_id: Mapped[str] = mapped_column(String(64), index=True)
    endpoint: Mapped[str] = mapped_column(String(64), index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    count: Mapped[int] = mapped_column(BigInteger, default=0)
    batch_id: Mapped[str] = mapped_column(String(64), index=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    row_type: Mapped[str] = mapped_column(String(32), default="flush")
    status: Mapped[str] = mapped_column(String(8), default="2xx")
    error_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_usage_recon_org_window", "org_id", "window_start"),
        Index("ix_usage_recon_key_endpoint_status", "key_id", "endpoint", "status"),
    )
