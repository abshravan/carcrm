"""End-to-end tests for the job endpoints, over HTTP."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient

from backend.models.user import User, UserRole
from backend.services.kiosk import lookup_limiter
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

JOBS = "/api/v1/jobs"
CUSTOMERS = "/api/v1/customers"
VEHICLES = "/api/v1/vehicles"
KIOSK = "/api/v1/kiosk"


@pytest.fixture(autouse=True)
def _clear_rate_limiter() -> None:
    """The kiosk limiter is module-level; keep tests independent."""
    lookup_limiter.reset()


@pytest.fixture
async def reception(make_user: MakeUser) -> User:
    """A receptionist, who books work in."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def technician(make_user: MakeUser) -> User:
    """A technician: may read jobs, may not create them."""
    return await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    """An owner, needed to enrol a kiosk terminal."""
    return await make_user(email="owner@workshop.example", role=UserRole.OWNER)


@pytest.fixture
async def booked(client: AsyncClient, reception: User, auth_headers: Headers) -> dict[str, str]:
    """A customer with a vehicle, ready to be booked in."""
    customer = await client.post(
        CUSTOMERS,
        headers=auth_headers(reception),
        json={"full_name": "Priya Sharma", "phone": "07712345678"},
    )
    customer_id = customer.json()["id"]
    vehicle = await client.post(
        VEHICLES,
        headers=auth_headers(reception),
        json={
            "registration": "AB12CDE",
            "customer_id": customer_id,
            "make": "Ford",
            "model": "Focus",
        },
    )
    return {"customer_id": customer_id, "vehicle_id": vehicle.json()["id"]}


def _job(booked: dict[str, str], **overrides: object) -> dict[str, object]:
    """Build a valid job payload."""
    body: dict[str, object] = {
        "customer_id": booked["customer_id"],
        "vehicle_id": booked["vehicle_id"],
        "visit_reason": "dent_or_scratch",
        "description": "Scuff on the rear bumper",
    }
    body.update(overrides)
    return body


