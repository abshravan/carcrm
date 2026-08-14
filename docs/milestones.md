# Milestone plan

Each milestone ends with a working, deployable application. Nothing is built
before the milestone that needs it.

| # | Milestone | Status |
|---|---|---|
| 0 | Project setup | ✅ Complete |
| 1 | Authentication | ✅ Complete |
| 2 | Customer management | ✅ Complete |
| 3 | Vehicle management | ✅ Complete |
| 4 | Customer kiosk | ✅ Complete |
| 5 | Job creation | ✅ Complete |
| 6 | Reception dashboard | ✅ Complete |
| 7 | Workshop dashboard and assignment | ✅ Complete |
| 8 | Technician portal | ✅ Complete |
| 9 | Status updates | ✅ Complete |
| 10 | Customer tracking portal | ✅ Complete |
| 11 | Notifications | ⬜ Not started |
| 12 | Owner dashboard | ⬜ Not started |
| 13 | Reports | ⬜ Not started |
| 14 | Photo uploads | ⬜ Not started |
| 15 | Deployment | ⬜ Not started |

## Milestone 0 — Project setup

**Delivered**

- Layered backend skeleton: `routers → services → repositories → models`
- Configuration from environment variables, validated by Pydantic
- Structured logging (text and JSON)
- Async SQLAlchemy engine with request-scoped sessions
- Alembic wired to the async engine, baseline revision in place
- Domain exceptions with a single error-response shape
- Generic repository with pagination
- Liveness and readiness endpoints
- NiceGUI shell with a touch-first theme and a live API status panel
- Docker Compose stack: PostgreSQL + API + UI
- 39 tests (35 unit, 4 integration), plus ruff, mypy and CI

**Deliberately excluded**

Authentication, any domain table, Celery, file storage, caching. None has a
consumer yet.

## Milestone 1 — Authentication

**Delivered**

- `users` table (four staff roles) and `refresh_tokens` table, revision `0002_auth`
- Argon2id password hashing with transparent rehash-on-login
- JWT access (30 min) and refresh (7 days) tokens with a `type` claim, so a
  refresh token cannot be replayed as a bearer credential
- Refresh-token rotation with replay detection: reusing a spent token revokes
  every session for that user
- Server-side revocation on logout, password change, and deactivation
- Role guards declared on the route via dependencies
- `/auth` endpoints: login, refresh, logout, me, change-password, and
  owner-only account administration
- Admin CLI for the first owner account, listing, and token housekeeping
- NiceGUI sign-in page, session-aware landing page, sign-out
- 128 tests, 90% coverage

**Design decisions**

*Staff only.* Customers walk up to a kiosk and have no password. Giving them a
row in `users` would mean a nullable password column and a role that can never
sign in. Their identity belongs in Milestone 2's `customers` table.

*Refresh tokens are stored, access tokens are not.* Logout and "revoke a
departing technician" need server-side state, but checking every access token
against the database would remove the reason to use JWTs. Only the `jti` is
stored, so the table holds no usable credential.

*The user is loaded on every request, not trusted from the claims.* A role
change or a deactivation takes effect on the next request rather than whenever
the token happens to expire. The cost is one indexed primary-key lookup.

*Rotation with replay detection.* A refresh token is single-use. Presenting a
spent one is treated as theft and ends every session for that user — the
legitimate holder is logged out too, which is the intended outcome when a
credential is known to be loose.

*Same message for unknown email and wrong password.* Distinguishing them turns
the login form into an account-existence oracle.

*Tokens in server-side session storage, not `localStorage`.* NiceGUI's
`app.storage.user` is keyed by a signed cookie, so the access token never
reaches JavaScript and an XSS bug cannot read it. Verified: browser storage
holds only NiceGUI's own tab keys.

**Deliberately excluded**

Password reset (no mail transport until Milestone 11), account
self-registration, MFA, OAuth, rate limiting on login, and any customer-facing
identity. None has a consumer yet — the rate-limit gap is noted below.

**Known gaps**

- No rate limiting or lockout on `/auth/login`. Argon2id makes each attempt
  expensive, but an online guessing attack is not otherwise slowed. Worth
  closing before Milestone 15 (deployment).
