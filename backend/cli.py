"""Administrative commands.

Bootstrapping problem: creating a staff account requires an owner to be signed
in, and the first owner has no one to create them. This CLI is that entry
point, available to whoever can reach the server — deliberately not an HTTP
endpoint, which would be an unauthenticated way to mint an owner.

Usage::

    python -m backend.cli create-user --email owner@shop.com --role owner
    python -m backend.cli list-users
    python -m backend.cli purge-expired-tokens
    python -m backend.cli enrol-kiosk --name "Reception tablet"
    python -m backend.cli kiosk-status
    python -m backend.cli seed-demo
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values
from pydantic import ValidationError as PydanticValidationError

from backend import demo
from backend.core.config import get_settings
from backend.core.device_token import hash_device_token
from backend.core.exceptions import AppError
from backend.core.logging import configure_logging
from backend.database.session import Database
from backend.models.user import UserRole
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.job_assignment import JobAssignmentRepository
from backend.repositories.job_status_event import JobStatusEventRepository
from backend.repositories.kiosk_device import KioskDeviceRepository
from backend.repositories.refresh_token import RefreshTokenRepository
from backend.repositories.user import UserRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.kiosk import KioskDeviceCreate
from backend.schemas.user import UserCreate
from backend.services.auth import AuthService
from backend.services.customer import CustomerService
from backend.services.job import JobService
from backend.services.kiosk import KioskService
from backend.services.vehicle import VehicleService

logger = logging.getLogger(__name__)

# The frontend setting the kiosk reads its token from. Named here as a string
# rather than imported: backend must not depend on frontend, and this is the one
# place the two have to agree on a spelling.
KIOSK_TOKEN_VARIABLE = "CARCRM_UI_KIOSK_TOKEN"


async def _create_user(email: str, full_name: str, role: str, password: str | None) -> int:
    """Create a staff account. Returns a process exit code."""
    if password is None:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm password: "):
            print("Passwords do not match.", file=sys.stderr)  # noqa: T201 - CLI output
            return 1

    settings = get_settings()
    database = Database(settings)
    try:
        async for session in database.session():
            service = AuthService(
                users=UserRepository(session),
                refresh_tokens=RefreshTokenRepository(session),
                settings=settings,
            )
            try:
                payload = UserCreate(
                    email=email, full_name=full_name, role=UserRole(role), password=password
                )
            except PydanticValidationError as exc:
                print(f"Invalid input: {exc}", file=sys.stderr)  # noqa: T201
                return 1

            try:
                user = await service.create_user(payload)
            except AppError as exc:
                print(f"Could not create user: {exc.message}", file=sys.stderr)  # noqa: T201
                return 1

            print(f"Created {user.email} ({user.role.value}) with id {user.id}")  # noqa: T201
    finally:
        await database.dispose()
    return 0


async def _list_users() -> int:
    """Print every staff account. Returns a process exit code."""
    settings = get_settings()
    database = Database(settings)
    try:
        async for session in database.session():
            users, total = await UserRepository(session).list(limit=100)
            print(f"{total} user(s)")  # noqa: T201
            for user in users:
                state = "active" if user.is_active else "INACTIVE"
                print(f"  {user.email:<40} {user.role.value:<12} {state}")  # noqa: T201
    finally:
        await database.dispose()
    return 0


async def _purge_expired_tokens() -> int:
    """Delete refresh tokens that have expired. Returns a process exit code."""
    settings = get_settings()
    database = Database(settings)
    try:
        async for session in database.session():
            deleted = await RefreshTokenRepository(session).delete_expired(now=datetime.now(UTC))
            print(f"Deleted {deleted} expired refresh token(s)")  # noqa: T201
    finally:
        await database.dispose()
    return 0


async def _enrol_kiosk(name: str, location: str | None) -> int:
    """Enrol a kiosk terminal and print its token once. Returns an exit code."""
    settings = get_settings()
    database = Database(settings)
    try:
        async for session in database.session():
            service = KioskService(
                devices=KioskDeviceRepository(session),
                customers=CustomerService(customers=CustomerRepository(session), settings=settings),
                vehicles=VehicleService(
                    vehicles=VehicleRepository(session),
                    customers=CustomerRepository(session),
                    settings=settings,
                ),
                jobs=JobService(
                    jobs=JobRepository(session),
                    customers=CustomerRepository(session),
                    vehicles=VehicleRepository(session),
                    assignments=JobAssignmentRepository(session),
                    events=JobStatusEventRepository(session),
                    users=UserRepository(session),
                    settings=settings,
                ),
                settings=settings,
            )
            try:
                payload = KioskDeviceCreate(name=name, location=location)
            except PydanticValidationError as exc:
                print(f"Invalid input: {exc}", file=sys.stderr)  # noqa: T201
                return 1

            device, token = await service.enrol(payload)
            print(f"Enrolled '{device.name}' with id {device.id}")  # noqa: T201
            print()  # noqa: T201
            print("Device token (shown once — configure the terminal now):")  # noqa: T201
            print(f"  {token}")  # noqa: T201
            print()  # noqa: T201
            print("Set it on the kiosk as CARCRM_UI_KIOSK_TOKEN.")  # noqa: T201
    finally:
        await database.dispose()
    return 0


def _kiosk_token() -> str | None:
    """Return the kiosk token, from the environment or failing that from .env.

    The .env fallback matters because this command is most useful to someone
    diagnosing a kiosk that is turning customers away, and they will run it in
    an ordinary shell where nothing has been exported. Reading only os.environ
    would answer "not enrolled" for a terminal that is enrolled perfectly well,
    which is a worse answer than none.

    The environment wins when both are set, matching how pydantic-settings
    resolves it for the running application — including when a stale exported
    value is the actual cause of the trouble.
    """
    from_environment = os.environ.get(KIOSK_TOKEN_VARIABLE)
    if from_environment:
        return from_environment

    env_file = Path.cwd() / ".env"
    if not env_file.is_file():
        return None
    return dotenv_values(env_file).get(KIOSK_TOKEN_VARIABLE) or None


async def _kiosk_status() -> int:
    """Report whether the configured kiosk token still works.

    Exists because a terminal that has been configured but whose token the
    server no longer recognises is invisible until a customer walks up to it and
    is turned away. Setup uses this to re-enrol automatically; a person can run
    it to find out why a kiosk is refusing people.

    Returns:
        0 when the token authenticates, 1 when it is missing or rejected.
    """
    token = _kiosk_token()
    if not token:
        print(  # noqa: T201
            f"No {KIOSK_TOKEN_VARIABLE} is set, in the environment or in .env — "
            "this terminal is not enrolled."
        )
        return 1

    settings = get_settings()
    database = Database(settings)
    try:
        async for session in database.session():
            devices = KioskDeviceRepository(session)
            device = await devices.get_by_token_hash(hash_device_token(token))
            if device is None:
                print(  # noqa: T201
                    f"The {KIOSK_TOKEN_VARIABLE} in the environment matches no terminal on "
                    "this server. The database was most likely reset after the token was "
                    "issued."
                )
                return 1
            if not device.is_active:
                print(f"Terminal '{device.name}' has been revoked.")  # noqa: T201
                return 1
            print(f"Terminal '{device.name}' is enrolled and its token is valid.")  # noqa: T201
    finally:
        await database.dispose()
    return 0


async def _seed_demo(password: str | None) -> int:
    """Populate a local database with a workshop mid-week. Returns an exit code."""
    settings = get_settings()
    try:
        demo.require_safe_environment(settings)
    except demo.UnsafeEnvironmentError as exc:
        print(str(exc), file=sys.stderr)  # noqa: T201
        return 1

    database = Database(settings)
    try:
        async for session in database.session():
            result = await demo.seed(session, settings, password=password)

            print()  # noqa: T201
            print("Demo data ready.")  # noqa: T201
            print()  # noqa: T201
            print("  Sign in at http://localhost:8080 with any of these:")  # noqa: T201
            for person in result.staff:
                print(f"    {person.email:<32} {person.role.value:<12} {person.full_name}")  # noqa: T201
            print()  # noqa: T201
            print(f"  Password for all of them:  {result.password}")  # noqa: T201

            if result.kiosk_token:
                print()  # noqa: T201
                # Deliberately not "export this". The setup script writes it to
                # .env, and an exported copy in someone's shell outlives the
                # next --reset — the environment beats .env in pydantic-settings,
                # so the stale export silently wins and the kiosk turns
                # customers away with a token that looks correct in the file.
                print("  Kiosk terminal — put this in .env, then open /kiosk:")  # noqa: T201
                print(f"    CARCRM_UI_KIOSK_TOKEN={result.kiosk_token}")  # noqa: T201
                print("    (scripts/setup.sh has already done this for you)")  # noqa: T201

            if result.jobs:
                print()  # noqa: T201
                print("  Jobs, one at each stage:")  # noqa: T201
                for line in result.jobs:
                    print(f"    {line}")  # noqa: T201

            if result.tracking_url_path:
                print()  # noqa: T201
                print("  A customer tracking link (no sign-in needed):")  # noqa: T201
                print(f"    http://localhost:8080{result.tracking_url_path}")  # noqa: T201
            print()  # noqa: T201
    finally:
        await database.dispose()
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the CLI."""
    parser = argparse.ArgumentParser(prog="python -m backend.cli", description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-user", help="Create a staff account")
    create.add_argument("--email", required=True)
    create.add_argument("--full-name", required=True)
    create.add_argument("--role", required=True, choices=[role.value for role in UserRole])
    create.add_argument(
        "--password",
        help="Prompted for interactively when omitted, which keeps it out of shell history.",
    )

    kiosk = subparsers.add_parser("enrol-kiosk", help="Enrol a kiosk terminal")
    kiosk.add_argument("--name", required=True, help="How staff will recognise this terminal")
    kiosk.add_argument("--location", help="Where it stands, e.g. 'Reception desk'")

    seed = subparsers.add_parser(
        "seed-demo",
        help="Fill a local database with staff, customers and jobs at every stage",
    )
    seed.add_argument(
        "--password",
        help=(
            "Shared password for the demo accounts. Generated and printed when "
            "omitted, which is the safer default."
        ),
    )

    subparsers.add_parser(
        "kiosk-status",
        help=f"Check whether the {KIOSK_TOKEN_VARIABLE} in the environment still works",
    )
    subparsers.add_parser("list-users", help="List staff accounts")
    subparsers.add_parser("purge-expired-tokens", help="Delete expired refresh tokens")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    configure_logging(level=get_settings().log_level)

    if args.command == "create-user":
        return asyncio.run(_create_user(args.email, args.full_name, args.role, args.password))
    if args.command == "list-users":
        return asyncio.run(_list_users())
    if args.command == "purge-expired-tokens":
        return asyncio.run(_purge_expired_tokens())
    if args.command == "enrol-kiosk":
        return asyncio.run(_enrol_kiosk(args.name, args.location))
    if args.command == "seed-demo":
        return asyncio.run(_seed_demo(args.password))
    if args.command == "kiosk-status":
        return asyncio.run(_kiosk_status())

    return 1  # pragma: no cover - argparse rejects unknown commands first


if __name__ == "__main__":
    sys.exit(main())
