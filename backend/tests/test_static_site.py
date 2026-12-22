"""The desktop app's single-port mode: the backend serves the exported frontend itself
(forge/static_site.py, used when FORGE_STATIC_DIR is set by desktop/launcher.py)."""
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from forge import static_site


def _site(tmp_path):
    for rel, text in {"index.html": "<html>home</html>", "s/_/index.html": "<html>share</html>",
                      "404.html": "<html>missing</html>", "_next/static/app.js": "console.log(1)"}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


def _client(root):
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    static_site.mount(app, root)
    return TestClient(app)


def test_pages_api_and_share_links_on_one_port(tmp_path):
    c = _client(_site(tmp_path))
    assert c.get("/").text == "<html>home</html>"
    assert c.get("/_next/static/app.js").text == "console.log(1)"
    # every share token gets the one static share page (it reads the token from the address)
    for path in ("/s/abc123", "/s/abc123/", "/s/_/"):
        r = c.get(path)
        assert r.status_code == 200 and r.text == "<html>share</html>", path
    # the API keeps working and unknown API paths stay JSON 404s instead of becoming pages
    assert c.get("/api/health").json() == {"status": "ok"}
    r = c.get("/api/no-such-route")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    # a page that doesn't exist gets the exported 404 page with a 404 status
    r = c.get("/no-such-page")
    assert r.status_code == 404 and "missing" in r.text


def test_refuses_a_folder_that_is_not_an_exported_frontend(tmp_path):
    with pytest.raises(RuntimeError, match="FORGE_DESKTOP=1"):
        static_site.mount(FastAPI(), str(tmp_path))
    os.makedirs(tmp_path / "s" / "_")
    (tmp_path / "index.html").write_text("x")
    with pytest.raises(RuntimeError):  # the share page is missing
        static_site.mount(FastAPI(), str(tmp_path))


def test_single_workspace_mode_gives_every_browser_the_same_projects(monkeypatch):
    from forge.routes import common

    browser_a, browser_b = "a" * 32, "b" * 32
    assert common.client_id(browser_a) == browser_a  # the website: one workspace per browser
    assert common.client_id(None) == "local"
    monkeypatch.setattr(common, "SINGLE_WORKSPACE", True)  # the desktop app (launcher sets it)
    assert common.client_id(browser_a) == common.client_id(browser_b) == common.client_id(None) == "local"
