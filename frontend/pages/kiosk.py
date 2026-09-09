"""Customer self-service kiosk.

A different audience from every other screen: someone standing at a tablet who
has never seen the software, is not signed in, and wants to be dealt with. So
it breaks the staff conventions deliberately —

* one question per screen, never a form with six fields;
* an on-screen numeric keypad, because a customer should not have to find a
  keyboard to type a phone number;
* very large targets and short sentences;
* a Start again button on every screen, because the recovery from any confusion
  at an unattended terminal is to begin afresh.

The flow ends at a confirmation. Creating the actual job request is Milestone 5,
and the final screen says so rather than pretending.
"""

from __future__ import annotations

import logging
from enum import Enum, auto
from typing import Any

from nicegui import ui

from frontend.api_client import ApiClient, ApiError
from frontend.components.tracking_link import render_tracking_qr
from frontend.config import get_frontend_settings
from frontend.theme import apply_theme

logger = logging.getLogger(__name__)

KIOSK_ROUTE = "/kiosk"

# Bigger than the staff buttons: this is used standing up, at arm's length,
# sometimes by someone holding car keys and a coffee.
_KEY_CLASSES = "text-3xl font-bold w-full h-20 rounded-xl"
_ACTION_CLASSES = "text-2xl font-bold px-10 py-6 rounded-2xl"
_PANEL_CLASSES = "w-full max-w-2xl p-10 rounded-3xl shadow-lg bg-white"

# A phone number long enough to be worth checking. Below this the customer is
# still typing, and offering a Continue button would just invite an error.
_MIN_DIGITS = 7

# The API's code for "I do not recognise this terminal", covering both an
# unknown token and a revoked one. Matched on the code rather than the message
# so the wording can change without silently disabling the handling.
_DEVICE_NOT_AUTHORISED = "device_not_authorised"


class Step(Enum):
    """Where the customer is in the flow."""

    PHONE = auto()
    NAME = auto()
    VEHICLE = auto()
    ADD_VEHICLE = auto()
    REASON = auto()
    DONE = auto()


def register() -> None:
    """Register the ``/kiosk`` route."""

    @ui.page(KIOSK_ROUTE)
    def kiosk_page() -> None:
        """Render the kiosk."""
        apply_theme()
        KioskScreen().build()


