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
