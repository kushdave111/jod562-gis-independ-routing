from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    Float,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, BigIntPrimaryKeyMixin, GISAuditMixin


class WaterbodyLine(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "waterbody_line"
    __table_args__ = (
        Index("idx_waterbody_line_osm_id", "osm_id"),
        Index("idx_waterbody_line_fclass", "fclass"),
        Index("idx_waterbody_line_name", "name"),
        Index("idx_waterbody_line_geom", "geom", postgresql_using="gist"),
        {"comment": "Linear water features: rivers, canals, and streams"},
    )

    osm_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fclass: Mapped[str | None] = mapped_column(String(50), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False), nullable=False
    )


class WaterbodyPolygon(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "waterbody_polygon"
    __table_args__ = (
        Index("idx_waterbody_poly_osm_id", "osm_id"),
        Index("idx_waterbody_poly_fclass", "fclass"),
        Index("idx_waterbody_poly_name", "name"),
        Index("idx_waterbody_poly_area", "area_sq_m"),
        Index("idx_waterbody_poly_geom", "geom", postgresql_using="gist"),
        {"comment": "Areal water features: lakes, reservoirs, ponds, and basins"},
    )

    osm_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fclass: Mapped[str | None] = mapped_column(String(50), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    area_sq_m: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )
