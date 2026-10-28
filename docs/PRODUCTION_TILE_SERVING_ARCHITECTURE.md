# Production & Staging Tile Serving Architecture

> **Guide for Architects, DevOps, and Backend Engineers**
> Evaluates tile-serving strategies and details the enterprise-grade delivery pipeline for JOD562 GIS Satellite & Map Tiles.

---

## 1. Executive Summary: The Architectural Verdict

### Question:
*In Production / Staging, should we download the 27.5 GB `.mbtiles` archive to the server, or should clients fetch directly from a Silo/S3 bucket URL? What is the enterprise best practice?*

### The Verdict:
| Strategy | Verdict | Rationale |
| :--- | :---: | :--- |
| **Direct Bucket URL for MBTiles** | ❌ **Technically Infeasible** | S3 / Silo object storage stores the 27.5 GB `.mbtiles` file as an opaque binary blob. Standard S3 **cannot execute SQLite SQL queries** over HTTP. A client requesting tile `4/11/7.jpg` would have to download the full 27.5 GB file. |
| **Unpack 10+ Million JPEGs to Public S3** | ⚠️ **Not Recommended** | Uploading 10+ million static files creates extreme S3 PUT costs, slow deployments, and **completely bypasses your API security**: no API keys, no rate limits, no usage billing, and no dynamic "JOD562 EVALUATION ONLY" watermark for unauthenticated users. |
| **Enterprise Best Practice (Local NVMe + Redis + Edge CDN + Silo Backup)** | ✅ **Recommended Standard** | **Silo (`jod562-gis-private`)** serves as the central golden repository. The server downloads the file **once** on boot. SQLite reads local tiles in **<0.5ms**. Cloudflare/Edge CDN caches tiles for 7 days so 98%+ of client traffic never touches the Python backend. |

---

## 2. 4-Tier Enterprise Caching & Delivery Pipeline

```mermaid
flowchart TD
    Client(["Mobile Apps / Web Clients (MapLibre / Mapbox)"])

    subgraph Tier1["Tier 1: Edge CDN (Cloudflare / CloudFront)"]
        CDN["Edge Cache Server<br/>TTL: 7 Days (Cache-Control: public, max-age=604800)"]
    end

    subgraph Tier2["Tier 2: API Gateway & Application Layer (FastAPI)"]
        Auth["1. Auth & Rate Limiter<br/>Verify API Key / User JWT"]
        Watermark["2. Watermark Processor<br/>Applies 'JOD562 EVALUATION ONLY'<br/>if unauthenticated"]
        Redis[("3. Redis In-Memory Cache<br/>Hot Tiles Cache (TTL: 7 Days)")]
    end

    subgraph Tier3["Tier 3: Local NVMe Storage (Application Host)"]
        MBTiles[("sentinel2_india.mbtiles (27.5 GB)<br/>SQLite PRAGMA query_only = ON<br/>Read Latency: < 0.5 ms")]
    end

    subgraph Tier4["Tier 4: Silo S3-Compatible Object Storage"]
        SiloArchive[("Silo Private Bucket (jod562-gis-private)<br/>s3://jod562-gis-private/tiles/sentinel2_india.mbtiles<br/>Golden Archive / Auto-Provisioning Source")]
    end

    Client -->|1. GET /v1/tiles/satellite/{z}/{x}/{y}.jpg| CDN
    CDN -->|Cache Hit (98% of requests)| Client
    CDN -->|Cache Miss (2% of requests)| Auth
    Auth --> Watermark
    Watermark -->|Check Cache| Redis
    Redis -->|Cache Hit| CDN
    Redis -->|Cache Miss| MBTiles
    MBTiles -->|Query tile_data| Redis

    %% Bootstrap Flow
    SiloArchive -.->|One-time Server Boot / Auto-Restore| MBTiles
```

---

## 3. Why This Architecture Outperforms Direct Bucket URLs

