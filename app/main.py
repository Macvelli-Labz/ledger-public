"""FastAPI application factory."""
from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

# Put the repo root on sys.path BEFORE importing api/core/tools, so the module
# also works when uvicorn imports it from outside the repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from api.errors import register_error_handlers  # noqa: E402
from api.routes_accounts import router as accounts_router  # noqa: E402
from api.schemas import HealthOut  # noqa: E402
from core.db import connect, default_db_path  # noqa: E402
from tools.migrate import migrate, seed_if_empty  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Migrate + seed on startup."""
    # Resolve against the repo root, not the CWD: run.bat does `cd /d`, but
    # uvicorn may be launched from anywhere. PF_DB still wins. One resolution
    # for the whole app: core.db.default_db_path() (deps.py uses it too).
    path = default_db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        migrate(conn)
        seed_if_empty(conn)
    finally:
        conn.close()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Personal Finance", lifespan=lifespan)
    register_error_handlers(app)

    @app.get("/api/health", response_model=HealthOut)
    def health() -> HealthOut:
        return HealthOut(status="ok", db="ok")

    @app.get("/api/config", include_in_schema=False)
    def config() -> dict:
        return {"owner": os.environ.get("PF_OWNER", "").strip()}

    @app.middleware("http")
    async def no_store(request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static/") or request.url.path == "/":
            resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    app.include_router(accounts_router, prefix="/api")
    from api.routes_transactions import router as transactions_router  # noqa: E402
    from api.routes_snapshots import router as snapshots_router  # noqa: E402
    app.include_router(transactions_router, prefix="/api")
    app.include_router(snapshots_router, prefix="/api")
    from api.routes_reports import router as reports_router  # noqa: E402
    from api.routes_plan import dashboard_router, router as plan_router  # noqa: E402
    app.include_router(reports_router, prefix="/api")
    app.include_router(plan_router, prefix="/api")
    app.include_router(dashboard_router, prefix="/api")

    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse

    # Files under app/static are served at /static/*, and "/" serves the shell.
    # Mounting StaticFiles at "/" would make /static/js/api.js resolve to
    # app/static/static/js/api.js and 404.
    app.mount("/static", StaticFiles(directory=str(_REPO_ROOT / "app" / "static")),
              name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(str(_REPO_ROOT / "app" / "static" / "index.html"))

    return app


# Module-level instance so `uvicorn app.main:app` works without --factory.
app = create_app()
