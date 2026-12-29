"""HTTP behavior for built-in browser identity routes."""

from html import escape
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .security import ORIGIN


def configure(app: FastAPI):
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[urlsplit(ORIGIN).hostname, "localhost", "127.0.0.1"],
    )
    app.middleware("http")(private_cache)
    app.exception_handler(HTTPException)(form_error)


async def private_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


async def form_error(request, exc):
    if "text/html" in request.headers.get("accept", "") and exc.status_code in (
        400,
        401,
        403,
        409,
        422,
        429,
        503,
    ):
        return HTMLResponse(
            f"<!doctype html><title>Request error - Seenmesh</title><main><h1>{escape(str(exc.detail))}</h1>"
            '<p><a href="/">Return to the dashboard</a></p>'
            '<p><a href="/login">Sign in</a></p></main>',
            status_code=exc.status_code,
        )
    return await http_exception_handler(request, exc)
