"""Demo data for walking through the application by hand.

Every screen in this system is a queue of something, and a queue with nothing in
it teaches you nothing. Clicking a job from "booked in" all the way to
"collected" takes four sign-ins and a dozen taps, so exploring the app from an
empty database means doing that before you can see the reception dashboard with
anything on it at all.

So this builds a workshop mid-week: jobs at every stage, one of them overdue,
one cancelled, one already collected, and two waiting at the counter. Along with
staff for each role and a kiosk terminal already enrolled.

**Refuses to run outside a local or development environment.** It writes staff
accounts with a shared password and invents customers; both are fine on a laptop
and neither is fine anywhere else. The environment check is the only thing
standing between "handy" and "a data breach", so it is not overridable by a
flag.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.device_token import generate_device_token, hash_device_token
from backend.core.security import hash_password
from backend.models.job import Job, JobSource, VisitReason
from backend.models.kiosk_device import KioskDevice
from backend.models.user import User, UserRole
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.job_assignment import JobAssignmentRepository
from backend.repositories.job_status_event import JobStatusEventRepository
from backend.repositories.user import UserRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.customer import CustomerCreate
from backend.schemas.job import JobCreate
from backend.schemas.vehicle import VehicleCreate
from backend.services.customer import CustomerService
from backend.services.job import JobService
from backend.services.vehicle import VehicleService

logger = logging.getLogger(__name__)

# Environments where inventing data and sharing one password is acceptable.
# Settings.environment is a Literal of exactly four values, so this is stated as
# the two that are safe rather than as a list of aliases: an earlier version
# also allowed "dev" and "development", which no configuration can ever hold and
# which therefore only made the rule look more permissive than it was.
SAFE_ENVIRONMENTS = frozenset({"local", "test"})


class UnsafeEnvironmentError(RuntimeError):
    """Refuses to seed anything that is not obviously a developer's machine."""


@dataclass(frozen=True)
class DemoStaff:
    """One seeded account, as it should be reported to whoever is testing."""

    email: str
    full_name: str
    role: UserRole


# The domain is `.example`, reserved by RFC 2606 for exactly this and — unlike
# `.test` and `.local` — accepted by email-validator. The first version used
# `.test`, which the seeding wrote happily (it inserts User rows directly, see
# _create_staff) and the login endpoint then refused as a special-use name. Five
# accounts, a printed password, and not one of them able to sign in.
STAFF: tuple[DemoStaff, ...] = (
    DemoStaff("owner@carbodyworks.example", "Olive Owner", UserRole.OWNER),
    DemoStaff("reception@carbodyworks.example", "Rita Reception", UserRole.RECEPTION),
    DemoStaff("advisor@carbodyworks.example", "Adam Advisor", UserRole.ADVISOR),
    DemoStaff("sam@carbodyworks.example", "Sam Panel", UserRole.TECHNICIAN),
    DemoStaff("alex@carbodyworks.example", "Alex Paint", UserRole.TECHNICIAN),
)


@dataclass(frozen=True)
class DemoResult:
    """What was created, so the caller can print it."""

    password: str
    kiosk_token: str | None
    staff: tuple[DemoStaff, ...]
    jobs: list[str]
    tracking_url_path: str | None


