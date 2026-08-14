"""Unit tests for the demo data definitions.

These check the constants, not the seeding: the seeding needs a live database
and is covered by running ``scripts/setup.sh``. What is worth pinning here is
that the invented data would survive the same validation the API applies,
because ``demo._create_staff`` inserts ``User`` rows directly and so gets no
validation of its own. The first version of that list used ``@carbodyworks.test``
addresses, which inserted fine and were then refused at the login endpoint as a
special-use domain — five accounts, a printed password, and no way in.
"""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError
from pydantic.networks import EmailStr

from backend import demo
from backend.core.config import Settings
from backend.models.user import UserRole
from backend.schemas.customer import CustomerCreate

VALID_SECRET = "a-test-signing-key-long-enough-to-pass"
_EMAIL = TypeAdapter(EmailStr)


def test_every_seeded_email_would_pass_the_api_validator() -> None:
    for person in demo.STAFF:
        _EMAIL.validate_python(person.email)


def test_seeded_emails_are_unique() -> None:
    emails = [person.email for person in demo.STAFF]
    assert len(set(emails)) == len(emails)


def test_every_role_is_represented() -> None:
    seeded = {person.role for person in demo.STAFF}
    assert seeded == set(UserRole)


def test_two_technicians_so_reassignment_can_be_demonstrated() -> None:
    technicians = [p for p in demo.STAFF if p.role is UserRole.TECHNICIAN]
    assert len(technicians) == 2


def test_every_seeded_phone_number_is_accepted() -> None:
    # Ofcom's 07700 900xxx drama range is rejected by libphonenumber as
    # unassigned, which is how the first attempt at this list failed.
    for _name, phone, *_rest in demo._SCENARIOS:
        CustomerCreate(full_name="Test Person", phone=phone, email=None, notes=None)


def test_seeded_phone_numbers_and_plates_are_unique() -> None:
    phones = [scenario[1] for scenario in demo._SCENARIOS]
    plates = [scenario[2] for scenario in demo._SCENARIOS]
    assert len(set(phones)) == len(phones)
    assert len(set(plates)) == len(plates)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_seeding_is_refused_off_a_developer_machine(environment: str) -> None:
    settings = Settings(jwt_secret_key=VALID_SECRET, environment=environment)
    with pytest.raises(demo.UnsafeEnvironmentError, match="Refusing to seed"):
        demo.require_safe_environment(settings)


@pytest.mark.parametrize("environment", sorted(demo.SAFE_ENVIRONMENTS))
def test_seeding_is_allowed_on_a_developer_machine(environment: str) -> None:
    settings = Settings(jwt_secret_key=VALID_SECRET, environment=environment)
    demo.require_safe_environment(settings)


def test_safe_environments_are_values_the_configuration_can_actually_hold() -> None:
    # A safe-list naming an environment no Settings can carry is decoration, not
    # a rule. Every entry must round-trip through the real field.
    for environment in demo.SAFE_ENVIRONMENTS:
        Settings(jwt_secret_key=VALID_SECRET, environment=environment)


def test_a_reserved_domain_really_would_be_rejected() -> None:
    # Guards the guard: if email-validator ever stopped rejecting these, the
    # first test above would pass for the wrong reason.
    with pytest.raises(ValidationError):
        _EMAIL.validate_python("owner@carbodyworks.test")
