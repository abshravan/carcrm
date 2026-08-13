"""Frontend configuration.

Kept separate from the backend settings: the UI is a distinct process that only
needs to know where the API lives and how to serve itself.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class FrontendSettings(BaseSettings):
    """Configuration for the NiceGUI process, read from ``CARCRM_UI_*`` vars."""

    model_config = SettingsConfigDict(
        env_prefix="CARCRM_UI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    title: str = "Workshop Manager"
    host: str = "0.0.0.0"  # noqa: S104 - bind-all is intended inside a container
    port: int = 8080
    api_base_url: str = "http://localhost:8000/api/v1"
    request_timeout_seconds: float = 5.0
    reload: bool = False


@lru_cache
def get_frontend_settings() -> FrontendSettings:
    """Return the cached frontend settings singleton."""
    return FrontendSettings()
