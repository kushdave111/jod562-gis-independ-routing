# App Backend Integration Guide: Dual-Token Authentication & Schema Lifecycle

This guide describes how the **Application Backend (Identity Authority)** integrates with the **GIS Platform Services Backend** for:
1. **Direct Client API Calls** (Web/Mobile calling GIS directly with zero backend proxying).
2. **Stateless Dual-Token Authentication** (`X-API-Key` + RS256 Bearer JWT).
3. **Internal Key Replication & Auto-Provisioned Multi-Tenant PostgreSQL Schemas**.

---

## Architecture Overview

```mermaid
sequenceDiagram
    autonumber
    participant AppBackend as App Backend (Identity Authority)
    participant GIS as GIS Backend (FastAPI)
    participant Redis as GIS Redis Cache
    actor Client as Mobile / Web Client

    Note over AppBackend,GIS: 1. Setup & Key Replication (Server-to-Server)
    AppBackend->>GIS: Public Key (PEM / kid) in env or config
    AppBackend->>GIS: POST /v1/internal/api-keys (X-Internal-Secret: ...)<br/>Replicates API key hash to DB & Redis<br/>Auto-provisions PostgreSQL tenant schema org_<org_id>
    GIS-->>AppBackend: 200 OK (synced & schema provisioned)

    Note over Client,AppBackend: 2. User Login & Token Minting
    Client->>AppBackend: User / Driver logs in (email/pass, OTP, etc.)
    AppBackend->>AppBackend: Signs short-lived RS256 JWT (15-30m TTL) with Private Key
    AppBackend-->>Client: Returns JWT + Org/App API Key

    Note over Client,GIS: 3. Direct API Calls to GIS (No Backend Proxy!)
    Client->>GIS: GET /v1/places/search or POST /v1/route<br/>Headers:<br/>X-API-Key: jod_live_...<br/>Authorization: Bearer <jwt>
    GIS->>Redis: Verifies API key from Redis
    GIS->>GIS: Verifies RS256 JWT signature statelessly
    GIS->>GIS: For org tokens: verifies token.org_id == api_key.org_id
    GIS-->>Client: 200 OK (Response with X-RateLimit-* headers)
```

---

## 1. What GIS Needs From the App Team

You can integrate using either **Option A (Recommended: Enterprise JWKS URL)** or **Option B (Static RSA PEM Key)**:

### Option A: Enterprise JWKS URL (Recommended for Production & Compliance)
The App Team exposes a standard public JWKS JSON endpoint (e.g. `https://api.yourcompany.com/.well-known/jwks.json`).
- **Zero Manual Key Sharing:** You do **not** need to email, copy, or manage `.pem` files across repositories.
- **Automated Key Rotation:** When your security policy rotates signing keys, GIS automatically fetches and caches the new public key on the first request with the new `kid`. No server restarts or `.env` updates required.
- **What GIS needs:**
  1. `AUTH_JWKS_URL`: e.g. `https://api.yourcompany.com/.well-known/jwks.json`
  2. `INTERNAL_SERVICE_SECRET`: A shared 64-character random secret for internal server-to-server sync.

### Option B: Static RSA 2048 Public Key (Legacy / Standalone)
If you prefer not to host a JWKS endpoint:
- **What GIS needs:**
  1. `AUTH_PUBLIC_KEY`: RSA 2048 Public Key in PEM format (`-----BEGIN PUBLIC KEY-----...`).
  2. `kid`: Optional Key ID (e.g., `jod-auth-v1`).
  3. `INTERNAL_SERVICE_SECRET`: A shared 64-character random secret for internal server-to-server sync.

> [!CAUTION]
> **Keep your RSA Private Key secure on your backend.** Never share your private key with the GIS team, clients, or third parties.

---

## 2. Setting Up Your Keys

### For Option A: Exposing `/.well-known/jwks.json` (Node.js / Express Example)
```typescript
import express from 'express';
import { exportJWK, generateKeyPair } from 'jose';

const app = express();

// Example: serving JWKS endpoint
app.get('/.well-known/jwks.json', async (req, res) => {
  // Convert your RSA Public Key into standard JWK format
  // (Using standard libraries like 'jose' or 'node-jose')
  const jwk = await exportJWK(publicKey);
  jwk.kid = 'jod-auth-v1';
  jwk.use = 'sig';
  jwk.alg = 'RS256';

  res.json({
    keys: [jwk]
  });
});
```

