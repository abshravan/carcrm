# Manual test checklist

Run after a fresh clone. Every step below was executed and passed during
development; the result column records what was observed.

## Setup

```bash
./scripts/setup.sh          # add --reset to start from an empty database
./scripts/run.sh
```

`setup.sh` ends by printing the five staff accounts, the shared password, a
kiosk token and a customer tracking link — the four things every checklist below
needs. It seeds a workshop mid-week: one job at each stage, so no screen in this
document is empty when you first reach it.

The manual steps are written against that data. Where one says "a job awaiting
reception", `J-00005` and `J-00006` are already there; "a job on a bench" is
`J-00002` and `J-00003`; "ready to collect" is `J-00001`; `J-00003` is the
overdue one.

| # | Step | Expected | Observed |
|---|---|---|---|
| S1 | `./scripts/setup.sh` on a fresh clone | Creates `.venv`, `.env` and the schema, ends with "Ready" | ✅ |
| S2 | Run it a second time | Says `.env` already exists and leaves it alone; nothing breaks | ✅ |
| S3 | The two secrets in `.env` | Freshly generated, 48 bytes, not the placeholder from `.env.example` | ✅ |
| S4 | `./scripts/setup.sh --reset` | Warns it is dropping every table, then rebuilds and reseeds | ✅ |
| S5 | `./scripts/setup.sh --no-demo` | Skips seeding and prints the `create-user` command instead | ✅ |
| S6 | Sign in as each of the five printed accounts | All five work, each landing on its own role's screens | ✅ |
| S7 | Open `/kiosk` without exporting anything | Already enrolled — setup wrote the token to `.env` | ✅ |
| S8 | Type `07712000101` at the kiosk | "Hello, Priya" with AB12 CDE offered | ✅ |
| S9 | Open the printed tracking link in a signed-out browser | The customer's page for `J-00001`, no sign-in | ✅ |
| S10 | `./scripts/run.sh` with something already on port 8000 | Refuses with "Port 8000 is already in use", exit 1 | ✅ |
| S11 | Ctrl-C `./scripts/run.sh` | Both processes stop; ports free for the next run | ✅ |
| S12 | `CARCRM_ENVIRONMENT=production python -m backend.cli seed-demo` | Refuses: "Refusing to seed demo data" | ✅ |

### The kiosk terminal drifting out of enrolment

Reported from real use: typing a phone number at the kiosk answered "This
terminal is not authorised". The token in `.env` no longer matched any terminal
on the server — the database had been rebuilt since it was issued.

| # | Step | Expected | Observed |
|---|---|---|---|
| K1 | Put a token in `.env` that matches no terminal, open `/kiosk` | Keypad renders — the terminal *looks* configured | ✅ |
| K2 | Type a number and press Continue | Whole-screen staff panel, not red text under the keypad | ✅ |
| K3 | The panel | Names the fix (`./scripts/setup.sh`) and says to restart after | ✅ |
| K4 | `python -m backend.cli kiosk-status` | Exit 1, "matches no terminal on this server" | ✅ |
| K5 | Run `./scripts/setup.sh` again | Re-enrols and updates `.env` automatically | ✅ |
| K6 | Restart, type `07712000101` | "Hello, Priya" — working again | ✅ |
| K7 | Run setup twice more | "Enrolled, and its token is valid"; no churn | ✅ |
| K8 | Revoke the terminal `.env` points at | Panel heading becomes "This terminal has been revoked" | ✅ |
| K9 | `kiosk-status` with nothing exported | Reads `.env` rather than reporting "not enrolled" | ✅ |
| K10 | The same, under `setup.ps1` | Detects and re-enrols identically; `.env` stays BOM-free | ✅ |

### On Windows

```bat
scripts\setup.cmd
scripts\run.cmd
```

`scripts\setup.ps1` and `scripts\run.ps1` are the same steps in PowerShell;
the `.cmd` wrappers exist so the execution policy does not stop you before you
have started. Everything from S1 to S12 applies, with `-Reset`, `-NoDemo`,
`-What Api` and `-Reload` in place of the long flags.

| # | Step | Expected | Observed |
|---|---|---|---|
| W1 | Both scripts under `[Parser]::ParseFile` | No syntax errors | ✅ |
| W2 | `setup.ps1` on an existing install | Same output as the shell script, exit 0 | ✅ |
| W3 | `setup.ps1 -Reset` with no `.env` | Generates both secrets, drops, migrates, seeds | ✅ |
| W4 | The `.env` it writes | UTF-8 **with no BOM**; `Settings()` loads it | ✅ |
| W5 | `CARCRM_CORS_ORIGINS` after that write | Parses as `['http://localhost:8080']`, quotes intact | ✅ |
| W6 | The kiosk token | Written into `.env` by the seeding step | ✅ |
| W7 | `run.ps1` | API and UI both answer 200, kiosk 200 | ✅ |
| W8 | `run.ps1` with port 8000 taken | "Port 8000 is already in use", exit 1 | ✅ |
| W9 | `run.ps1` with port 8080 taken | Same, **and the API it just started is killed** | ✅ |
| W10 | Ctrl-C | "Stopped."; both ports free afterwards | ✅ |
| W11 | Stop PostgreSQL, run `setup.ps1` | Names the service to start rather than failing obscurely | ✅ |

**W1–W11 were executed on PowerShell 7.4.6 running on Linux, not on Windows.**
No Windows machine has been available to this project. The logic, the
`$LASTEXITCODE` checks, the BOM-free `.env` write, the port guard and the
teardown are therefore genuinely exercised; the parts that only exist on
Windows are not. Specifically **unverified**: the `.cmd` wrappers, the `py`
launcher and Microsoft Store stub detection, `taskkill /T`, the
`C:\Program Files\PostgreSQL\*\bin` lookup, Docker Desktop, and Windows
PowerShell 5.1 itself (the scripts avoid 7-only syntax, but that has been
checked by reading, not by running).

Alternatively, by hand:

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
| 23 | `make typecheck` | `Success: no issues found in 95 source files` | ✅ |
| 24 | `make test` | Unit tests pass, integration skipped | ✅ |
| 25 | `pytest` with `CARCRM_TEST_DATABASE_URL` set | 432 passed, 94% coverage | ✅ |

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

---

# Milestone 3 — Vehicle management

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 91 | `alembic heads` | Exactly one head (`0004_vehicles`) | ✅ |
| 92 | `upgrade` → `downgrade base` → `upgrade` | 4 / 4 / 4 revisions each way | ✅ |
| 93 | `alembic revision --autogenerate` | Detects no drift | ✅ |

## Plate identity

