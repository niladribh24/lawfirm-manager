#!/usr/bin/env bash
# Runs both database demos and exits non-zero if either shows an unexpected result.
#   validation_demo.sql  as the owner   (constraints, triggers, procedure checks)
#   security_demo.sql    as app_api     (roles, privileges, RLS, audit)
# Both scripts assert their own expectations (psql ON_ERROR_STOP); this wrapper also
# checks for their final PASSED line so a silently truncated run cannot pass.
set -uo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../../scripts/db_env.sh"
cd "$ROOT"

LOG_DIR="$(mktemp -d)"
trap 'rm -rf "$LOG_DIR"' EXIT
status=0

run() {
    local name="$1" who="$2" file="$3" marker="$4"
    echo "################  $name  ($file as $who, mode: $MODE)  ################"
    psql_as "$who" . -f "$file" 2>&1 | clean_psql_output | tee "$LOG_DIR/$name.log"
    local rc=${PIPESTATUS[0]}
    if [ "$rc" -eq 0 ] && grep -q "$marker" "$LOG_DIR/$name.log"; then
        echo ">>> $name: PASS"
    else
        echo ">>> $name: FAIL (psql exit $rc)"
        status=1
    fi
    echo
}

run validation owner tests/db/validation_demo.sql "VALIDATION DEMO PASSED"
run security   app   tests/db/security_demo.sql   "SECURITY DEMO PASSED"

if [ "$status" -eq 0 ]; then echo "ALL DATABASE TESTS PASSED"; else echo "DATABASE TESTS FAILED"; fi
exit "$status"
