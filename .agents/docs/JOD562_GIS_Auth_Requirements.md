# JOD562 — GIS & Fleet Engine Authentication Requirements

**Version:** 1.1 (Aligned with Diagrams & Architecture Consensus) | **Owner:** GIS Platform Team, with Application Backend team as identity provider

## 1. Model Summary
| Service | Who authenticates | Mechanism |
|---|---|---|
| Application Backend | Users (consumer, driver, dispatcher, admin) | Phone OTP, email/password, Apple/Google. **Sole system of record for identity and token issuer.** |
| GIS Platform Services (Public) | Applications / consumers / web viewers | Static API key `jod_live_...` scoped by origin/bundle ID. Cache-first verification. |
| GIS Platform Services (Authenticated) | Tenant developers / fleet operators | **Dual Auth**: App Key (`jod_live_...`) + Signed JWT (`Authorization: Bearer <token>`). |
| Fleet Engine | Users & drivers acting in an org | **Dual Auth**: App Key (`jod_live_...`) + Short-lived Scoped Token (`org_id`, role, `driver_id`). |
| Fleet Engine (Machine callers) | Enterprise backends (`POST /v1/tasks`, `/v1/drivers`) | Org-scoped API key (`jod_live_...`), resolves tenant directly without user JWT. |
| Fleet Engine (Trip Tracking) | End-customer `<TripTracker />` | App key + **Ephemeral Trip Token** (`trip_id`, read-only). |

GIS and Fleet Engine implement **no login screens, no password credentials, and no local token minting stores**. All JWTs are issued exclusively by the Application Backend and verified statelessly by GIS/Fleet via shared public key / JWKS.

---

## 2. Credential Policies & Request Lifecycle

### 2.1 Request Auth Flow (Dual Mode)
```
Request Arrives
   ├── Public GIS Endpoint (Tiles / Geocoding / Public Directions)
   │     └── Header: `X-API-Key: jod_live_...` or query `?api_key=...`
   │           ├── Validate allowed origins (Origin/Referer) & mobile bundle IDs (X-Bundle-ID / X-Package-Name)
   │           ├── Check key hash in local Redis replica (cache-first)
   │           ├── Enforce 2-tier rate limit (aggregate key RPM + per-client IP sub-limiter)
   │           └── Serve request
   │
   └── Authenticated GIS & Fleet Engine Endpoints
         └── Header: `X-API-Key: jod_live_...` AND `Authorization: Bearer <jwt>`
               ├── Step 1: App Key check (active, unrevoked, origin/bundle verified)
               ├── Step 2: JWT Cryptographic Signature check (shared public key / JWKS, no DB lookup)
               ├── Step 3: JWT Expiry check (reject if exp < now) & Redis JTI revocation check
               ├── Step 4: Token Type Branch:
               │     ├── `token_type: "user"` → Apply per-user sliding-window RPM (`ratelimit:user:{user_id}`)
               │     ├── `token_type: "org"`  → Apply tenant quota, evaluate role permissions, enforce tenant isolation
               │     └── `token_type: "trip"` → Validate `trip_id`, restrict scope strictly to read-only tracking
               └── Serve request
```

---

## 3. GIS API-Key Requirements
| ID | Requirement |
|---|---|
| AUTH-G1 | Every request to GIS carries an API key (`jod_live_...`). Missing/invalid → `401`. |
| AUTH-G2 | Keys are restricted by allowed web origins (`Origin`, `Referer`), iOS/Android bundle IDs (`X-Bundle-ID`, `X-Package-Name`), and quota tier. Violations → `403 Forbidden`. |
| AUTH-G3 | Public GIS endpoints evaluate only the API key. Authenticated GIS & Fleet Engine endpoints enforce Dual Auth (App Key + Signed JWT). |
| AUTH-G4 | Validation is **cache-first**: Redis replica backed by GIS local PostgreSQL replica. **No synchronous call** to Application Backend during request handling. |
| AUTH-G5 | Only key **hashes** (SHA-256) are stored in GIS (never plaintext keys). |
| AUTH-G6 | Two-tier rate limiter for public keys: aggregate key RPM quota + per-client IP sub-limiter (e.g. max 120 RPM per IP per key) to stop single-actor quota exhaustion; exceed → `429`. |
| AUTH-G7 | Usage counters (by API family) emitted to Redis for metering; billing itself lives in the Application Backend. |
| AUTH-G8 | Restricted endpoints (cache inspection, tile purge, admin diagnostics) require **internal operator credentials** (mTLS or internal secret header), separate from customer keys. |
| AUTH-G9 | Org-scoped resources (geofences, style templates) are resolved from key/token → `gis_tenant_id` and isolated by repository query filters and DB **row-level security**. |

---

## 4. Key Lifecycle Replication (Application Backend → GIS)
1. **Source of Truth:** Application Backend issues keys and manages ownership, quota tiers, and metadata.
2. **Publish via Redis Streams:** On create, quota update, or revocation, Application Backend publishes an idempotent event to the `events:api_keys` stream with monotonic sequence/version numbers.
3. **Ingest:** GIS consumer group (`gis-key-replicator`) consumes events and updates its local Redis replica (`apikey:{key_hash}`) and GIS PostgreSQL replica.
4. **Invalidate:** Revocation events immediately delete the Redis key hash entry (`DEL apikey:{key_hash}`) and mark `is_revoked = true` in PostgreSQL.

