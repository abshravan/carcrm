"""Technician portal.

One question: what am I meant to be doing? So the page is a list of this
technician's own jobs and nothing else — no counts, no other people's work, no
search. A technician standing at a bench with a job sheet in one hand should
find the answer without reading a dashboard.

Bigger type and fewer controls than the office screens on purpose. This one
gets used on a wall-mounted tablet, in a bright workshop, sometimes with
gloves on.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.session import authed_client, current_user, require_role
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

TECHNICIAN_ROUTE = "/my-work"

# Technicians only. The page is "my work", and an owner or advisor has no
# assignments — offering it to them would be an empty screen with a
# misleading name. They have the workshop dashboard, which shows everybody's.
TECHNICIAN_ROLES = ("technician",)

# Slower again than the workshop's 45s. Nothing here changes without this
# technician doing something, except an advisor handing them a new job.
_REFRESH_SECONDS = 60.0


def register() -> None:
    """Register the ``/my-work`` route."""

    @ui.page(TECHNICIAN_ROUTE)
    def technician_page() -> None:
        """Render the technician's own job list."""
        if not require_role(*TECHNICIAN_ROLES):
            return
        with page_shell(get_frontend_settings().title, "My work"):
            TechnicianScreen().build()


class TechnicianScreen:
    """Holds the widgets and state for one rendering of the portal."""

    def __init__(self) -> None:
        self._name = str((current_user() or {}).get("full_name", ""))
        self._heading: ui.label
        self._jobs: ui.column
        self._updated: ui.label

    def build(self) -> None:
        """Construct the page and start the refresh timer."""
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                self._heading = ui.label(f"{self._name}'s bench").classes("text-3xl font-bold")
                self._updated = ui.label("").classes("text-xs opacity-60")
            self._jobs = ui.column().classes("w-full gap-3 mt-6")

        ui.timer(0.1, self.reload, once=True)
        ui.timer(_REFRESH_SECONDS, self.reload)

    # --- Data ------------------------------------------------------------

    async def reload(self) -> None:
        """Refresh this technician's job list."""
        try:
            page = await authed_client().get("/jobs/mine")
        except ApiError as exc:
            self._jobs.clear()
            with self._jobs:
                ui.label(f"Could not load — {exc}").classes("text-red-700 font-semibold text-lg")
            return

        self._render(page["items"], page["meta"]["total"])
        self._updated.set_text(f"Updated {datetime.now(UTC).strftime('%H:%M:%S')} UTC")

    def _render(self, items: list[dict[str, Any]], total: int) -> None:
        """Draw the job list."""
        self._jobs.clear()
        self._heading.set_text(
            f"{self._name}'s bench" if not total else f"{self._name}'s bench ({total})"
        )

        if not items:
            with self._jobs:
                ui.icon("done_all", size="4rem").classes("text-green-700 self-center mt-6")
                ui.label("Nothing on your bench.").classes(
                    "text-2xl font-semibold opacity-70 self-center"
                )
                ui.label("The office will assign you work as it comes in.").classes(
                    "text-base opacity-60 self-center pb-6"
                )
            return

        # Started work first: it is what the technician is holding right now.
        ordered = sorted(items, key=lambda job: job["status"] != "in_progress")
        with self._jobs:
            for job in ordered:
                self._render_job(job)

    def _render_job(self, job: dict[str, Any]) -> None:
        """Render one job as a card the size of a job sheet."""
        in_progress = job["status"] == "in_progress"
        border = "border-l-8 border-purple-600" if in_progress else "border-l-8 border-blue-600"

        with ui.card().classes(f"w-full p-6 {border}"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                with ui.column().classes("gap-2"):
                    with ui.row().classes("items-center gap-3"):
                        ui.label(job["reference"]).classes("text-2xl font-bold font-mono")
                        ui.badge(job["status_label"]).props(
                            "color=purple" if in_progress else "color=blue"
                        )
                        _due_badge(job["estimated_completion"])

                    ui.label(job["vehicle"]["registration_display"]).classes(
                        "text-3xl font-bold tracking-wide"
                    )
                    ui.label(job["vehicle"]["description"]).classes("text-lg opacity-80")
                    ui.label(job["visit_reason_label"]).classes("text-lg font-semibold mt-2")

                    # The customer's own words are the actual instruction, so
                    # they get room rather than a truncated single line.
                    if job["description"]:
                        ui.label(job["description"]).classes("text-base opacity-80 italic max-w-xl")

                # One control per card, and it is always the next thing to do.
                # A bench screen offering three choices is a bench screen
                # nobody reads.
                if not in_progress:
                    ui.button(
                        "Start work",
                        icon="play_arrow",
                        on_click=lambda j=job: self._start(j),
                    ).classes(f"{TOUCH_BUTTON_CLASSES} text-xl")
                else:
                    ui.button(
                        "Finished",
                        icon="check_circle",
                        on_click=lambda j=job: self._open_finish_dialog(j),
                    ).classes(f"{TOUCH_BUTTON_CLASSES} text-xl").props("color=positive")

    async def _start(self, job: dict[str, Any]) -> None:
        """Mark a job as being worked on."""
        try:
            await authed_client().post(f"/jobs/{job['id']}/start")
        except ApiError as exc:
            ui.notify(str(exc), type="negative")
            return
        ui.notify(f"Started {job['reference']}", type="positive")
        await self.reload()

    def _open_finish_dialog(self, job: dict[str, Any]) -> None:
        """Confirm the work is done, optionally saying something about it.

        Confirmed rather than one-tap, unlike starting. Starting a job by
        accident costs nothing; telling reception a car is ready when it is
        still in the booth means somebody rings a customer who then turns up.
        """
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-lg p-6"):
            ui.label(f"Finished {job['reference']}?").classes("text-2xl font-bold mb-2")
            ui.label(job["vehicle"]["registration_display"]).classes(
                "text-xl font-bold tracking-wide"
            )
            ui.label("Reception will be told it is ready for collection.").classes(
                "text-base opacity-70 mb-4"
            )

            note = (
                ui.input("Anything to pass on? (optional)")
                .props('outlined placeholder="Blended into the wing"')
                .classes("w-full text-lg")
            )
            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            async def confirm() -> None:
                """Mark the job ready."""
                try:
                    await authed_client().post(
                        f"/jobs/{job['id']}/ready", {"note": note.value or None}
                    )
                except ApiError as exc:
                    error.set_text(str(exc))
                    error.style("display: block")
                    return
                dialog.close()
                ui.notify(f"{job['reference']} is ready for collection", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Not yet", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Finished", icon="check_circle", on_click=confirm).classes(
                    TOUCH_BUTTON_CLASSES
                ).props("color=positive")

        dialog.open()


def _due_badge(estimated_completion: str | None) -> None:
    """Show when the vehicle was promised, if a day was promised.

    The technician is the one who can still do something about a date that is
    slipping, so late and today are called out rather than left as a date to
    work out for themselves.
    """
    if not estimated_completion:
        return

    due = date.fromisoformat(estimated_completion)
    today = datetime.now(UTC).date()

    if due < today:
        ui.badge("OVERDUE").props("color=negative")
    elif due == today:
        ui.badge("DUE TODAY").props("color=orange")
    else:
        ui.badge(f"Due {due.strftime('%a %d %b')}").props("color=grey-7")
