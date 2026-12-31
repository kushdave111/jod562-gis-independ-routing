from datetime import date
from decimal import Decimal

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, BigIntPrimaryKeyMixin, GISAuditMixin


class RoadNetwork(GISAuditMixin, Base):
    __tablename__ = "road_networks"
    __table_args__ = (
        PrimaryKeyConstraint("id", "state_code", name="pk_road_networks"),
        Index("idx_road_networks_road_id", "road_id"),
        Index("idx_road_networks_ref", "ref"),
        Index("idx_road_networks_class_status", "road_class", "status"),
        Index("idx_road_networks_geom", "geom", postgresql_using="gist"),
        CheckConstraint(
            "max_speed_kmh IS NULL OR max_speed_kmh >= 0",
            name="ck_roads_speed_positive",
        ),
        {
            "postgresql_partition_by": "LIST (state_code)",
            "comment": "Road network edges with multimodal vehicle routing attributes, partitioned by state",
        },
    )

    id: Mapped[int] = mapped_column(BigInteger, autoincrement=True)
    state_code: Mapped[str] = mapped_column(String(10), nullable=False)
    road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    road_class: Mapped[str | None] = mapped_column(String(50), nullable=True)
    road_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    oneway: Mapped[str | None] = mapped_column(String(10), nullable=True, default="no")
    max_speed_kmh: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    vertical_level: Mapped[float | None] = mapped_column(
        Float(precision=53), nullable=True, default=0.0
    )
    surface: Mapped[str | None] = mapped_column(String(30), nullable=True)
    bridge: Mapped[str | None] = mapped_column(String(20), nullable=True, default="no")
    tunnel: Mapped[str | None] = mapped_column(String(20), nullable=True, default="no")
    toll: Mapped[str | None] = mapped_column(String(20), nullable=True, default="no")
    road_width_m: Mapped[str | None] = mapped_column(String(20), nullable=True)
    lane_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=1)
    access: Mapped[str | None] = mapped_column(String(50), nullable=True, default="yes")
    ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    max_speed_walk_kmh: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=5
    )
    max_speed_bicycle_kmh: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=15
    )
    max_speed_motorcycle_kmh: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_speed_car_kmh: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_speed_hgv_kmh: Mapped[int | None] = mapped_column(Integer, nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False), nullable=False
    )

    # Roads use 'live' (migration u1v2w3x4y5z6 merged 'active' into it); other GIS tables keep 'active'.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'live'")
    )

    # Extended road routing and elevation attributes (aligned with 10.10.0.1 schema)
    max_height_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    max_weight_t: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    max_axle_load_t: Mapped[Decimal | None] = mapped_column(
        Numeric(7, 2), nullable=True
    )
    max_length_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    hgv: Mapped[str | None] = mapped_column(Text, nullable=True)
    hgv_conditional: Mapped[str | None] = mapped_column(Text, nullable=True)
    toll_fee_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    vertical_layer: Mapped[int | None] = mapped_column(
        Integer, nullable=True, server_default="0"
    )
    is_service_under_flyover: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, server_default="false"
    )
    uturn_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[str | None] = mapped_column(
        Text, nullable=True, server_default="'proprietary'"
    )
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class TurnRestrictionRuleLine(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "turn_restriction_rules_lines"
    __table_args__ = (
        Index("idx_turn_lines_from_to", "from_road_id", "to_road_id"),
        Index("idx_turn_lines_geom", "geom", postgresql_using="gist"),
        {"comment": "Line-based turn restriction rules for road routing"},
    )

    from_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restriction: Mapped[str | None] = mapped_column(String(50), nullable=True)
    time_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    time_to: Mapped[str | None] = mapped_column(String(10), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False), nullable=False
    )

    # Roads use 'live' (migration u1v2w3x4y5z6 merged 'active' into it); other GIS tables keep 'active'.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'live'")
    )

    # Extended road routing and elevation attributes (aligned with 10.10.0.1 schema)
    max_height_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    max_weight_t: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    max_axle_load_t: Mapped[Decimal | None] = mapped_column(
        Numeric(7, 2), nullable=True
    )
    max_length_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    hgv: Mapped[str | None] = mapped_column(Text, nullable=True)
    hgv_conditional: Mapped[str | None] = mapped_column(Text, nullable=True)
    toll_fee_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    vertical_layer: Mapped[int | None] = mapped_column(
        Integer, nullable=True, server_default="0"
    )
    is_service_under_flyover: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, server_default="false"
    )
    uturn_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[str | None] = mapped_column(
        Text, nullable=True, server_default="'proprietary'"
    )
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class TurnRestrictionRulePoint(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "turn_restriction_rules_points"
    __table_args__ = (
        Index("idx_turn_points_from_to", "from_road_id", "to_road_id"),
        Index("idx_turn_points_geom", "geom", postgresql_using="gist"),
        {"comment": "Point-based turn restriction rules for road routing"},
    )

    from_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restriction: Mapped[str | None] = mapped_column(String(50), nullable=True)
    time_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    time_to: Mapped[str | None] = mapped_column(String(10), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )


class TurnRestrictionRulePolygon(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "turn_restriction_rules_polygons"
    __table_args__ = (
        Index("idx_turn_polygons_from_to", "from_road_id", "to_road_id"),
        Index("idx_turn_polygons_geom", "geom", postgresql_using="gist"),
        {"comment": "Zone / polygon-based turn restriction rules for road routing"},
    )

    from_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_road_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restriction: Mapped[str | None] = mapped_column(String(50), nullable=True)
    time_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    time_to: Mapped[str | None] = mapped_column(String(10), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )


class RailNetwork(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "rail_networks"
    __table_args__ = (
        Index("idx_rail_networks_rail_id", "rail_id"),
        Index("idx_rail_networks_geom", "geom", postgresql_using="gist"),
        {"comment": "Railway tracks, lines, and sidings"},
    )

    rail_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    class_: Mapped[str | None] = mapped_column("class", String(50), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    layer: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bridge: Mapped[str | None] = mapped_column(String(20), nullable=True, default="no")
    tunnel: Mapped[str | None] = mapped_column(String(20), nullable=True, default="no")
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False), nullable=False
    )

    # Roads use 'live' (migration u1v2w3x4y5z6 merged 'active' into it); other GIS tables keep 'active'.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'live'")
    )

    # Extended road routing and elevation attributes (aligned with 10.10.0.1 schema)
    max_height_m: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    max_weight_t: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    max_axle_load_t: Mapped[Decimal | None] = mapped_column(
        Numeric(7, 2), nullable=True
    )
    max_length_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    hgv: Mapped[str | None] = mapped_column(Text, nullable=True)
    hgv_conditional: Mapped[str | None] = mapped_column(Text, nullable=True)
    toll_fee_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    vertical_layer: Mapped[int | None] = mapped_column(
        Integer, nullable=True, server_default="0"
    )
    is_service_under_flyover: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, server_default="false"
    )
    uturn_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[str | None] = mapped_column(
        Text, nullable=True, server_default="'proprietary'"
    )
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class BusStopUpbound(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "bus_stops_upbound"
    __table_args__ = (
        Index("idx_bus_stops_upbound_route", "bus_route_number", "bus_stop_name"),
        Index("idx_bus_stops_upbound_road", "road_id"),
        Index("idx_bus_stops_upbound_geom", "geom", postgresql_using="gist"),
        {"comment": "Upbound direction bus stops and transit boarding points"},
    )

    source_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    road_id: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    bus_stop_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bus_route: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bus_route_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ward: Mapped[str | None] = mapped_column(String(100), nullable=True)
    zone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )


class BusStopDownbound(BigIntPrimaryKeyMixin, GISAuditMixin, Base):
    __tablename__ = "bus_stops_downbound"
    __table_args__ = (
        Index("idx_bus_stops_downbound_route", "bus_route_number", "bus_stop_name"),
        Index("idx_bus_stops_downbound_road", "road_id"),
        Index("idx_bus_stops_downbound_geom", "geom", postgresql_using="gist"),
        {"comment": "Downbound direction bus stops and transit boarding points"},
    )

    source_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    road_id: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    bus_stop_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bus_route: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bus_route_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ward: Mapped[str | None] = mapped_column(String(100), nullable=True)
    zone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
