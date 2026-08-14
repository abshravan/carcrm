"""Reception dashboard.

Different from the jobs list on purpose. The jobs screen answers "find me a
job"; this one answers "what needs me, now" — so it opens on counts, then the
queue of requests nobody has taken in yet, with the accept action right there
rather than behind a row.

Kiosk requests arrive here without warning, so the page refreshes itself. A
receptionist should not have to remember to press reload to notice a customer
standing at the counter.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.session import authed_client, require_role
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

RECEPTION_ROUTE = "/reception"
JOBS_ROUTE = "/jobs"

# Who this screen is written for. A technician can read every job on the jobs
# screen; this one is phrased as reception's own worklist ("Awaiting you"), so
# showing it to anybody else would be a screen describing somebody else's job.
# Milestone 8 gives technicians theirs.
DASHBOARD_ROLES = ("reception", "advisor", "owner")

# Often enough that a walk-up is noticed while the customer is still at the
# counter; rarely enough that an idle screen is not hammering the API.
_REFRESH_SECONDS = 20.0

# How many requests to show before pointing at the full list.
_QUEUE_LIMIT = 20


def register() -> None:
    """Register the ``/reception`` route."""

    @ui.page(RECEPTION_ROUTE)
    def reception_page() -> None:
        """Render the reception dashboard."""
        if not require_role(*DASHBOARD_ROLES):
            return
        with page_shell(get_frontend_settings().title, "Reception"):
            ReceptionScreen().build()


class ReceptionScreen:
    """Holds the widgets and state for one rendering of the dashboard."""

    def __init__(self) -> None:
        self._tiles: ui.row
        self._queue: ui.column
        self._queue_heading: ui.label
        self._collection: ui.column
        self._collection_heading: ui.label
        self._updated: ui.label

    def build(self) -> None:
        """Construct the page and start the refresh timer."""
        self._build_tiles()
        self._build_queue()
        # Below the request queue on purpose: a customer standing at the counter
        # waiting to be booked in outranks one who has not arrived yet.
        self._build_collection()
        ui.timer(0.1, self.reload, once=True)
        ui.timer(_REFRESH_SECONDS, self.reload)

    # --- Layout ----------------------------------------------------------

    def _build_tiles(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Today").classes("text-2xl font-bold")
                self._updated = ui.label("").classes("text-xs opacity-60")
            self._tiles = ui.row().classes("w-full gap-4 mt-4 flex-wrap")

    def _build_collection(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            self._collection_heading = ui.label("Ready for collection").classes(
                "text-2xl font-bold"
            )
            ui.label("Finished work waiting for the customer.").classes("text-sm opacity-60")
            self._collection = ui.column().classes("w-full gap-2 mt-4")

    def _build_queue(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                self._queue_heading = ui.label("Awaiting reception").classes("text-2xl font-bold")
                ui.button(
                    "All jobs", icon="list", on_click=lambda: ui.navigate.to(JOBS_ROUTE)
                ).classes(TOUCH_BUTTON_CLASSES).props("outline")
            self._queue = ui.column().classes("w-full gap-2 mt-4")

    # --- Data ------------------------------------------------------------

    async def reload(self) -> None:
        """Refresh both the counts and the queue."""
        client = authed_client()
        try:
            summary = await client.get("/jobs/summary")
            queue = await client.get(f"/jobs?status=requested&limit={_QUEUE_LIMIT}")
            collection = await client.get(f"/jobs?status=ready&limit={_QUEUE_LIMIT}")
        except ApiError as exc:
            self._queue.clear()
            with self._queue:
                ui.label(f"Could not load — {exc}").classes("text-red-700 font-semibold")
            return

        self._render_tiles(summary)
        self._render_queue(queue["items"], queue["meta"]["total"])
        self._render_collection(collection["items"], collection["meta"]["total"])
        self._updated.set_text(f"Updated {datetime.now(UTC).strftime('%H:%M:%S')} UTC")

    def _render_tiles(self, summary: dict[str, Any]) -> None:
        """Draw the headline counts."""
        self._tiles.clear()
        by_status = {row["status"]: row for row in summary["counts"]}

        tiles = [
            ("Awaiting you", summary["awaiting_reception"], "orange"),
            ("Accepted", by_status["accepted"]["count"], "blue"),
            ("In progress", by_status["in_progress"]["count"], "purple"),
            ("Ready to collect", by_status["ready"]["count"], "green"),
            ("Open in total", summary["open_total"], "grey"),
        ]
        # Overdue only earns a tile when there is something to worry about;
        # a permanent zero teaches people to ignore it.
        if summary["overdue"]:
            tiles.append(("Overdue", summary["overdue"], "red"))

        with self._tiles:
            for label, count, colour in tiles:
                with ui.card().classes("p-5 min-w-40 items-center"):
                    ui.label(str(count)).classes(f"text-4xl font-bold text-{colour}-700")
                    ui.label(label).classes("text-sm opacity-70 mt-1")

    def _render_queue(self, items: list[dict[str, Any]], total: int) -> None:
        """Draw the requests waiting to be taken in."""
        self._queue.clear()
        self._queue_heading.set_text(
            "Awaiting reception" if not total else f"Awaiting reception ({total})"
        )

        if not items:
            with self._queue:
                ui.icon("check_circle", size="3rem").classes("text-green-700 self-center mt-4")
                ui.label("Nothing waiting. You are up to date.").classes(
                    "text-lg opacity-70 self-center pb-4"
                )
            return

        with self._queue:
            for job in items:
                self._render_request(job)
            if total > len(items):
                ui.label(f"…and {total - len(items)} more on the jobs screen.").classes(
                    "text-sm opacity-60 mt-2"
                )

    def _render_collection(self, items: list[dict[str, Any]], total: int) -> None:
        """Draw the finished work waiting to be handed back."""
        self._collection.clear()
        self._collection_heading.set_text(
            "Ready for collection" if not total else f"Ready for collection ({total})"
        )

        if not items:
            with self._collection:
                ui.label("Nothing waiting to be collected.").classes("text-base opacity-70 py-2")
            return

        with self._collection:
            for job in items:
                self._render_collectable(job)
            if total > len(items):
                ui.label(f"…and {total - len(items)} more on the jobs screen.").classes(
                    "text-sm opacity-60 mt-2"
                )

    def _render_collectable(self, job: dict[str, Any]) -> None:
        """Render one finished job with its handover action."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                ui.label(job["reference"]).classes("text-lg font-bold font-mono")
                ui.label(
                    f"{job['vehicle']['registration_display']} · {job['vehicle']['description']}"
                ).classes("text-base")
                ui.label(f"{job['customer']['full_name']} — {job['customer']['phone']}").classes(
                    "text-sm opacity-80"
                )
            ui.button(
                "Hand over", icon="key", on_click=lambda j=job: self._open_handover_dialog(j)
            ).classes(TOUCH_BUTTON_CLASSES).props("color=positive")

    def _render_request(self, job: dict[str, Any]) -> None:
        """Render one waiting request with its accept action."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                with ui.row().classes("items-center gap-3"):
                    ui.label(job["reference"]).classes("text-lg font-bold font-mono")
                    if job["source"] == "kiosk":
                        # Worth flagging: the customer is probably still stood
                        # in the waiting area.
                        ui.badge("AT THE KIOSK").props("color=teal")
                ui.label(
                    f"{job['vehicle']['registration_display']} · {job['vehicle']['description']}"
                ).classes("text-base")
                ui.label(f"{job['customer']['full_name']} — {job['visit_reason_label']}").classes(
                    "text-sm opacity-80"
                )
                if job["description"]:
                    ui.label(job["description"]).classes("text-sm opacity-60 italic")

            # Everyone who can reach this page can accept — the route guard
            # already narrowed the audience to the roles allowed to.
            ui.button(
                "Accept", icon="check", on_click=lambda j=job: self._open_accept_dialog(j)
            ).classes(TOUCH_BUTTON_CLASSES)

    # --- Accepting -------------------------------------------------------

    def _open_accept_dialog(self, job: dict[str, Any]) -> None:
        """Confirm acceptance, optionally promising a day."""
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-lg p-6"):
            ui.label(f"Accept {job['reference']}?").classes("text-xl font-bold mb-2")
            ui.label(
                f"{job['vehicle']['registration_display']} — {job['customer']['full_name']}"
            ).classes("text-base opacity-70")
            ui.label(job["visit_reason_label"]).classes("text-base opacity-70 mb-4")

            ui.label("When will it be ready?").classes("text-sm opacity-70")
            ui.label("Leave blank if you cannot say yet — you can set it later.").classes(
                "text-xs opacity-60 mb-2"
            )
            estimate = (
                ui.input("Estimated completion")
                .props("outlined type=date")
                .classes("w-full text-lg")
            )

            with ui.row().classes("gap-2 mt-2"):
                for label, days in (("Today", 0), ("Tomorrow", 1), ("In a week", 7)):
                    ui.button(label, on_click=lambda d=days: _set_date(estimate, d)).props(
                        "flat"
                    ).classes("text-sm")

            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            async def confirm() -> None:
                """Accept the job."""
                try:
                    await authed_client().post(
                        f"/jobs/{job['id']}/accept",
                        {"estimated_completion": estimate.value or None},
                    )
                except ApiError as exc:
                    error.set_text(str(exc))
                    error.style("display: block")
                    return
                dialog.close()
                ui.notify(f"Accepted {job['reference']}", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Not yet", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Accept", icon="check", on_click=confirm).classes(TOUCH_BUTTON_CLASSES)

        dialog.open()

    # --- Handing over ----------------------------------------------------

    def _open_handover_dialog(self, job: dict[str, Any]) -> None:
        """Confirm the customer has taken the vehicle away.

        Confirmed rather than one-tap because it is the last thing that ever
        happens to a job: there is no transition out of delivered, so an
        accidental press cannot be undone from any screen.
        """
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-lg p-6"):
            ui.label(f"Hand over {job['reference']}?").classes("text-xl font-bold mb-2")
            ui.label(
                f"{job['vehicle']['registration_display']} — {job['customer']['full_name']}"
            ).classes("text-base opacity-70")
            ui.label(job["customer"]["phone"]).classes("text-base opacity-70 mb-4")
            ui.label("This closes the job. It cannot be reopened.").classes(
                "text-sm opacity-60 mb-2"
            )

            note = (
                ui.input("Note (optional)")
                .props('outlined placeholder="Collected by the customer\'s son"')
                .classes("w-full text-lg")
            )
            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            async def confirm() -> None:
                """Record the handover."""
                try:
                    await authed_client().post(
                        f"/jobs/{job['id']}/deliver", {"note": note.value or None}
                    )
                except ApiError as exc:
                    error.set_text(str(exc))
                    error.style("display: block")
                    return
                dialog.close()
                ui.notify(f"{job['reference']} handed over", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Not yet", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Hand over", icon="key", on_click=confirm).classes(
                    TOUCH_BUTTON_CLASSES
                ).props("color=positive")

        dialog.open()


def _set_date(field: ui.input, days_ahead: int) -> None:
    """Fill the date field with a shortcut value.

    Reception types the same three answers most of the time, and a date picker
    on a counter touchscreen is slower than a button.
    """
    field.set_value((datetime.now(UTC).date() + timedelta(days=days_ahead)).isoformat())
