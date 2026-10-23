import uuid
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jod562_gis_backend.db.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from jod562_gis_backend.models.fleet import VehicleModel


class UserVehicle(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Personal/consumer vehicle profile owned by an individual user (common schema)."""

    __tablename__ = "user_vehicles"
    __table_args__ = (
        Index("ix_user_vehicles_user_active", "user_id", "is_active"),
        Index("ix_user_vehicles_plate", "license_plate"),
        Index("ix_user_vehicles_model_id", "model_id"),
        {"schema": "common"},
    )

    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    nickname: Mapped[str] = mapped_column(String(64), nullable=False)
    license_plate: Mapped[str | None] = mapped_column(String(32), nullable=True)
    vehicle_type: Mapped[str] = mapped_column(String(32), nullable=False, default="car")
    fuel_type: Mapped[str] = mapped_column(String(32), nullable=False, default="petrol")

    model_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("common.vehicle_models.id", ondelete="RESTRICT"),
        nullable=False,
    )

    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )

    model_spec: Mapped[VehicleModel] = relationship("VehicleModel")