| ID | Requirement |
|---|---|
| AUTH-R1 | Events are idempotent and ordered per key (version/sequence number; ignore older versions). |
| AUTH-R2 | Revocation takes effect with zero propagation delay beyond cache purge. |
| AUTH-R3 | If the event bus is temporarily unavailable, GIS continues serving from existing Redis/DB replica; a periodic reconciliation worker repairs any drift. |
| AUTH-R4 | Replica holds no user PII (only `key_hash`, `tenant_id`, `org_id`, allowed origins/bundle IDs, quota tier). |

---

## 5. Fleet Engine Token & RBAC Architecture
1. **Issuance:** Client authenticates with the Application Backend and receives:
   - Consumer User: User Token (`token_type: "user"`, `sub: user_id`, `iat`, `exp`).
   - Org Member / Driver: Org Token (`token_type: "org"`, `sub: user_id`, `org_id`, `role`, optional `driver_id` / `vehicle_id`, `iat`, `exp`).
   - Customer Tracker: Ephemeral Trip Token (`token_type: "trip"`, `trip_id`, `scope: "read_only"`, `iat`, `exp`).
2. **Stateless Verification:** Fleet Engine verifies the token signature using the Application Backend's public key (RS256 / EdDSA) or JWKS. No round trips to the Application Backend.
3. **RBAC & Isolation Enforcement:** Enforced through declarative FastAPI dependencies:
   - `RequireRole("Admin", "Dispatcher")`: Gates fleet management and task assignment endpoints.
   - `RequireDriverOwnership()`: Ensures telemetry uploads (`POST /v1/telemetry`) and task transitions match the driver's own identity.
   - `RequireTenantIsolation()`: Automatically injects `org_id` into repository queries to guarantee tenant boundary separation.

| ID | Requirement |
|---|---|
| AUTH-F1 | Fleet Engine performs zero round trips to the Application Backend per request. |
| AUTH-F2 | Token TTL is short (15 minutes); refresh is handled against the Application Backend. |
| AUTH-F3 | Every org query is strictly partitioned by `org_id` extracted from the validated token. |
| AUTH-F4 | Role Matrix:
  - `Admin`: Full organization operations (tasks, drivers, vehicles, webhooks, geofences).
  - `Dispatcher`: Operational tracking, task assignments, live map monitoring.
  - `Driver`: Telemetry ingestion for own vehicle, own task status updates (`en_route`, `arrived`, `completed`). Cannot inspect other drivers' telemetry.
  - `Trip Viewer`: Read-only access to single trip live positions and route ETA via ephemeral trip token. |
| AUTH-F5 | Machine callers (enterprise backends calling `POST /v1/tasks`, `/v1/drivers`) use org-scoped API keys (`jod_live_...`); Fleet Engine resolves `org_id` from the key. |
| AUTH-F6 | End-customer `<TripTracker />` uses an ephemeral trip token scoped to a single `trip_id`, read-only. |
| AUTH-F7 | Outbound webhooks are signed using HMAC-SHA256 (`X-JOD-Signature: t={timestamp},v1={hex_signature}`) with per-tenant secret and a 5-minute replay tolerance window. |

---

## 6. Security & Infrastructure Specifications
- **TLS Everywhere:** TLS 1.3 enforced; keys and tokens are never logged in plaintext.
- **Key Rotation:** Zero-downtime key rotation: Redis key replica supports multiple active key hashes per tenant concurrently, with optional expiry timestamps for graceful deprecation.
- **Fleet Console Web Storage:** Browser-based Fleet Console holds the short-lived scoped token in memory (never localStorage). REST requests pass standard `Authorization: Bearer` and `X-API-Key`. WebSocket connections authenticate via a short-lived ticket/token query parameter or connection-init payload frame.
- **Emergency SOS Bypass:** Dedicated endpoint `POST /v1/fleet/sos` requires a valid Driver/Org token, immediately emits audit alerts and priority fan-outs, and explicitly bypasses sliding-window rate limits.

---

## 7. Architectural Decisions (Resolved Questions)
| Question | Resolved Decision |
|---|---|
| **Q1: Trip-token issuer** | **Application Backend**. GIS and Fleet Engine remain completely stateless token verifiers; all JWTs are minted by the identity authority. |
| **Q2: Fleet Console web token storage** | **In-memory SPA storage**. Short-lived (15 min) token held in memory; REST uses `Authorization: Bearer` header; WebSocket uses short-lived ticket/token query parameter during handshake. |
| **Q3: Free-tier abuse control** | **Two-tier rate limiter**. Aggregate key RPM quota + per-client IP sub-limiter (e.g. 120 RPM per IP per key) + Origin / Bundle-ID restriction matching. |
| **Q4: Key lifecycle event bus** | **Redis Streams** (`events:api_keys`) with consumer groups (`gis-key-replicator`), sequence versioning, and cache invalidation. |
