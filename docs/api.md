# API

Base URL: `/api/v1`. Interactive documentation is generated from the code at
`/docs`, with the raw schema at `/openapi.json`.

## Endpoints — Milestone 0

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
