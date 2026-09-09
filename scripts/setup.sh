#!/usr/bin/env bash
#
# One command from a fresh clone to an application you can click through.
#
#   ./scripts/setup.sh            # set everything up
#   ./scripts/setup.sh --no-demo  # skip the demo data
#   ./scripts/setup.sh --reset    # wipe the database first
#
# Safe to run twice. It creates what is missing and leaves what is there —
# in particular it never overwrites an existing .env, because that file holds
# secrets this script generated and the database was migrated against.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

# --- Output ---------------------------------------------------------------

if [[ -t 1 ]]; then
    BOLD=$'\033[1m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RED=$'\033[31m'; OFF=$'\033[0m'
else
    BOLD=''; GREEN=''; YELLOW=''; RED=''; OFF=''
fi

step()  { printf '\n%s==>%s %s%s%s\n' "$GREEN" "$OFF" "$BOLD" "$1" "$OFF"; }
info()  { printf '    %s\n' "$1"; }
warn()  { printf '    %s!%s %s\n' "$YELLOW" "$OFF" "$1"; }
die()   { printf '\n%sError:%s %s\n\n' "$RED" "$OFF" "$1" >&2; exit 1; }

WANT_DEMO=1
WANT_RESET=0
for arg in "$@"; do
    case "$arg" in
        --no-demo) WANT_DEMO=0 ;;
        --reset)   WANT_RESET=1 ;;
        -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "Unknown option: $arg (try --help)" ;;
    esac
done

# --- Python ---------------------------------------------------------------

step "Checking Python"

PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        # 3.11 is the floor: the code uses StrEnum and the | union syntax.
        if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
            PYTHON="$candidate"
            break
        fi
    fi
done
[[ -n "$PYTHON" ]] || die "Python 3.11 or newer is required. Install it and run this again."
info "Using $($PYTHON --version) at $(command -v "$PYTHON")"

# --- Virtual environment --------------------------------------------------

step "Setting up the virtual environment"

if [[ ! -d .venv ]]; then
    "$PYTHON" -m venv .venv || die "Could not create .venv. On Debian/Ubuntu: sudo apt install python3-venv"
    info "Created .venv"
else
    info ".venv already exists"
fi

# Everything from here uses the venv, so nothing touches the system Python.
VENV_PY=".venv/bin/python"
"$VENV_PY" -m pip install --quiet --upgrade pip
info "Installing the project and its dev dependencies (this takes a minute)"
"$VENV_PY" -m pip install --quiet -e ".[dev]" || die "Dependency installation failed. The output above says why."

# --- Configuration --------------------------------------------------------

step "Configuring"

if [[ -f .env ]]; then
    info ".env already exists — leaving it alone"
    info "Delete it and re-run if you want fresh secrets (the database will need resetting too)"
else
    cp .env.example .env

    # Generated here, never committed and never hardcoded. .env is gitignored.
    JWT_SECRET="$("$VENV_PY" -c 'import secrets; print(secrets.token_urlsafe(48))')"
    UI_SECRET="$("$VENV_PY" -c 'import secrets; print(secrets.token_urlsafe(48))')"
    sed -i "s|^CARCRM_JWT_SECRET_KEY=.*|CARCRM_JWT_SECRET_KEY=${JWT_SECRET}|" .env
    sed -i "s|^CARCRM_UI_STORAGE_SECRET=.*|CARCRM_UI_STORAGE_SECRET=${UI_SECRET}|" .env
    info "Wrote .env with two freshly generated secrets"

    warn "CARCRM_DEFAULT_REGION is GB. If this workshop is not in the UK, change it"
    warn "in .env now — it decides how phone numbers typed without a country code"
    warn "are read, and getting it wrong creates duplicate customers silently."
fi

set -a; . ./.env; set +a

# --- Database -------------------------------------------------------------

step "Starting PostgreSQL"

DB_MODE=""
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    DB_MODE="docker"
    docker compose up -d db >/dev/null 2>&1 || die "docker compose up -d db failed"
    info "Started the postgres container"

    printf '    Waiting for it to accept connections'
    for _ in $(seq 1 30); do
        if docker compose exec -T db pg_isready -U "${POSTGRES_USER:-carcrm}" >/dev/null 2>&1; then
            printf ' ready\n'; break
        fi
        printf '.'; sleep 1
    done
elif command -v pg_isready >/dev/null 2>&1 && pg_isready -q 2>/dev/null; then
    DB_MODE="native"
    info "Using the PostgreSQL already running on this machine"

    # A native install almost never has the role and database this app expects.
    if ! psql "${CARCRM_DATABASE_URL/postgresql+asyncpg/postgresql}" -c 'SELECT 1' >/dev/null 2>&1; then
        warn "Could not connect as ${POSTGRES_USER:-carcrm}. Create the role and database with:"
        warn "  sudo -u postgres createuser --createdb ${POSTGRES_USER:-carcrm}"
        warn "  sudo -u postgres psql -c \"ALTER USER ${POSTGRES_USER:-carcrm} PASSWORD '${POSTGRES_PASSWORD:-carcrm}'\""
        warn "  sudo -u postgres createdb -O ${POSTGRES_USER:-carcrm} ${POSTGRES_DB:-carcrm}"
        die "PostgreSQL is running but this application cannot log in to it."
    fi
