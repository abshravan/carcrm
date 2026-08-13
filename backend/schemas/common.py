"""Response models shared by every endpoint.

One error shape and one page shape across the whole API means clients write the
handling code once. Success payloads are returned bare (not wrapped) so that
OpenAPI stays readable and generated clients stay ergonomic.
"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ErrorResponse(BaseModel):
    """The body returned for every non-2xx response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "code": "not_found",
                "message": "Customer 42 does not exist",
                "details": {},
            }
        }
    )

    code: str = Field(description="Stable machine-readable error identifier.")
    message: str = Field(description="Human-readable description of the failure.")
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured context, e.g. per-field validation messages.",
    )


class PageMeta(BaseModel):
    """Pagination metadata attached to every list response."""

    total: int = Field(ge=0, description="Total matching records.")
    limit: int = Field(ge=1, description="Maximum records returned per page.")
    offset: int = Field(ge=0, description="Records skipped before this page.")

    @property
    def has_more(self) -> bool:
        """Return ``True`` when further records follow this page."""
        return self.offset + self.limit < self.total


class Page(BaseModel, Generic[T]):
    """A single page of results.

    Every collection endpoint returns this so pagination never has to be
    re-invented per resource.
    """

    items: list[T]
    meta: PageMeta
