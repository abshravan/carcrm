"""Tests for how the CLI finds the kiosk token.

The lookup order is the point. pydantic-settings gives a real environment
variable precedence over the .env file, so a token exported into a shell — which
the seeding output used to tell people to do — outlives the next reset and
silently shadows the correct value in .env. A diagnostic that reported the .env
value in that situation would exonerate the exact thing causing the failure.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend import cli

VARIABLE = "CARCRM_UI_KIOSK_TOKEN"


@pytest.fixture(autouse=True)
def _in_a_clean_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each test somewhere with no .env unless it writes one."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(VARIABLE, raising=False)


def test_nothing_set_anywhere_reads_as_not_enrolled() -> None:
    assert cli._kiosk_token() is None


def test_the_environment_is_used_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "kiosk_from_the_environment")
    assert cli._kiosk_token() == "kiosk_from_the_environment"


def test_dotenv_is_used_when_the_environment_is_empty(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"{VARIABLE}=kiosk_from_dotenv\n", encoding="utf-8")
    assert cli._kiosk_token() == "kiosk_from_dotenv"


def test_the_environment_wins_over_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Matching the application's own resolution. If these disagreed, the
    # diagnostic would report a healthy token while the kiosk used a stale one.
    (tmp_path / ".env").write_text(f"{VARIABLE}=kiosk_from_dotenv\n", encoding="utf-8")
    monkeypatch.setenv(VARIABLE, "kiosk_from_the_environment")

    assert cli._kiosk_token() == "kiosk_from_the_environment"


def test_an_empty_value_counts_as_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # An exported-but-empty variable must not shadow a real token in .env,
    # which is what `export CARCRM_UI_KIOSK_TOKEN=` leaves behind.
    (tmp_path / ".env").write_text(f"{VARIABLE}=kiosk_from_dotenv\n", encoding="utf-8")
    monkeypatch.setenv(VARIABLE, "")

    assert cli._kiosk_token() == "kiosk_from_dotenv"


def test_a_commented_out_line_in_dotenv_is_not_a_token(tmp_path: Path) -> None:
    # .env.example ships the line commented out. Reading it as a value would
    # report a terminal as enrolled with the literal text "kiosk_...".
    (tmp_path / ".env").write_text(f"# {VARIABLE}=kiosk_...\n", encoding="utf-8")

    assert cli._kiosk_token() is None


def test_a_dotenv_without_the_key_reads_as_not_enrolled(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("CARCRM_ENVIRONMENT=local\n", encoding="utf-8")

    assert cli._kiosk_token() is None
