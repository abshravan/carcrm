"""Shared visual language for the kiosk and staff screens.

The workshop floor is bright, users may be wearing gloves, and a receptionist
should never hunt for a control. Hence: large hit targets, high contrast, and a
restricted palette defined once here rather than per page.
"""

from __future__ import annotations

from typing import Final

# Colour tokens. Blue reads as neutral/industrial; amber and red carry the
# in-progress and blocked states that Milestone 9 will need.
PRIMARY: Final[str] = "#1565C0"
SECONDARY: Final[str] = "#37474F"
ACCENT: Final[str] = "#F57C00"
POSITIVE: Final[str] = "#2E7D32"
NEGATIVE: Final[str] = "#C62828"
SURFACE: Final[str] = "#FFFFFF"
BACKGROUND: Final[str] = "#ECEFF1"

# Touch sizing. 64px comfortably exceeds the ~48px minimum for a fingertip and
# leaves room for gloved use.
TOUCH_TARGET_PX: Final[int] = 64
TOUCH_BUTTON_CLASSES: Final[str] = "text-lg font-semibold px-8 py-5 rounded-xl"
CARD_CLASSES: Final[str] = "w-full max-w-3xl p-8 rounded-2xl shadow-lg bg-white"


def apply_theme() -> None:
    """Register the colour tokens and base page styling with NiceGUI."""
    from nicegui import ui

    ui.colors(
        primary=PRIMARY,
        secondary=SECONDARY,
        accent=ACCENT,
        positive=POSITIVE,
        negative=NEGATIVE,
    )
    ui.add_head_html(
        f"""
        <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
        <style>
          body {{ background: {BACKGROUND}; }}
          /* Minimum touch target across every interactive control. */
          .q-btn {{ min-height: {TOUCH_TARGET_PX}px; }}
          .q-field__control {{ min-height: {TOUCH_TARGET_PX}px; }}
        </style>
        """
    )
