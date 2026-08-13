# Milestone plan

Each milestone ends with a working, deployable application. Nothing is built
before the milestone that needs it.

| # | Milestone | Status |
|---|---|---|
| 0 | Project setup | ✅ Complete |
| 1 | Authentication | ✅ Complete |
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
