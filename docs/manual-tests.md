# Manual test checklist

Run after a fresh clone. Every step below was executed and passed during
Milestone 0 development; the result column records what was observed.

## Setup

```bash
cp .env.example .env
make install
docker compose up -d db
make migrate
```

| # | Step | Expected | Observed |
|---|---|---|---|
| 1 | `make install` | Installs without error | ✅ |
| 2 | `make migrate` | `Running upgrade -> 0001_baseline` | ✅ |
| 3 | `alembic current` | `0001_baseline (head)` | ✅ |
| 4 | `psql -c "SELECT extname FROM pg_extension"` | includes `pgcrypto` | ✅ |
| 5 | `alembic downgrade base` then `alembic upgrade head` | Both succeed | ✅ |

## API

Start with `make api`.

| # | Step | Expected | Observed |
|---|---|---|---|
| 6 | `GET /api/v1/health/live` | `200`, `status: ok`, correct version | ✅ |
| 7 | `GET /api/v1/health/ready` | `200`, database check `ok`, latency reported | ✅ |
| 8 | Open `/docs` | Swagger UI lists both health endpoints | ✅ |
| 9 | `GET /openapi.json` | Valid schema, title matches `CARCRM_APP_NAME` | ✅ |
| 10 | `GET /api/v1/nope` | `404` with `{code, message, details}` | ✅ |

## Failure handling

| # | Step | Expected | Observed |
|---|---|---|---|
| 11 | Stop PostgreSQL, `GET /health/ready` | `503`, check `error`, reason reported | ✅ |
| 12 | With PostgreSQL still stopped, `GET /health/live` | `200` — liveness ignores dependencies | ✅ |
| 13 | Restart PostgreSQL, `GET /health/ready` | Back to `200` without restarting the API | ✅ |
| 14 | Set `CARCRM_DATABASE_URL` to a sync driver | Startup fails with a clear message naming `asyncpg` | ✅ |

## UI

Start with `make ui`, open <http://localhost:8080>.

| # | Step | Expected | Observed |
|---|---|---|---|
| 15 | Load `/` | Header, System status card, role grid | ✅ |
| 16 | Status card | "API online — … v0.1.0 (local)" in green | ✅ |
| 17 | Press **Re-check** | Status refreshes without a page reload | ✅ |
| 18 | Stop the API, press **Re-check** | Red "API unavailable" — no crash, no traceback | ✅ |
| 19 | Buttons | ≥64px tall, readable at arm's length | ✅ |
| 20 | Role tiles | Disabled, each labelled with its milestone | ✅ |
| 21 | Narrow to 768px | Layout reflows, nothing clipped | ✅ |

## Quality gates

| # | Step | Expected | Observed |
|---|---|---|---|
| 22 | `make lint` | `All checks passed!` | ✅ |
| 23 | `make typecheck` | `Success: no issues found in 41 source files` | ✅ |
| 24 | `make test` | 35 passed, 4 skipped (integration) | ✅ |
| 25 | `pytest` with `CARCRM_TEST_DATABASE_URL` set | 39 passed, 97% coverage | ✅ |

## Edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Sync database driver configured | `test_sync_database_driver_is_rejected` |
| Invalid log level / environment | `test_unknown_log_level_is_rejected`, `test_unknown_environment_is_rejected` |
| Database unreachable during readiness | `test_readiness_returns_503_when_database_is_down` |
| Liveness must not touch the database | `test_liveness_does_not_touch_the_database` |
| Internal error must not leak details | `test_unexpected_error_is_not_leaked_to_the_client` |
| Malformed request body | `test_request_validation_error_lists_offending_fields` |
| Pagination past the end of a table | `test_offset_beyond_the_end_returns_an_empty_page` |
| Empty table | `test_list_on_empty_table_returns_no_rows` |
| Missing record | `test_get_returns_none_for_a_missing_record` |
| Transaction rollback on handler failure | `test_session_rolls_back_when_the_request_raises` |
| Double dispose on shutdown | `test_dispose_closes_the_pool` |
| Multi-line log records breaking shippers | `test_json_output_is_a_single_line` |

## Not verified in this environment

`docker compose up` was not executed — no Docker daemon was available in the
development container. The stack was instead verified with PostgreSQL 16
running natively, the API under uvicorn, and the UI under NiceGUI, all on the
host. The Dockerfiles and compose file are therefore **unverified** and should
be exercised before Milestone 15.
