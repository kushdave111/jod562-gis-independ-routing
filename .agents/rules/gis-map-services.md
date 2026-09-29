# GIS Map Tile Services & Martin Integration Rules

## 1. Zero Third-Party Asset Dependency
- Never configure external CDNs or remote URLs in `style.json` or MapLibre client previews.
- All font glyphs must be served via the local self-hosted endpoint:
  `GET /v1/tiles/fonts/{fontstack}/{range}.pbf`
- Style templates must always declare `"glyphs": "{base_url}/fonts/{fontstack}/{range}.pbf"` whenever symbol layers or text labels are used.

## 2. Martin Vector Tile Server Integration
- **Multi-Source Composition**: Martin does not possess a virtual `all` layer. For composite vector tiles (`layer="all"`), dynamically query active layers filtered by zoom level using Martin's comma-separated URL:
  `/{active_table1},{active_table2}/{z}/{x}/{y}`
- **Standardized Layer Naming**: All vector layers within MVTs and `source-layer` selectors in `style.json` must use PostgreSQL table names:
  - `state_boundary` (not `states`)
  - `district_boundary` (not `districts`)
  - `rail_networks` (not `railways`)
  - `waterbody_line` (not `waterways`)
  - `waterbody_polygon` (not `waterbodies`)
  - `transport_areas`
  - `lulc`
- **Watermark Injection**: For unauthenticated tile requests, fetch the clean base tile from Martin, then append the local PostGIS watermark layer bytes before returning to the client. Do not bypass Martin for unauthenticated requests.

## 3. Spatial Geometry Simplification & Query Performance
- Always apply zoom-dependent `ST_Simplify(geom, tolerance)` for low-to-mid zoom queries:
  - $z \le 4$: `tolerance = 0.02`
  - $z \le 6$: `tolerance = 0.008`
  - $z \le 8$: `tolerance = 0.002`
  - $z \le 10$: `tolerance = 0.0005`
  - $z > 10$: raw geometry resolution
- For areal polygons (`waterbody_polygon`) at $z \le 8$, filter out sub-pixel geometries (`ST_Area(geom) > 0.00005`) to prevent tile payload explosion.
- For boundary layers (`state_boundary`, `district_boundary`), extract lines with `ST_Boundary(...)` to prevent polygon clipping edge seams.