- Access tokens cannot be revoked before they expire; the 30-minute lifetime is
  the mitigation.

## Milestone 2 — Customer management

**Delivered**

- `customers` table, revision `0003_customers`
- Phone normalisation via libphonenumber, stored canonical E.164
- Search across name, email and phone fragments, paginated and ordered by name
- Kiosk-shaped lookup: `GET /customers/by-phone`
- Partial edit (PATCH) distinguishing "omitted" from "explicitly cleared"
- Archive and restore, with history preserved
- Reception-facing UI: search-first screen, create/edit dialog, archive controls
- 214 tests, 94% coverage

**Design decisions**

*Phone is the identity, not email.* The kiosk asks for a phone number, many
customers give no email, and a household shares one address.

*libphonenumber, not a regex.* `07712 345678` and `+44 7712 345678` are the
same person. Hand-rolled normalisation is the classic source of duplicate
customer records, and the failure is silent — you find out months later when
the same person has three service histories.

*A duplicate returns the existing customer's ID.* Reception's next action is to
open that record, not to retype the number, so the 409 carries what they need.

*Archive, never delete.* Milestone 5 hangs jobs off this row. An archived
number still blocks re-registration, otherwise archiving would be a route to
the duplicates this milestone exists to prevent.

*Read access is wider than write.* Technicians see customers (they need the
name on a job sheet) but cannot edit them.

*`phone_display` is derived, not stored.* It depends on the deployment region;
a stored column would be a second source of truth to keep in step.

**Bugs found and fixed while building this**

Two were latent from earlier milestones and would have hit production:

1. **PATCH would have returned 500.** `updated_at` is expired by the UPDATE
   that sets it, so reading it during response serialisation emitted a lazy
   SELECT outside a coroutine — `MissingGreenlet`. Fixed by refreshing inside
   `BaseRepository.save`; regression test added.
2. **A custom validator's error crashed the error handler.** Pydantic puts the
   `ValueError` *object* in `ctx`, which `json.dumps` cannot serialise, turning
   every 422 into a 500 for any schema with a custom validator — including
   Milestone 1's `UserCreate`. Fixed by coercing `ctx` values to strings.
3. **Display format was inconsistent.** Guernsey, Jersey and the Isle of Man
   share +44, so comparing *region* codes rendered ordinary local numbers as
   `+44 7911 123451` beside their neighbours' `07911 123451`. Now compares
   country calling codes. Caught by looking at a screenshot, not by a test.

**Deliberately excluded**

Customer authentication, merge-duplicates, address fields, marketing consent,
customer-visible portal. None has a consumer yet.

**Known gaps**

- Substring name search cannot use the btree index. Fine at workshop scale;
  wants `pg_trgm` if the list grows into five figures.
- No merge tool for duplicates created before this milestone existed.
- The login rate-limit gap from Milestone 1 is still open.

## Milestone 3 — Vehicle management

**Delivered**

- `vehicles` table, revision `0004_vehicles`, with a `year` check constraint
- Plate normalisation: strict canonical form, permissive validation
- Optional VIN, unique where present
- Search across plate, make, model and owner name; filter by customer
- Kiosk-shaped lookup: `GET /vehicles/by-registration`
- Ownership rules, including transfer when a car is sold
- Archive and restore
- Reception-facing UI with a search-and-tap owner picker
- 314 tests, 95% coverage

**Design decisions**

*Strict normalisation, permissive validation.* Unlike phone numbers, plate
formats are not catalogued worldwide. libphonenumber can prove a number is
valid; nothing can do that for plates without rejecting legitimate imports,
trailers and foreign vehicles. So the canonical form is strict — one plate, one
row — while validation checks shape only.

*`lazy="raise"` on both relationships.* Milestone 2 shipped a lazy-load bug that
would have 500'd in production. Declaring the relationship to raise turns the
same mistake into a loud failure during development, and forces every vehicle
read through the eager-loading path.

*`ON DELETE RESTRICT`.* Customers are archived, not deleted; a delete that would
orphan vehicles is a bug and should fail rather than discard history.

