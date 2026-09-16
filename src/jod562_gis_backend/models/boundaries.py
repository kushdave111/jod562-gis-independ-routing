from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, BigIntPrimaryKeyMixin, GISAuditMixin


class StateBoundary(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "state_boundary"
    __table_args__ = (
        Index("idx_state_boundary_state", "state"),
        Index("idx_state_boundary_geom", "geom", postgresql_using="gist"),
        {"comment": "State and Union Territory boundaries of India"},
    )

    objectid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    shape_length: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True
    )
    shape_area: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    country: Mapped[str | None] = mapped_column(
        String(50), nullable=True, default="India"
    )
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class DistrictBoundary(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "district_boundary"
    __table_args__ = (
        Index("idx_district_boundary_district", "district"),
        Index("idx_district_boundary_state_ut", "state_ut"),
        Index("idx_district_boundary_geom", "geom", postgresql_using="gist"),
        {"comment": "District level administrative boundaries"},
    )

    objectid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    state_ut: Mapped[str | None] = mapped_column(String(100), nullable=True)
    district: Mapped[str] = mapped_column(String(100), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    shape_length: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True
    )
    shape_area: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class SubDistrict(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "sub_district"
    __table_args__ = (
        Index("idx_sub_district_name", "sub_district"),
        Index("idx_sub_district_district", "district"),
        Index("idx_sub_district_geom", "geom", postgresql_using="gist"),
        {"comment": "Sub-district / Tehsil / Taluka administrative boundaries"},
    )

    objectid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    state_ut: Mapped[str | None] = mapped_column(String(100), nullable=True)
    district: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sub_district: Mapped[str] = mapped_column(String(100), nullable=False)
    subdistrict_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    shape_length: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True
    )
    shape_area: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class Pincode(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "pincodes"
    __table_args__ = (
        Index("idx_pincodes_pincode", "pincode", unique=True),
        Index("idx_pincodes_state_code", "state_code"),
        Index("idx_pincodes_geom", "geom", postgresql_using="gist"),
        CheckConstraint("pincode ~ '^[1-9][0-9]{5}$'", name="ck_valid_indian_pincode"),
        {"comment": "Postal Index Number (PIN) boundary polygons"},
    )

    pincode: Mapped[str] = mapped_column(String(10), nullable=False)
    office_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    division: Mapped[str | None] = mapped_column(Text, nullable=True)
    region: Mapped[str | None] = mapped_column(Text, nullable=True)
    circle: Mapped[str | None] = mapped_column(Text, nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class Lulc(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "lulc"
    __table_args__ = (
        Index("idx_lulc_class", "lulc_class"),
        Index("idx_lulc_state_code", "state_code"),
        Index("idx_lulc_geom", "geom", postgresql_using="gist"),
        {"comment": "Land Use and Land Cover classification zones"},
    )

    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lulc_class: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lulc_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class TransportArea(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "transport_areas"
    __table_args__ = (
        Index("idx_transport_areas_fclass", "fclass"),
        Index("idx_transport_areas_source_obj", "source_object_id"),
        Index("idx_transport_areas_geom", "geom", postgresql_using="gist"),
        CheckConstraint("area_sq_m >= 0", name="ck_transport_areas_area_positive"),
        CheckConstraint(
            "perimeter_m >= 0", name="ck_transport_areas_perimeter_positive"
        ),
        {"comment": "Transportation hub zones, depots, terminals, and stations"},
    )

    source_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fclass: Mapped[str | None] = mapped_column(String(50), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    area_sq_m: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    perimeter_m: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True
    )
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )
