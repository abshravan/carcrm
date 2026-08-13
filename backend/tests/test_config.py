"""Unit tests for configuration loading and validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.core.config import Settings, get_settings


def test_defaults_are_safe_for_local_development() -> None:
    settings = Settings()
    assert settings.environment == "local"
    assert settings.debug is False
    assert settings.is_production is False
    assert settings.api_v1_prefix == "/api/v1"


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARCRM_ENVIRONMENT", "production")
    monkeypatch.setenv("CARCRM_PORT", "9001")
    settings = Settings(_env_file=None)
    assert settings.environment == "production"
    assert settings.port == 9001
    assert settings.is_production is True


def test_sync_database_driver_is_rejected() -> None:
    with pytest.raises(ValidationError, match="asyncpg"):
        Settings(database_url="postgresql://user:pw@localhost:5432/db")


def test_log_level_is_normalised_to_uppercase() -> None:
    assert Settings(log_level="debug").log_level == "DEBUG"


def test_unknown_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="chatty")


def test_unknown_environment_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="wherever")


def test_get_settings_is_cached() -> None:
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()