*Transfer, not re-registration.* Cars are sold. `PATCH customer_id` moves the
vehicle and keeps its identity and service history.

*Archived customers cannot gain vehicles.* Otherwise the next booking would
quietly resurrect a retired record.

*One region setting.* `CARCRM_DEFAULT_PHONE_REGION` became
`CARCRM_DEFAULT_REGION`, now driving both phone parsing and plate spacing. Two
region settings for one workshop would be a needless way to get them out of
step.

**Bug found and fixed while building this**

The owner picker was a filtering `ui.select`. Typing a name did not reliably
narrow what keyboard selection landed on, so a vehicle was saved against the
customer *above* the one searched for — a silent, serious data error. Found by
reading a screenshot: the row said "Toyota Yaris — Owner: John Smith" when
"Priya" had been typed. Replaced with a search-and-tap list, which cannot make
that mistake and suits a counter touchscreen better. Verified end to end
afterwards, in the UI and in the database.

**Deliberately excluded**

MOT/service-due dates, mileage history, DVLA lookup, photos, per-vehicle
documents. None has a consumer until jobs exist.

**Known gaps**

- Plate substring search cannot use the btree index, same as customer names.
- No merge tool for vehicles duplicated before this milestone.
- The Milestone 1 login rate-limit gap is still open.

## Milestone 4 — Customer kiosk

**Delivered**

- `kiosk_devices` table, revision `0005_kiosk_devices`
- Device tokens: generated once, stored as SHA-256, revocable
- Owner-only enrolment via API and `backend.cli enrol-kiosk`
- A narrow kiosk API: lookup, self-registration, add vehicle, list vehicles
- Per-device rate limiting on lookup, with a reusable sliding-window limiter
- Touch-first kiosk UI: numeric keypad, one question per screen, Start again
- 367 tests, 94% coverage

**The identity decision**

Customers do **not** authenticate. There is no message transport until
Milestone 11, and a half-built OTP flow is worse than none. The kiosk instead
authenticates as a *device*: staff enrol a tablet once, and physical presence
in the workshop is the trust boundary.

**The residual risk, stated plainly.** Someone standing at an enrolled terminal
can type phone numbers and learn whether each belongs to a customer, and a
first name if so. Three things bound it: the device must be enrolled, lookups
are limited to 10 per minute per device, and the response carries only a first
name and the customer's vehicles — no surname, email or notes. When SMS exists
in Milestone 11, an OTP step on the lookup closes it properly, and the schema
was designed so that is an additive table rather than a migration.

**Design decisions**

*SHA-256 for device tokens, Argon2 for passwords.* Argon2 is slow on purpose,
to make guessing a low-entropy human password expensive. A 256-bit random token
cannot be guessed, so a slow hash would buy nothing and be paid on every
request.

*The kiosk composes the customer and vehicle services, not their repositories.*
A kiosk registration is subject to exactly the same rules as one typed by
reception. A second, laxer path into the same data is how invariants rot.

*No kiosk session table.* A walk-up lives in the page's server-side state and
is discarded at the end. Nothing about a customer persists on the device.

*An archived customer reads as unknown.* Archiving is a staff-facing state; a
terminal has no business telling someone their record was retired.

*In-memory rate limiting.* Correct for the single API process this workshop
runs, needs no new infrastructure, and honest about its limit: with more than
one process the effective allowance multiplies. The interface does not change
when the counter moves to Redis.

**Deliberately excluded**

Creating the job request — that is Milestone 5, and the final kiosk screen says
so rather than pretending. Also excluded: OTP, customer accounts, a staff screen
for managing terminals (the CLI and API cover enrolment), and idle-timeout
auto-reset on the terminal.

**Known gaps**

- No idle timeout: a customer who walks away mid-flow leaves their first name
  on screen until the next person presses Start again.
- Rate limiting is per process, and applies only to kiosk lookup. The Milestone 1
  login gap is still open, though the limiter that would close it now exists.

## Milestone 5 — Job creation

**Delivered**

