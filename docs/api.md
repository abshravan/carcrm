# API

Base URL: `/api/v1`. Interactive documentation is generated from the code at
`/docs`, with the raw schema at `/openapi.json`.

## Endpoints — health

### `GET /api/v1/health/live`

Liveness. Confirms the process is running; consults no dependency, so a
database outage never causes an orchestrator to restart a healthy API.

```json
{
  "status": "ok",
  "app": "Car Body Workshop Management System",
  "version": "0.1.0",
  "environment": "local"
}
```

### `GET /api/v1/health/ready`

Readiness. Checks every dependency needed to serve a request. Returns `200`
when all pass and `503` when any fails — the body is the same either way, so a
failing probe still says which dependency is down.

```json
{
  "status": "ok",
  "checks": [
    { "name": "database", "status": "ok", "latency_ms": 1.42, "error": null }
  ]
}
```

## Endpoints — authentication

All paths are under `/api/v1`.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/login` | — | Exchange credentials for a token pair |
| POST | `/auth/refresh` | — | Rotate a refresh token |
| POST | `/auth/logout` | — | Revoke a refresh token (idempotent) |
| GET | `/auth/me` | Bearer | The current user |
| POST | `/auth/change-password` | Bearer | Change own password |
| POST | `/auth/users` | Owner | Create a staff account |
| GET | `/auth/users` | Owner | List accounts (`?role=`, `?limit=`, `?offset=`) |
| POST | `/auth/users/{id}/deactivate` | Owner | Block sign-in, end sessions |
| POST | `/auth/users/{id}/activate` | Owner | Restore sign-in |

### Token model

`POST /auth/login` returns:

```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 1799,
  "user": { "id": "...", "email": "...", "role": "owner", "is_active": true }
}
```

Send the access token as `Authorization: Bearer <token>`.

- **Access tokens** last 30 minutes and are never checked against the database
  beyond loading the user. There is no way to revoke one early — that is the
  cost of stateless verification, and the reason the lifetime is short.
- **Refresh tokens** last 7 days and *are* revocable: only their `jti` is
  stored, so the table holds no usable credential.
- **Rotation.** Every refresh consumes the presented token and issues a new
  pair. Presenting a spent token revokes *every* session for that user, on the
  assumption that a replay means the token was stolen.

### Roles

`technician`, `reception`, `advisor`, `owner`. Authorisation is declared on the
route via a dependency, so an unguarded route is visible as such in review.

`401` means "you have not identified yourself"; `403` means "you have, and you
may not do this". A deactivated account gets `403 account_inactive` on login —
distinct from `401 authentication_failed` for bad credentials, because the user
needs to know to contact the owner rather than retry their password.

### Deliberate non-features

No account self-registration: staff accounts are created by an owner, or by the
CLI for the first one. No password-reset email — there is no mail transport
until Milestone 11, and a half-built reset flow is worse than none.

## Endpoints — customers

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/customers` | Any staff | List and search (`?search=`, `?include_archived=`) |
| GET | `/customers/by-phone` | Any staff | Look up by phone number, any format |
| GET | `/customers/{id}` | Any staff | One customer |
| POST | `/customers` | Reception+ | Register |
| PATCH | `/customers/{id}` | Reception+ | Partial edit |
| POST | `/customers/{id}/archive` | Reception+ | Hide from lists, keep history |
| POST | `/customers/{id}/restore` | Reception+ | Unhide |

"Reception+" means reception, advisor or owner. **Read is deliberately wider
than write**: a technician needs the customer's name on a job sheet but has no
reason to edit the record.

### Phone numbers are the identity

`phone` is accepted in any common format and stored in canonical E.164. The
response carries both:

```json
{ "phone": "+447712345678", "phone_display": "07712 345678" }
```

`phone_display` is derived, not stored — it depends on the deployment's
`CARCRM_DEFAULT_REGION`, and a second stored column would be one more
thing to keep in step.