class TestVisitReasons:
    async def test_staff_can_read_the_reasons(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{JOBS}/visit-reasons", headers=auth_headers(reception))

        assert response.status_code == 200
        body = response.json()
        assert {"value", "label", "requires_description"} == set(body[0])
        assert any(option["value"] == "other" for option in body)

    async def test_reasons_require_authentication(self, client: AsyncClient) -> None:
        assert (await client.get(f"{JOBS}/visit-reasons")).status_code == 401


class TestCreate:
    async def test_creates_and_returns_201(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        assert response.status_code == 201
        body = response.json()
        assert body["reference"].startswith("J-")
        assert body["status"] == "requested"
        assert body["status_label"] == "Awaiting reception"
        assert body["visit_reason_label"] == "Dent or scratch"
        assert body["source"] == "reception"
        assert body["customer"]["full_name"] == "Priya Sharma"
        assert body["vehicle"]["registration_display"] == "AB12 CDE"

    async def test_records_who_booked_it_in(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        assert response.json()["created_by_name"] == "Test Staff"

    async def test_sets_the_location_header(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))
        assert response.headers["Location"] == f"/api/v1/jobs/{response.json()['id']}"

    async def test_a_vehicle_owned_by_someone_else_returns_409(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        other = await client.post(
            CUSTOMERS,
            headers=auth_headers(reception),
            json={"full_name": "John Smith", "phone": "07712345679"},
        )

        response = await client.post(
            JOBS,
            headers=auth_headers(reception),
            json=_job(booked, customer_id=other.json()["id"]),
        )

        assert response.status_code == 409
        assert "belongs to Priya Sharma" in response.json()["message"]

    async def test_a_second_open_job_returns_409(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        first = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        assert response.status_code == 409
        assert response.json()["details"]["reference"] == first.json()["reference"]

    async def test_other_without_a_description_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(
            JOBS,
            headers=auth_headers(reception),
            json=_job(booked, visit_reason="other", description=None),
        )

        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"

    async def test_an_unknown_reason_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(
            JOBS, headers=auth_headers(reception), json=_job(booked, visit_reason="mot")
        )
        assert response.status_code == 422

    async def test_an_unknown_vehicle_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(
            JOBS, headers=auth_headers(reception), json=_job(booked, vehicle_id=str(uuid.uuid4()))
        )
        assert response.status_code == 404

    async def test_technician_cannot_create(
        self, client: AsyncClient, technician: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        response = await client.post(JOBS, headers=auth_headers(technician), json=_job(booked))

        assert response.status_code == 403
        assert response.json()["details"]["required_roles"] == ["advisor", "owner", "reception"]

    async def test_unauthenticated_returns_401(
        self, client: AsyncClient, booked: dict[str, str]
    ) -> None:
        assert (await client.post(JOBS, json=_job(booked))).status_code == 401


class TestRead:
    async def test_technician_may_read(
        self,
        client: AsyncClient,
        reception: User,
        technician: User,
        auth_headers: Headers,
        booked: dict[str, str],
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.get(
            f"{JOBS}/{created.json()['id']}", headers=auth_headers(technician)
        )

        assert response.status_code == 200

    async def test_lookup_by_reference(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))
        reference = created.json()["reference"]

        response = await client.get(
            f"{JOBS}/by-reference/{reference.lower()}", headers=auth_headers(reception)
        )

        assert response.status_code == 200
        assert response.json()["reference"] == reference

    async def test_unknown_reference_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{JOBS}/by-reference/J-99999", headers=auth_headers(reception))
        assert response.status_code == 404

    async def test_unknown_id_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{JOBS}/{uuid.uuid4()}", headers=auth_headers(reception))
        assert response.status_code == 404


class TestListAndFilter:
    async def test_lists_with_relations_embedded(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.get(JOBS, headers=auth_headers(reception))

        body = response.json()
        assert body["meta"]["total"] == 1
        assert body["items"][0]["customer"]["full_name"] == "Priya Sharma"
        assert body["items"][0]["vehicle"]["description"] == "Ford Focus"

    async def test_filter_by_status(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        requested = await client.get(
            JOBS, params={"status": "requested"}, headers=auth_headers(reception)
        )
        cancelled = await client.get(
            JOBS, params={"status": "cancelled"}, headers=auth_headers(reception)
        )

        assert requested.json()["meta"]["total"] == 1
        assert cancelled.json()["meta"]["total"] == 0

    async def test_status_filter_accepts_several_values(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.get(
            f"{JOBS}?status=requested&status=accepted", headers=auth_headers(reception)
        )

        assert response.json()["meta"]["total"] == 1

    async def test_search_by_plate(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.get(
            JOBS, params={"search": "ab12"}, headers=auth_headers(reception)
        )

        assert response.json()["meta"]["total"] == 1

    async def test_filter_by_customer(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.get(
            JOBS, params={"customer_id": booked["customer_id"]}, headers=auth_headers(reception)
        )

        assert response.json()["meta"]["total"] == 1


class TestCancel:
    async def test_cancels_and_records_the_reason(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.post(
            f"{JOBS}/{created.json()['id']}/cancel",
            headers=auth_headers(reception),
            json={"reason": "Customer went elsewhere"},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "cancelled"
        assert response.json()["cancellation_reason"] == "Customer went elsewhere"

    async def test_cancelling_twice_returns_409(
        self, client: AsyncClient, reception: User, auth_headers: Headers, booked: dict[str, str]
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))
        job_id = created.json()["id"]
        await client.post(f"{JOBS}/{job_id}/cancel", headers=auth_headers(reception), json={})

        response = await client.post(
            f"{JOBS}/{job_id}/cancel", headers=auth_headers(reception), json={}
        )

        assert response.status_code == 409

    async def test_technician_cannot_cancel(
        self,
        client: AsyncClient,
        reception: User,
        technician: User,
        auth_headers: Headers,
        booked: dict[str, str],
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.post(
            f"{JOBS}/{created.json()['id']}/cancel",
            headers=auth_headers(technician),
            json={},
        )

        assert response.status_code == 403


class TestKioskJobRequest:
    """The kiosk flow, end to end: recognise, choose, book in."""

    @pytest.fixture
    async def kiosk_headers(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> dict[str, str]:
        response = await client.post(
            f"{KIOSK}/devices", headers=auth_headers(owner), json={"name": "Reception tablet"}
        )
        return {"X-Kiosk-Token": response.json()["token"]}

    async def test_a_customer_can_book_their_car_in(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        booked: dict[str, str],
        kiosk_headers: dict[str, str],
    ) -> None:
        response = await client.post(
            f"{KIOSK}/jobs",
            headers=kiosk_headers,
            json={"vehicle_id": booked["vehicle_id"], "visit_reason": "paintwork"},
        )

        assert response.status_code == 201
        body = response.json()
        assert body["source"] == "kiosk"
        assert body["created_by_name"] is None
        assert body["reference"].startswith("J-")

    async def test_the_customer_comes_from_the_vehicle(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        booked: dict[str, str],
        kiosk_headers: dict[str, str],
    ) -> None:
        """A terminal must not be able to book a car in against someone else."""
        response = await client.post(
            f"{KIOSK}/jobs",
            headers=kiosk_headers,
            json={"vehicle_id": booked["vehicle_id"], "visit_reason": "paintwork"},
        )

        assert response.json()["customer"]["id"] == booked["customer_id"]

    async def test_the_kiosk_gets_the_same_rules_as_reception(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        booked: dict[str, str],
        kiosk_headers: dict[str, str],
    ) -> None:
        """Second open job for one vehicle is refused at the terminal too."""
        body = {"vehicle_id": booked["vehicle_id"], "visit_reason": "paintwork"}
        await client.post(f"{KIOSK}/jobs", headers=kiosk_headers, json=body)

        response = await client.post(f"{KIOSK}/jobs", headers=kiosk_headers, json=body)

        assert response.status_code == 409

    async def test_other_needs_a_description_at_the_kiosk_too(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        booked: dict[str, str],
        kiosk_headers: dict[str, str],
    ) -> None:
        response = await client.post(
            f"{KIOSK}/jobs",
            headers=kiosk_headers,
            json={"vehicle_id": booked["vehicle_id"], "visit_reason": "other"},
        )

        assert response.status_code == 422

    async def test_the_kiosk_can_read_the_reasons(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.get(f"{KIOSK}/visit-reasons", headers=kiosk_headers)

        assert response.status_code == 200
        assert len(response.json()) == 6

    async def test_a_kiosk_token_cannot_reach_the_staff_job_list(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        assert (await client.get(JOBS, headers=kiosk_headers)).status_code == 401

    async def test_a_kiosk_token_cannot_cancel_a_job(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        booked: dict[str, str],
        kiosk_headers: dict[str, str],
    ) -> None:
        created = await client.post(JOBS, headers=auth_headers(reception), json=_job(booked))

        response = await client.post(
            f"{JOBS}/{created.json()['id']}/cancel", headers=kiosk_headers, json={}
        )

        assert response.status_code == 401

    async def test_requesting_a_job_requires_a_device_token(
        self, client: AsyncClient, booked: dict[str, str]
    ) -> None:
        response = await client.post(
            f"{KIOSK}/jobs",
            json={"vehicle_id": booked["vehicle_id"], "visit_reason": "paintwork"},
        )
        assert response.status_code == 401