- `jobs` table and `job_reference_seq`, revision `0006_jobs`
- Human-readable references (`J-00042`) allocated without collision
- Visit reasons served from the API, so kiosk and staff wording cannot drift
- Booking in from reception, and from the kiosk by the customer themselves
- Cancellation with a reason
- Staff jobs screen: filters, search, book-in and cancel
- Kiosk reason step and a confirmation showing the job number
- 432 tests, 94% coverage

**Design decisions**

*Visit reasons are a fixed enum, not a lookup table.* Managing reasons is its
own feature with its own admin screen. Until a workshop asks for that, an enum
reads correctly in the API and the kiosk and costs one small migration to
extend.

*The whole status vocabulary is defined; only two transitions are implemented.*
Naming the lifecycle once is data modelling. The alternative is a migration
altering the enum type at every milestone from 6 to 10.

*A sequence for references.* Job numbers are spoken aloud, so they need to be
short and monotonic, and only a sequence hands them out without a race. Global
rather than per-year: an annual reset needs a scheduled task or a composite key,
and `J-00042` is as sayable as `J-2026-0042`.

*The vehicle must belong to the customer.* This is the expensive silent
failure — the work happens and the wrong person is called at handover. Both the
API and the booking dialog enforce it, the dialog by only offering that
customer's vehicles: a list you cannot get wrong beats an error you can.

*One open job per vehicle.* A car cannot be in the workshop twice. The conflict
names the existing job so staff go straight to it, and a closed job frees the
vehicle to return.

*SET NULL on the job's author, RESTRICT on customer and vehicle.* Staff leave,
and a departed receptionist should not block deleting their account or take job
history with them. The customer and vehicle are the subject of the work, so
deleting them should fail loudly.

*The kiosk derives the customer from the vehicle.* `POST /kiosk/jobs` takes only
a vehicle, so a terminal cannot book a car in against somebody else.

**Deliberately excluded**

Accepting a job (Milestone 6), assigning a technician (7–8), progress updates
(9), customer-facing tracking (10). The kiosk confirmation hands over to a
human rather than pretending the job has been picked up.

**Known gaps**

- The `MAX + 1` reference fallback for SQLite is racy. It never runs in
  production, but it is a footgun if anyone ever points the app at SQLite.
- No estimated completion date on a job yet — that belongs with acceptance.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Milestone 6 — Reception dashboard

**Delivered**

- Acceptance columns on `jobs` — `accepted_at`, `accepted_by_user_id`,
  `estimated_completion` — revision `0007_job_acceptance`
- `ALLOWED_TRANSITIONS`, the lifecycle expressed as a table rather than as
  scattered conditionals
- `GET /jobs/summary` — the counts a dashboard opens with, including overdue
- `POST /jobs/{id}/accept` — reception takes a job in, optionally promising a day
- `PATCH /jobs/{id}/estimate` — set or clear that promise later
- `/reception`: headline counts, the untaken queue, and accept in one tap
- A role guard on the page, and the first frontend test suite behind it
- 470 tests, 4 skipped

**Design decisions**

*The transition table lives in the model, and one guard reads it.* Milestones 7
to 9 each add a step to the same lifecycle. A table of allowed transitions is
reviewable at a glance; the chain of `if` statements it replaces is not, and
every milestone that grew it would add another way to get the lifecycle wrong.

*Acceptance is recorded, not inferred.* `accepted_at` duplicates nothing —
`updated_at` moves every time the row is touched, so by the time a technician
has updated the job twice it can no longer answer "when did we take this in?".
The same goes for `accepted_by_user_id` against `created_by_user_id`: the person
who typed the booking in is often not the person answerable for it.

*`estimated_completion` is a `Date`, not a timestamp.* The answer to "when will
it be ready?" is a day. Storing an hour would invite the UI to display one, and
that is a promise the workshop cannot keep.

*Setting the estimate is a separate endpoint from accepting it.* Reception
frequently cannot promise a day until the vehicle has been looked at. Forcing
the date into the accept call would mean either blocking acceptance or inventing
a date, and a promise made late beats one invented early.

