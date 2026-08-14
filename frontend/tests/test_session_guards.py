"""Tests for the page guards.

These are the first frontend tests in the project, and they exist for a narrow
reason: :func:`require_role` decides what a signed-in member of staff is shown,
and getting it wrong is silent. A technician landing on reception's worklist
does not raise anything — the page simply renders somebody else's job.

The guards are deliberately *presentation only*. The API enforces the same
rules independently and is the authority; nothing here is a security control,
so nothing here is tested as one.

NiceGUI's ``app`` and ``ui`` are module-level imports in
:mod:`frontend.session`, so they are substituted directly rather than through a
browser: the branch under test is a dictionary lookup and a redirect, and
starting a server to exercise it would test NiceGUI, not this code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from frontend import session
from frontend.pages import home
from frontend.pages.reception import DASHBOARD_ROLES
from frontend.pages.technician import TECHNICIAN_ROLES
from frontend.pages.workshop import WORKSHOP_ROLES


class _Storage:
    """Stand-in for ``app.storage``, holding one user dictionary."""

    def __init__(self, user: dict[str, Any]) -> None:
        self.user = user


class _App:
    """Stand-in for NiceGUI's ``app``."""

    def __init__(self, user: dict[str, Any]) -> None:
        self.storage = _Storage(user)


class _Navigation:
    """Records where the guard sent the visitor."""

    def __init__(self) -> None:
        self.destination: str | None = None

    def to(self, target: str) -> None:
        """Record a redirect."""
        self.destination = target


class _Ui:
    """Stand-in for NiceGUI's ``ui``, exposing only ``navigate``."""

    def __init__(self) -> None:
        self.navigate = _Navigation()


@pytest.fixture
def navigation(monkeypatch: pytest.MonkeyPatch) -> _Navigation:
    """Substitute ``ui`` and return the recorder for redirects."""
    fake = _Ui()
    monkeypatch.setattr(session, "ui", fake)
    return fake.navigate


def _sign_in(monkeypatch: pytest.MonkeyPatch, role: str) -> None:
    """Put a signed-in user of ``role`` into the fake session store."""
    monkeypatch.setattr(
        session,
        "app",
        _App({"access_token": "a-token", "user": {"role": role, "full_name": "Test User"}}),
    )


def _sign_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty the fake session store."""
    monkeypatch.setattr(session, "app", _App({}))


class TestRequireLogin:
    """Anonymous visitors are sent to sign in."""

    def test_a_signed_in_user_may_render(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation
    ) -> None:
        """A session present means the page renders and nothing redirects."""
        _sign_in(monkeypatch, "reception")

        assert session.require_login() is True
        assert navigation.destination is None

    def test_an_anonymous_visitor_is_sent_to_login(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation
    ) -> None:
        """No session means the caller must not render."""
        _sign_out(monkeypatch)

        assert session.require_login() is False
        assert navigation.destination == session.LOGIN_ROUTE


class TestRequireRole:
    """Only the roles a screen was written for reach it."""

    @pytest.mark.parametrize("role", ["reception", "advisor", "owner"])
    def test_an_allowed_role_may_render(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation, role: str
    ) -> None:
        """Every listed role renders the page."""
        _sign_in(monkeypatch, role)

        assert session.require_role("reception", "advisor", "owner") is True
        assert navigation.destination is None

    def test_a_wrong_role_is_sent_home_not_to_login(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation
    ) -> None:
        """A technician is signed in, so bouncing them to login would be a lie.

        The distinction matters: "sign in" tells someone their session expired.
        The truth is that they are signed in perfectly well and this screen is
        not theirs, so home is the honest destination.
        """
        _sign_in(monkeypatch, "technician")

        assert session.require_role("reception", "advisor", "owner") is False
        assert navigation.destination == session.HOME_ROUTE

    def test_login_is_checked_before_role(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation
    ) -> None:
        """An anonymous visitor goes to login, not home.

        Sending them home would show a sign-in prompt one click further away
        for no reason.
        """
        _sign_out(monkeypatch)

        assert session.require_role("reception") is False
        assert navigation.destination == session.LOGIN_ROUTE

    def test_a_user_with_no_role_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, navigation: _Navigation
    ) -> None:
        """A malformed session must fail closed rather than render the page."""
        monkeypatch.setattr(session, "app", _App({"access_token": "a-token", "user": {}}))

        assert session.require_role("reception") is False
        assert navigation.destination == session.HOME_ROUTE


class TestScreenRoles:
    """The landing page and each route must agree on who gets which screen."""

    def test_the_reception_dashboard_is_not_offered_to_technicians(self) -> None:
        """The list the route guards on excludes the role it is not written for."""
        assert "technician" not in DASHBOARD_ROLES
        assert set(DASHBOARD_ROLES) == {"reception", "advisor", "owner"}

    def test_the_workshop_is_advisors_and_owners(self) -> None:
        """Reception takes vehicles in; giving the work out is a different call."""
        assert set(WORKSHOP_ROLES) == {"advisor", "owner"}
        assert "reception" not in WORKSHOP_ROLES

    def test_my_work_is_technicians_only(self) -> None:
        """The page is one person's bench.

        An owner or advisor has no assignments, so offering it to them would be
        an empty screen with a misleading name. They get the workshop dashboard,
        which shows everybody's.
        """
        assert set(TECHNICIAN_ROLES) == {"technician"}

    def test_no_role_is_offered_two_screens_written_for_someone_else(self) -> None:
        """Each screen speaks to one job. Technicians get exactly one of them."""
        assert "technician" not in set(DASHBOARD_ROLES) | set(WORKSHOP_ROLES)
        assert not set(TECHNICIAN_ROLES) & (set(DASHBOARD_ROLES) | set(WORKSHOP_ROLES))

    @pytest.mark.parametrize(
        "statement",
        [
            "from frontend.pages.reception import DASHBOARD_ROLES",
            "from frontend.pages.workshop import WORKSHOP_ROLES",
            "from frontend.pages.technician import TECHNICIAN_ROLES, TECHNICIAN_ROUTE",
        ],
    )
    def test_home_imports_each_role_list_rather_than_restating_it(self, statement: str) -> None:
        """The landing page must import the roles, not keep its own copy.

        Two copies drift, and the failure is quiet: a button shown to somebody
        the route turns away bounces straight back to the page it was pressed
        on. Reading the source is blunt, but the alternative — rendering the
        landing page — tests NiceGUI rather than this decision.
        """
        source = Path(home.__file__).read_text(encoding="utf-8")

        assert statement in source
