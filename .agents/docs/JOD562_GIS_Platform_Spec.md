# JOD562 — GIS Platform Services: Final Specification

**Version:** 1.0 (derived from Master Spec v3.0.0) | **Owner:** GIS Platform Team | **Stack:** Python / FastAPI, Valhalla, OSRM, VROOM, PostgreSQL (spatial), Redis, CDN edge

## 1. Purpose & Scope
GIS Platform Services is a pure, reusable geospatial layer: geocoding, places, routing, vector tiles, geofence math. It is authenticated by API key only and has **zero awareness of users, organizations, reviews, or business rules**. It must be embeddable in internal apps and exposable to third parties (Mapbox / Google Maps Platform model).

**In scope:** Geocoding, Places, Routing (Valhalla/OSRM), Multi-stop optimization (VROOM), Vector tiles (MVT) + CDN, Geofence containment math, API-key validation replica, quota enforcement.
**Out of scope:** User identity, OTP, reviews/UGC, saved places, vehicle garage, billing (all Application Backend). Fleet Engine is specified separately (`JOD562_Fleet_Engine_Requirements.md`). Auth in `JOD562_GIS_Auth_Requirements.md`.

## 2. Architectural Principles
| # | Principle |
|---|---|
| P1 | No user identity in GIS. A driver and an anonymous web viewer are indistinguishable; only the API key matters. |
| P2 | Zero domain-logic leakage. No business rules, org hierarchy, or user profiles inside GIS. |
| P3 | Zero-proxy direct path. Clients and third parties call GIS directly for tiles and routing. |
| P4 | No synchronous call to the Application Backend during request handling. |
| P5 | Org-scoped overlays (geofences, style templates) isolated by row-level security. |

## 3. Sub-Engines

### 3.1 Geocoding
- **GEO-1** Forward geocoding and autocomplete against the master gazetteer; returns coordinates, street, district, postal code.
- **GEO-2** Reverse geocoding: lat/lng → nearest valid address and street segment.
- **GEO-3** Autocomplete must support client-side debounce; server returns ranked results. [Proposed: p95 < 200 ms]
- **GEO-4** POI master gazetteer: landmarks, transport hubs, commercial centers, public utilities.

### 3.2 Places
- **PLC-1** Text search, nearby discovery (by category + radius / viewport bbox), place-detail lookup.
- **PLC-2** Categories at minimum: Fuel, Restaurants, Cafes, Hospitals, EV Charging, Parking, Hotels.
- **PLC-3** Place metadata: name, address, hours, phone, website, amenities. Reviews, ratings and photos are **not** GIS data (Application Backend).

### 3.3 Vector Tiles
- **TIL-1** Serve Mapbox Vector Tiles (protobuf) from spatial road/feature layers.
- **TIL-2** CDN edge caching with cache-control headers; **sub-50 ms** edge delivery target.
- **TIL-3** Styles: Standard Day, Night Dark, Satellite Hybrid, Topographic Contours.
- **TIL-4** Offline pack support for clients (max 500 MB per pack; LRU pruning is client-side).
- **TIL-5** Tile purge / cache inspection are restricted (internal operator credentials).

### 3.4 Routing
- **RTE-1** Modes: Motorcycle (2-wheeler), Car, Transit, Bicycle. Commercial truck presets (weight/height) are on the frontend roadmap; **[Proposed]** expose as Valhalla costing options.
- **RTE-2** Engine selection: **Valhalla** for multi-modal, lane guidance, junction rules; **OSRM** for ultra-low-latency car routing.
- **RTE-3** Multi-modal requests dispatch to engines **concurrently**; response time bounded by slowest call.
- **RTE-4** Route preferences: Fastest, Eco, Shortest; avoid tolls; avoid highways; intermediate waypoints.
- **RTE-5** Request: origin, destination, optional waypoints, mode, preferences.
- **RTE-6** Response: ETA (min), distance, congestion status (Clear/Moderate/Heavy), line geometry with congestion-coloured segments, step-by-step maneuvers (text, bearing, icon, lane guidance), toll indication and estimate where available.
- **RTE-7** Distance/duration matrix endpoint (used by Fleet Engine and third parties).
- **RTE-8** Speed-limit metadata (`maxspeed`) exposed per road segment for client/Fleet speed monitoring.
- **RTE-9** Map-matching / snap-to-road endpoint (Kalman-filtered input, road-network snapped output).

