"""The customer's view of their own job.

The only unauthenticated route in the application that returns anything about a
customer, which is why it lives in its own module rather than beside the staff
job endpoints: a route with no guard should be conspicuous, and here the absence
is the whole design.

Three things stand in for a login:

* the token in the URL is 256 bits of randomness, so guessing one is not a
  strategy;
* the response is a purpose-built model that carries no staff names, notes or
  identifiers, so a leaked link exposes one vehicle's progress and nothing else;
* the endpoint is rate limited by client address, so a machine cannot be pointed
  at it to sweep the keyspace regardless.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Path, Request, status

from backend.api.deps import JobServiceDep, SettingsDep
from backend.core.rate_limit import SlidingWindowRateLimiter
from backend.schemas.common import ErrorResponse
from backend.schemas.job import PublicJobRead

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/track", tags=["tracking"])

Responses = dict[int | str, dict[str, Any]]

NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}}
RATE_LIMITED: Responses = {429: {"model": ErrorResponse}}

# Generous for a person refreshing to see whether their car is done, hopeless
# for anybody working through the keyspace. The limiter is per process and
# in-memory, the same honest limitation as the kiosk's — see core/rate_limit.
LOOKUP_LIMIT = 60
LOOKUP_WINDOW_SECONDS = 60.0

track_limiter = SlidingWindowRateLimiter(limit=LOOKUP_LIMIT, window_seconds=LOOKUP_WINDOW_SECONDS)

# Long enough to reject obvious rubbish before touching the database, short
# enough to accept any token this application has ever issued.
TOKEN_MIN_LENGTH = 20
TOKEN_MAX_LENGTH = 128


@router.get(
    "/{token}",
    response_model=PublicJobRead,
    summary="Follow a job with a tracking link",
    description=(
        "No sign-in. The token in the URL is the credential, and the response "
        "deliberately carries no staff names, internal notes or identifiers — "
        "a leaked link shows one vehicle's progress and nothing else."
    ),
    responses={**NOT_FOUND, **RATE_LIMITED},
)
async def track_job(
    request: Request,
    service: JobServiceDep,
    settings: SettingsDep,
    token: Annotated[str, Path(min_length=TOKEN_MIN_LENGTH, max_length=TOKEN_MAX_LENGTH)],
) -> PublicJobRead:
    """Return the customer-facing view of the job this token belongs to."""
    # Keyed by caller rather than by token: limiting per token would bound how
    # often one customer may refresh while leaving a sweep across many tokens
    # completely unlimited, which is exactly backwards.
    track_limiter.check(_client_key(request))

    job = await service.find_by_tracking_token(token)
    events = await service.timeline(job.id)
    return PublicJobRead.from_model(job, events, region=settings.default_region)


def _client_key(request: Request) -> str:
    """Return the rate-limit key for this caller.

    Behind a reverse proxy every request appears to come from the proxy, so the
    forwarded address is preferred where present. That header is client-supplied
    and trivially spoofed — it is used here because the alternative is limiting
    the whole internet as one bucket, not because it is trusted. A deployment
    that needs this to be sound terminates TLS somewhere that overwrites it.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
