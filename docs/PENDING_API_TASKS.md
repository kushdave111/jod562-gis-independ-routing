# Pending API Tasks & Backlog

This document tracks endpoints and capabilities from the Google Maps Platform & Google Fleet Engine checklist deferred for future implementation. All pending endpoints must adhere to [`.agents/rules/api-endpoint-design-conventions.md`](file:///c:/Users/Jay/Documents/GitHub/jod562-gis-backend/.agents/rules/api-endpoint-design-conventions.md) (strictly `/v1/`, clean REST naming, no colons).

---

## 1. Elevation API

- **Proposed Endpoint**: `GET /v1/elevation`
- **Description**: Resolves terrain elevation in meters above sea level for discrete coordinates or sampled points along a polyline path.
- **Query Parameters**:
  - `locations`: Single `lat,lng` or pipe-separated coordinate list `lat,lng|lat,lng`.
  - `path`: Polyline or sampled route coordinates.
  - `samples`: Number of sample points along the path.
- **Dependencies & Prerequisites**:
  - Integration of a PostGIS raster Digital Elevation Model (DEM) table (e.g., SRTM 30m / 90m or Copernicus DEM) or external DEM tile provider.
  - Spatial query using `ST_Value(rast, ST_Transform(geom, ...))` or bilinear interpolation.

---

## 2. Static Map API (✅ Implemented)

- **Endpoint**: `GET /v1/static-map`
- **Description**: Server-side raster image generation returning PNG/JPEG/WEBP map snapshots with markers, polylines, auto-framing, and Redis buffer caching.
- **Query Parameters**:
  - `center`: `lat,lng` center coordinate (optional; auto-frames if omitted with markers/path).
  - `zoom`: Zoom level (0–20; auto-calculated if omitted).
  - `size`: Image dimensions, e.g. `600x400` (max 2048x2048).
  - `scale`: Resolution scale (1x standard, 2x for Retina).
  - `format`: `png`, `jpg`, `jpeg`, `webp`.
  - `style`: `light`, `dark`, `satellite-hybrid`, `topo`.
  - `markers`: Pinned marker locations with color, size, and label support (`color:red|label:A|lat,lng`).
  - `path`: Polyline or coordinate series overlaid on the map with custom weight, color, and fill (`color:blue|weight:5|lat,lng|lat,lng` or `enc:...`).
- **Features Implemented**:
  - Web Mercator EPSG:3857 projection calculations.
  - Pillow rasterizer with 4 cartographic themes and subtle background grid.
  - PostGIS road network and spatial feature overlays within viewport bounding box.
  - Antialiased route polylines and teardrop marker pins with drop shadows.
  - Redis image buffer caching with ETags and HTTP 304 Not Modified support.
  - Attribution watermark: "© JOD562 / Easy-Cater GIS".

---

## 3. Place Photos Media API

- **Proposed Endpoint**: `GET /v1/places/{place_id}/photos/{photo_id}/media`
- **Description**: Retrieves photographic media attachments associated with points of interest.
- **Query Parameters**:
  - `max_width_px`: Maximum image width for on-the-fly resizing.
  - `max_height_px`: Maximum image height.
- **Dependencies & Prerequisites**:
  - Object storage (S3 / MinIO / local blob store) for storing POI photos.
  - Database schema table linking `poi_id` to media metadata, photo URLs, and attribution.

---

## 4. Street View & Street View Static

- **Proposed Endpoints**:
  - `GET /v1/streetview/metadata`: Checks availability and metadata for panorama closest to coordinate.
  - `GET /v1/streetview/thumbnail`: Retrieves preview image for panorama.
  - `GET /v1/streetview/tiles/{z}/{x}/{y}`: Serves equirectangular or cubemap panorama tile slices.
  - `GET /v1/streetview/static`: Returns a static image snapshot facing a specific pitch and heading.
- **Dependencies & Prerequisites**:
  - 360-degree panoramic street-level imagery collection.
  - Tiled cubemap image ingestion pipeline.

---

## 5. Geolocation API

- **Proposed Endpoint**: `POST /v1/geolocation`
- **Description**: Triangulates device geographical coordinates and accuracy radius from cellular tower identifiers (MCC, MNC, LAC, Cell ID) and WiFi access point MAC addresses (BSSID, signal strength).
- **Dependencies & Prerequisites**:
  - Cellular base station database (e.g. OpenCellID) or WiFi beacon registry.
  - Triangulation and multilateration algorithm.