Registering a number that already exists returns `409` naming the existing
customer, because reception's next action is to open that record:

```json
{
  "code": "conflict",
  "message": "Priya Sharma is already registered with this phone number",
  "details": { "phone": "+447712345678", "customer_id": "…" }
}
```

An unparseable number is `422`; an unknown one on `/by-phone` is `404`.

### Archive, not delete

There is no `DELETE`. Milestone 5 hangs jobs off the customer row, so a
receptionist tidying the list must not take a vehicle's service history with
it. Archiving hides a customer from the default list; the record stays
reachable by ID, and **its phone number still blocks re-registration** —
otherwise archiving would be a route to duplicate records.

## Endpoints — vehicles

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/vehicles` | Any staff | List and search (`?search=`, `?customer_id=`) |
| GET | `/vehicles/by-registration` | Any staff | Look up by plate, any spacing |
| GET | `/vehicles/{id}` | Any staff | One vehicle |
| POST | `/vehicles` | Reception+ | Register |
| PATCH | `/vehicles/{id}` | Reception+ | Edit, or transfer to a new owner |
| POST | `/vehicles/{id}/archive` | Reception+ | Hide from lists, keep history |
| POST | `/vehicles/{id}/restore` | Reception+ | Unhide |

### Plates are the identity

Accepted in any spacing, stored canonically. The response carries both forms,
and every vehicle embeds its owner so a list needs no follow-up request:

```json
{
  "registration": "AB12CDE",
  "registration_display": "AB12 CDE",
  "customer": { "id": "…", "full_name": "Priya Sharma", "phone": "+447712345678" }
}
```

Normalisation is strict; **validation is deliberately permissive** — shape only
(2–15 alphanumeric characters), not a per-country format. A strict pattern would
reject a legitimate import, trailer or foreign vehicle, which is worse than the
duplicate risk it would prevent. Display spacing is applied per
`CARCRM_DEFAULT_REGION`; an unrecognised shape is shown unchanged rather than
split at an invented boundary.

A duplicate plate returns `409` naming the current keeper:

```json
{
  "code": "conflict",
  "message": "AB12CDE is already registered to Priya Sharma's Ford Focus",
  "details": { "registration": "AB12CDE", "vehicle_id": "…" }
}
```

### Ownership

Every vehicle belongs to exactly one customer. Registering against an **archived**
customer returns `409` — archiving is how reception retires a record, and
booking work against one would quietly resurrect it downstream.

Cars get sold, so `PATCH` accepts `customer_id`: the vehicle transfers and keeps
its identity and service history rather than being re-registered.

## Endpoints — kiosk

Two groups behind two different credentials. No route accepts both.

**Terminal management** — staff bearer token, owner only:

| Method | Path | Purpose |
|---|---|---|
| POST | `/kiosk/devices` | Enrol a terminal; returns the token **once** |
| GET | `/kiosk/devices` | List terminals (never includes tokens) |
| POST | `/kiosk/devices/{id}/revoke` | Revoke |
| POST | `/kiosk/devices/{id}/restore` | Restore |

**The walk-up flow** — `X-Kiosk-Token` header, no user:

| Method | Path | Purpose |
|---|---|---|
| GET | `/kiosk/me` | Confirm the terminal is authorised |
| POST | `/kiosk/lookup` | "Have we met?" by phone number |
| POST | `/kiosk/customers` | Register a walk-up customer |
| POST | `/kiosk/vehicles` | Add a vehicle |
| GET | `/kiosk/customers/{id}/vehicles` | The customer's vehicles |

### Why a device token and not a customer login

Customers do not have accounts. Asking someone to create one at a self-service
terminal would defeat the terminal. The trust boundary is therefore **physical**:
you must be standing at an enrolled tablet in the workshop.

That is a real trade-off, not an oversight. Someone at the terminal can type
numbers and learn whether each belongs to a customer, and a first name if so.
It is bounded three ways: the device must be enrolled, lookups are rate-limited
per device (10 per minute), and the response carries the least that works.

### What a lookup discloses

```json
{
  "known": true,
  "customer_id": "…",
  "first_name": "Priya",
  "vehicles": [{ "id": "…", "registration_display": "AB12 CDE", "description": "Ford Focus" }]
}
```

A **first name only** — enough to greet someone and for them to recognise
themselves, less to hand to whoever is standing there. No surname, no email, no
notes. An unknown number returns `known: false`, which is a normal answer, not
an error: it is how a new customer starts. An **archived** customer also reads
as unknown, because being archived is a staff-facing state.

Exceeding the rate limit returns `429` with `retry_after_seconds`.

### The kiosk is not a second way in

Kiosk writes call the same customer and vehicle services as the staff screens,
so phone normalisation, plate normalisation, duplicate rejection and the
archived-customer rule all apply identically. A device token gets `401` on
every staff endpoint, and a staff bearer token gets `401` on `/kiosk/me` —
both are covered by tests.

## Endpoints — jobs

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/jobs/visit-reasons` | Any staff | Selectable reasons, with wording |
| GET | `/jobs/summary` | Any staff | Counts by status, plus open, overdue and unassigned totals |
| GET | `/jobs/technicians` | Any staff | Technicians with their current workload |
| GET | `/jobs/mine` | Any staff | The caller's own bench |
| GET | `/jobs` | Any staff | List and search (`?search=`, `?status=`, `?customer_id=`) |
| GET | `/jobs/by-reference/{ref}` | Any staff | Find by job number, case-insensitive |
| GET | `/jobs/{id}` | Any staff | One job |
| POST | `/jobs` | Reception+ | Book a vehicle in |
| POST | `/jobs/{id}/cancel` | Reception+ | Withdraw a job |
| GET | `/jobs/{id}/assignments` | Any staff | Who has worked on it, oldest first |
| POST | `/jobs/{id}/assign` | Advisor+ | Put a technician on it |
| POST | `/jobs/{id}/unassign` | Advisor+ | Take the technician off it |
| POST | `/jobs/{id}/tracking-link` | Reception+ | Issue a customer tracking link |
| POST | `/jobs/{id}/start` | Assignee, advisor+ | Start work on it |
| POST | `/jobs/{id}/ready` | Assignee, advisor+ | Mark the work finished |
| POST | `/jobs/{id}/deliver` | Reception+ | Hand the vehicle back |
| GET | `/jobs/{id}/timeline` | Any staff | Every status it has held |
| POST | `/jobs/{id}/accept` | Reception+ | Take a job in, optionally promising a day |
| PATCH | `/jobs/{id}/estimate` | Reception+ | Set or clear the estimated completion date |
| GET | `/kiosk/visit-reasons` | Kiosk | The same list, for the terminal |
| POST | `/kiosk/jobs` | Kiosk | Customer books their own vehicle in |

