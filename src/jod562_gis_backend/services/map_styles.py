from typing import Any


def get_mapbox_style(
    style_id: str = "light",
    clean_base: str = "",
    tile_url: str = "",
) -> dict[str, Any]:
    """Build and return Mapbox GL Style Specification (v8) by style identifier.

    Supported styles:
      - 'light' (default light theme)
      - 'dark' (high-contrast dark theme)
      - 'satellite-hybrid' / 'hybrid' (satellite imagery raster base + vector overlays)
      - 'topo' / 'topographic' (contour and terrain aesthetic)
    """
    normalized = (style_id or "light").lower().removesuffix(".json").strip()
    if normalized in ("dark", "night"):
        return _build_dark_style(clean_base, tile_url)
    elif normalized in ("satellite", "satellite-hybrid", "hybrid"):
        return _build_satellite_hybrid_style(clean_base, tile_url)
    elif normalized in ("topo", "topographic"):
        return _build_topo_style(clean_base, tile_url)
    return _build_light_style(clean_base, tile_url)


def _build_light_style(clean_base: str, tile_url: str) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Light)",
        "metadata": {
            "description": "Standard Light vector map style for JOD562 GIS Platform",
            "style_id": "light",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 20,
            }
        },
        "layers": [
            {
                "id": "background",
                "type": "background",
                "paint": {"background-color": "#f8f9fa"},
            },
            {
                "id": "lulc",
                "type": "fill",
                "source": "jod562",
                "source-layer": "lulc",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#d8f3dc",
                    "fill-opacity": 0.6,
                },
            },
            {
                "id": "transport_areas",
                "type": "fill",
                "source": "jod562",
                "source-layer": "transport_areas",
                "minzoom": 8,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#ffe8d6",
                    "fill-outline-color": "#cb997e",
                    "fill-opacity": 0.7,
                },
            },
            {
                "id": "waterbodies",
                "type": "fill",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#bde0fe",
                    "fill-outline-color": "#0077b6",
                    "fill-opacity": 0.8,
                },
            },
            {
                "id": "waterways",
                "type": "line",
                "source": "jod562",
                "source-layer": "waterbody_line",
                "minzoom": 7,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#0077b6",
                    "line-width": 1.5,
                },
            },
            {
                "id": "states-fill",
                "type": "fill",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "fill-color": "#ffffff",
                    "fill-opacity": 0.2,
                },
            },
            {
                "id": "districts-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 4,
                "maxzoom": 16,
                "paint": {
                    "line-color": "#6c757d",
                    "line-width": 0.8,
                    "line-dasharray": [3, 2],
                },
            },
            {
                "id": "states-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "line-color": "#1d3557",
                    "line-width": 1.5,
                },
            },
            {
                "id": "railways",
                "type": "line",
                "source": "jod562",
                "source-layer": "rail_networks",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#475569",
                    "line-width": 1.2,
                },
            },
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#cbd5e1",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        12,
                        0.8,
                        16,
                        2.5,
                    ],
                    "line-opacity": 0.85,
                },
            },
            {
                "id": "roads-secondary",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 10,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#94a3b8",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        10,
                        1.2,
                        16,
                        4.0,
                    ],
                },
            },
            {
                "id": "roads-expressway-casing",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#ea580c",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        7,
                        1.8,
                        12,
                        4.2,
                        16,
                        6.5,
                    ],
                },
            },
            {
                "id": "roads-expressway-core",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#f97316",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        7,
                        1.0,
                        12,
                        2.8,
                        16,
                        4.8,
                    ],
                },
            },
            {
                "id": "roads-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "layout": {
                    "symbol-placement": "line",
                    "text-field": [
                        "coalesce",
                        ["get", "road_name"],
                        ["get", "ref"],
                        "",
                    ],
                    "text-font": ["Open Sans Regular"],
                    "text-size": 10,
                },
                "paint": {
                    "text-color": "#334155",
                    "text-halo-color": "#ffffff",
                    "text-halo-width": 1.5,
                },
            },
            {
                "id": "states-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 3,
                "maxzoom": 7,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "state"],
                        ["get", "state_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Bold"],
                    "text-size": 12,
                    "text-transform": "uppercase",
                    "text-letter-spacing": 0.1,
                },
                "paint": {
                    "text-color": "#1d3557",
                    "text-halo-color": "#ffffff",
                    "text-halo-width": 1.5,
                },
            },
            {
                "id": "districts-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 7,
                "maxzoom": 12,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "district"],
                        ["get", "district_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Regular"],
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#495057",
                    "text-halo-color": "#ffffff",
                    "text-halo-width": 1.2,
                },
            },
            {
                "id": "waterbodies-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 8,
                "maxzoom": 20,
                "layout": {
                    "text-field": "{name}",
                    "text-font": ["Open Sans Italic"],
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#0077b6",
                    "text-halo-color": "#ffffff",
                    "text-halo-width": 1.2,
                },
            },
            {
                "id": "watermark-lines",
                "type": "line",
                "source": "jod562",
                "source-layer": "watermark",
                "minzoom": 0,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#dc2626",
                    "line-width": 1.5,
                    "line-dasharray": [4, 4],
                    "line-opacity": 0.4,
                },
            },
            {
                "id": "watermark-labels",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "watermark",
                "minzoom": 0,
                "maxzoom": 22,
                "layout": {
                    "text-field": "{text}",
                    "text-font": ["Open Sans Bold"],
                    "text-size": 14,
                    "text-transform": "uppercase",
                    "text-rotate": -35,
                    "text-keep-upright": False,
                },
                "paint": {
                    "text-color": "#dc2626",
                    "text-opacity": 0.65,
                    "text-halo-color": "#ffffff",
                    "text-halo-width": 1.0,
                },
            },
        ],
    }


