"""A saved design must stay reachable when FORGE's rules get stricter: every way in shows it, reports what is
wrong as a failed check, and lets the owner correct it. The designs were accepted before 2026-12-08 and are
stored here directly, as they are in an existing database."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from forge import db
from forge.api import app
from forge.engine import build_design
from forge.spec import default_spec
from forge.systems import examples
from forge.systems.build import assemble
from forge.templates import TEMPLATES

ME = {"X-Forge-Client": "saved-0123456789abcdef"}
HEX = {"bore_type": "hex"}
# part type, parameters, the check that fails, one corrected dimension
OLD = [
    ("mounting_plate", {"corner_radius": 25.0}, "edge", {"corner_radius": 6.0}),
    ("enclosure", {"corner_radius": 22.0}, "boss", {"corner_radius": 6.0}),
    ("wheel", {**HEX, "bore_clearance": 0.1, "bore_diameter": 14.9, "hub_diameter": 19.0}, "hub_wall", {"hub_diameter": 22.0}),
    ("timing_pulley", {**HEX, "teeth": 48, "bore_diameter": 23.85, "hub_diameter": 0.0, "set_screws": 0}, "root_wall", {"bore_diameter": 18.0}),
    ("spur_gear", {**HEX, "teeth": 24, "module": 2.0, "bore_diameter": 33.0, "hub_diameter": 0.0}, "rim", {"bore_diameter": 25.0}),
    ("spur_gear", {**HEX, "teeth": 40, "module": 2.0, "bore_diameter": 31.0, "hub_diameter": 34.0}, "hex_bore", {"hub_diameter": 42.0}),
    ("gear_pair", {"pinion_bore_type": "hex", "module": 2.0, "pinion_teeth": 24, "gear_teeth": 40, "pinion_bore": 33.0}, "hex_bore", {"pinion_bore": 25.0}),
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def stored(tid, params, *later):
    s = default_spec(tid)
    s["params"].update(params)
    p = db.create_project("Old design", ME["X-Forge-Client"])
    versions = [db.add_version(p["id"], x, None, "v", "manual", None) for x in (s, *later)]
    return p["id"], s, versions


def status(build, cid):
    return next(c["status"] for c in build["analysis"]["checks"] if c["id"] == cid)


def ok(r):
    assert r.status_code == 200, r.text[:400]
    return r


@pytest.mark.parametrize("tid, params, cid, fix", OLD, ids=[f"{o[0]}.{o[2]}" for o in OLD])
def test_a_saved_project_opens_and_can_be_corrected(client, tid, params, cid, fix):
    pid, s, _ = stored(tid, params)
    b = ok(client.get(f"/api/projects/{pid}/build", headers=ME)).json()["build"]
    assert status(b, cid) == "fail"
    ok(client.get(f"/api/projects/{pid}/thumbnail", headers=ME))
    new = {**s, "params": {**s["params"], **fix}}
    r = ok(client.post(f"/api/projects/{pid}/versions", json={"spec": new, "message": "corrected"}, headers=ME)).json()
    assert status(r["build"], cid) == "pass"


def test_an_old_version_opens_and_can_be_restored(client):
    tid, params, cid, _ = OLD[0]
    pid, _, (v1, v2) = stored(tid, params, default_spec(tid))
    assert status(ok(client.get(f"/api/projects/{pid}/build?version_id={v1['id']}", headers=ME)).json()["build"], cid) == "fail"
    assert status(ok(client.post(f"/api/projects/{pid}/head", json={"version_id": v1["id"]}, headers=ME)).json()["build"], cid) == "fail"
    ok(client.post(f"/api/projects/{pid}/head", json={"version_id": v2["id"]}, headers=ME))
    assert ok(client.post(f"/api/projects/{pid}/restore/{v1['id']}", headers=ME)).json()["version"]["number"] == 3


def test_a_share_link_opens_downloads_and_copies(client):
    tid, params, cid, _ = OLD[0]
    pid, _, _ = stored(tid, params)
    token = ok(client.post(f"/api/projects/{pid}/share", headers=ME)).json()["token"]
    s = ok(client.get(f"/api/share/{token}")).json()["spec"]
    assert status(ok(client.post("/api/build", json={"spec": s})).json(), cid) == "fail"   # what the page does
    ok(client.post("/api/export/step", json={"spec": s}))
    ok(client.post("/api/projects", json={"spec": s}, headers=ME))                         # "Open a copy"


def test_an_mcp_link_opens_and_downloads(client):
    tid, params, cid, fix = OLD[2]
    s = default_spec(tid)
    s["params"].update(params)

    def call(name, args):
        res = ok(client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})).json()["result"]
        return json.loads(res["content"][0]["text"])

    saved = call("save_design", {"spec": s})
    assert saved["ok"], saved
    token = re.search(r"/s/([\w-]+)$", saved["view_url"]).group(1)
    shared = ok(client.get(f"/api/share/{token}")).json()["spec"]
    assert status(ok(client.post("/api/build", json={"spec": shared})).json(), cid) == "fail"
    for url in (saved["downloads"]["step"], saved["downloads"]["stl"]):
        ok(client.get(url[url.index("/api/"):]))
    fixed = call("build_part", {"spec": {**shared, "params": {**shared["params"], **fix}}})
    assert fixed["ok"] and {c["id"]: c["status"] for c in fixed["checks"]}[cid] == "pass"


@pytest.mark.parametrize("tid", list(TEMPLATES))
def test_no_default_is_refused_or_fails_these_checks(tid):
    """The start-screen prompts and suggestion chips are covered by test_parser_corpus.py."""
    b = build_design(default_spec(tid))
    assert not {c["id"] for c in b["analysis"]["checks"] if c["status"] == "fail"} & {o[2] for o in OLD}


@pytest.mark.parametrize("make", [examples.robot_chassis, examples.motor_stand, examples.gear_reduction, examples.gripper])
def test_no_part_of_an_example_system_is_refused(make):
    assert assemble(make()).parts