`status` is repeatable: `?status=requested&status=accepted`.

The literal paths (`visit-reasons`, `summary`, `technicians`, `mine`) are declared before
`/jobs/{id}`, so none of them is ever parsed as a UUID. FastAPI matches in declaration order, which makes that ordering load
bearing rather than cosmetic — there is a test pinning it.

### The rules that matter

**The vehicle must belong to the customer.** Booking a car in against the wrong
person is the expensive silent failure — the work happens, and the wrong person
is called at handover. Rejected with `409` naming the real owner.

**One open job per vehicle.** A car cannot be in the workshop twice at once,
and two open jobs for one plate means two people tracking the same repair. The
`409` carries the existing job's reference so staff can go straight to it. Once
that job is closed, the vehicle can come back.

**Archived customers and vehicles cannot be booked in.** Archiving is how staff
retire a record; booking work against one would quietly resurrect it.

**"Something else" needs a description.** It tells reception nothing on its own.

**The kiosk derives the customer from the vehicle.** `POST /kiosk/jobs` takes
only `vehicle_id`, so a terminal cannot book a car in against somebody else.

### Visit reasons are served, not hardcoded

`GET /jobs/visit-reasons` and `GET /kiosk/visit-reasons` return the same list:

```json
[{ "value": "other", "label": "Something else", "requires_description": true }]
```

