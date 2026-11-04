"""Automated validation to prevent schema and migration drift."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

# Import models to ensure they register on Base.metadata
import jod562_gis_backend.models  # noqa: F401
from jod562_gis_backend.db.base import Base


def test_alembic_single_head_unbroken_chain() -> None:
    """Ensure Alembic migration revisions form an unbroken linear chain with exactly one head."""
    project_root = Path(__file__).resolve().parent.parent
    ini_path = project_root / "alembic.ini"
    config = Config(str(ini_path))
    script = ScriptDirectory.from_config(config)

    heads = script.get_heads()
    assert len(heads) == 1, (
        f"Expected exactly 1 Alembic head revision, found {len(heads)}: {heads}"
    )
    assert heads[0] == "7c1e5a9b3d20", (
        f"Expected head revision '7c1e5a9b3d20', got {heads[0]}"
    )

    # Verify linear revision walk from base to head without cycles or orphan nodes
    revisions = list(script.walk_revisions(base="base", head=heads[0]))
    assert len(revisions) >= 6, f"Expected at least 6 revisions, got {len(revisions)}"


def test_models_registered_in_metadata() -> None:
    """Ensure core GIS domain tables are present in SQLAlchemy Base.metadata."""
    tables = Base.metadata.tables
    expected_tables = [
        "road_networks",
        "building_footprints",
        "places_name",
        "bus_stops_upbound",
        "bus_stops_downbound",
        "points_of_interest",
        "pois_buildings",
        "state_boundary",
        "district_boundary",
        "sub_district",
        "pincodes",
        "lulc",
        "rail_networks",
        "waterbody_line",
        "waterbody_polygon",
    ]
    for table_name in expected_tables:
        assert table_name in tables, (
            f"Model table '{table_name}' missing from Base.metadata"
        )


def test_model_column_types_match_widened_migration() -> None:
    """Ensure SQLAlchemy model column definitions match widened migration specifications."""
    tables = Base.metadata.tables

    # 1. Bus stops: bus_route_number must be String(255)
    for bus_table in ("bus_stops_upbound", "bus_stops_downbound"):
        col = tables[bus_table].columns["bus_route_number"]
        assert col.type.length == 255, (
            f"{bus_table}.bus_route_number must be String(255) to prevent truncation errors, got {col.type}"
        )

    # 2. POIs: website must be Text (unbounded)
    for poi_table in ("points_of_interest", "pois_buildings"):
        col = tables[poi_table].columns["website"]
        assert (
            col.type.python_type is str and getattr(col.type, "length", None) is None
        ), (
            f"{poi_table}.website must be Text (unbounded) to prevent truncation errors, got {col.type}"
        )


def test_points_of_interest_32_columns_and_partitioning() -> None:
    """Ensure points_of_interest has all 32 required columns, proper text/JSONB types, and statewise partitioning."""
    from sqlalchemy.dialects.postgresql import JSONB

    from jod562_gis_backend.models.places import PointOfInterest

    expected_columns = {
        "id",
        "state_code",
        "place_id",
        "name",
        "category",
        "subcategories",
        "type",
        "priority",
        "min_zoom",
        "display_on_map",
        "is_custom",
        "price_rate",
        "rating_value",
        "review_count",
        "address",
        "phone",
        "website",
        "hours",
        "latitude",
        "longitude",
        "emails",
        "socials",
        "check_in_time",
        "check_out_time",
        "transit_info",
        "geom",
        "status",
        "created_by",
        "updated_by",
        "created_at",
        "updated_at",
        "qc_status",
    }
    actual_columns = set(PointOfInterest.__table__.columns.keys())
    assert expected_columns == actual_columns, (
        f"Missing: {expected_columns - actual_columns}, Unexpected: {actual_columns - expected_columns}"
    )

    # Check partition setup and composite PK
    pk_cols = [col.name for col in PointOfInterest.__table__.primary_key.columns]
    assert pk_cols == ["id", "state_code"]
    partition_by = PointOfInterest.__table__.dialect_options["postgresql"][
        "partition_by"
    ]
    assert partition_by == "LIST (state_code)"

    # Verify column types requested
    cols = PointOfInterest.__table__.columns
    assert cols["subcategories"].type.python_type is str
    assert cols["hours"].type.python_type is str
    assert cols["emails"].type.python_type is str
    assert isinstance(cols["socials"].type, JSONB)

    # Verify backward compatibility synonyms work on the model
    poi = PointOfInterest(
        name="Test Cafe",
        category="Dining",
        type="Cafe",
        address="123 Main St",
        phone="+91-1234567890",
        state_code="GJ",
        hours="Monday: Open 24 hours | Tuesday: Open 24 hours",
        subcategories="Cafe, Bakery",
        emails="cafe@example.com,info@example.com",
        socials={"instagram": "@testcafe"},
    )
    assert poi.place_name == "Test Cafe"
    assert poi.place_type == "Cafe"
    assert poi.category_group == "Dining"
    assert poi.full_address == "123 Main St"
    assert poi.contact_number == "+91-1234567890"
    assert poi.state_code == "GJ"
    assert poi.hours == "Monday: Open 24 hours | Tuesday: Open 24 hours"
    assert poi.subcategories == "Cafe, Bakery"
    assert poi.emails == "cafe@example.com,info@example.com"
    assert poi.socials == {"instagram": "@testcafe"}
