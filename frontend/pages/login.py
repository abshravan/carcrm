"""Staff sign-in page.

Touchscreen-first: two large fields, one large button, and Enter submits from
either field so a keyboard user never has to reach for the mouse.
"""

from __future__ import annotations

import logging

from nicegui import ui

from frontend.api_client import ApiError
from frontend.components.layout import page_shell
from frontend.config import get_frontend_settings
from frontend.session import authed_client, is_authenticated, store_session
from frontend.theme import CARD_CLASSES, TOUCH_BUTTON_CLASSES

logger = logging.getLogger(__name__)

HOME_ROUTE = "/"


def register() -> None:
    """Register the ``/login`` route."""

    @ui.page("/login")
    def login_page() -> None:
        """Render the sign-in form."""
        if is_authenticated():
            ui.navigate.to(HOME_ROUTE)
            return

        with page_shell(get_frontend_settings().title, "Staff sign-in"):
            _render_form()


def _render_form() -> None:
    """Build the credential form and its submit handler."""
    with ui.card().classes(CARD_CLASSES):
        ui.label("Sign in").classes("text-2xl font-bold mb-6")

        email = (
            ui.input("Email").props("outlined autofocus inputmode=email").classes("w-full text-lg")
        )
        password = (
            ui.input("Password", password=True, password_toggle_button=True)
            .props("outlined")
            .classes("w-full text-lg mt-4")
        )

        error = ui.label("").classes("text-red-700 font-semibold mt-4").style("display: none")

        async def submit() -> None:
            """Validate input, call the API, and store the session."""
            error.style("display: none")

            if not email.value or not password.value:
                _show(error, "Enter both your email and password.")
                return

            button.disable()
            button.props("loading")
            try:
                response = await authed_client().post(
                    "/auth/login",
                    {"email": email.value.strip(), "password": password.value},
                )
            except ApiError as exc:
                # The API's message is shown as-is; it is deliberately vague
                # about whether the address or the password was wrong.
                _show(error, str(exc))
                password.value = ""
                return
            finally:
                button.props(remove="loading")
                button.enable()

            store_session(response)
            ui.navigate.to(HOME_ROUTE)

        email.on("keydown.enter", submit)
        password.on("keydown.enter", submit)

        button = ui.button("Sign in", icon="login", on_click=submit).classes(
            f"{TOUCH_BUTTON_CLASSES} w-full mt-6"
        )


def _show(label: ui.label, message: str) -> None:
    """Reveal an error label with ``message``."""
    label.set_text(message)
    label.style("display: block")
