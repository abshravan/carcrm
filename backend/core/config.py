"""Application configuration.

Settings are loaded from environment variables (and an optional local ``.env``
file). Nothing is hardcoded: every deployment-specific value has an environment
variable, and secrets never carry a usable default.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "staging", "production"]


class Settings(BaseSettings):
    """Runtime configuration for the backend.

    Attributes are populated from environment variables using the ``CARCRM_``
    prefix, e.g. ``CARCRM_DATABASE_URL``.
    """

    model_config = SettingsConfigDict(
        env_prefix="CARCRM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Application -----------------------------------------------------
    app_name: str = "Car Body Workshop Management System"
    environment: Environment = "local"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    # --- Server ----------------------------------------------------------
    host: str = "0.0.0.0"  # noqa: S104 - bind-all is intended inside a container
    port: int = 8000

    # --- Database --------------------------------------------------------
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://carcrm:carcrm@localhost:5432/carcrm"),
        description="Async SQLAlchemy DSN. Must use the asyncpg driver.",
    )
    database_echo: bool = False
    database_pool_size: int = 5
    database_max_overflow: int = 10

    # --- Authentication --------------------------------------------------
    jwt_secret_key: SecretStr = Field(
        description=(
            "Signing key for JWTs. Required — there is deliberately no default, "
            "so a deployment cannot accidentally ship a known key."
        ),
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(
        default=30,
        ge=1,
        description="Short by design: revocation of access tokens is by expiry alone.",
    )
    refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        description="Refresh tokens are revocable server-side, so they may live longer.",
    )

    # --- Locale ----------------------------------------------------------
    default_region: str = Field(
        default="GB",
        min_length=2,
        max_length=2,
        description=(
            "ISO 3166-1 alpha-2 code for the workshop's country. Decides how "
            "phone numbers typed without an international prefix are read, and "
            "how registration plates are spaced for display. A wrong value "
            "silently creates duplicate customers — check it before first use."
        ),
    )

    # --- Observability ---------------------------------------------------
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"

    # --- CORS ------------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8080"])

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: PostgresDsn) -> PostgresDsn:
        """Fail fast when a sync driver is configured for the async engine."""
        if "+asyncpg" not in str(value):
            msg = "CARCRM_DATABASE_URL must use the 'postgresql+asyncpg://' scheme"
            raise ValueError(msg)
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def _reject_weak_secret(cls, value: SecretStr) -> SecretStr:
        """Reject secrets short enough to brute-force."""
        if len(value.get_secret_value()) < 32:
            msg = "CARCRM_JWT_SECRET_KEY must be at least 32 characters"
            raise ValueError(msg)
        return value

    @field_validator("default_region")
    @classmethod
    def _uppercase_region(cls, value: str) -> str:
        """Accept ``gb`` as well as ``GB``; libphonenumber requires uppercase."""
        return value.upper()

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        """Accept any casing for the log level but store it uppercased."""
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        level = value.upper()
        if level not in allowed:
            msg = f"CARCRM_LOG_LEVEL must be one of {sorted(allowed)}"
            raise ValueError(msg)
        return level

    @property
    def is_production(self) -> bool:
        """Return ``True`` when running in the production environment."""
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings singleton.

    Cached so that configuration is parsed once per process; tests clear the
    cache via ``get_settings.cache_clear()``.
    """
    return Settings()
