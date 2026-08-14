"""Tests for the customer tracking link and the public page behind it.

Two things carry the weight, and both are about what is *absent*:

* the public response must not leak staff names, internal notes, the
  cancellation reason or any identifier that reaches another record — a test
  asserts on the whole payload rather than on individual fields, so a field
  added to the model later cannot slip out unnoticed;
* a wrong token and a made-up token must be indistinguishable, or the page
  becomes a way to test whether a link ever existed.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import NotFoundError
from backend.core.tracking_token import (
    generate_tracking_token,
    hash_tracking_token,
    tokens_match,
)
from backend.models.customer import Customer
from backend.models.job import Job, JobSource, VisitReason
from backend.models.user import User, UserRole
from backend.models.vehicle import Vehicle
from backend.repositories.customer import CustomerRepository
from backend.repositories.vehicle import VehicleRepository
from backend.routers import tracking as tracking_router
from backend.schemas.customer import CustomerCreate
from backend.schemas.job import JobCreate
from backend.schemas.vehicle import VehicleCreate
from backend.services.customer import CustomerService
from backend.services.job import JobService
from backend.services.vehicle import VehicleService
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

JOBS = "/api/v1/jobs"
TRACK = "/api/v1/track"


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    """Give each test the full allowance.

    The limiter is module-level so its window survives across requests, which
    is the point in production and a source of cross-test bleed here.
    """
    tracking_router.track_limiter._events.clear()  # noqa: SLF001 - test seam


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
    """Who books the vehicle in."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def sam(make_user: MakeUser) -> User:
    """A technician, so the timeline has a name on it to leak."""
    return await make_user(
        email="sam@workshop.example", role=UserRole.TECHNICIAN, full_name="Sam Panel"
    )


async def _booked(service: JobService, customer: Customer, vehicle: Vehicle, by: User) -> Job:
    """Create a job."""
    return await service.create(
        JobCreate(
            customer_id=customer.id,
            vehicle_id=vehicle.id,
            visit_reason=VisitReason.DENT_OR_SCRATCH,
            description="Scuffed rear bumper",
        ),
        source=JobSource.RECEPTION,
        created_by=by,
    )


class TestTokens:
    def test_tokens_are_long_and_unpredictable(self) -> None:
        """Guessing has to be off the table — the token is the whole credential."""
        tokens = {generate_tracking_token() for _ in range(100)}

        assert len(tokens) == 100
        assert all(len(token) >= 40 for token in tokens)

    def test_no_prefix_advertises_what_the_string_is(self) -> None:
        """Unlike a kiosk token, this one travels in a URL a customer forwards."""
        assert not generate_tracking_token().startswith(("track_", "job_", "carcrm"))

    def test_hashing_is_stable_and_token_specific(self) -> None:
        token = generate_tracking_token()

        assert hash_tracking_token(token) == hash_tracking_token(token)
        assert hash_tracking_token(token) != hash_tracking_token(generate_tracking_token())

    def test_matching_accepts_only_the_real_token(self) -> None:
        token = generate_tracking_token()
        digest = hash_tracking_token(token)

        assert tokens_match(token, digest) is True
        assert tokens_match(generate_tracking_token(), digest) is False

    def test_the_digest_fits_the_column(self) -> None:
        """The column is varchar(64); a hex SHA-256 is exactly that."""
        assert len(hash_tracking_token(generate_tracking_token())) == 64


