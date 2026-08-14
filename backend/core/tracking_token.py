"""Customer tracking tokens.

The credential in the URL a customer follows to watch their own job. Nobody
signs in to that page — a workshop cannot ask people to make an account to find
out whether their car is ready — so the link itself has to carry the authority,
and that means it has to be unguessable.

Stored hashed, exactly like a kiosk device token and for the same reason: a
leaked database yields no working links. The consequence is worth stating
plainly, because it shapes the feature — **the plaintext exists once**, in the
response that minted it. It cannot be looked up later, so "show me the customer's
link again" is necessarily "issue a new one", which invalidates the old.

SHA-256 rather than Argon2: this is 256 bits of randomness, not a human's
password, so a deliberately slow hash would buy nothing and be paid on every
page load.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

# 32 bytes, URL-safe — the same strength as a kiosk token. It ends up in a QR
# code rather than being typed, so length costs nothing.
TOKEN_BYTES = 32


def generate_tracking_token() -> str:
    """Return a new tracking token in plaintext.

    Deliberately unprefixed, unlike a kiosk token. This one is read by
    customers and appears in a URL they may forward; a ``track_`` prefix would
    only advertise what the string is worth to anybody who intercepts it.
    """
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_tracking_token(token: str) -> str:
    """Return the hex SHA-256 digest of ``token``."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_match(token: str, expected_hash: str) -> bool:
    """Return ``True`` when ``token`` hashes to ``expected_hash``.

    Compared with :func:`hmac.compare_digest` so the check takes the same time
    whatever the input. The lookup itself is by hash and therefore already
    constant-ish, but a caller that has both values should not reintroduce the
    problem with ``==``.
    """
    return hmac.compare_digest(hash_tracking_token(token), expected_hash)
