"""Tests for the job business rules."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
from backend.models.customer import Customer
from backend.models.job import JobSource, JobStatus, VisitReason
from backend.models.vehicle import Vehicle
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.customer import CustomerCreate
from backend.schemas.job import JobCreate
from backend.schemas.vehicle import VehicleCreate
from backend.services.customer import CustomerService
from backend.services.job import JobService
from backend.services.vehicle import VehicleService


@pytest.fixture
def customers(sqlite_session: AsyncSession, settings: Settings) -> CustomerService:
    """Customer service, for building the people jobs belong to."""
    return CustomerService(customers=CustomerRepository(sqlite_session), settings=settings)


@pytest.fixture
def vehicles(sqlite_session: AsyncSession, settings: Settings) -> VehicleService:
    """Vehicle service, for building the cars jobs are about."""
    return VehicleService(
        vehicles=VehicleRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        settings=settings,
    )


@pytest.fixture
def service(sqlite_session: AsyncSession, settings: Settings) -> JobService:
    """Return a job service backed by the in-memory database."""
    return JobService(
        jobs=JobRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        vehicles=VehicleRepository(sqlite_session),
        settings=settings,
    )


@pytest.fixture
async def customer(customers: CustomerService) -> Customer:
    """A customer to book work for."""
    return await customers.create(
        CustomerCreate(full_name="Priya Sharma", phone="07712345678", email=None, notes=None)
    )


@pytest.fixture
async def vehicle(vehicles: VehicleService, customer: Customer) -> Vehicle:
    """A vehicle belonging to that customer."""
    return await vehicles.create(
        VehicleCreate(
            registration="AB12CDE",
            customer_id=customer.id,
            make="Ford",
            model="Focus",
            vin=None,
            colour=None,
            year=None,
            notes=None,
        )
    )


def _payload(customer: Customer, vehicle: Vehicle, **overrides: object) -> JobCreate:
    """Build a valid JobCreate with optional overrides."""
    data: dict[str, object] = {
        "customer_id": customer.id,
        "vehicle_id": vehicle.id,
        "visit_reason": VisitReason.DENT_OR_SCRATCH,
        "description": "Scuff on the rear bumper",
    }
    data.update(overrides)
    return JobCreate(**data)


class TestVisitReasons:
    def test_every_reason_has_a_label(self, service: JobService) -> None:
        options = service.visit_reasons()

        assert len(options) == len(VisitReason)
        assert all(option.label for option in options)

    def test_only_other_demands_a_description(self, service: JobService) -> None:
        demanding = {o.value for o in service.visit_reasons() if o.requires_description}
        assert demanding == {VisitReason.OTHER}


class TestCreate:
    async def test_books_a_vehicle_in(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        assert job.status is JobStatus.REQUESTED
        assert job.source is JobSource.RECEPTION
        assert job.customer.full_name == "Priya Sharma"
        assert job.vehicle.registration == "AB12CDE"

    async def test_the_reference_is_human_readable(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """Staff say job numbers out loud, so they need to be sayable."""
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        assert job.reference.startswith("J-")
        assert len(job.reference) == 7
        assert job.reference[2:].isdigit()

    async def test_references_do_not_repeat(
        self, service: JobService, vehicles: VehicleService, customer: Customer, vehicle: Vehicle
    ) -> None:
        second = await vehicles.create(
            VehicleCreate(
                registration="XY34ZAB",
                customer_id=customer.id,
                make="VW",
                model="Golf",
                vin=None,
                colour=None,
                year=None,
                notes=None,
            )
        )
        first_job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        second_job = await service.create(_payload(customer, second), source=JobSource.RECEPTION)

        assert first_job.reference != second_job.reference

    async def test_a_kiosk_job_has_no_author(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """Nobody on staff created it, and the record should say so."""
        job = await service.create(_payload(customer, vehicle), source=JobSource.KIOSK)

        assert job.source is JobSource.KIOSK
        assert job.created_by is None

    async def test_relations_are_loaded_on_the_returned_job(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """They are lazy="raise", so this would blow up if not eager-loaded."""
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        assert job.vehicle.customer.full_name == "Priya Sharma"

    async def test_a_vehicle_belonging_to_someone_else_is_rejected(
        self, service: JobService, customers: CustomerService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """The expensive silent failure: the wrong person called at handover."""
        other = await customers.create(
            CustomerCreate(full_name="John Smith", phone="07712345679", email=None, notes=None)
        )

        with pytest.raises(ConflictError) as exc:
            await service.create(
                _payload(customer, vehicle, customer_id=other.id), source=JobSource.RECEPTION
            )

        assert "belongs to Priya Sharma" in exc.value.message

    async def test_an_unknown_customer_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.create(
                _payload(customer, vehicle, customer_id=uuid.uuid4()),
                source=JobSource.RECEPTION,
            )

    async def test_an_unknown_vehicle_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.create(
                _payload(customer, vehicle, vehicle_id=uuid.uuid4()),
                source=JobSource.RECEPTION,
            )

    async def test_an_archived_customer_cannot_book_work(
        self, service: JobService, customers: CustomerService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await customers.set_active(customer.id, active=False)

        with pytest.raises(ConflictError, match="archived"):
            await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

    async def test_an_archived_vehicle_cannot_be_booked_in(
        self, service: JobService, vehicles: VehicleService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await vehicles.set_active(vehicle.id, active=False)

        with pytest.raises(ConflictError, match="archived"):
            await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

    async def test_a_second_open_job_for_one_vehicle_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """A car cannot be in the workshop twice at once."""
        first = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        with pytest.raises(ConflictError) as exc:
            await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        assert exc.value.details["reference"] == first.reference

    async def test_a_vehicle_can_return_after_its_job_is_closed(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """Cars come back. Only *open* jobs block a new booking."""
        first = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        await service.cancel(first.id)

        second = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        assert second.status is JobStatus.REQUESTED

    async def test_other_without_a_description_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """ "Something else" tells reception nothing on its own."""
        with pytest.raises(ValidationError, match="describe"):
            await service.create(
                _payload(customer, vehicle, visit_reason=VisitReason.OTHER, description=None),
                source=JobSource.RECEPTION,
            )

    async def test_other_with_a_description_is_accepted(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(
            _payload(
                customer,
                vehicle,
                visit_reason=VisitReason.OTHER,
                description="Wing mirror hanging off",
            ),
            source=JobSource.RECEPTION,
        )

        assert job.description == "Wing mirror hanging off"

    async def test_other_reasons_need_no_description(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(
            _payload(customer, vehicle, description=None), source=JobSource.RECEPTION
        )

        assert job.description is None


class TestLookup:
    async def test_find_by_reference(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        created = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        found = await service.get_by_reference(created.reference)

        assert found.id == created.id

    async def test_reference_lookup_is_case_insensitive(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """Someone reading a number off a card will not match our casing."""
        created = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        found = await service.get_by_reference(created.reference.lower())

        assert found.id == created.id

    async def test_unknown_reference_raises_not_found(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.get_by_reference("J-99999")

    async def test_unknown_id_raises_not_found(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.get(uuid.uuid4())


class TestSearch:
    async def test_newest_first(
        self, service: JobService, vehicles: VehicleService, customer: Customer, vehicle: Vehicle
    ) -> None:
        second_vehicle = await vehicles.create(
            VehicleCreate(
                registration="XY34ZAB",
                customer_id=customer.id,
                make="VW",
                model="Golf",
                vin=None,
                colour=None,
                year=None,
                notes=None,
            )
        )
        first = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        second = await service.create(
            _payload(customer, second_vehicle), source=JobSource.RECEPTION
        )

        results, _ = await service.search()

        assert [job.id for job in results] == [second.id, first.id]

    async def test_filter_by_status(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        await service.cancel(job.id)

        _, cancelled = await service.search(statuses=[JobStatus.CANCELLED])
        _, requested = await service.search(statuses=[JobStatus.REQUESTED])

        assert cancelled == 1
        assert requested == 0

    async def test_search_by_reference(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        created = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        _, total = await service.search(term=created.reference)

        assert total == 1

    async def test_search_by_plate(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        _, total = await service.search(term="ab12 c")

        assert total == 1

    async def test_search_by_customer_name(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        _, total = await service.search(term="sharma")

        assert total == 1

    async def test_filter_by_customer(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        _, mine = await service.search(customer_id=customer.id)
        _, theirs = await service.search(customer_id=uuid.uuid4())

        assert mine == 1
        assert theirs == 0

    async def test_relations_load_for_every_row(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """Guards against an N+1 and against lazy="raise" firing in a list."""
        await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        results, _ = await service.search()

        assert all(job.customer.full_name and job.vehicle.registration for job in results)


class TestCancel:
    async def test_cancelling_records_the_reason(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)

        cancelled = await service.cancel(job.id, reason="Customer went elsewhere")

        assert cancelled.status is JobStatus.CANCELLED
        assert cancelled.cancellation_reason == "Customer went elsewhere"

    async def test_cancelling_twice_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        await service.cancel(job.id)

        with pytest.raises(ConflictError, match="already cancelled"):
            await service.cancel(job.id)

    async def test_a_delivered_job_cannot_be_cancelled(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        """That would rewrite history rather than withdraw a request."""
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        job.status = JobStatus.DELIVERED

        with pytest.raises(ConflictError, match="delivered"):
            await service.cancel(job.id)

    async def test_cancelling_an_unknown_job_raises_not_found(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.cancel(uuid.uuid4())

    async def test_is_open_reflects_the_status(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await service.create(_payload(customer, vehicle), source=JobSource.RECEPTION)
        assert job.is_open is True

        cancelled = await service.cancel(job.id)
        assert cancelled.is_open is False
