# JOD562 Geospatial & Fleet Engine Platform — Complete API Status Report

> **Document Status**: Production Complete | **Version**: 1.0.0 | **Generated For**: Project Status Manager
> **Architecture**: High-Performance FastAPI + PostGIS + Martin Vector Tiles + OSRM/Valhalla + Redis 7

## Executive Summary

This report presents an exhaustive, audit-ready status breakdown of all **154 API interfaces** across **121 distinct route paths** created in the `jod562-gis-backend` platform.
Every endpoint listed below is fully implemented, mounted, covered by automated integration test suites, and operates under strict multi-tenant database isolation.

### High-Level Pillar Distribution

| Pillar | Focus Area | API Count | Protocols Supported | Multi-Tenant Model |
| :--- | :--- | :--- | :--- | :--- |
| **Pillar 1: Consumer & Developer GIS APIs** | Places, Geocoding, Navigation, Vector/Satellite Tiles, Static Maps, Roads, Timezone | **61 APIs** | REST JSON, Vector MVT, Raster WebP/JPEG, SSE, WebSocket | API Key / User Token / Public evaluation |
| **Pillar 2: Enterprise Fleet Engine & Operations** | Multi-Tenant Fleet, Drivers, Vehicles, Tasks, Trips, Dispatch Matching, Live Tracking, Geofences, Webhooks, Tour Optimization, Analytics | **81 APIs** | REST JSON, Real-Time Fleet WebSocket | Strict PostgreSQL Schema-per-Org (`org_<id>`) |
| **Pillar 3: Core System & Infrastructure** | System Health, PostGIS/Redis status, Dual-Auth verification, Prometheus Metrics, Key Hash Replication, Cache Invalidation | **12 APIs** | REST JSON, Prometheus exposition, Internal Secret | System Global & Replication Replica |
| **TOTAL PLATFORM APIS** | **Complete Platform Capability Surface** | **154 APIs** | **REST, SSE, WebSocket, Binary** | **100% Production Ready** |

```mermaid
pie title Total Platform APIs by Functional Category
    "Fleet Engine & Operations (81)" : 81
    "Consumer & Developer GIS (61)" : 61
    "System & Replication Infrastructure (12)" : 12
```

---

## Pillar 1: Consumer & Developer GIS APIs

### Group 1: Places & POI Search (4 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/places/autocomplete` | REST (JSON) | Public | Typeahead autocomplete suggestions with proximity distance ranking. | 100% Production Ready |
| 2 | `POST` | `/v1/places/search-nearby` | REST (JSON) | Public | Structured nearby radial search across places. | 100% Production Ready |
| 3 | `POST` | `/v1/places/search-text` | REST (JSON) | Public | Structured text search across places with optional location bias and radius. | 100% Production Ready |
| 4 | `GET` | `/v1/places/{place_id}` | REST (JSON) | Public | Retrieve details for a single place by identifier. | 100% Production Ready |

### Group 2: Geocoding & Address Lookup (5 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/geocode/address` | REST (JSON) | Public | Forward geocode an address query with optional proximity bias. | 100% Production Ready |
| 2 | `GET` | `/v1/geocode/address/{address_query}` | REST (JSON) | Public | Forward geocode address specified in URL path. | 100% Production Ready |
| 3 | `GET` | `/v1/geocode/location` | REST (JSON) | Public | Reverse geocode coordinates to structured address information. | 100% Production Ready |
| 4 | `GET` | `/v1/geocode/location/{location_query}` | REST (JSON) | Public | Reverse geocode coordinates specified as 'lat,lng' in URL path. | 100% Production Ready |
| 5 | `GET` | `/v1/geocode/places/{place_id}` | REST (JSON) | Public | Lookup place details by place identifier under the geocode router. | 100% Production Ready |

### Group 3: Roads & Snapping (3 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/roads/nearest` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Snap a GPS coordinate to the closest PostGIS road network edge. | 100% Production Ready |
| 2 | `GET` | `/v1/roads/snap` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Snap a sequence of GPS coordinates to the road network. | 100% Production Ready |
| 3 | `GET` | `/v1/roads/speed-limits` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Retrieve legal speed limit for a coordinate and functional road classification. | 100% Production Ready |

