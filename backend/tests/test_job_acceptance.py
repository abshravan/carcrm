"""Tests for reception accepting jobs, and for the transition guard.

The guard is the piece Milestones 7 to 9 will lean on, so it is tested against
the whole transition table rather than only the two steps in use today.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
from backend.models.customer import Customer
from backend.models.job import ALLOWED_TRANSITIONS, Job, JobSource, JobStatus, VisitReason
from backend.models.user import User, UserRole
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
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

JOBS = "/api/v1/jobs"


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
async def customer(sqlite_session: AsyncSession, settings: Settings) -> Customer:
    """A customer to book work for."""
    customers = CustomerService(customers=CustomerRepository(sqlite_session), settings=settings)
    return await customers.create(
        CustomerCreate(full_name="Priya Sharma", phone="07712345678", email=None, notes=None)
    )


@pytest.fixture
async def vehicle(sqlite_session: AsyncSession, settings: Settings, customer: Customer) -> Vehicle:
    """A vehicle belonging to that customer."""
    vehicles = VehicleService(
        vehicles=VehicleRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        settings=settings,
    )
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


@pytest.fixture
async def receptionist(make_user: MakeUser) -> User:
    """The member of staff doing the accepting."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


async def _booked(service: JobService, customer: Customer, vehicle: Vehicle) -> Job:
    """Create a job awaiting reception."""
    return await service.create(
        JobCreate(
            customer_id=customer.id,
            vehicle_id=vehicle.id,
            visit_reason=VisitReason.DENT_OR_SCRATCH,
            description=None,
        ),
        source=JobSource.KIOSK,
    )


class TestTransitionTable:
    def test_closed_statuses_are_terminal(self) -> None:
        """Nothing follows delivery or cancellation."""
        assert ALLOWED_TRANSITIONS[JobStatus.DELIVERED] == frozenset()
        assert ALLOWED_TRANSITIONS[JobStatus.CANCELLED] == frozenset()

    def test_every_live_status_can_be_cancelled(self) -> None:
        for status in (
            JobStatus.REQUESTED,
            JobStatus.ACCEPTED,
            JobStatus.IN_PROGRESS,
            JobStatus.READY,
        ):
            assert JobStatus.CANCELLED in ALLOWED_TRANSITIONS[status]

    def test_the_lifecycle_cannot_skip_a_step(self) -> None:
        """A requested job cannot leap straight to ready or delivered."""
        assert JobStatus.IN_PROGRESS not in ALLOWED_TRANSITIONS[JobStatus.REQUESTED]
        assert JobStatus.READY not in ALLOWED_TRANSITIONS[JobStatus.REQUESTED]
        assert JobStatus.DELIVERED not in ALLOWED_TRANSITIONS[JobStatus.ACCEPTED]

    def test_every_status_has_an_entry(self) -> None:
        """A missing entry would raise KeyError inside the guard."""
        assert set(ALLOWED_TRANSITIONS) == set(JobStatus)