else
    die "No database. Either start Docker (the script will run one for you), or install PostgreSQL 16 and start it."
fi

if [[ "$WANT_RESET" == "1" ]]; then
    step "Resetting the database"
    warn "Dropping every table — this deletes all data"
    "$VENV_PY" -m alembic downgrade base >/dev/null
    info "Done"
fi

step "Applying migrations"
if ! migrate_output="$("$VENV_PY" -m alembic upgrade head 2>&1)"; then
    printf '%s\n' "$migrate_output" >&2
    die "Migrations failed. The output above says why."
fi
printf '%s\n' "$migrate_output" | grep -E "Running upgrade" || info "Nothing to apply"
info "Schema is up to date"

# --- Demo data ------------------------------------------------------------

write_kiosk_token() {
    local token="$1"
    if grep -q '^CARCRM_UI_KIOSK_TOKEN=' .env; then
        sed -i "s|^CARCRM_UI_KIOSK_TOKEN=.*|CARCRM_UI_KIOSK_TOKEN=${token}|" .env
    else
        printf 'CARCRM_UI_KIOSK_TOKEN=%s\n' "$token" >> .env
    fi
    export CARCRM_UI_KIOSK_TOKEN="$token"
}

if [[ "$WANT_DEMO" == "1" ]]; then
    step "Creating demo data"
    # Prints the accounts, the password, the kiosk token and a tracking link.
    # Refuses outright if CARCRM_ENVIRONMENT is not a local one.
    #
    # The status is checked rather than piped into `|| true`. An earlier version
    # swallowed it and went on to print "Ready" after the seeding had crashed,
    # which is the single worst thing a setup script can do.
    if ! seed_output="$("$VENV_PY" -m backend.cli seed-demo 2>&1)"; then
        printf '%s\n' "$seed_output" >&2
        die "Seeding failed. The traceback above says why."
    fi
    printf '%s\n' "$seed_output" | grep -v "^20[0-9][0-9]-" || true

    # The kiosk reads its token from the environment, so without this the
    # terminal answers 401 and the first thing anyone tries looks broken. The
    # token is shown once at enrolment; writing it here is the only chance.
    # .env is gitignored, which is why a secret may be written to it at all.
    kiosk_token="$(printf '%s\n' "$seed_output" | sed -n 's/^ *CARCRM_UI_KIOSK_TOKEN=//p' | head -1)"
    if [[ -n "$kiosk_token" ]]; then
        write_kiosk_token "$kiosk_token"
        info "Wrote the kiosk token to .env, so /kiosk works without any further setup"
    fi
else
    step "Skipping demo data"
    info "Create the first account yourself with:"
    info "  .venv/bin/python -m backend.cli create-user \\"
    info "      --email you@example.com --full-name 'Your Name' --role owner"
fi

# --- The kiosk terminal ---------------------------------------------------

# Runs whatever happened above, because the token in .env and the terminals in
# the database drift apart in ways nothing so far would notice:
#
#   * seeding is skipped on a re-run, so it re-prints no token, while the
#     database may since have been rebuilt underneath the old one;
#   * --no-demo enrols nothing at all, leaving a token from a previous run;
#   * `docker compose down` removes the volume, and the next run migrates a
#     fresh database that has never heard of the terminal.
#
# Every one of those ends the same way: the kiosk renders its keypad, the
# customer types their number, and the API answers "This terminal is not
# authorised" — a message aimed at nobody who can act on it. Cheaper to check
# it here, every time, than to debug it from the counter.
step "Checking the kiosk terminal"

if "$VENV_PY" -m backend.cli kiosk-status >/dev/null 2>&1; then
    info "Enrolled, and its token is valid"
else
    warn "The token in .env does not match any terminal on this server — re-enrolling"
    if ! enrol_output="$("$VENV_PY" -m backend.cli enrol-kiosk --name 'Reception tablet' --location 'Front desk' 2>&1)"; then
        printf '%s\n' "$enrol_output" >&2
        die "Could not enrol a kiosk terminal. The output above says why."
    fi
    new_token="$(printf '%s\n' "$enrol_output" | grep -o 'kiosk_[A-Za-z0-9_-]*' | head -1)"
    if [[ -z "$new_token" ]]; then
        printf '%s\n' "$enrol_output" >&2
        die "Enrolled a terminal but could not read its token from the output above."
    fi
    write_kiosk_token "$new_token"
    info "Enrolled a new terminal and updated .env"
fi

# --- Done -----------------------------------------------------------------

step "Ready"
cat <<EOF
    Start the application with:

      ./scripts/run.sh

    Then open:

      http://localhost:8080        the staff screens
      http://localhost:8080/kiosk  the customer terminal
      http://localhost:8000/docs   the API, with every endpoint documented

    Run the tests with:

      .venv/bin/python -m pytest

EOF

if [[ "$DB_MODE" == "docker" ]]; then
    info "PostgreSQL is running in Docker. Stop it later with: docker compose down"
fi
