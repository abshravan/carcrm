"""Unit tests for phone normalisation.

These carry weight beyond their size: normalisation is what makes "one person,
one record" true, and a regression here creates duplicate customers silently.
"""

from __future__ import annotations

import pytest

from backend.core.exceptions import ValidationError
from backend.core.phone import format_for_display, normalise_phone


class TestNormalise:
    @pytest.mark.parametrize(
        "raw",
        [
            "07712345678",
            "07712 345678",
            "+447712345678",
            "+44 7712 345678",
            "(07712) 345678",
            "0 7 7 1 2 3 4 5 6 7 8",
            "  07712345678  ",
            "0044 7712 345678",
            "07712-345678",
        ],
    )
    def test_every_common_format_collapses_to_one_value(self, raw: str) -> None:
        """The whole point: however it is typed, it is the same customer."""
        assert normalise_phone(raw, region="GB") == "+447712345678"

    def test_region_decides_how_a_local_number_is_read(self) -> None:
        """The same digits mean different people in different countries."""
        assert normalise_phone("9876543210", region="IN") == "+919876543210"
        assert normalise_phone("2015550123", region="US") == "+12015550123"

    def test_international_prefix_overrides_the_region(self) -> None:
        assert normalise_phone("+919876543210", region="GB") == "+919876543210"

    @pytest.mark.parametrize("raw", ["", "   ", "not a phone", "12", "abcdefghij", "+", "00000"])
    def test_unparseable_input_is_rejected(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            normalise_phone(raw, region="GB")

    def test_rejection_carries_the_offending_value(self) -> None:
        """Reception needs to see what was rejected, not just that it was."""
        with pytest.raises(ValidationError) as exc:
            normalise_phone("12", region="GB")

        assert exc.value.details["phone"] == "12"
        assert exc.value.status_code == 422

    def test_a_number_valid_elsewhere_is_rejected_for_the_wrong_region(self) -> None:
        with pytest.raises(ValidationError):
            normalise_phone("07712345678", region="US")


class TestDisplay:
    def test_local_numbers_use_national_format(self) -> None:
        """How a receptionist reads it back to the customer."""
        assert format_for_display("+447712345678", region="GB") == "07712 345678"

    def test_foreign_numbers_keep_their_prefix(self) -> None:
        assert format_for_display("+919876543210", region="GB").startswith("+91")

    def test_a_shared_country_code_still_reads_as_national(self) -> None:
        """Regression: +44 covers Guernsey, Jersey and the Isle of Man.

        Comparing region codes made these render international, so an ordinary
        list showed "+44 7911 123451" beside its neighbours' "07911 123451".
        """
        assert format_for_display("+447911123451", region="GB") == "07911 123451"

    def test_malformed_stored_value_is_returned_unchanged(self) -> None:
        """A display helper must never be the thing that breaks a page."""
        assert format_for_display("garbage", region="GB") == "garbage"
