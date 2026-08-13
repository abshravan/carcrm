"""End-to-end tests for the kiosk, over HTTP.

The security-relevant assertions live here rather than at the service layer,
because what matters is what the *terminal* can reach — headers, status codes
and the exact shape of what comes back.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient

from backend.models.user import User, UserRole
from backend.services.kiosk import lookup_limiter
from backend.tests.conftest import MakeUser

Headers = Callable[[User], dict[str, str]]

KIOSK = "/api/v1/kiosk"
CUSTOMERS = "/api/v1/customers"


@pytest.fixture(autouse=True)
def _clear_rate_limiter() -> None:
    """The limiter is module-level, so one test must not exhaust another's allowance."""
    lookup_limiter.reset()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    """An owner, who alone may enrol terminals."""
    return await make_user(email="owner@workshop.example", role=UserRole.OWNER)


@pytest.fixture
async def reception(make_user: MakeUser) -> User:
    """A receptionist, who may not enrol terminals."""
    return await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)


@pytest.fixture
async def kiosk_headers(client: AsyncClient, owner: User, auth_headers: Headers) -> dict[str, str]:
    """Enrol a terminal and return its request header."""
    response = await client.post(
        f"{KIOSK}/devices", headers=auth_headers(owner), json={"name": "Reception tablet"}
    )
    return {"X-Kiosk-Token": response.json()["token"]}


