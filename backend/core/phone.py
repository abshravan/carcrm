"""Phone number normalisation.

The kiosk identifies a returning customer by phone number, so the same person
typing ``07712 345678`` today and ``+44 7712 345678`` next month must resolve to
one record. Hand-rolled normalisation is a classic source of duplicate
customers, so this delegates to libphonenumber and stores one canonical E.164
form.
"""

from __future__ import annotations

import logging

import phonenumbers

from backend.core.exceptions import ValidationError

logger = logging.getLogger(__name__)


def normalise_phone(raw: str, *, region: str) -> str:
    """Return ``raw`` in canonical E.164 form, e.g. ``+447712345678``.

    Args:
        raw: The number as typed, in any common format.
        region: ISO 3166-1 alpha-2 code used to interpret numbers written
            without an international prefix, e.g. ``"GB"``.

    Returns:
        The number in E.164 format.

    Raises:
        ValidationError: If the number cannot be parsed or is not a valid
            number for the region.
    """
    candidate = raw.strip()
    if not candidate:
        msg = "Phone number cannot be blank"
        raise ValidationError(msg, details={"phone": raw})

    try:
        parsed = phonenumbers.parse(candidate, region)
    except phonenumbers.NumberParseException as exc:
        logger.debug("Could not parse phone number %r: %s", raw, exc)
        msg = "That does not look like a valid phone number"
        raise ValidationError(msg, details={"phone": raw}) from exc

    if not phonenumbers.is_valid_number(parsed):
        msg = "That does not look like a valid phone number"
        raise ValidationError(msg, details={"phone": raw})

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def format_for_display(e164: str, *, region: str) -> str:
    """Return a human-readable rendering of a stored E.164 number.

    Numbers dialable nationally are shown in national format (``07712 345678``)
    because that is how a receptionist reads one back to a customer; genuinely
    foreign numbers keep their international prefix.

    The comparison is on *country calling code*, not region. Several territories
    share one code — Guernsey, Jersey and the Isle of Man all sit under +44 —
    and comparing regions made a perfectly ordinary local number render as
    ``+44 7911 123451`` next to its neighbours' ``07911 123451``.
    """
    try:
        parsed = phonenumbers.parse(e164, None)
    except phonenumbers.NumberParseException:
        # Never let a display helper break a page over a malformed stored value.
        return e164

    local_country_code = phonenumbers.country_code_for_region(region)
    style = (
        phonenumbers.PhoneNumberFormat.NATIONAL
        if parsed.country_code == local_country_code
        else phonenumbers.PhoneNumberFormat.INTERNATIONAL
    )
    return phonenumbers.format_number(parsed, style)
