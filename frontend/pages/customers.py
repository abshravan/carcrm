"""Customer management screen.

Reception's daily tool: find a customer fast, or register a new one. Designed
for a counter touchscreen — search is the first thing on the page, results are
rows big enough to tap, and the register form is a dialog so finding and adding
are the same screen.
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

CUSTOMERS_ROUTE = "/customers"

# Roles allowed to change records. Read access is wider, so the page still
# renders for a technician — the write controls simply do not appear.
_EDITOR_ROLES = frozenset({"reception", "advisor", "owner"})

_PAGE_SIZE = 25


def register() -> None:
    """Register the ``/customers`` route."""

    @ui.page(CUSTOMERS_ROUTE)
    def customers_page() -> None:
        """Render the customer search and registration screen."""
        if not require_login():
            return
        with page_shell(get_frontend_settings().title, "Customers"):
            CustomerScreen().build()


class CustomerScreen:
    """Holds the widgets and state for one rendering of the page.

    A class rather than closures because the handlers share four pieces of
    state (search term, offset, total, the results container) and threading
    those through nested functions reads worse than naming them once.
    """

    def __init__(self) -> None:
        self._may_edit = str((current_user() or {}).get("role", "")) in _EDITOR_ROLES
        self._term = ""
        self._offset = 0
        self._total = 0
        self._results: ui.column
        self._summary: ui.label
        self._search_input: ui.input

    def build(self) -> None:
        """Construct the page."""
        self._build_search_card()
        self._build_results_card()
        ui.timer(0.1, self.reload, once=True)

    # --- Layout ----------------------------------------------------------

    def _build_search_card(self) -> None:
        with ui.card().classes(CARD_CLASSES):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Customers").classes("text-2xl font-bold")
                if self._may_edit:
                    ui.button(
                        "New customer", icon="person_add", on_click=self._open_create_dialog
                    ).classes(TOUCH_BUTTON_CLASSES)

            self._search_input = (
                ui.input(
                    "Search by name, phone or email",
                    on_change=self._on_search_change,
                )
                .props("outlined clearable inputmode=search")
                .classes("w-full text-lg mt-4")
            )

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
            payload = await authed_client().get(f"/customers{params}")
        except ApiError as exc:
            self._results.clear()
            self._summary.set_text("")
            with self._results:
                ui.label(f"Could not load customers — {exc}").classes("text-red-700 font-semibold")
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
                    f"No customer matches “{self._term}”."
                    if self._term
                    else "No customers registered yet."
                )
                ui.label(message).classes("text-lg opacity-70 py-6")
            return

        shown_to = min(self._offset + _PAGE_SIZE, self._total)
        self._summary.set_text(f"Showing {self._offset + 1}–{shown_to} of {self._total}")

        with self._results:
            for customer in items:
                self._render_row(customer)

    def _render_row(self, customer: dict[str, Any]) -> None:
        """Render one tappable customer row."""
        with ui.card().classes("w-full p-4 flex-row items-center justify-between"):
            with ui.column().classes("gap-1"):
                name = ui.label(customer["full_name"]).classes("text-lg font-semibold")
                if not customer["is_active"]:
                    name.classes(add="line-through opacity-60")
                    ui.badge("ARCHIVED").props("color=grey")
                ui.label(customer["phone_display"]).classes("text-base opacity-80")
                if customer["email"]:
                    ui.label(customer["email"]).classes("text-sm opacity-60")

            if self._may_edit:
                with ui.row().classes("gap-2"):
                    ui.button(
                        icon="edit", on_click=lambda c=customer: self._open_edit_dialog(c)
                    ).props("flat round").tooltip("Edit")
                    if customer["is_active"]:
                        ui.button(
                            icon="archive", on_click=lambda c=customer: self._archive(c)
                        ).props("flat round color=negative").tooltip("Archive")
                    else:
                        ui.button(
                            icon="unarchive", on_click=lambda c=customer: self._restore(c)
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

    async def _archive(self, customer: dict[str, Any]) -> None:
        await self._act(f"/customers/{customer['id']}/archive", f"Archived {customer['full_name']}")

    async def _restore(self, customer: dict[str, Any]) -> None:
        await self._act(f"/customers/{customer['id']}/restore", f"Restored {customer['full_name']}")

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
        """Open the registration form."""
        self._open_form_dialog(title="New customer", customer=None)

    def _open_edit_dialog(self, customer: dict[str, Any]) -> None:
        """Open the edit form for ``customer``."""
        self._open_form_dialog(title="Edit customer", customer=customer)

    def _open_form_dialog(self, *, title: str, customer: dict[str, Any] | None) -> None:
        """Build and show the shared create/edit form.

        One form for both: the fields and validation are identical, and the
        only difference is where it posts.
        """
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-xl p-6"):
            ui.label(title).classes("text-xl font-bold mb-4")

            name = (
                ui.input("Full name", value=(customer or {}).get("full_name", ""))
                .props("outlined autofocus")
                .classes("w-full text-lg")
            )
            phone = (
                ui.input("Phone number", value=(customer or {}).get("phone", ""))
                .props("outlined inputmode=tel")
                .classes("w-full text-lg mt-3")
            )
            email = (
                ui.input("Email (optional)", value=(customer or {}).get("email") or "")
                .props("outlined inputmode=email")
                .classes("w-full text-lg mt-3")
            )
            notes = (
                ui.textarea("Notes (optional)", value=(customer or {}).get("notes") or "")
                .props("outlined")
                .classes("w-full text-lg mt-3")
            )

            error = ui.label("").classes("text-red-700 font-semibold mt-3").style("display: none")

            async def submit() -> None:
                """Validate locally, then send to the API."""
                if not name.value.strip() or not phone.value.strip():
                    error.set_text("A name and a phone number are required.")
                    error.style("display: block")
                    return

                body: dict[str, Any] = {
                    "full_name": name.value.strip(),
                    "phone": phone.value.strip(),
                    "email": email.value.strip() or None,
                    "notes": notes.value.strip() or None,
                }

                try:
                    if customer is None:
                        await authed_client().post("/customers", body)
                    else:
                        await authed_client().patch(f"/customers/{customer['id']}", body)
                except ApiError as exc:
                    # The API's message names the clashing customer on a
                    # duplicate, which is what reception needs to see.
                    error.set_text(str(exc))
                    error.style("display: block")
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
