from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jod562_gis_backend.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from jod562_gis_backend.models.enterprise import Enterprise
    from jod562_gis_backend.models.organization import Organization


class ApiKey(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "api_keys"

    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    enterprise_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("enterprises.id", ondelete="CASCADE"), index=True
    )
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    org_name: Mapped[str] = mapped_column(String(255), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    monthly_quota: Mapped[int] = mapped_column(Integer, default=100_000)
    monthly_usage: Mapped[int] = mapped_column(Integer, default=0)

    # Extended replica fields from Application Backend
    app_key_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    key_type: Mapped[str] = mapped_column(String(32), default="publishable")
    environment: Mapped[str] = mapped_column(String(32), default="live")
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    scopes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    allowed_web_origins: Mapped[list[str]] = mapped_column(JSONB, default=list)
    allowed_android_apps: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    allowed_ios_bundle_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)

    enterprise: Mapped[Enterprise] = relationship(
        "Enterprise", back_populates="api_keys"
    )
    organization: Mapped[Organization] = relationship(
        "Organization", back_populates="api_keys"
    )