def _build_dark_style(clean_base: str, tile_url: str) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Dark)",
        "metadata": {
            "description": "High-contrast Dark vector map style for JOD562 GIS Platform",
            "style_id": "dark",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 20,
            }
        },
        "layers": [
            {
                "id": "background",
                "type": "background",
                "paint": {"background-color": "#0b0f19"},
            },
            {
                "id": "lulc",
                "type": "fill",
                "source": "jod562",
                "source-layer": "lulc",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#111827",
                    "fill-opacity": 0.8,
                },
            },
            {
                "id": "transport_areas",
                "type": "fill",
                "source": "jod562",
                "source-layer": "transport_areas",
                "minzoom": 8,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#1f2937",
                    "fill-outline-color": "#374151",
                    "fill-opacity": 0.7,
                },
            },
            {
                "id": "waterbodies",
                "type": "fill",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#0369a1",
                    "fill-outline-color": "#38bdf8",
                    "fill-opacity": 0.85,
                },
            },
            {
                "id": "waterways",
                "type": "line",
                "source": "jod562",
                "source-layer": "waterbody_line",
                "minzoom": 7,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#38bdf8",
                    "line-width": 1.5,
                },
            },
            {
                "id": "states-fill",
                "type": "fill",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "fill-color": "#1e293b",
                    "fill-opacity": 0.25,
                },
            },
            {
                "id": "districts-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 4,
                "maxzoom": 16,
                "paint": {
                    "line-color": "#475569",
                    "line-width": 0.8,
                    "line-dasharray": [3, 2],
                },
            },
            {
                "id": "states-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "line-color": "#38bdf8",
                    "line-width": 1.5,
                },
            },
            {
                "id": "railways",
                "type": "line",
                "source": "jod562",
                "source-layer": "rail_networks",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#64748b",
                    "line-width": 1.2,
                },
            },
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#334155",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        12,
                        0.8,
                        16,
                        2.5,
                    ],
                },
            },
            {
                "id": "roads-secondary",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 10,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#475569",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        10,
                        1.2,
                        16,
                        4.0,
                    ],
                },
            },
            {
                "id": "roads-expressway-casing",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#b45309",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        7,
                        1.8,
                        12,
                        4.2,
                        16,
                        6.5,
                    ],
                },
            },
            {
                "id": "roads-expressway-core",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#f59e0b",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        7,
                        1.0,
                        12,
                        2.8,
                        16,
                        4.8,
                    ],
                },
            },
            {
                "id": "roads-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "layout": {
                    "symbol-placement": "line",
                    "text-field": [
                        "coalesce",
                        ["get", "road_name"],
                        ["get", "ref"],
                        "",
                    ],
                    "text-font": ["Open Sans Regular"],
                    "text-size": 10,
                },
                "paint": {
                    "text-color": "#f1f5f9",
                    "text-halo-color": "#0b0f19",
                    "text-halo-width": 1.5,
                },
            },
            {
                "id": "states-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 3,
                "maxzoom": 7,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "state"],
                        ["get", "state_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Bold"],
                    "text-size": 12,
                    "text-transform": "uppercase",
                    "text-letter-spacing": 0.1,
                },
                "paint": {
                    "text-color": "#38bdf8",
                    "text-halo-color": "#0b0f19",
                    "text-halo-width": 1.5,
                },
            },
            {
                "id": "districts-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 7,
                "maxzoom": 12,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "district"],
                        ["get", "district_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Regular"],
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#94a3b8",
                    "text-halo-color": "#0b0f19",
                    "text-halo-width": 1.2,
                },
            },
            {
                "id": "waterbodies-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 8,
                "maxzoom": 20,
                "layout": {
                    "text-field": "{name}",
                    "text-font": ["Open Sans Italic"],
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#38bdf8",
                    "text-halo-color": "#0b0f19",
                    "text-halo-width": 1.2,
                },
            },
        ],
    }


