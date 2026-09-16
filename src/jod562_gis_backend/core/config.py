import socket
from functools import lru_cache
from urllib.parse import urlparse, urlunparse

from pydantic import Field, field_validator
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
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = Field(default="")
    REDIS_URL: str = Field(default="")

    @field_validator("DATABASE_URL", "REDIS_URL", mode="after")
    @classmethod
    def resolve_lan_host(cls, v: str) -> str:
        return _resolve_host_fallback(v)

    # Auth & JWT Configuration
    AUTH_JWKS_URL: str | None = None
    AUTH_PUBLIC_KEY: str | None = None
    JWT_ALGORITHM: str = "RS256"
    JWT_AUDIENCE: str | None = None
    JWT_ISSUER: str | None = None

    # Rate Limiting (Requests Per Minute)
    RATE_LIMIT_CONSUMER_RPM: int = 60
    RATE_LIMIT_DRIVER_RPM: int = 120
    RATE_LIMIT_DEFAULT_RPM: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
