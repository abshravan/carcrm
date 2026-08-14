"""The customer's page.

The only screen in the application with no sign-in. It is opened on a phone, in
a car park or on a sofa, by somebody who wants one thing: is my car ready?

So it answers that in the first line, in words rather than workshop vocabulary,
and puts everything else underneath. No navigation, no branding chrome, nothing
to press except a refresh — a customer who has to explore has already been let
down.

It shares no layout with the staff screens on purpose. ``page_shell`` carries a
header that belongs to an internal tool; this page belongs to the customer.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

from nicegui import ui

from frontend.api_client import ApiClient, ApiError
from frontend.config import get_frontend_settings
from frontend.theme import apply_theme

logger = logging.getLogger(__name__)

TRACK_ROUTE = "/track/{token}"

# Colour and icon per stage, chosen for a customer rather than a dashboard:
# green means good news, not "this status is called ready".
_STAGES: dict[str, tuple[str, str]] = {
    "requested": ("directions_car", "text-blue-700"),
    "accepted": ("event_available", "text-blue-700"),
    "in_progress": ("build_circle", "text-purple-700"),
    "ready": ("check_circle", "text-green-700"),
    "delivered": ("done_all", "text-grey-700"),
    "cancelled": ("cancel", "text-red-700"),
}


def register() -> None:
    """Register the public ``/track/{token}`` route."""

    @ui.page(TRACK_ROUTE)
    async def track_page(token: str) -> None:
        """Render one customer's view of their job."""
        apply_theme()
        settings = get_frontend_settings()

        with ui.column().classes("w-full items-center p-4 gap-4"):
            ui.label(settings.title).classes("text-lg font-bold opacity-60 mt-2")

            # No token in the session, no bearer header: this call is
            # deliberately anonymous, exactly as the customer's browser makes it.
            try:
                job = await ApiClient(settings).get(f"/track/{token}")
            except ApiError as exc:
                _render_problem(exc)
                return

            _render_job(job)


def _render_problem(exc: ApiError) -> None:
    """Explain a link that did not work, without saying why in detail."""
    with ui.card().classes("w-full max-w-md p-8 rounded-2xl shadow-lg bg-white"):
        ui.icon("link_off", size="4rem").classes("text-grey-600 self-center")
        ui.label("This link did not work").classes("text-2xl font-bold text-center mt-4")
        # Deliberately vague. Distinguishing "no such job" from "wrong token"
        # would turn the page into a way to test whether a link ever existed.
        ui.label(
            "It may have expired, or a newer link may have been issued. "
            "Please contact the workshop and they will send you another."
        ).classes("text-base text-center opacity-70 mt-2")
        logger.info("Tracking link rejected: %s", exc)


def _render_job(job: dict[str, Any]) -> None:
    """Render the job as its customer wants to read it."""
    icon, colour = _STAGES.get(job["status"], ("help", "text-grey-700"))

    with ui.card().classes("w-full max-w-md p-8 rounded-2xl shadow-lg bg-white"):
        ui.icon(icon, size="4.5rem").classes(f"{colour} self-center")

        # The answer to the only question, first and largest.
        ui.label(job["status_label"]).classes("text-3xl font-bold text-center mt-4")
        ui.label(job["status_detail"]).classes("text-base text-center opacity-70 mt-2")

        ui.separator().classes("my-6")

        ui.label(job["registration"]).classes(
            "text-2xl font-bold tracking-wide text-center font-mono"
        )
        ui.label(job["vehicle_description"]).classes("text-base text-center opacity-70")
        ui.label(job["visit_reason_label"]).classes("text-base text-center opacity-70 mt-1")

        _render_promise(job)

        ui.separator().classes("my-6")

        ui.label("Progress").classes("text-sm font-semibold opacity-60")
        with ui.timeline(side="right").classes("mt-2"):
            for event in job["timeline"]:
                stage_icon, stage_colour = _STAGES.get(event["status"], ("circle", ""))
                ui.timeline_entry(
                    "",
                    title=event["label"],
                    subtitle=_format_day(event["occurred_at"]),
                    icon=stage_icon,
                    color=stage_colour.removeprefix("text-").removesuffix("-700") or "grey",
                )

        ui.label(f"Job reference {job['reference']}").classes("text-xs opacity-50 text-center mt-6")
        ui.button("Refresh", icon="refresh", on_click=ui.navigate.reload).classes(
            "self-center mt-4"
        ).props("flat")


def _render_promise(job: dict[str, Any]) -> None:
    """Show the promised day, if one was promised and still means anything."""
    promised = job["estimated_completion"]
    if not promised or job["is_finished"]:
        # Once the car has been collected the date is history, and showing a
        # date that has passed on a finished job reads as a missed deadline.
        return

    due = date.fromisoformat(promised)
    today = datetime.now(UTC).date()

    if due < today:
        # Honest rather than reassuring. The customer can already see the date
        # has gone; pretending otherwise is what makes people ring up cross.
        text, classes = (
            "We are running later than expected. Please contact us for an update.",
            "text-base text-center text-red-700 font-semibold mt-4",
        )
    elif due == today:
        text, classes = ("Expected back today", "text-base text-center font-semibold mt-4")
    else:
        text, classes = (
            f"Expected back on {due.strftime('%A %d %B')}",
            "text-base text-center font-semibold mt-4",
        )

    ui.label(text).classes(classes)


def _format_day(iso: str) -> str:
    """Render a timestamp for a customer.

    To the minute and in plain words. A customer does not want an ISO string,
    and does not care that the workshop accepted the job at 09:14:37.
    """
    return datetime.fromisoformat(iso).astimezone(UTC).strftime("%a %d %b, %H:%M")