| # | Step | Expected | Observed |
|---|---|---|---|
| 94 | Register `ab12 cde` | Stored `AB12CDE`, shown `AB12 CDE` | ✅ |
| 95 | Register `AB12-CDE` | `409` naming the keeper and their car | ✅ |
| 96 | `by-registration?registration=ab12 cde` | Finds the vehicle | ✅ |
| 97 | Unknown plate | `404` | ✅ |
| 98 | `!!!` as a plate | `422` naming the offending value | ✅ |
| 99 | Indian plate `MH12AB1234` under `GB` | Accepted; shown unchanged, not mis-split | ✅ |

## Ownership

| # | Step | Expected | Observed |
|---|---|---|---|
| 100 | Register against an archived customer | `409` "restore them first" | ✅ |
| 101 | `PATCH customer_id` to transfer | Owner changes, plate and history kept | ✅ |
| 102 | Technician `GET /vehicles/{id}` | `200` | ✅ |
| 103 | Technician `PATCH /vehicles/{id}` | `403` | ✅ |

## Database-level guards

| # | Step | Expected | Observed |
|---|---|---|---|
| 104 | Direct SQL insert with `year = 1700` | Rejected by `ck_vehicles_year_plausible` | ✅ |
| 105 | Direct SQL insert with `year = 2020` | Accepted | ✅ |
| 106 | `DELETE FROM customers` with vehicles attached | Foreign key violation, nothing deleted | ✅ |
| 107 | Duplicate VIN | `409` | ✅ |
| 108 | Two vehicles with no VIN | Both allowed — NULLs do not collide | ✅ |

## Search and archive

| # | Step | Expected | Observed |
|---|---|---|---|
| 109 | `?search=smith` | Matches on the owner's name | ✅ |
| 110 | `?search=xy34 z` | Matches a spaced plate fragment | ✅ |
| 111 | `?search=volks` | Matches on make | ✅ |
| 112 | `?customer_id=…` | Filters to one owner | ✅ |
| 113 | Archive → default list → `include_archived` | Hidden, then visible | ✅ |
| 114 | Re-register an archived plate | `409` | ✅ |

## UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 115 | Reception opens Vehicles | Plates styled, owner on each row | ✅ |
| 116 | Search by owner name | Filters live | ✅ |
| 117 | Search by spaced plate fragment | Matches | ✅ |
| 118 | Search something absent | "No vehicle matches …" | ✅ |
| 119 | Register with the owner picker | Saved against the customer **tapped** | ✅ (after fix) |
| 120 | Register a duplicate plate | In-dialog error naming the keeper | ✅ |
| 121 | Save with no owner chosen | "Choose the owner" caught locally | ✅ |
| 122 | Technician opens Vehicles | List visible, **no New vehicle button** | ✅ |
| 123 | Browser console | No JavaScript errors in either role | ✅ |

## Milestone 3 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Eight spacings collapse to one plate | `test_every_spacing_collapses_to_one_plate` |
| Foreign plate shapes accepted | `test_foreign_plates_are_accepted` |
| Unrecognised shape displayed unchanged | `test_unrecognised_shape_is_returned_unchanged` |
| Blank VIN becomes NULL, not empty string | `test_blank_becomes_none` |
| VIN failing the ISO check digit still accepted | `test_a_vin_failing_the_iso_check_digit_is_still_accepted` |
| Duplicate plate names the current keeper | `test_conflict_names_the_current_keeper` |
| Archived customer cannot gain a vehicle | `test_archived_customer_cannot_gain_a_vehicle` |
| Transfer to another customer | `test_transfer_to_another_customer` |
| Transfer to an archived customer rejected | `test_transfer_to_an_archived_customer_is_rejected` |
| Owner eager-loaded on every list row | `test_owners_are_loaded_for_every_row` |
| Owner loaded on the created vehicle | `test_the_owner_is_loaded_on_the_returned_vehicle` |
| Two vehicles may both have no VIN | `test_two_vehicles_may_both_have_no_vin` |
| Archived plate still blocks re-registration | `test_an_archived_plate_still_blocks_re_registration` |

---

# Milestone 4 — Customer kiosk

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 124 | `alembic heads` | One head (`0005_kiosk_devices`) | ✅ |
| 125 | `upgrade` → `downgrade base` → `upgrade` | 5 / 5 / 5 revisions | ✅ |
| 126 | `alembic revision --autogenerate` | No drift | ✅ |
| 127 | `backend.cli enrol-kiosk` | Prints the token once, with setup instructions | ✅ |

## Device authentication

| # | Step | Expected | Observed |
|---|---|---|---|
| 128 | `GET /kiosk/me` with a valid token | `200`, names the terminal | ✅ |
| 129 | No token | `401 device_not_authorised` | ✅ |
| 130 | Made-up token | `401` | ✅ |
| 131 | Staff bearer token on `/kiosk/me` | `401` — credentials are not interchangeable | ✅ |
| 132 | Owner revokes the terminal | Next request `401` "has been revoked" | ✅ |
| 133 | Owner restores it | Works again | ✅ |
| 134 | `GET /kiosk/devices` | No token string anywhere in the response | ✅ |

## Isolation — a kiosk token must not reach staff data

| # | Endpoint with `X-Kiosk-Token` | Expected | Observed |
|---|---|---|---|
| 135 | `/customers` | `401` | ✅ |
| 136 | `/vehicles` | `401` | ✅ |
| 137 | `/auth/me` | `401` | ✅ |
| 138 | `/auth/users` | `401` | ✅ |
| 139 | `POST /kiosk/devices` with a kiosk token | `401` — no self-escalation | ✅ |

## The walk-up flow

| # | Step | Expected | Observed |
|---|---|---|---|
| 140 | Lookup a known number as `+44 7712 345678` | `known: true`, greets "Priya" | ✅ |
| 141 | Same lookup — surname, email, notes | **None disclosed** | ✅ |
| 142 | Lookup an unknown number | `known: false`, not an error | ✅ |
| 143 | Lookup an archived customer | Reads as unknown | ✅ |
| 144 | Malformed number | `422` | ✅ |
| 145 | Self-register, then look up again | Recognised, greeted by first name | ✅ |
| 146 | Self-register an existing number | `409`, same rule as reception | ✅ |
| 147 | Add a vehicle typed `cd56 efg` | Stored `CD56EFG` | ✅ |
| 148 | 14 rapid lookups | `429` once the allowance is spent | ✅ |
| 149 | The `429` body | `rate_limited` with `retry_after_seconds` | ✅ |

