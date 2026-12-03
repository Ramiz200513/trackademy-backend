from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-change-me-in-production-0000"


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_name: str = "Trackademy API"
    # Local time of the learning centers: "today" on dashboards is the local day, not the UTC one.
    app_timezone: str = "Asia/Almaty"

    database_url: str = "postgresql+asyncpg://trackademy:trackademy@localhost:5432/trackademy"
    # Empty value switches cache and rate limiting to an in-memory backend.
    redis_url: str | None = None

    # HS256 needs at least 256 bits of key material (RFC 7518, section 3.2).
    jwt_secret: str = Field(default=DEV_JWT_SECRET, min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 30

    # "local" keeps files on disk (STORAGE_DIR), "s3" uses S3 or MinIO.
    storage_backend: Literal["local", "s3"] = "local"
    storage_dir: Path = Path("./storage")
    max_upload_mb: int = 20
    s3_endpoint_url: str | None = None  # e.g. http://minio:9000 inside docker-compose
    # Address the phone can reach; presigned URLs are signed for this host.
    s3_public_endpoint_url: str | None = None
    s3_bucket: str = "trackademy"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"
    presigned_url_ttl_seconds: int = 300

    # Gamification
    coins_for_on_time_submission: int = 10

    cors_origins: list[str] = []

    # Brute-force protection for /api/Auth/login: attempts per window per login+IP.
    login_rate_limit: int = 10
    login_rate_window_seconds: int = 60
    # Registration by activation key / invite code: attempts per IP, protects codes from brute force.
    registration_rate_limit: int = 10
    registration_rate_window_seconds: int = 600

    @model_validator(mode="after")
    def _no_dev_secret_in_production(self) -> "Settings":
        if self.is_production and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError("JWT_SECRET must be set in production")
        return self

    def local_now(self) -> datetime:
        return datetime.now(ZoneInfo(self.app_timezone))

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