One place decides the wording, so the kiosk and the staff screens cannot drift.

### Status vocabulary and transitions

`requested`, `accepted`, `in_progress`, `ready`, `delivered`, `cancelled`. What
each may become is declared as a table in the model and enforced by one guard:

| From | May become |
|---|---|
| `requested` | `accepted`, `cancelled` |
| `accepted` | `in_progress`, `cancelled` |
| `in_progress` | `ready`, `cancelled` |
| `ready` | `delivered`, `cancelled` |
| `delivered` | — |
| `cancelled` | — |

Every transition in the table is implemented. Assignment is orthogonal to the
lifecycle — it moves no status of its own — but starting requires it. Starting work,
finishing it and handing the vehicle back arrive with the screens that do them.
A delivered job cannot be cancelled — that would rewrite history rather than
withdraw a request.

A rejected transition returns `409` and says what is wrong in the workshop's
own words rather than the enum's: *"J-00042 is already accepted"*, or *"J-00042
is cancelled and cannot become accepted"*.

### Accepting a job

`POST /jobs/{id}/accept` takes an optional date:

```json
{ "estimated_completion": "2026-08-20" }
```

Omit it, or send `null`, when reception cannot promise a day yet — that is the
common case at the counter, and `PATCH /jobs/{id}/estimate` sets it later. The
same endpoint clears it again with `null`.

`accepted_at` and the accepting user are recorded on the row rather than
inferred from `updated_at`, which moves every time the job is touched.

**Dates may not be in the past.** You cannot promise yesterday, so `422`. The
check is on the input only — a stored date that has since passed is exactly what
`overdue` counts, so it is never rejected retroactively, and closed jobs are
excluded from the count entirely.

### Assigning a technician

`POST /jobs/{id}/assign` takes the technician and an optional note:

```json
{ "technician_id": "…", "note": "Sam is off sick" }
```

**Assigning does not start the work.** The job stays `accepted` until a
technician picks it up, which is Milestone 8. Marking it `in_progress` here
would tell the customer work had begun because somebody was pencilled in on
Friday afternoon.

**Reassignment is not an error.** Assigning a job that already has somebody on
it closes their spell and opens a new one, so the previous technician survives
in the history. Only assigning the *same* person twice returns `409` — that
would otherwise close and reopen an identical row on a double tap.

**The closing note is appended, not replaced.** Why somebody came off a job does
not supersede why they went on it.

Refused with `409` when the job is not `accepted` or `in_progress`, when the
named user is not a technician, or when their account is deactivated — all three
would produce an assignment nobody would ever act on, since Milestone 8's screen
is reached by role.

`POST /jobs/{id}/unassign` returns the job to the queue with nobody on it. To
hand it to somebody else, assign instead: that keeps the handover as one event
rather than two.

`GET /jobs/{id}/assignments` returns every spell, oldest first, closed ones
included.

### Starting work

`POST /jobs/{id}/start` moves a job from `accepted` to `in_progress` and stamps
`started_at`. It takes no body: who is doing it is already recorded.

**Being assigned a job is not the same as starting it**, which is why this is a
separate call from Milestone 7's assign. The gap between `accepted_at`, the
assignment's `assigned_at` and `started_at` is routinely days, and none of the
three can be reconstructed from the others.

**A job with nobody on it cannot be started** — `409`. It would be in bits with
no screen able to say whose it was.

**Who may start is decided per job, not per role.** The assigned technician may
start their own and gets `403` on anybody else's:

```json
{ "code": "permission_denied", "message": "J-00042 is not on your bench" }
```

