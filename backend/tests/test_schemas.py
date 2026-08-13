"""Tests for the shared response schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.schemas.common import ErrorResponse, Page, PageMeta


def test_error_response_defaults_details_to_empty() -> None:
    error = ErrorResponse(code="not_found", message="missing")
    assert error.details == {}


def test_has_more_is_true_when_records_remain() -> None:
    assert PageMeta(total=100, limit=50, offset=0).has_more is True


def test_has_more_is_false_on_the_last_page() -> None:
    assert PageMeta(total=100, limit=50, offset=50).has_more is False


def test_has_more_is_false_when_there_are_no_records() -> None:
    assert PageMeta(total=0, limit=50, offset=0).has_more is False


@pytest.mark.parametrize(
    ("total", "limit", "offset"),
    [(-1, 50, 0), (0, 0, 0), (0, 50, -1)],
)
def test_out_of_range_pagination_values_are_rejected(total: int, limit: int, offset: int) -> None:
    with pytest.raises(ValidationError):
        PageMeta(total=total, limit=limit, offset=offset)


def test_page_is_generic_over_its_item_type() -> None:
    page: Page[str] = Page(items=["a", "b"], meta=PageMeta(total=2, limit=50, offset=0))
    assert page.items == ["a", "b"]
    assert page.meta.total == 2