### For Option B: Generating RSA 2048 PEM Files via OpenSSL
```bash
# 1. Generate 2048-bit RSA Private Key (keep this secret on App Backend!)
openssl genpkey -algorithm RSA -out private_key.pem -pkeyopt rsa_keygen_bits:2048

# 2. Extract Public Key in PEM format (share this file with the GIS team)
openssl rsa -pubout -in private_key.pem -out public_key.pem
```

---

## 3. Server-to-Server Sync: API Key & Schema Replication

Whenever an organization is onboarded, an API key is generated, or a key is revoked in your system, notify the GIS backend.

- **URL:** `POST https://gis.yourdomain.com/v1/internal/api-keys`
- **Header:** `X-Internal-Secret: <your_shared_secret>`
- **Content-Type:** `application/json`

### Request Body
```json
{
  "key_hash": "a1b2c3d4e5f6...64_character_hex_sha256_hash_of_raw_key",
  "org_id": "org_delhi_logistics",
  "org_name": "Delhi Logistics Private Ltd",
  "tenant_id": "tenant_delhi_logistics",
  "monthly_quota": 100000,
  "is_revoked": false,
  "provision_schema": true
}
```

### What GIS Does Automatically
1. **Stores the Hash:** Saves the SHA-256 hash in GIS PostgreSQL `api_keys` table.
2. **Caches in Redis:** Caches active key context in Redis (`apikey:<key_hash>`) for sub-millisecond lookups.
3. **Proactive Multi-Tenant Schema Creation:** When `provision_schema: true`, GIS automatically runs:
   ```sql
   CREATE SCHEMA IF NOT EXISTS "org_delhi_logistics";
   ```
   and creates all 9 fleet isolation tables (`Driver`, `Vehicle`, `Task`, `Trip`, `TripWaypoint`, `TripBreadcrumb`, `AuditLog`, `Geofence`, `WebhookSubscription`).
4. **Immediate Revocation:** If `is_revoked: true`, GIS evicts the key from Redis instantly.

### Implementation Example (Node.js / TypeScript)
```typescript
import axios from 'axios';
import crypto from 'crypto';

interface SyncApiKeyParams {
  rawApiKey: string;
  orgId: string;
  orgName: string;
  monthlyQuota?: number;
  isRevoked?: boolean;
}

export async function syncApiKeyToGis({
  rawApiKey,
  orgId,
  orgName,
  monthlyQuota = 100000,
  isRevoked = false
}: SyncApiKeyParams) {
  // Compute SHA-256 hex hash of the raw API key
  const keyHash = crypto.createHash('sha256').update(rawApiKey).digest('hex');

  const response = await axios.post(
    'https://gis.yourdomain.com/v1/internal/api-keys',
    {
      key_hash: keyHash,
      org_id: orgId,
      org_name: orgName,
      tenant_id: `tenant_${orgId}`,
      monthly_quota: monthlyQuota,
      is_revoked: isRevoked,
      provision_schema: !isRevoked
    },
    {
      headers: {
        'X-Internal-Secret': process.env.GIS_INTERNAL_SECRET,
        'Content-Type': 'application/json'
      }
    }
  );

  return response.data;
}
```

### Implementation Example (Python)
```python
import hashlib
import httpx


async def sync_api_key_to_gis(
    raw_api_key: str,
    org_id: str,
    org_name: str,
    is_revoked: bool = False,
    monthly_quota: int = 100_000,
    internal_secret: str = "your_shared_secret",
    gis_base_url: str = "https://gis.yourdomain.com",
):
    key_hash = hashlib.sha256(raw_api_key.encode()).hexdigest()
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{gis_base_url}/v1/internal/api-keys",
            json={
                "key_hash": key_hash,
                "org_id": org_id,
                "org_name": org_name,
                "tenant_id": f"tenant_{org_id}",
                "monthly_quota": monthly_quota,
                "is_revoked": is_revoked,
                "provision_schema": not is_revoked,
            },
            headers={"X-Internal-Secret": internal_secret},
        )
        resp.raise_for_status()
        return resp.json()
```

---

## 4. Token Minting: When Users / Drivers Log In

When a user or driver logs in or refreshes their session on your backend, mint an RS256 JWT (15 to 30 minutes TTL) and send it to the client app along with their organization's API key.

### Token Header
```json
{
  "alg": "RS256",
  "typ": "JWT",
  "kid": "jod-auth-v1"
}
```

