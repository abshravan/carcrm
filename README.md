# Car Body Workshop Management System

A management system for a car body workshop: customers check in at a
self-service kiosk, reception accepts the job, an advisor assigns a technician,
and the customer follows progress through to delivery.

**Status: Milestone 10 — customer tracking.** The whole workflow runs, and the
customer can now watch it. They walk up to the kiosk, are recognised by phone
number, pick their vehicle and why it is in, get a job number — and a QR code
they scan on the way out. The request appears on reception's dashboard without
anyone pressing reload; reception takes it in, optionally promising a day; an
advisor gives it to a technician from the workshop screen; the technician starts
it and marks it finished; reception hands the keys back. At every step the
customer can open their link, with no sign-in, and see where their car has got
to. Telling them without being asked — by SMS or email — is Milestone 11.

---

## Tech stack

| Concern | Choice |
|---|---|
| API | FastAPI (Python 3.11+) |
| Database | PostgreSQL 16 |
| ORM | SQLAlchemy 2.x (async, `asyncpg`) |
| Migrations | Alembic |
| Validation | Pydantic v2 |
| Frontend | NiceGUI |
| Auth | JWT (PyJWT) + Argon2id (argon2-cffi) |
| Phone numbers | libphonenumber (`phonenumbers`) |
| Plates | Canonical normalisation, region-aware display |
| QR codes | segno (pure Python, generated in-process) |
| Tests | pytest |
| Containers | Docker Compose |

---

## Quick start (Linux/macOS)

```bash
./scripts/setup.sh     # virtualenv, .env with generated secrets, database, demo data
./scripts/run.sh       # API + UI, Ctrl-C stops both
```

`setup.sh` prints five staff accounts, one shared password, a kiosk token and a
customer tracking link. It is safe to run twice: it creates what is missing and
leaves what is there — in particular it never overwrites an existing `.env`,
which holds secrets the database was migrated against.

| Service | URL |
|---|---|
| Staff screens | http://localhost:8080 |
| Customer kiosk | http://localhost:8080/kiosk |
| API docs (Swagger) | http://localhost:8000/docs |
| API | http://localhost:8000 |
| PostgreSQL | `localhost:5432` |

| Flag | Effect |
|---|---|
| `--no-demo` | Set up an empty database; you create the first account yourself |
| `--reset` | Drop every table first. **Deletes all data** |

It uses Docker for PostgreSQL when the daemon is running, and otherwise a
PostgreSQL already installed on the machine — telling you exactly which role and
database to create if it cannot log in. `./scripts/run.sh api`, `ui`, or
`--reload` narrow what it starts.

## Quick start (Windows)

```bat
scripts\setup.cmd
scripts\run.cmd
```

Same behaviour, same output, same flags — spelled the PowerShell way:

| Linux/macOS | Windows |
|---|---|
| `./scripts/setup.sh --reset` | `scripts\setup.cmd -Reset` |
| `./scripts/setup.sh --no-demo` | `scripts\setup.cmd -NoDemo` |
| `./scripts/run.sh api` | `scripts\run.cmd -What Api` |
| `./scripts/run.sh --reload` | `scripts\run.cmd -Reload` |

The `.cmd` files are two-line wrappers around `setup.ps1` and `run.ps1`. **Use
them.** A default Windows install refuses to run a `.ps1` at all — "running
scripts is disabled on this system" — and the wrapper passes
`-ExecutionPolicy Bypass` for that one process, changing nothing on the machine.
To call the scripts directly:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -Reset
```

They work on the Windows PowerShell that ships with Windows (5.1) and on
PowerShell 7, and use Docker Desktop for PostgreSQL when it is running. If it
is not, they look for a native install — including under
`C:\Program Files\PostgreSQL\*\bin`, which the standard installer does not add
to `PATH`.

Install Python from [python.org](https://www.python.org/downloads/) and **tick
"Add python.exe to PATH"**. The Microsoft Store stub named `python.exe` is not
an interpreter — it opens the Store — and the script detects and skips it rather
than failing later with something baffling.

### What the demo data contains

Every screen in this system is a queue of something, and an empty queue teaches
you nothing. So `setup.sh` builds a workshop mid-week: one job at each stage —
waiting at the counter, waiting from the kiosk, accepted, assigned, in progress,
overdue, ready to collect, collected, cancelled — spread across two technicians,
plus the customers and vehicles they belong to.

Seeding **refuses to run** unless `CARCRM_ENVIRONMENT` is `local` or `test`. It
writes accounts sharing one password and invents customer records; that is fine
on a laptop and nowhere else, and the check is not overridable by a flag.

## Quick start — Docker Compose

```bash
cp .env.example .env
# Generate the two required secrets — neither has a default:
python -c "import secrets; print('CARCRM_JWT_SECRET_KEY=' + secrets.token_urlsafe(48))" >> .env
python -c "import secrets; print('CARCRM_UI_STORAGE_SECRET=' + secrets.token_urlsafe(48))" >> .env

