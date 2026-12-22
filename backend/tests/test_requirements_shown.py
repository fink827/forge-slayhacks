"""Where a project's requirements show up outside its tab: the share link, the PDF and the MCP tool
save_design. Each shows the checker's rows for exactly the version it is about."""
import io
import json

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from forge.api import _bucket, app
from forge.spec import default_spec

H = {"X-Forge-Client": "shown777-1111-2222-3333-444444444444"}


def block(**params):
    s = default_spec("custom")
    s["material"] = "pla"
    s["params"].update({"length": 40.0, "width": 20.0, "height": 10.0, **params})
    return s


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def project(client, req, spec=None):
    r = client.post("/api/projects", json={"spec": spec or default_spec("bracket")}, headers=H)
    assert r.status_code == 200, r.text
    p = r.json()["project"]
    r = client.put(f"/api/projects/{p['id']}/requirements", json={"requirements": req}, headers=H)
    assert r.status_code == 200, r.text
    return p


def share(client, pid):
    return client.post(f"/api/projects/{pid}/share", headers=H).json()["token"]


def shown(client, token):
    r = client.get(f"/api/share/{token}/requirements")
    assert r.status_code == 200, r.text
    return r.json()


def status(c):
    return {r["requirement"]: r["passed"] for r in c["results"]}


def pdf(client, p, vid):
    r = client.get(f"/api/projects/{p['id']}/versions/{vid}/export/pdf", headers=H)
    assert r.status_code == 200, r.text
    return "".join(g.get_textpage().get_text_range() for g in pdfium.PdfDocument(io.BytesIO(r.content)))


def test_a_link_shows_the_requirements_it_was_made_with(client):
    p = project(client, {"max_mass_g": 1, "min_mass_g": 0.1})
    t = share(client, p["id"])
    assert client.get(f"/api/share/{t}").json()["has_requirements"] is True
    c = shown(client, t)
    assert status(c) == {"max_mass_g": False, "min_mass_g": True} and (c["met"], c["total"], c["version"]) == (1, 2, 1)
    assert set(c) == {"results", "met", "total", "unchecked", "passed", "error", "errors", "version"}  # no text, no ids
    # an edit reaches the link only when the owner shares again
    client.put(f"/api/projects/{p['id']}/requirements", json={"requirements": {"max_mass_g": 5000}}, headers=H)
    assert status(shown(client, t)) == {"max_mass_g": False, "min_mass_g": True}
    assert share(client, p["id"]) == t and status(shown(client, t)) == {"max_mass_g": True}
    client.put(f"/api/projects/{p['id']}/requirements", json={"requirements": {}}, headers=H)
    share(client, p["id"])
    assert "has_requirements" not in client.get(f"/api/share/{t}").json()
    assert client.get(f"/api/share/{t}/requirements").status_code == 404
    client.delete(f"/api/projects/{p['id']}/share", headers=H)
    assert client.get(f"/api/share/{t}/requirements").status_code == 404
    assert client.get("/api/share/no/requirements").status_code == 404
    assert _bucket("GET", f"/api/share/{t}/requirements") == "cad"


def test_a_load_is_shown_only_for_the_version_it_was_run_on(client):
    p = project(client, {"load": {"force_n": 20, "min_safety_factor": 2}})
    v1, t1 = p["head_version_id"], share(client, p["id"])
    c = shown(client, t1)  # a visitor does not start an analysis
    assert status(c) == {"load.min_safety_factor": None} and c["unchecked"] == 1 and not c["passed"]
    assert "0 of 1 met, 1 not checked, checked on version 1" in pdf(client, p, v1)
    ran = client.post(f"/api/projects/{p['id']}/requirements/check", json={"run_load": True}, headers=H).json()
    measured = ran["results"][0]["measured"]
    assert measured and shown(client, t1)["results"][0]["measured"] == measured
    spec = json.loads(json.dumps(p["versions"][0]["spec"]))
    spec["params"]["thickness"] += 1
    r = client.post(f"/api/projects/{p['id']}/versions", json={"spec": spec, "message": "thicker"}, headers=H)
    assert r.status_code == 200, r.text
    v2 = r.json()["project"]["head_version_id"]
    c2 = shown(client, share(client, p["id"]))
    assert c2["version"] == 2 and c2["results"][0]["measured"] is None and "earlier" not in c2
    one, two = pdf(client, p, v1), pdf(client, p, v2)
    assert "checked on version 1" in one and "Safety factor under load" in one and measured in one.split("Requirements:")[1]
    assert "0 of 1 met, 1 not checked, checked on version 2" in two and "NOT CHECKED" in two


def test_a_pdf_without_requirements_has_no_table(client):
    r = client.post("/api/projects", json={"template": "standoff"}, headers=H).json()["project"]
    assert "Requirements" not in pdf(client, r, r["head_version_id"])


def call(client, name, args):
    r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    res = r.json()["result"]
    return res["isError"], json.loads(res["content"][0]["text"])


def test_save_design_carries_its_requirements(client):
    err, s = call(client, "save_design", {"spec": default_spec("bracket"), "requirements": {
        "max_mass_g": 1, "load": {"force_n": 20, "min_safety_factor": 0.1}}})
    assert not err and s["saved"], s  # saved although one is not met, and it says so
    assert s["requirements"]["passed"] is False and (s["requirements"]["met"], s["requirements"]["total"]) == (1, 2)
    c = shown(client, s["view_url"].rsplit("/s/", 1)[1])
    assert status(c) == {"max_mass_g": False, "load.min_safety_factor": True}
    assert {r["requirement"]: r["measured"] for r in c["results"]} == {r["requirement"]: r["measured"] for r in s["requirements"]["results"]}


@pytest.mark.parametrize("bad", [{"max_mas_g": 5}, "light", [], {"checks_pass": ["no_such_check"]}])
def test_save_design_refuses_requirements_it_can_not_check_and_saves_nothing(client, bad):
    from forge import db

    def n():
        with db.conn() as c:
            return c.execute("SELECT COUNT(*) FROM shares").fetchone()[0]
    before = n()
    err, s = call(client, "save_design", {"spec": block(), "requirements": bad})
    assert err and not s["ok"] and n() == before


def test_links_from_before_this_open_without_requirements(tmp_path, monkeypatch):
    import sqlite3

    from forge import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "old.db"))
    db.init()
    pid = db.create_project("old")["id"]
    vid = db.add_version(pid, block(), None, "", "user", None)["id"]
    c = sqlite3.connect(db.DB_PATH)
    c.execute("ALTER TABLE shares DROP COLUMN requirements_json")
    c.execute("INSERT INTO shares VALUES ('oldoldoldoldoldold', ?, ?, 1.0)", (pid, vid))
    c.commit()
    c.close()
    db.init()
    db.init()
    assert set(db.get_share("oldoldoldoldoldold")) == {"name", "version", "spec", "shared_at"}
    assert db.share_requirements("oldoldoldoldoldold") is None


def test_the_app_agent_is_not_offered_requirements_to_save():
    import asyncio
    import threading

    from forge.design_agent import LocalTools
    from forge.routes import mcp

    async def go():
        t = LocalTools(asyncio.get_running_loop(), threading.Event())
        return await asyncio.to_thread(t.rpc, "tools/list")
    tool = next(t for t in asyncio.run(go())["tools"] if t["name"] == "save_design")
    assert set(tool["inputSchema"]["properties"]) == {"spec", "name"} and "requirements" not in tool["description"]
    full = next(t for t in mcp.TOOLS if t["name"] == "save_design")
    assert "requirements" in full["inputSchema"]["properties"]
