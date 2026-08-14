"""Jobs screen.

What is booked in, newest first. Milestone 6 turns this into reception's
working dashboard with an accept action; for now it is a list, a filter, and a
way to book a vehicle in or withdraw a request.

Booking in is three choices — customer, then their vehicle, then the reason —
laid out as steps rather than one form, because choosing a vehicle before a
customer makes no sense and a form would let you try.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.components.tracking_link import render_tracking_qr
from frontend.config import get_frontend_settings
from frontend.session import authed_client, current_user, require_login
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

JOBS_ROUTE = "/jobs"

_EDITOR_ROLES = frozenset({"reception", "advisor", "owner"})
_PAGE_SIZE = 25

# Quick filters, in the order a receptionist thinks about them.
_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Open", ("requested", "accepted", "in_progress", "ready")),
    ("Awaiting reception", ("requested",)),
    ("All", ()),
)

# Colour carries the state at a glance across a busy list.
_STATUS_COLOURS = {
    "requested": "orange",
    "accepted": "blue",
    "in_progress": "purple",
    "ready": "green",
    "delivered": "grey",
    "cancelled": "red",
}

# One icon per stage, so a timeline is scannable without reading the labels.
_TIMELINE_ICONS = {
    "requested": "note_add",
    "accepted": "how_to_reg",
    "in_progress": "build",
    "ready": "check_circle",
    "delivered": "key",
    "cancelled": "cancel",
}


def _format_moment(iso: str) -> str:
    """Render an API timestamp for a human reading a history.

    Kept to the minute: the timeline is read as a story, and a workshop does
    not care that a job was accepted at 09:14:37.
    """
    return datetime.fromisoformat(iso).astimezone(UTC).strftime("%d %b %Y, %H:%M UTC")


def register() -> None:
    """Register the ``/jobs`` route."""

    @ui.page(JOBS_ROUTE)
    def jobs_page() -> None:
        """Render the jobs screen."""
        if not require_login():
            return
        with page_shell(get_frontend_settings().title, "Jobs"):
            JobScreen().build()


class JobScreen:
    """Holds the widgets and state for one rendering of the page."""

    def __init__(self) -> None:
        self._may_edit = str((current_user() or {}).get("role", "")) in _EDITOR_ROLES
        self._term = ""
        self._filter = _FILTERS[0]
        self._offset = 0
        self._total = 0
        self._results: ui.column
        self._summary: ui.label
        self._filter_buttons: dict[str, ui.button] = {}

    def build(self) -> None:
        """Construct the page."""
        self._build_controls()
        self._build_results_card()
        ui.timer(0.1, self.reload, once=True)

    # --- Layout ----------------------------------------------------------

    def _build_controls(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Jobs").classes("text-2xl font-bold")
                if self._may_edit:
                    ui.button(
                        "Book a vehicle in", icon="post_add", on_click=self._open_create_dialog
                    ).classes(TOUCH_BUTTON_CLASSES)

            ui.input(
                "Search by job number, plate or customer",
                on_change=self._on_search_change,
            ).props("outlined clearable inputmode=search").classes("w-full text-lg mt-4")

            with ui.row().classes("gap-2 mt-4"):
                # Kept so the selection can be repainted. Building these once
                # and never touching them again left the chips permanently
                # showing "Open" while the list obeyed a different filter —
                # the screen quietly disagreeing with itself.
                self._filter_buttons = {
                    option[0]: ui.button(
                        option[0], on_click=lambda o=option: self._set_filter(o)
                    ).classes("text-base")
                    for option in _FILTERS
                }
            self._paint_filters()

    def _build_results_card(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            self._summary = ui.label("Loading…").classes("text-sm opacity-70 mb-2")
            self._results = ui.column().classes("w-full gap-2")

            with ui.row().classes("w-full justify-between mt-4"):
                ui.button("Previous", icon="chevron_left", on_click=self._previous).classes(
                    TOUCH_BUTTON_CLASSES
                ).props("outline")
                ui.button("Next", icon="chevron_right", on_click=self._next).classes(
                    TOUCH_BUTTON_CLASSES
                ).props("outline")

    # --- Data ------------------------------------------------------------

    async def reload(self) -> None:
        """Fetch the current page of results and redraw the list."""
        params = f"?limit={_PAGE_SIZE}&offset={self._offset}"
        if self._term:
            params += f"&search={self._term}"
        for status in self._filter[1]:
            params += f"&status={status}"

        try:
            payload = await authed_client().get(f"/jobs{params}")
        except ApiError as exc:
            self._results.clear()
            self._summary.set_text("")
            with self._results:
                ui.label(f"Could not load jobs — {exc}").classes("text-red-700 font-semibold")
            return

        self._total = payload["meta"]["total"]
        self._render_rows(payload["items"])

    def _render_rows(self, items: list[dict[str, Any]]) -> None:
        """Replace the results list with ``items``."""
        self._results.clear()

        if not self._total:
            self._summary.set_text("")
            with self._results:
                ui.label("Nothing booked in here.").classes("text-lg opacity-70 py-6")
            return

        shown_to = min(self._offset + _PAGE_SIZE, self._total)
        self._summary.set_text(f"Showing {self._offset + 1}–{shown_to} of {self._total}")

        with self._results:
            for job in items:
                self._render_row(job)

    def _render_row(self, job: dict[str, Any]) -> None:
        """Render one job row."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                with ui.row().classes("items-center gap-3"):
                    # The reference leads: it is what staff quote to each other.
                    ui.label(job["reference"]).classes("text-lg font-bold font-mono")
                    ui.badge(job["status_label"]).props(
                        f"color={_STATUS_COLOURS.get(job['status'], 'grey')}"
                    )
                    if job["source"] == "kiosk":
                        ui.badge("KIOSK").props("color=teal outline")
                ui.label(
                    f"{job['vehicle']['registration_display']} · {job['vehicle']['description']}"
                ).classes("text-base")
                ui.label(f"{job['customer']['full_name']} — {job['visit_reason_label']}").classes(
                    "text-sm opacity-80"
                )
                if job["description"]:
                    ui.label(job["description"]).classes("text-sm opacity-60 italic")
                if job["estimated_completion"]:
                    ui.label(f"Due {job['estimated_completion']}").classes("text-sm opacity-70")
                if job["accepted_by_name"]:
                    ui.label(f"Accepted by {job['accepted_by_name']}").classes("text-xs opacity-60")

            with ui.row().classes("gap-1"):
                # The whole story of a job, for whoever is asked "what happened
                # with this one?" — which is the question this screen exists to
                # answer and could not, until there was a timeline to show.
                ui.button(
                    icon="history", on_click=lambda j=job: self._open_timeline_dialog(j)
                ).props("flat round").tooltip("What has happened to this job")
                if self._may_edit:
                    ui.button(
                        icon="qr_code_2", on_click=lambda j=job: self._open_tracking_dialog(j)
                    ).props("flat round").tooltip("Issue a tracking link for the customer")
                if self._may_edit and job["status"] not in {"cancelled", "delivered"}:
                    ui.button(
                        icon="cancel", on_click=lambda j=job: self._open_cancel_dialog(j)
                    ).props("flat round color=negative").tooltip("Cancel this job")

    # --- Handlers --------------------------------------------------------

    async def _on_search_change(self, event: Any) -> None:
        self._term = (event.value or "").strip()
        self._offset = 0
        await self.reload()

    async def _set_filter(self, option: tuple[str, tuple[str, ...]]) -> None:
        self._filter = option
        self._offset = 0
        self._paint_filters()
        await self.reload()

    def _paint_filters(self) -> None:
        """Show which filter is actually in force."""
        for label, button in self._filter_buttons.items():
            if label == self._filter[0]:
                button.props(remove="outline")
            else:
                button.props("outline")

    async def _previous(self) -> None:
        if self._offset == 0:
            return
        self._offset = max(0, self._offset - _PAGE_SIZE)
        await self.reload()

    async def _next(self) -> None:
        if self._offset + _PAGE_SIZE >= self._total:
            return
        self._offset += _PAGE_SIZE
        await self.reload()

    # --- Dialogs ---------------------------------------------------------

    def _open_tracking_dialog(self, job: dict[str, Any]) -> None:
        """Issue a fresh tracking link and show it as a QR the customer can scan.

        Issuing rather than displaying, because only the digest is stored and
        the plaintext genuinely does not exist here. The dialog says so before
        the button is pressed — a receptionist who thinks they are looking up an
        existing link would otherwise break the one the customer already has.
        """
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-md p-6"):
            ui.label(f"Tracking link for {job['reference']}").classes("text-xl font-bold")
            ui.label(
                f"{job['vehicle']['registration_display']} · {job['customer']['full_name']}"
            ).classes("text-base opacity-70 mb-4")

            body = ui.column().classes("w-full items-center gap-2")
            with body:
                ui.label(
                    "Issuing a link stops any previous one working — we only "
                    "store a fingerprint of it, never the link itself."
                ).classes("text-sm opacity-70 text-center")

            async def issue() -> None:
                """Mint a link and replace the dialog body with its QR code."""
                try:
                    result = await authed_client().post(f"/jobs/{job['id']}/tracking-link")
                except ApiError as exc:
                    ui.notify(str(exc), type="negative")
                    return
                body.clear()
                with body:
                    render_tracking_qr(result["token"])
                    ui.label("Show this to the customer to scan.").classes(
                        "text-sm opacity-70 text-center mt-2"
                    )
                issue_button.set_text("Issue another")

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Close", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "flat"
                )
                issue_button = ui.button("Issue link", icon="qr_code_2", on_click=issue).classes(
                    TOUCH_BUTTON_CLASSES
                )

        dialog.open()

    def _open_timeline_dialog(self, job: dict[str, Any]) -> None:
        """Show everything that has happened to a job, oldest first."""
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-2xl p-6"):
            ui.label(f"{job['reference']} — history").classes("text-xl font-bold")
            ui.label(
                f"{job['vehicle']['registration_display']} · {job['customer']['full_name']}"
            ).classes("text-base opacity-70 mb-4")

            entries = ui.column().classes("w-full gap-0")
            with entries:
                ui.label("Loading…").classes("text-base opacity-60")

            async def load() -> None:
                """Fetch and render the timeline."""
                try:
                    events = await authed_client().get_list(f"/jobs/{job['id']}/timeline")
                except ApiError as exc:
                    entries.clear()
                    with entries:
                        ui.label(f"Could not load — {exc}").classes("text-red-700 font-semibold")
                    return

                entries.clear()
                with entries, ui.timeline(side="right"):
                    for event in events:
                        subtitle = _format_moment(event["occurred_at"])
                        if event["changed_by_name"]:
                            subtitle = f"{subtitle} · {event['changed_by_name']}"
                        ui.timeline_entry(
                            event["note"] or "",
                            title=event["to_status_label"],
                            subtitle=subtitle,
                            icon=_TIMELINE_ICONS.get(event["to_status"], "circle"),
                            color=_STATUS_COLOURS.get(event["to_status"], "grey"),
                        )

            with ui.row().classes("w-full justify-end mt-6"):
                ui.button("Close", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "flat"
                )

        dialog.open()
        ui.timer(0.05, load, once=True)

    def _open_cancel_dialog(self, job: dict[str, Any]) -> None:
        """Ask why before withdrawing a job."""
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-lg p-6"):
            ui.label(f"Cancel {job['reference']}?").classes("text-xl font-bold mb-2")
            ui.label(
                f"{job['vehicle']['registration_display']} — {job['customer']['full_name']}"
            ).classes("text-base opacity-70 mb-4")
            reason = ui.input("Reason (optional)").props("outlined").classes("w-full text-lg")
            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            async def confirm() -> None:
                try:
                    await authed_client().post(
                        f"/jobs/{job['id']}/cancel", {"reason": reason.value.strip() or None}
                    )
                except ApiError as exc:
                    error.set_text(str(exc))
                    error.style("display: block")
                    return
                dialog.close()
                ui.notify(f"Cancelled {job['reference']}", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Keep it", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Cancel job", icon="cancel", on_click=confirm).classes(
                    TOUCH_BUTTON_CLASSES
                ).props("color=negative")

        dialog.open()

    def _open_create_dialog(self) -> None:
        """Book a vehicle in: customer, then vehicle, then reason."""
        chosen: dict[str, Any] = {}

        with ui.dialog() as dialog, ui.card().classes("w-full max-w-xl p-6"):
            ui.label("Book a vehicle in").classes("text-xl font-bold mb-4")

            ui.label("1. Customer").classes("text-sm opacity-70")
            customer_label = ui.label("None chosen").classes("text-lg font-semibold")
            ui.input("Find by name or phone", on_change=lambda e: search_customers(e)).props(
                "outlined clearable"
            ).classes("w-full text-lg")
            customer_results = ui.column().classes("w-full gap-1")

            ui.separator().classes("my-4")
            ui.label("2. Vehicle").classes("text-sm opacity-70")
            vehicle_results = ui.column().classes("w-full gap-1")
            vehicle_hint = ui.label("Choose a customer first.").classes("text-sm opacity-60")

            ui.separator().classes("my-4")
            ui.label("3. Reason").classes("text-sm opacity-70")
            reason_select = (
                ui.select({}, label="Why is it in?").props("outlined").classes("w-full text-lg")
            )
            detail = (
                ui.textarea("Details (required for 'Something else')")
                .props("outlined")
                .classes("w-full text-lg mt-3")
            )

            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            def fail(message: str) -> None:
                error.set_text(message)
                error.style("display: block")

            async def search_customers(event: Any) -> None:
                """Show customers matching what has been typed."""
                term = (event.value or "").strip()
                customer_results.clear()
                if not term:
                    return
                try:
                    payload = await authed_client().get(f"/customers?limit=6&search={term}")
                except ApiError as exc:
                    fail(str(exc))
                    return
                with customer_results:
                    for customer in payload["items"]:
                        ui.button(
                            f"{customer['full_name']} — {customer['phone_display']}",
                            on_click=lambda c=customer: pick_customer(c),
                        ).props("flat align=left").classes("w-full justify-start text-base")

            def pick_customer(customer: dict[str, Any]) -> None:
                """Record the customer and load their vehicles."""
                chosen["customer"] = customer
                chosen.pop("vehicle", None)
                customer_label.set_text(f"{customer['full_name']} — {customer['phone_display']}")
                customer_results.clear()
                ui.timer(0.01, load_vehicles, once=True)

            async def load_vehicles() -> None:
                """Offer only the chosen customer's vehicles.

                Filtering by owner here is what stops a job being booked
                against the wrong person's car — the API refuses it too, but a
                list you cannot get wrong is better than an error you can.
                """
                vehicle_results.clear()
                customer = chosen.get("customer")
                if not customer:
                    return
                try:
                    payload = await authed_client().get(
                        f"/vehicles?limit=20&customer_id={customer['id']}"
                    )
                except ApiError as exc:
                    fail(str(exc))
                    return

                if not payload["items"]:
                    vehicle_hint.set_text("This customer has no vehicles registered.")
                    return
                vehicle_hint.set_text("")
                with vehicle_results:
                    for vehicle in payload["items"]:
                        ui.button(
                            f"{vehicle['registration_display']} — "
                            f"{vehicle['make']} {vehicle['model']}",
                            on_click=lambda v=vehicle: pick_vehicle(v),
                        ).props("flat align=left").classes("w-full justify-start text-base")

            def pick_vehicle(vehicle: dict[str, Any]) -> None:
                chosen["vehicle"] = vehicle
                vehicle_hint.set_text(f"Chosen: {vehicle['registration_display']}")
                vehicle_results.clear()

            async def load_reasons() -> None:
                """Fetch the reason wording from the API."""
                try:
                    reasons = await authed_client().get_list("/jobs/visit-reasons")
                except ApiError:
                    return
                chosen["reasons"] = reasons
                reason_select.set_options({r["value"]: r["label"] for r in reasons})

            async def submit() -> None:
                """Send the booking."""
                if not chosen.get("customer"):
                    fail("Choose a customer.")
                    return
                if not chosen.get("vehicle"):
                    fail("Choose the vehicle being booked in.")
                    return
                if not reason_select.value:
                    fail("Choose why it is in.")
                    return

                try:
                    await authed_client().post(
                        "/jobs",
                        {
                            "customer_id": chosen["customer"]["id"],
                            "vehicle_id": chosen["vehicle"]["id"],
                            "visit_reason": reason_select.value,
                            "description": detail.value.strip() or None,
                        },
                    )
                except ApiError as exc:
                    fail(str(exc))
                    return

                dialog.close()
                ui.notify("Booked in", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancel", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Book in", icon="save", on_click=submit).classes(TOUCH_BUTTON_CLASSES)

        dialog.open()
        ui.timer(0.1, load_reasons, once=True)
