"""Vehicle registration plate normalisation.

Same identity problem as phone numbers, one layer down: ``AB12 CDE``,
``ab12cde`` and ``AB12-CDE`` are one vehicle, and letting them become three
records means a car's service history fragments silently.

The asymmetry with phone numbers is deliberate. libphonenumber can *validate* a
number because the world's numbering plans are catalogued; plate formats are
not, and a strict per-country pattern would reject a legitimate import, a
trailer, or a foreign vehicle — turning a data-entry screen into an argument.
So normalisation is strict (one canonical form) and validation is permissive
(shape only, not format).
"""

from __future__ import annotations

import logging
import re

from backend.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

# Wide enough for the longest plates in use, narrow enough to catch a fat-
# fingered paste of a whole sentence.
MIN_LENGTH = 2
MAX_LENGTH = 15

_NON_ALPHANUMERIC = re.compile(r"[^A-Z0-9]")

# Display groupings, tried in order. Anything unmatched is shown canonically —
# an unfamiliar plate renders unchanged rather than mangled.
_DISPLAY_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "GB": (
        re.compile(r"^([A-Z]{2}\d{2})([A-Z]{3})$"),  # current: AB12 CDE
        re.compile(r"^([A-Z]\d{1,3})([A-Z]{3})$"),  # prefix:  A123 BCD
        re.compile(r"^([A-Z]{3})(\d{1,3})$"),  # suffix:  ABC 123
    ),
    "IN": (
        re.compile(r"^([A-Z]{2})(\d{1,2})([A-Z]{1,3})(\d{4})$"),  # MH 12 AB 1234
    ),
    "IE": (re.compile(r"^(\d{2,3})([A-Z]{1,2})(\d{1,6})$"),),  # 12 D 12345
}


def normalise_registration(raw: str) -> str:
    """Return ``raw`` as a canonical plate: uppercase, alphanumeric only.

    Args:
        raw: The plate as typed, with any spacing or punctuation.

    Returns:
        The canonical form, e.g. ``"AB12CDE"``.

    Raises:
        ValidationError: If the plate is blank, too short, too long, or
            contains no alphanumeric characters at all.
    """
    canonical = _NON_ALPHANUMERIC.sub("", raw.upper())

    if not canonical:
        msg = "Enter a registration number"
        raise ValidationError(msg, details={"registration": raw})

    if not (MIN_LENGTH <= len(canonical) <= MAX_LENGTH):
        msg = f"A registration number must be between {MIN_LENGTH} and {MAX_LENGTH} characters"
        raise ValidationError(msg, details={"registration": raw})

    return canonical


def format_registration_for_display(canonical: str, *, region: str) -> str:
    """Return a plate with its conventional spacing for ``region``.

    Falls back to the canonical form when no pattern matches, so a foreign or
    unusual plate is shown as entered rather than split at an invented
    boundary.
    """
    for pattern in _DISPLAY_PATTERNS.get(region.upper(), ()):
        match = pattern.match(canonical)
        if match:
            return " ".join(match.groups())
    return canonical


def normalise_vin(raw: str | None) -> str | None:
    """Return a VIN uppercased and stripped, or ``None`` when absent.

    The ISO check digit is deliberately not verified: pre-1981 vehicles,
    imports and kit cars carry VINs that fail it, and a workshop must be able
    to record the vehicle in front of it.

    Raises:
        ValidationError: If the VIN contains non-alphanumeric characters or is
            an implausible length.
    """
    if raw is None:
        return None

    candidate = _NON_ALPHANUMERIC.sub("", raw.upper())
    if not candidate:
        return None

    if not (5 <= len(candidate) <= 17):
        msg = "A VIN must be between 5 and 17 characters"
        raise ValidationError(msg, details={"vin": raw})

    return candidate
