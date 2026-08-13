"""Unit tests for the password and JWT primitives."""

from __future__ import annotations

from datetime import timedelta

import pytest

from backend.core.config import Settings
from backend.core.security import (
    TokenError,
    create_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)


class TestPasswordHashing:
    def test_hash_does_not_contain_the_password(self) -> None:
        digest = hash_password("correct horse battery staple")
        assert "correct horse battery staple" not in digest
        assert digest.startswith("$argon2")

    def test_correct_password_verifies(self) -> None:
        assert verify_password("s3cret-passphrase", hash_password("s3cret-passphrase")) is True

    def test_wrong_password_does_not_verify(self) -> None:
        assert verify_password("wrong-passphrase", hash_password("s3cret-passphrase")) is False

    def test_hashing_is_salted(self) -> None:
        """Identical passwords must not produce identical hashes."""
        assert hash_password("same-passphrase") != hash_password("same-passphrase")

    def test_malformed_hash_is_rejected_not_raised(self) -> None:
        """A corrupted column value must fail closed, not crash the request."""
        assert verify_password("anything", "not-a-real-hash") is False

    def test_empty_password_does_not_match(self) -> None:
        assert verify_password("", hash_password("s3cret-passphrase")) is False

    def test_current_hash_does_not_need_rehashing(self) -> None:
        assert needs_rehash(hash_password("s3cret-passphrase")) is False

    def test_unreadable_hash_is_flagged_for_rehash(self) -> None:
        assert needs_rehash("garbage") is True

    def test_long_passwords_are_supported(self) -> None:
        """Argon2 has no 72-byte limit, unlike bcrypt."""
        long_password = "x" * 120
        assert verify_password(long_password, hash_password(long_password)) is True


class TestTokens:
    def test_round_trip_preserves_claims(self, settings: Settings) -> None:
        token, jti, expires_at = create_token(
            subject="user-1",
            token_type="access",
            settings=settings,
            extra_claims={"role": "owner"},
        )
        claims = decode_token(token, expected_type="access", settings=settings)

        assert claims["sub"] == "user-1"
        assert claims["role"] == "owner"
        assert claims["jti"] == jti
        assert claims["exp"] == int(expires_at.timestamp())

    def test_each_token_gets_a_unique_jti(self, settings: Settings) -> None:
        _, first, _ = create_token(subject="u", token_type="refresh", settings=settings)
        _, second, _ = create_token(subject="u", token_type="refresh", settings=settings)
        assert first != second

    def test_refresh_token_is_rejected_as_an_access_token(self, settings: Settings) -> None:
        """The type claim is what stops a refresh token being used as a bearer."""
        token, _, _ = create_token(subject="u", token_type="refresh", settings=settings)

        with pytest.raises(TokenError, match="Expected a access token"):
            decode_token(token, expected_type="access", settings=settings)

    def test_expired_token_is_rejected(self, settings: Settings) -> None:
        token, _, _ = create_token(
            subject="u",
            token_type="access",
            settings=settings,
            expires_delta=timedelta(seconds=-1),
        )

        with pytest.raises(TokenError, match="expired"):
            decode_token(token, expected_type="access", settings=settings)

    def test_token_signed_with_another_key_is_rejected(self, settings: Settings) -> None:
        """A token from a different deployment must not be accepted."""
        other = Settings(
            database_url=str(settings.database_url),
            jwt_secret_key="a-completely-different-key-of-sufficient-length",
            environment="test",
        )
        token, _, _ = create_token(subject="u", token_type="access", settings=other)

        with pytest.raises(TokenError, match="invalid"):
            decode_token(token, expected_type="access", settings=settings)

    def test_tampered_token_is_rejected(self, settings: Settings) -> None:
        token, _, _ = create_token(subject="u", token_type="access", settings=settings)
        header, payload, signature = token.split(".")
        tampered = f"{header}.{payload[:-4]}AAAA.{signature}"

        with pytest.raises(TokenError):
            decode_token(tampered, expected_type="access", settings=settings)

    def test_garbage_is_rejected(self, settings: Settings) -> None:
        with pytest.raises(TokenError):
            decode_token("not.a.jwt", expected_type="access", settings=settings)