## Kiosk UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 150 | Open `/kiosk` on a portrait tablet | Numeric keypad, one question, no staff chrome | ✅ |
| 151 | Tap a known number → Continue | "Hello, Priya" with her two vehicles | ✅ |
| 152 | Same screen | Surname not shown | ✅ |
| 153 | Tap a vehicle | Confirmation naming that vehicle | ✅ |
| 154 | Press Finish | Back to the first question | ✅ |
| 155 | After Finish | Previous customer's name gone from the page | ✅ |
| 156 | Tap an unknown number | Asks for a name | ✅ |
| 157 | Enter a name → Continue | Registered, moves to the vehicle step | ✅ |
| 158 | Add `ef78 ghi` | Confirmation shows `EF78 GHI` | ✅ |
| 159 | Add a plate another customer holds | In-dialog "already registered" | ✅ |
| 160 | Invalid phone number at the keypad | Stays on the screen with a message | ✅ |
| 161 | Browser console | No JavaScript errors throughout | ✅ |
| 162 | `/kiosk` with no `CARCRM_UI_KIOSK_TOKEN` | Explains setup rather than failing | ✅ |

## Milestone 4 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Token never returned after enrolment | `test_the_token_is_never_returned_again` |
| Reception cannot enrol a terminal | `test_reception_cannot_enrol` |
| A kiosk token cannot enrol another terminal | `test_a_kiosk_token_cannot_enrol_another_terminal` |
| Staff token is not a kiosk token | `test_a_staff_bearer_token_is_not_a_kiosk_token` |
| Revoked terminal rejected | `test_a_revoked_terminal_is_rejected` |
| Lookup discloses no more than a first name | `test_the_lookup_discloses_no_more_than_a_first_name` |
| Archived customer reads as unknown | `test_an_archived_customer_reads_as_unknown` |
| Unknown number is not an error | `test_an_unknown_number_is_a_normal_answer` |
| Kiosk token rejected on every staff endpoint | `TestKioskCannotReachStaffData` |
| Vehicle list exposes only three fields | `test_the_vehicle_list_discloses_only_what_is_needed` |
| Kiosk duplicate rules match reception's | `test_an_existing_number_is_a_conflict`, `test_a_duplicate_plate_is_rejected` |
| Sliding window does not double at a boundary | `test_the_window_slides_rather_than_resetting` |
| One busy terminal does not lock out another | `test_keys_are_counted_independently` |
| Partial token match does not verify | `test_a_token_sharing_a_prefix_does_not_verify` |

---

# Milestone 5 — Job creation

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 163 | `alembic heads` | One head (`0006_jobs`) | ✅ |
| 164 | `upgrade` → `downgrade base` → `upgrade` | 6 / 6 / 6 revisions | ✅ |
| 165 | `alembic revision --autogenerate` | No drift | ✅ |
| 166 | `SELECT last_value FROM job_reference_seq` | Sequence exists and advances | ✅ |

## Booking in

| # | Step | Expected | Observed |
|---|---|---|---|
| 167 | `POST /jobs` as reception | `201`, `J-00001`, "Awaiting reception" | ✅ |
| 168 | Response author | Names the receptionist who booked it | ✅ |
| 169 | A second job | Gets a different reference (`J-00002`) | ✅ |
| 170 | Same vehicle again while open | `409` naming the existing job | ✅ |
| 171 | Vehicle owned by another customer | `409` "belongs to Priya Sharma, not John Smith" | ✅ |
| 172 | `other` with no description | `422` | ✅ |
| 173 | Unknown visit reason | `422` | ✅ |
| 174 | Technician tries to book in | `403` | ✅ |

## Finding and filtering

| # | Step | Expected | Observed |
|---|---|---|---|
| 175 | `GET /jobs/by-reference/j-00001` | Found, case-insensitive | ✅ |
| 176 | `?search=cd56` | Matches on plate | ✅ |
| 177 | `?search=sharma` | Matches on customer name | ✅ |
| 178 | `?status=cancelled` | Filters correctly | ✅ |
| 179 | `?status=requested&status=accepted` | Repeatable filter works | ✅ |
| 180 | List ordering | Newest first | ✅ |

## Cancelling

| # | Step | Expected | Observed |
|---|---|---|---|
| 181 | Cancel with a reason | Status "Cancelled", reason recorded | ✅ |
| 182 | Cancel again | `409` | ✅ |
| 183 | Re-book the same vehicle after cancelling | Succeeds — cars come back | ✅ |

## Kiosk

| # | Step | Expected | Observed |
|---|---|---|---|
| 184 | `GET /kiosk/visit-reasons` | The same six reasons as staff see | ✅ |
| 185 | Register → add vehicle → book in, all at the terminal | `J-00003`, source `kiosk`, no author | ✅ |
| 186 | Customer on a kiosk job | Derived from the vehicle, not the request | ✅ |
| 187 | Kiosk token on `GET /jobs` | `401` | ✅ |
| 188 | Staff list | Shows the kiosk job alongside reception's | ✅ |

## Staff UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 189 | Open Jobs | References, status badges, kiosk flag | ✅ |
| 190 | Default "Open" filter | Cancelled job hidden | ✅ |
| 191 | "All" filter | Cancelled job appears | ✅ |
| 192 | Search by plate | Filters the list | ✅ |
| 193 | Book-in dialog, customer with no vehicles | "no vehicles registered" | ✅ |
| 194 | Book-in dialog, customer with vehicles | **Only that customer's** vehicles offered | ✅ |
| 195 | Submit with no vehicle chosen | "Choose the vehicle" caught locally | ✅ |
| 196 | Submit with no reason | "Choose why it is in" caught locally | ✅ |
| 197 | Book in a vehicle that already has an open job | API refusal shown in the dialog | ✅ |
| 198 | Browser console | No JavaScript errors | ✅ |

## Kiosk UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 199 | Choose a vehicle | "What do you need doing?" with six reasons | ✅ |
| 200 | Reason wording | Comes from the API, not hardcoded | ✅ |
| 201 | "Something else" then Continue | Demands a description first | ✅ |
| 202 | Complete a booking | "Thank you, Marcus" with `J-00005` shown large | ✅ |
| 203 | Vehicle already booked in | "already open" shown at the terminal | ✅ |
| 204 | Browser console | No JavaScript errors | ✅ |

## Milestone 5 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Vehicle belonging to another customer | `test_a_vehicle_belonging_to_someone_else_is_rejected` |
| Second open job for one vehicle | `test_a_second_open_job_for_one_vehicle_is_rejected` |
| A car may return once its job is closed | `test_a_vehicle_can_return_after_its_job_is_closed` |
| Archived customer or vehicle | `test_an_archived_customer_cannot_book_work`, `test_an_archived_vehicle_cannot_be_booked_in` |
| "Something else" without detail | `test_other_without_a_description_is_rejected` |
| References never repeat | `test_references_do_not_repeat` |
| Kiosk job has no staff author | `test_a_kiosk_job_has_no_author` |
| Kiosk customer derived from the vehicle | `test_the_customer_comes_from_the_vehicle` |
| Kiosk obeys the same rules as reception | `test_the_kiosk_gets_the_same_rules_as_reception` |
| Kiosk token cannot list or cancel jobs | `test_a_kiosk_token_cannot_reach_the_staff_job_list`, `test_a_kiosk_token_cannot_cancel_a_job` |
| Delivered jobs cannot be cancelled | `test_a_delivered_job_cannot_be_cancelled` |
| Reference lookup is case-insensitive | `test_reference_lookup_is_case_insensitive` |
| Relations load for every list row | `test_relations_load_for_every_row` |