class KioskScreen:
    """One walk-up session at the terminal.

    All state is held here, in the server-side page instance, and thrown away
    when the session restarts. Nothing about the customer persists on the
    device between visits — the next person to walk up starts clean.
    """

    def __init__(self) -> None:
        settings = get_frontend_settings()
        token = settings.kiosk_token.get_secret_value() if settings.kiosk_token else None
        self._client = ApiClient(settings, device_token=token)
        self._configured = bool(token)
        self._rejected: str | None = None

        self._step = Step.PHONE
        self._digits = ""
        self._customer_id: str | None = None
        self._first_name: str | None = None
        self._vehicles: list[dict[str, Any]] = []
        self._chosen_vehicle: dict[str, Any] | None = None
        self._job: dict[str, Any] | None = None

        self._body: ui.column

    # --- Frame ------------------------------------------------------------

    def build(self) -> None:
        """Render the fixed chrome and the first step."""
        with ui.header().classes("items-center justify-between px-8 py-5"):
            ui.label("Welcome").classes("text-3xl font-bold")
            ui.button("Start again", icon="restart_alt", on_click=self._restart).props(
                "flat color=white"
            ).classes("text-lg")

        with ui.column().classes("w-full items-center p-8"):
            self._body = ui.column().classes("w-full items-center gap-6")

        self._render()

    def _is_device_rejected(self, exc: ApiError) -> bool:
        """Switch to the staff panel if the server disowned this terminal.

        Returns:
            True when the error was about the terminal rather than the input,
            in which case the screen has already been redrawn and the caller
            should simply return. Every step checks this, because the token is
            sent with every request and can be rejected at any of them — a
            database rebuilt midway through a customer's visit rejects the
            vehicle step just as readily as the first one.
        """
        if exc.code != _DEVICE_NOT_AUTHORISED:
            return False
        logger.error("Kiosk token rejected by the API: %s", exc)
        self._rejected = str(exc)
        self._render()
        return True

    def _restart(self) -> None:
        """Forget this customer entirely and go back to the first question."""
        self._step = Step.PHONE
        self._digits = ""
        self._customer_id = None
        self._first_name = None
        self._vehicles = []
        self._chosen_vehicle = None
        self._job = None
        self._render()

    def _render(self) -> None:
        """Draw the current step."""
        self._body.clear()
        with self._body:
            if not self._configured:
                self._render_unconfigured()
                return
            if self._rejected is not None:
                self._render_rejected()
                return
            match self._step:
                case Step.PHONE:
                    self._render_phone()
                case Step.NAME:
                    self._render_name()
                case Step.VEHICLE:
                    self._render_vehicle_choice()
                case Step.ADD_VEHICLE:
                    self._render_add_vehicle()
                case Step.REASON:
                    self._render_reason()
                case Step.DONE:
                    self._render_done()

    # --- Steps ------------------------------------------------------------

    def _render_unconfigured(self) -> None:
        """Explain, to staff rather than a customer, that setup is incomplete."""
        with ui.card().classes(_PANEL_CLASSES):
            ui.label("This terminal is not set up").classes("text-3xl font-bold mb-4")
            ui.label(
                "An owner needs to enrol it and set CARCRM_UI_KIOSK_TOKEN. "
                "Run: python -m backend.cli enrol-kiosk --name '…'"
            ).classes("text-lg")

    def _render_rejected(self) -> None:
        """Explain a rejected token to staff, and stop pestering the customer.

        A configured terminal whose token the server will not accept used to
        surface as "This terminal is not authorised" in small red text under the
        keypad — addressed to a customer, who can do nothing about it, and who
        would reasonably keep retyping their number. It is a staff problem and
        it now says so, on the whole screen, with the command that fixes it.
        """
        with ui.card().classes(_PANEL_CLASSES):
            # The server's own sentence is the heading rather than an extra line
            # under a heading of my own: "This terminal is not authorised"
            # beneath "This terminal is no longer authorised" said the same
            # thing twice and buried the part that helps. It also keeps the
            # distinction the API draws between an unknown token and a revoked
            # one, which want different responses from staff.
            ui.label(self._rejected or "This terminal is not authorised").classes(
                "text-3xl font-bold mb-6"
            )
            # True of both cases the heading can carry. Saying "its token does
            # not match any terminal" here was wrong for a revoked one, where
            # the token matches perfectly well and an owner switched it off.
            ui.label(
                "This happens when the database is reset or rebuilt after the "
                "token was issued, or when an owner revokes the terminal. "
                "Either way it needs enrolling again."
            ).classes("text-lg mb-6")
            ui.label("A member of staff can fix it by running:").classes("text-lg font-semibold")
            ui.label("./scripts/setup.sh").classes("text-lg font-mono mt-2")
            ui.label("scripts\\setup.cmd  (on Windows)").classes("text-lg font-mono mt-1")
            ui.label(
                "That re-enrols this terminal and updates .env. Then restart the "
                "application — the token is read once, at startup."
            ).classes("text-lg mt-4")

    def _render_phone(self) -> None:
        """Ask for a phone number, with a keypad to type it on."""
        with ui.card().classes(_PANEL_CLASSES):
            ui.label("What is your mobile number?").classes("text-3xl font-bold mb-2")
            ui.label("We use it to find your details.").classes("text-lg opacity-70 mb-6")

            entry = ui.label(self._digits or "—").classes(
                "text-4xl font-mono tracking-widest text-center w-full py-4 "
                "border-2 rounded-xl mb-6"
            )
            message = ui.label("").classes("text-xl text-red-700 font-semibold mb-4")

            def press(digit: str) -> None:
                if len(self._digits) < 15:
                    self._digits += digit
                    entry.set_text(self._digits)
                    message.set_text("")
                    continue_button.set_enabled(len(self._digits) >= _MIN_DIGITS)

            def backspace() -> None:
                self._digits = self._digits[:-1]
                entry.set_text(self._digits or "—")
                continue_button.set_enabled(len(self._digits) >= _MIN_DIGITS)

            with ui.grid(columns=3).classes("w-full gap-3"):
                for key in ("1", "2", "3", "4", "5", "6", "7", "8", "9"):
                    ui.button(key, on_click=lambda k=key: press(k)).classes(_KEY_CLASSES).props(
                        "outline"
                    )
                ui.button("0", on_click=lambda: press("0")).classes(_KEY_CLASSES).props("outline")
                ui.button("+", on_click=lambda: press("+")).classes(_KEY_CLASSES).props("outline")
                ui.button(icon="backspace", on_click=backspace).classes(_KEY_CLASSES).props(
                    "outline"
                )

            async def submit() -> None:
                """Ask the API whether we know this number."""
                continue_button.set_enabled(False)
                try:
                    result = await self._client.post("/kiosk/lookup", {"phone": self._digits})
                except ApiError as exc:
                    if self._is_device_rejected(exc):
                        return
                    message.set_text(str(exc))
                    continue_button.set_enabled(True)
                    return

                if result["known"]:
                    self._customer_id = result["customer_id"]
                    self._first_name = result["first_name"]
                    self._vehicles = result["vehicles"]
                    self._step = Step.VEHICLE
                else:
                    self._step = Step.NAME
                self._render()

            continue_button = ui.button("Continue", icon="arrow_forward", on_click=submit).classes(
                f"{_ACTION_CLASSES} w-full mt-6"
            )
            continue_button.set_enabled(len(self._digits) >= _MIN_DIGITS)

    def _render_name(self) -> None:
        """Ask a new customer for their name."""
        with ui.card().classes(_PANEL_CLASSES):
            ui.label("Welcome — what is your name?").classes("text-3xl font-bold mb-2")
            ui.label("We have not seen this number before.").classes("text-lg opacity-70 mb-6")

            name = ui.input("Your name").props("outlined autofocus").classes("w-full text-2xl")
            message = ui.label("").classes("text-xl text-red-700 font-semibold mt-4")

            async def submit() -> None:
                """Register the customer, then move on to their vehicle."""
                if not name.value.strip():
                    message.set_text("Please enter your name.")
                    return
                try:
                    customer = await self._client.post(
                        "/kiosk/customers",
                        {"phone": self._digits, "full_name": name.value.strip()},
                    )
                except ApiError as exc:
                    if self._is_device_rejected(exc):
                        return
                    message.set_text(str(exc))
                    return

                self._customer_id = customer["id"]
                self._first_name = customer["full_name"].split()[0]
                self._vehicles = []
                self._step = Step.ADD_VEHICLE
                self._render()

            name.on("keydown.enter", submit)
            ui.button("Continue", icon="arrow_forward", on_click=submit).classes(
                f"{_ACTION_CLASSES} w-full mt-6"
            )

    def _render_vehicle_choice(self) -> None:
        """Greet a returning customer and ask which car they have brought."""
        with ui.card().classes(_PANEL_CLASSES):
            ui.label(f"Hello, {self._first_name}").classes("text-3xl font-bold mb-2")

            if self._vehicles:
                ui.label("Which vehicle have you brought in?").classes("text-xl mb-6")
                for vehicle in self._vehicles:
                    with (
                        ui.button(on_click=lambda v=vehicle: self._choose(v))
                        .classes("w-full py-6 rounded-xl mb-3")
                        .props("outline")
                    ):
                        with ui.column().classes("items-start gap-1"):
                            ui.label(vehicle["registration_display"]).classes(
                                "text-2xl font-bold tracking-wide"
                            )
                            ui.label(vehicle["description"]).classes("text-lg opacity-80")
            else:
                ui.label("We do not have a vehicle on file for you yet.").classes("text-xl mb-6")

            ui.button("A different vehicle", icon="add", on_click=self._go_to_add_vehicle).classes(
                f"{_ACTION_CLASSES} w-full mt-4"
            ).props("outline")

    def _go_to_add_vehicle(self) -> None:
        self._step = Step.ADD_VEHICLE
        self._render()

    def _choose(self, vehicle: dict[str, Any]) -> None:
        self._chosen_vehicle = vehicle
        self._step = Step.REASON
        self._render()

    def _render_add_vehicle(self) -> None:
        """Ask for the minimum needed to identify a car."""
        with ui.card().classes(_PANEL_CLASSES):
            ui.label("Tell us about your vehicle").classes("text-3xl font-bold mb-6")

            registration = (
                ui.input("Registration")
                .props("outlined autofocus")
                .classes("w-full text-2xl uppercase")
            )
            make = ui.input("Make, e.g. Ford").props("outlined").classes("w-full text-2xl mt-4")
            model = ui.input("Model, e.g. Focus").props("outlined").classes("w-full text-2xl mt-4")
            message = ui.label("").classes("text-xl text-red-700 font-semibold mt-4")

            async def submit() -> None:
                """Add the vehicle and finish."""
                if not registration.value.strip():
                    message.set_text("Please enter your registration number.")
                    return
                if not make.value.strip() or not model.value.strip():
                    message.set_text("Please enter the make and model.")
                    return

                try:
                    vehicle = await self._client.post(
                        "/kiosk/vehicles",
                        {
                            "customer_id": self._customer_id,
                            "registration": registration.value.strip(),
                            "make": make.value.strip(),
                            "model": model.value.strip(),
                        },
                    )
                except ApiError as exc:
                    if self._is_device_rejected(exc):
                        return
                    # A plate already on file usually means the customer is at
                    # the wrong record, so the API's message is shown as-is.
                    message.set_text(str(exc))
                    return

                self._chosen_vehicle = {
                    "id": vehicle["id"],
                    "registration_display": vehicle["registration_display"],
                    "description": f"{vehicle['make']} {vehicle['model']}",
                }
                self._step = Step.REASON
                self._render()

            ui.button("Continue", icon="arrow_forward", on_click=submit).classes(
                f"{_ACTION_CLASSES} w-full mt-6"
            )
            if self._vehicles:
                ui.button("Back", icon="arrow_back", on_click=self._back_to_vehicles).classes(
                    "text-lg mt-3 w-full"
                ).props("flat")

    def _back_to_vehicles(self) -> None:
        self._step = Step.VEHICLE
        self._render()

    def _render_reason(self) -> None:
        """Ask what the customer needs doing, then book the vehicle in."""
        vehicle = self._chosen_vehicle or {}
        with ui.card().classes(_PANEL_CLASSES):
            ui.label("What do you need doing?").classes("text-3xl font-bold mb-2")
            ui.label(
                f"For your {vehicle.get('description', 'vehicle')} "
                f"({vehicle.get('registration_display', '')})."
            ).classes("text-lg opacity-70 mb-6")

            options = ui.column().classes("w-full gap-3")
            message = ui.label("").classes("text-xl text-red-700 font-semibold mt-4")

            # "Something else" needs the customer to say what, so the box only
            # appears once that reason is chosen.
            detail = (
                ui.textarea("Tell us a little more")
                .props("outlined")
                .classes("w-full text-xl mt-4")
            )
            detail.set_visibility(False)

            async def submit(reason: dict[str, Any]) -> None:
                """Send the job request."""
                if reason["requires_description"] and not detail.value.strip():
                    detail.set_visibility(True)
                    message.set_text("Please tell us a little more.")
                    return

                body: dict[str, Any] = {
                    "vehicle_id": vehicle.get("id"),
                    "visit_reason": reason["value"],
                    "description": detail.value.strip() or None,
                }
                try:
                    self._job = await self._client.post("/kiosk/jobs", body)
                except ApiError as exc:
                    if self._is_device_rejected(exc):
                        return
                    message.set_text(str(exc))
                    return

                self._step = Step.DONE
                self._render()

            # Holds the reason awaiting a description. A plain variable would
            # be rebound inside the closure rather than shared with it.
            selected: dict[str, Any] = {}

            async def confirm_selected() -> None:
                """Submit the reason that is waiting on a description."""
                if selected:
                    await submit(selected)

            async def choose(reason: dict[str, Any]) -> None:
                """Reveal the detail box for reasons that need it, or submit now."""
                if reason["requires_description"]:
                    selected.clear()
                    selected.update(reason)
                    detail.set_visibility(True)
                    confirm.set_visibility(True)
                    message.set_text("")
                    return
                await submit(reason)

            confirm = ui.button(
                "Continue", icon="arrow_forward", on_click=confirm_selected
            ).classes(f"{_ACTION_CLASSES} w-full mt-4")
            confirm.set_visibility(False)

            async def load() -> None:
                """Fetch the reasons from the API so the wording stays in one place."""
                try:
                    reasons = await self._client.get_list("/kiosk/visit-reasons")
                except ApiError as exc:
                    if self._is_device_rejected(exc):
                        return
                    message.set_text(str(exc))
                    return
                options.clear()
                with options:
                    for reason in reasons:
                        ui.button(reason["label"], on_click=lambda r=reason: choose(r)).classes(
                            "w-full py-6 rounded-xl text-xl"
                        ).props("outline")

            ui.timer(0.1, load, once=True)

    @staticmethod
    def _render_tracking(job: dict[str, Any]) -> None:
        """Offer the customer a way to follow the job from their phone.

        The one moment the token can be handed over without an SMS: they are
        standing in front of the screen. A QR because nobody is going to type
        forty characters, and the token is only ever shown here — it cannot be
        fetched again, so a customer who does not photograph it now asks
        reception for a new link later.
        """
        token = job.get("tracking_token")
        if not token:
            return

        ui.separator().classes("my-6")
        ui.label("Follow your repair").classes("text-lg text-center font-semibold")
        ui.label("Scan this with your phone to see how your vehicle is getting on.").classes(
            "text-base text-center opacity-70 mb-4"
        )
        render_tracking_qr(token, scale=5, show_url=False)

    def _render_done(self) -> None:
        """Confirm, and hand over to a human."""
        vehicle = self._chosen_vehicle or {}
        with ui.card().classes(_PANEL_CLASSES):
            ui.icon("check_circle", size="5rem").classes("text-green-700 self-center")
            ui.label(f"Thank you, {self._first_name}").classes(
                "text-3xl font-bold text-center mt-4"
            )
            ui.label(
                f"We have your {vehicle.get('description', 'vehicle')} "
                f"({vehicle.get('registration_display', '')})."
            ).classes("text-xl text-center mt-2")
            if self._job:
                ui.label("Your job number").classes("text-lg text-center mt-6 opacity-70")
                # The reference is what the customer quotes on the phone, so it
                # is the largest thing on the screen after the tick.
                ui.label(self._job["reference"]).classes(
                    "text-5xl font-bold font-mono text-center tracking-wider"
                )
                ui.label(self._job["visit_reason_label"]).classes(
                    "text-lg text-center mt-2 opacity-70"
                )
                self._render_tracking(self._job)
            ui.label("Please take a seat — someone will be with you shortly.").classes(
                "text-xl text-center mt-6 opacity-80"
            )
            ui.button("Finish", icon="done", on_click=self._restart).classes(
                f"{_ACTION_CLASSES} w-full mt-8"
            )
