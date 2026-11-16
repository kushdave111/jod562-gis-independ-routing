# Search Export API (internal)

Feed used by the application backend to keep the Typesense search index in sync with GIS place data.
Owner: Chetan (places and geocoding). Service-to-service only: every call needs `X-Internal-Secret`.

## Endpoints

| Call | What it does |
|---|---|
| `GET /v1/internal/search-export/sources` | lists sources, supported modes, page sizes |
| `GET /v1/internal/search-export/{source}` | one page of rows |
| `POST /v1/internal/search-export/refresh` | rebuilds the derived road and bus stop views |

`source`: `pois`, `buildings`, `localities`, `landuse` (named areas from `lulc`: parks, societies, industrial estates; only rows with a name), `roads`, `bus-stops`

Query parameters for `GET /{source}`:

| Param | Meaning |
|---|---|
| `mode=full` | every visible row (status is not `inactive`, so `live` and `active` both count), ordered by id (nightly rebuild) |
| `mode=changes&updated_since=<ISO time with offset>` | rows changed since that time, including inactive ones (every few minutes). Not available for `roads` and `bus-stops`. |
| `limit` | rows per page (default 1000, max 5000) |
| `cursor` | `next_cursor` from the previous page |

Response `data`: `items`, `count`, `has_more`, `next_cursor`, `snapshot_time` (database time when the page was read; the indexer uses it as its watermark).

## Why it is cheap for the database

- Keyset paging (`WHERE key > last ORDER BY key LIMIT n`): every page is an index range scan, no OFFSET.
- `(updated_at, id)` indexes on `points_of_interest`, `pois_buildings`, `places_name` (migration `7c1e5a9b3d20`).
  `updated_at` is already kept current by the existing `update_timestamp_trigger`, so no new triggers were added.
- Reads go to the read replica when `DATABASE_READ_URL` is set.
- Each page has a statement timeout (`SEARCH_EXPORT_STATEMENT_TIMEOUT_MS`, default 30 s).
- Each place gets its nearest area name (`locality`) with an index-backed nearest-neighbour lookup.

## Derived views (one search result per real thing)

- `search_road_names`: road_networks stores many edges per road. Same-name edges that touch or lie within
  about 500 m are grouped into one road (`ST_ClusterDBSCAN`). The same name in another city stays separate.
  Roads with only a ref (for example `NH48`) use the ref as their name.
- `search_bus_stops`: upbound and downbound points of the same stop (within about 85 m) become one stop with all its routes.

Both are created empty and filled by `POST /refresh` (the application backend calls it before each nightly rebuild).
The refresh runs `REFRESH MATERIALIZED VIEW CONCURRENTLY`, so readers never see an empty view, and an advisory
lock lets only one refresh run at a time.
