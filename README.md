# Car Body Workshop Management System

A management system for a car body workshop: customers check in at a
self-service kiosk, reception accepts the job, an advisor assigns a technician,
and the customer follows progress through to delivery.

**Status: Milestone 9 — status updates.** The core workflow now runs end to
end. A customer walks up to the kiosk, is recognised by phone number, picks
their vehicle and why it is in, and gets a job number. The request appears on
reception's dashboard without anyone pressing reload; reception takes it in,
optionally promising a day; an advisor gives it to a technician from the
workshop screen, which shows who is free; the technician sees it on their own
bench, starts it and marks it finished; and reception hands the keys back. Every
step is recorded, so any job can show exactly what happened to it and when.
Showing that history to the customer is Milestone 10.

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
| Tests | pytest |
| Containers | Docker Compose |

---

## Quick start — Docker

```bash
cp .env.example .env
# Generate the two required secrets — neither has a default:
python -c "import secrets; print('CARCRM_JWT_SECRET_KEY=' + secrets.token_urlsafe(48))" >> .env
python -c "import secrets; print('CARCRM_UI_STORAGE_SECRET=' + secrets.token_urlsafe(48))" >> .env

make up            # docker compose up --build
make owner         # create the first owner account
```

| Service | URL |
|---|---|
| API | http://localhost:8000 |
| API docs (Swagger) | http://localhost:8000/docs |
| UI | http://localhost:8080 |
| PostgreSQL | `localhost:5432` |

`make down` stops everything and removes the database volume.

## Quick start — local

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
```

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
