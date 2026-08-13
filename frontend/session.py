"""Browser-session helpers.

Tokens live in NiceGUI's ``app.storage.user``, which is a server-side store
keyed by a signed cookie. The access token therefore never reaches JavaScript,
so a cross-site scripting bug cannot read it — the trade-off is that sessions
are tied to this UI process, which is acceptable for a single-workshop deploy.
"""

from __future__ import annotations

import logging
from typing import Any

from nicegui import app, ui

from frontend.api_client import ApiClient, ApiError
from frontend.config import get_frontend_settings

logger = logging.getLogger(__name__)

_ACCESS_TOKEN = "access_token"
_REFRESH_TOKEN = "refresh_token"
_USER = "user"

LOGIN_ROUTE = "/login"
HOME_ROUTE = "/"


def store_session(login_response: dict[str, Any]) -> None:
    """Persist the tokens and user returned by ``POST /auth/login``."""
    app.storage.user[_ACCESS_TOKEN] = login_response["access_token"]
    app.storage.user[_REFRESH_TOKEN] = login_response["refresh_token"]
    app.storage.user[_USER] = login_response["user"]


def clear_session() -> None:
    """Forget the current session."""
    for key in (_ACCESS_TOKEN, _REFRESH_TOKEN, _USER):
        app.storage.user.pop(key, None)


def current_user() -> dict[str, Any] | None:
    """Return the signed-in user, or ``None``."""
    user: dict[str, Any] | None = app.storage.user.get(_USER)
    return user


def access_token() -> str | None:
    """Return the stored access token, or ``None``."""
    token: str | None = app.storage.user.get(_ACCESS_TOKEN)
    return token


def is_authenticated() -> bool:
    """Return ``True`` when a session is present.

    Presence, not validity: the token may still be rejected by the API. Guards
    use this to avoid rendering a page that is certain to fail, and the API
    remains the authority on whether a request is allowed.
    """
    return access_token() is not None


def authed_client() -> ApiClient:
    """Return an API client carrying the current access token."""
    return ApiClient(get_frontend_settings(), access_token())


def require_login() -> bool:
    """Redirect to the login page when no session exists.

    Returns:
        ``True`` when the caller may render the page.
    """
    if not is_authenticated():
        ui.navigate.to(LOGIN_ROUTE)
        return False
    return True


def require_role(*roles: str) -> bool:
    """Redirect away from a page this role has no business on.

    Presentation only — the API enforces the same rules independently, and it
    is the authority. This exists so nobody is shown a screen written for
    somebody else's job: a technician reading "Awaiting you" above reception's
    queue is a screen lying about whose work it is.

    Returns:
        ``True`` when the caller may render the page.
    """
    if not require_login():
        return False
    if str((current_user() or {}).get("role", "")) not in roles:
        ui.navigate.to(HOME_ROUTE)
        return False
    return True


async def logout() -> None:
    """Revoke the refresh token server-side, then clear the local session."""
    refresh_token = app.storage.user.get(_REFRESH_TOKEN)
    if refresh_token:
        try:
            await authed_client().post("/auth/logout", {"refresh_token": refresh_token})
        except ApiError as exc:
            # The local session is cleared regardless: a user pressing "sign
            # out" on a kiosk must not stay signed in because the API blipped.
            logger.warning("Server-side logout failed: %s", exc)

    clear_session()
    ui.navigate.to(LOGIN_ROUTE)
