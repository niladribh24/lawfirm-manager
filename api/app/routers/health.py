from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..db import get_pool

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness + database check (no auth)")
def health():
    try:
        with get_pool().connection(timeout=5) as conn, conn.transaction():
            row = conn.execute("SELECT current_setting('server_version') AS db_version, "
                               "current_user AS db_user, app_today() AS app_today").fetchone()
        return {"status": "ok", "database": "ok", **row}
    except Exception as exc:                                   # noqa: BLE001 - report, do not crash
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unavailable",
                                                      "detail": type(exc).__name__})
