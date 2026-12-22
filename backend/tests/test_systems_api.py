"""FORGE Systems through the HTTP API and the worker pool."""
import base64
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app

client = TestClient(app)


@pytest.fixture(scope="module")
def spec():
    r = client.get("/api/systems/examples")
    assert r.status_code == 200
    return r.json()["examples"][0]["spec"]


def test_library_lists_sources():
    items = client.get("/api/systems/library").json()["items"]
    assert {i["id"] for i in items} >= {"nema17", "bearing_608"} and all(i["source"] for i in items)


def test_build_returns_meshes_checks_and_a_bom(spec):
    r = client.post("/api/systems/build", json={"spec": spec})
    assert r.status_code == 200, r.text
    b = r.json()
    assert [c["id"] for c in b["checks"]] == ["mates", "interference", "fasteners", "ground", "coupling", "stability", "drive",
                                              "retention", "flat_torque"]
    # eng-fix 2026-12-14: the one row that does not pass is the new one, the wheels' printed flats at twice the holding torque
    assert {c["id"]: c["status"] for c in b["checks"] if c["status"] != "pass"} == {"flat_torque": "warn"}
    assert len(b["components"]) == 27 and len(b["explode"]) == 27
    # the meshes are where the solids are: together they span the measured bounding box
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for c in b["components"]:
        P = np.frombuffer(base64.b64decode(c["mesh"]["positions"]), dtype=np.float32).reshape(-1, 3)
        lo, hi = np.minimum(lo, P.min(0)), np.maximum(hi, P.max(0))
    assert np.allclose(lo, b["bbox"]["min"], atol=0.05) and np.allclose(hi, b["bbox"]["max"], atol=0.05)
    bom = {r["part"]: r for r in b["bom"]}
    assert bom["Motor bracket"]["qty"] == 2 and bom["Wheel"]["qty"] == 2 and bom["Deck"]["process"] == "3D print"
    assert bom["ISO 4762 M3×8"]["qty"] == 8 and bom["ISO 4762 M3×10"]["qty"] == 4 and bom["ISO 4762 M3×12"]["qty"] == 2
    motor = next(r for r in b["bom"] if r["part"].startswith("StepperOnline 17HS19-2004S1"))
    assert motor["qty"] == 2 and motor["mass_g"] == 390.0 and "DWG A0842" in motor["source"]
    assert bom["ISO 4762 M3×8"]["mass_g"] is None        # a screw's mass is not on record
    assert sum(r["qty"] for r in b["bom"]) == len(b["parts"]) == 25
    assert [r["item"] for r in b["bom"]] == list(range(1, len(b["bom"]) + 1))


