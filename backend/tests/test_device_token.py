"""Unit tests for kiosk device tokens."""

from __future__ import annotations

from backend.core.device_token import (
    TOKEN_PREFIX,
    generate_device_token,
    hash_device_token,
    token_matches,
)


def test_tokens_are_prefixed() -> None:
    """The prefix identifies a kiosk token in logs and support conversations."""
    assert generate_device_token().startswith(TOKEN_PREFIX)


def test_every_token_is_unique() -> None:
    assert len({generate_device_token() for _ in range(50)}) == 50


def test_tokens_carry_real_entropy() -> None:
    """Short enough to paste, long enough that guessing is not a threat."""
    assert len(generate_device_token()) > 40


def test_hash_is_stable() -> None:
    token = generate_device_token()
    assert hash_device_token(token) == hash_device_token(token)


def test_hash_does_not_contain_the_token() -> None:
    token = generate_device_token()
    assert token not in hash_device_token(token)


def test_hash_is_a_sha256_hex_digest() -> None:
    assert len(hash_device_token("anything")) == 64


def test_matching_token_verifies() -> None:
    token = generate_device_token()
    assert token_matches(token, hash_device_token(token)) is True


def test_wrong_token_does_not_verify() -> None:
    assert token_matches(generate_device_token(), hash_device_token("something else")) is False


def test_a_token_sharing_a_prefix_does_not_verify() -> None:
    """Guards the comparison against being fooled by a partial match."""
    token = generate_device_token()
    assert token_matches(token[:-1] + "x", hash_device_token(token)) is False