def _build_satellite_hybrid_style(clean_base: str, tile_url: str) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Satellite Hybrid)",
        "metadata": {
            "description": "Satellite Imagery with Vector Overlays for JOD562 GIS Platform",
            "style_id": "satellite-hybrid",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
        "sources": {
            "satellite-tiles": {
                "type": "raster",
                "tiles": [
                    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                ],
                "tileSize": 256,
                "maxzoom": 19,
            },
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 20,
            },
        },
        "layers": [
            {
                "id": "satellite-base",
                "type": "raster",
                "source": "satellite-tiles",
                "minzoom": 0,
                "maxzoom": 22,
            },
            {
                "id": "states-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "line-color": "#38bdf8",
                    "line-width": 2.0,
                    "line-dasharray": [4, 2],
                },
            },
            {
                "id": "districts-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 5,
                "maxzoom": 16,
                "paint": {
                    "line-color": "#f1f5f9",
                    "line-width": 1.0,
                    "line-dasharray": [3, 2],
                    "line-opacity": 0.8,
                },
            },
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#ffffff",
                    "line-width": 1.2,
                    "line-opacity": 0.75,
                },
            },
            {
                "id": "roads-secondary",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 10,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#facc15",
                    "line-width": 2.5,
                },
            },
            {
                "id": "roads-expressway-casing",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#ea580c",
                    "line-width": 4.5,
                },
            },
            {
                "id": "roads-expressway-core",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#fb923c",
                    "line-width": 3.0,
                },
            },
            {
                "id": "roads-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "layout": {
                    "symbol-placement": "line",
                    "text-field": [
                        "coalesce",
                        ["get", "road_name"],
                        ["get", "ref"],
                        "",
                    ],
                    "text-font": ["Open Sans Bold"],
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#ffffff",
                    "text-halo-color": "#000000",
                    "text-halo-width": 2.0,
                },
            },
            {
                "id": "states-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 3,
                "maxzoom": 7,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "state"],
                        ["get", "state_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Bold"],
                    "text-size": 13,
                    "text-transform": "uppercase",
                },
                "paint": {
                    "text-color": "#ffffff",
                    "text-halo-color": "#000000",
                    "text-halo-width": 2.5,
                },
            },
        ],
    }


def _build_topo_style(clean_base: str, tile_url: str) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Topographic Contours)",
        "metadata": {
            "description": "Topographic contour and terrain style for JOD562 GIS Platform",
            "style_id": "topo",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 20,
            }
        },
        "layers": [
            {
                "id": "background",
                "type": "background",
                "paint": {"background-color": "#f5f0e6"},
            },
            {
                "id": "lulc",
                "type": "fill",
                "source": "jod562",
                "source-layer": "lulc",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#d8ebd4",
                    "fill-opacity": 0.75,
                },
            },
            {
                "id": "waterbodies",
                "type": "fill",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "fill-color": "#a2d2ff",
                    "fill-outline-color": "#0284c7",
                    "fill-opacity": 0.85,
                },
            },
            {
                "id": "waterways",
                "type": "line",
                "source": "jod562",
                "source-layer": "waterbody_line",
                "minzoom": 7,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#0284c7",
                    "line-width": 1.6,
                },
            },
            {
                "id": "states-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 0,
                "maxzoom": 14,
                "paint": {
                    "line-color": "#78350f",
                    "line-width": 1.6,
                },
            },
            {
                "id": "districts-border",
                "type": "line",
                "source": "jod562",
                "source-layer": "district_boundary",
                "minzoom": 4,
                "maxzoom": 16,
                "paint": {
                    "line-color": "#a8a29e",
                    "line-width": 0.9,
                    "line-dasharray": [2, 2],
                },
            },
            {
                "id": "railways",
                "type": "line",
                "source": "jod562",
                "source-layer": "rail_networks",
                "minzoom": 6,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#57534e",
                    "line-width": 1.2,
                },
            },
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#d6d3d1",
                    "line-width": 1.0,
                },
            },
            {
                "id": "roads-secondary",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 10,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#a8a29e",
                    "line-width": 2.0,
                },
            },
            {
                "id": "roads-expressway-casing",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#991b1b",
                    "line-width": 3.8,
                },
            },
            {
                "id": "roads-expressway-core",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 7,
                "maxzoom": 22,
                "paint": {
                    "line-color": "#dc2626",
                    "line-width": 2.6,
                },
            },
            {
                "id": "roads-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "layout": {
                    "symbol-placement": "line",
                    "text-field": [
                        "coalesce",
                        ["get", "road_name"],
                        ["get", "ref"],
                        "",
                    ],
                    "text-font": ["Open Sans Regular"],
                    "text-size": 10,
                },
                "paint": {
                    "text-color": "#292524",
                    "text-halo-color": "#f5f0e6",
                    "text-halo-width": 1.5,
                },
            },
            {
                "id": "states-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "state_boundary",
                "minzoom": 3,
                "maxzoom": 7,
                "layout": {
                    "text-field": [
                        "coalesce",
                        ["get", "state"],
                        ["get", "state_name"],
                        "",
                    ],
                    "text-font": ["Open Sans Bold"],
                    "text-size": 12,
                    "text-transform": "uppercase",
                },
                "paint": {
                    "text-color": "#78350f",
                    "text-halo-color": "#f5f0e6",
                    "text-halo-width": 1.5,
                },
            },
        ],
    }