make up            # docker compose up --build
make owner         # create the first owner account
```

`make down` stops everything and removes the database volume.

> **Untested.** No Docker daemon has been available in this project's
> development environment, so the Compose path is written from the
> configuration and has never actually been run. `scripts/setup.sh` and the
> native PostgreSQL path are what has been verified.

## Quick start — by hand

```bash
cp .env.example .env
make install                        # pip install -e ".[dev]"
docker compose up -d db             # PostgreSQL only
make migrate                        # alembic upgrade head
make api                            # terminal 1 → http://localhost:8000
make ui                             # terminal 2 → http://localhost:8080
```

### Creating the first account

Staff accounts are created by an owner. The first owner has nobody to create
them, so the CLI does it — deliberately not an HTTP endpoint, which would be an
unauthenticated way to mint an owner:

```bash
python -m backend.cli create-user --email owner@example.com \
    --full-name "Workshop Owner" --role owner      # prompts for the password
python -m backend.cli list-users
python -m backend.cli purge-expired-tokens
python -m backend.cli seed-demo                    # local only — see above
```

Roles: `owner`, `advisor`, `reception`, `technician`.

### Setting up a kiosk terminal

```bash
python -m backend.cli enrol-kiosk --name "Reception tablet" --location "Front desk"
```

The token is printed **once**. Set it on the tablet as `CARCRM_UI_KIOSK_TOKEN`
and open `/kiosk`. Without the token that page explains what is missing rather
than failing. Revoke a lost tablet from `POST /api/v1/kiosk/devices/{id}/revoke`
— it stops working on its next request.

Put the token in `.env` rather than exporting it into a shell. A real
environment variable takes precedence over `.env`, so an exported copy outlives
the next database reset and silently shadows the correct value — the kiosk then
turns customers away with a token that looks right in the file.

**If the kiosk says "This terminal is not authorised":** its token no longer
matches any terminal on the server, usually because the database was reset or
rebuilt after the token was issued. Check with:

```bash
python -m backend.cli kiosk-status
```

`scripts/setup.sh` (and `scripts\setup.cmd`) run that on every invocation and
re-enrol the terminal automatically when it fails, so running setup again is the
fix. The token is read once at startup, so restart the application afterwards.

### Customer tracking links

Booking a vehicle in mints a link the customer follows with no sign-in. At the
kiosk it is shown as a QR code on the confirmation screen; at the counter,
reception issues one from the job row.

Set `CARCRM_UI_PUBLIC_BASE_URL` to the address a customer's phone can reach —
not the internal one the kiosk uses, or the QR codes will work on the workshop
wifi and nowhere else.

Only the digest of a token is stored, like a password or a kiosk token. So an
existing link **cannot be looked up**: asking for it issues a new one and stops
the old one working. That is the trade for a URL that needs no password, and the
re-issue dialog says so before the button is pressed.

---

## Project layout

```
backend/
  api/            Dependency injection + router aggregation
  core/           Config, logging, exceptions, error handlers
  database/       Declarative base, session lifecycle, Alembic migrations
  models/         SQLAlchemy models
  repositories/   Data access, repository pattern
  schemas/        Pydantic request/response models
  services/       Business logic — no framework imports
  routers/        HTTP endpoints
  tests/          pytest suite
frontend/         NiceGUI app (own process, talks to the API over HTTP)
  pages/          One module per screen
  tests/          The page guards — the screens themselves are driven in a browser
