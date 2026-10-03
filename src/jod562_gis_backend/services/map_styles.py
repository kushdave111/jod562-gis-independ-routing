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


_POI_ICON_EXPR: list[Any] = [
    "match",
    ["coalesce", ["get", "place_type"], ""],
    # Transit & Airports
    ["Airport", "airport", "Airstrip"],
    "pin-airport",
    ["Railway Station", "railway", "train_station"],
    "pin-rail",
    ["Bus Stop", "bus_stop", "Bus Station"],
    "pin-bus",
    ["Electric vehicle charging station", "EV Charger"],
    "pin-ev",
    ["Parking lot", "parking"],
    "pin-parking",
    ["Garage", "garage"],
    "pin-garage",
    ["Auto repair shop", "car_repair"],
    "pin-car-repair",
    # Healthcare
    ["Hospital", "hospital", "Medical Center"],
    "pin-hospital",
    ["Clinic", "Medical clinic", "Doctor"],
    "pin-medical",
    ["Pharmacy", "pharmacy", "Chemist"],
    "pin-pharmacy",
    ["Dentist"],
    "pin-dentist",
    # Financial
    ["Bank", "Public Sector Bank", "bank"],
    "pin-bank",
    ["ATM", "atm"],
    "pin-atm",
    # Food & Drink
    ["Restaurant", "restaurant"],
    "pin-restaurant",
    ["Cafe", "cafe", "coffee"],
    "pin-cafe",
    ["Bakery and Cake Shop", "Bakery", "bakery"],
    "pin-bakery",
    ["Fast Food / Street Food", "Fast Food", "fast_food"],
    "pin-fastfood",
    ["Ice cream shop"],
    "pin-cupcake",
    ["Bar", "pub"],
    "pin-bar",
    ["Pizza"],
    "pin-pizza",
    # Lodging
    ["Hotel", "hotel", "Resort", "Motel", "Guest House"],
    "pin-hotel",
    # Shopping
    ["Shopping mall", "mall"],
    "pin-mall",
    ["Clothing store", "Supermarket", "store", "shop"],
    "pin-shopping",
    ["Barber shop", "Beauty salon"],
    "pin-salon",
    # Civic & Education
    ["School", "College", "University", "school", "college"],
    "pin-school",
    ["Government office"],
    "pin-government",
    ["Library"],
    "pin-library",
    # Leisure & Parks
    ["Park", "Garden", "park"],
    "pin-park",
    ["Movie theater", "Cinema", "cinema"],
    "pin-cinema",
    ["Museum"],
    "pin-museum",
    # Fallback to category_group match
    [
        "match",
        ["coalesce", ["get", "category_group"], ""],
        "transport",
        "pin-bus",
        "healthcare",
        "pin-hospital",
        "finance",
        "pin-bank",
        "dining",
        "pin-restaurant",
        "shopping",
        "pin-shopping",
        "leisure",
        "pin-park",
        "education",
        "pin-school",
        "pin-other",
    ],
]


