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
| 23 | `make typecheck` | `Success: no issues found in 66 source files` | ✅ |
| 24 | `make test` | Unit tests pass, integration skipped | ✅ |
| 25 | `pytest` with `CARCRM_TEST_DATABASE_URL` set | 214 passed, 94% coverage | ✅ |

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

---

# Milestone 2 — Customer management

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 59 | `alembic upgrade head` | Applies `0003_customers` | ✅ |
| 60 | `alembic heads` | Exactly one head | ✅ |
| 61 | `upgrade` → `downgrade base` → `upgrade` | 3 / 3 / 3 revisions each way | ✅ |
| 62 | `alembic revision --autogenerate` | Detects no drift | ✅ |

## Phone identity — the point of this milestone

| # | Step | Expected | Observed |
|---|---|---|---|
| 63 | Register with `07712 345678` | Stored `+447712345678`, shown `07712 345678` | ✅ |
| 64 | Register the same number as `+44 7712 345678` | `409`, naming the existing customer and its id | ✅ |
| 65 | `GET /customers/by-phone?phone=+447712345678` | Finds the record registered in local format | ✅ |
| 66 | Look up an unregistered number | `404` | ✅ |
| 67 | Look up `nonsense` | `422` naming the offending value | ✅ |
| 68 | `/by-phone` is not parsed as an id | Not a UUID validation error | ✅ |

## Access control

| # | Step | Expected | Observed |
|---|---|---|---|
| 69 | Technician `GET /customers/{id}` | `200` — read is deliberately wider | ✅ |
| 70 | Technician `PATCH /customers/{id}` | `403` listing the required roles | ✅ |
| 71 | Unauthenticated `POST /customers` | `401` | ✅ |

## Search, edit, archive

| # | Step | Expected | Observed |
|---|---|---|---|
| 72 | `?search=sharma` | Matches on surname | ✅ |
| 73 | `?search=345678` | Matches a phone fragment | ✅ |
| 74 | `?limit=2&offset=0` | Correct page and `meta` | ✅ |
| 75 | `PATCH` one field | Other fields untouched; **no 500** | ✅ |
| 76 | `POST` with a blank name | `422` in the standard envelope, **not 500** | ✅ |
| 77 | Archive | `is_active: false`, drops out of the default list | ✅ |
| 78 | `?include_archived=true` | Archived record reappears | ✅ |
| 79 | Re-register an archived number | `409` — archiving is not a duplicate route | ✅ |
| 80 | Restore | `is_active: true` | ✅ |

## UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 81 | Reception opens Customers | List with counts and display-format numbers | ✅ |
| 82 | Type `sharma` in search | List filters live | ✅ |
| 83 | Search a phone fragment | Matches | ✅ |
| 84 | Search something absent | "No customer matches …" | ✅ |
| 85 | Register via the dialog | Appears in the list | ✅ |
| 86 | Register a duplicate number | In-dialog error naming the existing customer | ✅ |
| 87 | Enter an invalid number | In-dialog "valid phone number" message | ✅ |
| 88 | Technician opens Customers | Sees the list, **no New customer button** | ✅ |
| 89 | Browser console | No JavaScript errors in either role | ✅ |
| 90 | Display formats in the list | All local numbers render nationally | ✅ (after fix) |

## Milestone 2 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Nine input formats collapse to one number | `test_every_common_format_collapses_to_one_value` |
| Region changes how local digits are read | `test_region_decides_how_a_local_number_is_read` |
| Shared +44 territories still read nationally | `test_a_shared_country_code_still_reads_as_national` |
| Unparseable numbers rejected | `test_unparseable_input_is_rejected` |
| Malformed stored number does not break display | `test_malformed_stored_value_is_returned_unchanged` |
| Duplicate in a different format | `test_the_same_person_in_a_different_format_is_a_conflict` |
| Conflict names the existing record | `test_conflict_names_the_existing_customer` |
| Household shares an email | `test_two_customers_may_share_an_email` |
| Unknown number is not an error | `test_unknown_number_returns_none_rather_than_raising` |
| Edit keeping the same number | `test_keeping_the_same_number_is_not_a_conflict` |
| Explicit null clears a field | `test_explicit_null_clears_a_field` |
| Archived number still blocks re-registration | `test_an_archived_number_still_blocks_re_registration` |
| `updated_at` refresh after UPDATE (500 regression) | `test_save_reloads_server_generated_columns` |
| Custom validator error is 422 not 500 | `test_custom_validator_error_is_422_not_500` |
| Error body is JSON-serialisable | `test_validation_details_are_json_serialisable` |

## Not verified in this environment

`docker compose up` was not executed — no Docker daemon was available in the
development container. The stack was instead verified with PostgreSQL 16
running natively, the API under uvicorn, and the UI under NiceGUI, all on the
host. The Dockerfiles and compose file are therefore **unverified** and should
be exercised before Milestone 15.