docker/           Dockerfiles
docs/             Architecture, database and API documentation
scripts/          setup + run, as shell scripts and as PowerShell
requirements*.txt Locked dependencies, generated from pyproject.toml
```

Request flow: `router → service → repository → database`. Each layer depends
only on the one beneath it, and nothing beneath `routers/` imports FastAPI.

---

## Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/health/live` | — | Liveness — process is up, checks nothing else |
| GET | `/api/v1/health/ready` | — | Readiness — dependencies reachable (503 if not) |
| POST | `/api/v1/auth/login` | — | Exchange credentials for a token pair |
| POST | `/api/v1/auth/refresh` | — | Rotate a refresh token |
| POST | `/api/v1/auth/logout` | — | Revoke a refresh token |
| GET | `/api/v1/auth/me` | Bearer | The current user |
| POST | `/api/v1/auth/change-password` | Bearer | Change own password |
| POST | `/api/v1/auth/users` | Owner | Create a staff account |
| GET | `/api/v1/auth/users` | Owner | List accounts, filterable by role |
| POST | `/api/v1/auth/users/{id}/deactivate` | Owner | Block sign-in, end sessions |
| POST | `/api/v1/auth/users/{id}/activate` | Owner | Restore sign-in |
| GET | `/api/v1/customers` | Any staff | List and search customers |
| GET | `/api/v1/customers/by-phone` | Any staff | Look up by phone, any format |
| GET | `/api/v1/customers/{id}` | Any staff | One customer |
| POST | `/api/v1/customers` | Reception+ | Register a customer |
| PATCH | `/api/v1/customers/{id}` | Reception+ | Partial edit |
| POST | `/api/v1/customers/{id}/archive` | Reception+ | Hide, keep history |
| POST | `/api/v1/customers/{id}/restore` | Reception+ | Unhide |
| GET | `/api/v1/vehicles` | Any staff | List and search vehicles |
| GET | `/api/v1/vehicles/by-registration` | Any staff | Look up by plate, any spacing |
| GET | `/api/v1/vehicles/{id}` | Any staff | One vehicle |
| POST | `/api/v1/vehicles` | Reception+ | Register a vehicle |
| PATCH | `/api/v1/vehicles/{id}` | Reception+ | Edit, or transfer to a new owner |
| POST | `/api/v1/vehicles/{id}/archive` | Reception+ | Hide, keep history |
| POST | `/api/v1/vehicles/{id}/restore` | Reception+ | Unhide |
| POST | `/api/v1/kiosk/devices` | Owner | Enrol a terminal (token shown once) |
| GET | `/api/v1/kiosk/devices` | Owner | List terminals |
| POST | `/api/v1/kiosk/lookup` | Kiosk | "Have we met?" by phone number |
| POST | `/api/v1/kiosk/customers` | Kiosk | Customer registers themselves |
| POST | `/api/v1/kiosk/vehicles` | Kiosk | Customer adds a vehicle |
| POST | `/api/v1/kiosk/jobs` | Kiosk | Customer books their vehicle in |
| GET | `/api/v1/jobs` | Any staff | List and search jobs |
| GET | `/api/v1/jobs/summary` | Any staff | Counts by status, open, overdue and unassigned |
| GET | `/api/v1/jobs/technicians` | Any staff | Technicians with their current workload |
| GET | `/api/v1/jobs/mine` | Any staff | The caller's own bench |
| GET | `/api/v1/jobs/visit-reasons` | Any staff | Selectable reasons |
| GET | `/api/v1/jobs/by-reference/{ref}` | Any staff | Find by job number |
| POST | `/api/v1/jobs` | Reception+ | Book a vehicle in |
| POST | `/api/v1/jobs/{id}/accept` | Reception+ | Take a job in |
| PATCH | `/api/v1/jobs/{id}/estimate` | Reception+ | Set or clear the promised day |
| POST | `/api/v1/jobs/{id}/cancel` | Reception+ | Withdraw a job |
| GET | `/api/v1/jobs/{id}/assignments` | Any staff | Who has worked on it |
| POST | `/api/v1/jobs/{id}/assign` | Advisor+ | Put a technician on it |
| POST | `/api/v1/jobs/{id}/unassign` | Advisor+ | Take the technician off it |
| POST | `/api/v1/jobs/{id}/tracking-link` | Reception+ | Issue a customer tracking link |
| GET | `/api/v1/track/{token}` | **None** | The customer follows their own job |
| POST | `/api/v1/jobs/{id}/start` | Assignee, advisor+ | Start work on it |
| POST | `/api/v1/jobs/{id}/ready` | Assignee, advisor+ | Mark the work finished |
| POST | `/api/v1/jobs/{id}/deliver` | Reception+ | Hand the vehicle back |
| GET | `/api/v1/jobs/{id}/timeline` | Any staff | Every status it has held |
| GET | `/docs` | — | Swagger UI |

