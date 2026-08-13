"""Password hashing and JWT encoding.

Pure functions over strings — no database, no HTTP. Keeping the primitives here
means the auth service can be read as policy ("is this password right, issue a
token") without the cryptographic detail, and these functions can be tested
directly.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.core.config import Settings

logger = logging.getLogger(__name__)

TokenType = Literal["access", "refresh"]

# Argon2id with the library defaults, which track the OWASP recommendation.
# Chosen over bcrypt because it has no 72-byte input limit to work around and
# is memory-hard.
_hasher = PasswordHasher()


class TokenError(Exception):
    """Raised when a token is malformed, expired, or of the wrong type."""


def hash_password(password: str) -> str:
    """Return an Argon2id hash of ``password``.

    The hash embeds its own parameters, so raising the cost later does not
    invalidate existing hashes — see :func:`needs_rehash`.
    """
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return ``True`` when ``password`` matches ``password_hash``.

    Never raises for a wrong password: a caller comparing credentials should
    branch on a boolean, not on exception types.
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return ``True`` when ``password_hash`` uses outdated cost parameters."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def create_token(
    *,
    subject: str,
    token_type: TokenType,
    settings: Settings,
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Encode a signed JWT.

    Args:
        subject: Value for the ``sub`` claim — the user's ID.
        token_type: ``"access"`` or ``"refresh"``; recorded in the ``type``
            claim so a refresh token cannot be replayed as an access token.
        settings: Supplies the signing key, algorithm and lifetimes.
        expires_delta: Overrides the configured lifetime for this token.
        extra_claims: Additional claims to embed, e.g. the user's role.

    Returns:
        A tuple of ``(encoded_token, jti, expires_at)``. The ``jti`` is
        returned so refresh tokens can be recorded for revocation.
    """
    now = datetime.now(UTC)
    if expires_delta is None:
        expires_delta = (
            timedelta(minutes=settings.access_token_expire_minutes)
            if token_type == "access"
            else timedelta(days=settings.refresh_token_expire_days)
        )
    expires_at = now + expires_delta
    jti = str(uuid.uuid4())

    claims: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    if extra_claims:
        claims.update(extra_claims)

    encoded = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return encoded, jti, expires_at


def decode_token(token: str, *, expected_type: TokenType, settings: Settings) -> dict[str, Any]:
    """Verify a JWT's signature, expiry and type, returning its claims.

    Args:
        token: The encoded JWT.
        expected_type: The token type the caller requires.
        settings: Supplies the signing key and algorithm.

    Returns:
        The decoded claims.

    Raises:
        TokenError: If the signature is invalid, the token has expired, or its
            ``type`` claim does not match ``expected_type``.
    """
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        msg = "Token has expired"
        raise TokenError(msg) from exc
    except jwt.InvalidTokenError as exc:
        logger.debug("Rejected token: %s", exc)
        msg = "Token is invalid"
        raise TokenError(msg) from exc

    if claims.get("type") != expected_type:
        # A refresh token presented as a bearer credential lands here.
        msg = f"Expected a {expected_type} token"
        raise TokenError(msg)

    return claims
