"""Seenmesh API."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.deps import client_ip, get_principal
from app.api.routes.auth import identity_router as standalone_identity
from app.api.router import build_router
from app.core import turnstile
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.ratelimit import RateLimiter
from app.services.providers import ProviderNotConfigured
from app.services.usage import BudgetExceeded

settings = get_settings()
configure_logging(settings.log_level, json_output=settings.app_env != "development")
log = get_logger("api")

@asynccontextmanager
async def lifespan(application: FastAPI):
    if settings.shared_cloud:
        from app.core.tenancy import verify_shared_database
        verify_shared_database()
        if not application.state.hosted_identity and (not settings.cloud_client_id or not settings.cloud_client_secret):
            raise RuntimeError("Shared Seenmesh requires cloud authentication")
    else:
        bootstrap_admin()
    from app.services import system_credentials
    system_credentials.start()
    yield


_limiter = RateLimiter(settings.api_rate_limit_per_minute)
PUBLIC_PATHS = ("/api/health", "/api/meta", "/api/integrations/google/oauth/callback", "/api/docs", "/api/openapi.json")


def bootstrap_admin() -> None:
    """Use BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD only when the initial account has no owner."""
    from sqlalchemy import select

    from app.core.db import session_scope
    from app.core.security import hash_password
    from app.models import User
    from app.models.account import INITIAL_ACCOUNT
    if not (settings.admin_email and settings.admin_password):
        return
    try:
        with session_scope() as db:
            if db.scalar(select(User.id).where(User.personal_account_id == INITIAL_ACCOUNT)):
                return
            db.add(User(personal_account_id=INITIAL_ACCOUNT, email=settings.admin_email.lower(), name="Administrator",
                        password_hash=hash_password(settings.admin_password), role="admin"))
            log.info("admin.bootstrapped", email=settings.admin_email)
    except Exception as exc:  # noqa: BLE001 — never block startup on this
        log.error("admin.bootstrap_failed", error=str(exc))


async def rate_limit(request: Request, call_next):
    path = request.url.path
    if (path.startswith("/api") and not path.startswith(PUBLIC_PATHS)
            and request.method in ("POST", "PATCH", "PUT", "DELETE")
            and not _limiter.allow(client_ip(request))):
        return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429)
    return await call_next(request)


async def provider_not_configured(_: Request, exc: ProviderNotConfigured):
    return JSONResponse({"detail": str(exc), "code": "provider_not_configured"}, status_code=409)


async def budget_exceeded(_: Request, exc: BudgetExceeded):
    return JSONResponse({"detail": str(exc), "code": "allowance_exceeded"}, status_code=429)


def meta():
    """Tells the UI which sign-in mode to show. Never leaks whether a specific account exists."""
    from sqlalchemy import func, select

    from app.core.db import session_scope
    from app.models import User
    try:
        with session_scope() as db:
            users_exist = bool(db.scalar(select(func.count()).select_from(User)))
    except Exception:  # noqa: BLE001 — database not ready yet
        users_exist = False
    return {"name": "Seenmesh", "version": "0.1.0", "auth_required": True,
            "auth_mode": "users" if users_exist else "token", "users_exist": users_exist,
            "public_signup_enabled": settings.public_signup_enabled, "cloud_login_enabled": settings.identity_mode == "directory" or bool(settings.cloud_client_id),
            "google_login_enabled": settings.google_login_enabled, "turnstile": turnstile.public_config()}


def create_app(identity_router: APIRouter = standalone_identity, principal=None) -> FastAPI:
    app = FastAPI(title="Seenmesh API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json",
                  redoc_url=None, lifespan=lifespan)
    if settings.identity_mode == "directory" and principal is None:
        if not settings.shared_cloud or not settings.cloud_issuer:
            raise RuntimeError("Directory identity requires a shared database and CLOUD_ISSUER")
        from app.identity import http, routes
        from app.identity.security import hosted_principal

        # The directory uses existing global user IDs and selects a tenant after authentication.
        identity_router = APIRouter()
        principal = hosted_principal
        http.configure(app)
        app.include_router(routes.router)
    app.state.hosted_identity = principal is not None
    if settings.cors_origin_list:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_methods=["*"], allow_headers=["*"])
    app.middleware("http")(rate_limit)
    app.exception_handler(ProviderNotConfigured)(provider_not_configured)
    app.exception_handler(BudgetExceeded)(budget_exceeded)
    app.get("/api/meta")(meta)
    app.include_router(build_router(identity_router))
    if principal is not None:
        app.dependency_overrides[get_principal] = principal
    return app


app = create_app()
