"""Tests for finishing work, handing it back, and the timeline underneath.

The structural claim being tested is that ``JobService._move`` is the only way
a job's status ever changes, so a status change without a timeline entry is
impossible rather than merely unlikely. Two tests pin that directly — one
reading the source, one walking a job through its whole life and counting.
"""

from __future__ import annotations

import inspect
import re
import uuid
from collections.abc import Callable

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
from backend.services import job as job_module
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
async def receptionist(make_user: MakeUser) -> User:
    """Who takes the vehicle in and hands it back."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def advisor(make_user: MakeUser) -> User:
    """Who gives the work out."""
    return await make_user(email="advisor@workshop.example", role=UserRole.ADVISOR)


@pytest.fixture
async def sam(make_user: MakeUser) -> User:
    """The technician."""
    return await make_user(
        email="sam@workshop.example", role=UserRole.TECHNICIAN, full_name="Sam Panel"
    )


@pytest.fixture
async def alex(make_user: MakeUser) -> User:
    """A second technician."""
    return await make_user(
        email="alex@workshop.example", role=UserRole.TECHNICIAN, full_name="Alex Paint"
    )


async def _in_progress(
    service: JobService,
    customer: Customer,
    vehicle: Vehicle,
    receptionist: User,
    advisor: User,
    technician: User,
) -> Job:
    """Walk a job all the way to being worked on."""
    job = await service.create(
        JobCreate(
            customer_id=customer.id,
            vehicle_id=vehicle.id,
            visit_reason=VisitReason.DENT_OR_SCRATCH,
            description=None,
        ),
        source=JobSource.RECEPTION,
        created_by=receptionist,
    )
    await service.accept(job.id, accepted_by=receptionist)
    await service.assign(job.id, technician_id=technician.id, assigned_by=advisor)
    return await service.start(job.id, started_by=technician)


class TestOnlyOneWayToMoveAJob:
    """The structural guarantee, tested structurally."""

    def test_status_is_only_assigned_inside_move(self) -> None:
        """Every status change must go through the method that logs it.

        Read from the source because that is where the guarantee lives. A test
        that exercised each transition would only prove the ones it knew about;
        this one fails the moment a future milestone assigns ``job.status``
        anywhere else and quietly skips the timeline.
        """
        source = inspect.getsource(job_module)
        assignments = re.findall(r"^\s*job\.status = .*$", source, flags=re.MULTILINE)

        assert len(assignments) == 1, (
            f"job.status is assigned in {len(assignments)} places; it must only be "
            "assigned inside _move, which records the timeline entry"
        )

    async def test_a_whole_life_leaves_a_complete_trail(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """Created, accepted, started, finished, handed over — five entries."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)
        await service.deliver(job.id, delivered_by=receptionist)

        timeline = await service.timeline(job.id)

        assert [(e.from_status, e.to_status) for e in timeline] == [
            (None, JobStatus.REQUESTED),
            (JobStatus.REQUESTED, JobStatus.ACCEPTED),
            (JobStatus.ACCEPTED, JobStatus.IN_PROGRESS),
            (JobStatus.IN_PROGRESS, JobStatus.READY),
            (JobStatus.READY, JobStatus.DELIVERED),
        ]

    async def test_each_entry_chains_onto_the_last(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """A gap in the chain would mean a status change went unrecorded."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        timeline = await service.timeline(job.id)

        for earlier, later in zip(timeline, timeline[1:], strict=False):
            assert later.from_status == earlier.to_status

    async def test_the_row_and_the_log_agree(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """The denormalised timestamps are the same instants as the events.

        They are written by the same method in one transaction, so they cannot
        drift without a bug — this is the test that would catch that bug.
        """
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)
        finished = await service.deliver(job.id, delivered_by=receptionist)

        when = {event.to_status: event.occurred_at for event in await service.timeline(job.id)}

        assert finished.accepted_at == when[JobStatus.ACCEPTED]
        assert finished.started_at == when[JobStatus.IN_PROGRESS]
        assert finished.ready_at == when[JobStatus.READY]
        assert finished.delivered_at == when[JobStatus.DELIVERED]


class TestTimelineContent:
    async def test_creation_has_no_previous_status(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Nothing preceded the customer walking in."""
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )

        timeline = await service.timeline(job.id)

        assert timeline[0].from_status is None
        assert timeline[0].to_status is JobStatus.REQUESTED

    async def test_a_kiosk_booking_has_no_author(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
    ) -> None:
        """Nobody was signed in, so the entry says so rather than guessing."""
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.KIOSK,
        )

        timeline = await service.timeline(job.id)

        assert timeline[0].changed_by_user_id is None

    async def test_each_entry_names_who_did_it(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        by = {e.to_status: e.changed_by_user_id for e in await service.timeline(job.id)}

        assert by[JobStatus.ACCEPTED] == receptionist.id
        assert by[JobStatus.IN_PROGRESS] == sam.id
        assert by[JobStatus.READY] == sam.id

    async def test_notes_are_kept_against_the_entry(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam, note="Blended into the wing")
        await service.deliver(
            job.id, delivered_by=receptionist, note="Collected by the customer's son"
        )

        notes = {e.to_status: e.note for e in await service.timeline(job.id)}

        assert notes[JobStatus.READY] == "Blended into the wing"
        assert notes[JobStatus.DELIVERED] == "Collected by the customer's son"

    async def test_cancellation_records_its_reason_and_its_author(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """The reason lives on the job and in the timeline, and they match."""
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )
        cancelled = await service.cancel(
            job.id, reason="Customer went elsewhere", cancelled_by=receptionist
        )

        last = (await service.timeline(job.id))[-1]

        assert last.to_status is JobStatus.CANCELLED
        assert last.note == "Customer went elsewhere"
        assert last.changed_by_user_id == receptionist.id
        assert cancelled.cancellation_reason == "Customer went elsewhere"

    async def test_a_cancelled_job_keeps_the_history_before_it(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """Withdrawing a job does not erase the work that was done on it."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.cancel(job.id, reason="Insurer wrote it off", cancelled_by=receptionist)

        timeline = await service.timeline(job.id)

        assert [e.to_status for e in timeline] == [
            JobStatus.REQUESTED,
            JobStatus.ACCEPTED,
            JobStatus.IN_PROGRESS,
            JobStatus.CANCELLED,
        ]

    async def test_an_unknown_job_raises_not_found(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.timeline(uuid.uuid4())


class TestMarkReady:
    async def test_finishing_records_when(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        ready = await service.mark_ready(job.id, finished_by=sam)

        assert ready.status is JobStatus.READY
        assert ready.ready_at is not None
        assert ready.delivered_at is None

    async def test_an_accepted_job_cannot_be_finished(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """Work has to start before it can end."""
        job = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )
        await service.accept(job.id, accepted_by=receptionist)

        with pytest.raises(ConflictError):
            await service.mark_ready(job.id, finished_by=sam)

    async def test_finishing_twice_is_rejected(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        with pytest.raises(ConflictError, match="already ready"):
            await service.mark_ready(job.id, finished_by=sam)

    async def test_another_technician_cannot_finish_it(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """Same row-level rule as starting."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        with pytest.raises(PermissionDeniedError, match="not on your bench"):
            await service.mark_ready(job.id, finished_by=alex)

    async def test_an_advisor_may_finish_it(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        ready = await service.mark_ready(job.id, finished_by=advisor)

        assert ready.status is JobStatus.READY

    async def test_a_job_whose_technician_left_can_still_be_finished(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        alex: User,
    ) -> None:
        """A car mid-repair with nobody on it must not become unfinishable.

        The bench rule only applies when there is a bench to compare against.
        """
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.unassign(job.id)

        ready = await service.mark_ready(job.id, finished_by=alex)

        assert ready.status is JobStatus.READY

    async def test_a_finished_job_leaves_the_workshop_queue(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """READY is not assignable, so it stops counting as work to give out."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        summary = await service.summary()
        _, on_bench = await service.assigned_to(sam)

        assert summary.ready_for_collection == 1
        assert summary.unassigned == 0
        assert on_bench == 0


class TestDeliver:
    async def test_handover_closes_the_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        delivered = await service.deliver(job.id, delivered_by=receptionist)

        assert delivered.status is JobStatus.DELIVERED
        assert delivered.delivered_at is not None
        assert delivered.is_open is False

    async def test_an_unfinished_job_cannot_be_handed_over(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        with pytest.raises(ConflictError):
            await service.deliver(job.id, delivered_by=receptionist)

    async def test_a_delivered_job_cannot_be_cancelled(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """That would rewrite history rather than withdraw a request."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)
        await service.deliver(job.id, delivered_by=receptionist)

        with pytest.raises(ConflictError):
            await service.cancel(job.id, reason="Changed my mind", cancelled_by=receptionist)

    async def test_the_vehicle_can_come_back_afterwards(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """Delivery closes the job, which frees the plate for the next visit."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)
        await service.deliver(job.id, delivered_by=receptionist)

        second = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )

        assert second.status is JobStatus.REQUESTED
        assert second.id != job.id

    async def test_each_visit_has_its_own_timeline(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
    ) -> None:
        """A returning car starts a new history, not an appendix to the old one."""
        first = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(first.id, finished_by=sam)
        await service.deliver(first.id, delivered_by=receptionist)

        second = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )

        assert len(await service.timeline(first.id)) == 5
        assert len(await service.timeline(second.id)) == 1


class TestOverHttp:
    async def test_the_technician_can_finish_their_own_job(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        response = await client.post(
            f"{JOBS}/{job.id}/ready",
            headers=auth_headers(sam),
            json={"note": "Blended into the wing"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        assert body["ready_at"] is not None

    async def test_another_technician_gets_403(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        alex: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        response = await client.post(f"{JOBS}/{job.id}/ready", headers=auth_headers(alex), json={})

        assert response.status_code == 403

    async def test_reception_hands_the_vehicle_back(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        response = await client.post(
            f"{JOBS}/{job.id}/deliver",
            headers=auth_headers(receptionist),
            json={"note": "Collected by the customer's son"},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "delivered"

    async def test_a_technician_cannot_hand_the_vehicle_back(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        """Handover happens at the counter, not at the bench."""
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam)

        response = await client.post(f"{JOBS}/{job.id}/deliver", headers=auth_headers(sam), json={})

        assert response.status_code == 403

    async def test_delivering_an_unfinished_job_returns_409(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        response = await client.post(
            f"{JOBS}/{job.id}/deliver", headers=auth_headers(receptionist), json={}
        )

        assert response.status_code == 409

    async def test_the_timeline_is_readable_by_any_staff(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)
        await service.mark_ready(job.id, finished_by=sam, note="Blended into the wing")

        response = await client.get(f"{JOBS}/{job.id}/timeline", headers=auth_headers(sam))

        assert response.status_code == 200
        body = response.json()
        assert [row["to_status"] for row in body] == [
            "requested",
            "accepted",
            "in_progress",
            "ready",
        ]
        assert body[0]["from_status"] is None
        assert body[0]["from_status_label"] is None
        assert body[-1]["to_status_label"] == "Ready for collection"
        assert body[-1]["changed_by_name"] == "Sam Panel"
        assert body[-1]["note"] == "Blended into the wing"

    async def test_the_timeline_of_an_unknown_job_is_404(
        self, client: AsyncClient, sam: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{JOBS}/{uuid.uuid4()}/timeline", headers=auth_headers(sam))

        assert response.status_code == 404

    async def test_the_timeline_needs_authentication(self, client: AsyncClient) -> None:
        response = await client.get(f"{JOBS}/{uuid.uuid4()}/timeline")

        assert response.status_code == 401

    async def test_the_summary_counts_work_awaiting_collection(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        advisor: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        job = await _in_progress(service, customer, vehicle, receptionist, advisor, sam)

        before = await client.get(f"{JOBS}/summary", headers=auth_headers(receptionist))
        await service.mark_ready(job.id, finished_by=sam)
        after = await client.get(f"{JOBS}/summary", headers=auth_headers(receptionist))

        assert before.json()["ready_for_collection"] == 0
        assert after.json()["ready_for_collection"] == 1
