"""Workshop dashboard.

The advisor's screen. Reception's dashboard answers "who is at the counter";
this one answers "who is doing what, and what is nobody doing" — so it opens on
the workshop queue and the benches side by side, with assignment one tap away.

Deliberately not the same page as reception's. The two roles look at the same
jobs and ask different questions of them, and a screen that tries to answer
both ends up answering neither well.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.session import authed_client, require_role
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

WORKSHOP_ROUTE = "/workshop"
JOBS_ROUTE = "/jobs"

# Who this screen is written for. Reception takes vehicles in; deciding who
# works on what is a different judgement, made by somebody who knows what is on
# each bench.
WORKSHOP_ROLES = ("advisor", "owner")

# Slower than reception's 20s: work moves in hours, not in the seconds it takes
# a customer to walk from the kiosk to the counter.
_REFRESH_SECONDS = 45.0

_QUEUE_LIMIT = 20


def register() -> None:
    """Register the ``/workshop`` route."""

    @ui.page(WORKSHOP_ROUTE)
    def workshop_page() -> None:
        """Render the workshop dashboard."""
        if not require_role(*WORKSHOP_ROLES):
            return
        with page_shell(get_frontend_settings().title, "Workshop"):
            WorkshopScreen().build()


class WorkshopScreen:
    """Holds the widgets and state for one rendering of the dashboard."""

    def __init__(self) -> None:
        self._technicians: list[dict[str, Any]] = []
        self._tiles: ui.row
        self._bench: ui.row
        self._queue: ui.column
        self._queue_heading: ui.label
        self._working: ui.column
        self._working_heading: ui.label
        self._updated: ui.label

    def build(self) -> None:
        """Construct the page and start the refresh timer."""
        self._build_tiles()
        self._build_bench()
        self._build_queue()
        self._build_working()
        ui.timer(0.1, self.reload, once=True)
        ui.timer(_REFRESH_SECONDS, self.reload)

    # --- Layout ----------------------------------------------------------

    def _build_tiles(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Workshop").classes("text-2xl font-bold")
                self._updated = ui.label("").classes("text-xs opacity-60")
            self._tiles = ui.row().classes("w-full gap-4 mt-4 flex-wrap")

    def _build_bench(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            ui.label("Who is free").classes("text-2xl font-bold")
            ui.label("Jobs currently on each technician.").classes("text-sm opacity-60")
            self._bench = ui.row().classes("w-full gap-3 mt-4 flex-wrap")

    def _build_queue(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                self._queue_heading = ui.label("Waiting to be given out").classes(
                    "text-2xl font-bold"
                )
                ui.button(
                    "All jobs", icon="list", on_click=lambda: ui.navigate.to(JOBS_ROUTE)
                ).classes(TOUCH_BUTTON_CLASSES).props("outline")
            self._queue = ui.column().classes("w-full gap-2 mt-4")

    def _build_working(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            self._working_heading = ui.label("On the benches").classes("text-2xl font-bold")
            self._working = ui.column().classes("w-full gap-2 mt-4")

    # --- Data ------------------------------------------------------------

    async def reload(self) -> None:
        """Refresh the counts, the bench strip and both lists."""
        client = authed_client()
        try:
            summary = await client.get("/jobs/summary")
            self._technicians = await client.get_list("/jobs/technicians")
            queue = await client.get(
                f"/jobs?status=accepted&status=in_progress&assigned=false&limit={_QUEUE_LIMIT}"
            )
            working = await client.get(
                f"/jobs?status=accepted&status=in_progress&assigned=true&limit={_QUEUE_LIMIT}"
            )
        except ApiError as exc:
            self._queue.clear()
            with self._queue:
                ui.label(f"Could not load — {exc}").classes("text-red-700 font-semibold")
            return

        self._render_tiles(summary)
        self._render_bench()
        self._render_queue(queue["items"], queue["meta"]["total"])
        self._render_working(working["items"], working["meta"]["total"])
        self._updated.set_text(f"Updated {datetime.now(UTC).strftime('%H:%M:%S')} UTC")

    def _render_tiles(self, summary: dict[str, Any]) -> None:
        """Draw the headline counts."""
        self._tiles.clear()
        by_status = {row["status"]: row for row in summary["counts"]}

        tiles = [
            ("Nobody on it", summary["unassigned"], "orange"),
            ("In progress", by_status["in_progress"]["count"], "purple"),
            ("Ready", by_status["ready"]["count"], "green"),
            ("Open in total", summary["open_total"], "grey"),
        ]
        # Only when there is something to worry about — a permanent zero
        # teaches people to stop reading it.
        if summary["overdue"]:
            tiles.append(("Overdue", summary["overdue"], "red"))

        with self._tiles:
            for label, count, colour in tiles:
                with ui.card().classes("p-5 min-w-40 items-center"):
                    ui.label(str(count)).classes(f"text-4xl font-bold text-{colour}-700")
                    ui.label(label).classes("text-sm opacity-70 mt-1")

    def _render_bench(self) -> None:
        """Draw one card per technician, showing their load."""
        self._bench.clear()
        with self._bench:
            if not self._technicians:
                ui.label("No technicians on the system yet.").classes("text-base opacity-70")
                return
            for person in self._technicians:
                load = person["active_jobs"]
                # Free benches are the useful signal, so they are the ones that
                # stand out rather than the busy ones.
                colour = "text-green-700" if load == 0 else "opacity-70"
                with ui.card().classes("p-4 min-w-44 items-center"):
                    ui.label(str(load)).classes(f"text-3xl font-bold {colour}")
                    ui.label(person["full_name"]).classes("text-sm font-semibold mt-1")
                    ui.label("free" if load == 0 else f"{load} on the go").classes(
                        "text-xs opacity-60"
                    )

    def _render_queue(self, items: list[dict[str, Any]], total: int) -> None:
        """Draw the accepted work nobody has been put on."""
        self._queue.clear()
        self._queue_heading.set_text(
            "Waiting to be given out" if not total else f"Waiting to be given out ({total})"
        )

        if not items:
            with self._queue:
                ui.icon("check_circle", size="3rem").classes("text-green-700 self-center mt-4")
                ui.label("Everything accepted has somebody on it.").classes(
                    "text-lg opacity-70 self-center pb-4"
                )
            return

        with self._queue:
            for job in items:
                self._render_waiting(job)
            if total > len(items):
                ui.label(f"…and {total - len(items)} more on the jobs screen.").classes(
                    "text-sm opacity-60 mt-2"
                )

    def _render_working(self, items: list[dict[str, Any]], total: int) -> None:
        """Draw the work that already has somebody on it."""
        self._working.clear()
        self._working_heading.set_text(
            "On the benches" if not total else f"On the benches ({total})"
        )

        if not items:
            with self._working:
                ui.label("Nothing out with a technician.").classes("text-base opacity-70 py-2")
            return

        with self._working:
            for job in items:
                self._render_assigned(job)
            if total > len(items):
                ui.label(f"…and {total - len(items)} more on the jobs screen.").classes(
                    "text-sm opacity-60 mt-2"
                )

    def _render_waiting(self, job: dict[str, Any]) -> None:
        """Render one unassigned job with its assign action."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                self._job_identity(job)
                if job["estimated_completion"]:
                    ui.label(f"Promised {job['estimated_completion']}").classes(
                        "text-sm opacity-80"
                    )
            ui.button(
                "Assign", icon="person_add", on_click=lambda j=job: self._open_assign_dialog(j)
            ).classes(TOUCH_BUTTON_CLASSES)

    def _render_assigned(self, job: dict[str, Any]) -> None:
        """Render one assigned job, with reassign and take-off actions."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                self._job_identity(job)
                with ui.row().classes("items-center gap-2"):
                    ui.icon("engineering", size="1.2rem").classes("opacity-70")
                    ui.label(job["assigned_technician_name"]).classes("text-base font-semibold")
                    ui.badge(job["status_label"]).props(
                        "color=purple" if job["status"] == "in_progress" else "color=blue"
                    )
            with ui.row().classes("gap-2"):
                ui.button(
                    "Reassign",
                    icon="swap_horiz",
                    on_click=lambda j=job: self._open_assign_dialog(j),
                ).classes(TOUCH_BUTTON_CLASSES).props("outline")
                ui.button(
                    "Take off", icon="person_remove", on_click=lambda j=job: self._unassign(j)
                ).classes(TOUCH_BUTTON_CLASSES).props("outline color=negative")

    @staticmethod
    def _job_identity(job: dict[str, Any]) -> None:
        """Render the three lines that say which car this is."""
        ui.label(job["reference"]).classes("text-lg font-bold font-mono")
        ui.label(
            f"{job['vehicle']['registration_display']} · {job['vehicle']['description']}"
        ).classes("text-base")
        ui.label(f"{job['customer']['full_name']} — {job['visit_reason_label']}").classes(
            "text-sm opacity-80"
        )

    # --- Assigning -------------------------------------------------------

    def _open_assign_dialog(self, job: dict[str, Any]) -> None:
        """Pick a technician for this job.

        A tap-list rather than a dropdown: the load is part of the decision, so
        it has to be visible at the moment of choosing rather than a menu away.
        """
        current = job.get("assigned_technician_id")

        with ui.dialog() as dialog, ui.card().classes("w-full max-w-lg p-6"):
            ui.label(
                f"Reassign {job['reference']}?" if current else f"Who takes {job['reference']}?"
            ).classes("text-xl font-bold mb-2")
            ui.label(
                f"{job['vehicle']['registration_display']} — {job['visit_reason_label']}"
            ).classes("text-base opacity-70 mb-4")

            error = ui.label("").classes("text-red-700 font-semibold mb-2").style("display: none")

            note = (
                ui.input("Note (optional)")
                .props("outlined")
                .classes("w-full text-base mb-4")
                .props('placeholder="Back from paint, Sam is off sick…"')
            )

            async def choose(technician: dict[str, Any]) -> None:
                """Assign the job to this technician."""
                try:
                    await authed_client().post(
                        f"/jobs/{job['id']}/assign",
                        {"technician_id": technician["id"], "note": note.value or None},
                    )
                except ApiError as exc:
                    error.set_text(str(exc))
                    error.style("display: block")
                    return
                dialog.close()
                ui.notify(f"{job['reference']} → {technician['full_name']}", type="positive")
                await self.reload()

            with ui.column().classes("w-full gap-2"):
                for person in self._technicians:
                    if person["id"] == current:
                        # Offering the person already on it would only produce
                        # a conflict; saying why is more use than a dead row.
                        with ui.card().classes("w-full p-4 flex-row items-center gap-3 opacity-60"):
                            ui.icon("check", size="1.5rem").classes("text-green-700")
                            ui.label(f"{person['full_name']} — already on this job").classes(
                                "text-base"
                            )
                        continue
                    ui.button(
                        f"{person['full_name']}  ·  {_load_phrase(person['active_jobs'])}",
                        on_click=lambda p=person: choose(p),
                    ).classes(f"{TOUCH_BUTTON_CLASSES} w-full justify-start").props(
                        "outline" if person["active_jobs"] else ""
                    )

            with ui.row().classes("w-full justify-end mt-6"):
                ui.button("Cancel", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "flat"
                )

        dialog.open()

    async def _unassign(self, job: dict[str, Any]) -> None:
        """Take the current technician off a job."""
        try:
            await authed_client().post(f"/jobs/{job['id']}/unassign", {})
        except ApiError as exc:
            ui.notify(str(exc), type="negative")
            return
        ui.notify(f"{job['reference']} is back in the queue", type="warning")
        await self.reload()


def _load_phrase(active_jobs: int) -> str:
    """Describe a technician's current load in words.

    "free" is the answer an advisor is scanning for, so it is a word rather
    than a zero they have to interpret.
    """
    if active_jobs == 0:
        return "free"
    if active_jobs == 1:
        return "1 job"
    return f"{active_jobs} jobs"