---

# Milestone 6 — Reception dashboard

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 205 | `alembic heads` | One head (`0007_job_acceptance`) | ✅ |
| 206 | `upgrade` → `downgrade base` → `upgrade` | 7 / 7 / 7 revisions | ✅ |
| 207 | `alembic revision --autogenerate` | No drift | ✅ |
| 208 | `\\d jobs` after upgrade | `accepted_at`, `accepted_by_user_id`, `estimated_completion` present and nullable | ✅ |

## The summary

| # | Step | Expected | Observed |
|---|---|---|---|
| 209 | `GET /jobs/summary` with two requests waiting | `awaiting_reception: 2`, `open_total: 2`, `overdue: 0` | ✅ |
| 210 | Every status in `counts` | All six present, including the zeroes | ✅ |
| 211 | Same call without a token | `401` | ✅ |
| 212 | Same call as a technician | `200` — the counts are not restricted | ✅ |
| 213 | Route order | `/jobs/summary` is not parsed as `/jobs/{id}` | ✅ |

## Accepting

| # | Step | Expected | Observed |
|---|---|---|---|
| 214 | `POST /jobs/{id}/accept` with a date three days out | `200`, status `accepted`, `accepted_by_name` set | ✅ |
| 215 | `accepted_at` on the response | Populated, distinct from `created_at` | ✅ |
| 216 | Accept with no body at all | `200` — the estimate is optional | ✅ |
| 217 | Accept the same job twice | `409` "J-00001 is already accepted" | ✅ |
| 218 | Accept a cancelled job | `409` "is cancelled and cannot become accepted" | ✅ |
| 219 | Accept an id that does not exist | `404` | ✅ |
| 220 | Accept as a technician | `403` | ✅ |
| 221 | Summary after both accepted | `awaiting_reception: 0`, `accepted: 2` | ✅ |

## The estimated completion date

| # | Step | Expected | Observed |
|---|---|---|---|
| 222 | `PATCH /jobs/{id}/estimate` with yesterday | `422` "cannot be in the past" | ✅ |
| 223 | Same with today | `200` — today is not the past | ✅ |
| 224 | Same with `null` | `200`, the promise is cleared | ✅ |
| 225 | Same on a cancelled job | `409` "is closed — its estimate cannot be changed" | ✅ |
| 226 | Same as a technician | `403` | ✅ |

## Overdue

| # | Step | Expected | Observed |
|---|---|---|---|
| 227 | Age an open job's estimate into yesterday | `overdue: 1` — a stored date is never rejected retroactively | ✅ |
| 228 | Cancel that job | `overdue: 0` — closed work is not late, it is finished | ✅ |

## Reception UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 229 | Open `/reception` as reception | Five tiles and the waiting queue | ✅ |
| 230 | Overdue tile with nothing late | Absent — a permanent zero teaches people to ignore it | ✅ |
| 231 | Queue heading | "Awaiting reception (2)" | ✅ |
| 232 | A request that came from the kiosk | Carries an "AT THE KIOSK" badge | ✅ |
| 233 | Press Accept | Dialog naming the job, vehicle, customer and reason | ✅ |
| 234 | Press "Tomorrow" | Date field filled with tomorrow's date | ✅ |
| 235 | Confirm | Toast "Accepted J-00004", row leaves the queue, counts move | ✅ |
| 236 | Accept the last one with no date | Queue empties to "Nothing waiting. You are up to date." | ✅ |
| 237 | Leave the page open, age a job's estimate in the database | Overdue tile appears within one refresh, unattended | ✅ |
| 238 | Clear that estimate again | Overdue tile disappears again, unattended | ✅ |
| 239 | Leave the page open, book a job in at the kiosk | It appears within one refresh, badged, count incremented | ✅ |
| 240 | Sign in as a technician | No Reception button offered on the landing page | ✅ |
| 241 | Type `/reception` as a technician | Redirected home; no queue shown | ✅ |
| 242 | 768 px viewport | Tiles rewrap, buttons stay touch-sized | ✅ |
| 243 | Browser console | No JavaScript errors | ✅ |

## Milestone 6 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Every status has an entry in the transition table | `test_every_status_has_an_entry` |
| Closed statuses are terminal | `test_closed_statuses_are_terminal` |
| The lifecycle cannot skip a step | `test_the_lifecycle_cannot_skip_a_step` |
| Cancellation reachable from every live status | `test_every_live_status_can_be_cancelled` |
| Accepting records who and when | `test_accepting_records_who_and_when` |
| A second acceptance is refused | `test_accepting_twice_is_rejected`, `test_accepting_twice_returns_409` |
| A cancelled job cannot be accepted | `test_a_cancelled_job_cannot_be_accepted` |
| An accepted job can still be cancelled | `test_an_accepted_job_can_still_be_cancelled` |
| An accepted vehicle still blocks a second job | `test_an_accepted_vehicle_still_blocks_a_second_job` |
| Accepting an unknown job | `test_accepting_an_unknown_job_raises_not_found` |
| The estimate is optional at acceptance | `test_the_estimate_is_optional` |
| A past date is refused | `test_a_past_estimate_is_rejected`, `test_a_past_estimate_returns_422` |
| Today is not the past | `test_todays_date_is_allowed` |
| An estimate can be set later, or cleared | `test_the_estimate_can_be_set_later`, `test_the_estimate_can_be_cleared` |
| A closed job cannot be re-estimated | `test_a_closed_job_cannot_be_re_estimated` |
| Summary counts every status, including zeroes | `test_counts_every_status` |
| Overdue counts only open jobs past their date | `test_overdue_counts_only_open_jobs_past_their_date` |
| A job with no estimate is never overdue | `test_a_job_with_no_estimate_is_never_overdue` |
| Cancelled jobs leave the open total | `test_cancelled_jobs_leave_the_open_total` |
| Accepting moves a job between counts | `test_accepting_moves_a_job_between_counts` |
| `/jobs/summary` is not shadowed by `/jobs/{id}` | `test_summary_is_not_shadowed_by_the_id_route` |
| The summary requires authentication | `test_the_summary_requires_authentication` |
| A technician cannot accept or set an estimate | `test_a_technician_cannot_accept`, `test_a_technician_cannot_set_an_estimate` |
| The page guard sends the wrong role home, not to login | `test_a_wrong_role_is_sent_home_not_to_login` |
| An anonymous visitor goes to login first | `test_login_is_checked_before_role` |
| The landing page shares the role list rather than repeating it | `test_home_shares_the_list_rather_than_repeating_it` |

