from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jod562_gis_backend.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from jod562_gis_backend.models.api_key import ApiKey
    from jod562_gis_backend.models.organization import Organization


class Enterprise(TimestampMixin, Base):
    __tablename__ = "enterprises"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)

    # 1 Enterprise has many organizations
    organizations: Mapped[list[Organization]] = relationship(
        "Organization", back_populates="enterprise", cascade="all, delete-orphan"
    )

    # 1 Enterprise has many API keys across its organizations
    api_keys: Mapped[list[ApiKey]] = relationship(
        "ApiKey", back_populates="enterprise", cascade="all, delete-orphan"
    )
