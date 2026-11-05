from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jod562_gis_backend.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jod562_gis_backend.models.api_key import ApiKey
    from jod562_gis_backend.models.enterprise import Enterprise


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    enterprise_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("enterprises.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    schema_name: Mapped[str] = mapped_column(String(64), nullable=False)

    # Relationships
    enterprise: Mapped[Enterprise] = relationship(
        "Enterprise", back_populates="organizations"
    )
    api_keys: Mapped[list[ApiKey]] = relationship(
        "ApiKey", back_populates="organization", cascade="all, delete-orphan"
    )
