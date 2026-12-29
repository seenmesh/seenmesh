"""Keep server-rendered entry points usable under the browser security policy."""
import base64
import hashlib
import re
from pathlib import Path

import pytest
from fastapi.openapi.docs import get_swagger_ui_html
from starlette.requests import Request


@pytest.mark.parametrize("with_manifest", [True, False])
def test_bootstrap_uses_fresh_response_nonce(monkeypatch, with_manifest):
    from app.identity import pages

    assets = {"entry": "assets/main.js", "styles": ["assets/main.css"], "modules": []}
    monkeypatch.setattr(pages, "build_assets", lambda *_: assets if with_manifest else None)
    request = Request({"type": "http", "headers": []})
    nonces = set()
    for _ in range(2):
        response = pages.page(request, "dashboard_page.html", title="Dashboard")
        policy = response.headers["content-security-policy"]
        nonce = re.search(r"'nonce-([^']+)'", policy)[1]
        nonces.add(nonce)
        html = response.body.decode()
        assert html.count(f'nonce="{nonce}"') == 2
        assert not re.search(r"\son(load|error)=", html)
        assert "'unsafe-inline'" not in re.search(r"script-src [^;]+", policy)[0]
    assert len(nonces) == 2


def test_swagger_bootstrap_matches_caddy_policy():
    # A FastAPI upgrade can change the generated script even if the URL stays the same.
    docs = get_swagger_ui_html(openapi_url="/api/openapi.json", title="Seenmesh API - Swagger UI",
                               oauth2_redirect_url="/docs/oauth2-redirect")
    script = re.search(rb"<script>(.*?)</script>", docs.body, re.S)[1]
    digest = base64.b64encode(hashlib.sha256(script).digest()).decode()
    caddyfile = Path(__file__).resolve().parents[2] / "frontend" / "Caddyfile"
    if not caddyfile.exists():
        pytest.skip("The backend-only image does not include the frontend Caddyfile")
    assert f"'sha256-{digest}'" in caddyfile.read_text()