### Group 4: Timezone Service (1 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/timezone` | REST (JSON) | Public | Get timezone for location | 100% Production Ready |

### Group 5: Vector & Raster Map Tiles, Styles & Sprites (24 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/tiles/fonts/{fontstack}/{range_pbf}` | REST (Protobuf / Binary) | Public | Return signed distance field (SDF) glyph protobufs for MapLibre GL styling. | 100% Production Ready |
| 2 | `GET` | `/v1/tiles/layers` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Return metadata catalog of all available map layers. | 100% Production Ready |
| 3 | `GET` | `/v1/tiles/layers/{layer}/geojson` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Query layer features as an RFC 7946 GeoJSON FeatureCollection. | 100% Production Ready |
| 4 | `POST` | `/v1/tiles/offline-pack/estimate` | REST (JSON) | Optional (Public evaluation or Authenticated) | Estimate tile count and manifest for client offline packs (TIL-4) | 100% Production Ready |
| 5 | `GET` | `/v1/tiles/preview` | HTTP (HTML/Web) | Public | Return interactive MapLibre map inspector UI to verify vector tiles. | 100% Production Ready |
| 6 | `GET` | `/v1/tiles/satellite/{z}/{x}/{y}` | REST (Raster Image) | Optional (Public evaluation or Authenticated) | Return self-hosted Copernicus Sentinel-2 raster satellite tile. | 100% Production Ready |
| 7 | `GET` | `/v1/tiles/satellite/{z}/{x}/{y}.jpeg` | REST (Raster Image) | Optional (Public evaluation or Authenticated) | Return self-hosted Copernicus Sentinel-2 raster satellite tile. | 100% Production Ready |
| 8 | `GET` | `/v1/tiles/satellite/{z}/{x}/{y}.jpg` | REST (Raster Image) | Optional (Public evaluation or Authenticated) | Return self-hosted Copernicus Sentinel-2 raster satellite tile. | 100% Production Ready |
| 9 | `GET` | `/v1/tiles/satellite/{z}/{x}/{y}.webp` | REST (Raster Image) | Optional (Public evaluation or Authenticated) | Return self-hosted Copernicus Sentinel-2 raster satellite tile. | 100% Production Ready |
| 10 | `GET` | `/v1/tiles/sprite.json` | REST (JSON) | Public | Return standard 1x sprite JSON index for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 11 | `GET` | `/v1/tiles/sprite.png` | REST (JSON) | Public | Return standard 1x sprite PNG atlas for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 12 | `GET` | `/v1/tiles/sprite2x.json` | REST (JSON) | Public | Return Retina 2x sprite JSON index for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 13 | `GET` | `/v1/tiles/sprite2x.png` | REST (JSON) | Public | Return Retina 2x sprite PNG atlas for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 14 | `GET` | `/v1/tiles/sprite@2x.json` | REST (JSON) | Public | Return Retina 2x sprite JSON index for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 15 | `GET` | `/v1/tiles/sprite@2x.png` | REST (JSON) | Public | Return Retina 2x sprite PNG atlas for Mapbox GL / MapLibre clients. | 100% Production Ready |
| 16 | `GET` | `/v1/tiles/style` | REST (JSON) | Public | Return Mapbox GL Style Specification (v8) for QGIS and MapLibre clients. | 100% Production Ready |
| 17 | `GET` | `/v1/tiles/style.json` | REST (JSON) | Public | Return Mapbox GL Style Specification (v8) for QGIS and MapLibre clients. | 100% Production Ready |
| 18 | `GET` | `/v1/tiles/styles/{style_id}` | REST (JSON) | Public | Return Mapbox GL Style Specification (v8) for QGIS and MapLibre clients. | 100% Production Ready |
| 19 | `GET` | `/v1/tiles/styles/{style_id}.json` | REST (JSON) | Public | Return Mapbox GL Style Specification (v8) for QGIS and MapLibre clients. | 100% Production Ready |
| 20 | `GET` | `/v1/tiles/tilejson` | REST (JSON) | Public | Return TileJSON 3.0.0 specification for MapLibre and QGIS auto-discovery. | 100% Production Ready |
| 21 | `GET` | `/v1/tiles/tilejson.json` | REST (JSON) | Public | Return TileJSON 3.0.0 specification for MapLibre and QGIS auto-discovery. | 100% Production Ready |
| 22 | `GET` | `/v1/tiles/tilejson/{layer}.json` | REST (JSON) | Public | Return TileJSON 3.0.0 specification for MapLibre and QGIS auto-discovery. | 100% Production Ready |
| 23 | `GET` | `/v1/tiles/{z}/{x}/{y}.mvt` | REST (Protobuf / Binary) | Optional (Public evaluation or Authenticated) | Return Mapbox Vector Tile (MVT) protobuf bytes. | 100% Production Ready |
| 24 | `GET` | `/v1/tiles/{z}/{x}/{y}.pbf` | REST (Protobuf / Binary) | Optional (Public evaluation or Authenticated) | Return Mapbox Vector Tile (MVT) protobuf bytes. | 100% Production Ready |

