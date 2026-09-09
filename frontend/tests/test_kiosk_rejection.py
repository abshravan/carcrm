"""Tests for how the kiosk reacts to the server disowning the terminal.

These exist because of a real report: entering a phone number at the kiosk
answered "This terminal is not authorised" in small red text under the keypad.
The API was right to refuse — the token in .env no longer matched any terminal —
but the message went to a customer, who cannot fix it and would reasonably
retype their number and try again. The terminal is unusable until staff act, and
nothing on screen said so.

The branch is on the API's error *code*, not its wording, so these check the
code is what drives it.
"""

from __future__ import annotations

import pytest

from frontend.api_client import ApiError
from frontend.config import FrontendSettings
from frontend.pages import kiosk

SECRET = "x" * 32

# The API's code for both an unknown token and a revoked terminal.
REJECTED = "device_not_authorised"


@pytest.fixture
def screen(monkeypatch: pytest.MonkeyPatch) -> kiosk.KioskScreen:
    """A kiosk screen with a token configured, and no NiceGUI in sight.

    ``_render`` is replaced with a counter: these tests are about the decision,
    not the drawing, and building real NiceGUI elements needs a page context.
    """
    settings = FrontendSettings(storage_secret=SECRET, kiosk_token="kiosk_" + "a" * 40)
    monkeypatch.setattr(kiosk, "get_frontend_settings", lambda: settings)

    instance = kiosk.KioskScreen()
    renders: list[int] = []
    monkeypatch.setattr(instance, "_render", lambda: renders.append(1))
    instance.renders = renders  # type: ignore[attr-defined]
    return instance


class TestDeviceRejection:
    def test_a_rejected_token_takes_over_the_screen(self, screen: kiosk.KioskScreen) -> None:
        error = ApiError("This terminal is not authorised", status_code=401, code=REJECTED)

        assert screen._is_device_rejected(error) is True
        assert screen._rejected == "This terminal is not authorised"
        assert screen.renders == [1], "the screen should be redrawn once"  # type: ignore[attr-defined]

    def test_a_revoked_terminal_says_so_in_its_own_words(self, screen: kiosk.KioskScreen) -> None:
        # Same code, different message. Staff need to tell "the database was
        # rebuilt" apart from "an owner switched this terminal off".
        error = ApiError("This terminal has been revoked", status_code=401, code=REJECTED)

        assert screen._is_device_rejected(error) is True
        assert screen._rejected == "This terminal has been revoked"

    def test_an_ordinary_error_is_left_to_the_step(self, screen: kiosk.KioskScreen) -> None:
        # A plate already on file, a name that failed validation: the customer
        # can act on these, and they must stay inline rather than replacing the
        # whole screen with a message about terminals.
        error = ApiError("That registration is already on file", status_code=409, code="conflict")

        assert screen._is_device_rejected(error) is False
        assert screen._rejected is None
        assert screen.renders == [], "an ordinary error should not redraw"  # type: ignore[attr-defined]

    def test_an_unreachable_api_is_not_mistaken_for_a_bad_token(
        self, screen: kiosk.KioskScreen
    ) -> None:
        # No code at all: the request never completed. Telling staff to
        # re-enrol the terminal would send them after the wrong problem.
        assert screen._is_device_rejected(ApiError("The API is unreachable")) is False
        assert screen._rejected is None

    def test_the_code_is_what_decides_not_the_message(self, screen: kiosk.KioskScreen) -> None:
        # A message that reads like a rejection but carries another code stays
        # inline. Matching on wording would make the panel appear for anything
        # that happened to say "authorised".
        error = ApiError("This terminal is not authorised", status_code=403, code="forbidden")

        assert screen._is_device_rejected(error) is False


class TestConfiguration:
    def test_a_terminal_with_no_token_is_unconfigured_not_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Two different problems with two different fixes: nothing was ever set
        # up, versus something was set up and has since stopped working.
        settings = FrontendSettings(storage_secret=SECRET, kiosk_token=None)
        monkeypatch.setattr(kiosk, "get_frontend_settings", lambda: settings)

        instance = kiosk.KioskScreen()

        assert instance._configured is False
        assert instance._rejected is None