*A past date is rejected, but an existing one is allowed to age.* You cannot
promise yesterday. A job whose promised day has passed is exactly what "overdue"
means, so the check is on the input, never on the stored value.

*The Overdue tile appears only when the count is non-zero.* A number that reads
zero every day teaches people to stop looking at it — so when it does appear, it
is new information rather than furniture.

*The page polls every 20 seconds.* Kiosk requests arrive without warning, and a
receptionist should not have to press reload to notice a customer standing at
the counter. Twenty seconds is short enough to catch a walk-up while they are
still there and long enough that an idle screen is not hammering the API.
WebSockets are Milestone 11's job, and would be the wrong first answer for one
screen polling two endpoints.

*The dashboard is guarded by role, unlike the jobs screen.* A technician needs
to read every job, so `/jobs` is open to them. This page is phrased as
reception's own worklist — "Awaiting you", "You are up to date" — and showing it
to somebody else is a screen describing the wrong person's job. The guard is
presentation only; the API enforces the same rules independently.

**Deliberately excluded**

Assigning a technician (Milestone 7), the technician's own screen (8), progress
updates (9), customer-facing tracking (10), live push instead of polling (11).
An accepted job sits in "Accepted" until Milestone 7 gives somebody a way to
move it on.

**Known gaps**

- Any signed-in user can read `GET /jobs/summary`. That is intentional — the
  counts are not sensitive and Milestones 7 and 12 want them — but it means the
  role restriction on the *page* has no API counterpart.
- Polling, not push. Two requests per client every 20 seconds is fine for one
  workshop and would not be for fifty.
- No audit trail beyond the latest acceptance: re-accepting is impossible, so
  nothing is lost yet, but Milestone 9's progress updates will need real history.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Milestone 7 — Workshop dashboard and assignment

**Delivered**

- `job_assignments` table, revision `0008_job_assignments` — a history, not a
  column
- `ASSIGNABLE_STATUSES`, narrower than open at both ends
- `POST /jobs/{id}/assign`, `POST /jobs/{id}/unassign`,
  `GET /jobs/{id}/assignments`, `GET /jobs/technicians`
- `?assigned=` and `?technician_id=` filters, and `unassigned` on the summary
- `/workshop`: counts, who is free, the queue, and the benches
- 522 tests, 4 skipped

**Design decisions**

*A table, not a column on `jobs`.* A single `assigned_technician_id` would be
smaller and would lose the previous technician the moment anybody was swapped
out. Swapping is normal — someone is off sick, a paint job goes to whoever is
free — and Milestone 13 reports on technician workload, which is a question
about the past. So the past has to survive.

*One active technician per job, enforced by a partial unique index.* Unique
among the rows where `unassigned_at IS NULL`; a plain unique constraint on
`job_id` would forbid the history the table exists to keep. It is in the
database and not only in the service because a reassignment is a close followed
by an open, and two advisors pressing Assign at the same moment would otherwise
leave a job with two technicians and no error at all.

*Assigning does not start the work.* The job stays `accepted` until a technician
actually picks it up, which is Milestone 8. Conflating the two would tell a
customer work had begun because somebody was pencilled in on Friday afternoon.

*Reassignment is not an error.* Assigning a job that already has somebody on it
closes their spell and opens a new one. Only assigning the *same* person twice
is refused, because that would otherwise close and reopen an identical row on a
double tap.

*The closing note is appended, not replaced.* Why somebody came off a job does
not supersede why they went on it.

*`technician_id` is RESTRICT where `created_by_user_id` is SET NULL.* Those
columns are context — a job still means something when the receptionist who
typed it in has left. This row *is* the technician; nulling it would leave a
record saying somebody unspecified worked on something, which is worse than no
record. Deactivating an account is the normal path and is unaffected.

*Workload counts assignable jobs, not open assignment rows.* Nobody goes back to
press Unassign on a car that has already been driven away, so a cancelled or
delivered job keeps its open row. Counting those would show technicians as
permanently busier than they are — and that count is exactly the number the next
assignment decision is made on.

*The filters are `EXISTS`, not joins.* Joining a job to its assignment history
would return it once per past spell.

