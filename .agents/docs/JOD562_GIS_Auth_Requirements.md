# JOD562 — GIS & Fleet Engine Authentication Requirements

**Version:** 1.0 (derived from Master Spec v3.0.0 §7, §5.8) | **Owner:** GIS Platform Team, with Application Backend team as identity provider

## 1. Model Summary
| Service | Who authenticates | Mechanism |
|---|---|---|
| Application Backend | Users (consumer, driver, dispatcher, admin) | Phone OTP, email/password, Apple/Google. **Sole system of record for identity.** |
| GIS Platform Services | Applications / customers | Static API key `jod_live_...`. No user identity. |
| Fleet Engine | Users acting in an org | Session token → short-lived **Fleet Scoped Token** (`org_id`, role) |

GIS and Fleet Engine implement **no login screens and no credential stores**.

## 2. GIS API-Key Requirements
| ID | Requirement |
|---|---|
| AUTH-G1 | Every request to GIS carries an API key (`jod_live_...`). Missing/invalid → `401`. |
| AUTH-G2 | Keys are restricted by allowed web origins, iOS/Android bundle IDs, and quota tier. Violations → `403`. |
| AUTH-G3 | GIS never receives or evaluates user tokens. |
| AUTH-G4 | Validation is **cache-first**: Redis, backed by a local replica. **No synchronous call** to the Application Backend at request time. |
| AUTH-G5 | Only key **hashes** are stored in GIS (never plaintext keys). |
| AUTH-G6 | Per-key rate limits and monthly quotas enforced at the GIS edge; exceed → `429` with retry info. |
| AUTH-G7 | Usage counters (by API family) emitted for metering; billing itself lives in the Application Backend. |
| AUTH-G8 | Restricted endpoints (cache inspection, tile purge, admin diagnostics) require **internal operator credentials**, separate from customer keys. |
| AUTH-G9 | Org-scoped resources (geofences, style templates) are resolved from key → `gis_tenant_id` and protected by DB **row-level security**. |

## 3. Key Lifecycle Replication (Application Backend → GIS)
1. **Source of truth:** Application Backend issues keys and stores ownership, org, and quota tier.
2. **Publish:** on create / update-quota / revoke it publishes a key lifecycle event.
3. **Ingest:** GIS consumes the event and updates its local replica (key hash, allowed origins/bundle IDs, quota tier, `gis_tenant_id`).
4. **Invalidate:** revocation purges the Redis entry immediately.

| ID | Requirement |
|---|---|
| AUTH-R1 | Events are idempotent and ordered per key (use version/sequence number). |
| AUTH-R2 | Revocation takes effect with no propagation delay beyond the cache purge. |
| AUTH-R3 | If the event bus is down, GIS keeps serving from replica; **[Proposed]** a periodic reconciliation job repairs drift. |
| AUTH-R4 | Replica holds no user PII. |

## 4. Fleet Engine Token Exchange
1. Client authenticates with the Application Backend and receives a session token.
2. Client presents it to Fleet Engine; Fleet Engine validates it and issues a short-lived **Fleet Scoped Token** (`org_id`, role: `Admin` / `Dispatcher` / `Driver`).
3. All later dispatch, tracking, and trip calls are authorised **locally** on the scoped token.
4. Logout at the Application Backend lets the short-lived token expire naturally.

| ID | Requirement |
|---|---|
| AUTH-F1 | Fleet Engine performs no round trip to the Application Backend per request. |
| AUTH-F2 | Scoped token TTL is short. **[Proposed]** 15 min, refreshable via new exchange. |
| AUTH-F3 | Token carries `org_id` and role; every query is filtered by `org_id` (tenant isolation). |
| AUTH-F4 | Role matrix **[Proposed]**: Admin (all org ops), Dispatcher (tasks/trips/vehicle view), Driver (own telemetry + own task progress only). |
| AUTH-F5 | Machine callers (enterprise backends calling `POST /v1/tasks`, `/v1/drivers`) use org-scoped API keys; Fleet Engine resolves org from the key. |
| AUTH-F6 | End-customer `<TripTracker />` uses an **ephemeral trip token** scoped to a single trip, read-only. |
| AUTH-F7 | Outbound webhooks are signed **[Proposed]** (HMAC header + timestamp, replay window). |

## 5. Security Requirements
- TLS everywhere; keys and tokens never logged in plaintext.
- Keys shown once at creation (Application Backend); rotation supported without downtime (two active keys during rotation) **[Proposed]**.
- Telemetry and fleet data strictly isolated per org tenant.
- Emergency SOS (priority POST) uses the same token auth but bypasses standard rate limits **[Proposed]**.

## 6. Open Questions
- **Q1** Trip-token issuer: Application Backend or Fleet Engine?
- **Q2** How does a browser-based Fleet Console (web) hold the scoped token securely (cookie vs memory)?
- **Q3** Free-tier abuse control when keys are the only identity (per-origin limits?).
- **Q4** Event bus technology for key lifecycle events (Redis Streams, Kafka, SNS/SQS).
