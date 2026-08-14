"""Tests for putting technicians on jobs.

Two things carry the weight here and are tested hardest:

* reassignment must keep the person it replaced, because losing that silently
  is the failure this table exists to prevent;
* the workload count an advisor divides by must mean what it says, which is
  narrower than "open assignment rows".
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError
from backend.models.customer import Customer
from backend.models.job import (
    ASSIGNABLE_STATUSES,
    OPEN_STATUSES,
    Job,
    JobSource,
    JobStatus,
    VisitReason,
)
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
async def advisor(make_user: MakeUser) -> User:
    """The member of staff who decides who works on what."""
    return await make_user(email="advisor@workshop.example", role=UserRole.ADVISOR)


@pytest.fixture
async def sam(make_user: MakeUser) -> User:
    """A technician."""
    return await make_user(
        email="sam@workshop.example", role=UserRole.TECHNICIAN, full_name="Sam Panel"
    )


@pytest.fixture
async def alex(make_user: MakeUser) -> User:
    """A second technician, so reassignment has somewhere to go."""
    return await make_user(
        email="alex@workshop.example", role=UserRole.TECHNICIAN, full_name="Alex Paint"
    )


async def _accepted(service: JobService, customer: Customer, vehicle: Vehicle, by: User) -> Job:
    """Create a job and take it in, which is where assignment becomes possible."""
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


class TestAssignableStatuses:
    def test_assignable_is_narrower_than_open_at_both_ends(self) -> None:
        """A job nobody has taken in, or one already finished, has no work to give."""
        assert ASSIGNABLE_STATUSES < OPEN_STATUSES
        assert JobStatus.REQUESTED not in ASSIGNABLE_STATUSES
        assert JobStatus.READY not in ASSIGNABLE_STATUSES

    def test_the_two_states_somebody_can_be_working_in(self) -> None:
        assert ASSIGNABLE_STATUSES == {JobStatus.ACCEPTED, JobStatus.IN_PROGRESS}


class TestAssign:
    async def test_assigning_records_the_technician(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        assigned = await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        assert assigned.active_assignment is not None
        assert assigned.active_assignment.technician_id == sam.id
        assert assigned.active_assignment.assigned_by_user_id == advisor.id
        assert assigned.active_assignment.unassigned_at is None

    async def test_assigning_does_not_start_the_work(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Being on a list is not the same as having picked up a spanner.

        Marking the job in progress here would tell the customer work had
        started because somebody was pencilled in on Friday afternoon.
        """
        job = await _accepted(service, customer, vehicle, advisor)

        assigned = await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        assert assigned.status is JobStatus.ACCEPTED

    async def test_a_note_is_kept(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        assigned = await service.assign(
            job.id, technician_id=sam.id, assigned_by=advisor, note="Rush job for Friday"
        )

        assert assigned.active_assignment is not None
        assert assigned.active_assignment.note == "Rush job for Friday"

    async def test_a_requested_job_cannot_be_assigned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Nobody has taken it in, so there is nothing to promise anybody's time to."""
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.KIOSK,
        )

        with pytest.raises(ConflictError, match="not been accepted"):
            await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

    async def test_a_cancelled_job_cannot_be_assigned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.cancel(job.id, reason="Customer went elsewhere")

        with pytest.raises(ConflictError, match="no work left"):
            await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

    async def test_an_unknown_job_raises_not_found(
        self, service: JobService, advisor: User, sam: User
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.assign(uuid.uuid4(), technician_id=sam.id, assigned_by=advisor)

    async def test_an_unknown_technician_raises_not_found(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        with pytest.raises(NotFoundError):
            await service.assign(job.id, technician_id=uuid.uuid4(), assigned_by=advisor)

    async def test_a_non_technician_cannot_be_assigned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        make_user: MakeUser,
    ) -> None:
        """Milestone 8's screen is reached by role, so they would never see it."""
        receptionist = await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)
        job = await _accepted(service, customer, vehicle, advisor)

        with pytest.raises(ConflictError, match="not a technician"):
            await service.assign(job.id, technician_id=receptionist.id, assigned_by=advisor)

    async def test_a_deactivated_technician_cannot_be_assigned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        make_user: MakeUser,
    ) -> None:
        """They cannot sign in to see it, so the assignment would go nowhere."""
        gone = await make_user(
            email="gone@workshop.example", role=UserRole.TECHNICIAN, is_active=False
        )
        job = await _accepted(service, customer, vehicle, advisor)

        with pytest.raises(ConflictError, match="deactivated"):
            await service.assign(job.id, technician_id=gone.id, assigned_by=advisor)

    async def test_assigning_the_same_person_twice_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Otherwise a double tap would close and reopen the same spell."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        with pytest.raises(ConflictError, match="already on"):
            await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)


