"""End-to-end tests for the customer endpoints, over HTTP."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient

from backend.models.user import User, UserRole
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

BASE = "/api/v1/customers"

VALID = {
    "full_name": "Priya Sharma",
    "phone": "07712345678",
    "email": "priya@example.com",
}


@pytest.fixture
async def reception(make_user: MakeUser) -> User:
    """A signed-in receptionist — the usual author of these actions."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def technician(make_user: MakeUser) -> User:
    """A technician, who may read customers but not change them."""
    return await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)


class TestCreate:
    async def test_creates_and_returns_201(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        assert response.status_code == 201
        body = response.json()
        assert body["full_name"] == "Priya Sharma"
        assert body["phone"] == "+447712345678"
        assert body["phone_display"] == "07712 345678"
        assert body["is_active"] is True

    async def test_sets_the_location_header(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        assert response.headers["Location"] == f"/api/v1/customers/{response.json()['id']}"

    async def test_duplicate_number_returns_409_with_the_existing_id(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        first = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        response = await client.post(
            BASE,
            headers=auth_headers(reception),
            json={**VALID, "full_name": "Someone Else", "phone": "+44 7712 345678"},
        )

        assert response.status_code == 409
        body = response.json()
        assert body["code"] == "conflict"
        assert body["details"]["customer_id"] == first.json()["id"]

    async def test_invalid_phone_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            BASE, headers=auth_headers(reception), json={**VALID, "phone": "nonsense"}
        )

        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"

    async def test_blank_name_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            BASE, headers=auth_headers(reception), json={**VALID, "full_name": "   "}
        )
        assert response.status_code == 422

    async def test_invalid_email_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            BASE, headers=auth_headers(reception), json={**VALID, "email": "not-an-email"}
        )
        assert response.status_code == 422

    async def test_technician_cannot_create(
        self, client: AsyncClient, technician: User, auth_headers: Headers
    ) -> None:
        response = await client.post(BASE, headers=auth_headers(technician), json=VALID)

        assert response.status_code == 403
        assert response.json()["details"]["required_roles"] == ["advisor", "owner", "reception"]

    async def test_unauthenticated_returns_401(self, client: AsyncClient) -> None:
        assert (await client.post(BASE, json=VALID)).status_code == 401


