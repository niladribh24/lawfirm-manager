#!/usr/bin/env bash
# Shared settings for scripts/*.sh and tests/db/run_all.sh — source it, do not execute it.
#
# Two run modes, chosen automatically:
#   docker : Docker Compose service "db" (pgvector/pgvector:pg16)      <- default when docker is available
#   local  : a private PostgreSQL cluster in ./.pgdata on LOCAL_PGPORT  <- fallback (DB_MODE=local to force)

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
[ -f "$ENV_FILE" ] || ENV_FILE="$ROOT/.env.example"
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
: "${POSTGRES_DB:=legal_cms}" "${POSTGRES_USER:=postgres}" "${APP_DB_USER:=app_api}"
export APP_DB_PASSWORD POSTGRES_PASSWORD

if [ -n "${DB_MODE:-}" ]; then
    MODE="$DB_MODE"
# docker info (not just `docker compose version`): Docker Desktop installed but not running -> local
elif command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    MODE=docker
else
    MODE=local
fi

LOCAL_PGPORT="${LOCAL_PGPORT:-5433}"
LOCAL_PGDATA="${LOCAL_PGDATA:-$ROOT/.pgdata}"

find_pg_bin() {
    if [ -n "${PG_BIN:-}" ]; then echo "$PG_BIN"; return; fi
    if command -v pg_ctl >/dev/null 2>&1; then dirname "$(command -v pg_ctl)"; return; fi
    local d
    for d in /usr/lib/postgresql/16/bin "/c/Program Files/PostgreSQL/16/bin" /usr/local/opt/postgresql@16/bin \
             /usr/lib/postgresql/17/bin "/c/Program Files/PostgreSQL/17/bin" \
             /usr/lib/postgresql/18/bin "/c/Program Files/PostgreSQL/18/bin"; do
        if [ -x "$d/pg_ctl" ] || [ -x "$d/pg_ctl.exe" ]; then echo "$d"; return; fi
    done
    echo "ERROR: PostgreSQL binaries not found; set PG_BIN in .env" >&2
    return 1
}

if [ "$MODE" = local ]; then
    PG_BIN="$(find_pg_bin)" || exit 1
fi

compose() { docker compose -f "$ROOT/docker-compose.yml" --project-directory "$ROOT" "$@"; }

# psql_as <owner|app> [workdir] [psql args...]
#   workdir is relative to the project root (local) and mapped to the container mounts (docker).
psql_as() {
    local who="$1" wd="$2"; shift 2
    local user pass
    if [ "$who" = owner ]; then user="$POSTGRES_USER"; pass="$POSTGRES_PASSWORD"
    else user="$APP_DB_USER"; pass="$APP_DB_PASSWORD"; fi
    if [ "$MODE" = docker ]; then
        local cwd="/"
        [ "$wd" = data ] && cwd="/data"
        compose exec -T -w "$cwd" -e PGPASSWORD="$pass" -e APP_DB_PASSWORD="$APP_DB_PASSWORD" db \
            psql -X -v ON_ERROR_STOP=1 -h localhost -U "$user" -d "$POSTGRES_DB" "$@"
    else
        ( cd "$ROOT/$wd" && PGPASSWORD="$pass" "$PG_BIN/psql" -X -v ON_ERROR_STOP=1 \
              -h localhost -p "$LOCAL_PGPORT" -U "$user" -d "$POSTGRES_DB" "$@" )
    fi
}

# psql prefixes NOTICEs from script files with "psql:<file>:<line>: " — strip it for a clean demo
clean_psql_output() { sed -u -E 's/^psql:[^ ]+:[0-9]+: //'; }