def _build_poi_layers(theme: str = "light") -> list[dict[str, Any]]:
    """Build tiered POI symbol layers styled with sprite icons and readable text halos."""
    if theme == "dark":
        text_color = "#f1f5f9"
        halo_color = "#0b0f19"
        halo_width = 1.5
    elif theme == "satellite-hybrid":
        text_color = "#ffffff"
        halo_color = "#000000"
        halo_width = 2.0
    elif theme == "topo":
        text_color = "#78350f"
        halo_color = "#f5f0e6"
        halo_width = 1.5
    else:
        text_color = "#1e293b"
        halo_color = "#ffffff"
        halo_width = 1.5

    common_layout = {
        "icon-image": _POI_ICON_EXPR,
        "icon-size": 0.5,
        "icon-anchor": "bottom",
        "icon-allow-overlap": False,
        "text-field": ["coalesce", ["get", "place_name"], ""],
        "text-font": ["Open Sans Regular"],
        "text-size": 11,
        "text-offset": [0, 0.4],
        "text-anchor": "top",
        "text-optional": True,
        "text-max-width": 8,
    }
    common_paint = {
        "text-color": text_color,
        "text-halo-color": halo_color,
        "text-halo-width": halo_width,
    }

    return [
        {
            "id": "pois-transit-landmarks",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "points_of_interest",
            "minzoom": 11,
            "maxzoom": 22,
            "filter": [
                "any",
                ["in", "category_group", "transport", "healthcare"],
                [
                    "in",
                    "place_type",
                    "Airport",
                    "Hospital",
                    "hospital",
                    "Medical Center",
                    "Railway Station",
                ],
            ],
            "layout": common_layout,
            "paint": common_paint,
        },
        {
            "id": "pois-commercial",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "points_of_interest",
            "minzoom": 13,
            "maxzoom": 22,
            "filter": [
                "any",
                ["in", "category_group", "finance", "leisure", "education"],
                [
                    "in",
                    "place_type",
                    "Bank",
                    "Hotel",
                    "Shopping mall",
                    "College",
                    "University",
                    "Government office",
                ],
            ],
            "layout": common_layout,
            "paint": common_paint,
        },
        {
            "id": "pois-local",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "points_of_interest",
            "minzoom": 15,
            "maxzoom": 22,
            "filter": [
                "all",
                [
                    "!in",
                    "category_group",
                    "transport",
                    "healthcare",
                    "finance",
                    "leisure",
                    "education",
                ],
                [
                    "!in",
                    "place_type",
                    "Airport",
                    "Hospital",
                    "hospital",
                    "Medical Center",
                    "Railway Station",
                    "Bank",
                    "Hotel",
                    "Shopping mall",
                    "College",
                    "University",
                    "Government office",
                ],
            ],
            "layout": common_layout,
            "paint": common_paint,
        },
    ]


def _build_place_layers(theme: str = "light") -> list[dict[str, Any]]:
    if theme == "dark":
        state_color = "#38bdf8"
        state_halo = "#0b0f19"
        district_color = "#94a3b8"
        district_halo = "#0b0f19"
        city_color = "#f8fafc"
        city_halo = "#0f172a"
        town_color = "#cbd5e1"
        town_halo = "#0f172a"
        village_color = "#94a3b8"
        village_halo = "#0f172a"
    elif theme in ("satellite", "satellite-hybrid", "hybrid"):
        state_color = "#ffffff"
        state_halo = "#000000"
        district_color = "#f1f5f9"
        district_halo = "#000000"
        city_color = "#ffffff"
        city_halo = "#000000"
        town_color = "#f1f5f9"
        town_halo = "#000000"
        village_color = "#e2e8f0"
        village_halo = "#000000"
    elif theme == "topo":
        state_color = "#78350f"
        state_halo = "#f5f0e6"
        district_color = "#78350f"
        district_halo = "#fef3c7"
        city_color = "#451a03"
        city_halo = "#fef3c7"
        town_color = "#78350f"
        town_halo = "#fef3c7"
        village_color = "#92400e"
        village_halo = "#fef3c7"
    else:  # light
        state_color = "#1d3557"
        state_halo = "#ffffff"
        district_color = "#334155"
        district_halo = "#ffffff"
        city_color = "#0f172a"
        city_halo = "#ffffff"
        town_color = "#1e293b"
        town_halo = "#ffffff"
        village_color = "#475569"
        village_halo = "#ffffff"

    bilingual_text_expr = [
        "case",
        [
            "all",
            ["has", "gujarati"],
            ["!=", ["get", "gujarati"], ""],
            ["!=", ["get", "text"], ["get", "gujarati"]],
        ],
        [
            "concat",
            ["coalesce", ["get", "text"], ["get", "roman"], ""],
            "  ",
            ["get", "gujarati"],
        ],
        ["coalesce", ["get", "text"], ["get", "roman"], ""],
    ]

    return [
        {
            "id": "states-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "places_name",
            "minzoom": 4,
            "maxzoom": 7,
            "filter": ["==", "feature", "STATE_NAME"],
            "layout": {
                "text-field": bilingual_text_expr,
                "text-font": ["Klokantech Noto Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    4,
                    14,
                    6,
                    17,
                    7,
                    20,
                ],
                "text-letter-spacing": 0.12,
                "text-transform": "uppercase",
                "text-justify": "center",
                "text-anchor": "center",
            },
            "paint": {
                "text-color": state_color,
                "text-halo-color": state_halo,
                "text-halo-width": 2.2,
            },
        },
        {
            "id": "districts-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "places_name",
            "minzoom": 6,
            "maxzoom": 11,
            "filter": ["==", "feature", "DISTRICT_NAME"],
            "layout": {
                "text-field": bilingual_text_expr,
                "text-font": ["Klokantech Noto Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    6,
                    11,
                    8,
                    13,
                    11,
                    15,
                ],
                "text-letter-spacing": 0.05,
                "text-max-width": 12,
                "text-justify": "center",
                "text-anchor": "center",
            },
            "paint": {
                "text-color": district_color,
                "text-halo-color": district_halo,
                "text-halo-width": 2.0,
            },
        },
        {
            "id": "places-city-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "places_name",
            "minzoom": 8,
            "maxzoom": 14,
            "filter": ["in", "feature", "CITY"],
            "layout": {
                "text-field": bilingual_text_expr,
                "text-font": ["Klokantech Noto Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    8,
                    12,
                    11,
                    14,
                    14,
                    17,
                ],
                "text-letter-spacing": 0.05,
                "text-max-width": 10,
            },
            "paint": {
                "text-color": city_color,
                "text-halo-color": city_halo,
                "text-halo-width": 2.0,
            },
        },
        {
            "id": "places-town-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "places_name",
            "minzoom": 9,
            "maxzoom": 16,
            "filter": [
                "in",
                "feature",
                "TOWN",
                "SUB DIVISION/TAHSIL/TALUQ HEADQUARTER",
                "ADMINISTRATIVE NAME",
            ],
            "layout": {
                "text-field": bilingual_text_expr,
                "text-font": ["Klokantech Noto Sans Regular"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    9,
                    10,
                    12,
                    12,
                    15,
                    14,
                ],
                "text-max-width": 8,
            },
            "paint": {
                "text-color": town_color,
                "text-halo-color": town_halo,
                "text-halo-width": 1.5,
            },
        },
        {
            "id": "places-village-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "places_name",
            "minzoom": 12,
            "maxzoom": 22,
            "filter": ["in", "feature", "VILLAGE", "HAMLET", "LOCALITY NAME"],
            "layout": {
                "text-field": bilingual_text_expr,
                "text-font": ["Klokantech Noto Sans Regular"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    12,
                    9,
                    16,
                    12,
                ],
                "text-max-width": 8,
                "text-optional": True,
            },
            "paint": {
                "text-color": village_color,
                "text-halo-color": village_halo,
                "text-halo-width": 1.2,
            },
        },
    ]


