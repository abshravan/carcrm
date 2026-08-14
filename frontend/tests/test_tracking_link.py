"""Tests for turning a tracking token into a link and a QR code.

These exist because the first version of :func:`qr_data_uri` used ``StringIO``
where segno writes bytes. It raised *inside* a NiceGUI render, which does not
surface as a JavaScript error or a failed request — the kiosk simply drew the
"Follow your repair" heading and then stopped, taking the Finish button below
it with it. Nothing in the suite noticed, because nothing in the suite called
the function.

So the encoding is asserted end to end: decode the data URI and check it really
is an SVG, rather than checking that a string was produced.
"""

from __future__ import annotations

import base64

import pytest

from frontend.components import tracking_link
from frontend.config import FrontendSettings

SECRET = "x" * 32
TOKEN = "Zx9S0WwCIrA_cJxkyzBPlnKvbH0RlfcOshLe1CsX3sw"


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the module at a known public base URL."""
    settings = FrontendSettings(storage_secret=SECRET, public_base_url="https://workshop.example/")
    monkeypatch.setattr(tracking_link, "get_frontend_settings", lambda: settings)


class TestTrackingUrl:
    def test_the_url_is_the_public_base_plus_the_token(self) -> None:
        assert tracking_link.tracking_url(TOKEN) == f"https://workshop.example/track/{TOKEN}"

    def test_a_trailing_slash_on_the_base_does_not_double_up(self) -> None:
        """The setting is normalised, so "…example/" and "…example" agree."""
        assert "//track" not in tracking_link.tracking_url(TOKEN)

    def test_the_token_survives_intact(self) -> None:
        """A mangled token is a link that silently 404s for the customer."""
        assert tracking_link.tracking_url(TOKEN).endswith(TOKEN)


class TestQrDataUri:
    def test_it_is_a_data_uri_a_browser_will_render(self) -> None:
        uri = tracking_link.qr_data_uri("https://workshop.example/track/abc")

        assert uri.startswith("data:image/svg+xml;base64,")

    def test_the_payload_decodes_to_actual_svg(self) -> None:
        """The regression test. Encoding bytes as text produced a broken page."""
        uri = tracking_link.qr_data_uri("https://workshop.example/track/abc")

        decoded = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")

        assert "<svg" in decoded
        assert "</svg>" in decoded

    def test_different_urls_make_different_codes(self) -> None:
        """A QR that ignored its input would scan to the wrong job."""
        one = tracking_link.qr_data_uri("https://workshop.example/track/aaa")
        two = tracking_link.qr_data_uri("https://workshop.example/track/bbb")

        assert one != two

    def test_scale_changes_the_rendered_size(self) -> None:
        small = tracking_link.qr_data_uri("https://workshop.example/track/abc", scale=2)
        large = tracking_link.qr_data_uri("https://workshop.example/track/abc", scale=10)

        assert len(large) != len(small)

    def test_nothing_external_is_fetched(self) -> None:
        """The QR is built in-process on purpose.

        Handing customer tracking URLs to a third-party chart API to draw would
        be a data leak dressed up as convenience.
        """
        uri = tracking_link.qr_data_uri("https://workshop.example/track/abc")
        decoded = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")

        assert "http://" not in decoded.replace("http://www.w3.org", "")
        assert "https://" not in decoded
