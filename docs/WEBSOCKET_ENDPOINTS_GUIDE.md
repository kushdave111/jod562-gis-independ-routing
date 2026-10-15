# GIS Backend WebSocket Endpoints & Payload Guide

This document is the official technical reference for client applications, mobile apps, web dashboards, and frontend developers integrating with the **GIS Platform Services WebSocket APIs**.

---

## Table of Contents
1. [General Connection & Protocol Guidelines](#1-general-connection--protocol-guidelines)
2. [Endpoint 1: Fleet Live Tracking Stream](#2-endpoint-1-fleet-live-tracking-stream)
   - [Overview & Purpose](#overview--purpose)
   - [Connection URL & Query Parameters](#connection-url--query-parameters)
   - [Authentication](#authentication)
   - [CLI Testing Commands (`wscat`)](#cli-testing-commands-wscat)
   - [Payload Specifications (Server -> Client)](#payload-specifications-server---client)
     - [A. Driver Telemetry (`driver_telemetry`)](#a-driver-telemetry-driver_telemetry)
     - [B. Speeding Alert (`speeding.alert`)](#b-speeding-alert-speedingalert)
     - [C. Geofence Enter Event (`geofence.enter`)](#c-geofence-enter-event-geofenceenter)
     - [D. Geofence Exit Event (`geofence.exit`)](#d-geofence-exit-event-geofenceexit)
     - [E. Waypoint Arrived Event (`waypoint.arrived`)](#e-waypoint-arrived-event-waypointarrived)
     - [F. Emergency SOS Alert (`sos.triggered`)](#f-emergency-sos-alert-sostriggered)
3. [Endpoint 2: Real-Time Turn-by-Turn Navigation Stream](#3-endpoint-2-real-time-turn-by-turn-navigation-stream)
   - [Overview & Purpose](#overview--purpose-1)
   - [Connection URL & Query Parameters](#connection-url--query-parameters-1)
   - [Client Roles & Modes](#client-roles--modes)
   - [CLI Testing Commands (`wscat`)](#cli-testing-commands-wscat-1)
   - [Client to Server Payloads (Upstream)](#client-to-server-payloads-upstream)
     - [A. Heartbeat Ping](#a-heartbeat-ping)
     - [B. GPS Telemetry Update](#b-gps-telemetry-update)
     - [C. Reroute Event](#c-reroute-event)
   - [Server to Client Payloads (Downstream)](#server-to-client-payloads-downstream)
     - [A. Heartbeat Pong](#a-heartbeat-pong)
     - [B. Shared Trip Replay & Live Telemetry](#b-shared-trip-replay--live-telemetry)
     - [C. Navigation, Hazard & Traffic Alerts](#c-navigation-hazard--traffic-alerts)
4. [Error Codes & Disconnection Reasons](#4-error-codes--disconnection-reasons)

---

## 1. General Connection & Protocol Guidelines

- **Base Schemes**:
  - Local Development: `ws://localhost:8000`
  - Production (SSL/TLS): `wss://<your-domain>`
- **API Prefix**: All GIS API routes are prefixed strictly with `/v1` (defined in `settings.API_V1_PREFIX`).
- **Query Parameter Authentication**: Because standard browser WebSocket implementations (`new WebSocket(url)`) do not support custom request headers like `Authorization` or `X-API-Key`, all WebSocket endpoints accept credentials as URL query parameters.

---

## 2. Endpoint 1: Fleet Live Tracking Stream

### Overview & Purpose
Provides a real-time broadcast of vehicle positions, driver status, dynamic speeding violations, automated geofence entry/exit, destination waypoint arrivals, and SOS emergency alerts. All events are isolated and scoped to the authenticated organization.

### Connection URL & Query Parameters
- **Path**: `/v1/fleet/ws/tracking`
- **Supported Parameters**:
  | Parameter | Type | Required | Description |
  | :--- | :--- | :--- | :--- |
  | `token` | `string` | Optional* | Bearer RS256 JWT containing user/driver identity and `org_id`. |
  | `api_key` | `string` | Optional* | Organization GIS API Key (e.g. `jod_live_...`). |

*\*At least one of `token` or `api_key` MUST be provided. If neither is valid or authenticated, connection is rejected.*

### Authentication
1. **User/Driver JWT**: Verifies the signature statelessly and extracts `org_id` from the token payload claims.
2. **API Key**: Verifies the key from Redis hash lookup to obtain `org_id`.

If authentication fails, the server closes the connection immediately with WebSocket close code `1008 (Policy Violation)`.

### CLI Testing Commands (`wscat`)

```bash
# Connect using Bearer JWT
wscat -c "ws://localhost:8000/v1/fleet/ws/tracking?token=eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9..."

# Connect using Organization API Key
wscat -c "ws://localhost:8000/v1/fleet/ws/tracking?api_key=jod_live_8f3a9e21b5c4d0e6"
```

---

### Payload Specifications (Server -> Client)

#### A. Driver Telemetry (`driver_telemetry`)
Sent whenever an active driver or device ingests a position update.
```json
{
  "type": "driver_telemetry",
  "org_id": "019483b8-6a95-78e2-9be0-128c94fa10e3",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "driver_name": "Rohan Sharma",
  "latitude": 28.613939,
  "longitude": 77.209021,
  "speed_mps": 11.4,
  "heading_deg": 182.5,
  "accuracy_meters": 4.2,
  "status": "active",
  "current_vehicle_id": "019483c5-92ab-7922-b5e1-93c401490d1f",
  "active_trip_id": "019483db-9883-7d84-a1bf-4f11464dbb23",
  "timestamp": "2026-10-09T17:40:00.120Z"
}
```

#### B. Speeding Alert (`speeding.alert`)
Sent immediately when a driver exceeds the speed limit for the active road segment.
```json
{
  "event": "speeding.alert",
  "org_id": "019483b8-6a95-78e2-9be0-128c94fa10e3",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "speed_kmh": 72.8,
  "speed_limit_kmh": 50.0,
  "latitude": 28.614502,
  "longitude": 77.209845,
  "timestamp": "2026-10-09T17:40:05.300Z"
}
```

#### C. Geofence Enter Event (`geofence.enter`)
Triggered when a vehicle crosses into a defined spatial geofence polygon.
```json
{
  "event": "geofence.enter",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "geofence_id": "019483aa-44e2-76dc-b793-ec13714dfaa5",
  "geofence_name": "Central Distribution Hub",
  "latitude": 28.614210,
  "longitude": 77.209530
}
```

#### D. Geofence Exit Event (`geofence.exit`)
Triggered when a vehicle leaves a defined spatial geofence polygon.
```json
{
  "event": "geofence.exit",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "geofence_id": "019483aa-44e2-76dc-b793-ec13714dfaa5",
  "geofence_name": "Central Distribution Hub",
  "latitude": 28.619020,
  "longitude": 77.214080
}
```

#### E. Waypoint Arrived Event (`waypoint.arrived`)
Triggered automatically when a vehicle approaches within 50 meters of a trip waypoint.
```json
{
  "type": "waypoint.arrived",
  "event": "waypoint.arrived",
  "org_id": "019483b8-6a95-78e2-9be0-128c94fa10e3",
  "trip_id": "019483db-9883-7d84-a1bf-4f11464dbb23",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "waypoint_id": "019483dc-0c1b-75a2-92a0-4c31be275130",
  "sequence_order": 1,
  "waypoint_type": "dropoff",
  "latitude": 28.618450,
  "longitude": 77.215600,
  "timestamp": "2026-10-09T17:41:15.000Z"
}
```

#### F. Emergency SOS Alert (`sos.triggered`)
Triggered immediately upon driver panic button press.
```json
{
  "alert_id": "019483e5-8299-7da2-9b24-7dae5c26b91c",
  "event": "sos.triggered",
  "driver_id": "019483c2-28e4-7491-94cf-6c41b8a95610",
  "driver_name": "Rohan Sharma",
  "driver_phone": "+919876543210",
  "vehicle_id": "019483c5-92ab-7922-b5e1-93c401490d1f",
  "incident_type": "accident",
  "latitude": 28.615012,
  "longitude": 77.210432,
  "details": "Collision with stationary barrier. Driver unhurt, requires assistance.",
  "timestamp": "2026-10-09T17:42:01.850Z"
}
```

---

## 3. Endpoint 2: Real-Time Turn-by-Turn Navigation Stream

### Overview & Purpose
A bidirectional real-time communication channel modeled after Google Maps Turn-by-Turn Navigation. It supports:
1. **Navigating Driver**: Continually streams live GPS updates and receives rerouting triggers, road closures, and hazard updates.
2. **Companion Viewer ("Share Trip Progress")**: Third-party viewers watching live driver movements in real-time.

### Connection URL & Query Parameters
- **Path**: `/v1/route/ws/navigation/{session_id}`
- **Path Variable**:
  - `session_id`: Unique identifier for the active navigation trip session (e.g., `sess_a84f1092`).
- **Supported Query Parameters**:
  | Parameter | Type | Required | Default | Description |
  | :--- | :--- | :--- | :--- | :--- |
  | `token` | `string` | Required for Drivers* | `null` | Bearer RS256 JWT for the driver. |
  | `api_key` | `string` | Required for Drivers* | `null` | Organization GIS API Key (e.g. `jod_live_...`). |
  | `share` | `boolean` | Optional | `false` | Set to `true` for a "Share Trip Progress" link (allows unauthenticated viewer access). |
  | `role` | `string` | Optional | `navigator` | Role alias: `"viewer"`, `"watch"`, `"navigator"`, or `"driver"`. |

*\*Drivers must provide either `token` or `api_key`. If omitted or invalid on driver connections, the server rejects with WebSocket close code `1008 (Policy Violation / Unauthorized)`.*
*\*Companion Viewers (`?share=true` or `?role=viewer`) do NOT require credentials, enabling frictionless live trip sharing via contact links.*

### Client Roles & Modes
- **Viewer Mode** (`?share=true` or `?role=viewer`):
  - **No credentials required**.
  - Upon connection, the server immediately sends the latest cached location state (replayed from Redis).
  - Continuously receives downstream vehicle movement telemetry updates.
- **Driver / Navigator Mode** (Default, no `share=true`):
  - **Requires `token` or `api_key`**.
  - Client sends incoming GPS telemetry updates.
  - Server stores state in Redis with 1-hour expiration and broadcasts to channel listeners.
  - Receives upstream system alerts (`alert`, `reroute`, `hazard`, `traffic`).

### CLI Testing Commands (`wscat`)

```bash
# 1. Connect as navigating driver (with API key)
wscat -c "ws://localhost:8000/v1/route/ws/navigation/sess_a84f1092?api_key=jod_live_8f3a9e21b5c4d0e6"

# 2. Connect as navigating driver (with JWT)
wscat -c "ws://localhost:8000/v1/route/ws/navigation/sess_a84f1092?token=eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9..."

# 3. Connect as companion trip viewer (unauthenticated public share link)
wscat -c "ws://localhost:8000/v1/route/ws/navigation/sess_a84f1092?share=true"
```

---

### Client to Server Payloads (Upstream)

#### A. Heartbeat Ping
Clients should send periodic pings to keep the connection alive over mobile networks.
```json
{
  "type": "ping"
}
```

#### B. GPS Telemetry Update
Sent by the driver at regular intervals (e.g. 1–3 seconds).
```json
{
  "type": "telemetry",
  "latitude": 28.613939,
  "longitude": 77.209021,
  "speed_mps": 8.5,
  "heading_deg": 185.0,
  "accuracy_meters": 3.1,
  "bearing": 185.0,
  "timestamp": "2026-10-09T17:43:00.000Z",
  "current_step_index": 3,
  "distance_to_next_step_meters": 120.5,
  "remaining_distance_meters": 4500.0,
  "remaining_duration_seconds": 650.0
}
```
*(Alternative supported `type` values: `"location"`)*

#### C. Reroute Event
Sent by the client when off-route deviation occurs or alternative path is selected.
```json
{
  "type": "reroute_event",
  "reason": "off_route",
  "latitude": 28.614900,
  "longitude": 77.210500,
  "deviated_distance_meters": 48.2,
  "timestamp": "2026-10-09T17:43:10.000Z"
}
```

---

### Server to Client Payloads (Downstream)

#### A. Heartbeat Pong
Server responds instantly to client ping:
```json
{
  "type": "pong"
}
```

#### B. Shared Trip Replay & Live Telemetry
When a viewer connects with `?share=true`, the server immediately replays the cached location state, and then continuously streams live movement:
```json
{
  "type": "telemetry",
  "session_id": "sess_a84f1092",
  "latitude": 28.613939,
  "longitude": 77.209021,
  "speed_mps": 8.5,
  "heading_deg": 185.0,
  "accuracy_meters": 3.1,
  "remaining_distance_meters": 4500.0,
  "remaining_duration_seconds": 650.0,
  "timestamp": "2026-10-09T17:43:00.000Z"
}
```

#### C. Navigation, Hazard & Traffic Alerts
Sent to the navigating driver when an incident, congestion alert, or server-calculated reroute occurs:
```json
{
  "type": "alert",
  "session_id": "sess_a84f1092",
  "category": "traffic",
  "title": "Heavy Congestion Ahead",
  "message": "Traffic delay of 6 minutes detected on Outer Ring Road. Faster route available.",
  "severity": "warning",
  "timestamp": "2026-10-09T17:43:30.000Z"
}
```
*(Also filtered on server for message types: `"reroute"`, `"hazard"`, `"traffic"`)*

---

## 4. Error Codes & Disconnection Reasons

| Close Code | Constant | Reason / Scenario |
| :--- | :--- | :--- |
| `1000` | `WS_1000_NORMAL_CLOSURE` | Clean disconnect by client or server when session completes. |
| `1008` | `WS_1008_POLICY_VIOLATION` | **Unauthorized**. Returned when `token` or `api_key` is invalid or missing on protected endpoints. |
| `1006` | `WS_1006_ABNORMAL_CLOSURE` | Network drop, timeout, or unexpected socket termination. |
