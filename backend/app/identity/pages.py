import json
import secrets
from functools import cache
from pathlib import Path

from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core import turnstile
from app.core.config import get_settings

from .security import BROWSER, BROWSER_SESSION_SECONDS, browser_token, cookie, csrf

templates = Environment(
    loader=FileSystemLoader(Path(__file__).with_name("templates")),
    autoescape=select_autoescape(),
)
MANIFEST = Path(__file__).with_name("dashboard-manifest.json")


@cache
def build_assets(entry_key, manifest_path):
    try:
        manifest = json.loads(manifest_path.read_bytes())
    except FileNotFoundError:
        # Independent deployments can serve the frontend from a separate image.
        return None

    entry = manifest.get(entry_key) or manifest["index.html"]
    chunks = {}

    def visit(chunk):
        if chunk["file"] in chunks:
            return
        chunks[chunk["file"]] = chunk
        for dependency in chunk.get("imports", []):
            visit(manifest[dependency])

    visit(entry)
    return {
        "entry": entry["file"],
        "modules": tuple(chunks),
        "styles": tuple(dict.fromkeys(
            style for chunk in chunks.values() for style in chunk.get("css", [])
        )),
    }


def page(request, template, *, environment=templates, **context):
    token = browser_token(request) or secrets.token_urlsafe(32)
    settings = get_settings()
    if template == "auth.html" or (template == "personal.html" and settings.google_login_enabled):
        context["turnstile"] = turnstile.public_config()
    elif template == "verify.html":
        action = turnstile.AUTH_ACTION if context.get("google_link") else turnstile.VERIFY_ACTION
        context["turnstile"] = turnstile.public_config(action)
    entry_key = "src/login.tsx" if template == "auth.html" else "index.html"
    nonce = secrets.token_urlsafe(24)
    html = environment.get_template(template).render(
        script_nonce=nonce,
        **context,
        csrf=csrf(token),
        google_enabled=settings.google_login_enabled,
        asset_entry=entry_key,
        assets=build_assets(entry_key, MANIFEST),
    )
    response = HTMLResponse(html)
    # Only the trusted bootstrap scripts may run inline. Pages are private and never cached.
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; "
        "img-src 'self' data: blob: https:; style-src 'self' 'unsafe-inline'; "
        f"script-src 'self' 'nonce-{nonce}' https://challenges.cloudflare.com https://static.cloudflareinsights.com; "
        "frame-src 'self' https://challenges.cloudflare.com"
    )
    if not browser_token(request):
        cookie(response, BROWSER, token, BROWSER_SESSION_SECONDS)
    return response


def redirect(target):
    return RedirectResponse(target, status_code=303)
