from sqlalchemy import Boolean, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, TimestampMixin


class MapStyle(TimestampMixin, Base):
    """Database-backed Mapbox GL Style Specification (v8) record.

    One row per style_id (e.g. 'light', 'dark', 'satellite-hybrid').
    The style_json is stored with __BASE__ placeholder for the tile server
    base URL, which is substituted at serve time by the service layer.
    """

    __tablename__ = "map_styles"
    __table_args__ = {"schema": "common"}

    style_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    style_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
