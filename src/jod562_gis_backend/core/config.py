from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    PROJECT_NAME: str = "JOD562 GIS Platform"
    ENVIRONMENT: str = Field(default="local")
    LOG_LEVEL: str = "INFO"
    API_V1_PREFIX: str = "/v1"

    DATABASE_URL: str = Field(default="")
    DATABASE_READ_URL: str | None = None
    REDIS_URL: str = Field(default="")
    REDIS_MAX_CONNECTIONS: int = 200

    # Auth & JWT Configuration
    AUTH_JWKS_URL: str | None = None
    AUTH_JWKS_CACHE_TTL_SECONDS: int = 86400
    AUTH_JWKS_MAX_CACHED_KEYS: int = 32
    AUTH_PUBLIC_KEY: str | None = None
    AUTH_PUBLIC_KEYS: dict[str, str] = Field(default_factory=dict)
    INTERNAL_SERVICE_SECRET: str = "jod_internal_secret_change_in_prod"
    JWT_ALGORITHM: str = "RS256"
    JWT_AUDIENCE: str | None = None
    JWT_ISSUER: str | None = None
    JWT_LEEWAY_SECONDS: int = 0
    PLATFORM_API_KEYS: list[str] = Field(
        default=["jod_test_key_1", "jod_live_test_key_12345"]
    )

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in ("production", "prod")

    @property
    def is_staging(self) -> bool:
        return self.ENVIRONMENT.lower() in ("staging", "stg")

    @property
    def is_local(self) -> bool:
        return self.ENVIRONMENT.lower() in ("local", "dev", "development")

    @field_validator("PLATFORM_API_KEYS", mode="before")
    @classmethod
    def parse_platform_api_keys(cls, v: object) -> list[str]:
        if isinstance(v, str):
            v_str = v.strip()
            if not v_str:
                return []
            if v_str.startswith("[") and v_str.endswith("]"):
                import json

                try:
                    parsed = json.loads(v_str)
                    return [str(k).strip() for k in parsed if str(k).strip()]
                except ValueError, TypeError:
                    pass
            return [k.strip() for k in v_str.split(",") if k.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(k).strip() for k in v if str(k).strip()]
        return []

    @field_validator("AUTH_PUBLIC_KEYS", mode="before")
    @classmethod
    def parse_auth_public_keys(cls, v: object) -> dict[str, str]:
        if isinstance(v, str) and v.strip():
            import json

            try:
                v = json.loads(v)
            except ValueError, TypeError:
                return {}
        if isinstance(v, dict):
            return {str(k): str(val).replace("\\n", "\n") for k, val in v.items()}
        return {}

    # CORS Configuration
    CORS_ORIGINS: list[str] | str = Field(default=["*"])

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: object) -> list[str]:
        if isinstance(v, str):
            v_str = v.strip()
            if v_str.startswith("[") and v_str.endswith("]"):
                import json

                try:
                    parsed = json.loads(v_str)
                    if isinstance(parsed, list):
                        return [
                            str(item).strip() for item in parsed if str(item).strip()
                        ]
                except ValueError, TypeError:
                    v_str = v_str.strip("[]")
            return [origin.strip() for origin in v_str.split(",") if origin.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(item).strip() for item in v if str(item).strip()]
        return ["*"]

    # Database Connection Pooling (Primary / Read-Write)
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800

    # Read-Replica Connection Pooling (Dedicated Read Queries)
    DB_READ_POOL_SIZE: int = 20
    DB_READ_MAX_OVERFLOW: int = 40
    DB_READ_POOL_TIMEOUT: int = 30
    DB_READ_POOL_RECYCLE: int = 1800

    # Logging Configuration
    LOG_FORMAT: str | None = None
    FILE_LOGGING_ENABLED: bool = True
    LOG_DIR: str = "logs"
    LOG_RETENTION_DAYS: int = 30
    LOG_MAX_BYTES: int = 52428800  # 50 MB
    LOG_BACKUP_COUNT: int = 5

    @model_validator(mode="after")
    def set_default_log_format(self) -> Settings:
        if not self.LOG_FORMAT:
            self.LOG_FORMAT = (
                "text"
                if self.ENVIRONMENT in ("local", "development", "test")
                else "json"
            )
        return self

    # POI Table Source Mode ("pois_buildings", "points_of_interest", "both")
    POI_TABLE_SOURCE: str = "both"

    # Rate Limiting (Requests Per Minute)
    RATE_LIMIT_CONSUMER_RPM: int = 60
    RATE_LIMIT_DRIVER_RPM: int = 120
    RATE_LIMIT_ORG_RPM: int = 600
    RATE_LIMIT_DEFAULT_RPM: int = 60

    # Telemetry Streaming Buffer (Decoupled High-Throughput Ingestion)
    TELEMETRY_STREAM_ENABLED: bool = True

    # Martin Server Configuration
    MARTIN_URL: str | None = "http://gisserver:3001"
    MARTIN_TIMEOUT_SECONDS: float = 3.0
    MARTIN_CIRCUIT_BREAKER_FAILURES: int = 3
    MARTIN_CIRCUIT_BREAKER_COOLDOWN_SECONDS: float = 15.0
    MARTIN_MAX_CONCURRENT_REQUESTS: int = 20
    MAP_TILE_CACHE_TTL_SECONDS: int
    MAP_STYLE_CACHE_TTL_SECONDS: int = 86400  # 24 hours; styles change rarely, invalidated explicitly on write = 86400  # 1 day

    # Self-Hosted Sentinel-2 Satellite Tile Configuration
    SENTINEL2_MBTILES_PATH: str | None = "data/tiles/sentinel2_india.mbtiles"
    SENTINEL2_MAX_ZOOM: int = 14
    SENTINEL2_WATERMARK_TEXT: str = "JOD562 EVALUATION ONLY"
    SENTINEL2_CACHE_TTL_SECONDS: int = 604800  # 7 days

    # Self-Hosted Terrain-RGB Elevation Tile Configuration
    TERRAIN_MBTILES_PATH: str | None = "data/tiles/terrain_india.mbtiles"
    TERRAIN_MAX_ZOOM: int = 14
    TERRAIN_CACHE_TTL_SECONDS: int = 604800  # 7 days
    VALHALLA_CIRCUIT_BREAKER_FAILURES: int = 3
    VALHALLA_CIRCUIT_BREAKER_COOLDOWN_SECONDS: float = 15.0
    ELEVATION_SAMPLE_DEFAULT_INTERVAL_METERS: float = 100.0

    # Routing Engine Configurations
    VALHALLA_URL: str | None = "http://localhost:8012"
    VALHALLA_TIMEOUT_SECONDS: float = 10.0
    OSRM_URL: str | None = "http://localhost:5005"
    OSRM_TIMEOUT_SECONDS: float = 5.0
    ROUTING_CACHE_TTL_SECONDS: int = 300  # 5 minutes
    # Valhalla bus costing reuses car speeds, so bus times are scaled by this factor
    ROUTING_BUS_DURATION_FACTOR: float = 1.15
    MATRIX_CACHE_TTL_SECONDS: int = 600  # 10 minutes
    PLACES_SEARCH_CACHE_TTL_SECONDS: int = 3600  # 1 hour
    PLACES_DETAILS_CACHE_TTL_SECONDS: int = 86400  # 24 hours
    VROOM_URL: str | None = None
    VROOM_TIMEOUT_SECONDS: float = 30.0

    # Search Export (feed for the application backend's Typesense index)
    SEARCH_EXPORT_DEFAULT_PAGE_SIZE: int = 1000
    SEARCH_EXPORT_MAX_PAGE_SIZE: int = 5000
    # Each export page must finish within this time, so a bad query can never hog the DB
    SEARCH_EXPORT_STATEMENT_TIMEOUT_MS: int = 30000
    # Refreshing the derived road / bus stop views (nightly) may take longer
    SEARCH_VIEW_REFRESH_TIMEOUT_MS: int = 900000
    # How far (in degrees, ~3 km) to look for the nearest area name of a place
    SEARCH_EXPORT_LOCALITY_RADIUS_DEG: float = 0.03

    # Usage Tracking & Billing Sync
    APP_TEAM_WEBHOOK_ENDPOINT: str | None = None
    APP_TEAM_HMAC_SECRET: str = ""
    DEFAULT_ORGANIZATION_ID: int = 1
    USAGE_BATCH_INTERVAL_SECONDS: int = 30
    USAGE_BATCH_RETRY_DELAYS: list[int] = Field(default_factory=lambda: [5, 15, 45])
    USAGE_RECONCILIATION_CRON: str = "0 2 * * *"
    USAGE_REDIS_KEY_PREFIX: str = "usage"
    USAGE_DLQ_KEY: str = "usage:dlq"
    USAGE_EVENTS_BUFFER_KEY: str = "usage:pending_events"
    USAGE_EVENT_MAX_BATCH_SIZE: int = 500

    # Redis Stream Key Replication Worker
    KEY_REPLICATION_STREAM_ENABLED: bool = True
    KEY_REPLICATION_STREAM_NAME: str = "events:api_keys"
    KEY_REPLICATION_CONSUMER_GROUP: str = "gis-key-replicator"
    KEY_REPLICATION_CONSUMER_NAME: str = "gis-worker-1"
    KEY_REPLICATION_BATCH_SIZE: int = 50
    KEY_REPLICATION_BLOCK_MS: int = 2000

    # Remote STG / PROD Database & SSH Tunnel Configuration
    STG_POSTGRES_HOST: str = "127.0.0.1"
    STG_POSTGRES_PORT: int = 15432
    STG_POSTGRES_DB: str = "jod562_stg"
    STG_POSTGRES_USER: str = "dev_alice"
    STG_POSTGRES_PASSWORD: str = ""
    STG_SSH_HOST: str = "103.89.46.172"
    STG_SSH_PORT: int = 22
    STG_SSH_USER: str = "alice"
    STG_SSH_KEY_PATH: str = ""

    # Silo (S3-Compatible) Object Storage Configuration
    STORAGE_PROVIDER: str = "silo"
    SILO_ENDPOINT: str | None = None
    SILO_ACCESS_KEY: str | None = None
    SILO_SECRET_KEY: str | None = None
    SILO_PUBLIC_BUCKET: str = "jod562-gis-public"
    SILO_PRIVATE_BUCKET: str = "jod562-gis-private"
    SILO_REGION: str = "us-east-1"
    SILO_PUBLIC_URL_PREFIX: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