def _build_building_layers(theme: str = "light") -> list[dict[str, Any]]:
    if theme == "dark":
        fill_color = "#1e293b"
        outline_color = "#334155"
        extrude_color = "#243044"
    elif theme in ("satellite", "satellite-hybrid", "hybrid"):
        fill_color = "#ffffff"
        outline_color = "#e2e8f0"
        extrude_color = "#f8fafc"
    elif theme == "topo":
        fill_color = "#e7dfd5"
        outline_color = "#d4c8b8"
        extrude_color = "#e7dfd5"
    else:  # light
        fill_color = "#e2e8f0"
        outline_color = "#cbd5e1"
        extrude_color = "#e2e8f0"

    return [
        {
            "id": "building-footprints-2d",
            "type": "fill",
            "source": "jod562",
            "source-layer": "building_footprints",
            "minzoom": 14,
            "maxzoom": 16,
            "paint": {
                "fill-color": fill_color,
                "fill-outline-color": outline_color,
                "fill-opacity": 0.7,
            },
        },
        {
            "id": "building-footprints-3d",
            "type": "fill-extrusion",
            "source": "jod562",
            "source-layer": "building_footprints",
            "minzoom": 16,
            "maxzoom": 22,
            "paint": {
                "fill-extrusion-color": extrude_color,
                "fill-extrusion-height": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    16,
                    [
                        "max",
                        3,
                        [
                            "min",
                            30,
                            ["sqrt", ["coalesce", ["get", "area_sq_m"], 25]],
                        ],
                    ],
                    18,
                    [
                        "max",
                        5,
                        [
                            "min",
                            60,
                            [
                                "*",
                                1.5,
                                [
                                    "sqrt",
                                    ["coalesce", ["get", "area_sq_m"], 25],
                                ],
                            ],
                        ],
                    ],
                ],
                "fill-extrusion-base": 0,
                "fill-extrusion-opacity": 0.85,
            },
        },
    ]


