"""Tests for a technician picking work up.

The rule worth the most attention is the one a route guard cannot express: a
technician may start *their own* job and nobody else's. That is authorisation
about a particular row, so it is checked in the service, and it is the kind of
gap that stays quiet until two technicians are working on the same car.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from backend.models.customer import Customer
from backend.models.job import Job, JobSource, JobStatus, VisitReason
from backend.models.user import User, UserRole
from backend.models.vehicle import Vehicle
from backend.repositories.customer import CustomerRepository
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
def service(job_service: JobService) -> JobService:
    """Alias the shared fixture under the name these tests read best with."""
    return job_service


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
async def second_vehicle(
    sqlite_session: AsyncSession, settings: Settings, customer: Customer
) -> Vehicle:
    """A second car, so one technician can hold two jobs."""
    vehicles = VehicleService(
        vehicles=VehicleRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        settings=settings,
    )
    return await vehicles.create(
        VehicleCreate(
            registration="XY34ZAB",
            customer_id=customer.id,
            make="Volkswagen",
            model="Golf",
            vin=None,
            colour=None,
            year=None,
            notes=None,
        )
    )


@pytest.fixture
async def advisor(make_user: MakeUser) -> User:
    """The member of staff who gives the work out."""
    return await make_user(email="advisor@workshop.example", role=UserRole.ADVISOR)


@pytest.fixture
async def sam(make_user: MakeUser) -> User:
    """The technician the work goes to."""
    return await make_user(
        email="sam@workshop.example", role=UserRole.TECHNICIAN, full_name="Sam Panel"
    )


@pytest.fixture
async def alex(make_user: MakeUser) -> User:
    """A second technician, whose bench is somebody else's business."""
    return await make_user(
        email="alex@workshop.example", role=UserRole.TECHNICIAN, full_name="Alex Paint"
    )


async def _accepted(service: JobService, customer: Customer, vehicle: Vehicle, by: User) -> Job:
    """Book a vehicle in and take it in."""
    job = await service.create(
        JobCreate(
            customer_id=customer.id,
            vehicle_id=vehicle.id,
            visit_reason=VisitReason.DENT_OR_SCRATCH,
            description=None,
        ),
        source=JobSource.RECEPTION,
        created_by=by,
    )
    return await service.accept(job.id, accepted_by=by)


async def _on_the_bench(
    service: JobService, customer: Customer, vehicle: Vehicle, advisor: User, technician: User
) -> Job:
    """Book a vehicle in, take it in, and put a technician on it."""
    job = await _accepted(service, customer, vehicle, advisor)
    return await service.assign(job.id, technician_id=technician.id, assigned_by=advisor)


