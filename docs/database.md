# Database

PostgreSQL 16, accessed asynchronously through SQLAlchemy 2.x with `asyncpg`.
Schema changes are made only through Alembic migrations.

## Current schema

Eight tables, through revision `0011_job_tracking`.

### `users` — staff accounts

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `email` | `varchar(320)` | Unique index; matched case-insensitively |
| `full_name` | `varchar(120)` | |
| `hashed_password` | `varchar(255)` | Argon2id; never returned by the API |
| `role` | `user_role` enum | Indexed — the workshop dashboard filters by it |
| `is_active` | `boolean` | Deactivation blocks sign-in and ends sessions |
| `last_login_at` | `timestamptz` | Nullable until first sign-in |

Only staff live here. Customers are walk-up kiosk users with no credentials;
they get their own table in Milestone 2. Putting them here would mean a
nullable password column and a role that can never log in.

### `refresh_tokens` — revocable sessions

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `jti` | `varchar(36)` | Unique index; the token's ID, **not** the token |
| `user_id` | `uuid` | FK → `users.id`, `ON DELETE CASCADE` |
| `expires_at` | `timestamptz` | |
| `revoked_at` | `timestamptz` | Null while live |

Composite index on `(user_id, revoked_at)` for "revoke everything for this
user", which runs on deactivation, password change, and replay detection.

Storing only the `jti` means a leaked table yields no usable credential. Access
tokens are not stored at all — checking every request against the database
would remove the point of using JWTs.

### `customers` — people who bring vehicles in

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `phone` | `varchar(20)` | **Unique index.** Canonical E.164, e.g. `+447712345678` |
| `full_name` | `varchar(120)` | Plain btree index for name search |
| `email` | `varchar(320)` | Optional, **not** unique — a household shares one |
| `notes` | `text` | Free text for reception |
| `is_active` | `boolean` | Archived, never deleted |

`phone` carries the identity, not `email`: the kiosk asks for a phone number,
many customers give no email, and a household shares one address. The number is
normalised to E.164 by libphonenumber before it is stored, so `07712 345678`
and `+44 7712 345678` are the same row. Get this wrong and the workshop
accumulates duplicate customers silently — which is why the normaliser is
delegated to a library rather than hand-rolled.

No credentials here. Customers do not sign in; should Milestone 4 verify them
by SMS, that is an additive table of verification attempts, not a password
column on this one.

The name index is a plain btree, which serves prefix matches. The current
search also does substring matching, which the index cannot serve — if the
customer list grows enough for that to hurt, this wants a trigram index
(`pg_trgm`), not a bigger btree.

### `vehicles` — the cars themselves

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `registration` | `varchar(15)` | **Unique index.** Canonical: uppercase, alphanumeric only |
| `vin` | `varchar(17)` | Optional, **unique where present** |
| `customer_id` | `uuid` | FK → `customers.id`, `ON DELETE RESTRICT`, indexed |
| `make`, `model` | `varchar(60)` | Composite index for search |
| `colour`, `year`, `notes` | | Optional |
| `is_active` | `boolean` | Archived, never deleted |

`registration` is unique for the same reason `customers.phone` is: it is how
the workshop identifies the thing in front of it, and two rows for `AB12 CDE`
and `ab12cde` would split one car's service history.

`vin` is unique *where present*. PostgreSQL permits many NULLs in a unique
index, which is exactly the semantics an optional identifier wants — and why a
blank VIN is stored as NULL rather than an empty string, which would collide.

`ON DELETE RESTRICT`, not CASCADE. Customers are archived rather than deleted,
so a delete that would orphan vehicles indicates a bug: it should fail loudly
rather than silently take service history with it. Verified — deleting a
customer with vehicles raises a foreign key violation.

`ck_vehicles_year_plausible` bounds `year` to 1885–2100 at the database level,
behind the schema validation. A typo'd year is a silent data-quality problem
that only surfaces in Milestone 13's reports. Verified — a direct SQL insert of
`1700` is rejected.

Both relationships are declared `lazy="raise"`. In async SQLAlchemy an
unintended lazy load surfaces as `MissingGreenlet`, often during response
serialisation; raising at development time instead forces callers to eager-load
explicitly, which is what the vehicle repository does on every read.

