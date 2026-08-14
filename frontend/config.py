"""Frontend configuration.

Kept separate from the backend settings: the UI is a distinct process that only
needs to know where the API lives and how to serve itself.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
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
    storage_secret: SecretStr = Field(
        description=(
            "Signs NiceGUI's per-user session cookie, which holds the access "
            "token. Required — no default, for the same reason as the API's."
        ),
    )

    public_base_url: str = Field(
        default="http://localhost:8080",
        description=(
            "Where customers reach this UI from outside. Used to build tracking "
            "links, so it must be the address a customer's phone can open — not "
            "the internal one the kiosk uses. Wrong here means QR codes that "
            "work on the workshop wifi and nowhere else."
        ),
    )

    kiosk_token: SecretStr | None = Field(
        default=None,
        description=(
            "Device token for this terminal, from `backend.cli enrol-kiosk`. "
            "Set only on tablets that should run the customer kiosk; the "
            "/kiosk page explains itself rather than failing when it is absent."
        ),
    )

    @field_validator("public_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        """Normalise the base URL so joining never doubles a slash."""
        return value.rstrip("/")

    @field_validator("storage_secret")
    @classmethod
    def _reject_weak_secret(cls, value: SecretStr) -> SecretStr:
        """Reject secrets short enough to brute-force."""
        if len(value.get_secret_value()) < 32:
            msg = "CARCRM_UI_STORAGE_SECRET must be at least 32 characters"
            raise ValueError(msg)
        return value


@lru_cache
def get_frontend_settings() -> FrontendSettings:
    """Return the cached frontend settings singleton."""
    return FrontendSettings()
