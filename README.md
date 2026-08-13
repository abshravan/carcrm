# Car Body Workshop Management System

A management system for a car body workshop: customers check in at a
self-service kiosk, reception accepts the job, an advisor assigns a technician,
and the customer follows progress through to delivery.

**Status: Milestone 0 — project setup.** The application runs end to end (UI →
API → PostgreSQL) but has no domain features yet. Authentication arrives in
Milestone 1.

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
| Tests | pytest |
| Containers | Docker Compose |

---

## Quick start — Docker

```bash
cp .env.example .env
make up            # docker compose up --build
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

---

## Project layout

```
backend/
  api/            Dependency injection + router aggregation
  core/           Config, logging, exceptions, error handlers
  database/       Declarative base, session lifecycle, Alembic migrations
  models/         SQLAlchemy models          (empty until Milestone 1)
  repositories/   Data access, repository pattern
  schemas/        Pydantic request/response models
  services/       Business logic — no framework imports
  routers/        HTTP endpoints
  tests/          pytest suite
frontend/         NiceGUI app (own process, talks to the API over HTTP)
docker/           Dockerfiles
docs/             Architecture, database and API documentation
```

Request flow: `router → service → repository → database`. Each layer depends
only on the one beneath it, and nothing beneath `routers/` imports FastAPI.

---

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/health/live` | Liveness — process is up, checks nothing else |
| GET | `/api/v1/health/ready` | Readiness — every dependency reachable (503 if not) |
| GET | `/docs` | Swagger UI |
| GET | `/openapi.json` | OpenAPI schema |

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
No secret has a working default, and `.env` is gitignored.

---

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — layers, request flow, decisions
- [`docs/database.md`](docs/database.md) — schema, conventions, ERD
- [`docs/api.md`](docs/api.md) — conventions, error format, pagination
- [`docs/milestones.md`](docs/milestones.md) — delivery plan and status