### `kiosk_devices` — enrolled terminals

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `name`, `location` | `varchar` | How staff recognise the tablet |
| `token_hash` | `varchar(64)` | **Unique index.** SHA-256 of the device token |
| `is_active` | `boolean` | Revoked terminals fail on their next request |
| `last_seen_at` | `timestamptz` | Spots a terminal that has been unplugged |

Only the digest is stored; the plaintext token exists once, at enrolment. A
leaked table therefore yields no usable credential.

SHA-256 here, not Argon2 — the opposite of the choice for passwords, and
deliberately so. Argon2 is slow to make guessing a low-entropy human password
expensive. A 256-bit random token cannot be guessed, so a slow hash would buy
nothing and would be paid on every kiosk request.

There is **no kiosk session table**. A walk-up is held entirely in the page's
server-side state and discarded when the customer finishes; nothing about them
persists on the device between visits. Milestone 5 introduces the job record
that gives a visit a lasting identity.

### `jobs` — one visit

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `reference_number` | `bigint` | Unique; allocated from `job_reference_seq` |
| `reference` | `varchar(20)` | Unique index. `J-00042` — what staff say aloud |
| `customer_id` | `uuid` | FK → `customers.id`, RESTRICT, indexed |
| `vehicle_id` | `uuid` | FK → `vehicles.id`, RESTRICT, indexed |
| `visit_reason` | `visit_reason` enum | Why it is in |
| `description` | `text` | The customer's own words; required for `other` |
| `status` | `job_status` enum | Indexed — every dashboard filters on it |
| `source` | `job_source` enum | `kiosk` or `reception` |
| `created_by_user_id` | `uuid` | FK → `users.id`, **SET NULL**; null for kiosk jobs |
| `accepted_at` | `timestamptz` | When reception took it in; null until then |
| `accepted_by_user_id` | `uuid` | FK → `users.id`, **SET NULL**; who took it in |
| `estimated_completion` | `date` | The day promised to the customer; nullable |
| `started_at` | `timestamptz` | When a technician picked it up; null until then |
| `ready_at` | `timestamptz` | When the work was finished |
| `delivered_at` | `timestamptz` | When the customer took it away |
| `cancellation_reason` | `text` | Why it was withdrawn |
| `tracking_token_hash` | `varchar(64)` | **Unique.** SHA-256 of the customer's tracking token |

**Why a sequence.** Job numbers are spoken between staff, so a job needs a
short identity alongside its UUID. `job_reference_seq` is the only way to hand
out a monotonic number without two concurrent bookings colliding. It is global
rather than reset per year: an annual reset needs either a scheduled task or a
composite key, and `J-00042` is as sayable as `J-2026-0042`.

SQLite has no sequences, so the unit-test path falls back to `MAX + 1`. That
fallback is racy and exists only so the suite runs without a database server;
production always takes the sequence branch, and the unique constraint is what
makes the difference safe to reason about.

**Only the digest of the tracking token is stored**, for the same reason as
kiosk device tokens and passwords: a leaked table should yield no working
credential. The consequence shapes the feature — the plaintext exists once, in
the response that minted it, so re-issuing a link is the only way to "recover"
one and it stops the previous link working.

Unique rather than merely indexed. The token is the *only* credential on the
tracking page, so two jobs sharing one would be two customers looking at each
other's vehicle. Nullable, because jobs that predate the feature have no link
until somebody asks for one; the migration deliberately backfills nothing, since
a token whose plaintext was discarded is a link nobody can follow.

**Why SET NULL on the author.** Staff leave. A departed receptionist must not
block deleting their account, and must not take the job history with them —
unlike the customer and vehicle, which are RESTRICT because they are the
subject of the work.

**The status vocabulary is complete, the transitions are not.** All six values
exist in the enum from migration `0006`, but only `requested` → `accepted` →
`cancelled` are implemented so far. Naming the lifecycle once is data modelling;
the alternative is an enum-altering migration at every milestone from 6 to 10.
What each status may become lives in `ALLOWED_TRANSITIONS` in the model, not in
the schema — a check constraint cannot see the row's previous value, so the
database can enforce the vocabulary but not the path through it.

**Two foreign keys to `users`, added in `0007_job_acceptance`.** Because there
are now two, both relationships name their `foreign_keys` explicitly;
SQLAlchemy cannot guess which column a relationship means once a second one
appears.

