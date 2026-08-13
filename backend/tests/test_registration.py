"""Unit tests for plate and VIN normalisation.

Same stakes as phone numbers: a plate that normalises inconsistently splits one
vehicle's service history across two records, silently.
"""

from __future__ import annotations

import pytest

from backend.core.exceptions import ValidationError
from backend.core.registration import (
    format_registration_for_display,
    normalise_registration,
    normalise_vin,
)


class TestNormaliseRegistration:
    @pytest.mark.parametrize(
        "raw",
        [
            "AB12CDE",
            "ab12cde",
            "AB12 CDE",
            "ab12 cde",
            "AB12-CDE",
            "  AB12CDE  ",
            "A B 1 2 C D E",
            "AB12.CDE",
        ],
    )
    def test_every_spacing_collapses_to_one_plate(self, raw: str) -> None:
        """The whole point: however it is typed, it is the same car."""
        assert normalise_registration(raw) == "AB12CDE"

    @pytest.mark.parametrize("raw", ["", "   ", "-", "  - . ", "///"])
    def test_input_with_no_alphanumerics_is_rejected(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            normalise_registration(raw)

    def test_too_short_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="between 2 and 15"):
            normalise_registration("A")

    def test_too_long_is_rejected(self) -> None:
        """Catches a fat-fingered paste of something that is not a plate."""
        with pytest.raises(ValidationError, match="between 2 and 15"):
            normalise_registration("A" * 16)

    def test_rejection_carries_the_offending_value(self) -> None:
        with pytest.raises(ValidationError) as exc:
            normalise_registration("!!!")
        assert exc.value.details["registration"] == "!!!"
        assert exc.value.status_code == 422

    @pytest.mark.parametrize("raw", ["MH12AB1234", "12D12345", "1-ABC-234", "W-AB 1234", "ABC123"])
    def test_foreign_plates_are_accepted(self, raw: str) -> None:
        """Validation is shape-only by design.

        A strict per-country pattern would reject a legitimate import, trailer
        or foreign vehicle — worse than the duplicate risk it would prevent.
        """
        assert normalise_registration(raw)


class TestDisplayFormat:
    @pytest.mark.parametrize(
        ("canonical", "expected"),
        [
            ("AB12CDE", "AB12 CDE"),
            ("A123BCD", "A123 BCD"),
            ("ABC123", "ABC 123"),
        ],
    )
    def test_gb_plates_get_conventional_spacing(self, canonical: str, expected: str) -> None:
        assert format_registration_for_display(canonical, region="GB") == expected

    def test_indian_plates_get_their_own_spacing(self) -> None:
        assert format_registration_for_display("MH12AB1234", region="IN") == "MH 12 AB 1234"

    def test_unrecognised_shape_is_returned_unchanged(self) -> None:
        """Better to show a plate as entered than to split it at an invented boundary."""
        assert format_registration_for_display("XYZQ99WW1", region="GB") == "XYZQ99WW1"

    def test_unknown_region_falls_back_to_canonical(self) -> None:
        assert format_registration_for_display("AB12CDE", region="ZZ") == "AB12CDE"

    def test_region_is_case_insensitive(self) -> None:
        assert format_registration_for_display("AB12CDE", region="gb") == "AB12 CDE"


class TestNormaliseVin:
    def test_none_stays_none(self) -> None:
        assert normalise_vin(None) is None

    def test_blank_becomes_none(self) -> None:
        """An empty VIN box must store NULL, not an empty string.

        Empty strings would collide on the unique index; NULLs do not.
        """
        assert normalise_vin("   ") is None

    def test_is_uppercased_and_stripped(self) -> None:
        assert normalise_vin(" wvwzzz1jz3w-386752 ") == "WVWZZZ1JZ3W386752"

    def test_too_short_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="between 5 and 17"):
            normalise_vin("ABC")

    def test_too_long_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="between 5 and 17"):
            normalise_vin("A" * 18)

    def test_a_vin_failing_the_iso_check_digit_is_still_accepted(self) -> None:
        """Imports, kit cars and pre-1981 vehicles carry non-conforming VINs.

        The workshop must be able to record the car in front of it.
        """
        assert normalise_vin("11111111111111111") == "1" * 17
