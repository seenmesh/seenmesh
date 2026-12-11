import json

from starlette.requests import Request

from app.identity import pages


def test_directory_pages_preload_only_their_static_import_graph(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "src/login.tsx": {"file": "assets/login.js", "imports": ["shared"]},
        "index.html": {"file": "assets/dashboard.js", "imports": ["shared"], "dynamicImports": ["src/login.tsx"]},
        "shared": {"file": "assets/shared.js", "css": ["assets/shared.css"], "imports": ["vendor"]},
        "vendor": {"file": "assets/vendor.js", "css": ["assets/shared.css"]},
    }))
    monkeypatch.setattr(pages, "MANIFEST", manifest)
    request = Request({"type": "http", "headers": []})
    login = pages.page(request, "auth.html", target="/dashboard", alternate="/signup").body
    personal = pages.page(request, "personal.html", title="Notifications", user={}, account={}).body
    for html in (login, personal):
        assert b"/assets/manifest.json" not in html
        assert html.count(b'href="/assets/shared.css"') == 1
        assert b'href="/assets/vendor.js"' in html
    assert b'href="/assets/login.js"' in login and b"/assets/dashboard.js" not in login
    assert b'href="/assets/dashboard.js"' in personal and b"/assets/login.js" not in personal


def test_separately_deployed_frontend_uses_web_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "MANIFEST", tmp_path / "missing.json")
    request = Request({"type": "http", "headers": []})
    html = pages.page(request, "auth.html", target="/dashboard", alternate="/signup").body
    assert b"fetch('/assets/manifest.json')" in html
    assert b"src/login.tsx" in html