"Reception+" is reception, advisor and owner; "Advisor+" is advisor and owner —
reception takes vehicles in, but deciding who works on what is a different
judgement. "Kiosk" means an enrolled terminal presenting `X-Kiosk-Token`, not a
signed-in user. See [`docs/api.md`](docs/api.md) for the token model, role rules, how
phone numbers and plates are normalised, and what the kiosk deliberately does
and does not disclose.

---

## Development

```bash
make test        # unit tests
make test-cov    # with coverage
make lint        # ruff check + format check
make typecheck   # mypy
make check       # everything CI runs
make lock        # regenerate requirements*.txt from pyproject.toml
```

### Dependencies

`pyproject.toml` is the source of truth and declares ranges. The two lock files
are those ranges resolved to exact versions, so a clone installs the environment
this was actually tested against:

```bash
pip install -r requirements.txt        # to run it
pip install -r requirements-dev.txt    # to run the tests too
```

Both are generated by `make lock` — edit `pyproject.toml` and re-run it, never
edit them by hand. It compiles with `--universal`, which resolves for every
platform at once and writes the environment markers to match. That matters:
resolved on Linux without it, the lock pins `uvloop` unconditionally and every
`pip install -r requirements.txt` on Windows fails, because `uvloop` has no
Windows wheels.

`backend/tests/test_requirements.py` fails if the two ever disagree — a
dependency added to `pyproject.toml` but not re-locked, a pin that has drifted
outside its declared range, a line that is not pinned at all, or a lock that
would not install on Windows.

Integration tests are marked `integration` and skip unless
`CARCRM_TEST_DATABASE_URL` points at a real PostgreSQL database:

```bash
CARCRM_TEST_DATABASE_URL=postgresql+asyncpg://carcrm:carcrm@localhost:5432/carcrm \
  pytest -m integration
```

### Migrations

```bash
make revision m="add customers table"   # autogenerate
make migrate                            # apply
alembic downgrade -1                    # roll back one
```

New model packages must be imported in `backend/models/__init__.py`, otherwise
Alembic autogenerate will not see them and will propose dropping their tables.

---

## Configuration

Every setting is an environment variable; see `.env.example` for the full list.
Backend variables use the `CARCRM_` prefix, frontend variables `CARCRM_UI_`.
`.env` is gitignored.

Two secrets are **required and have no default**, so the process refuses to
start without them rather than falling back to a value an attacker could guess:

| Variable | Purpose |
|---|---|
| `CARCRM_JWT_SECRET_KEY` | Signs JWTs. Minimum 32 characters. |
| `CARCRM_UI_STORAGE_SECRET` | Signs the UI session cookie. Minimum 32 characters. |

One more setting is worth checking before first use:

| Variable | Default | Purpose |
|---|---|---|
| `CARCRM_DEFAULT_REGION` | `GB` | ISO country code for the workshop. Decides how phone numbers typed without an international prefix are read, and how plates are spaced for display. **Set this to the workshop's country** — a wrong value silently creates duplicate customers. |

Because settings now include a required secret, the API is served through
uvicorn's factory mode (`backend.main:create_app --factory`) — there is no
module-level `app`, so importing the module never demands a full environment.

---

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — layers, request flow, decisions
- [`docs/database.md`](docs/database.md) — schema, conventions, ERD
- [`docs/api.md`](docs/api.md) — conventions, error format, pagination
- [`docs/milestones.md`](docs/milestones.md) — delivery plan and status
