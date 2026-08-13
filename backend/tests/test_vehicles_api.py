"""End-to-end tests for the vehicle endpoints, over HTTP."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient

from backend.models.user import User, UserRole
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

VEHICLES = "/api/v1/vehicles"
CUSTOMERS = "/api/v1/customers"


@pytest.fixture
async def reception(make_user: MakeUser) -> User:
    """A signed-in receptionist."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def technician(make_user: MakeUser) -> User:
    """A technician: may read vehicles, may not change them."""
    return await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)


@pytest.fixture
async def owner_id(client: AsyncClient, reception: User, auth_headers: Headers) -> str:
    """Create a customer and return their id."""
    response = await client.post(
        CUSTOMERS,
        headers=auth_headers(reception),
        json={"full_name": "Priya Sharma", "phone": "07712345678"},
    )
    customer_id: str = response.json()["id"]
    return customer_id


def _vehicle(owner: str, **overrides: object) -> dict[str, object]:
    """Build a valid vehicle payload."""
    body: dict[str, object] = {
        "registration": "AB12CDE",
        "customer_id": owner,
        "make": "Ford",
        "model": "Focus",
        "colour": "Blue",
        "year": 2019,
    }
    body.update(overrides)
    return body


class TestCreate:
    async def test_creates_and_returns_201(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        response = await client.post(
            VEHICLES,
            headers=auth_headers(reception),
            json=_vehicle(owner_id, registration="ab12 cde"),
        )

        assert response.status_code == 201
        body = response.json()
        assert body["registration"] == "AB12CDE"
        assert body["registration_display"] == "AB12 CDE"
        assert body["customer"]["full_name"] == "Priya Sharma"
        assert body["is_active"] is True

    async def test_sets_the_location_header(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )
        assert response.headers["Location"] == f"/api/v1/vehicles/{response.json()['id']}"

    async def test_duplicate_plate_returns_409_naming_the_keeper(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        first = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        response = await client.post(
            VEHICLES,
            headers=auth_headers(reception),
            json=_vehicle(owner_id, registration="AB12 CDE"),
        )

        assert response.status_code == 409
        body = response.json()
        assert body["details"]["vehicle_id"] == first.json()["id"]
        assert "Priya Sharma" in body["message"]

    async def test_unknown_customer_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(str(uuid.uuid4()))
        )
        assert response.status_code == 404

    async def test_archived_customer_returns_409(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        await client.post(f"{CUSTOMERS}/{owner_id}/archive", headers=auth_headers(reception))

        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        assert response.status_code == 409
        assert "archived" in response.json()["message"]

    async def test_invalid_plate_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id, registration="!!!")
        )
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"

    async def test_blank_make_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id, make="   ")
        )
        assert response.status_code == 422

    @pytest.mark.parametrize("year", [1800, 2200])
    async def test_implausible_year_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str, year: int
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id, year=year)
        )
        assert response.status_code == 422

    async def test_technician_cannot_create(
        self, client: AsyncClient, technician: User, auth_headers: Headers, owner_id: str
    ) -> None:
        response = await client.post(
            VEHICLES, headers=auth_headers(technician), json=_vehicle(owner_id)
        )

        assert response.status_code == 403
        assert response.json()["details"]["required_roles"] == ["advisor", "owner", "reception"]

    async def test_unauthenticated_returns_401(self, client: AsyncClient, owner_id: str) -> None:
        assert (await client.post(VEHICLES, json=_vehicle(owner_id))).status_code == 401