Advisors and owners are unrestricted — they legitimately press this for a
technician whose hands are full. Reception cannot, the same split as assignment.

Because the rule depends on *which* job, it lives in the service rather than in
a route guard: the route cannot know who is on a job without loading it.

### Finishing and handing back

Two steps, not one. `POST /jobs/{id}/ready` says the work is done;
`POST /jobs/{id}/deliver` says the customer has taken the car away. A vehicle
can sit finished for days before anybody comes for it, and telling a customer it
was "delivered" the moment the polish went on is a lie they discover in the car
park.

Both take an optional note, which lands on the timeline entry:

```json
{ "note": "Collected by the customer's son" }
```

**Finishing follows the same row-level rule as starting** — the assigned
technician, or an advisor or owner. With one exception: a job whose technician
was taken off mid-repair has no bench to compare against, so anybody may finish
it. Otherwise a stranded car would be unfinishable.

**Handing over is reception, advisors and owners.** The keys change hands at the
counter, so a technician gets `403`.

Delivery is terminal. Nothing transitions out of it — a delivered job cannot
even be cancelled, because that would rewrite history rather than withdraw a
request. It does free the vehicle, so the same car can be booked in again as a
new job with its own timeline.

### The timeline

`GET /jobs/{id}/timeline` returns every status the job has held, oldest first:

```json
[
  { "from_status": null, "to_status": "requested", "to_status_label": "Awaiting reception",
    "changed_by_name": "Rita Reception", "note": null, "occurred_at": "..." }
]
```

`from_status` is null on the first entry only — a job that has just been created
came from nowhere, and inventing a previous status would read as though
something preceded the customer walking in. `changed_by_name` is null when
nobody was signed in, which is what a kiosk booking looks like.

Every status change writes one of these. Not by convention: `JobService._move`
is the only code that assigns `job.status`, and it always appends an entry, so a
transition without a history entry is unreachable rather than merely unlikely.

Readable by any signed-in member of staff.

### My bench

`GET /jobs/mine` returns the jobs currently assigned to the caller, defaulting
to the assignable statuses — a car delivered last month is not work to do, and
the assignment row stays open on a closed job, so without that default the list
would only ever grow. `?status=` overrides it.

Returns an empty page rather than an error for somebody with no assignments.

### Filtering by who is on a job

`?assigned=false` is the workshop queue — work nobody has been put on.
`?technician_id=` narrows to what that technician currently holds, which means
*now*, not ever: a past spell does not match. Both are `EXISTS` subqueries, so a
job with a long history still appears once.

### Technicians and workload

`GET /jobs/technicians` returns active technicians by name, each with
`active_jobs`.

That count is assignable jobs, **not** open assignment rows. Nobody goes back to
press Unassign on a car that has already been driven away, so a cancelled or
delivered job keeps its open row; counting those would show technicians as
permanently busier than they are, and this is the number the next assignment
decision is made on.

Ordered by name rather than by load: a picker that reorders itself as work is
handed out is unusable.

### The summary

`GET /jobs/summary` returns every status with its count — including the zeroes,
so a dashboard can lay out fixed tiles — alongside `awaiting_reception`,
`open_total` (everything not delivered or cancelled), `overdue`,
`unassigned` — assignable jobs with nobody on them, the workshop's queue rather
than reception's — and `ready_for_collection`, which is reception's handover
queue.

Readable by any signed-in member of staff. The counts are not sensitive, and the
workshop and owner dashboards both want them.

