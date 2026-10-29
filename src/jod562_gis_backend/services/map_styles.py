from typing import Any


def get_mapbox_style(
    style_id: str = "light",
    clean_base: str = "",
    tile_url: str = "",
    buildings_3d: bool = False,
    terrain_3d: bool = False,
) -> dict[str, Any]:
    """Build and return Mapbox GL Style Specification (v8) by style identifier.

    Supported styles:
      - 'light' (default light theme)
      - 'dark' (high-contrast dark theme)
      - 'satellite-hybrid' / 'hybrid' (Copernicus Sentinel-2 raster base + vector overlays)
      - 'satellite' / 'sentinel2' (pure Copernicus Sentinel-2 satellite imagery)
      - 'topo' / 'topographic' (contour and terrain aesthetic)
    """
    normalized = (style_id or "light").lower().removesuffix(".json").strip()
    if normalized in ("dark", "night"):
        return _build_dark_style(clean_base, tile_url, buildings_3d=buildings_3d)
    elif normalized in (
        "satellite-hybrid",
        "hybrid",
        "sentinel2-hybrid",
        "sentinel-2-hybrid",
    ):
        return _build_satellite_hybrid_style(
            clean_base, tile_url, buildings_3d=buildings_3d
        )
    elif normalized in ("satellite", "sentinel2", "sentinel-2", "pure-satellite"):
        return _build_pure_satellite_style(clean_base, tile_url=tile_url)
    elif normalized in ("topo", "topographic"):
        style = _build_topo_style(clean_base, tile_url, buildings_3d=buildings_3d)
    else:
        style = _build_light_style(clean_base, tile_url, buildings_3d=buildings_3d)

    if terrain_3d:
        if "sources" not in style:
            style["sources"] = {}
        if "terrain-rgb" not in style["sources"]:
            style["sources"]["terrain-rgb"] = {
                "type": "raster-dem",
                "tiles": [f"{clean_base}/terrain/{{z}}/{{x}}/{{y}}.webp"],
                "tileSize": 256,
                "maxzoom": 14,
                "encoding": "mapbox",
            }
        style["terrain"] = {"source": "terrain-rgb", "exaggeration": 1.2}
    return style


_POI_ICON_EXPR: list[Any] = [
    "concat",
    "badge-",
    [
        "match",
        ["downcase", ["to-string", ["coalesce", ["get", "place_type"], ""]]],
        ["airport", "airstrip"],
        "airport",
        ["railway station", "railway", "train_station", "train station"],
        "rail",
        ["bus stop", "bus_stop", "bus station"],
        "bus",
        ["electric vehicle charging station", "ev charger"],
        "ev",
        ["petrol pump", "gas station", "fuel station", "petrol station"],
        "fuel",
        ["parking lot", "parking"],
        "parking",
        ["garage"],
        "garage",
        ["auto repair shop", "car_repair", "car repair"],
        "car-repair",
        ["hospital", "medical center"],
        "hospital",
        ["clinic", "medical clinic", "doctor"],
        "medical",
        ["pharmacy", "chemist"],
        "pharmacy",
        ["dentist"],
        "dentist",
        ["bank", "public sector bank"],
        "bank",
        ["atm"],
        "atm",
        ["restaurant"],
        "restaurant",
        ["cafe", "coffee"],
        "cafe",
        ["bakery and cake shop", "bakery"],
        "bakery",
        ["fast food / street food", "fast food", "fast_food"],
        "fastfood",
        ["ice cream shop"],
        "cupcake",
        ["bar", "pub"],
        "bar",
        ["pizza"],
        "pizza",
        ["hotel", "resort", "motel", "guest house"],
        "hotel",
        ["shopping mall", "mall"],
        "mall",
        ["supermarket"],
        "supermarket",
        ["clothing store"],
        "shopping",
        ["store", "shop", "grocery"],
        "store",
        ["barber shop", "beauty salon"],
        "salon",
        ["school"],
        "school-building",
        ["college", "university"],
        "school",
        ["government office"],
        "government",
        ["library"],
        "library",
        ["park", "garden"],
        "park",
        ["movie theater", "cinema"],
        "cinema",
        ["museum"],
        "museum",
        [
            "match",
            ["to-string", ["coalesce", ["get", "category_group"], ""]],
            "transport",
            "bus",
            "healthcare",
            "hospital",
            "finance",
            "bank",
            "dining",
            "restaurant",
            "shopping",
            "shopping",
            "leisure",
            "park",
            "education",
            "school",
            "other",
        ],
    ],
]

_POI_SORT_KEY: list[Any] = [
    "coalesce",
    ["get", "rank"],
    [
        "match",
        ["downcase", ["to-string", ["coalesce", ["get", "place_type"], ""]]],
        ["airport", "railway station", "hospital", "medical center"],
        1,
        [
            "university",
            "college",
            "government office",
            "shopping mall",
            "mall",
            "museum",
            "bus station",
        ],
        2,
        [
            "bank",
            "hotel",
            "school",
            "pharmacy",
            "clinic",
            "park",
            "cinema",
            "petrol pump",
            "gas station",
        ],
        3,
        9,
    ],
]

_POI_TEXT_COLOR_LIGHT: list[Any] = [
    "match",
    ["to-string", ["coalesce", ["get", "category_group"], ""]],
    "dining",
    "#c26401",
    "shopping",
    "#1a73e8",
    "healthcare",
    "#c2185b",
    "finance",
    "#00838f",
    "leisure",
    "#188038",
    "education",
    "#5f6368",
    "transport",
    "#1a73e8",
    "#3c4043",
]

_POI_TEXT_COLOR_DARK: list[Any] = [
    "match",
    ["to-string", ["coalesce", ["get", "category_group"], ""]],
    "dining",
    "#fb923c",
    "shopping",
    "#60a5fa",
    "healthcare",
    "#f472b6",
    "finance",
    "#22d3ee",
    "leisure",
    "#4ade80",
    "education",
    "#94a3b8",
    "transport",
    "#38bdf8",
    "#f1f5f9",
]


def _build_poi_layers(theme: str = "light") -> list[dict[str, Any]]:
    """Build tiered POI symbol layers styled with sprite icons and readable text halos."""
    if theme == "dark":
        text_color: Any = _POI_TEXT_COLOR_DARK
        halo_color = "#0b0f19"
        halo_width = 1.5
    elif theme in ("satellite", "satellite-hybrid", "hybrid"):
        text_color = "#ffffff"
        halo_color = "#000000"
        halo_width = 2.0
    elif theme == "topo":
        text_color = _POI_TEXT_COLOR_LIGHT
        halo_color = "#f5f0e6"
        halo_width = 1.5
    else:  # light
        text_color = _POI_TEXT_COLOR_LIGHT
        halo_color = "#ffffff"
        halo_width = 1.5

    common_layout = {
        "icon-image": _POI_ICON_EXPR,
        "icon-size": [
            "interpolate",
            ["linear"],
            ["zoom"],
            15,
            0.85,
            16,
            1.0,
            19,
            1.15,
        ],
        "icon-anchor": "center",
        "icon-padding": 3,
        "icon-allow-overlap": False,
        "symbol-sort-key": _POI_SORT_KEY,
        "text-field": ["coalesce", ["get", "place_name"], ""],
        "text-font": ["Open Sans Regular", "Klokantech Noto Sans Regular"],
        "text-size": [
            "interpolate",
            ["linear"],
            ["zoom"],
            12,
            10,
            17,
            12,
        ],
        "text-max-width": 7,
        "text-variable-anchor": ["right", "left", "bottom", "top"],
        "text-radial-offset": 0.95,
        "text-justify": "auto",
        "text-optional": True,
    }
    common_paint = {
        "text-color": text_color,
        "text-halo-color": halo_color,
        "text-halo-width": halo_width,
        "text-halo-blur": 0.5,
    }

    return [
        {
            "id": "pois-transit-landmarks",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "points_of_interest",
            "minzoom": 11,
            "maxzoom": 24,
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
            "maxzoom": 24,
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
            "maxzoom": 24,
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
            "maxzoom": 24,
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


def _build_building_layers(
    theme: str = "light", buildings_3d: bool = False
) -> list[dict[str, Any]]:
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
        fill_color = "#e8eaed"
        outline_color = "#dadce0"
        extrude_color = "#dadce0"

    return [
        {
            "id": "building-footprints-2d",
            "type": "fill",
            "source": "jod562",
            "source-layer": "building_footprints",
            "minzoom": 14,
            "maxzoom": 24,
            "paint": {
                "fill-color": fill_color,
                "fill-outline-color": outline_color,
                "fill-opacity": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    14,
                    0,
                    15,
                    1,
                ]
                if theme == "light"
                else 0.7,
            },
        },
        {
            "id": "building-footprints-3d",
            "type": "fill-extrusion",
            "source": "jod562",
            "source-layer": "building_footprints",
            "minzoom": 16,
            "maxzoom": 24,
            "layout": {
                "visibility": "visible" if buildings_3d else "none",
            },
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


def _build_road_layers(theme: str = "light") -> list[dict[str, Any]]:
    if theme == "dark":
        local_casing = "#1e293b"
        sec_casing = "#334155"
        exp_casing = "#9a3412"
        local_core = "#334155"
        sec_core = "#475569"
        exp_core = "#f97316"
        label_color = "#f1f5f9"
        halo_color = "#0b0f19"
        halo_width = 1.5
        arrow_color = "#38bdf8"
        arrow_halo = "#0f172a"
        arrow_halo_width = 1.0
    elif theme in ("satellite", "satellite-hybrid", "hybrid"):
        local_casing = "#0f172a"
        sec_casing = "#1e293b"
        exp_casing = "#7c2d12"
        local_core = "#e2e8f0"
        sec_core = "#f1f5f9"
        exp_core = "#fb923c"
        label_color = "#ffffff"
        halo_color = "#000000"
        halo_width = 2.0
        arrow_color = "#ffffff"
        arrow_halo = "#000000"
        arrow_halo_width = 1.5
    elif theme == "topo":
        local_casing = "#e2e8f0"
        sec_casing = "#cbd5e1"
        exp_casing = "#d97706"
        local_core = "#ffffff"
        sec_core = "#ffffff"
        exp_core = "#fbbf24"
        label_color = "#292524"
        halo_color = "#f5f0e6"
        halo_width = 1.5
        arrow_color = "#1c1917"
        arrow_halo = "#ffffff"
        arrow_halo_width = 1.0
    else:  # light
        local_casing = "#dadce0"
        sec_casing = "#c7cacf"
        exp_casing = "#e2a64a"
        local_core = "#ffffff"
        sec_core = "#ffffff"
        exp_core = "#fcd581"
        label_color = "#334155"
        halo_color = "#ffffff"
        halo_width = 1.5
        arrow_color = "#0f172a"
        arrow_halo = "#ffffff"
        arrow_halo_width = 1.0

    major_road_classes = [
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
    ]

    direction_text_expr: list[Any] = [
        "match",
        ["downcase", ["to-string", ["coalesce", ["get", "oneway"], ""]]],
        ["no", "0", "b", "both", "false", "n"],
        "\u21c4",  # ⇄ side-by-side opposing arrows for bidirectional
        ["yes", "1", "true", "forward", "f", "y"],
        ">",  # > bold clean chevron
        ["-1", "backward", "reverse", "against", "r"],
        "<",  # < bold clean chevron
        [
            "case",
            [
                "in",
                ["coalesce", ["get", "road_class"], ""],
                ["literal", ["motorway", "motorway_link"]],
            ],
            ">",  # Motorway defaults to forward chevron
            "\u21c4",  # All other standard roads default to bidirectional (⇄)
        ],
    ]

    return [
        {
            "id": "roads-local-casing",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 13,
            "maxzoom": 24,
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
                "line-color": local_casing,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    13,
                    1.2,
                    16,
                    5,
                    19,
                    16,
                ],
            },
        },
        {
            "id": "roads-secondary-casing",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 8,
            "maxzoom": 24,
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
                "line-color": sec_casing,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    8,
                    1.2,
                    12,
                    3.5,
                    16,
                    8,
                    19,
                    22,
                ],
            },
        },
        {
            "id": "roads-expressway-casing",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 4,
            "maxzoom": 24,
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
                "line-color": exp_casing,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    4,
                    1.0,
                    8,
                    2.5,
                    12,
                    5,
                    16,
                    10,
                    19,
                    26,
                ],
            },
        },
        {
            "id": "roads-local",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 13,
            "maxzoom": 24,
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
                "line-color": local_core,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    13,
                    0.6,
                    16,
                    3.5,
                    19,
                    13,
                ],
            },
        },
        {
            "id": "roads-secondary",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 8,
            "maxzoom": 24,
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
                "line-color": sec_core,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    8,
                    0.6,
                    12,
                    2.5,
                    16,
                    6.5,
                    19,
                    19,
                ],
            },
        },
        {
            "id": "roads-expressway-core",
            "type": "line",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 4,
            "maxzoom": 24,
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
                "line-color": exp_core,
                "line-width": [
                    "interpolate",
                    ["exponential", 1.5],
                    ["zoom"],
                    4,
                    0.5,
                    8,
                    1.5,
                    12,
                    3.5,
                    16,
                    8,
                    19,
                    22,
                ],
            },
        },
        {
            "id": "roads-direction-major",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 17,
            "maxzoom": 24,
            "filter": ["in", "road_class", *major_road_classes],
            "layout": {
                "symbol-placement": "line",
                "symbol-spacing": 100,
                "text-field": direction_text_expr,
                "text-font": ["Open Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    17,
                    14,
                    19,
                    20,
                    21,
                    26,
                    22,
                    32,
                    23,
                    38,
                ],
                "text-rotation-alignment": "map",
                "text-keep-upright": False,
                "text-allow-overlap": True,
                "text-ignore-placement": True,
                "text-anchor": "center",
                "text-offset": [0, 0],
            },
            "paint": {
                "text-color": arrow_color,
                "text-halo-color": arrow_halo,
                "text-halo-width": arrow_halo_width,
            },
        },
        {
            "id": "roads-direction-local",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 17,
            "maxzoom": 24,
            "filter": ["!in", "road_class", *major_road_classes],
            "layout": {
                "symbol-placement": "line",
                "symbol-spacing": 100,
                "text-field": direction_text_expr,
                "text-font": ["Open Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    17,
                    13,
                    19,
                    18,
                    21,
                    24,
                    22,
                    30,
                    23,
                    36,
                ],
                "text-rotation-alignment": "map",
                "text-keep-upright": False,
                "text-allow-overlap": True,
                "text-ignore-placement": True,
                "text-anchor": "center",
                "text-offset": [0, 0],
            },
            "paint": {
                "text-color": arrow_color,
                "text-halo-color": arrow_halo,
                "text-halo-width": arrow_halo_width,
            },
        },
        {
            "id": "roads-label",
            "type": "symbol",
            "source": "jod562",
            "source-layer": "road_networks",
            "minzoom": 6,
            "maxzoom": 24,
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
                "text-color": label_color,
                "text-halo-color": halo_color,
                "text-halo-width": halo_width,
            },
        },
    ]


def _build_light_style(
    clean_base: str, tile_url: str, buildings_3d: bool = False
) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Light)",
        "metadata": {
            "description": "Standard Light vector map style for JOD562 GIS Platform",
            "style_id": "light",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=9",
        "sprite": f"{clean_base}/sprite",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 22,
            },
            "terrain-rgb": {
                "type": "raster-dem",
                "tiles": [f"{clean_base}/terrain/{{z}}/{{x}}/{{y}}.webp"],
                "tileSize": 256,
                "maxzoom": 14,
                "encoding": "mapbox",
            },
        },
        "layers": [
            {
                "id": "background",
                "type": "background",
                "paint": {"background-color": "#f5f5f5"},
            },
            {
                "id": "lulc",
                "type": "fill",
                "source": "jod562",
                "source-layer": "lulc",
                "minzoom": 3,
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
                "paint": {
                    "fill-color": "#aadaff",
                    "fill-opacity": 1,
                },
            },
            {
                "id": "waterways",
                "type": "line",
                "source": "jod562",
                "source-layer": "waterbody_line",
                "minzoom": 5,
                "maxzoom": 24,
                "paint": {
                    "line-color": "#aadaff",
                    "line-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        5,
                        0.5,
                        14,
                        2.5,
                    ],
                },
                "layout": {
                    "line-cap": "round",
                    "line-join": "round",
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
                "maxzoom": 24,
                "paint": {
                    "line-color": "#475569",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("light", buildings_3d=buildings_3d),
            *_build_road_layers("light"),
            {
                "id": "waterbodies-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 8,
                "maxzoom": 24,
                "filter": [
                    "all",
                    ["has", "name"],
                    ["!=", ["get", "name"], ""],
                    [
                        "any",
                        [">=", ["zoom"], 15],
                        [
                            "all",
                            [">=", ["zoom"], 13],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 10000],
                        ],
                        [
                            "all",
                            [">=", ["zoom"], 11],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 100000],
                        ],
                        [
                            "all",
                            [">=", ["zoom"], 8],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 500000],
                        ],
                    ],
                ],
                "layout": {
                    "text-field": "{name}",
                    "text-font": ["Open Sans Italic"],
                    "text-size": 11,
                    "text-padding": 4,
                    "symbol-placement": "point",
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
                "maxzoom": 24,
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
                "maxzoom": 24,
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


def _build_dark_style(
    clean_base: str, tile_url: str, buildings_3d: bool = False
) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Dark)",
        "metadata": {
            "description": "High-contrast Dark vector map style for JOD562 GIS Platform",
            "style_id": "dark",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=9",
        "sprite": f"{clean_base}/sprite",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 22,
            },
            "terrain-rgb": {
                "type": "raster-dem",
                "tiles": [f"{clean_base}/terrain/{{z}}/{{x}}/{{y}}.webp"],
                "tileSize": 256,
                "maxzoom": 14,
                "encoding": "mapbox",
            },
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
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
                "paint": {
                    "line-color": "#64748b",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("dark", buildings_3d=buildings_3d),
            *_build_road_layers("dark"),
            {
                "id": "waterbodies-label",
                "type": "symbol",
                "source": "jod562",
                "source-layer": "waterbody_polygon",
                "minzoom": 8,
                "maxzoom": 24,
                "filter": [
                    "all",
                    ["has", "name"],
                    ["!=", ["get", "name"], ""],
                    [
                        "any",
                        [">=", ["zoom"], 15],
                        [
                            "all",
                            [">=", ["zoom"], 13],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 10000],
                        ],
                        [
                            "all",
                            [">=", ["zoom"], 11],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 100000],
                        ],
                        [
                            "all",
                            [">=", ["zoom"], 8],
                            [">=", ["coalesce", ["get", "area_sq_m"], 0], 500000],
                        ],
                    ],
                ],
                "layout": {
                    "text-field": "{name}",
                    "text-font": ["Open Sans Italic"],
                    "text-size": 11,
                    "text-padding": 4,
                    "symbol-placement": "point",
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


SENTINEL2_TILE_URL = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg"
SENTINEL2_ATTRIBUTION = (
    '&copy; <a href="https://s2maps.eu" target="_blank">Sentinel-2 cloudless - s2maps.eu</a> '
    'by <a href="https://eox.at" target="_blank">EOX IT Services GmbH</a> '
    "(Contains modified Copernicus Sentinel data)"
)


def _build_pure_satellite_style(clean_base: str, tile_url: str = "") -> dict[str, Any]:
    sat_tile_url = f"{clean_base}/satellite/{{z}}/{{x}}/{{y}}.jpg"
    if "?" in tile_url:
        qs = tile_url.split("?", 1)[1]
        sat_tile_url = f"{sat_tile_url}?{qs}"

    return {
        "version": 8,
        "name": "JOD562 Basemap (Copernicus Sentinel-2 Satellite)",
        "metadata": {
            "description": "Copernicus Sentinel-2 Cloudless Satellite Imagery for JOD562 GIS Platform",
            "style_id": "satellite",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=9",
        "sprite": f"{clean_base}/sprite",
        "sources": {
            "satellite-tiles": {
                "type": "raster",
                "tiles": [sat_tile_url],
                "tileSize": 256,
                "maxzoom": 14,
                "attribution": SENTINEL2_ATTRIBUTION,
            },
        },
        "layers": [
            {
                "id": "satellite-base",
                "type": "raster",
                "source": "satellite-tiles",
                "minzoom": 0,
                "maxzoom": 24,
            },
        ],
    }


def _build_satellite_hybrid_style(
    clean_base: str, tile_url: str, buildings_3d: bool = False
) -> dict[str, Any]:
    sat_tile_url = f"{clean_base}/satellite/{{z}}/{{x}}/{{y}}.jpg"
    if "?" in tile_url:
        qs = tile_url.split("?", 1)[1]
        sat_tile_url = f"{sat_tile_url}?{qs}"

    return {
        "version": 8,
        "name": "JOD562 Basemap (Satellite Hybrid)",
        "metadata": {
            "description": "Sentinel-2 Satellite Imagery with Vector Overlays for JOD562 GIS Platform",
            "style_id": "satellite-hybrid",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=9",
        "sprite": f"{clean_base}/sprite",
        "sources": {
            "satellite-tiles": {
                "type": "raster",
                "tiles": [sat_tile_url],
                "tileSize": 256,
                "maxzoom": 14,
                "attribution": SENTINEL2_ATTRIBUTION,
            },
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 22,
            },
        },
        "layers": [
            {
                "id": "satellite-base",
                "type": "raster",
                "source": "satellite-tiles",
                "minzoom": 0,
                "maxzoom": 24,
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
            *_build_building_layers("satellite", buildings_3d=buildings_3d),
            *_build_road_layers("satellite"),
            *_build_place_layers("satellite"),
            *_build_poi_layers("satellite-hybrid"),
        ],
    }


def _build_topo_style(
    clean_base: str, tile_url: str, buildings_3d: bool = False
) -> dict[str, Any]:
    return {
        "version": 8,
        "name": "JOD562 Basemap (Topographic Contours)",
        "metadata": {
            "description": "Topographic contour and terrain style for JOD562 GIS Platform",
            "style_id": "topo",
        },
        "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=9",
        "sprite": f"{clean_base}/sprite",
        "sources": {
            "jod562": {
                "type": "vector",
                "tiles": [tile_url],
                "minzoom": 0,
                "maxzoom": 22,
            },
            "terrain-rgb": {
                "type": "raster-dem",
                "tiles": [f"{clean_base}/terrain/{{z}}/{{x}}/{{y}}.webp"],
                "tileSize": 256,
                "maxzoom": 14,
                "encoding": "mapbox",
            },
        },
        "layers": [
            {
                "id": "background",
                "type": "background",
                "paint": {"background-color": "#f5f0e6"},
            },
            {
                "id": "terrain-hillshade",
                "type": "hillshade",
                "source": "terrain-rgb",
                "layout": {"visibility": "visible"},
                "paint": {
                    "hillshade-shadow-color": "#3f3b38",
                    "hillshade-highlight-color": "#ffffff",
                    "hillshade-accent-color": "#5b664d",
                    "hillshade-exaggeration": 0.6,
                },
            },
            {
                "id": "lulc",
                "type": "fill",
                "source": "jod562",
                "source-layer": "lulc",
                "minzoom": 6,
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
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
                "maxzoom": 24,
                "paint": {
                    "line-color": "#57534e",
                    "line-width": 1.2,
                },
            },
            *_build_building_layers("topo", buildings_3d=buildings_3d),
            *_build_road_layers("topo"),
            *_build_place_layers("topo"),
            *_build_poi_layers("topo"),
        ],
    }