class TestAccept:
    async def test_accepting_records_who_and_when(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)

        accepted = await service.accept(job.id, accepted_by=receptionist)

        assert accepted.status is JobStatus.ACCEPTED
        assert accepted.accepted_by is not None
        assert accepted.accepted_by.full_name == receptionist.full_name
        assert accepted.accepted_at is not None

    async def test_the_estimate_is_optional(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Reception often cannot promise a day until the car is looked at."""
        job = await _booked(service, customer, vehicle)

        accepted = await service.accept(job.id, accepted_by=receptionist)

        assert accepted.estimated_completion is None

    async def test_an_estimate_can_be_given_at_acceptance(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        friday = datetime.now(UTC).date() + timedelta(days=3)

        accepted = await service.accept(
            job.id, accepted_by=receptionist, estimated_completion=friday
        )

        assert accepted.estimated_completion == friday

    async def test_a_past_estimate_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """A promise already broken is worse than none."""
        job = await _booked(service, customer, vehicle)
        yesterday = datetime.now(UTC).date() - timedelta(days=1)

        with pytest.raises(ValidationError, match="in the past"):
            await service.accept(job.id, accepted_by=receptionist, estimated_completion=yesterday)

    async def test_todays_date_is_allowed(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Same-day work is normal, so today must not be treated as past."""
        job = await _booked(service, customer, vehicle)

        accepted = await service.accept(
            job.id,
            accepted_by=receptionist,
            estimated_completion=datetime.now(UTC).date(),
        )

        assert accepted.estimated_completion is not None

    async def test_accepting_twice_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.accept(job.id, accepted_by=receptionist)

        with pytest.raises(ConflictError, match="already accepted"):
            await service.accept(job.id, accepted_by=receptionist)

    async def test_a_cancelled_job_cannot_be_accepted(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.cancel(job.id)

        with pytest.raises(ConflictError, match="cannot become"):
            await service.accept(job.id, accepted_by=receptionist)

    async def test_an_accepted_job_can_still_be_cancelled(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Work is called off after being taken in more often than before."""
        job = await _booked(service, customer, vehicle)
        await service.accept(job.id, accepted_by=receptionist)

        cancelled = await service.cancel(job.id, reason="Customer changed their mind")

        assert cancelled.status is JobStatus.CANCELLED

    async def test_accepting_an_unknown_job_raises_not_found(
        self, service: JobService, receptionist: User
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.accept(uuid.uuid4(), accepted_by=receptionist)

    async def test_an_accepted_vehicle_still_blocks_a_second_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Accepting does not free the vehicle — it is now more firmly in."""
        job = await _booked(service, customer, vehicle)
        await service.accept(job.id, accepted_by=receptionist)

        with pytest.raises(ConflictError, match="already open"):
            await _booked(service, customer, vehicle)


class TestEstimate:
    async def test_the_estimate_can_be_set_later(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.accept(job.id, accepted_by=receptionist)
        friday = datetime.now(UTC).date() + timedelta(days=3)

        updated = await service.set_estimated_completion(job.id, estimated_completion=friday)

        assert updated.estimated_completion == friday

    async def test_the_estimate_can_be_cleared(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.accept(
            job.id,
            accepted_by=receptionist,
            estimated_completion=datetime.now(UTC).date() + timedelta(days=3),
        )

        updated = await service.set_estimated_completion(job.id, estimated_completion=None)

        assert updated.estimated_completion is None

    async def test_a_past_estimate_is_rejected(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await _booked(service, customer, vehicle)

        with pytest.raises(ValidationError):
            await service.set_estimated_completion(
                job.id, estimated_completion=datetime.now(UTC).date() - timedelta(days=1)
            )

    async def test_a_closed_job_cannot_be_re_estimated(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.cancel(job.id)

        with pytest.raises(ConflictError, match="closed"):
            await service.set_estimated_completion(
                job.id, estimated_completion=datetime.now(UTC).date() + timedelta(days=1)
            )


class TestSummary:
    async def test_counts_every_status(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await _booked(service, customer, vehicle)

        summary = await service.summary()

        assert {count.status for count in summary.counts} == set(JobStatus)
        assert summary.awaiting_reception == 1
        assert summary.open_total == 1

    async def test_accepting_moves_a_job_between_counts(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.accept(job.id, accepted_by=receptionist)

        summary = await service.summary()

        assert summary.awaiting_reception == 0
        assert summary.open_total == 1

    async def test_cancelled_jobs_leave_the_open_total(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.cancel(job.id)

        summary = await service.summary()

        assert summary.open_total == 0

    async def test_overdue_counts_only_open_jobs_past_their_date(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle)
        await service.accept(
            job.id,
            accepted_by=receptionist,
            estimated_completion=datetime.now(UTC).date() + timedelta(days=1),
        )

        # Nothing is late yet.
        assert (await service.summary()).overdue == 0

        # Ask again as though two days have passed.
        later = datetime.now(UTC).date() + timedelta(days=2)
        assert (await service.summary(today=later)).overdue == 1

    async def test_a_job_with_no_estimate_is_never_overdue(
        self, service: JobService, customer: Customer, vehicle: Vehicle
    ) -> None:
        await _booked(service, customer, vehicle)

        later = datetime.now(UTC).date() + timedelta(days=365)

        assert (await service.summary(today=later)).overdue == 0


class TestAcceptanceOverHttp:
    @pytest.fixture
    async def booked(self, client: AsyncClient, receptionist: User, auth_headers: Headers) -> str:
        """Book a vehicle in over HTTP and return the job id."""
        customer = await client.post(
            "/api/v1/customers",
            headers=auth_headers(receptionist),
            json={"full_name": "Priya Sharma", "phone": "07712345678"},
        )
        vehicle = await client.post(
            "/api/v1/vehicles",
            headers=auth_headers(receptionist),
            json={
                "registration": "AB12CDE",
                "customer_id": customer.json()["id"],
                "make": "Ford",
                "model": "Focus",
            },
        )
        job = await client.post(
            JOBS,
            headers=auth_headers(receptionist),
            json={
                "customer_id": customer.json()["id"],
                "vehicle_id": vehicle.json()["id"],
                "visit_reason": "paintwork",
            },
        )
        job_id: str = job.json()["id"]
        return job_id

    async def test_accept_returns_the_updated_job(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        response = await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(receptionist),
            json={},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "accepted"
        assert body["status_label"] == "Accepted"
        assert body["accepted_by_name"] == "Test Staff"
        assert body["accepted_at"] is not None

    async def test_accept_with_an_estimate(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        friday = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()

        response = await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(receptionist),
            json={"estimated_completion": friday},
        )

        assert response.json()["estimated_completion"] == friday

    async def test_a_past_estimate_returns_422(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()

        response = await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(receptionist),
            json={"estimated_completion": yesterday},
        )

        assert response.status_code == 422

    async def test_accepting_twice_returns_409(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(receptionist),
            json={},
        )

        response = await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(receptionist),
            json={},
        )

        assert response.status_code == 409
        assert response.json()["details"]["attempted"] == "accepted"

    async def test_a_technician_cannot_accept(
        self,
        client: AsyncClient,
        make_user: MakeUser,
        auth_headers: Headers,
        booked: str,
    ) -> None:
        technician = await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)

        response = await client.post(
            f"{JOBS}/{booked}/accept",
            headers=auth_headers(technician),
            json={},
        )

        assert response.status_code == 403

    async def test_the_estimate_can_be_patched(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        friday = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()

        response = await client.patch(
            f"{JOBS}/{booked}/estimate",
            headers=auth_headers(receptionist),
            json={"estimated_completion": friday},
        )

        assert response.status_code == 200
        assert response.json()["estimated_completion"] == friday

    async def test_a_technician_cannot_set_an_estimate(
        self,
        client: AsyncClient,
        make_user: MakeUser,
        auth_headers: Headers,
        booked: str,
    ) -> None:
        # Reading the workload is fine; promising a customer a date is not a
        # technician's call, and this endpoint is a separate route from accept
        # so it needs its own proof rather than inheriting one.
        technician = await make_user(email="tech2@workshop.example", role=UserRole.TECHNICIAN)

        response = await client.patch(
            f"{JOBS}/{booked}/estimate",
            headers=auth_headers(technician),
            json={"estimated_completion": None},
        )

        assert response.status_code == 403

    async def test_the_summary_reports_the_queue(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers, booked: str
    ) -> None:
        response = await client.get(
            f"{JOBS}/summary",
            headers=auth_headers(receptionist),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["awaiting_reception"] == 1
        assert body["open_total"] == 1
        assert body["overdue"] == 0
        assert len(body["counts"]) == len(JobStatus)

    async def test_summary_is_not_shadowed_by_the_id_route(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers
    ) -> None:
        """`/summary` must not be parsed as a job id."""
        response = await client.get(
            f"{JOBS}/summary",
            headers=auth_headers(receptionist),
        )
        assert response.status_code == 200

    async def test_the_summary_requires_authentication(self, client: AsyncClient) -> None:
        assert (await client.get(f"{JOBS}/summary")).status_code == 401
