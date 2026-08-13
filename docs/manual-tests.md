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
| 23 | `make typecheck` | `Success: no issues found in 56 source files` | ✅ |
| 24 | `make test` | Unit tests pass, integration skipped | ✅ |
| 25 | `pytest` with `CARCRM_TEST_DATABASE_URL` set | 128 passed, 90% coverage | ✅ |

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

---

# Milestone 1 — Authentication

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 26 | `alembic upgrade head` | `0001_baseline -> 0002_auth` | ✅ |
| 27 | `downgrade base` then `upgrade head` | Both succeed — catches the leftover enum type | ✅ |
| 28 | `alembic revision --autogenerate` | Detects no changes; models match the schema | ✅ |
| 29 | Start API with no `CARCRM_JWT_SECRET_KEY` | Refuses to start, names the missing field | ✅ |
| 30 | Set a secret shorter than 32 chars | Refuses to start, says "at least 32 characters" | ✅ |

## CLI

| # | Step | Expected | Observed |
|---|---|---|---|
| 31 | `create-user --role owner` | Prints the new user's id | ✅ |
| 32 | `create-user` with a duplicate email | Fails with a clear message, exit code 1 | ✅ |
| 33 | `list-users` | Lists accounts with role and active state | ✅ |
| 34 | `create-user` without `--password` | Prompts twice, without echoing | ✅ |

## API

| # | Step | Expected | Observed |
|---|---|---|---|
| 35 | `POST /auth/login` with valid credentials | `200`, token pair + user, `expires_in` ≈ 1799 | ✅ |
| 36 | `POST /auth/login` with a wrong password | `401 authentication_failed` | ✅ |
| 37 | `GET /auth/me` with the access token | `200`, correct user, no password hash | ✅ |
| 38 | `GET /auth/me` with no header | `401` in the standard envelope | ✅ |
| 39 | Owner `GET /auth/users` | `200`, paginated, both accounts | ✅ |
| 40 | Technician `GET /auth/users` | `403 permission_denied`, lists `required_roles` | ✅ |
| 41 | `POST /auth/refresh` | New pair, differing from the old | ✅ |
| 42 | Replay the spent refresh token | `401` "already been used or revoked" | ✅ |
| 43 | Owner deactivates a technician | `200`, `is_active: false` | ✅ |
| 44 | Deactivated user tries to log in | `403 account_inactive` | ✅ |
| 45 | Owner reactivates, user logs in | `200` | ✅ |
| 46 | Deactivate an unknown user id | `404 not_found` | ✅ |

## Storage safety

| # | Step | Expected | Observed |
|---|---|---|---|
| 47 | `SELECT hashed_password FROM users` | `$argon2id$v=19$m=65536,t=3,p=4…` only | ✅ |
| 48 | `SELECT jti FROM refresh_tokens` | UUIDs only — no raw tokens stored | ✅ |
| 49 | Revocation state after logout | Revoked rows present alongside live ones | ✅ |

## UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 50 | Signed-out landing page | Shows "Staff area" and a Sign in button | ✅ |
| 51 | Press Sign in | Navigates to `/login` | ✅ |
| 52 | Submit a wrong password | Shows "Incorrect email or password"; field cleared | ✅ |
| 53 | Submit correct credentials | Redirects home, shows name and OWNER badge | ✅ |
| 54 | Reload the page | Still signed in | ✅ |
| 55 | Visit `/login` while signed in | Redirects home | ✅ |
| 56 | Press Sign out | Returns to `/login`, session cleared | ✅ |
| 57 | Inspect `localStorage` / `sessionStorage` | No token — only NiceGUI's tab keys | ✅ |
| 58 | Browser console | No JavaScript errors throughout | ✅ |

## Milestone 1 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Wrong password vs unknown email are indistinguishable | `test_unknown_email_gives_the_same_message_as_a_wrong_password` |
| Refresh token replayed as a bearer token | `test_refresh_token_is_not_accepted_as_a_bearer` |
| Token signed with a different key | `test_token_signed_with_another_key_is_rejected` |
| Tampered token payload | `test_tampered_token_is_rejected` |
| Expired access token | `test_expired_token_is_rejected` |
| Replay revokes every session | `test_replaying_a_spent_token_revokes_every_session` |
| Role change applies before the token expires | `test_role_change_takes_effect_immediately` |
| Deactivation applies before the token expires | `test_deactivation_takes_effect_before_the_token_expires` |
| Token for a deleted user | `test_token_for_a_deleted_user_is_rejected` |
| Corrupted password hash in the database | `test_malformed_hash_is_rejected_not_raised` |
| Duplicate email differing only in case | `test_duplicate_email_differing_only_in_case_is_rejected` |
| Password hash never leaves the API | `test_login_never_returns_the_password_hash` |
| JWT secret absent or too short | `TestJwtSecret` |
| Secret not exposed by `repr()` | `test_secret_is_not_exposed_by_repr` |
| Logout is idempotent | `test_logout_is_idempotent` |
| Expired refresh tokens are purged | `test_expired_tokens_are_purged` |

## Not verified in this environment

`docker compose up` was not executed — no Docker daemon was available in the
development container. The stack was instead verified with PostgreSQL 16
running natively, the API under uvicorn, and the UI under NiceGUI, all on the
host. The Dockerfiles and compose file are therefore **unverified** and should
be exercised before Milestone 15.
