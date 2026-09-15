from functools import lru_cache

from pydantic import Field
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
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = Field(default="")
    REDIS_URL: str = Field(default="")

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