**Why `accepted_at` rather than reading `updated_at`.** This is not duplication:
`updated_at` moves every time the row is touched, so after a technician updates
the job twice it can no longer answer "when did we take this in?". Same for
`accepted_by_user_id` against `created_by_user_id` — the person who typed the
booking in is often not the person answerable for it.

**A timestamp per stage, not one.** `accepted_at`, the assignment's
`assigned_at`, `started_at`, `ready_at` and `delivered_at` are routinely days
apart, and none can be reconstructed from the others. A job accepted Monday,
assigned Tuesday and started Thursday has three different answers to "when did
this begin?" — Milestone 13 asks where the time goes, so each is recorded as it
happens.

These are the same facts as the `job_status_events` rows, denormalised. That is
real duplication and it is deliberate: the row answers "where is this now?"
without a join, which every dashboard needs, and the log answers "how did it get
here?", which none of them do. Both are written by `JobService._move` inside one
transaction, so they cannot drift without a bug, and a test compares them
instant for instant.

**Why `estimated_completion` is a `date`.** The answer to "when will it be
ready?" is a day. Storing a timestamp would invite the UI to show an hour, and
that is a promise the workshop cannot keep.

All three columns are nullable with no backfill: every job that existed before
this migration was `requested`, and a `requested` job has by definition not been
accepted. Null is the correct answer, not a gap.

### `job_assignments` — who is working on what

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `job_id` | `uuid` | FK → `jobs.id`, **CASCADE**, indexed |
| `technician_id` | `uuid` | FK → `users.id`, **RESTRICT**, indexed |
| `assigned_by_user_id` | `uuid` | FK → `users.id`, SET NULL — the advisor who decided |
| `assigned_at` | `timestamptz` | When the spell started |
| `unassigned_at` | `timestamptz` | Null while the technician is still on it |
| `note` | `text` | "Back from paint", "Sam is off sick" |

**A table, not a column on `jobs`.** A single `assigned_technician_id` would be
smaller and would lose the previous technician the moment anybody was swapped
out. Swapping is normal, and Milestone 13 reports on technician workload — a
question about the past, so the past has to survive.

**`uq_job_assignments_one_active_per_job` is a partial unique index.** Unique
among the rows where `unassigned_at IS NULL`, which is the only way to say "one
technician at a time" without forbidding the history this table exists to keep.

It is in the database rather than only in the service on purpose: a reassignment
is a close followed by an open, and two advisors pressing Assign at the same
moment would otherwise leave a job with two technicians and no error at all.
Verified — a direct SQL insert of a second open row is rejected.

**`technician_id` is RESTRICT, unlike the SET NULL used elsewhere for staff.**
`jobs.created_by_user_id` and `jobs.accepted_by_user_id` are context: a job still
means something when the receptionist who typed it in has left. This row *is*
the technician. Nulling it would leave a record saying somebody unspecified
worked on something, which is worse than no record, and CASCADE would silently
rewrite a job's history. Deactivating an account is the normal path and is
untouched by this. Verified — deleting a technician who has worked raises a
foreign key violation.

**`ck_job_assignments_ended_after_it_started`** stops a spell ending before it
began. Verified — a direct insert with an earlier `unassigned_at` is rejected.

**`job_id` is CASCADE**, unlike the customer and vehicle on `jobs`. An
assignment has no meaning without its job, so if a job ever were deleted, its
assignment rows should go with it rather than dangle.

`unassigned_at` carries the meaning of "current" — it is what the partial index
keys off, what `Job.active_assignment` filters on, and what the `?assigned=` and
`?technician_id=` query filters test with `EXISTS`.

### `job_status_events` — the lifecycle as a history

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | PK |
| `job_id` | `uuid` | FK → `jobs.id`, **CASCADE** |
| `from_status` | `job_status` enum | Null on the first entry only |
| `to_status` | `job_status` enum | |
| `changed_by_user_id` | `uuid` | FK → `users.id`, SET NULL; null for kiosk bookings |
| `note` | `text` | "Waiting on a wing mirror", "Collected by the customer's son" |
| `occurred_at` | `timestamptz` | When it happened |

Composite index on `(job_id, occurred_at)`: every read of this table is "the
history of one job, in order".

**`from_status` is nullable, and only for creation.** A job that has just been
created came from nowhere; inventing a previous status would make the timeline
read as though something preceded the customer walking in.