---

# Milestone 7 — Workshop dashboard and assignment

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 244 | `alembic heads` | One head (`0008_job_assignments`) | ✅ |
| 245 | `upgrade` → `downgrade base` → `upgrade` | 8 / 8 / 8 revisions | ✅ |
| 246 | `alembic revision --autogenerate` | No drift | ✅ |
| 247 | `pg_indexes` for `job_assignments` | Partial unique index carries `WHERE (unassigned_at IS NULL)` | ✅ |

## Database-level guards

These bypass the service deliberately — the point is that the database holds
the line when two advisors act at the same instant.

| # | Step | Expected | Observed |
|---|---|---|---|
| 248 | Direct SQL: second open row for one job | Rejected by `uq_job_assignments_one_active_per_job` | ✅ |
| 249 | Direct SQL: `unassigned_at` an hour before `assigned_at` | Rejected by `ck_job_assignments_ended_after_it_started` | ✅ |
| 250 | Direct SQL: delete a technician who has worked | Rejected by the RESTRICT foreign key | ✅ |

## Technicians and workload

| # | Step | Expected | Observed |
|---|---|---|---|
| 251 | `GET /jobs/technicians` with nobody assigned | Both technicians, `active_jobs: 0`, ordered by name | ✅ |
| 252 | `GET /jobs/summary` | `unassigned` counts assignable work with nobody on it | ✅ |
| 253 | A `requested` job | Counted in `awaiting_reception`, **not** in `unassigned` | ✅ |
| 254 | Route order | `/jobs/technicians` is not parsed as `/jobs/{id}` | ✅ |

## Assigning

| # | Step | Expected | Observed |
|---|---|---|---|
| 255 | `POST /jobs/{id}/assign` to Sam, with a note | `200`, `assigned_technician_name: "Sam Panel"` | ✅ |
| 256 | Job status afterwards | Still `accepted` — assigning does not start the work | ✅ |
| 257 | Assign Sam again | `409` "Sam Panel is already on J-00001" | ✅ |
| 258 | Assign Alex instead | `200` — reassignment is not an error | ✅ |
| 259 | `GET /jobs/{id}/assignments` | Both spells; Sam closed, Alex open | ✅ |
| 260 | The closing note | Appended: "Rush job for Friday · Sam is off sick" | ✅ |
| 261 | Workload after reassigning | Sam 0, Alex 1 | ✅ |
| 262 | Assign a `requested` job | `409` "J-00003 has not been accepted yet" | ✅ |
| 263 | Assign a cancelled job | `409` "there is no work left to give anybody" | ✅ |
| 264 | Assign a user who is not a technician | `409` naming their actual role | ✅ |
| 265 | Assign an id that does not exist | `404` | ✅ |

## Unassigning

| # | Step | Expected | Observed |
|---|---|---|---|
| 266 | `POST /jobs/{id}/unassign` with a note | `200`, nobody on the job | ✅ |
| 267 | Unassign again | `409` "Nobody is on J-00001" | ✅ |
| 268 | The spell afterwards | Closed, not deleted; note kept | ✅ |

## Workload means what it says

| # | Step | Expected | Observed |
|---|---|---|---|
| 269 | Cancel a job while a technician is on it | `200` | ✅ |
| 270 | The assignment row | Still open — nobody unassigns a car that has been driven away | ✅ |
| 271 | That technician's `active_jobs` | Back to 0 — closed work is not workload | ✅ |

## Filters

| # | Step | Expected | Observed |
|---|---|---|---|
| 272 | `?assigned=false&status=accepted` | The workshop queue | ✅ |
| 273 | `?assigned=true&status=accepted` | Only work somebody is on | ✅ |
| 274 | `?technician_id=` after a reassignment | The past holder matches nothing; each job appears once | ✅ |

## Authorisation

| # | Step | Expected | Observed |
|---|---|---|---|
| 275 | Advisor assigns | `200` | ✅ |
| 276 | Owner assigns | `200` | ✅ |
| 277 | Reception assigns | `403` — taking a vehicle in is not giving the work out | ✅ |
| 278 | Technician assigns themselves | `403` | ✅ |
| 279 | Reception unassigns | `403` | ✅ |
| 280 | Technician reads the workload | `200` — not restricted | ✅ |
| 281 | Technician reads a job's history | `200` | ✅ |
| 282 | Anonymous reads the workload | `401` | ✅ |

## Workshop UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 283 | Sign in as an advisor | Offered both Workshop and Reception | ✅ |
| 284 | Open `/workshop` | Tiles, "Who is free", the queue and the benches | ✅ |
| 285 | Queue heading | "Waiting to be given out (2)" | ✅ |
| 286 | Bench strip | Both technicians, both reading "free" | ✅ |
| 287 | Press Assign | Dialog naming the job, with each technician's load beside their name | ✅ |
| 288 | Choose Sam | Toast, job moves to the benches, counts move, Sam shows "1 on the go" | ✅ |
| 289 | Press Reassign | Dialog says Reassign; Sam shown as "already on this job", not offered | ✅ |
| 290 | Choose Alex with a note | Row now names Alex; still one on the benches | ✅ |
| 291 | Press Take off | Back to "Nothing out with a technician" and into the queue | ✅ |
| 292 | Sign in as reception | No Workshop button; Reception still offered | ✅ |
| 293 | Type `/workshop` as reception | Redirected home; no queue shown | ✅ |
| 294 | Type `/workshop` as a technician | Redirected home | ✅ |
| 295 | 768 px viewport | Tiles and bench cards rewrap; buttons stay touch-sized | ✅ |
| 296 | Browser console | No JavaScript errors | ✅ |

