"""Translation of exceptions into HTTP responses.

Registered once on the app. Because every failure funnels through here, the
error body is guaranteed to match :class:`~backend.schemas.common.ErrorResponse`
regardless of where the failure originated.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.exceptions import AppError
from backend.schemas.common import ErrorResponse

logger = logging.getLogger(__name__)


def _render(status_code: int, payload: ErrorResponse) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=payload.model_dump())


async def _handle_app_error(_: Request, exc: Exception) -> JSONResponse:
    """Return the response described by a domain error."""
    assert isinstance(exc, AppError)  # noqa: S101 - guaranteed by the handler registry
    logger.info("Domain error: %s", exc.message, extra={"error_code": exc.code})
    return _render(
        exc.status_code,
        ErrorResponse(code=exc.code, message=exc.message, details=exc.details),
    )


async def _handle_http_error(_: Request, exc: Exception) -> JSONResponse:
    """Normalise FastAPI/Starlette ``HTTPException`` into the standard shape."""
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    return _render(
        exc.status_code,
        ErrorResponse(code="http_error", message=str(exc.detail)),
    )


async def _handle_request_validation(_: Request, exc: Exception) -> JSONResponse:
    """Report request-schema violations with per-field detail."""
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    return _render(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorResponse(
            code="validation_error",
            message="Request validation failed",
            details={"errors": exc.errors()},
        ),
    )


async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
    """Log the traceback and return an opaque 500.

    Internal details are deliberately withheld from the client; the traceback
    goes to the logs where operators can find it.
    """
    logger.exception("Unhandled exception", exc_info=exc)
    return _render(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        ErrorResponse(code="internal_error", message="An unexpected error occurred"),
    )


def register_error_handlers(app: FastAPI) -> None:
    """Attach every exception handler to ``app``."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_request_validation)
    app.add_exception_handler(Exception, _handle_unexpected)