## Endpoints — customer tracking

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/track/{token}` | **None** | Follow a job with a tracking link |

The only unauthenticated route that returns anything about a customer. It lives
in its own router so that absence is conspicuous rather than buried among
guarded ones.

### The link is the credential

A customer has no account and never will — a workshop cannot ask people to
register to find out whether their car is ready. So the token in the URL carries
the authority: 32 random bytes, URL-safe, stored as a SHA-256 digest exactly
like a kiosk device token.

Three things stand in for a login:

* guessing a 256-bit token is not a strategy;
* the response is a purpose-built model carrying no staff names, notes or
  identifiers, so a leaked link exposes one vehicle's progress and nothing else;
* the route is rate limited **by caller**, not by token — limiting per token
  would bound how often one customer may refresh while leaving a sweep across
  many tokens unlimited, which is exactly backwards.

A wrong token and an invented one both return `404` with the same message. The
page must not be usable to test whether a link ever existed.

### Issuing a link

Booking a vehicle in returns one, at the counter (`POST /jobs`) or the terminal
(`POST /kiosk/jobs`). Both respond with `JobCreated`, which is `JobRead` plus:

```json
{ "tracking_token": "…" }
```

That is the only response in the API that carries it. Only the digest is stored,
so it cannot be fetched again — `GET /jobs/{id}` and the list never include it.

`POST /jobs/{id}/tracking-link` issues a **replacement** and returns
`{"token": "…"}`. There is no "read back the existing link" endpoint because
there is no existing link to read: re-issuing stops the previous one working.
Use it when a customer has lost theirs.

### What the customer sees

```json
{
  "reference": "J-00042",
  "status": "ready",
  "status_label": "Ready to collect",
  "status_detail": "The work is finished. Your vehicle is ready to collect.",
  "visit_reason_label": "Dent or scratch",
  "registration": "AB12 CDE",
  "vehicle_description": "Ford Focus",
  "estimated_completion": "2026-08-17",
  "is_finished": false,
  "timeline": [{ "status": "requested", "label": "Booked in", "occurred_at": "…" }]
}
```

The labels are the customer's vocabulary, not the workshop's — "Awaiting
reception" is what an internal queue is called, and no answer at all to somebody
asking about their car.

**Timeline entries carry the stage and the date, and nothing else.** Notes are
withheld: "blended into the wing" is fine, and there is no way to tell it apart
from something never meant to leave the workshop. Showing customer-safe updates
needs notes *marked* as customer safe, which is a feature in its own right.

Everything absent here is absent by decision — no staff names, no internal
notes, no cancellation reason, no phone number, no identifiers reaching another
record. A test asserts on the whole field set so a field added later fails
rather than publishing itself.

## Conventions

### Status codes

| Code | Meaning |
|---|---|
| 200 | Successful read or update |
| 201 | Resource created (`Location` header set) |
| 204 | Successful delete, no body |
| 400 | Malformed request |
| 401 / 403 | Not authenticated / not permitted (Milestone 1) |
| 404 | Resource does not exist |
| 409 | Conflicts with current state, e.g. duplicate registration |
| 422 | Failed schema or business-rule validation |
| 503 | A dependency is unavailable |

### Errors

Every non-2xx response uses one shape, so clients parse errors once:

```json
{
  "code": "not_found",
  "message": "Vehicle ABC-123 does not exist",
  "details": { "plate": "ABC-123" }
}
```

`code` is stable and safe to branch on; `message` is for humans and may change;
`details` carries structured context. Unexpected exceptions return
`code: "internal_error"` with a generic message — the traceback goes to the
logs, never to the client.

### Pagination

Collection endpoints take `limit` (default 50, max 100) and `offset`, and return:

```json
{
  "items": [],
  "meta": { "total": 0, "limit": 50, "offset": 0 }
}
```

Offset pagination is chosen for the page-numbered tables the reception and
owner dashboards need. If a dataset later grows past the point where deep
offsets hurt, that endpoint moves to keyset pagination on its own.

### Filtering and sorting

Filters are explicit query parameters (`?status=in_progress`), never a generic
query language. Sorting uses `sort=field` / `sort=-field` for descending, and
only over an allowlist of indexed columns.

### Versioning

The path carries the version. Breaking changes introduce `/api/v2` rather than
altering `v1` in place; additive changes ship into `v1`.