## Milestone 7 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Assignable is narrower than open at both ends | `test_assignable_is_narrower_than_open_at_both_ends` |
| Assigning records who, by whom, and when | `test_assigning_records_the_technician` |
| Assigning does not start the work | `test_assigning_does_not_start_the_work` |
| A requested job cannot be assigned | `test_a_requested_job_cannot_be_assigned` |
| A cancelled job cannot be assigned | `test_a_cancelled_job_cannot_be_assigned` |
| A non-technician cannot be assigned | `test_a_non_technician_cannot_be_assigned` |
| A deactivated technician cannot be assigned | `test_a_deactivated_technician_cannot_be_assigned` |
| The same person twice is refused | `test_assigning_the_same_person_twice_is_rejected` |
| Reassignment keeps the person it replaced | `test_reassigning_keeps_the_person_it_replaced` |
| Only one spell stays open | `test_only_one_spell_stays_open` |
| The closing note is appended, not substituted | `test_the_closing_note_is_appended_not_substituted` |
| A technician can come back to a job | `test_a_technician_can_come_back_to_a_job` |
| Unassigning closes rather than deletes | `test_the_spell_is_closed_not_deleted` |
| Unassigning frees the partial index | `test_somebody_can_be_put_back_on_afterwards` |
| Unassigning an empty job is refused | `test_unassigning_an_empty_job_is_rejected` |
| Many closed spells are permitted | `test_the_index_permits_many_closed_spells` |
| A spell never ends before it starts | `test_the_end_of_a_spell_is_never_before_its_start` |
| Closed jobs do not count as workload | `test_a_closed_job_does_not_count_against_a_technician` |
| Reassignment moves the load across | `test_reassignment_moves_the_load_across` |
| Technicians ordered by name, not load | `test_technicians_are_ordered_by_name` |
| Only active technicians are offered | `test_deactivated_technicians_are_not_offered`, `test_only_technicians_appear` |
| A job with a history appears once | `test_filtering_by_technician_returns_each_job_once` |
| A past assignment does not match | `test_a_past_assignment_does_not_match` |
| The summary counts unassigned work | `test_the_summary_counts_unassigned_work` |
| A requested job is not "unassigned" | `test_a_requested_job_is_not_counted_as_unassigned` |
| Every list row loads its assignment | `test_every_row_in_a_list_loads_its_assignment` |
| Reception and technicians cannot assign | `test_reception_cannot_assign`, `test_a_technician_cannot_assign_themselves` |
| `/jobs/technicians` is not shadowed by `/jobs/{id}` | `test_technicians_is_not_shadowed_by_the_id_route` |
| The workshop is advisors and owners | `test_the_workshop_is_advisors_and_owners` |

---

# Milestone 8 — Technician portal

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 297 | `alembic heads` | One head (`0009_job_started`) | ✅ |
| 298 | `upgrade` → `downgrade base` → `upgrade` | 9 / 9 / 9 revisions | ✅ |
| 299 | `alembic revision --autogenerate` | No drift | ✅ |
| 300 | `jobs.started_at` after upgrade | Present and nullable | ✅ |

## My bench

| # | Step | Expected | Observed |
|---|---|---|---|
| 301 | `GET /jobs/mine` as Sam | Only Sam's assigned job | ✅ |
| 302 | Same as Alex | Only Alex's | ✅ |
| 303 | Same as an advisor | Empty — they hold no assignments | ✅ |
| 304 | `?status=accepted` after starting | `0` | ✅ |
| 305 | `?status=in_progress` after starting | `1` | ✅ |
| 306 | Without a token | `401` | ✅ |
| 307 | Route order | `/jobs/mine` is not parsed as `/jobs/{id}` | ✅ |

## Starting work

| # | Step | Expected | Observed |
|---|---|---|---|
| 308 | Sam starts his own job | `200`, status `in_progress` | ✅ |
| 309 | `started_at` and `accepted_at` | Both set, and distinct | ✅ |
| 310 | Sam starts Alex's job | `403` "J-00002 is not on your bench" | ✅ |
| 311 | Alex's job after that refusal | Still `accepted`, untouched | ✅ |
| 312 | Sam starts his job twice | `409` "already in progress" | ✅ |
| 313 | Start a job with nobody on it | `409` "Nobody is on J-00003 yet" | ✅ |
| 314 | Reception starts a job | `403` — the counter is not the bench | ✅ |
| 315 | An advisor starts a technician's job | `200` — on their behalf | ✅ |
| 316 | Without a token | `401` | ✅ |
| 317 | Workshop summary afterwards | `in_progress` count follows the technician's action | ✅ |

## Technician UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 318 | Sign in as a technician | Offered "My work"; not Reception or Workshop | ✅ |
| 319 | Open `/my-work` | "Sam Panel's bench (1)" | ✅ |
| 320 | The card | Plate largest, make and model, reason, the customer's own words | ✅ |
| 321 | A promised day already passed | OVERDUE badge | ✅ |
| 322 | Somebody else's job | Not shown at all | ✅ |
| 323 | Press Start work | Toast; badge becomes "In progress"; border turns purple | ✅ |
| 324 | The button afterwards | Gone, replaced by "Under way" — a state, not a control | ✅ |
| 325 | Sign in as the other technician | Their own job only, still startable | ✅ |
| 326 | Advisor: `/my-work` | Not offered; typing the URL redirects home | ✅ |
| 327 | Reception: `/my-work` | Not offered; typing the URL redirects home | ✅ |
| 328 | Advisor's workshop screen afterwards | Shows the job as In progress on the benches | ✅ |
| 329 | 768 px viewport | Card rewraps; button stays touch-sized | ✅ |
| 330 | Browser console | No JavaScript errors | ✅ |

## Milestone 8 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Starting moves the job into progress | `test_starting_moves_the_job_into_progress` |
| Three timestamps, all distinct | `test_started_at_is_distinct_from_accepted_at` |
| Starting does not change who is on it | `test_the_technician_stays_on_the_job` |
| An unassigned job cannot be started | `test_an_unassigned_job_cannot_be_started` |
| A requested job cannot be started | `test_a_requested_job_cannot_be_started` |
| A cancelled job cannot be started | `test_a_cancelled_job_cannot_be_started` |
| Starting twice is refused | `test_starting_twice_is_rejected` |
| A technician cannot start somebody else's | `test_a_technician_cannot_start_somebody_elses_job` |
| A refused start leaves the job untouched | `test_the_job_is_untouched_by_a_refused_start` |
| An advisor may start on a technician's behalf | `test_an_advisor_may_start_on_a_technicians_behalf` |
| An owner may start | `test_an_owner_may_start` |
| Reassignment moves who may act | `test_a_technician_can_start_after_being_handed_the_job` |
| Reception may not start | `test_reception_may_not_start` |
| Only my jobs are on my bench | `test_only_my_jobs_are_returned` |
| A started job is still on the bench | `test_a_started_job_is_still_on_the_bench` |
| A cancelled job leaves the bench | `test_a_cancelled_job_leaves_the_bench` |
| Being taken off clears the bench | `test_being_taken_off_clears_the_bench` |
| A past job does not come back | `test_a_past_job_does_not_come_back` |
| No assignments means an empty bench | `test_somebody_with_no_assignments_gets_an_empty_bench` |
| `/jobs/mine` is not shadowed by `/jobs/{id}` | `test_mine_is_not_shadowed_by_the_id_route` |
| The workshop dashboard follows the technician | `test_the_workshop_sees_the_job_move` |
| The portal is technicians only | `test_my_work_is_technicians_only` |
| No role gets two screens written for someone else | `test_no_role_is_offered_two_screens_written_for_someone_else` |

