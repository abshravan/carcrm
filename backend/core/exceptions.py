"""Domain-level exceptions.

Services raise these; they know nothing about HTTP. The API layer translates
them into responses in :mod:`backend.core.error_handlers`. Keeping the mapping
in one place is what lets business logic stay framework-independent.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for all expected application errors.

    Attributes:
        code: Stable, machine-readable identifier (e.g. ``"not_found"``).
        message: Human-readable description safe to return to a client.
        details: Optional structured context for the caller.
    """

    code: str = "internal_error"
    status_code: int = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(AppError):
    """A requested resource does not exist."""

    code = "not_found"
    status_code = 404


class ConflictError(AppError):
    """The request conflicts with the current state of a resource."""

    code = "conflict"
    status_code = 409


class PermissionDeniedError(AppError):
    """The caller is authenticated but not permitted to perform the action."""

    code = "permission_denied"
    status_code = 403


class ValidationError(AppError):
    """Input failed a business rule that Pydantic cannot express."""

    code = "validation_error"
    status_code = 422


class ServiceUnavailableError(AppError):
    """A dependency the request needs (database, queue) is unreachable."""

    code = "service_unavailable"
    status_code = 503