class TestRead:
    async def test_technician_may_read(
        self, client: AsyncClient, reception: User, technician: User, auth_headers: Headers
    ) -> None:
        """A technician needs the customer's name on the job sheet."""
        created = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        response = await client.get(
            f"{BASE}/{created.json()['id']}", headers=auth_headers(technician)
        )

        assert response.status_code == 200
        assert response.json()["full_name"] == "Priya Sharma"

    async def test_unknown_id_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{BASE}/{uuid.uuid4()}", headers=auth_headers(reception))

        assert response.status_code == 404
        assert response.json()["code"] == "not_found"

    async def test_malformed_id_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(f"{BASE}/not-a-uuid", headers=auth_headers(reception))
        assert response.status_code == 422

    async def test_lookup_by_phone_in_any_format(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        """The kiosk flow: recognise a returning customer from what they type."""
        await client.post(BASE, headers=auth_headers(reception), json=VALID)

        response = await client.get(
            f"{BASE}/by-phone",
            params={"phone": "+44 7712 345678"},
            headers=auth_headers(reception),
        )

        assert response.status_code == 200
        assert response.json()["full_name"] == "Priya Sharma"

    async def test_lookup_by_unknown_phone_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(
            f"{BASE}/by-phone",
            params={"phone": "07911123456"},
            headers=auth_headers(reception),
        )

        assert response.status_code == 404

    async def test_lookup_by_malformed_phone_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(
            f"{BASE}/by-phone", params={"phone": "nonsense"}, headers=auth_headers(reception)
        )
        assert response.status_code == 422

    async def test_by_phone_is_not_shadowed_by_the_id_route(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        """`/by-phone` must not be parsed as a customer id."""
        response = await client.get(
            f"{BASE}/by-phone",
            params={"phone": "07712345678"},
            headers=auth_headers(reception),
        )

        assert response.status_code in {200, 404}
        assert response.json().get("code") != "validation_error"


class TestSearch:
    async def test_lists_and_paginates(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        for index in range(4):
            await client.post(
                BASE,
                headers=auth_headers(reception),
                json={"full_name": f"Customer {index}", "phone": f"077123456{index}0"},
            )

        response = await client.get(
            BASE, params={"limit": 2, "offset": 0}, headers=auth_headers(reception)
        )

        body = response.json()
        assert body["meta"] == {"total": 4, "limit": 2, "offset": 0}
        assert len(body["items"]) == 2

    async def test_search_filters(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        await client.post(BASE, headers=auth_headers(reception), json=VALID)
        await client.post(
            BASE,
            headers=auth_headers(reception),
            json={"full_name": "John Smith", "phone": "07712345679"},
        )

        response = await client.get(
            BASE, params={"search": "smith"}, headers=auth_headers(reception)
        )

        body = response.json()
        assert body["meta"]["total"] == 1
        assert body["items"][0]["full_name"] == "John Smith"

    async def test_limit_above_the_maximum_returns_422(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.get(BASE, params={"limit": 500}, headers=auth_headers(reception))
        assert response.status_code == 422


class TestUpdate:
    async def test_partial_update(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        created = await client.post(
            BASE, headers=auth_headers(reception), json={**VALID, "notes": "Keep"}
        )
        customer_id = created.json()["id"]

        response = await client.patch(
            f"{BASE}/{customer_id}",
            headers=auth_headers(reception),
            json={"full_name": "Priya S Sharma"},
        )

        body = response.json()
        assert response.status_code == 200
        assert body["full_name"] == "Priya S Sharma"
        assert body["notes"] == "Keep"
        assert body["phone"] == "+447712345678"

    async def test_explicit_null_clears_notes(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        created = await client.post(
            BASE, headers=auth_headers(reception), json={**VALID, "notes": "Temporary"}
        )

        response = await client.patch(
            f"{BASE}/{created.json()['id']}",
            headers=auth_headers(reception),
            json={"notes": None},
        )

        assert response.json()["notes"] is None

    async def test_taking_another_number_returns_409(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        await client.post(BASE, headers=auth_headers(reception), json=VALID)
        second = await client.post(
            BASE,
            headers=auth_headers(reception),
            json={"full_name": "Other", "phone": "07712345679"},
        )

        response = await client.patch(
            f"{BASE}/{second.json()['id']}",
            headers=auth_headers(reception),
            json={"phone": "07712345678"},
        )

        assert response.status_code == 409

    async def test_technician_cannot_update(
        self, client: AsyncClient, reception: User, technician: User, auth_headers: Headers
    ) -> None:
        created = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        response = await client.patch(
            f"{BASE}/{created.json()['id']}",
            headers=auth_headers(technician),
            json={"full_name": "Hacked"},
        )

        assert response.status_code == 403

    async def test_updating_an_unknown_customer_returns_404(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.patch(
            f"{BASE}/{uuid.uuid4()}", headers=auth_headers(reception), json={"full_name": "X"}
        )
        assert response.status_code == 404


class TestArchive:
    async def test_archive_then_restore(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        created = await client.post(BASE, headers=auth_headers(reception), json=VALID)
        customer_id = created.json()["id"]

        archived = await client.post(
            f"{BASE}/{customer_id}/archive", headers=auth_headers(reception)
        )
        assert archived.status_code == 200
        assert archived.json()["is_active"] is False

        listed = await client.get(BASE, headers=auth_headers(reception))
        assert listed.json()["meta"]["total"] == 0

        with_archived = await client.get(
            BASE, params={"include_archived": True}, headers=auth_headers(reception)
        )
        assert with_archived.json()["meta"]["total"] == 1

        restored = await client.post(
            f"{BASE}/{customer_id}/restore", headers=auth_headers(reception)
        )
        assert restored.json()["is_active"] is True

    async def test_archived_customer_is_still_reachable_by_id(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        """Archiving hides from lists; it must not break existing links."""
        created = await client.post(BASE, headers=auth_headers(reception), json=VALID)
        customer_id = created.json()["id"]
        await client.post(f"{BASE}/{customer_id}/archive", headers=auth_headers(reception))

        response = await client.get(f"{BASE}/{customer_id}", headers=auth_headers(reception))

        assert response.status_code == 200

    async def test_technician_cannot_archive(
        self, client: AsyncClient, reception: User, technician: User, auth_headers: Headers
    ) -> None:
        created = await client.post(BASE, headers=auth_headers(reception), json=VALID)

        response = await client.post(
            f"{BASE}/{created.json()['id']}/archive", headers=auth_headers(technician)
        )

        assert response.status_code == 403