---

# Milestone 9 — Status updates and the timeline

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 331 | `alembic heads` | One head (`0010_job_status_events`) | ✅ |
| 332 | `upgrade` → `downgrade base` → `upgrade` | 10 / 10 / 10 revisions | ✅ |
| 333 | `alembic revision --autogenerate` | No drift | ✅ |
| 334 | `jobs.ready_at`, `jobs.delivered_at` | Present and nullable | ✅ |
| 335 | Upgrade over existing rows | Backfilled timeline matches each job's real history | ✅ |
| 336 | The `job_status` enum | Reused, not redefined — no duplicate `CREATE TYPE` | ✅ |

## Finishing the work

| # | Step | Expected | Observed |
|---|---|---|---|
| 337 | The assigned technician marks it ready | `200`, status `ready`, `ready_at` set | ✅ |
| 338 | Another technician marks it ready | `403` "not on your bench" | ✅ |
| 339 | Marking ready twice | `409` "already ready" | ✅ |
| 340 | An accepted job (not started) | `409` — work must begin before it can end | ✅ |
| 341 | A job whose technician was taken off | Anybody may finish it — no bench to compare against | ✅ |
| 342 | Summary afterwards | `ready_for_collection` goes up, `unassigned` does not | ✅ |

## Handing the vehicle back

| # | Step | Expected | Observed |
|---|---|---|---|
| 343 | Reception hands over | `200`, status `delivered`, `delivered_at` set | ✅ |
| 344 | A technician hands over | `403` — the keys change hands at the counter | ✅ |
| 345 | Delivering an unfinished job | `409` | ✅ |
| 346 | Cancelling a delivered job | `409` — that would rewrite history | ✅ |
| 347 | Booking the same vehicle in again | `201` — delivery frees the plate | ✅ |
| 348 | The new visit's timeline | One entry, not an appendix to the old one | ✅ |

## The timeline

| # | Step | Expected | Observed |
|---|---|---|---|
| 349 | `GET /jobs/{id}/timeline` after a full life | Five entries in order, each chaining onto the last | ✅ |
| 350 | The first entry | `from_status` null — nothing preceded the customer walking in | ✅ |
| 351 | Each entry | Names who did it, and carries their note | ✅ |
| 352 | A kiosk booking | `changed_by_name` null rather than a guess | ✅ |
| 353 | Cancellation | Reason appears on the job *and* on the timeline entry | ✅ |
| 354 | The row and the log | `ready_at` etc. are the same instants as the events | ✅ |
| 355 | Without a token | `401` | ✅ |
| 356 | Unknown job | `404` | ✅ |

## Technician UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 357 | An in-progress job | Offers "Finished"; no longer offers "Start work" | ✅ |
| 358 | Press Finished | A confirmation, not a one-tap — says reception will be told | ✅ |
| 359 | Confirm with a note | Toast; the job leaves the bench | ✅ |

## Reception UI

| # | Step | Expected | Observed |
|---|---|---|---|
| 360 | Open `/reception` | A "Ready for collection" queue below the request queue | ✅ |
| 361 | Each row | Plate, customer and phone number to ring | ✅ |
| 362 | The tiles | "Ready to collect" count | ✅ |
| 363 | Press Hand over | Dialog warning the job cannot be reopened | ✅ |
| 364 | Confirm with a note | Toast; the collection queue empties | ✅ |

## History on the jobs screen

| # | Step | Expected | Observed |
|---|---|---|---|
| 365 | Press the history icon on a row | Dialog titled "J-000NN — history" | ✅ |
| 366 | The entries | All five stages, in order, each with an icon and colour | ✅ |
| 367 | Attribution | Names the person who made each change | ✅ |
| 368 | Notes | Shown against the entry they belong to | ✅ |
| 369 | A newly created job | One entry, not an empty dialog | ✅ |
| 370 | Filter chips (regression) | "All" shows as selected once pressed; "Open" stops | ✅ |
| 371 | Browser console | No JavaScript errors | ✅ |

## Milestone 9 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| `job.status` is assigned in exactly one place | `test_status_is_only_assigned_inside_move` |
| A whole life leaves five entries | `test_a_whole_life_leaves_a_complete_trail` |
| Each entry chains onto the last | `test_each_entry_chains_onto_the_last` |
| The row and the log agree instant for instant | `test_the_row_and_the_log_agree` |
| Creation has no previous status | `test_creation_has_no_previous_status` |
| A kiosk booking has no author | `test_a_kiosk_booking_has_no_author` |
| Each entry names who did it | `test_each_entry_names_who_did_it` |
| Notes are kept against the entry | `test_notes_are_kept_against_the_entry` |
| Cancellation records its reason and author | `test_cancellation_records_its_reason_and_its_author` |
| Cancelling keeps the history before it | `test_a_cancelled_job_keeps_the_history_before_it` |
| Finishing records when | `test_finishing_records_when` |
| An accepted job cannot be finished | `test_an_accepted_job_cannot_be_finished` |
| Finishing twice is refused | `test_finishing_twice_is_rejected` |
| Another technician cannot finish it | `test_another_technician_cannot_finish_it` |
| An advisor may finish it | `test_an_advisor_may_finish_it` |
| A stranded job stays finishable | `test_a_job_whose_technician_left_can_still_be_finished` |
| A finished job leaves the workshop queue | `test_a_finished_job_leaves_the_workshop_queue` |
| Handover closes the job | `test_handover_closes_the_job` |
| An unfinished job cannot be handed over | `test_an_unfinished_job_cannot_be_handed_over` |
| A delivered job cannot be cancelled | `test_a_delivered_job_cannot_be_cancelled` |
| The vehicle can come back afterwards | `test_the_vehicle_can_come_back_afterwards` |
| Each visit has its own timeline | `test_each_visit_has_its_own_timeline` |
| A technician cannot hand the vehicle back | `test_a_technician_cannot_hand_the_vehicle_back` |
| The timeline is readable by any staff | `test_the_timeline_is_readable_by_any_staff` |
| The summary counts work awaiting collection | `test_the_summary_counts_work_awaiting_collection` |

---

# Milestone 10 — Customer tracking portal

## Setup

| # | Step | Expected | Observed |
|---|---|---|---|
| 372 | `alembic heads` | One head (`0011_job_tracking`) | ✅ |
| 373 | `upgrade` → `downgrade base` → `upgrade` | 11 / 11 / 11 revisions | ✅ |
| 374 | `alembic revision --autogenerate` | No drift | ✅ |
| 375 | `jobs.tracking_token_hash` | Present, nullable, unique **constraint** matching the model | ✅ |
| 376 | The public route in the OpenAPI schema | Declares no security scheme | ✅ |

