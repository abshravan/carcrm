# Architecture

## Layers

```mermaid
graph TD
    subgraph Client
        KIOSK[Kiosk / staff browser]
    end

    subgraph "Frontend process — NiceGUI :8080"
        PAGES[pages/]
        COMPONENTS[components/]
        APICLIENT[api_client.py]
    end

    subgraph "Backend process — FastAPI :8000"
        ROUTERS[routers/ — HTTP only]
        SERVICES[services/ — business rules]
        REPOS[repositories/ — data access]
        MODELS[models/ — ORM mapping]
    end

    DB[(PostgreSQL 16)]

    KIOSK --> PAGES
    PAGES --> COMPONENTS
    PAGES --> APICLIENT
    APICLIENT -->|HTTP/JSON| ROUTERS
    ROUTERS --> SERVICES
    SERVICES --> REPOS
    REPOS --> MODELS
    MODELS --> DB
```

Dependencies point in one direction only. A layer may import the one beneath
it and never the one above.

| Layer | Owns | Must not |
|---|---|---|
| `routers/` | Status codes, path/query parsing, response models | Contain business rules |
| `services/` | Business rules, orchestration, domain errors | Import FastAPI or SQLAlchemy |
| `repositories/` | Queries, persistence | Make business decisions |
| `models/` | Table definitions, relationships | Contain behaviour |

The rule that pays for itself is `services/` importing no framework. It means
business logic is tested by calling a function, and that the same rules can be
reused by a WebSocket handler (Milestone 9) or a Celery task (Milestone 11)
without duplication.

## Request lifecycle

1. FastAPI matches the route and resolves dependencies from `api/deps.py`.
2. `get_session` opens one session for the request — one request, one transaction.
3. The router calls a service, which uses repositories for data access.
4. On return, the session commits. On any exception it rolls back and the
   error handlers convert the exception into the standard error body.

## Decisions

### Two processes, not one

NiceGUI can be mounted inside FastAPI. It is kept separate so the UI can be
restarted or replaced without downtime on the API, and so that the API surface
stays the same one a future mobile client would use. The cost is an extra
process and an HTTP hop — acceptable for a single-workshop deployment.

### Async all the way down

Milestones 9 and 10 push live status updates over WebSockets. Mixing sync
database calls into an async event loop blocks it, so the async driver
(`asyncpg`) is chosen now rather than migrated to later.

### App factory over module-level globals

`create_app(settings)` takes its configuration as an argument, and services
resolve settings from `app.state`. A test constructs an app with test settings
and every layer beneath it sees them, without patching globals.

### Repository pattern with a generic base

`BaseRepository` carries `get`, `list`, `add`, `delete` — the operations every
resource needs. Resource-specific queries go in subclasses. The base exists to
avoid four near-identical implementations, not to hide SQLAlchemy: repositories
may use the full query API where a query is genuinely specific.

### Error translation in one place

Services raise domain exceptions (`NotFoundError`, `ConflictError`) that carry
no HTTP knowledge. `core/error_handlers.py` maps them to responses. This is
what allows the service layer to stay framework-free while still producing
correct status codes.

### UUID primary keys

Job tracking URLs are handed to customers (Milestone 10). Sequential integers
in a public URL leak volume and invite enumeration. UUIDs also let the kiosk
generate IDs client-side if offline support is needed later.

### Authorisation on the route, not in the handler

Role checks are dependencies (`OwnerOnly`, `ReceptionOrAbove`) attached to the
route signature. A handler that forgot its check is visibly unguarded during
review; a handler that checks internally looks identical to one that does not.

### The app factory takes settings, and there is no module-level `app`

`create_app(settings)` builds everything from its argument, and services resolve
settings from `app.state`. Milestone 1 added a required secret with no default,
which made a module-level `app = create_app()` un-importable without a full
environment — including in tests. The API is therefore served with uvicorn's
factory mode. Configuration errors now surface at startup, not at import.

### State machines live in the model, as data

`ALLOWED_TRANSITIONS` in `models/job.py` maps each status to what it may become,
and one service guard reads it. The lifecycle grows a step in each of Milestones
7 to 9, and a table stays reviewable while the chain of conditionals it replaces
would not — every milestone that grew it would add another way to get the
lifecycle wrong.

It is not a database constraint. A `CHECK` cannot see the row's previous value,
so the schema can enforce the vocabulary but not the path through it. Enforcing
the path in one place in the service, over a table anyone can read, is the
honest split.

### Frontend guards are presentation, not security

`require_role` keeps a member of staff off a screen written for someone else's
job. It is not an access control: the browser is not trusted, and every rule it
mirrors is enforced independently by the API, which is the authority. What it
buys is that nobody is shown a page that reads as though it were theirs.

The API is deliberately more permissive in one place — any signed-in user may
read `GET /jobs/summary`, because counts are not sensitive and Milestones 7 and
12 want them — so this is a case where the UI restricts what the API does not.
That is the right way round; the reverse would be a hole.

## Deferred deliberately

Not built yet, and why: Celery (Milestone 11 — nothing to queue), object storage
(Milestone 14 — local disk suffices), caching (no measured hot path), password
reset (Milestone 11 — no mail transport), login rate limiting (before Milestone
15 — see the known gaps in `milestones.md`).
