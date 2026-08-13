"""Thin HTTP client for the backend API.

The UI never talks to the database. Every read and write goes through the same
REST surface a mobile client would use, which keeps one set of business rules
in one place.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from frontend.config import FrontendSettings

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Raised when the backend is unreachable or returns a failure status.

    Attributes:
        status_code: The HTTP status, or ``None`` when the request never
            completed. Callers branch on this to distinguish "wrong password"
            (401) from "the API is down".
        code: The backend's machine-readable error code, when one was returned.
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, code: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class ApiClient:
    """Async wrapper around the backend REST API.

    Args:
        settings: Frontend settings supplying the base URL and timeout.
        access_token: Staff bearer token, attached when present.
        device_token: Kiosk device token, attached when present. A client
            carries one or the other, never both — the kiosk is a terminal, not
            a signed-in person.
    """

    def __init__(
        self,
        settings: FrontendSettings,
        access_token: str | None = None,
        device_token: str | None = None,
    ) -> None:
        self._base_url = settings.api_base_url.rstrip("/")
        self._timeout = settings.request_timeout_seconds
        self._access_token = access_token
        self._device_token = device_token

    async def get(self, path: str) -> dict[str, Any]:
        """Issue a GET request and return the decoded JSON object."""
        body = await self._request("GET", path)
        if not isinstance(body, dict):
            msg = f"Expected a JSON object from {path}"
            raise ApiError(msg)
        return body

    async def get_list(self, path: str) -> list[dict[str, Any]]:
        """Issue a GET request for an endpoint that returns a JSON array.

        Separate from :meth:`get` so the shape is visible at the call site
        rather than being discovered at runtime.
        """
        body = await self._request("GET", path)
        if not isinstance(body, list):
            msg = f"Expected a JSON array from {path}"
            raise ApiError(msg)
        return body

    async def post(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Issue a POST request and return the decoded JSON object.

        A ``204 No Content`` response yields an empty dict rather than failing
        to decode.
        """
        body = await self._request("POST", path, payload)
        return body if isinstance(body, dict) else {}

    async def patch(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Issue a PATCH request and return the decoded JSON object."""
        body = await self._request("PATCH", path, payload)
        return body if isinstance(body, dict) else {}

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        """Perform a request, translating every failure into :class:`ApiError`."""
        url = f"{self._base_url}/{path.lstrip('/')}"
        headers: dict[str, str] = {}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        if self._device_token:
            headers["X-Kiosk-Token"] = self._device_token

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.request(method, url, json=payload, headers=headers)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise self._from_response(exc) from exc
        except httpx.HTTPError as exc:
            logger.warning("API unreachable at %s: %s", url, exc)
            msg = "Could not reach the API"
            raise ApiError(msg) from exc

        if response.status_code == httpx.codes.NO_CONTENT or not response.content:
            return {}
        return response.json()

    @staticmethod
    def _from_response(exc: httpx.HTTPStatusError) -> ApiError:
        """Build an :class:`ApiError` from the backend's error envelope.

        The API returns a consistent ``{code, message, details}`` body, so the
        user-facing message comes from the server rather than being invented
        here — one place decides what a failure says.
        """
        status_code = exc.response.status_code
        try:
            body = exc.response.json()
            message = body.get("message") or "The request failed"
            code = body.get("code")
        except ValueError:
            message = "The request failed"
            code = None

        logger.info("API returned %s for %s", status_code, exc.request.url)
        return ApiError(message, status_code=status_code, code=code)