*Assigning is advisors and owners; reception is deliberately excluded.*
Reception takes vehicles in. Deciding who works on what is a different
judgement, made by somebody who knows what is on each bench. An advisor keeps
reception's dashboard too, being senior to it.

*A separate screen from reception's.* The two roles look at the same jobs and
ask different questions of them. It refreshes every 45 seconds rather than 20:
work moves in hours, not in the time it takes a customer to walk from the kiosk
to the counter.

**Deliberately excluded**

The technician's own screen and starting work (Milestone 8), progress updates
and completion (9), customer-facing tracking (10), live push instead of polling
(11). An assigned job sits in "Accepted" until Milestone 8 gives the technician
a way to pick it up.

**Known gaps**

- One technician per job. Real body shops put a panel beater and a painter on
  the same car; the table shape allows it — drop the partial index — but nothing
  above it does yet.
- No capacity model. "Free" means zero jobs, not zero hours, so a technician
  with one week-long job looks busier than one with two hour-long ones.
- `GET /jobs/technicians` is readable by any signed-in user, like the summary.
- The assignment history has no screen of its own; the endpoint exists and
  Milestone 9's timeline is where it belongs.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Milestone 8 — Technician portal

**Delivered**

- `jobs.started_at`, revision `0009_job_started`
- `POST /jobs/{id}/start` — the `accepted → in_progress` transition
- `GET /jobs/mine` — the caller's own bench
- `/my-work`: one technician's jobs, and nothing else
- 551 tests, 4 skipped

**Design decisions**

*Starting is a separate act from being assigned.* Milestone 7 put a name on the
job; this one records that somebody picked up a spanner. Collapsing the two
would tell a customer work had begun because an advisor tidied the board on
Friday afternoon.

*`started_at` is a third timestamp, not a substitute for the other two.*
`accepted_at`, the assignment's `assigned_at` and `started_at` are routinely
days apart — accepted Monday, given to Sam Tuesday, started Thursday — and none
can be reconstructed from the others. Milestone 13 asks where the time goes.

*A job cannot be started with nobody on it.* It would be in bits with no screen
able to attribute it, and the workshop dashboard would show it as waiting to be
given out while it was already stripped.

*"May this person start this job?" is checked in the service, not on the route.*
It depends on who is on the job, which the route cannot know without loading it.
A technician may start their own and nobody else's; advisors and owners are
unrestricted because they legitimately press it on a technician's behalf —
somebody with their hands full of filler is not going to stop and find a tablet.
Reception is excluded, the same split as assignment: the counter and the benches
are different responsibilities.

*`GET /jobs/mine` defaults to work still to be done.* The assignment row stays
open on a closed job — nobody unassigns a car that has been driven away — so
without a status filter a technician's list would only ever grow.

*The portal is technicians only, unlike every other screen so far.* It is one
person's bench. An advisor or owner has no assignments, so offering it to them
would be an empty screen with a misleading name; they have the workshop
dashboard, which shows everybody's.

*Bigger type, fewer controls, no search.* This screen answers one question —
what am I meant to be doing — on a wall-mounted tablet, in a bright workshop,
sometimes with gloves on. The plate is the largest thing on the card because it
is what identifies the car in front of you. Started work sorts to the top, and
a promised day that has passed is called out as OVERDUE rather than left as a
date to work out.

**Deliberately excluded**

Finishing work and handing the vehicle back (Milestone 9), progress notes and a
status timeline (9), customer-facing tracking (10), live push (11). A started
job stays `in_progress` until Milestone 9 gives somebody a way to finish it.

**Known gaps**

- No way to pause or hand back a job from the portal. A technician who has to
  stop tells the advisor, who unassigns it — one more step than it should be.
- No time tracking beyond `started_at`. "How long did this take?" needs the
  completion timestamp, which arrives with Milestone 9.
- A job left `in_progress` when its technician is taken off shows on the
  workshop queue as unassigned, which is correct but unexplained on screen.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Milestone 9 — Status updates and the timeline

**Delivered**

- `job_status_events` and `jobs.ready_at` / `delivered_at`, revision
  `0010_job_status_events`, with a partial backfill
