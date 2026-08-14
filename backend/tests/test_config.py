"""Unit tests for configuration loading and validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.core.config import Settings, get_settings

# Every Settings() here passes a secret explicitly: the field is required by
# design, and tests must not depend on the ambient environment supplying it.
VALID_SECRET = "a-test-signing-key-long-enough-to-pass"


def _settings(**overrides: object) -> Settings:
    """Build settings with a valid secret plus any overrides.

    ``_env_file=None`` because these tests assert what the *defaults* are, and
    Settings otherwise reads whatever ``.env`` happens to be sitting in the
    working directory. Without it the suite passed on a clean checkout and
    failed the moment anyone ran ``scripts/setup.sh`` — which writes a ``.env``
    with ``CARCRM_DEBUG=true`` — so the first thing a new contributor did after
    following the README broke a test that had nothing to do with them.
    """
    return Settings(jwt_secret_key=VALID_SECRET, _env_file=None, **overrides)  # type: ignore[arg-type]


def test_defaults_are_safe_for_local_development() -> None:
    settings = _settings()
    assert settings.environment == "local"
    assert settings.debug is False
    assert settings.is_production is False
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.access_token_expire_minutes == 30
    assert settings.refresh_token_expire_days == 7


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARCRM_ENVIRONMENT", "production")
    monkeypatch.setenv("CARCRM_PORT", "9001")
    monkeypatch.setenv("CARCRM_JWT_SECRET_KEY", VALID_SECRET)

    settings = Settings(_env_file=None)

    assert settings.environment == "production"
    assert settings.port == 9001
    assert settings.is_production is True


def test_sync_database_driver_is_rejected() -> None:
    with pytest.raises(ValidationError, match="asyncpg"):
        _settings(database_url="postgresql://user:pw@localhost:5432/db")


def test_log_level_is_normalised_to_uppercase() -> None:
    assert _settings(log_level="debug").log_level == "DEBUG"


def test_unknown_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(log_level="chatty")


def test_unknown_environment_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(environment="wherever")


class TestJwtSecret:
    def test_secret_is_required(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No default: a deployment cannot ship a known signing key by accident."""
        monkeypatch.delenv("CARCRM_JWT_SECRET_KEY", raising=False)

        with pytest.raises(ValidationError, match="jwt_secret_key"):
            Settings(_env_file=None)

    def test_short_secret_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 32 characters"):
            Settings(jwt_secret_key="too-short")

    def test_secret_is_not_exposed_by_repr(self) -> None:
        """A settings dump in a log or traceback must not leak the key."""
        settings = _settings()

        assert VALID_SECRET not in repr(settings)
        assert VALID_SECRET not in str(settings.jwt_secret_key)
        assert settings.jwt_secret_key.get_secret_value() == VALID_SECRET

    @pytest.mark.parametrize("minutes", [0, -1])
    def test_non_positive_access_token_lifetime_is_rejected(self, minutes: int) -> None:
        with pytest.raises(ValidationError):
            _settings(access_token_expire_minutes=minutes)

    def test_non_positive_refresh_lifetime_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _settings(refresh_token_expire_days=0)


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARCRM_JWT_SECRET_KEY", VALID_SECRET)
    get_settings.cache_clear()

    assert get_settings() is get_settings()

    get_settings.cache_clear()