class TestRead:
    async def test_technician_may_read(
        self,
        client: AsyncClient,
        reception: User,
        technician: User,
        auth_headers: Headers,
        owner_id: str,
    ) -> None:
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        response = await client.get(
            f"{VEHICLES}/{created.json()['id']}", headers=auth_headers(technician)
        )

        assert response.status_code == 200
        assert response.json()["customer"]["full_name"] == "Priya Sharma"

    async def test_lookup_by_registration_ignores_spacing(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        await client.post(VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id))

        response = await client.get(
            f"{VEHICLES}/by-registration",
            params={"registration": "ab12 cde"},
            headers=auth_headers(reception),
        )

        assert response.status_code == 200
        assert response.json()["make"] == "Ford"

    async def test_unknown_plate_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(
            f"{VEHICLES}/by-registration",
            params={"registration": "ZZ99ZZZ"},
            headers=auth_headers(reception),
        )
        assert response.status_code == 404

    async def test_malformed_plate_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(
            f"{VEHICLES}/by-registration",
            params={"registration": "!!!"},
            headers=auth_headers(reception),
        )
        assert response.status_code == 422

    async def test_by_registration_is_not_shadowed_by_the_id_route(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        """`/by-registration` must not be parsed as a vehicle id."""
        response = await client.get(
            f"{VEHICLES}/by-registration",
            params={"registration": "AB12CDE"},
            headers=auth_headers(reception),
        )
        assert response.status_code in {200, 404}

    async def test_unknown_id_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{VEHICLES}/{uuid.uuid4()}", headers=auth_headers(reception))
        assert response.status_code == 404


class TestSearch:
    async def test_lists_with_owners_embedded(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        """Every row carries its owner — no N+1, no lazy-load explosion."""
        for plate in ("AB12CDE", "XY34ZAB"):
            await client.post(
                VEHICLES,
                headers=auth_headers(reception),
                json=_vehicle(owner_id, registration=plate),
            )

        response = await client.get(VEHICLES, headers=auth_headers(reception))

        body = response.json()
        assert body["meta"]["total"] == 2
        assert all(item["customer"]["full_name"] == "Priya Sharma" for item in body["items"])

    async def test_search_by_owner_name(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        await client.post(VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id))

        response = await client.get(
            VEHICLES, params={"search": "sharma"}, headers=auth_headers(reception)
        )

        assert response.json()["meta"]["total"] == 1

    async def test_filter_by_customer(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        await client.post(VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id))

        response = await client.get(
            VEHICLES, params={"customer_id": owner_id}, headers=auth_headers(reception)
        )

        assert response.json()["meta"]["total"] == 1

    async def test_pagination(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        for index in range(4):
            await client.post(
                VEHICLES,
                headers=auth_headers(reception),
                json=_vehicle(owner_id, registration=f"AB1{index}CDE"),
            )

        response = await client.get(
            VEHICLES, params={"limit": 2, "offset": 0}, headers=auth_headers(reception)
        )

        assert response.json()["meta"] == {"total": 4, "limit": 2, "offset": 0}


class TestUpdateAndTransfer:
    async def test_partial_update(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        response = await client.patch(
            f"{VEHICLES}/{created.json()['id']}",
            headers=auth_headers(reception),
            json={"colour": "Red"},
        )

        body = response.json()
        assert response.status_code == 200
        assert body["colour"] == "Red"
        assert body["make"] == "Ford"

    async def test_transfer_to_another_customer(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        buyer = await client.post(
            CUSTOMERS,
            headers=auth_headers(reception),
            json={"full_name": "John Smith", "phone": "07712345679"},
        )
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        response = await client.patch(
            f"{VEHICLES}/{created.json()['id']}",
            headers=auth_headers(reception),
            json={"customer_id": buyer.json()["id"]},
        )

        assert response.status_code == 200
        assert response.json()["customer"]["full_name"] == "John Smith"

    async def test_technician_cannot_update(
        self,
        client: AsyncClient,
        reception: User,
        technician: User,
        auth_headers: Headers,
        owner_id: str,
    ) -> None:
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        response = await client.patch(
            f"{VEHICLES}/{created.json()['id']}",
            headers=auth_headers(technician),
            json={"colour": "Red"},
        )

        assert response.status_code == 403


class TestArchive:
    async def test_archive_then_restore(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )
        vehicle_id = created.json()["id"]

        archived = await client.post(
            f"{VEHICLES}/{vehicle_id}/archive", headers=auth_headers(reception)
        )
        assert archived.json()["is_active"] is False

        listed = await client.get(VEHICLES, headers=auth_headers(reception))
        assert listed.json()["meta"]["total"] == 0

        with_archived = await client.get(
            VEHICLES, params={"include_archived": True}, headers=auth_headers(reception)
        )
        assert with_archived.json()["meta"]["total"] == 1

        restored = await client.post(
            f"{VEHICLES}/{vehicle_id}/restore", headers=auth_headers(reception)
        )
        assert restored.json()["is_active"] is True

    async def test_archived_plate_still_blocks_re_registration(
        self, client: AsyncClient, reception: User, auth_headers: Headers, owner_id: str
    ) -> None:
        created = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )
        await client.post(
            f"{VEHICLES}/{created.json()['id']}/archive", headers=auth_headers(reception)
        )

        response = await client.post(
            VEHICLES, headers=auth_headers(reception), json=_vehicle(owner_id)
        )

        assert response.status_code == 409