# The workshop, mid-week. Each entry is one customer with one car and a job
# taken to a particular stage, chosen so that every screen has something on it.
#
# The numbers are not Ofcom's 07700 900xxx drama range, tempting as that is:
# libphonenumber knows those are reserved and rejects them, so the seeding
# would fail on its first customer. These are ordinary valid GB mobiles.
_SCENARIOS: tuple[tuple[str, str, str, str, str, VisitReason, str, str], ...] = (
    # name, phone, plate, make, model, reason, description, stage
    (
        "Priya Sharma",
        "07712000101",
        "AB12 CDE",
        "Ford",
        "Focus",
        VisitReason.DENT_OR_SCRATCH,
        "Scuffed rear bumper, needs filling and blending",
        "ready",
    ),
    (
        "Tom Wheeler",
        "07712000102",
        "XY34 ZAB",
        "Volkswagen",
        "Golf",
        VisitReason.ACCIDENT_REPAIR,
        "Front wing damaged in a car park",
        "in_progress",
    ),
    (
        "Aisha Khan",
        "07712000103",
        "LM56 NOP",
        "Vauxhall",
        "Corsa",
        VisitReason.PAINTWORK,
        "Full respray, colour match to the sample provided",
        "overdue",
    ),
    (
        "Danny Croft",
        "07712000104",
        "QR78 STU",
        "BMW",
        "3 Series",
        VisitReason.INSURANCE_CLAIM,
        "Rear quarter panel, claim reference INS-4471",
        "assigned",
    ),
    (
        "Margaret Bell",
        "07712000105",
        "VW90 XYZ",
        "Nissan",
        "Micra",
        VisitReason.ESTIMATE_ONLY,
        "Wants a price for the scratches along the door",
        "requested",
    ),
    (
        "Joseph Ncube",
        "07712000106",
        "CD34 EFG",
        "Toyota",
        "Yaris",
        VisitReason.OTHER,
        "Wing mirror hanging off after a hedge",
        "kiosk_requested",
    ),
    (
        "Elena Rossi",
        "07712000107",
        "HJ56 KLM",
        "Audi",
        "A3",
        VisitReason.DENT_OR_SCRATCH,
        "Door ding from the supermarket",
        "delivered",
    ),
    (
        "Wes Okafor",
        "07712000108",
        "NP78 QRS",
        "Kia",
        "Ceed",
        VisitReason.PAINTWORK,
        "Lacquer peeling on the roof",
        "cancelled",
    ),
)


def require_safe_environment(settings: Settings) -> None:
    """Refuse to seed anything that is not obviously a developer's machine.

    Raises:
        UnsafeEnvironmentError: When the environment is not a known-local one.
    """
    if settings.environment.lower() not in SAFE_ENVIRONMENTS:
        msg = (
            f"Refusing to seed demo data in environment {settings.environment!r}. "
            f"This writes staff accounts sharing one password and invents customer "
            f"records. Allowed only in: {', '.join(sorted(SAFE_ENVIRONMENTS))}."
        )
        raise UnsafeEnvironmentError(msg)


async def seed(
    session: AsyncSession, settings: Settings, *, password: str | None = None
) -> DemoResult:
    """Populate an empty database with a workshop mid-week.

    Idempotent in the only sense that matters for a demo: if the staff accounts
    already exist it leaves everything alone and reports what is there, so
    running the setup script twice does not produce eight more Ford Focuses.

    Raises:
        UnsafeEnvironmentError: If the environment is not a local one.
    """
    require_safe_environment(settings)

    existing = await session.scalar(select(User).where(User.email == STAFF[0].email))
    if existing is not None:
        logger.info("Demo data already present; leaving it alone")
        return DemoResult(
            password="(unchanged — the accounts already existed)",
            kiosk_token=None,
            staff=STAFF,
            jobs=[],
            tracking_url_path=None,
        )

    # Generated, not hardcoded. Printed once by the caller, the same bargain as
    # every other credential this system issues.
    chosen = password or f"Demo-{secrets.token_urlsafe(9)}"
    await _create_staff(session, chosen)
    kiosk_token = await _enrol_kiosk(session)

    jobs, tracking = await _create_jobs(session, settings)
    return DemoResult(
        password=chosen,
        kiosk_token=kiosk_token,
        staff=STAFF,
        jobs=jobs,
        tracking_url_path=tracking,
    )


async def _create_staff(session: AsyncSession, password: str) -> None:
    """Create one account per role, all sharing the demo password."""
    # Hashed once: Argon2 is deliberately slow, and five accounts would
    # otherwise add a noticeable pause to the setup script.
    digest = hash_password(password)
    for person in STAFF:
        session.add(
            User(
                email=person.email,
                full_name=person.full_name,
                hashed_password=digest,
                role=person.role,
                is_active=True,
            )
        )
    await session.flush()


async def _enrol_kiosk(session: AsyncSession) -> str:
    """Enrol a terminal and return its plaintext token."""
    token = generate_device_token()
    session.add(
        KioskDevice(
            name="Reception tablet",
            location="Front desk",
            token_hash=hash_device_token(token),
            is_active=True,
        )
    )
    await session.flush()
    return token


