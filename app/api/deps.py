"""Shared FastAPI dependencies: session authentication and error mapping."""
import hmac

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse

from app import config
from app.services import auth
from app.services.actor import Actor
from app.services.errors import Forbidden, ServiceError, Unauthenticated


# While a temporary initial password is still in use, ONLY these endpoints work (enforced here, i.e. for every API, including the assistant).
PASSWORD_CHANGE_ALLOWED = ("/api/auth/me", "/api/auth/logout", "/api/auth/change-password")


class PasswordChangeRequired(Forbidden):
    code = "password_change_required"


def current_actor(request: Request) -> Actor:
    """The ONLY way a request obtains an identity: a valid server-side session cookie."""
    actor = auth.authenticate(request.cookies.get(config.COOKIE_NAME))
    if actor.must_change and request.url.path not in PASSWORD_CHANGE_ALLOWED:
        raise PasswordChangeRequired("For your security, you must set a new password before you can use G-Cortex.")
    return actor


def optional_actor(request: Request) -> Actor | None:
    try:
        return current_actor(request)
    except Unauthenticated:
        return None


def require_admin(actor: Actor = Depends(current_actor)) -> Actor:
    actor.require_role("admin")
    return actor


def gate_key_ok(x_gate_key: str | None = Header(default=None)) -> bool:
    return bool(config.GATE_API_KEY) and bool(x_gate_key) and hmac.compare_digest(x_gate_key, config.GATE_API_KEY)


async def service_error_handler(request: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.message, "code": exc.code, "details": exc.details, **({"fields": exc.details["fields"]} if "fields" in exc.details else {})})


async def csrf_guard(request: Request, call_next):
    """Defence in depth on top of SameSite=Strict cookies: reject cross-origin state-changing requests."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin:
            origin_host = origin.split("://", 1)[-1]
            allowed_hosts = {
                h.split(",")[0].strip()
                for h in (request.headers.get("host"), request.headers.get("x-forwarded-host"))
                if h
            }
            if origin_host not in allowed_hosts:
                return JSONResponse(status_code=403, content={"detail": "Cross-origin request blocked.", "code": "csrf"})
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response
