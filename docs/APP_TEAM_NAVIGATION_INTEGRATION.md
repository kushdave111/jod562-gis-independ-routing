# App Team Integration Guide: Personal Turn-by-Turn Navigation & Real-Time Rerouting

This technical guide is written for the **Mobile Application Team (React Native / Flutter / Native Mobile)** building personal, Google Maps-style turn-by-turn navigation using the **JOD562 GIS Platform Backend**.

---

## 1. High-Level Architecture (Single-User Navigation)

In a personal navigation app (like Google Maps), there is no "driver vs customer" split. The user is driving their own vehicle using their own phone.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        User's Phone (Mobile App)                       │
│                                                                        │
│   [Phone GPS Chip] ────► Local Map Camera & Blue Arrow (0ms lag)       │
│          │                                                             │
│          ▼ (Every 1-2 sec)                                             │
│   [Navigation WebSocket]                                               │
└──────────┬───────────────────────────────────────▲─────────────────────┘
           │                                       │
           │ 1. Telemetry (lat, lng, speed)        │ 2. Traffic / Hazard Alert
           ▼                                       │    or Server Reroute
┌──────────────────────────────────────────────────┴─────────────────────┐
│                           GIS Backend Services                         │
│                                                                        │
│  • Map Vector Tiles:    GET  /v1/tiles/style.json?api_key=...          │
│  • Directions & Reroute: POST /v1/route/directions                     │
│  • Navigation WebSocket: WS   /v1/route/ws/navigation/{session_id}     │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. The 4 Steps to Build Personal Navigation

### Step 1: Render "Our Map" in the App
The GIS platform hosts its own MapLibre vector tiles, fonts, and styles.

* **Style URL**:
  ```
  http://<GIS_HOST>:8000/v1/tiles/style.json?api_key=jod_live_...
  ```
* In React Native (using `@maplibre/maplibre-react-native`):
  ```tsx
  <MapLibreGL.MapView
    styleURL={`http://<GIS_HOST>:8000/v1/tiles/style.json?api_key=${API_KEY}`}
    style={{ flex: 1 }}
  >
    <MapLibreGL.Camera
      followUserLocation={true}
      followUserMode="compass" // Heading-Up 3D view
      pitch={45} // Tilted perspective
      zoomLevel={17}
    />
    <MapLibreGL.UserLocation visible={true} showsUserHeadingIndicator={true} />
  </MapLibreGL.MapView>
  ```

---

### Step 2: Fetch Initial Route Line & Turn Steps
When the user picks a destination and taps **"Start Navigation"**:

* **Endpoint**: `POST /v1/route/directions`
* **Headers**: `X-API-Key: jod_live_...`
* **Request Payload**:
  ```json
  {
    "origin": { "lat": 22.3212, "lng": 73.1791 },
    "destination": { "lat": 22.3080, "lng": 73.1890 },
    "profile": "car"
  }
  ```
* **Response**:
  * `data.geojson`: GeoJSON `LineString` to draw the blue route line on the map.
  * `data.legs[0].steps`: Turn-by-turn maneuvers (e.g. *"In 200m, Turn Right onto RC Dutt Road"*).

---

### Step 3: Connect to the Navigation WebSocket
Create a session ID (e.g. `nav_trip_` + UUID) and open the WebSocket:

* **URL**:
  ```
  ws://<GIS_HOST>:8000/v1/route/ws/navigation/{session_id}?api_key=jod_live_...
  ```

#### What the App SENDS to the WebSocket:
While driving, every 1–2 seconds:
```json
{
  "type": "telemetry",
  "latitude": 22.32120,
  "longitude": 73.17912,
  "heading_deg": 90.0,
  "speed_mps": 11.2,
  "accuracy_meters": 3.5,
  "timestamp": "2026-10-09T19:30:00.000Z"
}
```

#### What the App RECEIVES from the WebSocket:
1. **Heartbeat Pong**:
   Send `{"type": "ping"}` $\rightarrow$ Receive `{"type": "pong"}`.
2. **Real-time Traffic / Hazard Alerts**:
   The server pushes alerts when incidents or congestion occur ahead:
   ```json
   {
     "type": "alert",
     "category": "traffic",
     "title": "Heavy Congestion Ahead",
     "message": "Traffic delay of 6 minutes detected on Ring Road.",
     "severity": "warning"
   }
   ```

---

### Step 4: Real-Time Rerouting (When User Misses a Turn)

There are two rerouting triggers:

#### A. Fast Client Rerouting (Driver Takes Wrong Turn)
1. The app monitors distance between the phone's current GPS and the active route line.
2. If distance $> 30\text{–}40$ meters:
   * **Notify WebSocket**:
     ```json
     {
       "type": "reroute_event",
       "reason": "off_route",
       "latitude": 22.3235,
       "longitude": 73.1810
     }
     ```
   * **Instantly Call Directions API**:
     Call `POST /v1/route/directions` with:
     * `origin`: current phone GPS `[22.3235, 73.1810]`
     * `destination`: trip destination
   * **Update Map**:
     Clear the old polyline and draw the new route line. The user experiences zero interruption.

#### B. Server-Pushed Traffic Reroute
If backend traffic analysis detects a severe road block or faster bypass route:
1. The backend sends down the WebSocket:
   ```json
   {
     "type": "reroute",
     "title": "Faster Route Found",
     "message": "Heavy traffic ahead. Rerouting via Bypass Road saves 7 mins."
   }
   ```
2. The app fetches the new route from `POST /v1/route/directions` and updates the map.

---

## 3. Summary Checklist for the App Team

| Task | What to Use |
| :--- | :--- |
| **Map Rendering** | Vector Style: `GET /v1/tiles/style.json?api_key=...` |
| **Route Calculation** | `POST /v1/route/directions` |
| **Live Navigation Stream** | `ws://<host>:8000/v1/route/ws/navigation/{session_id}?api_key=...` |
| **GPS Tracking** | Native phone GPS chip (`watchPosition`) moving camera locally |
| **Off-route Rerouting** | Detect $>30\text{m}$ off-route $\rightarrow$ call `POST /v1/route/directions` |
