"""Tests for Google Maps-style duration formatting across routing API schemas and preview UI."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.routing import (
    RouteAlternative,
    RouteDirectionsResponse,
    format_duration_delta_text,
    format_duration_text,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_format_duration_text_thresholds() -> None:
    assert format_duration_text(0) == "0 min"
    assert format_duration_text(15) == "< 1 min"
    assert format_duration_text(45 * 60) == "45 min"
    assert format_duration_text(60 * 60) == "1 hr"
    assert format_duration_text(61 * 60) == "1 hr 1 min"
    assert format_duration_text(113 * 60) == "1 hr 53 min"
    assert format_duration_text(120 * 60) == "2 hr"
    assert format_duration_text(24 * 60 * 60) == "1 d"
    assert format_duration_text(26 * 60 * 60) == "1 d 2 hr"


def test_format_duration_delta_text() -> None:
    assert format_duration_delta_text(0) == "0 min"
    assert format_duration_delta_text(12) == "0 min"
    assert format_duration_delta_text(15 * 60) == "+15 min"
    assert format_duration_delta_text(-5 * 60) == "-5 min"
    assert format_duration_delta_text(75 * 60) == "+1 hr 15 min"
    assert format_duration_delta_text(-120 * 60) == "-2 hr"


def test_routing_response_models_populate_duration_text() -> None:
    resp = RouteDirectionsResponse(
        summary="NH-48",
        total_distance_meters=108_725.0,
        total_duration_seconds=113 * 60.0,
        overview_polyline="abc",
        geojson={"type": "LineString", "coordinates": [[72.5, 23.0], [73.1, 22.3]]},
        alternatives=[
            RouteAlternative(
                summary="Alt Hwy",
                total_distance_meters=125_000.0,
                total_duration_seconds=188 * 60.0,
                delta_distance_meters=16_275.0,
                delta_duration_seconds=75 * 60.0,
                overview_polyline="def",
                geojson={"type": "LineString", "coordinates": [[72.5, 23.0], [73.1, 22.3]]},
            )
        ],
    )
    assert resp.duration_text == "1 hr 53 min"
    assert resp.alternatives[0].duration_text == "3 hr 8 min"
    assert resp.alternatives[0].delta_duration_text == "+1 hr 15 min"


def test_preview_js_contains_matching_duration_helpers() -> None:
    app_js = (ROOT_DIR / "src" / "jod562_gis_backend" / "static" / "preview" / "app.js").read_text(
        encoding="utf-8"
    )
    assert "function formatDurationText(" in app_js
    assert "function formatDeltaDurationText(" in app_js
    assert "${hours} hr ${remMins} min" in app_js
    assert "${days} d ${remHours} hr" in app_js
    assert "if (calculatedRoutes.length === 0)" in app_js
    assert "if (calculatedRoutes.length <= 1)" not in app_js
    assert "function swapWaypoints(" in app_js
    assert "elBtnSwapWaypoints.addEventListener('click', swapWaypoints)" in app_js
    assert "routeMeta.has_start_walk" in app_js
    assert "routeMeta.has_end_walk" in app_js


def test_preview_routes_disable_browser_cache_and_bump_asset_versions() -> None:
    client = TestClient(app)
    html_resp = client.get("/preview")
    assert html_resp.status_code == 200
    assert "no-store" in html_resp.headers.get("cache-control", "")
    assert "/static/preview/app.js?v=hrs_min_v1" in html_resp.text
    assert "/static/preview/styles.css?v=hrs_min_v1" in html_resp.text
    assert 'id="btn-swap-waypoints"' in html_resp.text

    js_resp = client.get("/static/preview/app.js?v=hrs_min_v1")
    assert js_resp.status_code == 200
    assert "no-store" in js_resp.headers.get("cache-control", "")

    css_resp = client.get("/static/preview/styles.css?v=hrs_min_v1")
    assert css_resp.status_code == 200
    assert "no-store" in css_resp.headers.get("cache-control", "")
