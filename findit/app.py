"""ASGI application factory and local API boundary."""

from contextlib import asynccontextmanager
import sqlite3
from typing import Callable
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from findit.api.collections import router as catalog_router
from findit.api.answers import router as answers_router
from findit.answers.service import Answers
from findit.api.errors import problem
from findit.api.files import router as files_router
from findit.files.names import LocalFiles
from findit.api.models import ReadyHealth
from findit.api.search import router as search_router
from findit.index.generations import Generations
from findit.ingest.coordinator import Coordinator
from findit.search.service import SearchService
from findit.api.imports import router as import_router
from findit.api.indexing import router as index_router
from findit.api.models_status import router as model_router
from findit.ingest.jobs import Jobs
from findit.api.routes import router
from findit.config import PROJECT_ROOT, Settings, load_settings
from findit.api.evaluation import router as evaluation_router
from findit.runtime import process_lease
from findit.security.session import COOKIE, Sessions, matches
from findit.security.quotas import Quotas
from findit.store.catalog import Catalog


PREFIX = "/api/v1"
PUBLIC = {("GET", PREFIX + "/health/live"), ("POST", PREFIX + "/session")}

BOOTSTRAP = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Findit</title>
<h1>Findit</h1><p id="status" role="status">Start Findit again to open this page.</p>
<script src="/bootstrap.js" defer></script></html>"""

BOOTSTRAP_JS = """const ticket = new URLSearchParams(location.hash.slice(1)).get('ticket');
history.replaceState(null, '', '/');
if (ticket) {
  fetch('/api/v1/session', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ticket})
  }).then(response => {
    document.getElementById('status').textContent = response.ok
      ? 'Local session established. The catalog setup is pending.'
      : 'The launch ticket expired or was already used.';
  }).catch(() => {
    document.getElementById('status').textContent = 'Unable to reach Findit.';
  });
}
"""


def create_app(
    settings: Settings | None = None,
    *,
    sessions: Sessions | None = None,
    catalog_health: Callable[[], ReadyHealth | None] | None = None,
    lease=process_lease,
    catalog: Catalog | None = None,
    jobs: Jobs | None = None,
    generations: Generations | None = None,
    coordinator: Coordinator | None = None,
    files: LocalFiles | None = None,
    stop: Callable[[], None] | None = None,
    owner: str = "local",
) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app):
        with lease(settings.runtime):
            if catalog is not None:
                catalog.initialize()
            if coordinator is not None:
                coordinator.start()
            if files is not None:
                await run_in_threadpool(files.start)
            try:
                yield
            finally:
                if files is not None:
                    await run_in_threadpool(files.close)
                if coordinator is not None:
                    await run_in_threadpool(coordinator.close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions or Sessions()
    app.state.quotas = Quotas()
    app.state.settings = settings
    app.state.jobs = jobs
    app.state.catalog = catalog
    app.state.owner = owner
    app.state.files = files
    app.state.stop = stop
    app.state.searcher = SearchService(generations) if generations is not None else None
    app.state.answers = Answers(app.state.searcher) if app.state.searcher is not None else None
    app.state.catalog_health = catalog_health or (lambda: None)
    app.include_router(router)
    app.include_router(catalog_router)
    app.include_router(import_router)
    app.include_router(search_router)
    app.include_router(index_router)
    app.include_router(model_router)
    app.include_router(answers_router)
    app.include_router(evaluation_router)
    app.include_router(files_router)
    web = PROJECT_ROOT / "web" / "dist"
    built = (web / "index.html").is_file()
    if built:
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="web-assets")
        if (web / "notices").is_dir():
            app.mount("/notices", StaticFiles(directory=web / "notices"), name="third-party-notices")

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await dispatch(request, call_next, settings)
        response.headers.update({
            "X-Request-ID": request.state.request_id,
            # Built assets carry a content hash in their name, so they never change under one address.
            "Cache-Control": ("private, max-age=31536000, immutable"
                              if request.url.path.startswith("/assets/") and response.status_code == 200 else "no-store"),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; connect-src 'self'",
        })
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        malformed = any(entry["type"] == "json_invalid" for entry in exc.errors())
        return problem(request, 400 if malformed else 422, "invalid_payload", "Check the request fields.")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return problem(request, exc.status_code, "http_error", "The request could not be completed.")

    @app.get("/", include_in_schema=False)
    @app.get("/search", include_in_schema=False)
    @app.get("/drawers", include_in_schema=False)
    @app.get("/collections/{rest:path}", include_in_schema=False)
    @app.get("/collections", include_in_schema=False)
    @app.get("/jobs/{rest:path}", include_in_schema=False)
    @app.get("/jobs", include_in_schema=False)
    @app.get("/settings", include_in_schema=False)
    @app.get("/evaluation", include_in_schema=False)
    @app.get("/help", include_in_schema=False)
    @app.get("/about", include_in_schema=False)
    async def bootstrap_page():
        return FileResponse(web / "index.html") if built else HTMLResponse(BOOTSTRAP)

    @app.get("/bootstrap.js", include_in_schema=False)
    async def bootstrap_script():
        return HTMLResponse(BOOTSTRAP_JS, media_type="text/javascript")

    @app.get("/{rest:path}", include_in_schema=False)
    async def unknown_page(request: Request, rest: str):
        # The interface explains an unknown address itself. The API and built files keep plain errors.
        if not built or rest.startswith(("api/", "assets/", "notices/")):
            return problem(request, 404, "http_error", "The request could not be completed.")
        return FileResponse(web / "index.html", status_code=404)

    return app


async def dispatch(request, call_next, settings):
    if request.headers.getlist("host") != [settings.authority]:
        return problem(request, 403, "invalid_host", "Use the local launch URL.")
    origins = request.headers.getlist("origin")
    if origins and origins != [settings.origin]:
        return problem(request, 403, "invalid_origin", "Use the local launch URL.")
    path = request.url.path
    if path.startswith(PREFIX + "/"):
        changing = request.method not in {"GET", "HEAD", "OPTIONS"}
        if changing and origins != [settings.origin]:
            return problem(request, 403, "invalid_origin", "Use the local launch URL.")
        if (request.method, path) not in PUBLIC:
            session = request.app.state.sessions.authenticate(request.cookies.get(COOKIE))
            if session is None:
                return problem(request, 401, "session_required",
                               "This window has expired. Open Findit again from its icon.")
            if changing and not matches(request.headers.get("x-csrf-token"), session.csrf):
                return problem(request, 403, "invalid_csrf", "Refresh the local session.")
            request.state.session = session
            if not request.app.state.quotas.allow(session.id, path):
                limited = problem(request,429,"rate_limited","Please wait before trying again.",True)
                limited.headers["Retry-After"] = "60"
                return limited
        is_import = path.startswith(PREFIX + "/collections/") and path.endswith("/imports")
        if request.method == "POST" and not is_import:
            media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if media != "application/json":
                return problem(request, 415, "unsupported_media", "Send application/json.")
            body = bytearray()
            try:
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 32768:
                        return problem(request, 413, "body_limit", "The JSON request exceeds 32 KiB.")
                    body.extend(chunk)
            except ClientDisconnect:
                return problem(request, 400, "request_incomplete", "The request was interrupted.")
            # Starlette's cached request replays the body to the downstream ASGI application.
            request._body = bytes(body)
    try:
        return await call_next(request)
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return problem(request, 500, "internal_error", "The local service could not complete the request.")
        busy = problem(request, 503, "catalog_busy", "Findit is busy saving. Try again in a moment.", True)
        busy.headers["Retry-After"] = "1"
        return busy
    except Exception:
        return problem(request, 500, "internal_error", "The local service could not complete the request.")