**`occurred_at` rather than leaning on `created_at`.** They are equal today, but
`created_at` is infrastructure — anything that ever rewrote a row would move it
— and this column is the timeline's actual subject.

**SET NULL on the author, unlike `job_assignments.technician_id`.** An
assignment row *is* the technician and means nothing without them. A status
event still says something useful when the person who did it has left: the
workshop did move the job, on that date.

**The enum type is reused, not redefined.** `job_status` was created by `0006`
for `jobs.status`. The migration references it with `postgresql.ENUM(...,
create_type=False)` — the generic `sa.Enum` ignores that flag and emits a second
`CREATE TYPE`, which fails.

Rows are only ever written by `JobService._move`, which is also the only code
that assigns `job.status`. That is what makes the history complete rather than
best-effort.

### The target model, for context — the rest is not built yet:

```mermaid
erDiagram
    CUSTOMER ||--o{ VEHICLE : owns
    VEHICLE  ||--o{ JOB : "has jobs"
    CUSTOMER ||--o{ JOB : requests
    USER     ||--o{ JOB : "advises / receives"
    USER     ||--o{ JOB_ASSIGNMENT : "works on"
    JOB      ||--o{ JOB_ASSIGNMENT : "assigned via"
    JOB      ||--o{ JOB_STATUS_EVENT : "progresses through"
    JOB      ||--o{ JOB_PHOTO : documents
```

| Table | Milestone |
|---|---|
| `users` | 1 ✅ |
| `refresh_tokens` | 1 ✅ |
| `customers` | 2 ✅ |
| `vehicles` | 3 ✅ |
| `jobs` | 5 ✅ (acceptance 6 ✅) |
| `job_assignments` | 7 ✅ |
| `job_status_events` | 9 ✅ |
| `notifications` | 11 |
| `job_photos` | 14 |

## Conventions

Settled in Milestone 0 because changing them later means rewriting every
migration.

**Primary keys** — UUID (`uuid4`), via `UUIDPrimaryKeyMixin`. The column type is
`sqlalchemy.Uuid`, not the PostgreSQL-specific one: native `uuid` in production,
`CHAR(32)` under SQLite, which is what lets unit tests run without a database
server.

**Timestamps** — every table gets `created_at` / `updated_at` from
`TimestampMixin`, defaulted by PostgreSQL's `now()` rather than by Python, so
rows inserted by a migration or by hand are stamped consistently. All timestamp
columns are `timestamptz`; a naive column silently discards the offset, and
Milestone 13's "jobs completed today" would then compare times of unknown
origin.

**Enums** — native PostgreSQL enum types. A migration that drops the last table
using one must drop the type too: PostgreSQL does not remove it automatically,
and the next `upgrade` fails with "type already exists". `0002_auth` does this
explicitly, and the round trip is exercised in CI.

**Constraint naming** — `Base.metadata` carries a naming convention:

| Type | Pattern |
|---|---|
| Primary key | `pk_<table>` |
| Foreign key | `fk_<table>_<column>_<referred_table>` |
| Unique | `uq_<table>_<columns>` |
| Index | `ix_<table>_<columns>` |
| Check | `ck_<table>_<name>` |

Without it, PostgreSQL invents names, Alembic cannot reliably find them, and
downgrades fail.

**Indexes** — added with the migration that introduces the query needing them,
not speculatively. Foreign keys get one by default; PostgreSQL does not create
them automatically and unindexed FKs make cascading deletes slow.

**Normalisation** — no duplicated data. Denormalisation requires a measured
reason recorded in the migration docstring.

## Working with migrations

```bash
make revision m="add customers table"   # autogenerate from models
make migrate                            # alembic upgrade head
alembic downgrade -1                    # roll back one revision
alembic history --verbose               # inspect the chain
alembic upgrade head --sql              # emit SQL without applying
```

Every migration must define a working `downgrade`. Always read an autogenerated
revision before committing it: Alembic does not detect renames (it emits
drop + create, losing data) and cannot infer server defaults on new non-null
columns.

New model packages must be imported in `backend/models/__init__.py`. Alembic's
`env.py` imports that package to populate `Base.metadata`; a model that is not
imported is invisible to autogenerate, which will then propose dropping its
table.

## Transactions

One request, one session, one transaction — `Database.session` commits on
success and rolls back on any exception. Repositories `flush` (to get generated
values) but never `commit`; ownership of the transaction stays with the request.
