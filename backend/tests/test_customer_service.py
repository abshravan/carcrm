"""Tests for the customer business rules."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
from backend.repositories.customer import CustomerRepository
from backend.schemas.customer import CustomerCreate, CustomerUpdate
from backend.services.customer import CustomerService


@pytest.fixture
def service(sqlite_session: AsyncSession, settings: Settings) -> CustomerService:
    """Return a customer service backed by the in-memory database."""
    return CustomerService(customers=CustomerRepository(sqlite_session), settings=settings)


def _payload(**overrides: object) -> CustomerCreate:
    """Build a valid CustomerCreate with optional overrides."""
    data: dict[str, object] = {
        "full_name": "Priya Sharma",
        "phone": "07712345678",
        "email": "priya@example.com",
        "notes": None,
    }
    data.update(overrides)
    return CustomerCreate(**data)


class TestCreate:
    async def test_registers_a_customer_with_a_normalised_number(
        self, service: CustomerService
    ) -> None:
        customer = await service.create(_payload(phone="07712 345678"))

        assert customer.phone == "+447712345678"
        assert customer.full_name == "Priya Sharma"
        assert customer.is_active is True

    async def test_whitespace_in_the_name_is_collapsed(self, service: CustomerService) -> None:
        """Touchscreen keyboards produce stray spaces."""
        customer = await service.create(_payload(full_name="  Priya   Sharma  "))
        assert customer.full_name == "Priya Sharma"

    async def test_blank_notes_are_stored_as_null(self, service: CustomerService) -> None:
        customer = await service.create(_payload(notes="   "))
        assert customer.notes is None

    async def test_the_same_person_in_a_different_format_is_a_conflict(
        self, service: CustomerService
    ) -> None:
        """The duplicate-customer bug this milestone exists to prevent."""
        await service.create(_payload(phone="07712345678"))

        with pytest.raises(ConflictError) as exc:
            await service.create(_payload(full_name="P. Sharma", phone="+44 7712 345678"))

        assert "already registered" in str(exc.value)

    async def test_conflict_names_the_existing_customer(self, service: CustomerService) -> None:
        """Reception's next step is to open that record, so return its id."""
        first = await service.create(_payload())

        with pytest.raises(ConflictError) as exc:
            await service.create(_payload(phone="+447712345678"))

        assert exc.value.details["customer_id"] == str(first.id)
        assert "Priya Sharma" in exc.value.message

    async def test_unparseable_phone_is_rejected(self, service: CustomerService) -> None:
        with pytest.raises(ValidationError):
            await service.create(_payload(phone="not a number"))

    async def test_email_is_optional(self, service: CustomerService) -> None:
        customer = await service.create(_payload(email=None))
        assert customer.email is None

    async def test_two_customers_may_share_an_email(self, service: CustomerService) -> None:
        """A household shares an address; only the phone is the identity."""
        await service.create(_payload(phone="07712345678", email="home@example.com"))
        second = await service.create(
            _payload(full_name="Raj Sharma", phone="07712345679", email="home@example.com")
        )

        assert second.email == "home@example.com"


class TestLookup:
    async def test_find_by_phone_matches_any_format(self, service: CustomerService) -> None:
        created = await service.create(_payload(phone="07712345678"))

        found = await service.find_by_phone("+44 7712 345678")

        assert found is not None
        assert found.id == created.id

    async def test_unknown_number_returns_none_rather_than_raising(
        self, service: CustomerService
    ) -> None:
        """The kiosk's 'have we met?' question — 'no' is a normal answer."""
        assert await service.find_by_phone("07700000000") is None

    async def test_malformed_number_still_raises(self, service: CustomerService) -> None:
        with pytest.raises(ValidationError):
            await service.find_by_phone("nonsense")

    async def test_get_unknown_id_raises_not_found(self, service: CustomerService) -> None:
        with pytest.raises(NotFoundError):
            await service.get(uuid.uuid4())


