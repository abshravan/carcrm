"""Kiosk device tokens.

A device token is a long random secret issued once when a tablet is enrolled.
It is stored hashed, so a leaked database yields no usable credential.

SHA-256 rather than Argon2 here, which is the opposite of the choice made for
passwords. Argon2 is slow *on purpose* to make guessing a low-entropy human
password expensive. A 256-bit random token cannot be guessed, so the slow hash
would buy nothing and would instead be paid on every kiosk request.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

# 32 bytes of randomness, URL-safe. Long enough that brute force is not a
# consideration, short enough to paste into a tablet's configuration.
TOKEN_BYTES = 32

# Distinguishes a kiosk token from other opaque strings in logs and support
# conversations, and lets a future rotation identify the scheme.
TOKEN_PREFIX = "kiosk_"


def generate_device_token() -> str:
    """Return a new device token in plaintext.

    This is the only time the plaintext exists: the caller must show it to the
    operator once and store only :func:`hash_device_token` of it.
    """
    return f"{TOKEN_PREFIX}{secrets.token_urlsafe(TOKEN_BYTES)}"


def hash_device_token(token: str) -> str:
    """Return the hex SHA-256 digest of ``token``."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_matches(token: str, expected_hash: str) -> bool:
    """Return ``True`` when ``token`` hashes to ``expected_hash``.

    Compared with :func:`hmac.compare_digest` so that a wrong token takes the
    same time to reject regardless of how many leading characters were right.
    """
    return hmac.compare_digest(hash_device_token(token), expected_hash)