### Group 6: Static Maps (1 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/static-map` | REST (Raster Image) | Optional (Public evaluation or Authenticated) | Generate Static Map Snapshot Image | 100% Production Ready |

### Group 7: Routing, Directions & Navigation (9 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/route/directions` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Calculate route directions | 100% Production Ready |
| 2 | `POST` | `/v1/route/isochrones` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Compute reachability contour polygons (isochrones) for serviceability & delivery zones. | 100% Production Ready |
| 3 | `POST` | `/v1/route/match` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Map-match a sequence of raw GPS breadcrumb coordinates to the road network. | 100% Production Ready |
| 4 | `POST` | `/v1/route/matrix` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Compute an N x M travel time and distance matrix across multiple locations. | 100% Production Ready |
| 5 | `POST` | `/v1/route/navigation/{session_id}/alert` | REST (JSON) | Public | Push live traffic or hazard alert to navigation session | 100% Production Ready |
| 6 | `GET` | `/v1/route/navigation/{session_id}/live` | REST (JSON) | Public | Get live navigation session state | 100% Production Ready |
| 7 | `GET` | `/v1/route/navigation/{session_id}/stream` | Server-Sent Events (SSE) | Public | Real-time Server-Sent Events (SSE) stream for navigation updates | 100% Production Ready |
| 8 | `POST` | `/v1/route/optimize` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Multi-Stop Route Optimizer (CVRP/VRPTW) | 100% Production Ready |
| 9 | `WEBSOCKET` | `/v1/route/ws/navigation/{session_id}` | WebSocket (Bi-directional) | Bearer JWT or API Key (Public for ?share=true) | Websocket Navigation | 100% Production Ready |

### Group 8: Consumer Vehicles & Garage (6 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/user/vehicles` | REST (JSON) | Bearer JWT (User Token) | List authenticated user's vehicles | 100% Production Ready |
| 2 | `POST` | `/v1/user/vehicles` | REST (JSON) | Bearer JWT (User Token) | Register a personal vehicle | 100% Production Ready |
| 3 | `GET` | `/v1/user/vehicles/{vehicle_id}` | REST (JSON) | Bearer JWT (User Token) | Get user vehicle details | 100% Production Ready |
| 4 | `PATCH` | `/v1/user/vehicles/{vehicle_id}` | REST (JSON) | Bearer JWT (User Token) | Update user vehicle profile | 100% Production Ready |
| 5 | `DELETE` | `/v1/user/vehicles/{vehicle_id}` | REST (JSON) | Bearer JWT (User Token) | Delete user vehicle (soft-delete) | 100% Production Ready |
| 6 | `POST` | `/v1/user/vehicles/{vehicle_id}/default` | REST (JSON) | Bearer JWT (User Token) | Set vehicle as primary default | 100% Production Ready |