- `POST /jobs/{id}/ready` and `POST /jobs/{id}/deliver` — the last two
  transitions, so the lifecycle is now complete end to end
- `GET /jobs/{id}/timeline`
- `ready_for_collection` on the summary
- Technician portal: Finished, behind a confirmation
- Reception dashboard: a collection queue and Hand over
- Jobs screen: a history dialog on every row
- 586 tests, 4 skipped

**Design decisions**

*One method assigns `job.status`, and it always writes an event.* Every
transition goes through `JobService._move`, which guards it, sets the status and
appends to the timeline. A status change without a history entry is not
unlikely, it is unreachable — and a test reads the source to keep it that way,
so the milestone that adds a transition and forgets the log fails immediately
rather than shipping a gap nobody notices until the timeline is read.

*`_move` returns the instant it happened.* Callers stamp `accepted_at`,
`started_at`, `ready_at` and `delivered_at` with exactly that value, not a
second `now()` a few microseconds later. Two clocks for one event is how a
timeline and a row start disagreeing.

*The stage timestamps duplicate the events, deliberately.* The row answers
"where is this now?" without a join, which every dashboard query needs; the log
answers "how did it get here?", which none of them do. Both are written in one
transaction by the same method, so drift needs a bug — and there is a test that
compares them instant for instant.

*Ready and delivered are two steps, not one.* A car can sit finished for days
before anybody comes for it. Telling a customer it was "delivered" the moment
the polish went on is a lie they discover in the car park.

*Finishing is the technician's, handover is reception's.* Same row-level rule as
starting for the first, plain role guard for the second: the keys change hands at
the counter. A job whose technician was taken off mid-repair can still be
finished by whoever picks it up — the bench rule only applies when there is a
bench to compare against, or a stranded car becomes unfinishable.

*Both are confirmed rather than one-tap, unlike starting.* Starting by accident
costs nothing. Telling reception a car is ready when it is still in the booth
means somebody rings a customer who then turns up; and delivery is terminal —
nothing transitions out of it, so a mis-tap cannot be undone from any screen.

*The backfill is partial and says so.* Creation, acceptance and start can be
reconstructed from columns that already exist. Nothing anywhere records *when* a
job was cancelled, so those events are written at `updated_at` and carry a note
saying they were reconstructed. A timeline that quietly invents times is worse
than one that admits where it came from.

*The migration uses the dialect-specific `postgresql.ENUM`.* `job_status`
already exists from `0006`, and the generic `sa.Enum` ignores `create_type=False`
and emits a second `CREATE TYPE`, which fails. Migrations only ever run against
PostgreSQL — the unit tests build SQLite from the models — so the dialect type
is safe here.

**Bug found and fixed while building this**

The jobs screen's filter chips were built once and never repainted, so pressing
"All" filtered the list but left "Open" looking selected — the screen quietly
disagreeing with itself. Present since Milestone 5; noticed while driving the
history dialog, and fixed by keeping the buttons and repainting on change.

**Deliberately excluded**

Customer-facing tracking (Milestone 10), notifications (11), live push instead
of polling (11), photos against timeline entries (14). The timeline exists and
is shown to staff; showing it to a customer needs a public URL and a token,
which is Milestone 10's whole subject.

**Known gaps**

- No free-text progress notes between transitions. A technician can say
  something when finishing, but not "waiting on a wing mirror" on Tuesday. That
  wants either a note-only event or a comments table.
- Nothing walks a job back. A job marked ready by mistake stays ready; the
  lifecycle has no reverse edges, and adding them means deciding what a reversal
  does to the timeline.
- No duration reporting yet, though every timestamp it needs now exists —
  Milestone 13.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Milestone 10 — Customer tracking portal

**Delivered**

- `jobs.tracking_token_hash`, revision `0011_job_tracking`
- `GET /track/{token}` — the only unauthenticated route that returns anything
  about a customer
- `POST /jobs/{id}/tracking-link` to issue a replacement
- Booking in — at the counter or the kiosk — returns the link once
- `/track/{token}`: a phone-shaped page with no sign-in
- A QR code at the kiosk, and another in reception's re-issue dialog
- 627 tests, 4 skipped

