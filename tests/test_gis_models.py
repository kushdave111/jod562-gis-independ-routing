import pytest
from geoalchemy2 import Geometry
from pydantic import ValidationError
from sqlalchemy import BigInteger, CheckConstraint

from jod562_gis_backend.db.base import Base
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.gis_geojson import BBox
from jod562_gis_backend.schemas.gis_places import PincodeLookupResponse, POIResponse
from jod562_gis_backend.schemas.gis_routing import (
    RouteDirectionsRequest,
)

EXPECTED_GIS_TABLES = [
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

PARTITIONED_TABLES = ["road_networks", "building_footprints", "places_name"]


def test_all_19_gis_tables_registered():
    """Verify all 19 GIS tables are registered in Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    for expected in EXPECTED_GIS_TABLES:
        assert expected in table_names, f"Table {expected} is missing from metadata"


def test_primary_key_conventions():
    """Verify primary key definitions: composite (id, state_code) for partitioned, id for others."""
    for table_name in EXPECTED_GIS_TABLES:
        table = Base.metadata.tables[table_name]
        pk_cols = [col.name for col in table.primary_key.columns]

        if table_name in PARTITIONED_TABLES:
            assert set(pk_cols) == {"id", "state_code"}, (
                f"Partitioned table {table_name} must have composite PK (id, state_code), got {pk_cols}"
            )
        else:
            assert pk_cols == ["id"], (
                f"Non-partitioned table {table_name} must have single PK ['id'], got {pk_cols}"
            )

        # Check id column type is BigInteger
        assert isinstance(table.c.id.type, BigInteger), (
            f"Table {table_name}.id must be BigInteger"
        )


def test_geometry_columns_and_srid():
    """Verify that all 19 tables have a NOT NULL geometry column with SRID 4326."""
    for table_name in EXPECTED_GIS_TABLES:
        table = Base.metadata.tables[table_name]
        assert "geom" in table.c, f"Table {table_name} is missing 'geom' column"
        geom_col = table.c.geom
        assert not geom_col.nullable, f"Table {table_name}.geom must be NOT NULL"
        assert isinstance(geom_col.type, Geometry), (
            f"Table {table_name}.geom must be Geometry type"
        )
        assert geom_col.type.srid == 4326, (
            f"Table {table_name}.geom SRID must be 4326, got {geom_col.type.srid}"
        )


def test_spatial_gist_indexes_declared():
    """Verify every table declares a GiST index on geom."""
    for table_name in EXPECTED_GIS_TABLES:
        table = Base.metadata.tables[table_name]
        gist_indexes = [
            idx
            for idx in table.indexes
            if idx.dialect_options.get("postgresql", {}).get("using") == "gist"
            and any(col.name == "geom" for col in idx.columns)
        ]
        assert len(gist_indexes) >= 1, (
            f"Table {table_name} is missing a GiST index on geom"
        )


def test_places_name_22_languages():
    """Verify places_name contains all 22 official Indian language columns."""
    indic_languages = [
        "hindi",
        "bengali",
        "gujarati",
        "kannada",
        "malayalam",
        "marathi",
        "punjabi",
        "tamil",
        "telugu",
        "assamese",
        "bodo",
        "dogri",
        "konkani",
        "kashmiri",
        "maithili",
        "manipuri",
        "nepali",
        "oriya",
        "sindhi",
        "sanskrit",
        "santhali",
        "urdu",
    ]
    table = Base.metadata.tables["places_name"]
    for lang in indic_languages:
        assert lang in table.c, f"Column '{lang}' missing in places_name table"
    assert "roman" in table.c, "Column 'roman' missing in places_name table"
    assert "unique_id" in table.c, "Column 'unique_id' missing in places_name table"


def test_pincode_check_constraint():
    """Verify pincodes check constraint format."""
    table = Base.metadata.tables["pincodes"]
    check_names = [c.name for c in table.constraints if isinstance(c, CheckConstraint)]
    assert "ck_valid_indian_pincode" in check_names


def test_schemas_validation():
    """Verify Google Maps and Fleet Engine Pydantic schemas."""
    coord = Coordinate(lat=28.6139, lng=77.2090)
    assert coord.lat == 28.6139
    assert coord.lng == 77.2090

    with pytest.raises(ValidationError):
        Coordinate(lat=95.0, lng=77.0)  # Invalid latitude

    # Test BBox
    bbox = BBox(min_lat=8.0, min_lng=68.0, max_lat=37.0, max_lng=97.0)
    assert bbox.max_lat == 37.0

    # Test POI schema
    poi = POIResponse(
        id=1,
        place_name="India Gate",
        category_group="tourism",
        location=coord,
    )
    assert poi.id == 1
    assert poi.location.lat == 28.6139

    # Test Pincode schema
    pincode = PincodeLookupResponse(id=1, pincode="110001", state_code="DL")
    assert pincode.pincode == "110001"

    with pytest.raises(ValidationError):
        PincodeLookupResponse(id=2, pincode="012345")  # Pincode cannot start with 0

    # Test Route request
    route_req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.5355, lng=77.3910),
        costing="auto",
    )
    assert route_req.costing == "auto"
