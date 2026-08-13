"""Tests for the vehicle business rules."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
from backend.models.customer import Customer
from backend.repositories.customer import CustomerRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.customer import CustomerCreate
from backend.schemas.vehicle import VehicleCreate, VehicleUpdate
from backend.services.customer import CustomerService
from backend.services.vehicle import VehicleService


@pytest.fixture
def customers(sqlite_session: AsyncSession, settings: Settings) -> CustomerService:
    """Customer service, used to create the owners vehicles need."""
    return CustomerService(customers=CustomerRepository(sqlite_session), settings=settings)


@pytest.fixture
def service(sqlite_session: AsyncSession, settings: Settings) -> VehicleService:
    """Return a vehicle service backed by the in-memory database."""
    return VehicleService(
        vehicles=VehicleRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        settings=settings,
    )


@pytest.fixture
async def owner(customers: CustomerService) -> Customer:
    """A customer to hang vehicles off."""
    return await customers.create(
        CustomerCreate(full_name="Priya Sharma", phone="07712345678", email=None, notes=None)
    )


def _payload(owner_id: uuid.UUID, **overrides: object) -> VehicleCreate:
    """Build a valid VehicleCreate with optional overrides."""
    data: dict[str, object] = {
        "registration": "AB12CDE",
        "customer_id": owner_id,
        "make": "Ford",
        "model": "Focus",
        "colour": "Blue",
        "year": 2019,
    }
    data.update(overrides)
    return VehicleCreate(**data)


class TestCreate:
    async def test_registers_with_a_normalised_plate(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id, registration="ab12 cde"))

        assert vehicle.registration == "AB12CDE"
        assert vehicle.is_active is True

    async def test_the_owner_is_loaded_on_the_returned_vehicle(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """The relationship is lazy="raise", so this would blow up if not eager-loaded."""
        vehicle = await service.create(_payload(owner.id))

        assert vehicle.customer.full_name == "Priya Sharma"

    async def test_the_same_plate_typed_differently_is_a_conflict(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """The duplicate-vehicle bug this milestone exists to prevent."""
        await service.create(_payload(owner.id, registration="AB12CDE"))

        with pytest.raises(ConflictError) as exc:
            await service.create(_payload(owner.id, registration="ab12 cde"))

        assert "already registered" in str(exc.value)

    async def test_conflict_names_the_current_keeper(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """Reception's next step is to open that vehicle, so identify it."""
        first = await service.create(_payload(owner.id))

        with pytest.raises(ConflictError) as exc:
            await service.create(_payload(owner.id, registration="AB12 CDE"))

        assert exc.value.details["vehicle_id"] == str(first.id)
        assert "Priya Sharma" in exc.value.message
        assert "Ford Focus" in exc.value.message

    async def test_unknown_customer_is_rejected(self, service: VehicleService) -> None:
        with pytest.raises(NotFoundError):
            await service.create(_payload(uuid.uuid4()))

    async def test_archived_customer_cannot_gain_a_vehicle(
        self, service: VehicleService, customers: CustomerService, owner: Customer
    ) -> None:
        """Otherwise archiving would be quietly undone by the next booking."""
        await customers.set_active(owner.id, active=False)

        with pytest.raises(ConflictError, match="archived"):
            await service.create(_payload(owner.id))

    async def test_invalid_plate_is_rejected(
        self, service: VehicleService, owner: Customer
    ) -> None:
        with pytest.raises(ValidationError):
            await service.create(_payload(owner.id, registration="!!!"))

    async def test_vin_is_optional(self, service: VehicleService, owner: Customer) -> None:
        vehicle = await service.create(_payload(owner.id, vin=None))
        assert vehicle.vin is None

    async def test_vin_is_normalised(self, service: VehicleService, owner: Customer) -> None:
        vehicle = await service.create(_payload(owner.id, vin=" wvwzzz1jz3w386752 "))
        assert vehicle.vin == "WVWZZZ1JZ3W386752"

    async def test_duplicate_vin_is_a_conflict(
        self, service: VehicleService, owner: Customer
    ) -> None:
        await service.create(_payload(owner.id, vin="WVWZZZ1JZ3W386752"))

        with pytest.raises(ConflictError, match="VIN"):
            await service.create(
                _payload(owner.id, registration="XY34ZAB", vin="wvwzzz1jz3w386752")
            )

    async def test_two_vehicles_may_both_have_no_vin(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """NULLs do not collide on a unique index — that is why blank means NULL."""
        await service.create(_payload(owner.id, registration="AB12CDE", vin=None))
        second = await service.create(_payload(owner.id, registration="XY34ZAB", vin=None))

        assert second.vin is None

    async def test_one_customer_may_own_several_vehicles(
        self, service: VehicleService, owner: Customer
    ) -> None:
        await service.create(_payload(owner.id, registration="AB12CDE"))
        await service.create(_payload(owner.id, registration="XY34ZAB"))

        _, total = await service.search(customer_id=owner.id)

        assert total == 2


class TestLookup:
    async def test_find_by_registration_matches_any_spacing(
        self, service: VehicleService, owner: Customer
    ) -> None:
        created = await service.create(_payload(owner.id, registration="AB12CDE"))

        found = await service.find_by_registration("ab12 cde")

        assert found is not None
        assert found.id == created.id

    async def test_unknown_plate_returns_none(self, service: VehicleService) -> None:
        """The kiosk's 'do we know this car?' — 'no' is a normal answer."""
        assert await service.find_by_registration("ZZ99ZZZ") is None

    async def test_malformed_plate_still_raises(self, service: VehicleService) -> None:
        with pytest.raises(ValidationError):
            await service.find_by_registration("!!!")

    async def test_get_unknown_id_raises_not_found(self, service: VehicleService) -> None:
        with pytest.raises(NotFoundError):
            await service.get(uuid.uuid4())


class TestSearch:
    async def test_search_by_plate_fragment_ignores_spacing(
        self, service: VehicleService, owner: Customer
    ) -> None:
        await service.create(_payload(owner.id, registration="AB12CDE"))

        _, total = await service.search(term="ab12 c")

        assert total == 1

    async def test_search_by_make(self, service: VehicleService, owner: Customer) -> None:
        await service.create(_payload(owner.id, registration="AB12CDE", make="Ford"))
        await service.create(_payload(owner.id, registration="XY34ZAB", make="Volkswagen"))

        results, total = await service.search(term="volks")

        assert total == 1
        assert results[0].make == "Volkswagen"

    async def test_search_by_owner_name(
        self, service: VehicleService, customers: CustomerService, owner: Customer
    ) -> None:
        """Reception on the phone knows the driver, not the plate."""
        other = await customers.create(
            CustomerCreate(full_name="John Smith", phone="07712345679", email=None, notes=None)
        )
        await service.create(_payload(owner.id, registration="AB12CDE"))
        await service.create(_payload(other.id, registration="XY34ZAB"))

        results, total = await service.search(term="smith")

        assert total == 1
        assert results[0].registration == "XY34ZAB"

    async def test_filter_by_customer(
        self, service: VehicleService, customers: CustomerService, owner: Customer
    ) -> None:
        other = await customers.create(
            CustomerCreate(full_name="John Smith", phone="07712345679", email=None, notes=None)
        )
        await service.create(_payload(owner.id, registration="AB12CDE"))
        await service.create(_payload(other.id, registration="XY34ZAB"))

        _, total = await service.search(customer_id=owner.id)

        assert total == 1

    async def test_results_are_ordered_by_plate(
        self, service: VehicleService, owner: Customer
    ) -> None:
        await service.create(_payload(owner.id, registration="ZZ99ZZZ"))
        await service.create(_payload(owner.id, registration="AA11AAA"))

        results, _ = await service.search()

        assert [v.registration for v in results] == ["AA11AAA", "ZZ99ZZZ"]

    async def test_owners_are_loaded_for_every_row(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """Guards against an N+1 — and against lazy="raise" firing in a list."""
        await service.create(_payload(owner.id, registration="AB12CDE"))
        await service.create(_payload(owner.id, registration="XY34ZAB"))

        results, _ = await service.search()

        assert all(v.customer.full_name == "Priya Sharma" for v in results)

    async def test_archived_vehicles_are_hidden_by_default(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))
        await service.set_active(vehicle.id, active=False)

        _, total = await service.search()

        assert total == 0

    async def test_archived_vehicles_can_be_requested(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))
        await service.set_active(vehicle.id, active=False)

        _, total = await service.search(include_archived=True)

        assert total == 1

    async def test_search_is_paginated(self, service: VehicleService, owner: Customer) -> None:
        for index in range(5):
            await service.create(_payload(owner.id, registration=f"AB1{index}CDE"))

        page, total = await service.search(limit=2, offset=2)

        assert total == 5
        assert len(page) == 2


