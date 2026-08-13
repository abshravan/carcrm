"""End-to-end tests for the auth endpoints, over HTTP."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient

from backend.models.user import User, UserRole
from backend.tests.conftest import TEST_PASSWORD, MakeUser

Headers = Callable[[User], dict[str, str]]


class TestLoginEndpoint:
    async def test_login_returns_tokens_and_the_user(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)

        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["access_token"]
        assert body["refresh_token"]
        assert body["user"]["email"] == "rec@workshop.example"
        assert body["user"]["role"] == "reception"

    async def test_login_never_returns_the_password_hash(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        """The response schema has no such field — this guards against regressions."""
        await make_user(email="rec@workshop.example")

        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )

        assert "hashed_password" not in response.text
        assert "argon2" not in response.text

    async def test_wrong_password_returns_401_in_the_standard_envelope(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")

        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": "wrong-password"},
        )

        assert response.status_code == 401
        assert response.json()["code"] == "authentication_failed"

    async def test_inactive_account_returns_403(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="gone@workshop.example", is_active=False)

        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "gone@workshop.example", "password": TEST_PASSWORD},
        )

        assert response.status_code == 403
        assert response.json()["code"] == "account_inactive"

    async def test_malformed_email_returns_422(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/v1/auth/login", json={"email": "not-an-email", "password": "x"}
        )

        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"

    async def test_missing_body_returns_422(self, client: AsyncClient) -> None:
        assert (await client.post("/api/v1/auth/login", json={})).status_code == 422


class TestMeEndpoint:
    async def test_returns_the_authenticated_user(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        user = await make_user(email="rec@workshop.example")

        response = await client.get("/api/v1/auth/me", headers=auth_headers(user))

        assert response.status_code == 200
        assert response.json()["email"] == "rec@workshop.example"

    async def test_missing_header_returns_401(self, client: AsyncClient) -> None:
        response = await client.get("/api/v1/auth/me")

        assert response.status_code == 401
        assert response.json()["code"] == "authentication_failed"

    async def test_garbage_token_returns_401(self, client: AsyncClient) -> None:
        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert response.status_code == 401

    async def test_wrong_scheme_returns_401(self, client: AsyncClient) -> None:
        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )
        assert response.status_code == 401

    async def test_refresh_token_is_not_accepted_as_a_bearer(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )
        refresh_token = login.json()["refresh_token"]

        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_token}"}
        )

        assert response.status_code == 401


class TestRefreshEndpoint:
    async def test_refresh_returns_a_new_pair(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )

        response = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": login.json()["refresh_token"]}
        )

        assert response.status_code == 200
        assert response.json()["refresh_token"] != login.json()["refresh_token"]
        assert "user" not in response.json()

    async def test_replayed_token_returns_401(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )
        token = login.json()["refresh_token"]
        await client.post("/api/v1/auth/refresh", json={"refresh_token": token})

        response = await client.post("/api/v1/auth/refresh", json={"refresh_token": token})

        assert response.status_code == 401


class TestLogoutEndpoint:
    async def test_logout_returns_204_and_invalidates_the_token(
        self, client: AsyncClient, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": TEST_PASSWORD},
        )
        token = login.json()["refresh_token"]

        assert (
            await client.post("/api/v1/auth/logout", json={"refresh_token": token})
        ).status_code == 204

        replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": token})
        assert replay.status_code == 401

    async def test_logout_with_an_unknown_token_still_returns_204(
        self, client: AsyncClient
    ) -> None:
        """Idempotent: a client retrying after a dropped connection sees success."""
        response = await client.post("/api/v1/auth/logout", json={"refresh_token": "never-issued"})
        assert response.status_code == 204


class TestRoleGuards:
    @pytest.mark.parametrize("role", [UserRole.TECHNICIAN, UserRole.RECEPTION, UserRole.ADVISOR])
    async def test_non_owners_cannot_create_accounts(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers, role: UserRole
    ) -> None:
        user = await make_user(email=f"{role.value}@workshop.example", role=role)

        response = await client.post(
            "/api/v1/auth/users",
            headers=auth_headers(user),
            json={
                "email": "new@workshop.example",
                "full_name": "New Person",
                "password": "a-long-enough-password",
                "role": "technician",
            },
        )

        assert response.status_code == 403
        body = response.json()
        assert body["code"] == "permission_denied"
        assert body["details"]["required_roles"] == ["owner"]

    async def test_owner_can_create_an_account(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.post(
            "/api/v1/auth/users",
            headers=auth_headers(owner),
            json={
                "email": "tech@workshop.example",
                "full_name": "New Technician",
                "password": "a-long-enough-password",
                "role": "technician",
            },
        )

        assert response.status_code == 201
        assert response.json()["role"] == "technician"

    async def test_unauthenticated_request_to_a_guarded_route_returns_401(
        self, client: AsyncClient
    ) -> None:
        """401 not 403: the caller has not identified themselves at all."""
        response = await client.get("/api/v1/auth/users")
        assert response.status_code == 401

    async def test_duplicate_email_returns_409(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.post(
            "/api/v1/auth/users",
            headers=auth_headers(owner),
            json={
                "email": "owner@workshop.example",
                "full_name": "Duplicate",
                "password": "a-long-enough-password",
                "role": "technician",
            },
        )

        assert response.status_code == 409
        assert response.json()["code"] == "conflict"

    async def test_short_password_is_rejected(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.post(
            "/api/v1/auth/users",
            headers=auth_headers(owner),
            json={
                "email": "tech@workshop.example",
                "full_name": "Tech",
                "password": "short",
                "role": "technician",
            },
        )

        assert response.status_code == 422


class TestUserListing:
    async def test_listing_is_paginated(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)
        for index in range(4):
            await make_user(email=f"tech{index}@workshop.example", role=UserRole.TECHNICIAN)

        response = await client.get(
            "/api/v1/auth/users?limit=2&offset=0", headers=auth_headers(owner)
        )

        assert response.status_code == 200
        body = response.json()
        assert len(body["items"]) == 2
        assert body["meta"] == {"total": 5, "limit": 2, "offset": 0}

    async def test_listing_filters_by_role(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)
        await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)

        response = await client.get(
            "/api/v1/auth/users?role=technician", headers=auth_headers(owner)
        )

        body = response.json()
        assert body["meta"]["total"] == 1
        assert body["items"][0]["email"] == "tech@workshop.example"

    async def test_invalid_role_filter_returns_422(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.get("/api/v1/auth/users?role=janitor", headers=auth_headers(owner))

        assert response.status_code == 422

    async def test_limit_above_the_maximum_returns_422(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.get("/api/v1/auth/users?limit=500", headers=auth_headers(owner))

        assert response.status_code == 422


class TestAccountAdministrationEndpoints:
    async def test_owner_can_deactivate_and_reactivate(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)
        tech = await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)

        deactivated = await client.post(
            f"/api/v1/auth/users/{tech.id}/deactivate", headers=auth_headers(owner)
        )
        assert deactivated.status_code == 200
        assert deactivated.json()["is_active"] is False

        reactivated = await client.post(
            f"/api/v1/auth/users/{tech.id}/activate", headers=auth_headers(owner)
        )
        assert reactivated.status_code == 200
        assert reactivated.json()["is_active"] is True

    async def test_deactivating_an_unknown_user_returns_404(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.post(
            f"/api/v1/auth/users/{uuid.uuid4()}/deactivate", headers=auth_headers(owner)
        )

        assert response.status_code == 404
        assert response.json()["code"] == "not_found"

    async def test_malformed_uuid_returns_422(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        owner = await make_user(email="owner@workshop.example", role=UserRole.OWNER)

        response = await client.post(
            "/api/v1/auth/users/not-a-uuid/deactivate", headers=auth_headers(owner)
        )

        assert response.status_code == 422


class TestPasswordChangeEndpoint:
    async def test_password_can_be_changed_and_used(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        user = await make_user(email="rec@workshop.example")

        changed = await client.post(
            "/api/v1/auth/change-password",
            headers=auth_headers(user),
            json={"current_password": TEST_PASSWORD, "new_password": "a-brand-new-password"},
        )
        assert changed.status_code == 204

        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rec@workshop.example", "password": "a-brand-new-password"},
        )
        assert login.status_code == 200

    async def test_wrong_current_password_returns_401(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        user = await make_user(email="rec@workshop.example")

        response = await client.post(
            "/api/v1/auth/change-password",
            headers=auth_headers(user),
            json={"current_password": "wrong-password", "new_password": "a-brand-new-password"},
        )

        assert response.status_code == 401

    async def test_short_new_password_returns_422(
        self, client: AsyncClient, make_user: MakeUser, auth_headers: Headers
    ) -> None:
        user = await make_user(email="rec@workshop.example")

        response = await client.post(
            "/api/v1/auth/change-password",
            headers=auth_headers(user),
            json={"current_password": TEST_PASSWORD, "new_password": "short"},
        )

        assert response.status_code == 422


class TestOpenApi:
    async def test_guarded_routes_advertise_bearer_security(self, client: AsyncClient) -> None:
        """The lock icon in Swagger must actually reflect the guard."""
        schema = (await client.get("/openapi.json")).json()

        assert "security" in schema["paths"]["/api/v1/auth/me"]["get"]
        assert "security" not in schema["paths"]["/api/v1/auth/login"]["post"]