def _services(
    session: AsyncSession, settings: Settings
) -> tuple[CustomerService, VehicleService, JobService]:
    """Build the three services the seeding needs.

    Deliberately the same services the API uses rather than direct inserts: if
    demo data could be created by a route the application itself does not
    allow, the demo would stop resembling the product.
    """
    customers = CustomerService(customers=CustomerRepository(session), settings=settings)
    vehicles = VehicleService(
        vehicles=VehicleRepository(session),
        customers=CustomerRepository(session),
        settings=settings,
    )
    jobs = JobService(
        jobs=JobRepository(session),
        customers=CustomerRepository(session),
        vehicles=VehicleRepository(session),
        assignments=JobAssignmentRepository(session),
        events=JobStatusEventRepository(session),
        users=UserRepository(session),
        settings=settings,
    )
    return customers, vehicles, jobs


async def _create_jobs(session: AsyncSession, settings: Settings) -> tuple[list[str], str | None]:
    """Create the customers, vehicles and jobs, each taken to its stage."""
    customers, vehicles, jobs = _services(session, settings)

    # Looked up by role rather than by a repeated address literal. Spelling the
    # emails out twice is how the domain came to be wrong in one place and right
    # in the other; STAFF is now the only place they appear.
    by_role: dict[UserRole, list[User]] = {}
    for person in STAFF:
        account = await session.scalar(select(User).where(User.email == person.email))
        assert account is not None  # noqa: S101 - created moments ago by _create_staff
        by_role.setdefault(person.role, []).append(account)

    reception = by_role[UserRole.RECEPTION][0]
    advisor = by_role[UserRole.ADVISOR][0]
    sam, alex = by_role[UserRole.TECHNICIAN]

    summary: list[str] = []
    tracking_path: str | None = None

    for name, phone, plate, make, model, reason, description, stage in _SCENARIOS:
        customer = await customers.create(
            CustomerCreate(full_name=name, phone=phone, email=None, notes=None)
        )
        vehicle = await vehicles.create(
            VehicleCreate(
                registration=plate,
                customer_id=customer.id,
                make=make,
                model=model,
                vin=None,
                colour=None,
                year=None,
                notes=None,
            )
        )
        source = JobSource.KIOSK if stage == "kiosk_requested" else JobSource.RECEPTION
        job = await jobs.create(
            JobCreate(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                visit_reason=reason,
                description=description,
            ),
            source=source,
            created_by=None if source is JobSource.KIOSK else reception,
        )

        technician = sam if plate[0] < "M" else alex
        await _advance(
            jobs, job, stage, reception=reception, advisor=advisor, technician=technician
        )

        if stage == "ready" and tracking_path is None:
            # One link printed by the setup script, so the tracking page can be
            # opened without first hunting through the UI for the button.
            tracking_path = f"/track/{await jobs.mint_tracking_token(job.id)}"

        summary.append(f"{job.reference}  {plate:<9} {name:<16} {stage}")

    return summary, tracking_path


async def _advance(
    jobs: JobService,
    job: Job,
    stage: str,
    *,
    reception: User,
    advisor: User,
    technician: User,
) -> None:
    """Walk a job forward to the stage this scenario wants it at."""
    if stage in {"requested", "kiosk_requested"}:
        return

    if stage == "cancelled":
        await jobs.cancel(
            job.id, reason="Customer decided to claim on insurance", cancelled_by=reception
        )
        return

    # Everything else is accepted first. The overdue one is promised a day that
    # has already passed, which is the only way to produce an overdue job
    # without waiting — the API refuses a past date on the way in, correctly.
    promised = datetime.now(UTC).date() + timedelta(days=4)
    await jobs.accept(job.id, accepted_by=reception, estimated_completion=promised)

    if stage == "accepted":
        return

    await jobs.assign(job.id, technician_id=technician.id, assigned_by=advisor)
    if stage == "assigned":
        return

    await jobs.start(job.id, started_by=technician)
    if stage in {"in_progress", "overdue"}:
        if stage == "overdue":
            await _age_the_promise(jobs, job)
        return

    await jobs.mark_ready(job.id, finished_by=technician, note="Blended into the wing")
    if stage == "ready":
        return

    if stage == "delivered":
        await jobs.deliver(job.id, delivered_by=reception, note="Collected by the customer")


async def _age_the_promise(jobs: JobService, job: Job) -> None:
    """Push a promised date into the past.

    Written directly rather than through ``set_estimated_completion``, which
    correctly refuses a date that has already gone. A job becomes overdue by the
    calendar moving, not by anybody entering a past date, and this is the only
    way to simulate that without waiting four days.
    """
    current = await jobs.get(job.id)
    current.estimated_completion = datetime.now(UTC).date() - timedelta(days=2)
