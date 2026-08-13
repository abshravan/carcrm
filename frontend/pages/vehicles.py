"""Vehicle management screen.

Same shape as the customer screen — search first, big rows, one dialog for both
create and edit — because reception moves between them constantly and a second
interaction model would be a second thing to learn.

The difference: registering a vehicle needs an owner, so the dialog carries a
search-and-tap customer picker.
"""

from __future__ import annotations

import logging
from typing import Any

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.session import authed_client, current_user, require_login
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

VEHICLES_ROUTE = "/vehicles"

_EDITOR_ROLES = frozenset({"reception", "advisor", "owner"})
_PAGE_SIZE = 25


def register() -> None:
    """Register the ``/vehicles`` route."""

    @ui.page(VEHICLES_ROUTE)
    def vehicles_page() -> None:
        """Render the vehicle search and registration screen."""
        if not require_login():
            return
        with page_shell(get_frontend_settings().title, "Vehicles"):
            VehicleScreen().build()


class VehicleScreen:
    """Holds the widgets and state for one rendering of the page."""

    def __init__(self) -> None:
        self._may_edit = str((current_user() or {}).get("role", "")) in _EDITOR_ROLES
        self._term = ""
        self._offset = 0
        self._total = 0
        self._results: ui.column
        self._summary: ui.label

    def build(self) -> None:
        """Construct the page."""
        self._build_search_card()
        self._build_results_card()
        ui.timer(0.1, self.reload, once=True)

    # --- Layout ----------------------------------------------------------

    def _build_search_card(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Vehicles").classes("text-2xl font-bold")
                if self._may_edit:
                    ui.button(
                        "New vehicle", icon="directions_car", on_click=self._open_create_dialog
                    ).classes(TOUCH_BUTTON_CLASSES)

            ui.input(
                "Search by plate, make, model or owner",
                on_change=self._on_search_change,
            ).props("outlined clearable inputmode=search").classes("w-full text-lg mt-4")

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

        try:
            payload = await authed_client().get(f"/vehicles{params}")
        except ApiError as exc:
            self._results.clear()
            self._summary.set_text("")
            with self._results:
                ui.label(f"Could not load vehicles — {exc}").classes("text-red-700 font-semibold")
            return

        self._total = payload["meta"]["total"]
        self._render_rows(payload["items"])

    def _render_rows(self, items: list[dict[str, Any]]) -> None:
        """Replace the results list with ``items``."""
        self._results.clear()

        if not self._total:
            self._summary.set_text("")
            with self._results:
                message = (
                    f"No vehicle matches “{self._term}”."
                    if self._term
                    else "No vehicles registered yet."
                )
                ui.label(message).classes("text-lg opacity-70 py-6")
            return

        shown_to = min(self._offset + _PAGE_SIZE, self._total)
        self._summary.set_text(f"Showing {self._offset + 1}–{shown_to} of {self._total}")

        with self._results:
            for vehicle in items:
                self._render_row(vehicle)

    def _render_row(self, vehicle: dict[str, Any]) -> None:
        """Render one vehicle row."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                with ui.row().classes("items-center gap-3"):
                    # The plate is the identifier staff read off the car, so it
                    # leads the row and is styled to look like one.
                    plate = ui.label(vehicle["registration_display"]).classes(
                        "text-lg font-bold tracking-wide px-2 py-1 rounded bg-yellow-300"
                    )
                    if not vehicle["is_active"]:
                        plate.classes(add="opacity-50")
                        ui.badge("ARCHIVED").props("color=grey")
                ui.label(f"{vehicle['make']} {vehicle['model']}").classes("text-base")
                details = [str(vehicle[key]) for key in ("colour", "year") if vehicle[key]]
                if details:
                    ui.label(" · ".join(details)).classes("text-sm opacity-60")
                ui.label(f"Owner: {vehicle['customer']['full_name']}").classes("text-sm opacity-80")

            if self._may_edit:
                with ui.row().classes("gap-2"):
                    ui.button(
                        icon="edit", on_click=lambda v=vehicle: self._open_edit_dialog(v)
                    ).props("flat round").tooltip("Edit")
                    if vehicle["is_active"]:
                        ui.button(
                            icon="archive", on_click=lambda v=vehicle: self._archive(v)
                        ).props("flat round color=negative").tooltip("Archive")
                    else:
                        ui.button(
                            icon="unarchive", on_click=lambda v=vehicle: self._restore(v)
                        ).props("flat round color=positive").tooltip("Restore")

    # --- Handlers --------------------------------------------------------

    async def _on_search_change(self, event: Any) -> None:
        """Re-run the search, resetting to the first page."""
        self._term = (event.value or "").strip()
        self._offset = 0
        await self.reload()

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

    async def _archive(self, vehicle: dict[str, Any]) -> None:
        await self._act(
            f"/vehicles/{vehicle['id']}/archive", f"Archived {vehicle['registration_display']}"
        )

    async def _restore(self, vehicle: dict[str, Any]) -> None:
        await self._act(
            f"/vehicles/{vehicle['id']}/restore", f"Restored {vehicle['registration_display']}"
        )

    async def _act(self, path: str, success_message: str) -> None:
        """POST to ``path``, notify, and refresh the list."""
        try:
            await authed_client().post(path)
        except ApiError as exc:
            ui.notify(str(exc), type="negative")
            return
        ui.notify(success_message, type="positive")
        await self.reload()

    # --- Dialogs ---------------------------------------------------------

    def _open_create_dialog(self) -> None:
        self._open_form_dialog(title="New vehicle", vehicle=None)

    def _open_edit_dialog(self, vehicle: dict[str, Any]) -> None:
        self._open_form_dialog(title="Edit vehicle", vehicle=vehicle)

    def _open_form_dialog(self, *, title: str, vehicle: dict[str, Any] | None) -> None:
        """Build and show the shared create/edit form."""
        existing_owner = (vehicle or {}).get("customer") or {}

        with ui.dialog() as dialog, ui.card().classes("w-full max-w-xl p-6"):
            ui.label(title).classes("text-xl font-bold mb-4")

            registration = (
                ui.input("Registration", value=(vehicle or {}).get("registration_display", ""))
                .props("outlined autofocus")
                .classes("w-full text-lg")
            )

            # Owner picker: a search box over tappable rows, not a combobox.
            #
            # A filtering ``ui.select`` looked tidier but was wrong: typing a
            # name did not reliably narrow what keyboard selection landed on,
            # so a vehicle could be saved against the customer above the one
            # you searched for. Picking the wrong owner is a silent, serious
            # data error, and a list you tap cannot make it. It also suits a
            # counter touchscreen better — one tap, no dropdown.
            owner = _OwnerPicker(existing_owner or None)
            owner.build()

            with ui.row().classes("w-full gap-3 mt-3"):
                make = (
                    ui.input("Make", value=(vehicle or {}).get("make", ""))
                    .props("outlined")
                    .classes("flex-1 text-lg")
                )
                model = (
                    ui.input("Model", value=(vehicle or {}).get("model", ""))
                    .props("outlined")
                    .classes("flex-1 text-lg")
                )

            with ui.row().classes("w-full gap-3 mt-3"):
                colour = (
                    ui.input("Colour", value=(vehicle or {}).get("colour") or "")
                    .props("outlined")
                    .classes("flex-1 text-lg")
                )
                year = (
                    ui.number("Year", value=(vehicle or {}).get("year"), format="%d")
                    .props("outlined")
                    .classes("flex-1 text-lg")
                )

            vin = (
                ui.input("VIN (optional)", value=(vehicle or {}).get("vin") or "")
                .props("outlined")
                .classes("w-full text-lg mt-3")
            )
            notes = (
                ui.textarea("Notes (optional)", value=(vehicle or {}).get("notes") or "")
                .props("outlined")
                .classes("w-full text-lg mt-3")
            )

            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            def fail(message: str) -> None:
                error.set_text(message)
                error.style("display: block")

            async def submit() -> None:
                """Validate locally, then send to the API."""
                if not registration.value.strip():
                    fail("A registration number is required.")
                    return
                if not owner.selected_id:
                    fail("Choose the owner. Search by name or phone number.")
                    return
                if not make.value.strip() or not model.value.strip():
                    fail("Make and model are required.")
                    return

                body: dict[str, Any] = {
                    "registration": registration.value.strip(),
                    "customer_id": owner.selected_id,
                    "make": make.value.strip(),
                    "model": model.value.strip(),
                    "colour": colour.value.strip() or None,
                    "year": int(year.value) if year.value else None,
                    "vin": vin.value.strip() or None,
                    "notes": notes.value.strip() or None,
                }

                try:
                    if vehicle is None:
                        await authed_client().post("/vehicles", body)
                    else:
                        await authed_client().patch(f"/vehicles/{vehicle['id']}", body)
                except ApiError as exc:
                    # The API names the current keeper on a duplicate plate,
                    # which is what reception needs in order to act.
                    fail(str(exc))
                    return

                dialog.close()
                ui.notify("Saved", type="positive")
                await self.reload()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancel", on_click=dialog.close).classes(TOUCH_BUTTON_CLASSES).props(
                    "outline"
                )
                ui.button("Save", icon="save", on_click=submit).classes(TOUCH_BUTTON_CLASSES)

        dialog.open()


class _OwnerPicker:
    """Search-and-tap customer chooser used inside the vehicle dialog.

    Deliberately not a dropdown: see the note at its call site. The selected
    customer is held here rather than read back out of a widget, so the caller
    cannot mistake "what is displayed" for "what was chosen".
    """

    _MAX_RESULTS = 6

    def __init__(self, current: dict[str, Any] | None) -> None:
        self.selected_id: str | None = (current or {}).get("id")
        self._current = current
        self._chosen_label: ui.label
        self._results: ui.column

    def build(self) -> None:
        """Render the picker."""
        with ui.column().classes("w-full gap-2 mt-4"):
            ui.label("Owner").classes("text-sm opacity-70")
            self._chosen_label = ui.label(self._describe(self._current)).classes(
                "text-lg font-semibold"
            )
            ui.input("Find owner by name or phone", on_change=self._search).props(
                "outlined clearable inputmode=search"
            ).classes("w-full text-lg")
            self._results = ui.column().classes("w-full gap-1")

    @staticmethod
    def _describe(customer: dict[str, Any] | None) -> str:
        """Return the line shown for the current selection."""
        if not customer:
            return "No owner chosen"
        phone = customer.get("phone_display") or customer.get("phone", "")
        return f"{customer['full_name']} — {phone}" if phone else str(customer["full_name"])

    async def _search(self, event: Any) -> None:
        """Show customers matching what has been typed."""
        term = (event.value or "").strip()
        self._results.clear()
        if not term:
            return

        try:
            payload = await authed_client().get(
                f"/customers?limit={self._MAX_RESULTS}&search={term}"
            )
        except ApiError as exc:
            with self._results:
                ui.label(str(exc)).classes("text-red-700")
            return

        items = payload["items"]
        with self._results:
            if not items:
                ui.label(f"No customer matches “{term}”.").classes("text-sm opacity-70")
                return
            for customer in items:
                ui.button(
                    self._describe(customer),
                    on_click=lambda c=customer: self._choose(c),
                ).props("flat align=left").classes("w-full justify-start text-base")

    def _choose(self, customer: dict[str, Any]) -> None:
        """Record the tapped customer as the owner."""
        self.selected_id = customer["id"]
        self._chosen_label.set_text(self._describe(customer))
        self._results.clear()
