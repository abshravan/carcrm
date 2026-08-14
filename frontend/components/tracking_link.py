"""Turning a tracking token into something a customer can actually use.

A 43-character token is unusable as a thing to read off a screen and type into
a phone. So it is rendered as a QR code — photographed in a second, at a kiosk
or across a counter — with the URL underneath for anyone who would rather tap
it or read it out.

The QR is generated in-process and inlined as a data URI. No external service
sees the link, which matters: handing customer tracking URLs to a third-party
chart API to draw would be a data leak dressed up as convenience.
"""

from __future__ import annotations

import base64
import io

import segno
from nicegui import ui

from frontend.config import get_frontend_settings

TRACK_ROUTE = "/track"


def tracking_url(token: str) -> str:
    """Return the full URL a customer opens to follow their job."""
    return f"{get_frontend_settings().public_base_url}{TRACK_ROUTE}/{token}"


def qr_data_uri(url: str, *, scale: int = 6) -> str:
    """Return ``url`` as an inline SVG data URI holding a QR code.

    SVG rather than PNG so it stays sharp on a kiosk screen of any size, and
    because segno writes it without needing an image library.
    """
    # BytesIO, not StringIO: segno writes encoded bytes even for SVG. Getting
    # this wrong raised inside the render and took the rest of the card with
    # it — no QR, and no Finish button underneath either.
    buffer = io.BytesIO()
    # Error correction M: survives a fingerprint or a bit of glare on a kiosk
    # screen without making the code dense enough to be slow to scan.
    segno.make(url, error="m").save(buffer, kind="svg", scale=scale, border=2)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def render_tracking_qr(token: str, *, scale: int = 6, show_url: bool = True) -> str:
    """Draw the QR code for ``token`` and return the URL it encodes."""
    url = tracking_url(token)
    ui.image(qr_data_uri(url, scale=scale)).classes("w-56 h-56 self-center")
    if show_url:
        # Breaks anywhere rather than overflowing: the token has no spaces, and
        # a URL running off the side of a kiosk screen helps nobody.
        ui.label(url).classes("text-xs opacity-60 self-center text-center break-all max-w-sm mt-2")
    return url
