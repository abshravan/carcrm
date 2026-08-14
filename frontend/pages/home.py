"""Landing page.

Signed out, it offers a sign-in button. Signed in, it shows who you are and
which role-specific screens your role will unlock. The tiles stay disabled
until the milestone that builds them — nothing here suggests a feature that
does not exist.
"""

from __future__ import annotations

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.pages.reception import DASHBOARD_ROLES
from frontend.pages.technician import TECHNICIAN_ROLES, TECHNICIAN_ROUTE
from frontend.pages.workshop import WORKSHOP_ROLES
from frontend.session import authed_client, current_user, is_authenticated, logout
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

# Destinations arriving in later milestones, with the roles that will reach
# them. Shown now so the shape of the app is visible during review.
_PLANNED_ROLES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("Customer Kiosk", "directions_car", "Milestone 4", ()),
    ("Owner", "insights", "Milestone 12", ("owner",)),
)

LOGIN_ROUTE = "/login"
CUSTOMERS_ROUTE = "/customers"
VEHICLES_ROUTE = "/vehicles"
JOBS_ROUTE = "/jobs"
RECEPTION_ROUTE = "/reception"
WORKSHOP_ROUTE = "/workshop"


def register() -> None:
    """Register the ``/`` route with NiceGUI."""

    @ui.page("/")
    def home() -> None:
        """Render the landing page."""
        settings = get_frontend_settings()
        with page_shell(settings.title, "Car body workshop management"):
            if is_authenticated():
                _render_account_card()
            else:
                _render_signed_out_card()
            _render_status_card()
            _render_role_grid()


def _render_account_card() -> None:
    """Show the signed-in user and a sign-out button."""
    user = current_user() or {}
    with ui.card().classes(CARD_CLASSES):
        ui.label("Signed in").classes("text-xl font-bold mb-2")
        ui.label(f"{user.get('full_name', 'Unknown')} — {user.get('email', '')}").classes("text-lg")
        ui.badge(str(user.get("role", "")).upper()).props("color=primary").classes(
            "text-sm mt-2 px-3 py-1"
        )
        with ui.row().classes("gap-3 mt-6"):
            ui.button(
                "Customers", icon="people", on_click=lambda: ui.navigate.to(CUSTOMERS_ROUTE)
            ).classes(TOUCH_BUTTON_CLASSES)
            ui.button(
                "Vehicles", icon="directions_car", on_click=lambda: ui.navigate.to(VEHICLES_ROUTE)
            ).classes(TOUCH_BUTTON_CLASSES)
            ui.button(
                "Jobs", icon="assignment", on_click=lambda: ui.navigate.to(JOBS_ROUTE)
            ).classes(TOUCH_BUTTON_CLASSES)
            role = str(user.get("role", ""))
            if role in DASHBOARD_ROLES:
                ui.button(
                    "Reception",
                    icon="support_agent",
                    on_click=lambda: ui.navigate.to(RECEPTION_ROUTE),
                ).classes(TOUCH_BUTTON_CLASSES)
            if role in WORKSHOP_ROLES:
                ui.button(
                    "Workshop", icon="build", on_click=lambda: ui.navigate.to(WORKSHOP_ROUTE)
                ).classes(TOUCH_BUTTON_CLASSES)
            if role in TECHNICIAN_ROLES:
                ui.button(
                    "My work",
                    icon="engineering",
                    on_click=lambda: ui.navigate.to(TECHNICIAN_ROUTE),
                ).classes(TOUCH_BUTTON_CLASSES)
            ui.button("Sign out", icon="logout", on_click=logout).classes(
                TOUCH_BUTTON_CLASSES
            ).props("outline color=negative")


def _render_signed_out_card() -> None:
    """Offer sign-in to an anonymous visitor."""
    with ui.card().classes(CARD_CLASSES):
        ui.label("Staff area").classes("text-xl font-bold mb-2")
        ui.label("Sign in to reach the workshop screens.").classes("text-lg")
        ui.button("Sign in", icon="login", on_click=lambda: ui.navigate.to(LOGIN_ROUTE)).classes(
            f"{TOUCH_BUTTON_CLASSES} mt-6"
        )


def _render_status_card() -> None:
    """Render the API connectivity panel with a manual re-check button."""
    with ui.card().classes(CARD_CLASSES):
        ui.label("System status").classes("text-xl font-bold mb-4")
        status_label = ui.label("Checking the API…").classes("text-lg")

        async def refresh() -> None:
            """Query the liveness endpoint and report the outcome."""
            status_label.set_text("Checking the API…")
            status_label.classes(replace="text-lg")
            try:
                payload = await authed_client().get("/health/live")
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
    role = str((current_user() or {}).get("role", ""))

    with ui.card().classes(CARD_CLASSES):
        ui.label("Coming in later milestones").classes("text-xl font-bold mb-4")
        with ui.grid(columns=2).classes("w-full gap-4"):
            for label, icon, milestone, roles in _PLANNED_ROLES:
                available_to_me = not roles or role in roles
                with ui.column().classes("items-center gap-2"):
                    ui.button(label, icon=icon).classes(f"{TOUCH_BUTTON_CLASSES} w-full").props(
                        "outline"
                    ).disable()
                    caption = milestone if available_to_me else f"{milestone} · other roles"
                    ui.label(caption).classes("text-xs opacity-60")
