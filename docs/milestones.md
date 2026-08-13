# Milestone plan

Each milestone ends with a working, deployable application. Nothing is built
before the milestone that needs it.

| # | Milestone | Status |
|---|---|---|
| 0 | Project setup | ✅ Complete |
| 1 | Authentication | ⬜ Not started |
| 2 | Customer management | ⬜ Not started |
| 3 | Vehicle management | ⬜ Not started |
| 4 | Customer kiosk | ⬜ Not started |
| 5 | Job creation | ⬜ Not started |
| 6 | Reception dashboard | ⬜ Not started |
| 7 | Workshop dashboard | ⬜ Not started |
| 8 | Technician portal | ⬜ Not started |
| 9 | Status updates | ⬜ Not started |
| 10 | Customer tracking portal | ⬜ Not started |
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
