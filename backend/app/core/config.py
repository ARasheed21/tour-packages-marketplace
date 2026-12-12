import os
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    database_url: str
    jwt_secret: SecretStr
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30
    cors_origins: list[str] = ["http://localhost:5173"]
    refresh_cookie_secure: bool = True
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    log_level: str = "INFO"
    # Needed to read /metrics anywhere but on a developer's machine.
    metrics_token: SecretStr | None = None
    # How often unanswered booking requests are looked for and closed. 0 turns it off.
    booking_expiry_interval_seconds: int = 300
    # Uploaded images, stored on local disk and served at /media.
    media_root: str = "uploads"
    media_base_url: str = "http://localhost:8000/media"

    @field_validator("jwt_secret")
    @classmethod
    def _secret_long_enough(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return v


@lru_cache
def get_settings() -> Settings:
    # Tests must not pick up a developer's local .env file.
    env_file = None if os.environ.get("ENVIRONMENT") == "test" else ".env"
    return Settings(_env_file=env_file)