class TestSearch:
    async def test_search_matches_part_of_a_name(self, service: CustomerService) -> None:
        await service.create(_payload(full_name="Priya Sharma", phone="07712345678"))
        await service.create(_payload(full_name="John Smith", phone="07712345679"))

        results, total = await service.search(term="sharma")

        assert total == 1
        assert results[0].full_name == "Priya Sharma"

    async def test_search_is_case_insensitive(self, service: CustomerService) -> None:
        await service.create(_payload(full_name="Priya Sharma"))
        _, total = await service.search(term="PRIYA")
        assert total == 1

    async def test_search_matches_a_fragment_of_the_phone_number(
        self, service: CustomerService
    ) -> None:
        """Reception reads digits off a note, not the stored E.164 string."""
        await service.create(_payload(phone="07712345678"))

        _, total = await service.search(term="345678")

        assert total == 1

    async def test_search_ignores_punctuation_in_a_phone_fragment(
        self, service: CustomerService
    ) -> None:
        await service.create(_payload(phone="07712345678"))
        _, total = await service.search(term="7712 345")
        assert total == 1

    async def test_search_matches_email(self, service: CustomerService) -> None:
        await service.create(_payload(email="findme@example.com"))
        _, total = await service.search(term="findme")
        assert total == 1

    async def test_results_are_ordered_by_name(self, service: CustomerService) -> None:
        await service.create(_payload(full_name="Zoe Adams", phone="07712345678"))
        await service.create(_payload(full_name="Adam Zebra", phone="07712345679"))

        results, _ = await service.search()

        assert [customer.full_name for customer in results] == ["Adam Zebra", "Zoe Adams"]

    async def test_archived_customers_are_hidden_by_default(self, service: CustomerService) -> None:
        customer = await service.create(_payload())
        await service.set_active(customer.id, active=False)

        _, total = await service.search()

        assert total == 0

    async def test_archived_customers_can_be_requested(self, service: CustomerService) -> None:
        customer = await service.create(_payload())
        await service.set_active(customer.id, active=False)

        _, total = await service.search(include_archived=True)

        assert total == 1

    async def test_search_is_paginated(self, service: CustomerService) -> None:
        for index in range(5):
            await service.create(
                _payload(full_name=f"Customer {index}", phone=f"077123456{index}0")
            )

        page, total = await service.search(limit=2, offset=2)

        assert total == 5
        assert len(page) == 2

    async def test_no_matches_returns_an_empty_page(self, service: CustomerService) -> None:
        await service.create(_payload())

        results, total = await service.search(term="nobody-by-that-name")

        assert results == []
        assert total == 0


class TestUpdate:
    async def test_partial_update_touches_only_what_was_sent(
        self, service: CustomerService
    ) -> None:
        customer = await service.create(_payload(notes="Prefers morning drop-off"))

        await service.update(customer.id, CustomerUpdate(full_name="Priya S Sharma"))

        assert customer.full_name == "Priya S Sharma"
        assert customer.notes == "Prefers morning drop-off"
        assert customer.phone == "+447712345678"

    async def test_explicit_null_clears_a_field(self, service: CustomerService) -> None:
        """Omitting a key leaves it alone; sending null clears it."""
        customer = await service.create(_payload(notes="Temporary note"))

        await service.update(customer.id, CustomerUpdate(notes=None))

        assert customer.notes is None

    async def test_phone_is_normalised_on_update(self, service: CustomerService) -> None:
        customer = await service.create(_payload())

        await service.update(customer.id, CustomerUpdate(phone="+44 7911 123456"))

        assert customer.phone == "+447911123456"

    async def test_keeping_the_same_number_is_not_a_conflict(
        self, service: CustomerService
    ) -> None:
        """An edit must not collide with the record being edited."""
        customer = await service.create(_payload(phone="07712345678"))

        await service.update(
            customer.id, CustomerUpdate(full_name="New Name", phone="+447712345678")
        )

        assert customer.full_name == "New Name"

    async def test_taking_another_customers_number_is_a_conflict(
        self, service: CustomerService
    ) -> None:
        await service.create(_payload(phone="07712345678"))
        second = await service.create(_payload(full_name="Other", phone="07712345679"))

        with pytest.raises(ConflictError):
            await service.update(second.id, CustomerUpdate(phone="07712345678"))

    async def test_invalid_phone_on_update_is_rejected(self, service: CustomerService) -> None:
        customer = await service.create(_payload())

        with pytest.raises(ValidationError):
            await service.update(customer.id, CustomerUpdate(phone="nonsense"))

    async def test_updating_an_unknown_customer_raises_not_found(
        self, service: CustomerService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.update(uuid.uuid4(), CustomerUpdate(full_name="Nobody"))

    async def test_empty_update_is_a_no_op(self, service: CustomerService) -> None:
        customer = await service.create(_payload())

        await service.update(customer.id, CustomerUpdate())

        assert customer.full_name == "Priya Sharma"


class TestArchive:
    async def test_archiving_keeps_the_record(self, service: CustomerService) -> None:
        """Archive, not delete: Milestone 5 hangs jobs off this row."""
        customer = await service.create(_payload())

        await service.set_active(customer.id, active=False)

        assert customer.is_active is False
        assert await service.get(customer.id) is customer

    async def test_restoring_makes_it_visible_again(self, service: CustomerService) -> None:
        customer = await service.create(_payload())
        await service.set_active(customer.id, active=False)

        await service.set_active(customer.id, active=True)

        _, total = await service.search()
        assert total == 1

    async def test_an_archived_number_still_blocks_re_registration(
        self, service: CustomerService
    ) -> None:
        """Otherwise archiving would be a way to create duplicate records."""
        customer = await service.create(_payload())
        await service.set_active(customer.id, active=False)

        with pytest.raises(ConflictError):
            await service.create(_payload())

    async def test_archiving_an_unknown_customer_raises_not_found(
        self, service: CustomerService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.set_active(uuid.uuid4(), active=False)
