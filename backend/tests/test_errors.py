"""Tests proving every failure path returns the standard error envelope."""

from __future__ import annotations

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, field_validator

from backend.core.exceptions import ConflictError, NotFoundError


class _Payload(BaseModel):
    quantity: int


class _CustomValidated(BaseModel):
    """Carries a validator that raises ValueError, as the real schemas do."""

    name: str

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "name cannot be blank"
            raise ValueError(msg)
        return value


def _attach_failing_routes(app: FastAPI) -> None:
    """Add routes that raise, so the handlers can be exercised in isolation."""

    @app.get("/boom/domain")
    async def domain_error() -> None:
        raise NotFoundError("Vehicle ABC-123 does not exist", details={"plate": "ABC-123"})

    @app.get("/boom/conflict")
    async def conflict_error() -> None:
        raise ConflictError("Job already accepted")

    @app.get("/boom/unexpected")
    async def unexpected_error() -> None:
        raise RuntimeError("a secret internal detail")

    @app.post("/boom/validate")
    async def validate(payload: _Payload) -> _Payload:
        return payload

    @app.post("/boom/custom-validate")
    async def custom_validate(payload: _CustomValidated) -> _CustomValidated:
        return payload


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_domain_error_maps_to_its_status_and_code(app: FastAPI) -> None:
    _attach_failing_routes(app)
    async with await _client(app) as client:
        response = await client.get("/boom/domain")

    assert response.status_code == 404
    assert response.json() == {
        "code": "not_found",
        "message": "Vehicle ABC-123 does not exist",
        "details": {"plate": "ABC-123"},
    }


async def test_conflict_error_maps_to_409(app: FastAPI) -> None:
    _attach_failing_routes(app)
    async with await _client(app) as client:
        response = await client.get("/boom/conflict")

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"


async def test_unexpected_error_is_not_leaked_to_the_client(app: FastAPI) -> None:
    _attach_failing_routes(app)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom/unexpected")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert "secret internal detail" not in body["message"]


async def test_request_validation_error_lists_offending_fields(app: FastAPI) -> None:
    _attach_failing_routes(app)
    async with await _client(app) as client:
        response = await client.post("/boom/validate", json={"quantity": "not-a-number"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["details"]["errors"]


async def test_unknown_route_uses_the_standard_envelope(app: FastAPI) -> None:
    async with await _client(app) as client:
        response = await client.get("/no/such/route")

    assert response.status_code == 404
    assert set(response.json()) == {"code", "message", "details"}


async def test_custom_validator_error_is_422_not_500(app: FastAPI) -> None:
    """Regression: Pydantic puts the ValueError object itself in ``ctx``.

    Serialising that raised TypeError inside the handler, turning a 422 into a
    500 for any schema with a custom validator.
    """
    _attach_failing_routes(app)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/boom/custom-validate", json={"name": "   "})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert "cannot be blank" in str(body["details"]["errors"])


async def test_validation_details_are_json_serialisable(app: FastAPI) -> None:
    """The whole error body must survive a round trip through JSON."""
    import json

    _attach_failing_routes(app)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/boom/custom-validate", json={"name": ""})

    json.dumps(response.json())