### Claims Specification

#### A. Consumer / Normal User (e.g. End customer ordering food, searching places, finding routes)
```json
{
  "token_type": "user",
  "user_id": "usr_consumer_123",
  "sub": "usr_consumer_123",
  "iat": 1727600000,
  "exp": 1727601800
}
```

#### B. Organization User (e.g. Driver, Dispatcher, Fleet Manager)
```json
{
  "token_type": "org",
  "user_id": "usr_driver_456",
  "sub": "usr_driver_456",
  "org_id": "org_delhi_logistics",
  "role": "Driver",
  "iat": 1727600000,
  "exp": 1727601800
}
```

> [!IMPORTANT]
> - **Cross-Check Enforcement:** For `token_type: "org"`, GIS strictly validates that `jwt.org_id == api_key.org_id`. If an attacker attempts to use a token from `org_beta` with an API key from `org_alpha`, GIS rejects the call with `403 Forbidden`.
> - **Expiry:** Tokens must have a short TTL (15–30 minutes). Once expired, client apps must request a fresh token from the App Backend refresh endpoint.

### Minting Code (Node.js with `jsonwebtoken`)
```typescript
import jwt from 'jsonwebtoken';
import fs from 'fs';

const PRIVATE_KEY = fs.readFileSync('private_key.pem', 'utf8');

// For Normal Consumers
export function mintGisUserToken(userId: string): string {
  return jwt.sign(
    {
      token_type: 'user',
      user_id: userId,
      sub: userId
    },
    PRIVATE_KEY,
    {
      algorithm: 'RS256',
      expiresIn: '30m',
      keyid: 'jod-auth-v1'
    }
  );
}

// For Organization Drivers / Staff
export function mintGisOrgToken(userId: string, orgId: string, role: string): string {
  return jwt.sign(
    {
      token_type: 'org',
      user_id: userId,
      sub: userId,
      org_id: orgId,
      role: role
    },
    PRIVATE_KEY,
    {
      algorithm: 'RS256',
      expiresIn: '30m',
      keyid: 'jod-auth-v1'
    }
  );
}
```

---

## 5. Client Direct Requests to GIS Platform Services

Client apps (React Native, Flutter, iOS/Android, Web Frontend) make direct HTTPS requests to GIS Platform Services.

### Required Request Headers
```http
X-API-Key: jod_live_xxxxxxxxxxxxxxxxxxxx
Authorization: Bearer <minted_jwt_token>
```

### Example: Calculating Turn-by-Turn Navigation
```bash
curl -X POST "https://gis.yourdomain.com/v1/route" \
  -H "X-API-Key: jod_live_xxxxxxxxxxxxxxxxxxxx" \
  -H "Authorization: Bearer <jwt_token>" \
  -H "Content-Type: application/json" \
  -d '{
    "coordinates": [
      {"latitude": 28.6139, "longitude": 77.2090},
      {"latitude": 28.5355, "longitude": 77.3910}
    ],
    "profile": "car"
  }'
```

---

## 6. End-to-End Verification Check

You can immediately test your integration using the diagnostic health endpoint:

```bash
curl -X GET "https://gis.yourdomain.com/health/dual-auth" \
  -H "X-API-Key: <your_raw_api_key>" \
  -H "Authorization: Bearer <your_signed_jwt>"
```

### Successful Response (`200 OK`)
```json
{
  "status": "success",
  "data": {
    "status": "authenticated",
    "user_id": "usr_driver_456",
    "token_type": "org",
    "org_id": "org_delhi_logistics",
    "role": "Driver"
  }
}
```

### Response Rate-Limit Headers
Every response includes active rate limit metrics:
- `X-RateLimit-Limit`: Maximum requests permitted per minute.
- `X-RateLimit-Remaining`: Requests remaining in the current window.
- `X-RateLimit-Reset`: Unix timestamp when the quota resets.

---

## 7. Key Rotation Protocol (Zero Downtime)

When rotating RSA signing keys:
1. Generate new key pair with a new `kid` (e.g., `jod-auth-v2`).
2. Provide the new public key and `kid` to the GIS team.
3. The GIS team adds the new key to `AUTH_PUBLIC_KEYS`.
4. The App Backend begins minting tokens with `kid: "jod-auth-v2"`.
5. Existing tokens signed with `jod-auth-v1` continue to be accepted until their expiry.
