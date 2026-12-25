"""
G-Cortex: Campus Operating System for GIKI - FastAPI application entry point.

One backend, two interfaces: the portal (static SPA in app/static) and the AI assistant both call the SAME service layer in
app/services, authenticated by the same server-side session and authorised by the same RBAC rules.
"""
import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config, db
from app.api import admin_router, auth_router, course_router, mcp_router, mess_router, orchestrator_router, portal_router, req_router
from app.api import errors as api_errors
from app.api.deps import csrf_guard, service_error_handler
from app.services import billing, events, sports
from app.services.errors import ServiceError

logger = logging.getLogger("g_cortex.main")
_STATIC = Path(__file__).resolve().parent / "app" / "static"


async def _run_maintenance_once() -> None:
    """Single maintenance sweep: no-show auto-release, event retries, and idempotent monthly invoicing."""
    await asyncio.to_thread(sports.auto_release, None)
    await asyncio.to_thread(events.retry_failed)
    try:  # idempotent: no-op once last month is invoiced or when rates are not configured yet
        await asyncio.to_thread(billing.generate_monthly_invoices, None)
    except ServiceError:
        pass


async def _background_jobs():
    """Periodic maintenance: zero-trust no-show auto-release and retry of failed event handlers."""
    while True:
        try:
            await _run_maintenance_once()
        except Exception:
            logger.exception("background job failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_background_jobs()) if config.BACKGROUND_JOBS else None
    yield
    if task:
        task.cancel()


app = FastAPI(
    title="G-Cortex Campus Operating System",
    description="Campus management portal and multi-agent AI assistant for GIKI, sharing one authenticated backend.",
    version="2.0.0", docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json", lifespan=lifespan,
)
class _CacheControlMiddleware:
    """Pure ASGI middleware (zero BaseHTTPMiddleware stream overhead) setting safe CDN/private cache headers."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith("/static/"):
            header_val = b"public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800"
        elif path.startswith("/api/"):
            header_val = b"private, no-store"
        else:
            header_val = None

        if not header_val:
            return await self.app(scope, receive, send)

        async def _send(message):
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers", []))
                has_cc = any(k.lower() == b"cache-control" for k, _ in raw_headers)
                if path.startswith("/static/"):
                    raw_headers = [(k, v) for k, v in raw_headers if k.lower() != b"cache-control"]
                    raw_headers.append((b"cache-control", header_val))
                elif not has_cc:
                    raw_headers.append((b"cache-control", header_val))
                message = {**message, "headers": raw_headers}
            await send(message)

        return await self.app(scope, receive, _send)


app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(_CacheControlMiddleware)
app.middleware("http")(csrf_guard)
app.add_exception_handler(ServiceError, service_error_handler)
app.add_exception_handler(RequestValidationError, api_errors.validation_handler)
app.add_exception_handler(StarletteHTTPException, api_errors.http_handler)
app.add_exception_handler(Exception, api_errors.unhandled_handler)

app.include_router(auth_router.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(portal_router.router, prefix="/api/portal", tags=["Portal"])
app.include_router(course_router.router, prefix="/api/courses", tags=["Course Management"])
app.include_router(mess_router.router, prefix="/api/mess", tags=["Mess Management"])
app.include_router(req_router.router, prefix="/api/req", tags=["Requisition Management"])
app.include_router(admin_router.router, prefix="/api/admin", tags=["Administration"])
app.include_router(orchestrator_router.router, prefix="/api/orchestrator", tags=["AI Assistant"])
app.include_router(mcp_router.router, prefix="/api/mcp", tags=["Model Context Protocol (MCP)"])


@app.get("/health", tags=["Platform"])
def health_check():
    ok = db.ping()
    return {"status": "healthy" if ok else "degraded", "service": "g-cortex", "version": "2.0.0", "database": ok}


@app.get("/api", tags=["Platform"])
def api_root():
    return {"platform": "G-Cortex Campus Operating System", "docs": "/docs", "portal": "/", "health": "/health"}


@app.api_route("/api/cron/maintenance", methods=["GET", "POST"], include_in_schema=False)
async def cron_maintenance(authorization: str | None = Header(default=None)):
    expected = f"Bearer {config.CRON_SECRET}" if config.CRON_SECRET else ""
    if not expected or not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")
    await _run_maintenance_once()
    return {"ok": True}


if _STATIC.exists():
    app.mount("/static", StaticFiles(directory=_STATIC), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str = ""):
        if path.startswith(("api/", "static/")):
            return JSONResponse(status_code=404, content={"detail": "We couldn't find what you were looking for.", "code": "http_error"})
        return FileResponse(
            _STATIC / "index.html",
            headers={"Cache-Control": "public, max-age=0, s-maxage=60, stale-while-revalidate=86400"},
        )