### 3.5 Multi-Stop Optimization (VROOM)
- **OPT-1** Inputs: jobs and pickup-delivery shipments with service times, time windows, skills, volume/weight demand.
- **OPT-2** Vehicles: live coordinates, capacity, skills, shift windows.
- **OPT-3** Distance matrix from Valhalla or OSRM.
- **OPT-4** Solves CVRP / VRPTW; outputs vehicle-to-stop sequence and arrival ETAs.
- **OPT-5** Limit: **50 stops per request** (see open question Q1).

### 3.6 Geofence Math
- **GFN-1** Point-in-polygon and circular containment evaluation.
- **GFN-2** In-memory spatial index for low CPU overhead; sub-second evaluation.
- **GFN-3** Geofence polygons are org-scoped (RLS). GIS evaluates containment only; enter/exit **events** are raised by Fleet Engine.

## 4. API Tiers
| Tier | APIs |
|---|---|
| **Free (current)** | Map Display & Vector Tiles, for all registered users |
| **Paid / Enterprise** | Address & Place Search; Routing & Directions (+ matrix); Geofence Boundary; Multi-Stop Optimizer |
| **Fleet-side paid (Fleet Engine)** | Dispatch & Matching; Live Driver GPS Tracking; Task & Trip Management; Fleet Analytics & Heatmap |
| **Restricted (internal)** | Cache inspection, tile purge, admin diagnostics |

Metered dimensions: routing requests, geofence evaluations, VROOM executions, tile requests [Proposed], active telemetry streams.

## 5. Data Ownership
| Data | Location | Rule |
|---|---|---|
| Tiles (raster/vector) | GIS storage + CDN | Never in Application DB |
| Routing graphs, POI gazetteer | GIS spatial DB | Maintained by GIS team |
| Org geofences, style templates | GIS DB with RLS | Isolated per `gis_tenant_id` |
| API key hashes, origins, quota tiers | GIS local replica | Source of truth is Application DB |
| User / org / review data | **Not stored in GIS** | Only `org_id ↔ gis_tenant_id` binding lives in App DB |

## 6. Non-Functional Requirements
| ID | Requirement |
|---|---|
| NFR-1 | Tile edge latency < 50 ms (global CDN) |
| NFR-2 | Multi-modal route response = slowest single engine call |
| NFR-3 | API key check is cache-first (Redis → local replica); no external call |
| NFR-4 | Key revocation effective immediately (cache invalidation) |
| NFR-5 | Stateless FastAPI workers; horizontal scaling per sub-engine |
| NFR-6 | Routing engines are internal-only, called exclusively by GIS |
| NFR-7 | [Proposed] Availability 99.9%; p95 routing < 1 s for car point-to-point |

## 7. Dependencies & Delivery Mapping
- Frontend Phase 1 (S1–S2) needs the **tile server endpoint**; Phase 2 (S3–S4) needs the **routing REST contract**; Phase 5 (S9–S10) needs routing + VROOM for dispatch.
- Hard dependency: the client SDK (`@jod562/maps-sdk`) cannot do end-to-end testing until GIS routing/tiles and Fleet Engine telemetry endpoints are live in staging.

## 8. Open Questions
- **Q1** VROOM limit is 50 stops per request in §5.5, but §6.4 says "hundreds of waypoints". Which is the contract?
- **Q2** Transit routing: which GTFS feeds and coverage (India)? Valhalla transit needs data ingestion not yet specified.
- **Q3** Live traffic source for congestion colouring and ETAs is not defined.
- **Q4** Satellite imagery provider/licensing for the Satellite/Hybrid style.
- **Q5** Truck routing (weight/height) is in the frontend spec but not in the GIS routing modes; confirm scope.
- **Q6** Free tier limits (rate / daily tile cap) for "all registered users" when GIS has no user identity (keys only).
