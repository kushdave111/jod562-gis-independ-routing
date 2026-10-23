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
    assert heads[0] == "01a2b3c4d5e6", (
        f"Expected head revision '01a2b3c4d5e6', got {heads[0]}"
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
