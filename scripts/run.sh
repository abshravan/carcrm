#!/usr/bin/env bash
#
# Run the API and the UI together, in the foreground.
#
#   ./scripts/run.sh              # both, with logs interleaved
#   ./scripts/run.sh api          # just the API
#   ./scripts/run.sh ui           # just the UI
#   ./scripts/run.sh --reload     # both, restarting when you edit a file
#
# Ctrl-C stops everything. This exists because the two processes have to be
# started with the same .env and torn down together — forgetting the second
# half leaves a UI talking to an API that is no longer there, which looks like
# a bug in the application rather than a stale terminal.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ -t 1 ]]; then
    BOLD=$'\033[1m'; GREEN=$'\033[32m'; RED=$'\033[31m'; OFF=$'\033[0m'
else
    BOLD=''; GREEN=''; RED=''; OFF=''
fi
die() { printf '\n%sError:%s %s\n\n' "$RED" "$OFF" "$1" >&2; exit 1; }

[[ -d .venv ]] || die "No .venv. Run ./scripts/setup.sh first."
[[ -f .env ]]  || die "No .env. Run ./scripts/setup.sh first."

VENV_PY=".venv/bin/python"
set -a; . ./.env; set +a

WHAT="both"
RELOAD=""
for arg in "$@"; do
    case "$arg" in
        api|ui|both) WHAT="$arg" ;;
        --reload)    RELOAD="--reload" ;;
        -h|--help)   sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "Unknown option: $arg (try --help)" ;;
    esac
done

# Kill the whole process group on the way out. Without this, Ctrl-C stops the
# script and leaves uvicorn holding port 8000, so the next run fails with
# "address already in use" and no obvious cause.
PIDS=()
cleanup() {
    trap - INT TERM EXIT
    for pid in "${PIDS[@]:-}"; do
        [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    printf '\n%sStopped.%s\n' "$BOLD" "$OFF"
}
trap cleanup INT TERM EXIT

# Actually attempts the bind rather than parsing the output of a tool that may
# not be installed. The first version shelled out to `ss`, which is not on PATH
# in every shell — so when the port *was* taken the check silently passed and
# the failure surfaced as an unexplained "address already in use" further down.
# A guard that cannot run must fail, not succeed quietly.
port_free() {
    "$VENV_PY" - "$1" <<'PYTHON'
import socket
import sys

with socket.socket() as probe:
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind(("0.0.0.0", int(sys.argv[1])))
    except OSError:
        sys.exit(1)
PYTHON
}

start_api() {
    port_free "${CARCRM_PORT:-8000}" || die "Port ${CARCRM_PORT:-8000} is already in use. Something else is running — stop it first."
    printf '%s==>%s %sAPI%s      http://localhost:%s  (docs at /docs)\n' \
        "$GREEN" "$OFF" "$BOLD" "$OFF" "${CARCRM_PORT:-8000}"
    "$VENV_PY" -m uvicorn backend.main:create_app --factory \
        --host "${CARCRM_HOST:-0.0.0.0}" --port "${CARCRM_PORT:-8000}" $RELOAD 2>&1 \
        | sed 's/^/[api] /' &
    PIDS+=($!)
}

start_ui() {
    port_free "${CARCRM_UI_PORT:-8080}" || die "Port ${CARCRM_UI_PORT:-8080} is already in use. Something else is running — stop it first."
    printf '%s==>%s %sUI%s       http://localhost:%s  (kiosk at /kiosk)\n' \
        "$GREEN" "$OFF" "$BOLD" "$OFF" "${CARCRM_UI_PORT:-8080}"
    "$VENV_PY" -m frontend.main 2>&1 | sed 's/^/[ui]  /' &
    PIDS+=($!)
}

case "$WHAT" in
    api)  start_api ;;
    ui)   start_ui ;;
    both)
        start_api
        # A moment's head start so the UI's first health check finds the API up
        # and the landing page does not open on "API unavailable".
        sleep 2
        start_ui
        ;;
esac

printf '\n    Ctrl-C stops everything.\n\n'
wait