def _build_light_style(clean_base: str, tile_url: str) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Light)",
        "metadata": {
            "description": "Standard Light vector map style for JOD562 GIS Platform",
            "style_id": "light",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
        "sprite": f"{clean_base}/sprite",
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
                "minzoom": 3,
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
                "minzoom": 6,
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
                "minzoom": 5,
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
                "minzoom": 5,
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
                "minzoom": 8,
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
                "minzoom": 8,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#475569",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("light"),
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "filter": [
                    "!in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                    "primary",
                    "primary_link",
                    "state_highway",
                    "secondary",
                    "secondary_link",
                    "tertiary",
                    "tertiary_link",
                ],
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
                "minzoom": 8,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "primary",
                    "primary_link",
                    "state_highway",
                    "secondary",
                    "secondary_link",
                    "tertiary",
                    "tertiary_link",
                ],
                "paint": {
                    "line-color": "#94a3b8",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        8,
                        1.0,
                        12,
                        2.2,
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
                "minzoom": 4,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                ],
                "paint": {
                    "line-color": "#ea580c",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        4,
                        1.0,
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
                "minzoom": 4,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                ],
                "paint": {
                    "line-color": "#f97316",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        4,
                        0.6,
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
                "minzoom": 6,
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
            *_build_place_layers("light"),
            *_build_poi_layers("light"),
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
        "sprite": f"{clean_base}/sprite",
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
                "minzoom": 6,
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
                "minzoom": 5,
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
                "minzoom": 5,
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
                "minzoom": 8,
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
                "minzoom": 8,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#64748b",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("dark"),
            {
                "id": "roads-local",
                "type": "line",
                "source": "jod562",
                "source-layer": "road_networks",
                "minzoom": 12,
                "maxzoom": 22,
                "filter": [
                    "!in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                    "primary",
                    "primary_link",
                    "state_highway",
                    "secondary",
                    "secondary_link",
                    "tertiary",
                    "tertiary_link",
                ],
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
                "minzoom": 8,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "primary",
                    "primary_link",
                    "state_highway",
                    "secondary",
                    "secondary_link",
                    "tertiary",
                    "tertiary_link",
                ],
                "paint": {
                    "line-color": "#475569",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        8,
                        1.0,
                        12,
                        2.2,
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
                "minzoom": 4,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                ],
                "paint": {
                    "line-color": "#b45309",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        4,
                        1.0,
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
                "minzoom": 4,
                "maxzoom": 22,
                "filter": [
                    "in",
                    "road_class",
                    "motorway",
                    "motorway_link",
                    "trunk",
                    "trunk_link",
                    "expressway",
                    "national_highway",
                ],
                "paint": {
                    "line-color": "#f59e0b",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        4,
                        0.6,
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
                "minzoom": 6,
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
            *_build_place_layers("dark"),
            *_build_poi_layers("dark"),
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
        "sprite": f"{clean_base}/sprite",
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
                "minzoom": 8,
                "maxzoom": 16,
                "paint": {
                    "line-color": "#f1f5f9",
                    "line-width": 1.0,
                    "line-dasharray": [3, 2],
                    "line-opacity": 0.8,
                },
            },
            *_build_building_layers("satellite"),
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
                "minzoom": 8,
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
                "minzoom": 4,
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
                "minzoom": 4,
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
                "minzoom": 6,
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
            *_build_place_layers("satellite"),
            *_build_poi_layers("satellite-hybrid"),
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
        "sprite": f"{clean_base}/sprite",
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
                "minzoom": 5,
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
                "minzoom": 5,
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
                "minzoom": 8,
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
                "minzoom": 8,
                "maxzoom": 20,
                "paint": {
                    "line-color": "#57534e",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("topo"),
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
                "minzoom": 8,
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
                "minzoom": 4,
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
                "minzoom": 4,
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
                "minzoom": 6,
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
            *_build_place_layers("topo"),
            *_build_poi_layers("topo"),
        ],
    }