class TestReassign:
    async def test_reassigning_keeps_the_person_it_replaced(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """The whole reason this is a table and not a column."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        history = await service.assignments(job.id)
        assert [a.technician_id for a in history] == [sam.id, alex.id]

    async def test_only_one_spell_stays_open(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        reassigned = await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        history = await service.assignments(job.id)
        assert [a.is_active for a in history] == [False, True]
        assert reassigned.active_assignment is not None
        assert reassigned.active_assignment.technician_id == alex.id

    async def test_the_closing_note_is_appended_not_substituted(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """Why somebody came off a job does not supersede why they went on it."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor, note="Rush job")

        await service.assign(
            job.id, technician_id=alex.id, assigned_by=advisor, note="Sam is off sick"
        )

        history = await service.assignments(job.id)
        assert history[0].note == "Rush job · Sam is off sick"

    async def test_a_technician_can_come_back_to_a_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """Two closed spells for one person is normal, and the index allows it."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        history = await service.assignments(job.id)
        assert [a.technician_id for a in history] == [sam.id, alex.id, sam.id]
        assert [a.is_active for a in history] == [False, False, True]


class TestUnassign:
    async def test_unassigning_leaves_nobody_on_the_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        cleared = await service.unassign(job.id)

        assert cleared.active_assignment is None

    async def test_the_spell_is_closed_not_deleted(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        await service.unassign(job.id, note="Pulled off for a warranty job")

        history = await service.assignments(job.id)
        assert len(history) == 1
        assert history[0].unassigned_at is not None
        assert history[0].note == "Pulled off for a warranty job"

    async def test_unassigning_an_empty_job_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        with pytest.raises(ConflictError, match="Nobody is on"):
            await service.unassign(job.id)

    async def test_somebody_can_be_put_back_on_afterwards(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Unassigning must actually free the partial unique index."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.unassign(job.id)

        back_on = await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        assert back_on.active_assignment is not None
        assert back_on.active_assignment.technician_id == sam.id


class TestWorkload:
    async def test_technicians_are_listed_with_their_load(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        people = await service.technicians()

        loads = {person.full_name: person.active_jobs for person in people}
        assert loads == {"Sam Panel": 1, "Alex Paint": 0}

    async def test_technicians_are_ordered_by_name(
        self, service: JobService, sam: User, alex: User
    ) -> None:
        """A picker that reorders itself as the workload changes is unusable."""
        people = await service.technicians()

        assert [person.full_name for person in people] == ["Alex Paint", "Sam Panel"]

    async def test_only_technicians_appear(
        self, service: JobService, sam: User, advisor: User
    ) -> None:
        people = await service.technicians()

        assert [person.id for person in people] == [sam.id]

    async def test_deactivated_technicians_are_not_offered(
        self, service: JobService, sam: User, make_user: MakeUser
    ) -> None:
        await make_user(email="gone@workshop.example", role=UserRole.TECHNICIAN, is_active=False)

        people = await service.technicians()

        assert [person.id for person in people] == [sam.id]

    async def test_a_closed_job_does_not_count_against_a_technician(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """Nobody goes back to press Unassign on a car that has been driven away.

        The assignment row stays open, so counting open rows would show Sam as
        busy forever — and that count is exactly what the next assignment
        decision is made on.
        """
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.cancel(job.id, reason="Customer went elsewhere")

        people = await service.technicians()

        assert [person.active_jobs for person in people] == [0]

    async def test_reassignment_moves_the_load_across(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        loads = {p.full_name: p.active_jobs for p in await service.technicians()}
        assert loads == {"Sam Panel": 0, "Alex Paint": 1}


class TestSearchFilters:
    async def test_unassigned_finds_work_nobody_is_on(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        _, before = await service.search(assigned=False)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        _, after = await service.search(assigned=False)

        assert (before, after) == (1, 0)

    async def test_assigned_finds_work_somebody_is_on(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        found, total = await service.search(assigned=True)

        assert total == 1
        assert found[0].id == job.id

    async def test_filtering_by_technician_returns_each_job_once(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """A job with a history must not appear once per past assignment.

        This is why the filter is an EXISTS rather than a join.
        """
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        found, total = await service.search(technician_id=sam.id)

        assert total == 1
        assert [j.id for j in found] == [job.id]

    async def test_a_past_assignment_does_not_match(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """ "Sam's jobs" means what is on the bench now, not what ever was."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        _, total = await service.search(technician_id=sam.id)

        assert total == 0

    async def test_the_summary_counts_unassigned_work(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        before = await service.summary()
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        after = await service.summary()

        assert (before.unassigned, after.unassigned) == (1, 0)

    async def test_a_requested_job_is_not_counted_as_unassigned(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
    ) -> None:
        """It is reception's queue, not the workshop's — counting it twice misleads."""
        await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.KIOSK,
        )

        summary = await service.summary()

        assert summary.awaiting_reception == 1
        assert summary.unassigned == 0


class TestJobRead:
    async def test_the_job_carries_who_is_on_it(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        response = await client.get(f"{JOBS}/{job.id}", headers=auth_headers(advisor))

        body = response.json()
        assert body["assigned_technician_name"] == "Sam Panel"
        assert body["assigned_technician_id"] == str(sam.id)
        assert body["assigned_at"] is not None

    async def test_an_unassigned_job_says_so_rather_than_omitting_it(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.get(f"{JOBS}/{job.id}", headers=auth_headers(advisor))

        body = response.json()
        assert body["assigned_technician_name"] is None
        assert body["assigned_technician_id"] is None

    async def test_every_row_in_a_list_loads_its_assignment(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        """A missing eager load raises rather than N+1-ing, so this would 500."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        response = await client.get(JOBS, headers=auth_headers(advisor))

        assert response.status_code == 200
        assert response.json()["items"][0]["assigned_technician_name"] == "Sam Panel"


class TestAssignmentOverHttp:
    async def test_an_advisor_can_assign(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(advisor),
            json={"technician_id": str(sam.id)},
        )

        assert response.status_code == 200
        assert response.json()["assigned_technician_name"] == "Sam Panel"

    async def test_reception_cannot_assign(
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
        """Reception takes vehicles in; distributing the work is a different call."""
        receptionist = await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(receptionist),
            json={"technician_id": str(sam.id)},
        )

        assert response.status_code == 403

    async def test_a_technician_cannot_assign_themselves(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(sam),
            json={"technician_id": str(sam.id)},
        )

        assert response.status_code == 403

    async def test_an_owner_can_assign(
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
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(owner),
            json={"technician_id": str(sam.id)},
        )

        assert response.status_code == 200

    async def test_assigning_a_requested_job_returns_409(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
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

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(advisor),
            json={"technician_id": str(sam.id)},
        )

        assert response.status_code == 409

    async def test_assigning_a_non_technician_returns_409(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/assign",
            headers=auth_headers(advisor),
            json={"technician_id": str(advisor.id)},
        )

        assert response.status_code == 409
        assert "not a technician" in response.json()["message"]

    async def test_unassigning_over_http(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        response = await client.post(
            f"{JOBS}/{job.id}/unassign", headers=auth_headers(advisor), json={}
        )

        assert response.status_code == 200
        assert response.json()["assigned_technician_name"] is None

    async def test_the_history_is_readable_by_any_staff(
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
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        response = await client.get(f"{JOBS}/{job.id}/assignments", headers=auth_headers(sam))

        assert response.status_code == 200
        body = response.json()
        assert [row["technician_name"] for row in body] == ["Sam Panel", "Alex Paint"]
        assert [row["is_active"] for row in body] == [False, True]
        assert body[0]["assigned_by_name"] == advisor.full_name

    async def test_the_history_of_an_unknown_job_is_404(
        self, client: AsyncClient, advisor: User, auth_headers: Headers
    ) -> None:
        response = await client.get(
            f"{JOBS}/{uuid.uuid4()}/assignments", headers=auth_headers(advisor)
        )

        assert response.status_code == 404

    async def test_the_technician_list_carries_the_workload(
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
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)

        response = await client.get(f"{JOBS}/technicians", headers=auth_headers(advisor))

        assert response.status_code == 200
        assert [(p["full_name"], p["active_jobs"]) for p in response.json()] == [
            ("Alex Paint", 0),
            ("Sam Panel", 1),
        ]

    async def test_technicians_is_not_shadowed_by_the_id_route(
        self, client: AsyncClient, advisor: User, auth_headers: Headers
    ) -> None:
        """``/jobs/technicians`` must not be parsed as ``/jobs/{job_id}``.

        FastAPI matches in declaration order, so this is a real ordering bug
        waiting to happen rather than a hypothetical one.
        """
        response = await client.get(f"{JOBS}/technicians", headers=auth_headers(advisor))

        assert response.status_code == 200
        assert isinstance(response.json(), list)

    async def test_the_workshop_queue_is_reachable_by_query(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        auth_headers: Headers,
    ) -> None:
        await _accepted(service, customer, vehicle, advisor)

        response = await client.get(
            f"{JOBS}?status=accepted&assigned=false", headers=auth_headers(advisor)
        )

        assert response.status_code == 200
        assert response.json()["meta"]["total"] == 1


class TestOneActivePerJob:
    """The partial unique index, exercised through the service."""

    async def test_the_index_permits_many_closed_spells(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """A plain unique constraint on job_id would have failed on the second."""
        job = await _accepted(service, customer, vehicle, advisor)

        for _ in range(3):
            await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
            await service.assign(job.id, technician_id=alex.id, assigned_by=advisor)

        history = await service.assignments(job.id)
        assert len(history) == 6
        assert sum(1 for a in history if a.is_active) == 1

    async def test_the_end_of_a_spell_is_never_before_its_start(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        advisor: User,
        sam: User,
    ) -> None:
        """What ``ck_job_assignments_ended_after_it_started`` guards."""
        job = await _accepted(service, customer, vehicle, advisor)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.unassign(job.id)

        history = await service.assignments(job.id)
        spell = history[0]
        assert spell.unassigned_at is not None
        assert spell.unassigned_at >= spell.assigned_at
        # SQLite hands back naive datetimes where PostgreSQL returns aware
        # ones, so the bound is compared in whichever the driver gave us.
        now = (
            datetime.now(UTC)
            if spell.unassigned_at.tzinfo
            else datetime.now(UTC).replace(tzinfo=None)
        )
        assert spell.unassigned_at <= now + timedelta(seconds=5)