class TestEnrolment:
    async def test_owner_can_enrol_and_sees_the_token_once(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            f"{KIOSK}/devices",
            headers=auth_headers(owner),
            json={"name": "Reception tablet", "location": "Front desk"},
        )

        assert response.status_code == 201
        body = response.json()
        assert body["name"] == "Reception tablet"
        assert body["token"].startswith("kiosk_")
        assert body["is_active"] is True

    async def test_the_token_is_never_returned_again(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> None:
        """It is stored hashed; listing must not leak it."""
        await client.post(f"{KIOSK}/devices", headers=auth_headers(owner), json={"name": "Tablet"})

        listed = await client.get(f"{KIOSK}/devices", headers=auth_headers(owner))

        assert "token" not in listed.text
        assert "kiosk_" not in listed.text

    async def test_reception_cannot_enrol(
        self, client: AsyncClient, reception: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            f"{KIOSK}/devices", headers=auth_headers(reception), json={"name": "Tablet"}
        )

        assert response.status_code == 403
        assert response.json()["details"]["required_roles"] == ["owner"]

    async def test_unauthenticated_cannot_enrol(self, client: AsyncClient) -> None:
        assert (await client.post(f"{KIOSK}/devices", json={"name": "X"})).status_code == 401

    async def test_a_kiosk_token_cannot_enrol_another_terminal(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """Device credentials must not escalate into staff credentials."""
        response = await client.post(
            f"{KIOSK}/devices", headers=kiosk_headers, json={"name": "Rogue tablet"}
        )

        assert response.status_code == 401

    async def test_blank_name_returns_422(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            f"{KIOSK}/devices", headers=auth_headers(owner), json={"name": "   "}
        )
        assert response.status_code == 422


class TestDeviceAuthentication:
    async def test_a_valid_token_identifies_the_terminal(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.get(f"{KIOSK}/me", headers=kiosk_headers)

        assert response.status_code == 200
        assert response.json()["name"] == "Reception tablet"

    async def test_a_missing_token_is_rejected(self, client: AsyncClient) -> None:
        response = await client.get(f"{KIOSK}/me")

        assert response.status_code == 401
        assert response.json()["code"] == "device_not_authorised"

    async def test_an_unknown_token_is_rejected(self, client: AsyncClient) -> None:
        response = await client.get(f"{KIOSK}/me", headers={"X-Kiosk-Token": "kiosk_nonsense"})
        assert response.status_code == 401

    async def test_a_staff_bearer_token_is_not_a_kiosk_token(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> None:
        """The two credential types must not be interchangeable."""
        response = await client.get(f"{KIOSK}/me", headers=auth_headers(owner))
        assert response.status_code == 401

    async def test_a_revoked_terminal_is_rejected(
        self,
        client: AsyncClient,
        owner: User,
        auth_headers: Headers,
        kiosk_headers: dict[str, str],
    ) -> None:
        device_id = (await client.get(f"{KIOSK}/me", headers=kiosk_headers)).json()["id"]

        await client.post(f"{KIOSK}/devices/{device_id}/revoke", headers=auth_headers(owner))

        response = await client.get(f"{KIOSK}/me", headers=kiosk_headers)
        assert response.status_code == 401
        assert "revoked" in response.json()["message"]

    async def test_a_restored_terminal_works_again(
        self,
        client: AsyncClient,
        owner: User,
        auth_headers: Headers,
        kiosk_headers: dict[str, str],
    ) -> None:
        device_id = (await client.get(f"{KIOSK}/me", headers=kiosk_headers)).json()["id"]
        await client.post(f"{KIOSK}/devices/{device_id}/revoke", headers=auth_headers(owner))

        await client.post(f"{KIOSK}/devices/{device_id}/restore", headers=auth_headers(owner))

        assert (await client.get(f"{KIOSK}/me", headers=kiosk_headers)).status_code == 200

    async def test_revoking_an_unknown_device_returns_404(
        self, client: AsyncClient, owner: User, auth_headers: Headers
    ) -> None:
        response = await client.post(
            f"{KIOSK}/devices/{uuid.uuid4()}/revoke", headers=auth_headers(owner)
        )
        assert response.status_code == 404


class TestLookup:
    async def test_an_unknown_number_is_a_normal_answer(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """This is how a new customer starts, so it must not be an error."""
        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "07911123456"}
        )

        assert response.status_code == 200
        assert response.json() == {
            "known": False,
            "customer_id": None,
            "first_name": None,
            "vehicles": [],
        }

    async def test_a_known_number_returns_a_first_name_and_vehicles(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        kiosk_headers: dict[str, str],
    ) -> None:
        customer = await client.post(
            CUSTOMERS,
            headers=auth_headers(reception),
            json={"full_name": "Priya Sharma", "phone": "07712345678"},
        )
        await client.post(
            "/api/v1/vehicles",
            headers=auth_headers(reception),
            json={
                "registration": "AB12CDE",
                "customer_id": customer.json()["id"],
                "make": "Ford",
                "model": "Focus",
            },
        )

        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "+44 7712 345678"}
        )

        body = response.json()
        assert body["known"] is True
        assert body["first_name"] == "Priya"
        assert body["vehicles"][0]["registration_display"] == "AB12 CDE"
        assert body["vehicles"][0]["description"] == "Ford Focus"

    async def test_the_lookup_discloses_no_more_than_a_first_name(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        kiosk_headers: dict[str, str],
    ) -> None:
        """A public terminal must not hand out surnames, emails or notes."""
        await client.post(
            CUSTOMERS,
            headers=auth_headers(reception),
            json={
                "full_name": "Priya Sharma",
                "phone": "07712345678",
                "email": "priya@example.com",
                "notes": "Prefers mornings",
            },
        )

        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "07712345678"}
        )

        assert "Sharma" not in response.text
        assert "priya@example.com" not in response.text
        assert "Prefers mornings" not in response.text

    async def test_an_archived_customer_reads_as_unknown(
        self,
        client: AsyncClient,
        reception: User,
        auth_headers: Headers,
        kiosk_headers: dict[str, str],
    ) -> None:
        """Being archived is a staff-facing state, not something to tell a customer."""
        customer = await client.post(
            CUSTOMERS,
            headers=auth_headers(reception),
            json={"full_name": "Gone Away", "phone": "07712345678"},
        )
        await client.post(
            f"{CUSTOMERS}/{customer.json()['id']}/archive", headers=auth_headers(reception)
        )

        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "07712345678"}
        )

        assert response.json()["known"] is False

    async def test_a_malformed_number_returns_422(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "nonsense"}
        )
        assert response.status_code == 422

    async def test_lookup_requires_a_device_token(self, client: AsyncClient) -> None:
        response = await client.post(f"{KIOSK}/lookup", json={"phone": "07712345678"})
        assert response.status_code == 401

    async def test_repeated_lookups_are_rate_limited(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """Stops the terminal being walked through a range of numbers."""
        statuses = []
        for index in range(15):
            response = await client.post(
                f"{KIOSK}/lookup",
                headers=kiosk_headers,
                json={"phone": f"0791112345{index % 10}"},
            )
            statuses.append(response.status_code)

        assert 429 in statuses
        limited = next(status for status in statuses if status == 429)
        assert limited == 429

    async def test_the_rate_limit_response_says_when_to_retry(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        for _ in range(15):
            response = await client.post(
                f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "07911123456"}
            )
            if response.status_code == 429:
                break

        assert response.status_code == 429
        body = response.json()
        assert body["code"] == "rate_limited"
        assert body["details"]["retry_after_seconds"] >= 0


class TestSelfRegistration:
    async def test_a_customer_can_register_themselves(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712 345678", "full_name": "Priya Sharma"},
        )

        assert response.status_code == 201
        body = response.json()
        assert body["phone"] == "+447712345678"
        assert body["full_name"] == "Priya Sharma"

    async def test_registering_then_looking_up_recognises_them(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """The end-to-end promise of the kiosk flow."""
        await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )

        response = await client.post(
            f"{KIOSK}/lookup", headers=kiosk_headers, json={"phone": "07712 345678"}
        )

        assert response.json()["known"] is True
        assert response.json()["first_name"] == "Priya"

    async def test_an_existing_number_is_a_conflict(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """The kiosk is subject to the same duplicate rule as reception."""
        await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )

        response = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "+447712345678", "full_name": "Someone Else"},
        )

        assert response.status_code == 409

    async def test_a_malformed_number_returns_422(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "nonsense", "full_name": "Priya"},
        )
        assert response.status_code == 422

    async def test_registration_requires_a_device_token(self, client: AsyncClient) -> None:
        response = await client.post(
            f"{KIOSK}/customers", json={"phone": "07712345678", "full_name": "X"}
        )
        assert response.status_code == 401