**Design decisions**

*The link is the credential.* A customer has no account and never will — a
workshop cannot ask people to register to find out whether their car is ready.
So the token in the URL carries the authority: 256 bits of randomness, stored
as a SHA-256 digest exactly like a kiosk device token.

*Which means the plaintext exists once.* It cannot be looked up later, so "show
me their link again" is necessarily "issue a new one", and the old one stops
working. The re-issue dialog says so before the button is pressed, because a
receptionist who thinks they are reading back an existing link would otherwise
break the one the customer already has.

*A purpose-built response model, not a filtered `JobRead`.* Everything absent
from `PublicJobRead` is absent by decision: no staff names, no internal notes,
no cancellation reason, no phone number, no identifiers that reach another
record. A test asserts on the *whole* field set, so a field added later fails
rather than quietly publishing itself.

*Notes are withheld entirely.* "Blended into the wing" is fine; there is no way
to tell it apart from something never meant to leave the workshop. Customer-safe
updates need notes *marked* as customer safe, which is a feature in its own
right rather than a field to reuse.

*Customer vocabulary, not workshop vocabulary.* "Awaiting reception" is what a
queue is called internally; the customer is told "Booked in", with a sentence
saying what that means for them.

*A wrong token and an invented one are indistinguishable.* Both are `404` with
the same message, so the page cannot be used to test whether a link ever
existed.

*Rate limited by caller, not by token.* Limiting per token would bound how often
one customer may refresh while leaving a sweep across many tokens unlimited —
exactly backwards.

*Its own router, with no guard at all.* A route without authentication should be
conspicuous rather than hidden among guarded ones.

*A QR code, generated in-process.* Forty-three characters is unusable as
something to read off a screen and type. `segno` is pure Python with no
dependencies of its own; handing customer tracking URLs to a third-party chart
API to draw would be a data leak dressed up as convenience.

*The public base URL is frontend configuration.* The API has no opinion about
where the UI is hosted, and returns the token alone.

**Bugs found and fixed while building this**

1. **The QR never rendered.** `segno` writes bytes even for SVG, and the helper
   used `StringIO`. It raised *inside* a NiceGUI render — no JavaScript error,
   no failed request — so the kiosk drew the heading and then stopped, taking
   the Finish button below it with it. Found by looking at a screenshot. There
   is now a unit test that decodes the data URI and checks it really is SVG.
2. **`frontend/tests` was never exempted from the docstring rules** that
   `backend/tests` has had since Milestone 0. Fixed in `pyproject.toml`.

**Deliberately excluded**

Sending the link by SMS or email (Milestone 11), live updates instead of a
refresh button (11), customer-visible progress notes, photos (14), and any way
for a customer to reply. The page is read-only on purpose.

**Known gaps**

- Distribution is by QR at the counter or the kiosk. A customer who books by
  phone has no way to receive a link until Milestone 11.
- Links never expire. A delivered job's link keeps working, which is deliberate
  — people check afterwards — but there is no retention policy.
- The rate limiter is keyed on `X-Forwarded-For` when present, which is
  client-supplied. Sound only behind a proxy that overwrites it.
- Re-issuing is the only way to recover a lost link, and it silently breaks the
  old one for anybody else holding it.
- The Milestone 1 login rate-limit gap and the kiosk idle-timeout gap are both
  still open.

## Target workflow

The flow every later milestone builds toward:

```
Customer arrives → kiosk → new or existing customer → register vehicle
   → choose visit reason → job request created → reception accepts
   → advisor assigns technician → technician updates progress
   → customer receives updates → vehicle delivered
```

## Roles

| Role | Uses | From |
|---|---|---|
| Customer | Kiosk, tracking portal | Milestone 4 |
| Reception | Reception dashboard | Milestone 6 |
| Service advisor | Workshop dashboard, assignment | Milestone 7 |
| Technician | Technician portal | Milestone 8 |
| Owner | Owner dashboard, reports | Milestone 12 |