### 1. Sub-Millisecond Latency
- Reading tile bytes from local NVMe/SSD via `PRAGMA query_only=ON` in SQLite takes **0.3ms to 0.8ms**.
- An external HTTP round-trip to an S3 bucket takes **30ms to 80ms** per tile. When a map view loads 20–30 tiles simultaneously, local SSD prevents network congestion.

### 2. Zero Per-Tile Cloud Storage Bandwidth / Request Fees
- In S3/object stores, every GET request costs money (`$0.0004 per 1,000 requests`).
- A single active map user panning across India can easily request 5,000 tiles. Reading from local disk and Edge CDN reduces Silo network costs to practically zero.

### 3. Enforces Business Logic & Monetization
- **API Key & Quota Tracking**: Metered API usage is incremented in Redis and synced to the App Team billing endpoint.
- **Dynamic Watermarking**: Free/unauthenticated users automatically receive a watermarked tile rendered in memory via PIL. Paid users receive pristine, unwatermarked satellite imagery.
- **Dual Formats**: Automatically transcodes to modern WebP if the client browser supports `image/webp` (reducing bandwidth by 35%).

---

## 4. Staging & Production Deployment Workflow

### Step 1: Upload Golden Archive to Silo (One-Time Ops Step)
From your local workstation or seeding machine where `sentinel2_india.mbtiles` is located:

```powershell
uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --upload
```

### Step 2: Automated Server Bootstrap (Docker / Systemd)
On your Staging / Production host (e.g. `103.89.46.172`), the entrypoint script automatically checks if the file exists on the host's persistent disk:

```bash
# Executed automatically via scripts/docker-entrypoint.sh on boot
if [ ! -f "data/tiles/sentinel2_india.mbtiles" ]; then
    echo "Restoring 27.5 GB MBTiles from Silo..."
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --download
fi
```

### Step 3: Persistent Volume Mount (Docker Compose)
If deploying via Docker on your dedicated server, ensure the `data/tiles` directory is mounted from the host SSD:

```yaml
services:
  gis-backend:
    image: jod562-gis-backend:latest
    entrypoint: ["bash", "/app/scripts/docker-entrypoint.sh"]
    command: ["uv", "run", "uvicorn", "jod562_gis_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
    volumes:
      # Persistent host SSD mount: prevents re-downloading on container restart
      - /var/lib/jod562/tiles:/app/data/tiles
      - /var/log/jod562:/app/logs
    env_file: .env
    ports:
      - "8000:8000"
```

---

## 5. Reverse Proxy / Edge CDN Configuration (Nginx & Cloudflare)

To achieve 10,000+ requests/sec with minimal server load, place Nginx or Cloudflare in front of the backend.

### Cloudflare Page Rule / Cache Rule:
- **URL Pattern**: `api.easycater.co.in/v1/tiles/*`
- **Cache Level**: Cache Everything
- **Edge Cache TTL**: 7 days
- **Browser Cache TTL**: 7 days

### Nginx Reverse Proxy Cache Snippet:
```nginx
proxy_cache_path /var/cache/nginx/gis_tiles levels=1:2 keys_zone=tiles_cache:50m max_size=5g inactive=7d use_temp_path=off;

location /v1/tiles/ {
    proxy_pass http://127.0.0.1:8000;

    proxy_cache tiles_cache;
    proxy_cache_valid 200 7d;
    proxy_cache_valid 204 404 1m;
    proxy_cache_use_stale error timeout updating http_500 http_502 http_503;

    # Forward client auth header for rate-limiting & watermarking
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

    add_header X-Cache-Status $upstream_cache_status;
}
```

---

## 6. Summary Checklist

- [x] Silo credentials (`SILO_ENDPOINT`, `SILO_PRIVATE_BUCKET`, `SILO_PUBLIC_BUCKET`) configured in `.env`.
- [x] Multi-part chunked synchronization script tested and ready (`silo_tiles_sync.py`).
- [x] Dedicated entrypoint script created (`scripts/docker-entrypoint.sh`).
- [x] Live server verified: `GET /v1/tiles/satellite/{z}/{x}/{y}.jpg` returns 200 OK with watermarking and 7-day Cache-Control.
