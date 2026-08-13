"""Reusable page chrome.

Pages call :func:`page_shell` so the header, spacing and max-width are defined
once. When Milestone 4 adds the kiosk and Milestone 6 the reception dashboard,
they inherit the same frame for free.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from nicegui import ui

from frontend.theme import apply_theme


@contextmanager
def page_shell(title: str, subtitle: str | None = None) -> Iterator[None]:
    """Wrap page content in the standard header and centred column.

    Args:
        title: Text shown in the header bar.
        subtitle: Optional supporting line beneath the title.

    Yields:
        Control to the caller, which builds the page body.
    """
    apply_theme()

    with ui.header().classes("items-center justify-between px-6 py-4"):
        ui.label(title).classes("text-2xl font-bold")
        if subtitle:
            ui.label(subtitle).classes("text-sm opacity-80")

    with ui.column().classes("w-full items-center gap-6 p-6"):
        yield
