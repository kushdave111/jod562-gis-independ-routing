from decimal import Decimal

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, synonym

from jod562_gis_backend.db.base import Base, BigIntPrimaryKeyMixin, GISAuditMixin


class PlaceName(GISAuditMixin, Base):
    __tablename__ = "places_name"
    __table_args__ = (
        PrimaryKeyConstraint("id", "state_code", name="pk_places_name"),
        Index("idx_places_name_unique_id", "unique_id"),
        Index("idx_places_name_roman", "roman"),
        Index("idx_places_name_text", "text"),
        Index("idx_places_name_geom", "geom", postgresql_using="gist"),
        Index(
            "idx_places_name_roman_trgm",
            "roman",
            postgresql_using="gin",
            postgresql_ops={"roman": "gin_trgm_ops"},
        ),
        Index(
            "idx_places_name_text_trgm",
            "text",
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
        ),
        Index(
            "idx_places_name_hindi_trgm",
            "hindi",
            postgresql_using="gin",
            postgresql_ops={"hindi": "gin_trgm_ops"},
        ),
        {
            "postgresql_partition_by": "LIST (state_code)",
            "comment": "Multilingual gazetteer containing place names across 22 official Indian languages, partitioned by state",
        },
    )

    id: Mapped[int] = mapped_column(BigInteger, autoincrement=True)
    state_code: Mapped[str] = mapped_column(String(10), nullable=False, default="IN")
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
    objectid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    objectid_1: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feature: Mapped[str | None] = mapped_column(String(100), nullable=True)
    text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gmrotation: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    color: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[int | None] = mapped_column(Integer, nullable=True)
    font: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unique_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    svy_date: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    orig_fid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fid_2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    objectid_12: Mapped[int | None] = mapped_column(Integer, nullable=True)
    everest_sh: Mapped[str | None] = mapped_column(String(100), nullable=True)
    osm_sheet_: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated: Mapped[str | None] = mapped_column(String(50), nullable=True)
    restricted: Mapped[str | None] = mapped_column(String(50), nullable=True)
    responsibi: Mapped[str | None] = mapped_column(String(100), nullable=True)
    shape_leng: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True)
    fid_12: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True)
    feature_1: Mapped[str | None] = mapped_column(String(100), nullable=True)
    text_1: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # 22 Official Regional Languages of India + Roman/English
    hindi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bengali: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gujarati: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kannada: Mapped[str | None] = mapped_column(String(255), nullable=True)
    malayalam: Mapped[str | None] = mapped_column(String(255), nullable=True)
    marathi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    punjabi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tamil: Mapped[str | None] = mapped_column(String(255), nullable=True)
    telugu: Mapped[str | None] = mapped_column(String(255), nullable=True)
    roman: Mapped[str | None] = mapped_column(String(255), nullable=True)
    assamese: Mapped[str | None] = mapped_column(String(255), nullable=True)
    objectid_2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bodo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dogri: Mapped[str | None] = mapped_column(String(255), nullable=True)
    konkani: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kashmiri: Mapped[str | None] = mapped_column(String(255), nullable=True)
    maithili: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manipuri: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nepali: Mapped[str | None] = mapped_column(String(255), nullable=True)
    oriya: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sindhi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sanskrit: Mapped[str | None] = mapped_column(String(255), nullable=True)
    santhali: Mapped[str | None] = mapped_column(String(255), nullable=True)
    urdu: Mapped[str | None] = mapped_column(String(255), nullable=True)

    qc_status: Mapped[str | None] = mapped_column(
        String(50), nullable=True, default="passed"
    )


class PointOfInterest(GISAuditMixin, Base):
    __tablename__ = "points_of_interest"
    __table_args__ = (
        PrimaryKeyConstraint("id", "state_code", name="pk_points_of_interest"),
        Index("idx_pois_state_code", "state_code"),
        Index("idx_pois_place_id", "place_id"),
        Index("idx_pois_category", "category"),
        Index("idx_pois_type", "type"),
        Index("idx_pois_geom", "geom", postgresql_using="gist"),
        Index(
            "idx_pois_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "idx_pois_address_trgm",
            "address",
            postgresql_using="gin",
            postgresql_ops={"address": "gin_trgm_ops"},
        ),
        CheckConstraint(
            "latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)",
            name="ck_pois_lat_range",
        ),
        CheckConstraint(
            "longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0)",
            name="ck_pois_lon_range",
        ),
        {
            "postgresql_partition_by": "LIST (state_code)",
            "comment": "Points of Interest with address, contact, and category metadata, partitioned by state",
        },
    )

    id: Mapped[int] = mapped_column(BigInteger, autoincrement=True, sort_order=-100)
    state_code: Mapped[str] = mapped_column(String(10), nullable=False, default="IN")
    place_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str | None] = mapped_column("name", Text, nullable=True)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    subcategories: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[str | None] = mapped_column("type", Text, nullable=True)
    priority: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    min_zoom: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=11, server_default="11"
    )
    display_on_map: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True, server_default="true"
    )
    is_custom: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=False, server_default="false"
    )
    price_rate: Mapped[str | None] = mapped_column(Text, nullable=True)
    rating_value: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=3, scale=2), nullable=True
    )
    review_count: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    hours: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    emails: Mapped[str | None] = mapped_column(Text, nullable=True)
    socials: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    check_in_time: Mapped[str | None] = mapped_column(Text, nullable=True)
    check_out_time: Mapped[str | None] = mapped_column(Text, nullable=True)
    transit_info: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
    qc_status: Mapped[str | None] = mapped_column(
        String(50), nullable=True, default="passed", server_default="'passed'"
    )

    # Backward compatibility synonyms
    place_name = synonym("name")
    place_type = synonym("type")
    category_group = synonym("category")
    full_address = synonym("address")
    contact_number = synonym("phone")


class PoiBuilding(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "pois_buildings"
    __table_args__ = (
        Index("idx_pois_bld_place_id", "place_id"),
        Index("idx_pois_bld_place_type", "place_type"),
        Index("idx_pois_bld_geom", "geom", postgresql_using="gist"),
        Index(
            "idx_pois_bld_name_trgm",
            "place_name",
            postgresql_using="gin",
            postgresql_ops={"place_name": "gin_trgm_ops"},
        ),
        Index(
            "idx_pois_bld_address_trgm",
            "full_address",
            postgresql_using="gin",
            postgresql_ops={"full_address": "gin_trgm_ops"},
        ),
        CheckConstraint(
            "latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)",
            name="ck_pois_bld_lat_range",
        ),
        CheckConstraint(
            "longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0)",
            name="ck_pois_bld_lon_range",
        ),
        {"comment": "Building-associated points of interest"},
    )

    place_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    place_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    place_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
