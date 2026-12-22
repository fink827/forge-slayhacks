"""End-to-end hackathon demo flow through the real HTTP API (no mocks, no canned responses)."""
import json

import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.engine import is_watertight, mesh_signed_volume, read_stl


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["cad"] == "ok" and h["db"] == "ok"
    assert h["llm"]["mode"] == "byok" and not h["llm"]["configured"]


def test_health_says_when_designs_cannot_be_saved(client, tmp_path, monkeypatch):
    """A database the server can read but not write (a volume owned by another user) must show in
    health: on 2026-12-05 the live site served every page and failed every save, and health said ok."""
    import os
    import shutil

    from forge import db
    ro = tmp_path / "ro"
    ro.mkdir()
    shutil.copy(db.DB_PATH, ro / "forge.db")
    os.chmod(ro / "forge.db", 0o444)
    os.chmod(ro, 0o555)
    monkeypatch.setattr(db, "DB_PATH", str(ro / "forge.db"))
    monkeypatch.setattr(db, "_write_probe", None)
    try:
        h = client.get("/api/health").json()
        assert h["status"] == "degraded" and h["cad"] == "ok"
        assert h["db"].startswith("error:") and "readonly" in h["db"]
        r = client.post("/api/projects", json={}, headers={"X-Forge-Client": "c" * 16})
        assert r.status_code == 503 and "Nothing was saved" in r.json()["detail"]
    finally:
        os.chmod(ro, 0o755)
        monkeypatch.setattr(db, "_write_probe", None)


def test_full_demo(client, tmp_path):
    p = client.post("/api/projects", json={}).json()["project"]
    pid = p["id"]

    # Step 1-2: natural language → real CAD
    r = client.post(f"/api/projects/{pid}/chat", json={"message":
        "Design a 3D-printable 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped motor shaft "
        "hole and a recessed groove for a rubber tire."}).json()
    b = r["build"]
    assert b, r
    sp = b["spec"]["params"]
    assert b["spec"]["template"] == "wheel"
    assert sp["diameter"] == 65 and sp["width"] == 15 and sp["bore_diameter"] == 4
    assert sp["bore_type"] == "d_shaft" and sp["tire_groove"] is True
    size = b["analysis"]["totals"]["bbox_size"]
    assert abs(size[0] - 65) < 0.05 and abs(size[2] - 15) < 0.05
    v1_volume = b["analysis"]["totals"]["volume_mm3"]

    # Step 3-4: conversational edits preserve the shaft interface
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "Make the wheel 20% wider and add traction grooves."}).json()
    b2 = r["build"]
    assert b2, r
    p2 = b2["spec"]["params"]
    assert p2["width"] == pytest.approx(18.0)
    assert p2["traction_grooves"] > 0
    assert p2["bore_type"] == "d_shaft" and p2["bore_diameter"] == 4 and p2["flat_depth"] == sp["flat_depth"]
    assert abs(b2["analysis"]["totals"]["bbox_size"][2] - 18) < 0.05
    assert {c["param"] for c in r["reply"]["meta"]["changes"]} >= {"width", "traction_grooves"}

    # Step 5: real measurements
    a = b2["analysis"]
    assert a["totals"]["volume_mm3"] > v1_volume  # wider wheel has more material
    assert a["totals"]["mass_g"] == pytest.approx(a["totals"]["volume_mm3"] * 1.24 / 1000, rel=1e-6)

    # Step 6: exports are real and verified
    vid = r["version"]["id"]
    stl = client.get(f"/api/projects/{pid}/versions/{vid}/export/stl")
    assert stl.status_code == 200
    ver = json.loads(stl.headers["x-forge-verification"])
    assert ver["ok"] and ver["watertight"]
    f = tmp_path / "w.stl"
    f.write_bytes(stl.content)
    P, I = read_stl(str(f))
    assert is_watertight(I)
    assert mesh_signed_volume(P, I) == pytest.approx(a["totals"]["volume_mm3"], rel=0.005)

    step = client.get(f"/api/projects/{pid}/versions/{vid}/export/step")
    assert step.status_code == 200 and b"ISO-10303-21" in step.content[:200]
    assert json.loads(step.headers["x-forge-verification"])["ok"]

    for fmt, magic in (("3mf", b"PK"), ("pdf", b"%PDF"), ("json", b"{"), ("bom", b"item")):
        x = client.get(f"/api/projects/{pid}/versions/{vid}/export/{fmt}")
        assert x.status_code == 200 and x.content[:4].startswith(magic[:4]), fmt

    # Save & reopen
    proj = client.get(f"/api/projects/{pid}").json()
    assert len(proj["versions"]) == 2 and proj["head_version_id"] == vid
    reb = client.get(f"/api/projects/{pid}/build").json()["build"]
    assert reb["spec_hash"] == b2["spec_hash"]

    # Version restore
    v1 = proj["versions"][0]["id"]
    rr = client.post(f"/api/projects/{pid}/restore/{v1}").json()
    assert rr["build"]["spec"]["params"]["width"] == 15


def test_invalid_change_rejected_without_new_version(client):
    pid = client.post("/api/projects", json={"template": "wheel"}).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "Change the shaft hole to 30 mm"}).json()
    assert r["build"] is None and r["reply"]["meta"].get("errors")
    assert len(client.get(f"/api/projects/{pid}").json()["versions"]) == 1


def test_unsupported_request_is_explained(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "Design a turbofan jet engine"}).json()
    assert r["build"] is None and r["reply"]["meta"]["action"] == "unsupported"


def test_bad_spec_rejected(client):
    r = client.post("/api/build", json={"spec": {"template": "wheel", "params": {"diameter": -5}}})
    assert r.status_code == 422
    r = client.post("/api/build", json={"spec": {"template": "rm -rf", "params": {}}})
    assert r.status_code == 422
    r = client.post("/api/build", json={"spec": {"template": "wheel", "params": {"evil": "__import__('os')"}}})
    assert r.status_code == 422


@pytest.mark.parametrize("tid", ["wheel", "bracket", "enclosure", "spur_gear", "shaft_coupler", "mounting_plate", "gear_pair", "custom"])
def test_every_template_exports(client, tid):
    tpl = next(t for t in client.get("/api/templates").json() if t["id"] == tid)
    spec = tpl["default_spec"]
    for fmt in ("stl", "step"):
        r = client.post(f"/api/export/{fmt}", json={"spec": spec})
        assert r.status_code == 200, r.text
        assert json.loads(r.headers["x-forge-verification"])["ok"]
