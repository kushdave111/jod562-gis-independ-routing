"""create all 19 gis tables with postgis, indexes, partitions, and triggers

Revision ID: a1b2c3d4e5f6
Revises: 048a51f28eaa
Create Date: 2026-09-15 19:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "048a51f28eaa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ALL_GIS_TABLES = [
    "state_boundary",
    "district_boundary",
    "sub_district",
    "pincodes",
    "lulc",
    "transport_areas",
    "turn_restriction_rules_lines",
    "turn_restriction_rules_points",
    "turn_restriction_rules_polygons",
    "rail_networks",
    "bus_stops_upbound",
    "bus_stops_downbound",
    "points_of_interest",
    "pois_buildings",
    "waterbody_line",
    "waterbody_polygon",
    "road_networks",
    "building_footprints",
    "places_name",
]


def upgrade() -> None:
    # 1. Extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    # 2. Automated timestamp update trigger function
    op.execute("""
        CREATE OR REPLACE FUNCTION update_timestamp_trigger()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = CURRENT_TIMESTAMP;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

    # 3. State Boundary
    op.create_table(
        "state_boundary",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("objectid", sa.BigInteger(), nullable=True),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("shape_length", sa.Float(precision=53), nullable=True),
        sa.Column("shape_area", sa.Float(precision=53), nullable=True),
        sa.Column(
            "country",
            sa.String(length=50),
            nullable=True,
            server_default=sa.text("'India'"),
        ),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_state_boundary"),
    )
    op.create_index("idx_state_boundary_state", "state_boundary", ["state"])
    op.create_index(
        "idx_state_boundary_geom", "state_boundary", ["geom"], postgresql_using="gist"
    )

    # 4. District Boundary
    op.create_table(
        "district_boundary",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("objectid", sa.BigInteger(), nullable=True),
        sa.Column("state_ut", sa.String(length=100), nullable=True),
        sa.Column("district", sa.String(length=100), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("shape_length", sa.Float(precision=53), nullable=True),
        sa.Column("shape_area", sa.Float(precision=53), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_district_boundary"),
    )
    op.create_index("idx_district_boundary_district", "district_boundary", ["district"])
    op.create_index("idx_district_boundary_state_ut", "district_boundary", ["state_ut"])
    op.create_index(
        "idx_district_boundary_geom",
        "district_boundary",
        ["geom"],
        postgresql_using="gist",
    )

    # 5. Sub-District
    op.create_table(
        "sub_district",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("objectid", sa.BigInteger(), nullable=True),
        sa.Column("state_ut", sa.String(length=100), nullable=True),
        sa.Column("district", sa.String(length=100), nullable=True),
        sa.Column("sub_district", sa.String(length=100), nullable=False),
        sa.Column("subdistrict_type", sa.String(length=50), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("shape_length", sa.Float(precision=53), nullable=True),
        sa.Column("shape_area", sa.Float(precision=53), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sub_district"),
    )
    op.create_index("idx_sub_district_name", "sub_district", ["sub_district"])
    op.create_index("idx_sub_district_district", "sub_district", ["district"])
    op.create_index(
        "idx_sub_district_geom", "sub_district", ["geom"], postgresql_using="gist"
    )

    # 6. Pincodes
    op.create_table(
        "pincodes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("pincode", sa.String(length=10), nullable=False),
        sa.Column("office_name", sa.Text(), nullable=True),
        sa.Column("division", sa.Text(), nullable=True),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("circle", sa.Text(), nullable=True),
        sa.Column("state_code", sa.String(length=10), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pincodes"),
        sa.CheckConstraint(
            "pincode ~ '^[1-9][0-9]{5}$'", name="ck_valid_indian_pincode"
        ),
    )
    op.create_index("idx_pincodes_pincode", "pincodes", ["pincode"], unique=True)
    op.create_index("idx_pincodes_state_code", "pincodes", ["state_code"])
    op.create_index("idx_pincodes_geom", "pincodes", ["geom"], postgresql_using="gist")

    # 7. LULC
    op.create_table(
        "lulc",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("lulc_class", sa.String(length=100), nullable=True),
        sa.Column("lulc_type", sa.String(length=100), nullable=True),
        sa.Column("state_code", sa.String(length=10), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lulc"),
    )
    op.create_index("idx_lulc_class", "lulc", ["lulc_class"])
    op.create_index("idx_lulc_state_code", "lulc", ["state_code"])
    op.create_index("idx_lulc_geom", "lulc", ["geom"], postgresql_using="gist")

    # 8. Transport Areas
    op.create_table(
        "transport_areas",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source_object_id", sa.BigInteger(), nullable=True),
        sa.Column("fclass", sa.String(length=50), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("area_sq_m", sa.Float(precision=53), nullable=True),
        sa.Column("perimeter_m", sa.Float(precision=53), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_transport_areas"),
        sa.CheckConstraint("area_sq_m >= 0", name="ck_transport_areas_area_positive"),
        sa.CheckConstraint(
            "perimeter_m >= 0", name="ck_transport_areas_perimeter_positive"
        ),
    )
    op.create_index("idx_transport_areas_fclass", "transport_areas", ["fclass"])
    op.create_index(
        "idx_transport_areas_source_obj", "transport_areas", ["source_object_id"]
    )
    op.create_index(
        "idx_transport_areas_geom", "transport_areas", ["geom"], postgresql_using="gist"
    )

    # 9, 10, 11. Turn Restrictions
    for geom_type, suffix in [
        ("MULTILINESTRING", "lines"),
        ("POINT", "points"),
        ("MULTIPOLYGON", "polygons"),
    ]:
        table_name = f"turn_restriction_rules_{suffix}"
        op.create_table(
            table_name,
            sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
            sa.Column(
                "status",
                sa.String(length=20),
                server_default=sa.text("'active'"),
                nullable=False,
            ),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column("from_road_id", sa.String(length=64), nullable=True),
            sa.Column("to_road_id", sa.String(length=64), nullable=True),
            sa.Column("restriction", sa.String(length=50), nullable=True),
            sa.Column("time_from", sa.String(length=10), nullable=True),
            sa.Column("time_to", sa.String(length=10), nullable=True),
            sa.Column(
                "geom",
                Geometry(
                    geometry_type=geom_type,
                    srid=4326,
                    from_text=True,
                    spatial_index=False,
                ),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id", name=f"pk_{table_name}"),
        )
        op.create_index(
            f"idx_turn_{suffix}_from_to", table_name, ["from_road_id", "to_road_id"]
        )
        op.create_index(
            f"idx_turn_{suffix}_geom", table_name, ["geom"], postgresql_using="gist"
        )

    # 12. Rail Networks
    op.create_table(
        "rail_networks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("rail_id", sa.String(length=64), nullable=True),
        sa.Column("code", sa.String(length=30), nullable=True),
        sa.Column("class", sa.String(length=50), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("layer", sa.String(length=20), nullable=True),
        sa.Column(
            "bridge",
            sa.String(length=20),
            server_default=sa.text("'no'"),
            nullable=True,
        ),
        sa.Column(
            "tunnel",
            sa.String(length=20),
            server_default=sa.text("'no'"),
            nullable=True,
        ),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTILINESTRING",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rail_networks"),
    )
    op.create_index("idx_rail_networks_rail_id", "rail_networks", ["rail_id"])
    op.create_index(
        "idx_rail_networks_geom", "rail_networks", ["geom"], postgresql_using="gist"
    )

    # 13, 14. Bus Stops Upbound / Downbound
    for table_name in ["bus_stops_upbound", "bus_stops_downbound"]:
        op.create_table(
            table_name,
            sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
            sa.Column(
                "status",
                sa.String(length=20),
                server_default=sa.text("'active'"),
                nullable=False,
            ),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column("source_object_id", sa.BigInteger(), nullable=True),
            sa.Column("road_id", sa.Float(precision=53), nullable=True),
            sa.Column("bus_stop_name", sa.String(length=255), nullable=True),
            sa.Column("bus_route", sa.String(length=255), nullable=True),
            sa.Column("bus_route_number", sa.String(length=50), nullable=True),
            sa.Column("ward", sa.String(length=100), nullable=True),
            sa.Column("zone", sa.String(length=100), nullable=True),
            sa.Column(
                "geom",
                Geometry(
                    geometry_type="POINT",
                    srid=4326,
                    from_text=True,
                    spatial_index=False,
                ),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id", name=f"pk_{table_name}"),
        )
        op.create_index(
            f"idx_{table_name}_route", table_name, ["bus_route_number", "bus_stop_name"]
        )
        op.create_index(f"idx_{table_name}_road", table_name, ["road_id"])
        op.create_index(
            f"idx_{table_name}_geom", table_name, ["geom"], postgresql_using="gist"
        )

    # 15. Points of Interest
    op.create_table(
        "points_of_interest",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("place_id", sa.Integer(), nullable=True),
        sa.Column("latitude", sa.Float(precision=53), nullable=True),
        sa.Column("longitude", sa.Float(precision=53), nullable=True),
        sa.Column("place_type", sa.String(length=100), nullable=True),
        sa.Column("place_name", sa.String(length=255), nullable=True),
        sa.Column("full_address", sa.Text(), nullable=True),
        sa.Column("contact_number", sa.String(length=50), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("category_group", sa.String(length=100), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="POINT", srid=4326, from_text=True, spatial_index=False
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_points_of_interest"),
        sa.CheckConstraint(
            "latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)",
            name="ck_pois_lat_range",
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0)",
            name="ck_pois_lon_range",
        ),
    )
    op.create_index("idx_pois_place_id", "points_of_interest", ["place_id"])
    op.create_index("idx_pois_category_group", "points_of_interest", ["category_group"])
    op.create_index("idx_pois_place_type", "points_of_interest", ["place_type"])
    op.create_index(
        "idx_pois_geom", "points_of_interest", ["geom"], postgresql_using="gist"
    )
    op.execute(
        "CREATE INDEX idx_pois_name_trgm ON points_of_interest USING gin (place_name gin_trgm_ops);"
    )

    # 16. POIs Buildings
    op.create_table(
        "pois_buildings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("place_id", sa.Integer(), nullable=True),
        sa.Column("latitude", sa.Float(precision=53), nullable=True),
        sa.Column("longitude", sa.Float(precision=53), nullable=True),
        sa.Column("place_type", sa.String(length=100), nullable=True),
        sa.Column("place_name", sa.String(length=255), nullable=True),
        sa.Column("full_address", sa.Text(), nullable=True),
        sa.Column("contact_number", sa.String(length=50), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="POINT", srid=4326, from_text=True, spatial_index=False
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pois_buildings"),
        sa.CheckConstraint(
            "latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)",
            name="ck_pois_bld_lat_range",
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0)",
            name="ck_pois_bld_lon_range",
        ),
    )
    op.create_index("idx_pois_bld_place_id", "pois_buildings", ["place_id"])
    op.create_index("idx_pois_bld_place_type", "pois_buildings", ["place_type"])
    op.create_index(
        "idx_pois_bld_geom", "pois_buildings", ["geom"], postgresql_using="gist"
    )
    op.execute(
        "CREATE INDEX idx_pois_bld_name_trgm ON pois_buildings USING gin (place_name gin_trgm_ops);"
    )

    # 17. Waterbody Line
    op.create_table(
        "waterbody_line",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("osm_id", sa.String(length=64), nullable=True),
        sa.Column("code", sa.Integer(), nullable=True),
        sa.Column("fclass", sa.String(length=50), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTILINESTRING",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_waterbody_line"),
    )
    op.create_index("idx_waterbody_line_osm_id", "waterbody_line", ["osm_id"])
    op.create_index("idx_waterbody_line_fclass", "waterbody_line", ["fclass"])
    op.create_index("idx_waterbody_line_name", "waterbody_line", ["name"])
    op.create_index(
        "idx_waterbody_line_geom", "waterbody_line", ["geom"], postgresql_using="gist"
    )

    # 18. Waterbody Polygon
    op.create_table(
        "waterbody_polygon",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("osm_id", sa.String(length=64), nullable=True),
        sa.Column("code", sa.Integer(), nullable=True),
        sa.Column("fclass", sa.String(length=50), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                from_text=True,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_waterbody_polygon"),
    )
    op.create_index("idx_waterbody_poly_osm_id", "waterbody_polygon", ["osm_id"])
    op.create_index("idx_waterbody_poly_fclass", "waterbody_polygon", ["fclass"])
    op.create_index("idx_waterbody_poly_name", "waterbody_polygon", ["name"])
    op.create_index(
        "idx_waterbody_poly_geom",
        "waterbody_polygon",
        ["geom"],
        postgresql_using="gist",
    )

    # 19. PARTITIONED: Road Networks
    op.execute("""
        CREATE TABLE road_networks (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            state_code VARCHAR(10) NOT NULL DEFAULT 'IN',
            road_id VARCHAR(64),
            road_class VARCHAR(50),
            road_name VARCHAR(255),
            oneway VARCHAR(10) DEFAULT 'no',
            max_speed_kmh BIGINT,
            vertical_level DOUBLE PRECISION DEFAULT 0.0,
            surface VARCHAR(30),
            bridge VARCHAR(20) DEFAULT 'no',
            tunnel VARCHAR(20) DEFAULT 'no',
            toll VARCHAR(20) DEFAULT 'no',
            road_width_m VARCHAR(20),
            lane_count BIGINT DEFAULT 1,
            access VARCHAR(50) DEFAULT 'yes',
            ref VARCHAR(64),
            max_speed_walk_kmh INT DEFAULT 5,
            max_speed_bicycle_kmh INT DEFAULT 15,
            max_speed_motorcycle_kmh INT,
            max_speed_car_kmh INT,
            max_speed_hgv_kmh INT,
            geom GEOMETRY(MULTILINESTRING, 4326) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            created_by VARCHAR(64),
            updated_by VARCHAR(64),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT pk_road_networks PRIMARY KEY (id, state_code),
            CONSTRAINT ck_roads_speed_positive CHECK (max_speed_kmh IS NULL OR max_speed_kmh >= 0)
        ) PARTITION BY LIST (state_code);
    """)
    op.execute("CREATE TABLE road_networks_default PARTITION OF road_networks DEFAULT;")
    op.execute("CREATE INDEX idx_road_networks_road_id ON road_networks (road_id);")
    op.execute("CREATE INDEX idx_road_networks_ref ON road_networks (ref);")
    op.execute(
        "CREATE INDEX idx_road_networks_class_status ON road_networks (road_class, status);"
    )
    op.execute(
        "CREATE INDEX idx_road_networks_geom ON road_networks USING gist (geom);"
    )

    # 20. PARTITIONED: Building Footprints
    op.execute("""
        CREATE TABLE building_footprints (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            state_code VARCHAR(10) NOT NULL DEFAULT 'IN',
            source_object_id BIGINT,
            source_layer_name VARCHAR(100),
            building_usage VARCHAR(100),
            building_type VARCHAR(100),
            perimeter_m DOUBLE PRECISION,
            area_sq_m DOUBLE PRECISION,
            geom GEOMETRY(MULTIPOLYGON, 4326) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            created_by VARCHAR(64),
            updated_by VARCHAR(64),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT pk_building_footprints PRIMARY KEY (id, state_code),
            CONSTRAINT ck_building_area_positive CHECK (area_sq_m IS NULL OR area_sq_m >= 0),
            CONSTRAINT ck_building_perimeter_positive CHECK (perimeter_m IS NULL OR perimeter_m >= 0)
        ) PARTITION BY LIST (state_code);
    """)
    op.execute(
        "CREATE TABLE building_footprints_default PARTITION OF building_footprints DEFAULT;"
    )
    op.execute(
        "CREATE INDEX idx_building_footprints_source_obj ON building_footprints (source_object_id);"
    )
    op.execute(
        "CREATE INDEX idx_building_footprints_usage ON building_footprints (building_usage);"
    )
    op.execute(
        "CREATE INDEX idx_building_footprints_geom ON building_footprints USING gist (geom);"
    )

    # 21. PARTITIONED: Places Name (55 Columns, 22 Languages)
    op.execute("""
        CREATE TABLE places_name (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            state_code VARCHAR(10) NOT NULL DEFAULT 'IN',
            geom GEOMETRY(POINT, 4326) NOT NULL,
            objectid INT,
            objectid_1 INT,
            feature VARCHAR(100),
            text VARCHAR(255),
            gmrotation NUMERIC(12, 4),
            color INT,
            style INT,
            weight INT,
            font INT,
            unique_id VARCHAR(64),
            svy_date BIGINT,
            orig_fid INT,
            fid_2 INT,
            objectid_12 INT,
            everest_sh VARCHAR(100),
            osm_sheet_ VARCHAR(100),
            updated VARCHAR(50),
            restricted VARCHAR(50),
            responsibi VARCHAR(100),
            shape_leng NUMERIC(18, 6),
            fid_12 NUMERIC(18, 6),
            feature_1 VARCHAR(100),
            text_1 VARCHAR(255),
            hindi VARCHAR(255),
            bengali VARCHAR(255),
            gujarati VARCHAR(255),
            kannada VARCHAR(255),
            malayalam VARCHAR(255),
            marathi VARCHAR(255),
            punjabi VARCHAR(255),
            tamil VARCHAR(255),
            telugu VARCHAR(255),
            roman VARCHAR(255),
            assamese VARCHAR(255),
            objectid_2 INT,
            bodo VARCHAR(255),
            dogri VARCHAR(255),
            konkani VARCHAR(255),
            kashmiri VARCHAR(255),
            maithili VARCHAR(255),
            manipuri VARCHAR(255),
            nepali VARCHAR(255),
            oriya VARCHAR(255),
            sindhi VARCHAR(255),
            sanskrit VARCHAR(255),
            santhali VARCHAR(255),
            urdu VARCHAR(255),
            qc_status VARCHAR(50) DEFAULT 'passed',
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            created_by VARCHAR(64),
            updated_by VARCHAR(64),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT pk_places_name PRIMARY KEY (id, state_code)
        ) PARTITION BY LIST (state_code);
    """)
    op.execute("CREATE TABLE places_name_default PARTITION OF places_name DEFAULT;")
    op.execute("CREATE INDEX idx_places_name_unique_id ON places_name (unique_id);")
    op.execute("CREATE INDEX idx_places_name_roman ON places_name (roman);")
    op.execute("CREATE INDEX idx_places_name_text ON places_name (text);")
    op.execute("CREATE INDEX idx_places_name_geom ON places_name USING gist (geom);")
    op.execute(
        "CREATE INDEX idx_places_name_roman_trgm ON places_name USING gin (roman gin_trgm_ops);"
    )
    op.execute(
        "CREATE INDEX idx_places_name_text_trgm ON places_name USING gin (text gin_trgm_ops);"
    )
    op.execute(
        "CREATE INDEX idx_places_name_hindi_trgm ON places_name USING gin (hindi gin_trgm_ops);"
    )

    # 22. Attach updated_at trigger to all 19 tables
    for table in ALL_GIS_TABLES:
        op.execute(f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION update_timestamp_trigger();
        """)


def downgrade() -> None:
    for table in ALL_GIS_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_updated_at ON {table};")

    op.execute("DROP TABLE IF EXISTS places_name CASCADE;")
    op.execute("DROP TABLE IF EXISTS building_footprints CASCADE;")
    op.execute("DROP TABLE IF EXISTS road_networks CASCADE;")

    for table in reversed(ALL_GIS_TABLES[:16]):
        op.drop_table(table)

    op.execute("DROP FUNCTION IF EXISTS update_timestamp_trigger();")