class TestUpdate:
    async def test_partial_update_touches_only_what_was_sent(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id, colour="Blue"))

        updated = await service.update(vehicle.id, VehicleUpdate(model="Fiesta"))

        assert updated.model == "Fiesta"
        assert updated.make == "Ford"
        assert updated.colour == "Blue"

    async def test_plate_is_normalised_on_update(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))

        updated = await service.update(vehicle.id, VehicleUpdate(registration="xy34 zab"))

        assert updated.registration == "XY34ZAB"

    async def test_keeping_the_same_plate_is_not_a_conflict(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id, registration="AB12CDE"))

        updated = await service.update(
            vehicle.id, VehicleUpdate(registration="AB12 CDE", colour="Red")
        )

        assert updated.colour == "Red"

    async def test_taking_another_vehicles_plate_is_a_conflict(
        self, service: VehicleService, owner: Customer
    ) -> None:
        await service.create(_payload(owner.id, registration="AB12CDE"))
        second = await service.create(_payload(owner.id, registration="XY34ZAB"))

        with pytest.raises(ConflictError):
            await service.update(second.id, VehicleUpdate(registration="AB12CDE"))

    async def test_clearing_the_vin_is_allowed(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id, vin="WVWZZZ1JZ3W386752"))

        updated = await service.update(vehicle.id, VehicleUpdate(vin=None))

        assert updated.vin is None

    async def test_transfer_to_another_customer(
        self, service: VehicleService, customers: CustomerService, owner: Customer
    ) -> None:
        """Cars get sold; the vehicle keeps its identity and history."""
        buyer = await customers.create(
            CustomerCreate(full_name="John Smith", phone="07712345679", email=None, notes=None)
        )
        vehicle = await service.create(_payload(owner.id))

        transferred = await service.update(vehicle.id, VehicleUpdate(customer_id=buyer.id))

        assert transferred.customer.full_name == "John Smith"
        assert transferred.registration == "AB12CDE"

    async def test_transfer_to_an_archived_customer_is_rejected(
        self, service: VehicleService, customers: CustomerService, owner: Customer
    ) -> None:
        buyer = await customers.create(
            CustomerCreate(full_name="John Smith", phone="07712345679", email=None, notes=None)
        )
        await customers.set_active(buyer.id, active=False)
        vehicle = await service.create(_payload(owner.id))

        with pytest.raises(ConflictError, match="archived"):
            await service.update(vehicle.id, VehicleUpdate(customer_id=buyer.id))

    async def test_transfer_to_an_unknown_customer_is_rejected(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))

        with pytest.raises(NotFoundError):
            await service.update(vehicle.id, VehicleUpdate(customer_id=uuid.uuid4()))

    async def test_updating_an_unknown_vehicle_raises_not_found(
        self, service: VehicleService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.update(uuid.uuid4(), VehicleUpdate(colour="Red"))

    async def test_empty_update_is_a_no_op(self, service: VehicleService, owner: Customer) -> None:
        vehicle = await service.create(_payload(owner.id))

        updated = await service.update(vehicle.id, VehicleUpdate())

        assert updated.registration == "AB12CDE"


class TestArchive:
    async def test_archiving_keeps_the_record(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))

        archived = await service.set_active(vehicle.id, active=False)

        assert archived.is_active is False
        assert await service.get(vehicle.id) is not None

    async def test_an_archived_plate_still_blocks_re_registration(
        self, service: VehicleService, owner: Customer
    ) -> None:
        """Otherwise archiving would be a route to duplicate vehicles."""
        vehicle = await service.create(_payload(owner.id))
        await service.set_active(vehicle.id, active=False)

        with pytest.raises(ConflictError):
            await service.create(_payload(owner.id))

    async def test_restoring_makes_it_visible_again(
        self, service: VehicleService, owner: Customer
    ) -> None:
        vehicle = await service.create(_payload(owner.id))
        await service.set_active(vehicle.id, active=False)

        await service.set_active(vehicle.id, active=True)

        _, total = await service.search()
        assert total == 1

    async def test_archiving_an_unknown_vehicle_raises_not_found(
        self, service: VehicleService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.set_active(uuid.uuid4(), active=False)
