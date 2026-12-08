# Legal CMS — database, API and web front end
# Mode is auto-detected: Docker Compose if `docker` is available, otherwise a private local
# PostgreSQL cluster in ./.pgdata (port 5433). Force with DB_MODE=docker|local.
SHELL := bash

# project venv (Windows or Unix layout) first, then python3 / python on PATH
VENV_PY := $(firstword $(wildcard .venv/Scripts/python.exe .venv/bin/python))
PYTHON ?= $(if $(VENV_PY),$(VENV_PY),$(shell command -v python3 >/dev/null 2>&1 && echo python3 || echo python))

.PHONY: help venv up down reset seed seed-full demo-validation demo-security test psql api api-test web web-install web-build dev logins \
        nlp-run nlp-eval search-index search-eval

help:
	@echo "make up               start PostgreSQL (docker, or local fallback)"
	@echo "make down             stop it"
	@echo "make reset            drop + recreate the database and apply db/01..08"
	@echo "make seed             generate data/ (scripts/generate_data.py) and load it (scripts/load_data.sh)"
	@echo "make seed-full        seed + nlp-run + search-index: the normal setup, every document analysed (Done) and indexed"
	@echo "make demo-validation  run tests/db/validation_demo.sql (as owner)"
	@echo "make demo-security    run tests/db/security_demo.sql (as app_api)"
	@echo "make test             run both demos, fail on unexpected results"
	@echo "make psql             interactive psql as the owner"
	@echo "make venv             create .venv with the generator + API requirements"
	@echo "make api              start the FastAPI backend (uvicorn --reload) on http://localhost:8000"
	@echo "make api-test         run the API test-suite (pytest, against the seeded DB, rolled back)"
	@echo "make web              start the React dev server on http://localhost:5173 (/api -> :8000)"
	@echo "make web-build        type-check and build the front end (web/dist)"
	@echo "make dev              database + API + web together (Ctrl+C stops API and web)"
	@echo "make logins           write docs/LOGINS.md (demo usernames + passwords, from the seeded DB)"
	@echo "make nlp-run          analyse every Pending document (nlp/extract.py -> nlp_analysis)"
	@echo "make nlp-eval         score the extractor against data/nlp_gold.jsonl, write docs/nlp_evaluation.md"
	@echo "make search-index     backfill missing semantic search embeddings"
	@echo "make search-eval      compare keyword and semantic retrieval against the running API"

venv:
	[ -d .venv ] || python -m venv .venv      # create it yourself first to pick a version, e.g. py -3.11 -m venv .venv
	if [ -x .venv/Scripts/python.exe ]; then py=.venv/Scripts/python.exe; else py=.venv/bin/python; fi; \
	$$py -m pip install -r requirements.txt -r api/requirements.txt && \
	$$py -m pip install -r nlp/requirements-torch.txt && \
	$$py -m pip install -r nlp/requirements.txt

up:
	@scripts/db.sh up

down:
	@scripts/db.sh down

reset:
	@scripts/db.sh reset

seed:
	"$(PYTHON)" scripts/generate_data.py
	@scripts/load_data.sh

seed-full: seed
	$(MAKE) nlp-run
	$(MAKE) search-index

demo-validation:
	@scripts/db.sh demo-validation

demo-security:
	@scripts/db.sh demo-security

test:
	@tests/db/run_all.sh

psql:
	@scripts/db.sh psql

api:
	"$(PYTHON)" -m uvicorn app.main:app --app-dir api --reload --reload-dir api --host 127.0.0.1 --port 8000

api-test:
	"$(PYTHON)" -m pytest -c api/pytest.ini --rootdir api api/tests -q

web-install:
	cd web && npm install --no-audit --no-fund

web:
	@[ -d web/node_modules ] || $(MAKE) web-install
	cd web && npm run dev

web-build:
	@[ -d web/node_modules ] || $(MAKE) web-install
	cd web && npm run build

dev:
	@scripts/dev.sh

logins:
	"$(PYTHON)" scripts/export_logins.py

nlp-run:
	"$(PYTHON)" scripts/nlp_run.py

nlp-eval:
	"$(PYTHON)" scripts/eval_nlp.py --write-doc

search-index:
	"$(PYTHON)" scripts/nlp_run.py --index-only

search-eval:
	"$(PYTHON)" scripts/eval_search.py
