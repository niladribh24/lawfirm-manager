#!/usr/bin/env bash
# Database lifecycle used by the Makefile:  scripts/db.sh up|down|reset|psql|demo-validation|demo-security
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/db_env.sh"

cmd="${1:-help}"

ensure_env() {
    if [ ! -f "$ROOT/.env" ]; then
        cp "$ROOT/.env.example" "$ROOT/.env"
        echo "created .env from .env.example (change the passwords for anything but a lab demo)"
        set -a; . "$ROOT/.env"; set +a
    fi
}

local_running() { "$PG_BIN/pg_ctl" -D "$LOCAL_PGDATA" status >/dev/null 2>&1; }

local_up() {
    if [ ! -f "$LOCAL_PGDATA/PG_VERSION" ]; then
        echo "initialising private cluster in $LOCAL_PGDATA (port $LOCAL_PGPORT)"
        local pw="$ROOT/.pg_initpw"
        printf '%s\n' "$POSTGRES_PASSWORD" > "$pw"
        "$PG_BIN/initdb" -D "$LOCAL_PGDATA" -U "$POSTGRES_USER" --pwfile="$pw" -A scram-sha-256 -E UTF8 --no-locale >/dev/null
        rm -f "$pw"
    fi
    if ! local_running; then
        "$PG_BIN/pg_ctl" -D "$LOCAL_PGDATA" -l "$LOCAL_PGDATA/server.log" -w \
            -o "-p $LOCAL_PGPORT -c listen_addresses=localhost" start </dev/null >/dev/null 2>&1
        # (all three handles redirected: otherwise the server inherits the caller's pipe and
        #  `make reset | tail` never sees EOF on Windows)
    fi
    if ! PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/psql" -X -h localhost -p "$LOCAL_PGPORT" -U "$POSTGRES_USER" -d postgres -tAc \
            "SELECT 1 FROM pg_database WHERE datname = '$POSTGRES_DB'" | grep -q 1; then
        PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/createdb" -h localhost -p "$LOCAL_PGPORT" -U "$POSTGRES_USER" "$POSTGRES_DB"
        apply_schema
    fi
    echo "local PostgreSQL $("$PG_BIN/postgres" --version | awk '{print $3}') running on localhost:$LOCAL_PGPORT, database $POSTGRES_DB"
}

apply_schema() {
    local f
    for f in "$ROOT"/db/0*.sql; do
        echo "  applying db/$(basename "$f")"
        psql_as owner . -q -f "db/$(basename "$f")" 2>&1 | clean_psql_output
        [ "${PIPESTATUS[0]}" -eq 0 ] || { echo "FAILED on $f" >&2; exit 1; }
    done
}

case "$cmd" in
    up)
        ensure_env
        if [ "$MODE" = docker ]; then compose up -d --wait && echo "docker service db is healthy on localhost:5432"
        else local_up; fi ;;
    down)
        if [ "$MODE" = docker ]; then compose down
        elif local_running; then "$PG_BIN/pg_ctl" -D "$LOCAL_PGDATA" -m fast stop; else echo "local cluster not running"; fi ;;
    reset)
        ensure_env
        if [ "$MODE" = docker ]; then
            compose down -v
            compose up -d --wait          # docker-entrypoint-initdb.d runs db/01..06 on the empty volume
            echo "schema applied by docker-entrypoint-initdb.d"
        else
            local_up
            PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/dropdb" -h localhost -p "$LOCAL_PGPORT" -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB"
            PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/createdb" -h localhost -p "$LOCAL_PGPORT" -U "$POSTGRES_USER" "$POSTGRES_DB"
            apply_schema
            echo "database $POSTGRES_DB recreated (mode: local)"
        fi ;;
    psql)
        if [ "$MODE" = docker ]; then compose exec db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"
        else PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/psql" -h localhost -p "$LOCAL_PGPORT" -U "$POSTGRES_USER" -d "$POSTGRES_DB"; fi ;;
    demo-validation)
        psql_as owner . -f tests/db/validation_demo.sql 2>&1 | clean_psql_output; exit "${PIPESTATUS[0]}" ;;
    demo-security)
        psql_as app . -f tests/db/security_demo.sql 2>&1 | clean_psql_output; exit "${PIPESTATUS[0]}" ;;
    *)
        echo "usage: $0 up|down|reset|psql|demo-validation|demo-security   (mode: $MODE)"; exit 2 ;;
esac
