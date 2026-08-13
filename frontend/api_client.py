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
    """Raised when the backend is unreachable or returns a failure status."""


class ApiClient:
    """Async wrapper around the backend REST API.

    Args:
        settings: Frontend settings supplying the base URL and timeout.
    """

    def __init__(self, settings: FrontendSettings) -> None:
        self._base_url = settings.api_base_url.rstrip("/")
        self._timeout = settings.request_timeout_seconds

    async def get(self, path: str) -> dict[str, Any]:
        """Issue a GET request and return the decoded JSON body.

        Raises:
            ApiError: If the request fails or the response is not 2xx.
        """
        url = f"{self._base_url}/{path.lstrip('/')}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(url)
                response.raise_for_status()
                data: dict[str, Any] = response.json()
                return data
        except httpx.HTTPStatusError as exc:
            logger.warning("API returned %s for %s", exc.response.status_code, url)
            msg = f"API request failed with status {exc.response.status_code}"
            raise ApiError(msg) from exc
        except httpx.HTTPError as exc:
            logger.warning("API unreachable at %s: %s", url, exc)
            msg = "Could not reach the API"
            raise ApiError(msg) from exc
