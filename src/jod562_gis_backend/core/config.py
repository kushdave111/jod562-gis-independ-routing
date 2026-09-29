import socket
from functools import lru_cache
from urllib.parse import urlparse, urlunparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_host_fallback(url_str: str) -> str:
    if not url_str:
        return url_str
    try:
        parsed = urlparse(url_str)
        if (
            parsed.hostname
            and "." not in parsed.hostname
            and parsed.hostname != "localhost"
        ):
            mdns_host = f"{parsed.hostname}.local"
            try:
                socket.getaddrinfo(mdns_host, parsed.port or 80)
                netloc = parsed.netloc.replace(f"@{parsed.hostname}", f"@{mdns_host}")
                return urlunparse(parsed._replace(netloc=netloc))
            except socket.gaierror:
                return url_str
    except ValueError, socket.gaierror:
        return url_str
    return url_str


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
    REDIS_URL: str = Field(default="")

    @field_validator(
        "DATABASE_URL",
        "REDIS_URL",
        "MARTIN_URL",
        "VALHALLA_URL",
        "OSRM_URL",
        "VROOM_URL",
        mode="after",
    )
    @classmethod
    def resolve_lan_host(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _resolve_host_fallback(v)

    # Auth & JWT Configuration
    AUTH_JWKS_URL: str | None = None
    AUTH_PUBLIC_KEY: str | None = None
    JWT_ALGORITHM: str = "RS256"
    JWT_AUDIENCE: str | None = None
    JWT_ISSUER: str | None = None
    DEV_API_KEYS: list[str] = Field(
        default=["jod_test_key_1", "jod_live_test_key_12345"]
    )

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

    # Database Connection Pooling
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800

    # Logging Configuration
    LOG_FORMAT: str | None = None

    @model_validator(mode="after")
    def set_default_log_format(self) -> Settings:
        if not self.LOG_FORMAT:
            self.LOG_FORMAT = (
                "text"
                if self.ENVIRONMENT in ("local", "development", "test")
                else "json"
            )
        return self

    # Rate Limiting (Requests Per Minute)
    RATE_LIMIT_CONSUMER_RPM: int = 60
    RATE_LIMIT_DRIVER_RPM: int = 120
    RATE_LIMIT_DEFAULT_RPM: int = 60

    # Martin Server Configuration
    MARTIN_URL: str | None = "http://gisserver:3001"
    MARTIN_TIMEOUT_SECONDS: float = 10.0
    MAP_TILE_CACHE_TTL_SECONDS: int = 86400  # 1 day

    # Routing Engine Configurations
    VALHALLA_URL: str | None = "http://localhost:8012"
    VALHALLA_TIMEOUT_SECONDS: float = 10.0
    OSRM_URL: str | None = "http://localhost:5005"
    OSRM_TIMEOUT_SECONDS: float = 5.0
    ROUTING_CACHE_TTL_SECONDS: int = 300  # 5 minutes
    MATRIX_CACHE_TTL_SECONDS: int = 600  # 10 minutes
    VROOM_URL: str | None = None
    VROOM_TIMEOUT_SECONDS: float = 30.0


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
