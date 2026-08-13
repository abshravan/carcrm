"""In-process rate limiting.

The kiosk sits in a public area and will answer "do you know this number?" to
whoever stands at it. Device authentication bounds *where* that can be asked;
this bounds *how often*, so the terminal cannot be used to walk through a range
of numbers and harvest names.

Deliberately in-memory. It is correct for the single API process this workshop
runs, needs no new infrastructure, and is honest about its limit: with more
than one process the effective allowance multiplies by the process count. Move
the counter to Redis when the deployment grows past one — the interface here
does not change.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from backend.core.exceptions import AppError

logger = logging.getLogger(__name__)


class RateLimitExceededError(AppError):
    """The caller has made too many requests in the configured window."""

    code = "rate_limited"
    status_code = 429


class SlidingWindowRateLimiter:
    """Allows ``limit`` events per ``window_seconds``, per key.

    A sliding window rather than a fixed one: a fixed window lets twice the
    allowance through at a boundary, which for a name-harvesting attempt is
    exactly the burst worth preventing.
    """

    def __init__(self, *, limit: int, window_seconds: float) -> None:
        if limit < 1:
            msg = "limit must be at least 1"
            raise ValueError(msg)
        self._limit = limit
        self._window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, now: float | None = None) -> None:
        """Record an event for ``key``, or raise if it is over the limit.

        Raises:
            RateLimitExceededError: When ``key`` has already used its allowance.
        """
        moment = time.monotonic() if now is None else now
        events = self._events[key]

        cutoff = moment - self._window
        while events and events[0] <= cutoff:
            events.popleft()

        if len(events) >= self._limit:
            retry_after = max(0.0, events[0] + self._window - moment)
            logger.warning("Rate limit hit", extra={"key": key})
            msg = "Too many attempts. Please wait a moment and try again."
            raise RateLimitExceededError(
                msg, details={"retry_after_seconds": round(retry_after, 1)}
            )

        events.append(moment)

    def reset(self, key: str | None = None) -> None:
        """Forget recorded events, for one key or all of them.

        Used by tests, and by the successful-path callers that should not have
        a legitimate customer's retry counted against them.
        """
        if key is None:
            self._events.clear()
        else:
            self._events.pop(key, None)