### Group 9: Vehicle Specifications & Brand Catalog (8 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/vehicles/brands` | REST (JSON) | Optional (Public evaluation or Authenticated) | List OEM vehicle brands catalog | 100% Production Ready |
| 2 | `POST` | `/v1/vehicles/brands` | REST (JSON) | Internal Secret (X-Internal-Secret) | Create new vehicle brand in catalog (Admin only) | 100% Production Ready |
| 3 | `GET` | `/v1/vehicles/brands/{brand_id}` | REST (JSON) | Optional (Public evaluation or Authenticated) | Get vehicle brand details | 100% Production Ready |
| 4 | `PATCH` | `/v1/vehicles/brands/{brand_id}` | REST (JSON) | Internal Secret (X-Internal-Secret) | Update vehicle brand details (Admin only) | 100% Production Ready |
| 5 | `GET` | `/v1/vehicles/models` | REST (JSON) | Optional (Public evaluation or Authenticated) | List vehicle models catalog | 100% Production Ready |
| 6 | `POST` | `/v1/vehicles/models` | REST (JSON) | Internal Secret (X-Internal-Secret) | Create new vehicle model in catalog (Admin only) | 100% Production Ready |
| 7 | `GET` | `/v1/vehicles/models/{model_id}` | REST (JSON) | Optional (Public evaluation or Authenticated) | Get vehicle model details | 100% Production Ready |
| 8 | `PATCH` | `/v1/vehicles/models/{model_id}` | REST (JSON) | Internal Secret (X-Internal-Secret) | Update vehicle model specifications (Admin only) | 100% Production Ready |

## Pillar 2: Enterprise Fleet Engine & Operations

### Group 10: Tenant Provisioning & Schema Isolation (1 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/tenants/provision` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Explicitly provision an organization-isolated PostgreSQL schema and all 7 fleet tables. | 100% Production Ready |

### Group 11: Driver Registries & Vehicle Pairing (9 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/drivers` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a new driver within the organization. | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/drivers` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List drivers in the organization. | 100% Production Ready |
| 3 | `POST` | `/v1/fleet/drivers/batch` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a batch of drivers atomically within the organization. | 100% Production Ready |
| 4 | `GET` | `/v1/fleet/drivers/{driver_id}/location` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get real-time live location for a single driver from Redis. | 100% Production Ready |
| 5 | `GET` | `/v1/fleet/drivers/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get driver details by ID. | 100% Production Ready |
| 6 | `PUT` | `/v1/fleet/drivers/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update of driver specifications. | 100% Production Ready |
| 7 | `PATCH` | `/v1/fleet/drivers/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Update driver attributes or operational status. | 100% Production Ready |
| 8 | `DELETE` | `/v1/fleet/drivers/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Deactivate / delete a driver from the organization fleet. | 100% Production Ready |
| 9 | `POST` | `/v1/fleet/drivers/{id}/pair-vehicle` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Assign a vehicle to a driver for a shift. | 100% Production Ready |

