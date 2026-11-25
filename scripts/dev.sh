#!/usr/bin/env bash
# make dev: database + API + web together (Git Bash / MSYS2 / Linux / macOS).  Ctrl+C stops API and web;
# the database keeps running (stop it with `make down`).
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/db_env.sh"
cd "$ROOT"

PY="$(ls .venv/Scripts/python.exe .venv/bin/python 2>/dev/null | head -n 1 || true)"
[ -n "$PY" ] || { echo "No .venv found - run: make venv" >&2; exit 1; }
command -v node >/dev/null || { echo "Node.js not found - install Node 20+" >&2; exit 1; }
[ -d web/node_modules ] || (cd web && npm install --no-audit --no-fund)

echo "==> database"
scripts/db.sh up

# Windows (Git Bash): kill the whole native process tree; elsewhere a plain kill is enough
stop() {
    for pid in "$@"; do
        if [ -r "/proc/$pid/winpid" ] && command -v taskkill >/dev/null; then
            taskkill //F //T //PID "$(cat "/proc/$pid/winpid")" >/dev/null 2>&1 || true
        else
            kill "$pid" 2>/dev/null || true
        fi
    done
}

echo "==> API   http://localhost:8000  (Swagger: /docs)"
"$PY" -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000 &
API_PID=$!
echo "==> web   http://localhost:5173  (/api proxied to :8000)"
(cd web && exec node node_modules/vite/bin/vite.js --port 5173) &
WEB_PID=$!

trap 'echo; echo "stopping API and web..."; stop $WEB_PID $API_PID; exit 0' INT TERM
wait
