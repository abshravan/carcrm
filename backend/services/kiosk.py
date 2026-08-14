"""Kiosk business rules.

Two responsibilities, kept apart deliberately:

* **Device management** — enrolling and revoking terminals. Owner-only, done
  from a staff screen or the CLI.
* **The walk-up flow** — what a customer can do standing at an enrolled
  terminal. Narrow by design: recognise me, register me, list my cars, add one.

The second is the security-sensitive half. It reuses the customer and vehicle
services rather than reaching into repositories, so the rules established in
Milestones 2 and 3 — phone normalisation, plate normalisation, duplicate
rejection, archived-customer refusal — apply identically here. A kiosk must not
be a second, laxer way into the same data.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from backend.core.config import Settings
from backend.core.device_token import (
    generate_device_token,
    hash_device_token,
    token_matches,
)
from backend.core.exceptions import AppError, NotFoundError
from backend.core.phone import normalise_phone
from backend.core.rate_limit import SlidingWindowRateLimiter
from backend.core.registration import format_registration_for_display
from backend.models.customer import Customer
from backend.models.job import Job, JobSource
from backend.models.kiosk_device import KioskDevice
from backend.models.vehicle import Vehicle
from backend.repositories.kiosk_device import KioskDeviceRepository
from backend.schemas.customer import CustomerCreate
from backend.schemas.job import JobCreate, KioskJobCreate, VisitReasonOption
from backend.schemas.kiosk import (
    KioskCustomerCreate,
    KioskDeviceCreate,
    KioskLookupResponse,
    KioskVehicleCreate,
    KioskVehicleSummary,
)
from backend.schemas.vehicle import VehicleCreate
from backend.services.customer import CustomerService
from backend.services.job import JobService
from backend.services.vehicle import VehicleService

logger = logging.getLogger(__name__)

# Generous for a real customer mistyping their number, tight enough that the
# terminal cannot be walked through a range of numbers to harvest names.
LOOKUP_LIMIT = 10
LOOKUP_WINDOW_SECONDS = 60.0

# Module-level so the window survives across requests. One process, one
# counter — see backend/core/rate_limit.py for why that is acceptable here.
lookup_limiter = SlidingWindowRateLimiter(limit=LOOKUP_LIMIT, window_seconds=LOOKUP_WINDOW_SECONDS)


class DeviceNotAuthorisedError(AppError):
    """The kiosk token is missing, unrecognised, or the device is revoked."""

    code = "device_not_authorised"
    status_code = 401


class KioskService:
    """Device enrolment and the customer-facing walk-up flow."""

    def __init__(
        self,
        *,
        devices: KioskDeviceRepository,
        customers: CustomerService,
        vehicles: VehicleService,
        jobs: JobService,
        settings: Settings,
    ) -> None:
        self._devices = devices
        self._customers = customers
        self._vehicles = vehicles
        self._jobs = jobs
        self._region = settings.default_region

    # --- Device management (owner only) ----------------------------------

    async def enrol(self, payload: KioskDeviceCreate) -> tuple[KioskDevice, str]:
        """Enrol a terminal, returning the device and its plaintext token.

        The plaintext is returned exactly once. Only its digest is persisted,
        so it cannot be recovered — a lost token means re-enrolling.
        """
        token = generate_device_token()
        device = KioskDevice(
            name=payload.name,
            location=payload.location,
            token_hash=hash_device_token(token),
            is_active=True,
        )
        await self._devices.add(device)
        logger.info("Enrolled kiosk device", extra={"device_id": str(device.id)})
        return device, token

    async def list_devices(
        self, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[KioskDevice], int]:
        """Return one page of enrolled terminals."""
        return await self._devices.list_all(limit=limit, offset=offset)

    async def set_device_active(self, device_id: uuid.UUID, *, active: bool) -> KioskDevice:
        """Revoke or restore a terminal.

        Revoking takes effect on the terminal's next request: there is no
        session to expire, because a device token is checked every time.

        Raises:
            NotFoundError: If no such device exists.
        """
        device = await self._devices.get(device_id)
        if device is None:
            msg = f"Kiosk device {device_id} does not exist"
            raise NotFoundError(msg)

        device.is_active = active
        await self._devices.save(device)
        logger.info("Set kiosk device active=%s", active, extra={"device_id": str(device_id)})
        return device

    # --- Device authentication -------------------------------------------

    async def authenticate_device(self, token: str) -> KioskDevice:
        """Resolve a device from its token, recording the check-in.

        Raises:
            DeviceNotAuthorisedError: If the token is unrecognised or the
                device has been revoked.
        """
        device = await self._devices.get_by_token_hash(hash_device_token(token))

        # The constant-time comparison is redundant after an indexed lookup on
        # the digest, but it costs nothing and keeps the check correct if the
        # lookup strategy ever changes.
        if device is None or not token_matches(token, device.token_hash):
            logger.warning("Rejected unknown kiosk token")
            msg = "This terminal is not authorised"
            raise DeviceNotAuthorisedError(msg)

        if not device.is_active:
            logger.warning("Rejected revoked kiosk device", extra={"device_id": str(device.id)})
            msg = "This terminal has been revoked"
            raise DeviceNotAuthorisedError(msg)

        device.last_seen_at = datetime.now(UTC)
        return device

    # --- The walk-up flow -------------------------------------------------

    async def lookup(self, device: KioskDevice, raw_phone: str) -> KioskLookupResponse:
        """Answer "have we met before?" for the number typed at ``device``.

        Rate-limited per device: the terminal is in a public area and would
        otherwise answer this question as fast as someone could type.

        Raises:
            ValidationError: If the number cannot be parsed.
            RateLimitExceededError: If the terminal has asked too often.
        """
        lookup_limiter.check(str(device.id))

        # Normalise before the lookup so the customer's own formatting habits
        # do not decide whether we recognise them.
        normalise_phone(raw_phone, region=self._region)
        customer = await self._customers.find_by_phone(raw_phone)

        if customer is None or not customer.is_active:
            # An archived customer is treated as unknown rather than told they
            # are archived: that is a staff-facing state, not a customer one.
            return KioskLookupResponse(known=False)

        vehicles, _ = await self._vehicles.search(customer_id=customer.id, limit=20)
        return KioskLookupResponse(
            known=True,
            customer_id=customer.id,
            first_name=_first_name(customer.full_name),
            vehicles=[self._summarise(vehicle) for vehicle in vehicles],
        )

    async def register_customer(self, payload: KioskCustomerCreate) -> Customer:
        """Register a walk-up customer.

        Delegates to the customer service, so a kiosk registration is subject
        to exactly the same normalisation and duplicate rules as one typed by
        reception.

        Raises:
            ValidationError: If the phone number cannot be parsed.
            ConflictError: If the number already belongs to a customer.
        """
        customer = await self._customers.create(
            CustomerCreate(
                full_name=payload.full_name,
                phone=payload.phone,
                email=None,
                notes=None,
            )
        )
        logger.info("Customer self-registered at kiosk", extra={"customer_id": str(customer.id)})
        return customer

    async def add_vehicle(self, payload: KioskVehicleCreate) -> Vehicle:
        """Add a vehicle for a customer standing at the terminal.

        Raises:
            ValidationError: If the plate cannot be normalised.
            NotFoundError: If the customer does not exist.
            ConflictError: If the plate belongs to another vehicle, or the
                customer is archived.
        """
        vehicle = await self._vehicles.create(
            VehicleCreate(
                registration=payload.registration,
                customer_id=payload.customer_id,
                make=payload.make,
                model=payload.model,
                vin=None,
                colour=None,
                year=payload.year,
                notes=None,
            )
        )
        logger.info("Vehicle added at kiosk", extra={"vehicle_id": str(vehicle.id)})
        return vehicle

    def visit_reasons(self) -> list[VisitReasonOption]:
        """Return the reasons a customer may choose at the terminal."""
        return self._jobs.visit_reasons()

    async def request_job(self, payload: KioskJobCreate) -> tuple[Job, str]:
        """Book a vehicle in from the terminal.

        The customer is taken from the vehicle rather than from the request, so
        a terminal cannot book a car in against somebody else. Everything after
        that is the ordinary job service, which is what keeps the kiosk from
        being a laxer route to the same record.

        Raises:
            NotFoundError: If the vehicle does not exist.
            ConflictError: If the vehicle or its owner is archived, or the
                vehicle already has an open job.
            ValidationError: If the reason needs a description and none was given.

        Returns:
            The job and its freshly minted tracking token. The token exists only
            here — the terminal turns it into a QR code the customer photographs
            on their way out, which is the one moment they can be handed it
            without an SMS.
        """
        vehicle = await self._vehicles.get(payload.vehicle_id)

        job = await self._jobs.create(
            JobCreate(
                customer_id=vehicle.customer_id,
                vehicle_id=vehicle.id,
                visit_reason=payload.visit_reason,
                description=payload.description,
            ),
            source=JobSource.KIOSK,
            created_by=None,
        )
        token = await self._jobs.mint_tracking_token(job.id)
        logger.info(
            "Job requested at kiosk",
            extra={"job_id": str(job.id), "reference": job.reference},
        )
        return job, token

    async def vehicles_for(self, customer_id: uuid.UUID) -> list[KioskVehicleSummary]:
        """Return the customer's vehicles as the kiosk shows them."""
        vehicles, _ = await self._vehicles.search(customer_id=customer_id, limit=20)
        return [self._summarise(vehicle) for vehicle in vehicles]

    def _summarise(self, vehicle: Vehicle) -> KioskVehicleSummary:
        """Reduce a vehicle to what the customer needs to recognise it."""
        return KioskVehicleSummary(
            id=vehicle.id,
            registration_display=format_registration_for_display(
                vehicle.registration, region=self._region
            ),
            description=f"{vehicle.make} {vehicle.model}",
        )


def _first_name(full_name: str) -> str:
    """Return the leading word of a name, for greeting someone by it."""
    return full_name.split()[0] if full_name.split() else full_name
