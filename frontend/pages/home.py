"""Landing page.

Milestone 0's UI proves one thing end to end: the browser can load the NiceGUI
process, and that process can reach the API. The role tiles are placeholders
that later milestones replace with real destinations — they are rendered
disabled so nothing suggests a feature that does not exist yet.
"""

from __future__ import annotations

from nicegui import ui

from frontend.api_client import ApiClient, ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

# Destinations arriving in later milestones, shown now so the shape of the app
# is visible during review.
_PLANNED_ROLES: tuple[tuple[str, str, str], ...] = (
    ("Customer Kiosk", "directions_car", "Milestone 4"),
    ("Reception", "support_agent", "Milestone 6"),
    ("Workshop", "build", "Milestone 7"),
    ("Owner", "insights", "Milestone 12"),
)


def register() -> None:
    """Register the ``/`` route with NiceGUI."""

    @ui.page("/")
    def home() -> None:
        """Render the landing page."""
        settings = get_frontend_settings()
        with page_shell(settings.title, "Car body workshop management"):
            _render_status_card()
            _render_role_grid()


def _render_status_card() -> None:
    """Render the API connectivity panel with a manual re-check button."""
    with ui.card().classes(CARD_CLASSES):
        ui.label("System status").classes("text-xl font-bold mb-4")
        status_label = ui.label("Checking the API…").classes("text-lg")

        async def refresh() -> None:
            """Query the liveness endpoint and report the outcome."""
            client = ApiClient(get_frontend_settings())
            status_label.set_text("Checking the API…")
            status_label.classes(replace="text-lg")
            try:
                payload = await client.get("/health/live")
            except ApiError as exc:
                status_label.set_text(f"API unavailable — {exc}")
                status_label.classes(replace="text-lg text-red-700 font-semibold")
                return
            status_label.set_text(
                f"API online — {payload['app']} v{payload['version']} ({payload['environment']})"
            )
            status_label.classes(replace="text-lg text-green-800 font-semibold")

        ui.button("Re-check", icon="refresh", on_click=refresh).classes(TOUCH_BUTTON_CLASSES)
        ui.timer(0.1, refresh, once=True)


def _render_role_grid() -> None:
    """Render the placeholder tiles for the role-specific screens."""
    with ui.card().classes(CARD_CLASSES):
        ui.label("Coming in later milestones").classes("text-xl font-bold mb-4")
        with ui.grid(columns=2).classes("w-full gap-4"):
            for label, icon, milestone in _PLANNED_ROLES:
                with ui.column().classes("items-center gap-2"):
                    ui.button(label, icon=icon).classes(f"{TOUCH_BUTTON_CLASSES} w-full").props(
                        "outline"
                    ).disable()
                    ui.label(milestone).classes("text-xs opacity-60")
