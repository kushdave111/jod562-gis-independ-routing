from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    Index,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, GISAuditMixin


class BuildingFootprint(GISAuditMixin, Base):
    __tablename__ = "building_footprints"
    __table_args__ = (
        PrimaryKeyConstraint("id", "state_code", name="pk_building_footprints"),
        Index("idx_building_footprints_source_obj", "source_object_id"),
        Index("idx_building_footprints_usage", "building_usage"),
        Index("idx_building_footprints_geom", "geom", postgresql_using="gist"),
        CheckConstraint(
            "area_sq_m IS NULL OR area_sq_m >= 0", name="ck_building_area_positive"
        ),
        CheckConstraint(
            "perimeter_m IS NULL OR perimeter_m >= 0",
            name="ck_building_perimeter_positive",
        ),
        {
            "postgresql_partition_by": "LIST (state_code)",
            "comment": "Building polygon footprints with structure type and footprint metrics, partitioned by state",
        },
    )

    id: Mapped[int] = mapped_column(BigInteger, autoincrement=True)
    state_code: Mapped[str] = mapped_column(String(10), nullable=False, default="IN")
    source_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_layer_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    building_usage: Mapped[str | None] = mapped_column(String(100), nullable=True)
    building_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    perimeter_m: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True
    )
    area_sq_m: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )
