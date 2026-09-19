# OSM Data Ingestion Standards

## Layer Scope & Execution
- **Road Network Separation**: By default, exclude or skip `road_networks` (`gis_osm_roads_free`) during general OSM state data ingestion passes unless explicitly requested (e.g. via `--include-roads`).
- **Core Non-Road GIS Layers**: Focus primary ingestion pipelines on the 6 foundational non-road spatial layers:
  1. `gis_osm_railways_free` -> `rail_networks`
  2. `gis_osm_waterways_free` -> `waterbody_line`
  3. `gis_osm_water_a_free` -> `waterbody_polygon`
  4. `gis_osm_transport_a_free` -> `transport_areas`
  5. `gis_osm_landuse_a_free` -> `lulc` (type: `landuse`)
  6. `gis_osm_protected_areas_a_free` -> `lulc` (type: `protected_area`)
- **Deduplication**: Features in non-partitioned layers (`rail_networks`, `waterbody_*`, `transport_areas`) sharing the same `osm_id` across neighboring state GeoPackages must be deduplicated by skipping already-ingested `osm_id`s.
- **Selective State Filtering**: Ingestion scripts must support skipping or including specific states via `--state` and `--exclude-states` flags.
