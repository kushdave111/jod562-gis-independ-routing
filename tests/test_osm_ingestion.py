import shapely
from shapely.geometry import LineString, MultiLineString, Polygon

from jod562_gis_backend.core.state_codes import (
    parse_state_list,
    resolve_state_code,
)
from jod562_gis_backend.services.osm_reader import decode_gpkg_geom


def test_state_code_resolution():
    code, name = resolve_state_code("CHANDIGARH.gpkg")
    assert code == "CH"
    assert "Chandigarh" in name

    code, name = resolve_state_code("MAHARASHTRA")
    assert code == "MH"

    code, name = resolve_state_code("delhi")
    assert code == "DL"

    code, name = resolve_state_code("DISPUTED_(MADHYA_PRADESH_&_GUJARAT).gpkg")
    assert code == "IN"
    assert "Disputed" in name


def test_parse_state_list():
    res = parse_state_list("MAHARASHTRA,UP,DL")
    assert "MH" in res
    assert "UP" in res
    assert "DL" in res
    assert "MAHARASHTRA" in res


def test_decode_gpkg_geom_linestring_to_multilinestring():
    line = LineString([(77.0, 28.0), (77.1, 28.1)])
    wkb_bytes = shapely.to_wkb(line)

    # Construct minimal GPKG binary header: 'GP' (2), version (1), flags (1 with envelope 0), srs (4)
    flags = 0x00
    header = bytes([0x47, 0x50, 0x00, flags, 0xE6, 0x10, 0x00, 0x00])
    blob = header + wkb_bytes

    res_wkb = decode_gpkg_geom(blob, target_type="MULTILINESTRING")
    assert res_wkb is not None
    geom = shapely.from_wkb(res_wkb)
    assert isinstance(geom, MultiLineString)
    assert len(geom.geoms) == 1


def test_decode_gpkg_geom_polygon_to_multipolygon():
    poly = Polygon([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])
    wkb_bytes = shapely.to_wkb(poly)

    header = bytes([0x47, 0x50, 0x00, 0x00, 0xE6, 0x10, 0x00, 0x00])
    blob = header + wkb_bytes

    res_wkb = decode_gpkg_geom(blob, target_type="MULTIPOLYGON")
    assert res_wkb is not None
    geom = shapely.from_wkb(res_wkb)
    assert isinstance(geom, shapely.geometry.MultiPolygon)


def test_decode_gpkg_geom_invalid():
    assert decode_gpkg_geom(None) is None
    assert decode_gpkg_geom(b"SHORT") is None
    assert decode_gpkg_geom(b"NOT_A_GPKG_GEOMETRY") is None
