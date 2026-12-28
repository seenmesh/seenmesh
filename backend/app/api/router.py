from fastapi import APIRouter

from fastapi import Depends

from app.api.deps import get_principal
from app.api.routes import (actions, auth, brand, chat, content, geo, health, integrations, jobs, marketing, notifications, overview,
                            plan, brands, scorecard, seo, usage)

def build_router(identity_router: APIRouter):
    api_router = APIRouter(prefix="/api")
    # Public: health probes, the login endpoint, and the Google OAuth callback (a browser redirect carries no session;
    # it is protected by the single-use state token instead).
    api_router.include_router(health.router)
    api_router.include_router(identity_router)
    api_router.include_router(auth.router)
    api_router.include_router(integrations.public_router)
    api_router.include_router(integrations.status_router)
    # Everything else requires a signed-in user or the system token.
    for r in (brands, chat, integrations, jobs, seo, geo, brand, actions, overview, plan, content, marketing, scorecard, notifications, usage):
        api_router.include_router(r.router, dependencies=[Depends(get_principal)])
    return api_router


# Public entry point used by standalone integrations.
api_router = build_router(auth.identity_router)
