# JOD562 — Fleet Engine: Final Requirements

**Version:** 1.0 (derived from Master Spec v3.0.0 §6, §9, §10) | **Owner:** GIS Platform Team | **Stack:** Python / FastAPI, Redis (live positions), PostgreSQL (history), event bus

## 1. Purpose
Vertical-agnostic dispatch and tracking core comparable to Google Fleet Engine. Shared primitives: **Task, Trip, Vehicle, Driver, Tracking**. Only dispatch *matching strategy* varies per vertical (`service_type`: Food / Rides / Courier), selected by configuration, never hardcoded branches.

## 2. Modules & Boundaries
| Module | Owns | Does NOT own |
|---|---|---|
| **Dispatch** | Task→driver/vehicle matching, vertical strategies, driver timeout/rejection retries | Long-term task state; live GPS ingestion |
| **Tracking** | GPS telemetry ingestion, live position store, geofence + speeding checks, event publishing | Assignment decisions; task lifecycle |
| **Tasks & Trips** | Authoritative state machine (create → complete/cancel) | Matching algorithms; route computation |
| **Analytics** | Async event consumption: heatmaps, utilization, driver efficiency | Anything on the live decision path |

Modules communicate via a shared in-memory position store (Redis) and an event bus.

## 3. Functional Requirements

### 3.1 Tasks & Trips
| ID | Requirement |
|---|---|
| FE-T1 | `POST /v1/tasks` creates a task with pickup/dropoff coordinates, time windows, `service_type`. |
| FE-T2 | `PATCH /v1/tasks/{id}` updates state; driver progress events also drive transitions. |
| FE-T3 | States: `created → assigned → en_route → completed`, plus `cancelled`. Transitions validated server-side (no illegal jumps). |
| FE-T4 | Platform enforces **no** built-in cooldowns, driver penalties, or dispatch timers; acceptance timeouts, reassignment and scheduling policy belong to the customer's backend. |
| FE-T5 | Idempotency keys on create/update **[Proposed]**. |

### 3.2 Dispatch
| ID | Requirement |
|---|---|
| FE-D1 | Pluggable strategy per `service_type` (Food, Rides, Courier), chosen by config. |
| FE-D2 | Matching uses live position store + ETA from GIS routing/matrix. |
| FE-D3 | Handles driver timeout and rejection retries per strategy config. |
| FE-D4 | Multi-stop assignment via GIS VROOM (Courier). |

### 3.3 Registries (via API)
| ID | Requirement |
|---|---|
| FE-R1 | `POST /v1/drivers` registers a driver under an org (enterprise-driven registration). |
| FE-R2 | Vehicles: plate, class (2W / 4W / Cargo Van), make/model/year, fuel type, odometer, maintenance flags. |
| FE-R3 | Driver-to-vehicle pairing per shift. |
| FE-R4 | Driver status: `available`, `active_on_trip`, `idle_on_break`, `offline`. |

### 3.4 Tracking & Telemetry
| ID | Requirement |
|---|---|
| FE-K1 | Ingest batched **HTTP/2 POST every 5 s** from `<DriverNavigation />`: lat, lng, speed, heading, accuracy, hardware timestamp. |
| FE-K2 | Deduplicate on hardware timestamp (offline SQLite queue flushes late/replayed packets). |
| FE-K3 | Apply Kalman filtering and map-match (GIS snap-to-road). |
| FE-K4 | Write latest position to Redis; append breadcrumbs for the active trip. |
| FE-K5 | Evaluate geofence enter/exit per update via GIS containment; emit events. |
| FE-K6 | Speeding: compare speed vs `maxspeed`; alert when > 10% over. |
| FE-K7 | Stream live positions to Fleet Console (WebSocket) and `<TripTracker />` (WSS/SSE), scoped per org / per trip token. |
| FE-K8 | SOS: priority POST → immediate fan-out to Fleet Console (WebSocket) and emergency webhooks/SMS with GPS, vehicle ID, route state. |
| FE-K9 | Live speed vs limit, fuel/battery, trip ID, GPS quality exposed to the inspection panel. |

### 3.5 Geospatial Services Used (from GIS)
Point-to-point ETA/distance, distance matrix, VROOM optimization, geofence containment, map matching.

### 3.6 Webhooks
| ID | Requirement |
|---|---|
| FE-W1 | Emit on: `task.created`, `task.assigned`, `task.en_route`, `task.completed`, `task.cancelled`; also `driver.arrived`, geofence enter/exit, SOS, speeding. |
| FE-W2 | Signed payloads; retries with backoff **[Proposed]**; per-org endpoint registration. |
| FE-W3 | Delivery is asynchronous and never blocks the driver's response. |

### 3.7 Completion Side Effects (non-blocking)
1. **Archive:** trip record, actual driven path, distance, duration → PostgreSQL from Redis.
2. **Webhook:** `task.completed` to subscribed enterprise endpoints.
3. **Analytics:** emit events for heatmaps, distance, trip-duration metrics.

### 3.8 Analytics
Heatmaps of driver coverage and busy zones, utilization, driver efficiency, historical trip reports; **breadcrumb replay** with time scrubber data (speed, idle intervals, harsh braking).

## 4. Data & Storage
| Data | Store |
|---|---|
| Live positions (ephemeral) | Redis |
| Completed trips, breadcrumbs, audit logs | PostgreSQL |
| Registries (drivers/vehicles for fleet ops) | PostgreSQL, org-scoped **[Proposed: confirm vs Application DB, see Q1]** |
| Org ↔ GIS tenant binding | Application DB (reference only) |

## 5. Communication Protocols
| Stream | Protocol |
|---|---|
| Driver telemetry | Client → REST, batched HTTP/2 POST every 5 s |
| Dynamic reroute broadcast | Server → WSS/SSE; APNs/FCM when backgrounded |
| Fleet asset tracking | WSS to Fleet Console |
| Incident pins | REST pull by viewport bbox |
| SOS | REST priority POST + WebSocket / SMS fan-out |

## 6. Non-Functional Requirements
| ID | Requirement |
|---|---|
| FE-N1 | Sub-second geofence evaluation per position update |
| FE-N2 | Tenant isolation on every query via `org_id` |
| FE-N3 | Analytics off the live path; must not add latency to dispatch or tracking |
| FE-N4 | Horizontal scaling of Tracking ingest independent of Dispatch |
| FE-N5 | Metering: active telemetry streams, geofence evaluations, VROOM runs reported per org |
| FE-N6 | [Proposed] Position update visible to subscribers < 2 s end to end |

## 7. Delivery (Fleet Engine items in Master Roadmap)
- **S7–S8:** live driver telemetry stream to Fleet Engine; Fleet Console live map (needs WebSocket gateway + Redis stream).
- **S9–S10:** multi-vertical dispatch, VROOM integration, role gates.
- **S11–S12:** hardening, load and field testing.

## 8. Open Questions
- **Q1** Driver/vehicle registries: master spec places "Vehicle Garage" and driver registries in the Application DB (§8.1, §9) but Fleet Engine APIs (`POST /v1/drivers`) create them. Which service owns them?
- **Q2** Incident crowdsourcing (Bayesian confidence, proximity validation) is listed under the Application Backend, but incident pins are a map-viewport pull. Confirm GIS/Fleet does not own it.
- **Q3** State-machine diagrams were images in the source; confirm no additional states (e.g., `arrived`, `failed`, `rejected`).
- **Q4** Telemetry retention period and breadcrumb sampling rate.
- **Q5** Analytics stack (stream processor and store) is not specified.