class TestVehicleAtKiosk:
    async def test_a_customer_can_add_a_vehicle(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        customer = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )

        response = await client.post(
            f"{KIOSK}/vehicles",
            headers=kiosk_headers,
            json={
                "customer_id": customer.json()["id"],
                "registration": "ab12 cde",
                "make": "Ford",
                "model": "Focus",
            },
        )

        assert response.status_code == 201
        assert response.json()["registration"] == "AB12CDE"

    async def test_a_duplicate_plate_is_rejected(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """The kiosk gets the same plate identity rule as the staff screens."""
        customer = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )
        body = {
            "customer_id": customer.json()["id"],
            "registration": "AB12CDE",
            "make": "Ford",
            "model": "Focus",
        }
        await client.post(f"{KIOSK}/vehicles", headers=kiosk_headers, json=body)

        response = await client.post(
            f"{KIOSK}/vehicles", headers=kiosk_headers, json={**body, "registration": "AB12 CDE"}
        )

        assert response.status_code == 409

    async def test_an_unknown_customer_returns_404(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        response = await client.post(
            f"{KIOSK}/vehicles",
            headers=kiosk_headers,
            json={
                "customer_id": str(uuid.uuid4()),
                "registration": "AB12CDE",
                "make": "Ford",
                "model": "Focus",
            },
        )
        assert response.status_code == 404

    async def test_listing_a_customers_vehicles(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        customer = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )
        customer_id = customer.json()["id"]
        await client.post(
            f"{KIOSK}/vehicles",
            headers=kiosk_headers,
            json={
                "customer_id": customer_id,
                "registration": "AB12CDE",
                "make": "Ford",
                "model": "Focus",
            },
        )

        response = await client.get(
            f"{KIOSK}/customers/{customer_id}/vehicles", headers=kiosk_headers
        )

        assert response.status_code == 200
        assert response.json()[0]["registration_display"] == "AB12 CDE"

    async def test_the_vehicle_list_discloses_only_what_is_needed(
        self, client: AsyncClient, kiosk_headers: dict[str, str]
    ) -> None:
        """No VIN, no notes, no owner details on a public terminal."""
        customer = await client.post(
            f"{KIOSK}/customers",
            headers=kiosk_headers,
            json={"phone": "07712345678", "full_name": "Priya Sharma"},
        )
        customer_id = customer.json()["id"]
        await client.post(
            f"{KIOSK}/vehicles",
            headers=kiosk_headers,
            json={
                "customer_id": customer_id,
                "registration": "AB12CDE",
                "make": "Ford",
                "model": "Focus",
            },
        )

        response = await client.get(
            f"{KIOSK}/customers/{customer_id}/vehicles", headers=kiosk_headers
        )

        assert set(response.json()[0]) == {"id", "registration_display", "description"}


class TestKioskCannotReachStaffData:
    """The device token must not open the staff API."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/customers",
            "/api/v1/vehicles",
            "/api/v1/auth/users",
            "/api/v1/auth/me",
        ],
    )
    async def test_staff_endpoints_reject_a_kiosk_token(
        self, client: AsyncClient, kiosk_headers: dict[str, str], path: str
    ) -> None:
        response = await client.get(path, headers=kiosk_headers)

        assert response.status_code == 401