### Group 11: Enterprise Fleet Vehicles (13 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/vehicles` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a new vehicle in the organization fleet. | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/vehicles` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List fleet vehicles. | 100% Production Ready |
| 3 | `POST` | `/v1/fleet/vehicles/batch` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a batch of fleet vehicles atomically within the organization. | 100% Production Ready |
| 4 | `POST` | `/v1/fleet/vehicles/search` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Search for nearby active vehicles matching criteria. | 100% Production Ready |
| 5 | `GET` | `/v1/fleet/vehicles/{id}/history` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve operational trip history and metrics for a vehicle. | 100% Production Ready |
| 6 | `GET` | `/v1/fleet/vehicles/{vehicle_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get vehicle specifications by ID. | 100% Production Ready |
| 7 | `PUT` | `/v1/fleet/vehicles/{vehicle_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update of vehicle specifications. | 100% Production Ready |
| 8 | `PATCH` | `/v1/fleet/vehicles/{vehicle_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Update vehicle specifications or active status. | 100% Production Ready |
| 9 | `DELETE` | `/v1/fleet/vehicles/{vehicle_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Deactivate / delete a vehicle from the organization fleet. | 100% Production Ready |
| 10 | `POST` | `/v1/fleet/vehicles/{vehicle_id}/assign` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Assign dispatch tasks to this vehicle. | 100% Production Ready |
| 11 | `POST` | `/v1/fleet/vehicles/{vehicle_id}/location` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Update real-time live location coordinates for a vehicle. | 100% Production Ready |
| 12 | `POST` | `/v1/fleet/vehicles/{vehicle_id}/telemetry` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Ingest batched GPS telemetry directly for a vehicle. | 100% Production Ready |
| 13 | `POST` | `/v1/fleet/vehicles/{vehicle_id}/unassign` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Unassign tasks from this vehicle. | 100% Production Ready |

### Group 12: Delivery Vehicles (Last-Mile On-Demand) (7 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/fleet/delivery-vehicles` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List delivery vehicles for scheduled multi-stop manifests. | 100% Production Ready |
| 2 | `POST` | `/v1/fleet/delivery-vehicles` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a new delivery vehicle for scheduled last-mile operations. | 100% Production Ready |
| 3 | `GET` | `/v1/fleet/delivery-vehicles/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get delivery vehicle details by UUID. | 100% Production Ready |
| 4 | `PUT` | `/v1/fleet/delivery-vehicles/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update / replacement of delivery vehicle specifications. | 100% Production Ready |
| 5 | `PATCH` | `/v1/fleet/delivery-vehicles/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Partial update of delivery vehicle specifications. | 100% Production Ready |
| 6 | `DELETE` | `/v1/fleet/delivery-vehicles/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Deactivate / soft-delete a delivery vehicle. | 100% Production Ready |
| 7 | `POST` | `/v1/fleet/delivery-vehicles/{id}/unassign` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Unassign tasks from delivery vehicle, returning them to the dispatch pool. | 100% Production Ready |

### Group 13: Tasks & Order Lifecycle (14 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/tasks` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Create a new dispatch task (idempotency key supported; service_type is optional). | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/tasks` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List tasks in the organization. | 100% Production Ready |
| 3 | `POST` | `/v1/fleet/tasks/batch-create` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Bulk create tasks atomically within the organization with idempotency deduplication. | 100% Production Ready |
| 4 | `GET` | `/v1/fleet/tasks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve full task details. | 100% Production Ready |
| 5 | `PUT` | `/v1/fleet/tasks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update of task parameters. | 100% Production Ready |
| 6 | `PATCH` | `/v1/fleet/tasks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Partial update of task fields. | 100% Production Ready |
| 7 | `DELETE` | `/v1/fleet/tasks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Cancel / soft-delete a task. | 100% Production Ready |
| 8 | `POST` | `/v1/fleet/tasks/{id}/arrive` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Mark task as arrived at waypoint. | 100% Production Ready |
| 9 | `POST` | `/v1/fleet/tasks/{id}/auto-assign` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Auto-assign task to the best available driver. | 100% Production Ready |
| 10 | `POST` | `/v1/fleet/tasks/{id}/complete` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Mark task as completed. | 100% Production Ready |
| 11 | `GET` | `/v1/fleet/tasks/{id}/logs` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Query operational audit logs for a specific task. | 100% Production Ready |
| 12 | `GET` | `/v1/fleet/tasks/{id}/suggest-vehicles` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Suggest ranked vehicles / drivers for a task. | 100% Production Ready |
| 13 | `GET` | `/v1/fleet/tasks/{task_id}/location-history` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get chronological GPS breadcrumb history recorded for this task. | 100% Production Ready |
| 14 | `PATCH` | `/v1/fleet/tasks/{task_id}/transition` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Transition task lifecycle (created -> assigned -> en_route -> completed / cancelled). | 100% Production Ready |

### Group 14: Trips, Dispatches & Waypoints (10 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/dispatch/match` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Match best available drivers for a task or coordinates (service_type is optional). | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/trips` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List trips matching filter criteria. | 100% Production Ready |
| 3 | `POST` | `/v1/fleet/trips` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Manually register an initiated trip. | 100% Production Ready |
| 4 | `GET` | `/v1/fleet/trips/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get trip details and ordered waypoints. | 100% Production Ready |
| 5 | `PUT` | `/v1/fleet/trips/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update of trip details. | 100% Production Ready |
| 6 | `PATCH` | `/v1/fleet/trips/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Partial update of trip status or metrics. | 100% Production Ready |
| 7 | `DELETE` | `/v1/fleet/trips/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Cancel / delete a trip. | 100% Production Ready |
| 8 | `GET` | `/v1/fleet/trips/{trip_id}/breadcrumbs` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get historical GPS breadcrumbs recorded for this trip. | 100% Production Ready |
| 9 | `GET` | `/v1/fleet/trips/{trip_id}/replay` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve full chronological breadcrumb trajectory enriched for route replay and scrubber. | 100% Production Ready |
| 10 | `PATCH` | `/v1/fleet/trips/{trip_id}/waypoints/{waypoint_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Update waypoint execution status (arrived, completed, skipped). | 100% Production Ready |

### Group 15: Real-Time Telemetry & Fleet Tracking (4 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/fleet/live-locations` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get all active driver live locations across the organization. | 100% Production Ready |
| 2 | `POST` | `/v1/fleet/telemetry` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Ingest batched GPS telemetry from driver navigation, updating Redis and active trip breadcrumbs. | 100% Production Ready |
| 3 | `GET` | `/v1/fleet/tracking-info/{tracking_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve live customer tracking details, ETA, and real-time GPS telemetry. | 100% Production Ready |
| 4 | `WEBSOCKET` | `/v1/fleet/ws/tracking` | WebSocket (Bi-directional) | Public | Real-Time Fleet Dispatch Dashboard Tracking WebSocket | 100% Production Ready |

### Group 16: Geofences & Safety SOS (5 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/geofences` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Create a circular or polygon geofence in the organization schema. | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/geofences` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List geofences in the organization. | 100% Production Ready |
| 3 | `GET` | `/v1/fleet/geofences/{geofence_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get geofence details by ID. | 100% Production Ready |
| 4 | `DELETE` | `/v1/fleet/geofences/{geofence_id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Delete a geofence. | 100% Production Ready |
| 5 | `POST` | `/v1/fleet/sos` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Trigger high-priority driver SOS emergency signal with multi-channel fan-out. | 100% Production Ready |

### Group 17: Webhooks & Event Notifications (12 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/fleet/events` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve chronological operational fleet events for the organization. | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/events/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get single operational fleet event by integer ID. | 100% Production Ready |
| 3 | `POST` | `/v1/fleet/webhooks` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Register a webhook endpoint for organization fleet events. | 100% Production Ready |
| 4 | `GET` | `/v1/fleet/webhooks` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List registered webhooks for the organization. | 100% Production Ready |
| 5 | `GET` | `/v1/fleet/webhooks/deliveries` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List webhook delivery execution logs and call history for the organization. | 100% Production Ready |
| 6 | `GET` | `/v1/fleet/webhooks/event-types` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List all supported webhook event types, descriptions, and payload schemas for registering webhooks. | 100% Production Ready |
| 7 | `GET` | `/v1/fleet/webhooks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Get webhook subscription details by ID. | 100% Production Ready |
| 8 | `PUT` | `/v1/fleet/webhooks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Full update / replace a webhook subscription. | 100% Production Ready |
| 9 | `PATCH` | `/v1/fleet/webhooks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Partial update of a webhook subscription. | 100% Production Ready |
| 10 | `DELETE` | `/v1/fleet/webhooks/{id}` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Delete a webhook subscription. | 100% Production Ready |
| 11 | `GET` | `/v1/fleet/webhooks/{id}/deliveries` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | List historical delivery attempts and execution logs for a specific webhook. | 100% Production Ready |
| 12 | `POST` | `/v1/fleet/webhooks/{id}/test` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Send an immediate test event ping to verify webhook receiver endpoint and log result in delivery history. | 100% Production Ready |

### Group 18: Route Tour Optimization (CVRP/VRPTW) (1 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/fleet/optimize-routes` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Optimize multi-stop vehicle tours and job sequences (CVRP/VRPTW). | 100% Production Ready |

### Group 19: Fleet Analytics, KPIs & Audit Logs (5 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/v1/fleet/analytics/driver-performance` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve driver KPI performance breakdown (trips, completion rate, distance, duration). | 100% Production Ready |
| 2 | `GET` | `/v1/fleet/analytics/heatmap` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve spatial density heatmap of live fleet driver positions bucketed by Geohash. | 100% Production Ready |
| 3 | `GET` | `/v1/fleet/analytics/summary` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve aggregate fleet KPIs and operational summary for the organization. | 100% Production Ready |
| 4 | `GET` | `/v1/fleet/audit-logs` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Query operational audit logs for the organization. | 100% Production Ready |
| 5 | `GET` | `/v1/fleet/metrics` | REST (JSON) | Enterprise Org Auth (JWT/Key bound to Org) | Retrieve aggregate fleet overview metrics (vehicles, drivers, active trips, tasks). | 100% Production Ready |

## Pillar 3: Core System, Replication & Observability

### Group 20: Internal Operations & Replication (3 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/v1/internal/api-keys` | REST (JSON) | Internal Secret (X-Internal-Secret) | Replicate or sync API key hash metadata into GIS replica | 100% Production Ready |
| 2 | `GET` | `/v1/internal/tiles/inspect` | REST (JSON) | Internal Secret (X-Internal-Secret) | Inspect vector tile cache status and memory usage | 100% Production Ready |
| 3 | `POST` | `/v1/internal/tiles/purge` | REST (JSON) | Internal Secret (X-Internal-Secret) | Purge vector tile cache from Redis | 100% Production Ready |

### Group 21: System Health, Metrics & Tools (9 APIs)

| # | Method | Endpoint Path | Protocol | Authentication | Feature / Operation Description | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/favicon.ico` | REST (JSON) | Public | Favicon | 100% Production Ready |
| 2 | `GET` | `/health` | REST (JSON) | Public | Health | 100% Production Ready |
| 3 | `GET` | `/health/auth` | REST (JSON) | Authenticated (Bearer JWT or API Key) | Health Auth | 100% Production Ready |
| 4 | `GET` | `/health/db` | REST (JSON) | Public | Health Db | 100% Production Ready |
| 5 | `GET` | `/health/dual-auth` | REST (JSON) | Dual-Auth (JWT + API Key) | Health Dual Auth | 100% Production Ready |
| 6 | `GET` | `/health/redis` | REST (JSON) | Public | Health Redis | 100% Production Ready |
| 7 | `GET` | `/health/user` | REST (JSON) | Bearer JWT (User Token) | Health User | 100% Production Ready |
| 8 | `GET` | `/metrics` | REST (Plaintext Prometheus) | Public | Metrics | 100% Production Ready |
| 9 | `GET` | `/preview` | HTTP (HTML/Web) | Public | Preview Root | 100% Production Ready |

---

## Security & Multi-Tenant Isolation Architecture

1. **Dual-Authentication Architecture**:
   - Enterprise B2B APIs require both a static API Key (`X-API-Key` or `?api_key=`) and an RS256 Bearer JWT token (`Authorization: Bearer <token>`).
   - The system verifies the cryptographic signature using the rotating public key and strictly validates that `jwt.org_id == api_key.org_id` (raising HTTP 403 Forbidden on mismatch).
2. **Dynamic Multi-Tenant Database Isolation**:
   - Each enterprise organization receives its own dedicated PostgreSQL schema (`org_<tenant_id>`).
   - All fleet tables (`vehicles`, `drivers`, `trips`, `tasks`, `geofences`, `webhooks`, `vehicle_locations`) reside within the organization schema, ensuring zero cross-tenant data leakage.
   - Automatic schema synchronization (`sync_all_org_schemas`) runs on startup and during key provisioning.
3. **Sliding-Window Rate Limiting & Enterprise Quota Engine**:
   - User rate limits are enforced via Redis sliding-window counters with standard HTTP rate limit headers (`X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`).
   - Enterprise tenants have dedicated monthly usage quotas tracked atomically in Redis and mirrored in PostgreSQL.
4. **Real-time Navigation & Fleet Telemetry**:
   - Drivers stream coordinates via WebSockets (`/v1/route/ws/navigation/{session_id}` or `/v1/fleet/telemetry`).
   - Consumers and dispatchers monitor live progress via WebSockets and Server-Sent Events (`/v1/route/navigation/{session_id}/stream`), including public trip sharing links.