class TestStart:
    async def test_starting_moves_the_job_into_progress(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        started = await service.start(job.id, started_by=sam)

        assert started.status is JobStatus.IN_PROGRESS
        assert started.started_at is not None

    async def test_started_at_is_distinct_from_accepted_at(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Three different answers to "when did this begin?", all recorded."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        started = await service.start(job.id, started_by=sam)

        assert started.accepted_at is not None
        assert started.active_assignment is not None
        assert started.started_at is not None
        assert started.started_at >= started.accepted_at
        assert started.started_at >= started.active_assignment.assigned_at

    async def test_the_technician_stays_on_the_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Starting is a status change, not a change of who is on it."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        started = await service.start(job.id, started_by=sam)

        assert started.active_assignment is not None
        assert started.active_assignment.technician_id == sam.id

    async def test_an_unassigned_job_cannot_be_started(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
    ) -> None:
        """It would be in bits with no screen able to say whose it was."""
        job = await _accepted(service, customer, vehicle, advisor)

        with pytest.raises(ConflictError, match="Nobody is on"):
            await service.start(job.id, started_by=advisor)

    async def test_a_requested_job_cannot_be_started(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
    ) -> None:
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.KIOSK,
        )

        with pytest.raises(ConflictError):
            await service.start(job.id, started_by=advisor)

    async def test_starting_twice_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Otherwise a second tap would overwrite when work began."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.start(job.id, started_by=sam)

        with pytest.raises(ConflictError, match="already in progress"):
            await service.start(job.id, started_by=sam)

    async def test_a_cancelled_job_cannot_be_started(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.cancel(job.id, reason="Customer went elsewhere")

        with pytest.raises(ConflictError):
            await service.start(job.id, started_by=sam)

    async def test_an_unknown_job_raises_not_found(self, service: JobService, sam: User) -> None:
        with pytest.raises(NotFoundError):
            await service.start(uuid.uuid4(), started_by=sam)


class TestWhoMayStart:
    async def test_a_technician_cannot_start_somebody_elses_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """The rule a route guard cannot express — it is about this row."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        with pytest.raises(PermissionDeniedError, match="not on your bench"):
            await service.start(job.id, started_by=alex)

    async def test_the_job_is_untouched_by_a_refused_start(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        with pytest.raises(PermissionDeniedError):
            await service.start(job.id, started_by=alex)

        unchanged = await service.get(job.id)
        assert unchanged.status is JobStatus.ACCEPTED
        assert unchanged.started_at is None

    async def test_an_advisor_may_start_on_a_technicians_behalf(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Somebody with their hands full of filler is not finding a tablet."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        started = await service.start(job.id, started_by=advisor)

        assert started.status is JobStatus.IN_PROGRESS

    async def test_an_owner_may_start(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        make_user: MakeUser,
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        started = await service.start(job.id, started_by=owner)

        assert started.status is JobStatus.IN_PROGRESS

    async def test_a_technician_can_start_after_being_handed_the_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """Reassignment moves who may act, not just who is displayed."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        with pytest.raises(PermissionDeniedError):
            await service.start(job.id, started_by=sam)

        started = await service.start(job.id, started_by=alex)
        assert started.status is JobStatus.IN_PROGRESS


class TestMyBench:
    async def test_only_my_jobs_are_returned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        second_vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        mine = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await _on_the_bench(service, customer, second_vehicle, advisor, alex)

        found, total = await service.assigned_to(sam)

        assert total == 1
        assert [job.id for job in found] == [mine.id]

    async def test_a_started_job_is_still_on_the_bench(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """In progress is work in hand, not work finished."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.start(job.id, started_by=sam)

        _, total = await service.assigned_to(sam)

        assert total == 1

    async def test_a_cancelled_job_leaves_the_bench(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """The assignment row stays open, so without the status filter the
        list would only ever grow."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.cancel(job.id, reason="Customer went elsewhere")

        _, total = await service.assigned_to(sam)

        assert total == 0

    async def test_being_taken_off_clears_the_bench(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.unassign(job.id)

        _, total = await service.assigned_to(sam)

        assert total == 0

    async def test_a_past_job_does_not_come_back(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """ "My work" means now, not everything I have ever touched."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        _, sams = await service.assigned_to(sam)
        _, alexs = await service.assigned_to(alex)

        assert (sams, alexs) == (0, 1)

    async def test_somebody_with_no_assignments_gets_an_empty_bench(
        self, service: JobService, advisor: User
    ) -> None:
        """An advisor has none, which is why the screen is technicians only."""
        found, total = await service.assigned_to(advisor)

        assert (found, total) == ([], 0)


class TestStartOverHttp:
    async def test_the_assigned_technician_can_start(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        response = await client.post(f"{JOBS}/{job.id}/start", headers=auth_headers(sam))

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "in_progress"
        assert body["started_at"] is not None

    async def test_another_technician_gets_403(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
        auth_headers: Headers,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        response = await client.post(f"{JOBS}/{job.id}/start", headers=auth_headers(alex))

        assert response.status_code == 403
        assert "not on your bench" in response.json()["message"]

    async def test_reception_may_not_start(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        make_user: MakeUser,
        auth_headers: Headers,
    ) -> None:
        """Taking a vehicle in and putting work in hand are different decisions.

        Same split as assignment: reception owns the counter, the workshop owns
        the benches.
        """
        receptionist = await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        response = await client.post(f"{JOBS}/{job.id}/start", headers=auth_headers(receptionist))

        assert response.status_code == 403

    async def test_starting_an_unassigned_job_returns_409(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(f"{JOBS}/{job.id}/start", headers=auth_headers(advisor))

        assert response.status_code == 409
        assert "Nobody is on" in response.json()["message"]

    async def test_starting_needs_authentication(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        response = await client.post(f"{JOBS}/{job.id}/start")

        assert response.status_code == 401

    async def test_my_bench_over_http(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        second_vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
        auth_headers: Headers,
    ) -> None:
        await _on_the_bench(service, customer, vehicle, advisor, sam)
        await _on_the_bench(service, customer, second_vehicle, advisor, alex)

        response = await client.get(f"{JOBS}/mine", headers=auth_headers(sam))

        assert response.status_code == 200
        body = response.json()
        assert body["meta"]["total"] == 1
        assert body["items"][0]["assigned_technician_name"] == "Sam Panel"

    async def test_mine_is_not_shadowed_by_the_id_route(
        self, client: AsyncClient, sam: User, auth_headers: Headers
    ) -> None:
        """``/jobs/mine`` must not be parsed as ``/jobs/{job_id}``."""
        response = await client.get(f"{JOBS}/mine", headers=auth_headers(sam))

        assert response.status_code == 200
        assert "items" in response.json()

    async def test_my_bench_needs_authentication(self, client: AsyncClient) -> None:
        response = await client.get(f"{JOBS}/mine")

        assert response.status_code == 401

    async def test_the_status_filter_is_honoured(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)
        await service.start(job.id, started_by=sam)

        accepted = await client.get(f"{JOBS}/mine?status=accepted", headers=auth_headers(sam))
        in_progress = await client.get(f"{JOBS}/mine?status=in_progress", headers=auth_headers(sam))

        assert accepted.json()["meta"]["total"] == 0
        assert in_progress.json()["meta"]["total"] == 1

    async def test_the_workshop_sees_the_job_move(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        """The advisor's dashboard counts must follow the technician's action."""
        job = await _on_the_bench(service, customer, vehicle, advisor, sam)

        before = await client.get(f"{JOBS}/summary", headers=auth_headers(advisor))
        await service.start(job.id, started_by=sam)
        after = await client.get(f"{JOBS}/summary", headers=auth_headers(advisor))

        def in_progress(payload: dict[str, Any]) -> int:
            count: int = next(
                row["count"] for row in payload["counts"] if row["status"] == "in_progress"
            )
            return count

        assert in_progress(before.json()) == 0
        assert in_progress(after.json()) == 1