class TestMinting:
    async def test_a_new_job_gets_no_token_until_asked(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """The service does not mint; the endpoints that can hand it over do."""
        job = await _booked(service, customer, vehicle, receptionist)

        assert job.tracking_token_hash is None

    async def test_minting_stores_only_the_digest(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)

        token = await service.mint_tracking_token(job.id)

        stored = await service.get(job.id)
        assert stored.tracking_token_hash == hash_tracking_token(token)
        assert stored.tracking_token_hash != token

    async def test_the_token_finds_its_job(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        found = await service.find_by_tracking_token(token)

        assert found.id == job.id

    async def test_re_issuing_invalidates_the_previous_link(
        self,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """The cost of storing only a digest, and the reason the UI says so."""
        job = await _booked(service, customer, vehicle, receptionist)
        first = await service.mint_tracking_token(job.id)

        second = await service.mint_tracking_token(job.id)

        assert first != second
        assert (await service.find_by_tracking_token(second)).id == job.id
        with pytest.raises(NotFoundError):
            await service.find_by_tracking_token(first)

    async def test_an_unknown_token_is_not_found(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.find_by_tracking_token(generate_tracking_token())

    async def test_minting_for_an_unknown_job_raises(self, service: JobService) -> None:
        with pytest.raises(NotFoundError):
            await service.mint_tracking_token(uuid.uuid4())

    async def test_two_jobs_get_different_tokens(
        self,
        service: JobService,
        sqlite_session: AsyncSession,
        settings: Settings,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        vehicles = VehicleService(
            vehicles=VehicleRepository(sqlite_session),
            customers=CustomerRepository(sqlite_session),
            settings=settings,
        )
        second_vehicle = await vehicles.create(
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
        first = await _booked(service, customer, vehicle, receptionist)
        second = await service.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=second_vehicle.id,
                visit_reason=VisitReason.PAINTWORK,
                description=None,
            ),
            source=JobSource.RECEPTION,
            created_by=receptionist,
        )

        one = await service.mint_tracking_token(first.id)
        two = await service.mint_tracking_token(second.id)

        assert one != two
        assert (await service.find_by_tracking_token(one)).id == first.id
        assert (await service.find_by_tracking_token(two)).id == second.id


class TestWhatTheCustomerIsShown:
    async def test_the_payload_carries_exactly_these_fields(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Asserted as a whole set, not field by field.

        A field added to the public model later shows up here as a failure,
        which is the only way this stays a decision rather than a drift.
        """
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        response = await client.get(f"{TRACK}/{token}")

        assert set(response.json()) == {
            "reference",
            "status",
            "status_label",
            "status_detail",
            "visit_reason_label",
            "registration",
            "vehicle_description",
            "estimated_completion",
            "is_finished",
            "timeline",
        }

    async def test_nothing_about_staff_or_the_customer_leaks(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        sam: User,
        make_user: MakeUser,
    ) -> None:
        """The whole body, searched for everything it must never contain."""
        advisor = await make_user(email="adv@workshop.example", role=UserRole.ADVISOR)
        job = await _booked(service, customer, vehicle, receptionist)
        await service.accept(job.id, accepted_by=receptionist)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.start(job.id, started_by=sam)
        await service.mark_ready(job.id, finished_by=sam, note="Filler was a nightmare")
        token = await service.mint_tracking_token(job.id)

        body = (await client.get(f"{TRACK}/{token}")).text

        for secret in (
            "Sam Panel",  # the technician
            "Test Staff",  # the receptionist
            "Filler was a nightmare",  # an internal note
            "07712345678",  # the customer's phone
            "+447712345678",
            str(job.id),  # the internal identifier
            str(customer.id),
            str(sam.id),
            token,  # the credential, echoed back
        ):
            assert secret not in body, f"public response leaked {secret!r}"

    async def test_a_cancellation_reason_is_not_published(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Why a job was withdrawn is a staff note, whatever it says."""
        job = await _booked(service, customer, vehicle, receptionist)
        await service.cancel(
            job.id, reason="Customer was abusive on the phone", cancelled_by=receptionist
        )
        token = await service.mint_tracking_token(job.id)

        body = (await client.get(f"{TRACK}/{token}")).text

        assert "abusive" not in body

    async def test_the_status_is_in_the_customers_words(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """ "Awaiting reception" is workshop vocabulary, not an answer."""
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        payload = (await client.get(f"{TRACK}/{token}")).json()

        assert payload["status_label"] == "Booked in"
        assert "Awaiting reception" not in payload["status_label"]
        assert payload["status_detail"].endswith(".")

    async def test_the_timeline_has_stages_and_dates_only(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)
        await service.accept(job.id, accepted_by=receptionist)
        token = await service.mint_tracking_token(job.id)

        timeline = (await client.get(f"{TRACK}/{token}")).json()["timeline"]

        assert [entry["label"] for entry in timeline] == ["Booked in", "Accepted by the workshop"]
        assert all(set(entry) == {"status", "label", "occurred_at"} for entry in timeline)

    async def test_the_plate_is_shown_the_way_a_person_writes_it(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        payload = (await client.get(f"{TRACK}/{token}")).json()

        assert payload["registration"] == "AB12 CDE"
        assert payload["vehicle_description"] == "Ford Focus"

    async def test_is_finished_marks_the_end_of_the_road(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        sam: User,
        make_user: MakeUser,
    ) -> None:
        advisor = await make_user(email="adv@workshop.example", role=UserRole.ADVISOR)
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        assert (await client.get(f"{TRACK}/{token}")).json()["is_finished"] is False

        await service.accept(job.id, accepted_by=receptionist)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.start(job.id, started_by=sam)
        await service.mark_ready(job.id, finished_by=sam)
        await service.deliver(job.id, delivered_by=receptionist)

        assert (await client.get(f"{TRACK}/{token}")).json()["is_finished"] is True


class TestTheLinkIsTheOnlyCredential:
    async def test_no_sign_in_is_needed(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """The whole point: a customer has no account and never will."""
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        response = await client.get(f"{TRACK}/{token}")

        assert response.status_code == 200

    async def test_a_made_up_token_and_a_stale_one_look_the_same(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Otherwise the page tells you whether a link ever existed."""
        job = await _booked(service, customer, vehicle, receptionist)
        stale = await service.mint_tracking_token(job.id)
        await service.mint_tracking_token(job.id)

        invented = await client.get(f"{TRACK}/{generate_tracking_token()}")
        replaced = await client.get(f"{TRACK}/{stale}")

        assert invented.status_code == replaced.status_code == 404
        assert invented.json()["message"] == replaced.json()["message"]

    async def test_a_job_id_is_not_a_tracking_token(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        """Knowing the internal id must not be enough to read the page."""
        job = await _booked(service, customer, vehicle, receptionist)
        await service.mint_tracking_token(job.id)

        response = await client.get(f"{TRACK}/{job.id}")

        assert response.status_code == 404

    async def test_rubbish_short_enough_to_be_a_typo_is_rejected_early(
        self, client: AsyncClient
    ) -> None:
        """A path length bound keeps obvious nonsense off the database."""
        response = await client.get(f"{TRACK}/nope")

        assert response.status_code == 422

    async def test_sweeping_the_keyspace_is_rate_limited(self, client: AsyncClient) -> None:
        """Keyed by caller, so a sweep across many tokens is what gets stopped."""
        codes = set()
        for _ in range(tracking_router.LOOKUP_LIMIT + 5):
            codes.add((await client.get(f"{TRACK}/{generate_tracking_token()}")).status_code)

        assert 429 in codes


class TestIssuingOverHttp:
    async def test_booking_a_vehicle_in_returns_a_link(
        self,
        client: AsyncClient,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        auth_headers: Headers,
    ) -> None:
        """The token has to reach a human at some point, and this is the moment."""
        response = await client.post(
            JOBS,
            headers=auth_headers(receptionist),
            json={
                "customer_id": str(customer.id),
                "vehicle_id": str(vehicle.id),
                "visit_reason": "paintwork",
            },
        )

        assert response.status_code == 201
        token = response.json()["tracking_token"]
        assert (await client.get(f"{TRACK}/{token}")).status_code == 200

    async def test_fetching_a_job_never_returns_the_token(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        auth_headers: Headers,
    ) -> None:
        """It exists once, at minting. Nowhere else can hand it out."""
        job = await _booked(service, customer, vehicle, receptionist)
        await service.mint_tracking_token(job.id)

        one = await client.get(f"{JOBS}/{job.id}", headers=auth_headers(receptionist))
        listed = await client.get(JOBS, headers=auth_headers(receptionist))

        assert "tracking_token" not in one.json()
        assert "tracking_token" not in listed.text
        assert "tracking_token_hash" not in listed.text

    async def test_reception_can_issue_a_replacement(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        auth_headers: Headers,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)
        original = await service.mint_tracking_token(job.id)

        response = await client.post(
            f"{JOBS}/{job.id}/tracking-link", headers=auth_headers(receptionist)
        )

        assert response.status_code == 200
        replacement = response.json()["token"]
        assert replacement != original
        assert (await client.get(f"{TRACK}/{replacement}")).status_code == 200
        assert (await client.get(f"{TRACK}/{original}")).status_code == 404

    async def test_a_technician_cannot_issue_one(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        sam: User,
        auth_headers: Headers,
    ) -> None:
        """Handing a customer a link is counter work."""
        job = await _booked(service, customer, vehicle, receptionist)

        response = await client.post(f"{JOBS}/{job.id}/tracking-link", headers=auth_headers(sam))

        assert response.status_code == 403

    async def test_issuing_needs_authentication(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        job = await _booked(service, customer, vehicle, receptionist)

        response = await client.post(f"{JOBS}/{job.id}/tracking-link")

        assert response.status_code == 401

    async def test_issuing_for_an_unknown_job_is_404(
        self, client: AsyncClient, receptionist: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            f"{JOBS}/{uuid.uuid4()}/tracking-link", headers=auth_headers(receptionist)
        )

        assert response.status_code == 404


class TestTheCustomerSeesProgress:
    async def test_the_page_follows_the_workshop(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        sam: User,
        make_user: MakeUser,
    ) -> None:
        """One link, read at four points in the job's life."""
        advisor = await make_user(email="adv@workshop.example", role=UserRole.ADVISOR)
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        async def label() -> str:
            payload = (await client.get(f"{TRACK}/{token}")).json()
            return str(payload["status_label"])

        seen = [await label()]
        await service.accept(job.id, accepted_by=receptionist)
        seen.append(await label())
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.start(job.id, started_by=sam)
        seen.append(await label())
        await service.mark_ready(job.id, finished_by=sam)
        seen.append(await label())

        assert seen == [
            "Booked in",
            "Accepted by the workshop",
            "Being worked on",
            "Ready to collect",
        ]

    async def test_the_link_keeps_working_after_collection(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
        sam: User,
        make_user: MakeUser,
    ) -> None:
        """People check after the fact; a dead link then looks like a fault."""
        advisor = await make_user(email="adv@workshop.example", role=UserRole.ADVISOR)
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)
        await service.accept(job.id, accepted_by=receptionist)
        await service.assign(job.id, technician_id=sam.id, assigned_by=advisor)
        await service.start(job.id, started_by=sam)
        await service.mark_ready(job.id, finished_by=sam)
        await service.deliver(job.id, delivered_by=receptionist)

        payload = (await client.get(f"{TRACK}/{token}")).json()

        assert payload["status_label"] == "Collected"
        assert len(payload["timeline"]) == 5

    async def test_the_promised_day_is_shown_when_there_is_one(
        self,
        client: AsyncClient,
        service: JobService,
        customer: Customer,
        vehicle: Vehicle,
        receptionist: User,
    ) -> None:
        from datetime import UTC, datetime, timedelta

        friday = datetime.now(UTC).date() + timedelta(days=3)
        job = await _booked(service, customer, vehicle, receptionist)
        token = await service.mint_tracking_token(job.id)

        before = (await client.get(f"{TRACK}/{token}")).json()
        await service.accept(job.id, accepted_by=receptionist, estimated_completion=friday)
        after = (await client.get(f"{TRACK}/{token}")).json()

        assert before["estimated_completion"] is None
        assert after["estimated_completion"] == friday.isoformat()