## Issuing a link

| # | Step | Expected | Observed |
|---|---|---|---|
| 377 | `POST /jobs` | `201` carrying `tracking_token` | ✅ |
| 378 | Token length | 43 characters (32 random bytes, URL-safe) | ✅ |
| 379 | The stored column | A 64-character digest, **not** the token | ✅ |
| 380 | `SELECT … WHERE tracking_token_hash = <plaintext>` | No rows — the plaintext is nowhere | ✅ |
| 381 | `GET /jobs/{id}` and the list | Never contain the token or its digest | ✅ |
| 382 | `POST /jobs/{id}/tracking-link` | `200` with a different token | ✅ |
| 383 | The previous link afterwards | `404` — re-issuing invalidates it | ✅ |
| 384 | A technician issuing | `403` | ✅ |
| 385 | Anonymous issuing | `401` | ✅ |
| 386 | Unknown job | `404` | ✅ |

## Following a link

| # | Step | Expected | Observed |
|---|---|---|---|
| 387 | `GET /track/{token}` with no credentials | `200` | ✅ |
| 388 | The payload | Exactly ten fields, all customer-safe | ✅ |
| 389 | Searched for the receptionist's name | Absent | ✅ |
| 390 | Searched for the customer's phone, both formats | Absent | ✅ |
| 391 | Searched for the job and customer UUIDs | Absent | ✅ |
| 392 | Searched for the token itself | Not echoed back | ✅ |
| 393 | Searched for the technician's note | Absent | ✅ |
| 394 | A job id used as a token | `404` | ✅ |
| 395 | An invented token | `404`, same message as a stale one | ✅ |
| 396 | Four characters of rubbish | `422` — rejected before touching the database | ✅ |
| 397 | 70 requests for different tokens | `429` appears; keyed by caller, not token | ✅ |

## The customer sees progress

| # | Step | Expected | Observed |
|---|---|---|---|
| 398 | Walk the job through accept → assign → start → ready | Label follows: Booked in, Accepted by the workshop, Being worked on, Ready to collect | ✅ |
| 399 | The promised day | Shown once reception sets one | ✅ |
| 400 | Wording | Customer vocabulary — never "Awaiting reception" | ✅ |

## Kiosk

| # | Step | Expected | Observed |
|---|---|---|---|
| 401 | Complete a walk-up booking | Job number, then "Follow your repair" | ✅ |
| 402 | The QR code | Rendered inline; no external request | ✅ |
| 403 | The raw token | Never printed on screen | ✅ |
| 404 | The Finish button | Still present below the QR (see the bug below) | ✅ |

## The customer's page

| # | Step | Expected | Observed |
|---|---|---|---|
| 405 | Open the link at 420 px, signed out | Renders; no sign-in prompt | ✅ |
| 406 | Reading order | The status answers first, above the vehicle | ✅ |
| 407 | Contents | Plate, make and model, reason, promised day, stages | ✅ |
| 408 | Staff names and notes | Absent | ✅ |
| 409 | Staff navigation | Absent — this page shares no chrome with the internal tool | ✅ |
| 410 | A dead link | "This link did not work", without saying why | ✅ |

## Reception issuing a replacement

| # | Step | Expected | Observed |
|---|---|---|---|
| 411 | Open the tracking dialog on a job | Warns that issuing stops the previous link working | ✅ |
| 412 | Before pressing | No QR shown — nothing has been issued yet | ✅ |
| 413 | Press "Issue link" | A QR appears with the URL beneath it | ✅ |
| 414 | The button afterwards | Becomes "Issue another" | ✅ |
| 415 | The URL on screen | Actually resolves to that job | ✅ |
| 416 | The link issued earlier | Now `404` | ✅ |
| 417 | Browser console | No JavaScript errors | ✅ |

## Milestone 10 edge and failure cases covered by automated tests

| Case | Test |
|---|---|
| Tokens are long and unpredictable | `test_tokens_are_long_and_unpredictable` |
| No prefix advertises what the string is | `test_no_prefix_advertises_what_the_string_is` |
| Hashing is stable and token-specific | `test_hashing_is_stable_and_token_specific` |
| Matching accepts only the real token | `test_matching_accepts_only_the_real_token` |
| The digest fits the column | `test_the_digest_fits_the_column` |
| Minting stores only the digest | `test_minting_stores_only_the_digest` |
| The token finds its job | `test_the_token_finds_its_job` |
| Re-issuing invalidates the previous link | `test_re_issuing_invalidates_the_previous_link` |
| Two jobs get different tokens | `test_two_jobs_get_different_tokens` |
| The payload carries exactly these fields | `test_the_payload_carries_exactly_these_fields` |
| Nothing about staff or the customer leaks | `test_nothing_about_staff_or_the_customer_leaks` |
| A cancellation reason is not published | `test_a_cancellation_reason_is_not_published` |
| The status is in the customer's words | `test_the_status_is_in_the_customers_words` |
| The timeline has stages and dates only | `test_the_timeline_has_stages_and_dates_only` |
| A made-up token and a stale one look the same | `test_a_made_up_token_and_a_stale_one_look_the_same` |
| A job id is not a tracking token | `test_a_job_id_is_not_a_tracking_token` |
| Sweeping the keyspace is rate limited | `test_sweeping_the_keyspace_is_rate_limited` |
| Booking a vehicle in returns a link | `test_booking_a_vehicle_in_returns_a_link` |
| Fetching a job never returns the token | `test_fetching_a_job_never_returns_the_token` |
| A technician cannot issue one | `test_a_technician_cannot_issue_one` |
| The page follows the workshop | `test_the_page_follows_the_workshop` |
| The link keeps working after collection | `test_the_link_keeps_working_after_collection` |
| The QR payload decodes to actual SVG | `test_the_payload_decodes_to_actual_svg` |
| Different URLs make different codes | `test_different_urls_make_different_codes` |
| Nothing external is fetched to draw it | `test_nothing_external_is_fetched` |
| The tracking URL is built from the public base | `test_the_url_is_the_public_base_plus_the_token` |

## Not verified in this environment

`docker compose up` was not executed — no Docker daemon was available in the
development container. The stack was instead verified with PostgreSQL 16
running natively, the API under uvicorn, and the UI under NiceGUI, all on the
host. The Dockerfiles and compose file are therefore **unverified** and should
be exercised before Milestone 15.

No Windows machine was available either. `scripts/setup.ps1` and
`scripts/run.ps1` were run on PowerShell 7.4.6 under Linux, which exercises all
of their logic but none of the Windows-only branches; the `.cmd` wrappers were
not run at all. See W1–W11 above for exactly what that does and does not cover.