def test_change_accepts_and_refuses(spec):
    r = client.post("/api/systems/change", json={"spec": spec, "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]})
    ok = r.json()
    assert r.status_code == 200 and ok["ok"] and ok["build"]["checks"]
    assert {c["ref"] for c in ok["changed"]} == {"wheel_l.diameter", "wheel_r.diameter", "skid_front.height", "skid_rear.height"}
    bad = client.post("/api/systems/change", json={"spec": spec, "edits": [{"part": "deck", "param": "width", "value": 84}]}).json()
    assert not bad["ok"] and bad["build"] is None and "Interference" in bad["errors"][0]
    assert bad["spec"]["parts"][0]["params"]["width"] == 120
    # where: the parts of the clashing pairs in the refused build; none where the checks pass
    assert {"motor_l", "motor_r", "bracket_l", "bracket_r"} <= set(bad["error_parts"]) and "deck" not in bad["error_parts"]
    assert ok["error_parts"] == []
    geo = {c["id"]: c for c in ok["build"]["checks"]}
    assert geo["mates"]["parts"] == geo["interference"]["parts"] == geo["fasteners"]["parts"] == []


def test_invalid_systems_are_plain_errors(spec):
    broken = json.loads(json.dumps(spec))
    broken["links"].append({"set": "deck.thickness", "to": "skid_front.height"})  # a circle through the skid's link
    r = client.post("/api/systems/build", json={"spec": broken})
    assert r.status_code == 422 and "circle" in " ".join(r.json()["errors"])
    r = client.post("/api/systems/build", json={"spec": {"kind": "system", "parts": [{"id": "a", "hardware": "nope"}]}})
    assert r.status_code == 422 and "not in the hardware library" in " ".join(r.json()["errors"])
    r = client.post("/api/systems/build", json={"spec": {"kind": "system", "parts": []}})
    assert r.status_code == 422


def test_exports_carry_their_read_back_report(spec):
    r = client.post("/api/systems/export/assembly/step", json={"spec": spec})
    rep = json.loads(r.headers["x-forge-verification"])
    assert r.status_code == 200 and rep["ok"] and rep["solids_read"] == 27 and r.content.startswith(b"ISO-10303-21;")
    r = client.post("/api/systems/export/part/stl?part=bracket_l", json={"spec": spec})
    rep = json.loads(r.headers["x-forge-verification"])
    assert r.status_code == 200 and rep["watertight"] and "bracket_l.stl" in r.headers["content-disposition"]
    assert client.post("/api/systems/export/part/stl?part=motor_l", json={"spec": spec}).status_code == 422
    assert client.post("/api/systems/export/assembly/stl", json={"spec": spec}).status_code == 422


def test_the_single_part_api_is_untouched():
    from forge.spec import default_spec

    r = client.post("/api/build", json={"spec": default_spec("wheel")})
    assert r.status_code == 200 and r.json()["components"][0]["name"] == "Wheel"


def test_the_build_package_is_a_zip_that_was_read_back(spec):
    import io
    import zipfile

    r = client.post("/api/systems/export/package/zip", json={"spec": spec})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    rep = json.loads(r.headers["x-forge-verification"])
    assert rep["ok"] and rep["zip_reads_back"] and all(f["verified"] is not False for f in rep["files"])
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "assembly.step" in names and "VALIDATION.md" in names and "parts/deck.stl" in names


# ------------------------------------------------------------------ saved systems
A, B = {"X-Forge-Client": "a" * 32}, {"X-Forge-Client": "b" * 32}


def test_a_feature_that_follows_another_part_still_does_after_a_build_a_save_and_a_change():
    """The page edits and stores the spec a build returned. With the features evaluated in it, the
    gear reduction's shaft kept its old collar and this edit was refused: gear and shaft overlapped."""
    src = next(e for e in client.get("/api/systems/examples").json()["examples"] if e["id"] == "gear_reduction")["spec"]
    rules = [p.get("features", []) for p in src["parts"]]
    assert "gear.face_width" in json.dumps(rules)
    r = client.post("/api/systems/saved", json={"spec": client.post("/api/systems/build", json={"spec": src}).json()["spec"]}, headers=A).json()
    sid = r["system"]["id"]
    ch = client.post("/api/systems/change", headers=A, json={"spec": r["build"]["spec"], "system_id": sid,
                     "edits": [{"part": "pinion", "param": "face_width", "value": 11}]}).json()
    assert ch["ok"], ch["errors"]
    moved = {c["ref"]: (c["before"], c["after"]) for c in ch["changed"]}
    # the gear is 1 mm wider about the same middle: its near face, where the shaft's flat starts, comes 0.5 mm closer
    assert moved["gear.face_width"] == (8.0, 9.0) and moved["shaft.feature 1.depth"] == pytest.approx((34.0, 34.5))
    again = client.get(f"/api/systems/saved/{sid}", headers=A).json()["build"]
    token = client.post(f"/api/systems/saved/{sid}/share", headers=A).json()["token"]
    for spec in (ch["spec"], ch["build"]["spec"], again["spec"], client.get(f"/api/systems/share/{token}").json()["build"]["spec"]):
        assert [p["features"] for p in spec["parts"]] == rules
    client.delete(f"/api/systems/saved/{sid}", headers=A)


def test_a_system_is_saved_changed_reopened_and_private_to_its_browser(spec):
    r = client.post("/api/systems/saved", json={"spec": spec}, headers=A)
    assert r.status_code == 200, r.text
    sid = r.json()["system"]["id"]
    assert r.json()["system"]["version"] == 1 and r.json()["system"]["summary"]["parts"] == 25
    assert sid in [s["id"] for s in client.get("/api/systems/saved", headers=A).json()["systems"]]
    assert client.get("/api/systems/saved", headers=B).json()["systems"] == []
    assert client.get(f"/api/systems/saved/{sid}", headers=B).status_code == 404
    # an accepted change is stored as the next version; a refused one is not
    ok = client.post("/api/systems/change", headers=A, json={"spec": r.json()["build"]["spec"], "system_id": sid,
                     "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]}).json()
    assert ok["ok"] and ok["system"]["version"] == 2 and "wheel_l.diameter" in ok["system"]["versions"][0]["message"]
    bad = client.post("/api/systems/change", headers=A, json={"spec": ok["spec"], "system_id": sid,
                      "edits": [{"part": "deck", "param": "width", "value": 40}]}).json()
    assert not bad["ok"] and "system" not in bad
    assert client.post("/api/systems/change", headers=B, json={"spec": ok["spec"], "system_id": sid,
                       "edits": [{"part": "deck", "param": "width", "value": 130}]}).status_code == 404
    again = client.get(f"/api/systems/saved/{sid}", headers=A).json()
    assert again["system"]["version"] == 2 and again["build"]["bbox"]["size"][2] == pytest.approx(100.0)
    first = client.get(f"/api/systems/saved/{sid}?version=1", headers=A).json()
    assert first["build"]["bbox"]["size"][2] == pytest.approx(90.0)
    # a share link shows the system to anyone, and nothing after it is withdrawn
    token = client.post(f"/api/systems/saved/{sid}/share", headers=A).json()["token"]
    assert len(token) >= 20 and client.post(f"/api/systems/saved/{sid}/share", headers=A).json()["token"] == token
    assert client.post(f"/api/systems/saved/{sid}/share", headers=B).status_code == 404
    seen = client.get(f"/api/systems/share/{token}").json()
    assert seen["name"] == "Two-wheel robot base" and len(seen["build"]["components"]) == 27 and "system" not in seen
    assert client.delete(f"/api/systems/saved/{sid}/share", headers=A).status_code == 200
    assert client.get(f"/api/systems/share/{token}").status_code == 404
    assert client.delete(f"/api/systems/saved/{sid}", headers=B).status_code == 404
    assert client.delete(f"/api/systems/saved/{sid}", headers=A).status_code == 200
    assert client.get(f"/api/systems/saved/{sid}", headers=A).status_code == 404


def test_a_system_with_a_failing_check_is_saved_as_failing(spec):
    """Work in progress can be kept, but its summary says what the server measured."""
    bad = json.loads(json.dumps(spec))
    bad["parts"][0]["params"]["width"] = 40
    r = client.post("/api/systems/saved", json={"spec": bad}, headers=A)
    assert r.status_code == 200, r.text
    assert r.json()["system"]["summary"]["checks"]["interference"] == "fail"
    client.delete(f"/api/systems/saved/{r.json()['system']['id']}", headers=A)
