"""Unit tests for the sliding-window rate limiter."""

from __future__ import annotations

import pytest

from backend.core.rate_limit import RateLimitExceededError, SlidingWindowRateLimiter


def test_allows_events_up_to_the_limit() -> None:
    limiter = SlidingWindowRateLimiter(limit=3, window_seconds=60)

    for moment in (0.0, 1.0, 2.0):
        limiter.check("device", now=moment)


def test_rejects_the_event_past_the_limit() -> None:
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60)
    limiter.check("device", now=0.0)
    limiter.check("device", now=1.0)

    with pytest.raises(RateLimitExceededError):
        limiter.check("device", now=2.0)


def test_allowance_returns_as_the_window_slides() -> None:
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60)
    limiter.check("device", now=0.0)
    limiter.check("device", now=1.0)

    # 61s after the first event, that event has left the window.
    limiter.check("device", now=61.0)


def test_the_window_slides_rather_than_resetting() -> None:
    """A fixed window would let double the allowance through at a boundary."""
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60)
    limiter.check("device", now=59.0)
    limiter.check("device", now=59.5)

    with pytest.raises(RateLimitExceededError):
        limiter.check("device", now=60.5)


def test_keys_are_counted_independently() -> None:
    """One busy terminal must not lock out another."""
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    limiter.check("device-a", now=0.0)

    limiter.check("device-b", now=0.0)


def test_rejection_reports_when_to_retry() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    limiter.check("device", now=0.0)

    with pytest.raises(RateLimitExceededError) as exc:
        limiter.check("device", now=10.0)

    assert exc.value.details["retry_after_seconds"] == 50.0
    assert exc.value.status_code == 429


def test_reset_clears_one_key() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    limiter.check("device", now=0.0)

    limiter.reset("device")

    limiter.check("device", now=1.0)


def test_reset_clears_every_key() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    limiter.check("a", now=0.0)
    limiter.check("b", now=0.0)

    limiter.reset()

    limiter.check("a", now=1.0)
    limiter.check("b", now=1.0)


def test_a_limit_below_one_is_rejected() -> None:
    """A limiter that allows nothing is a configuration mistake, not a policy."""
    with pytest.raises(ValueError, match="at least 1"):
        SlidingWindowRateLimiter(limit=0, window_seconds=60)
