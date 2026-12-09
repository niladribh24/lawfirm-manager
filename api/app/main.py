"""Legal CMS API.  Run:  make api   (uvicorn on http://localhost:8000, Swagger at /docs)"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .analysis import start_workers, stop_workers
from .config import get_settings
from .db import close_pool, open_pool
from .errors import install_error_handlers
from .routers import (audit, auth, billing, cases, chat, clients, documents, health, hearings, insights, lawyers, notes,
                      reference, reports, search, users)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    start_workers()          # NLP: load spaCy + the embedding model once in this process, reclaim stale runs
    yield
    stop_workers()
    close_pool()


app = FastAPI(
    title="Legal Case Management & Document Analysis API",
    version="1.0.0",
    description="FastAPI layer over PostgreSQL. Every request runs in one transaction that starts with "
                "`SELECT set_app_context(...)`; Row-Level Security does the row filtering. "
                "Errors: `{\"error\": {code, message, field, source}}` where source is `api` or `database`.",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
        response.headers["Cache-Control"] = "no-store"
    return response


install_error_handlers(app)

for r in (health.router, auth.router, clients.router, lawyers.router, cases.router, hearings.router,
          documents.router, insights.router, notes.router, billing.router, reports.router, search.router, reference.router, audit.router,
          users.router, chat.router):
    app.include_router(r)
