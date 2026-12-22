"""Findings 1, 2, 5 and 6 of the release review (2026-12-08), each written as a test before the code changed."""
import copy
import json
import time

import pytest
from fastapi.testclient import TestClient

from forge import db
from forge.api import app
from forge.systems import examples, package, store
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec
from test_systems_review3 import _block, _grooved, _high_skids

ME = {"X-Forge-Client": "rel2-0123456789abcdef"}
client = TestClient(app)


def _check(b, cid):
    return next(c for c in b.checks if c["id"] == cid)


# ---------------------------------------------------------------- 1: what the release refuses or fails must still open
def _twice():
    s = examples.robot_chassis()
    s["duty"]["drives"] = s["duty"]["drives"] * 2         # what the release before accepted and stored
    return s


def _turned():
    s = examples.robot_chassis()
    s["mates"].append(dict(next(m for m in s["mates"] if m["b"] == "wheel_l.bore"), angle=90))
    return s


def _blocked():
    s = _grooved()
    _block(s, "deck", (44.5, 0, 0), "wheel_l")
    return s


# a system saved before the stricter rules, the check that now fails, and one way to correct it
OLD = [("drives", _twice, "drive", lambda s: s["duty"].update(drives=s["duty"]["drives"][:2])),
       ("skids", lambda: _high_skids("3"), "stability", lambda s: next(p for p in s["parts"] if p["id"] == "wheel_l")["params"].update(diameter=90)),
       ("d_shaft", _turned, "mates", lambda s: s["mates"].pop()),
       ("turning", _blocked, "interference", lambda s: (s["parts"].pop(), s["mates"].pop()))]


def _stored(spec: dict) -> str:
    """Into the database as an earlier release stored it: without building it now."""
    sid, now, text = db._uid(), time.time(), json.dumps(spec)
    with store._conn() as c:
        c.execute("INSERT INTO systems (id, owner, name, spec_json, summary_json, version, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,1,?,?)", (sid, ME["X-Forge-Client"], spec["name"], text, "{}", now, now))
        c.execute("INSERT INTO system_versions VALUES (?,?,?,?,?)", (sid, 1, text, "Saved", now))
    return sid


def _ok(r):
    assert r.status_code == 200, r.text[:400]
    return r.json()


def _status(build, cid):
    return next(c["status"] for c in build["checks"] if c["id"] == cid)


@pytest.mark.parametrize("make, cid, fix", [o[1:] for o in OLD], ids=[o[0] for o in OLD])
def test_a_saved_system_opens_shows_what_is_wrong_and_can_be_corrected(make, cid, fix):
    spec = make()
    sid = _stored(spec)
    for url in (f"/api/systems/saved/{sid}", f"/api/systems/saved/{sid}?version=1"):
        assert _status(_ok(client.get(url, headers=ME))["build"], cid) == "fail"
    token = _ok(client.post(f"/api/systems/saved/{sid}/share", headers=ME))["token"]
    assert _status(_ok(client.get(f"/api/systems/share/{token}"))["build"], cid) == "fail"
    fixed = copy.deepcopy(spec)
    fix(fixed)
    r = _ok(client.put(f"/api/systems/saved/{sid}", headers=ME, json={"spec": fixed, "message": "corrected", "base_version": 1}))
    assert r["system"]["version"] == 2 and _status(r["build"], cid) == "pass"
    client.delete(f"/api/systems/saved/{sid}", headers=ME)


def test_drives_named_twice_withhold_every_drive_result():
    b = assemble(_twice())
    c = _check(b, "drive")
    assert c["status"] == "fail" and c in b.failing and "motor_l, motor_r, wheel_l, wheel_r are each in more than one drive" in c["detail"]
    assert {_check(b, x)["status"] for x in ("ground", "coupling", "stability")} == {"unknown"}
    assert "drive" not in b.duty and "withheld" in b.duty
    assert SystemSpec(**_twice()).model_dump()["duty"]["drives"] == _twice()["duty"]["drives"]     # stored as it was


# ---------------------------------------------------------------- 2: the key's straight way in
def _tyres():
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p["id"] in ("wheel_l", "wheel_r"):
            p["params"].update(tire_groove=True, include_tire=True)
    return s


def _guard():
    """A 12 × 12 × 4 mm block on the deck, clear of every part, in the left wheel's key path (the review's reproduction)."""
    s = examples.robot_chassis()
    s["parts"].append({"id": "guard", "template": "custom", "material": "petg", "params": {"length": 12, "width": 12, "height": 4}})
    s["mates"].append({"a": "deck.top", "b": "guard.top", "kind": "align", "dx": 0, "dy": 74.5, "offset": -16.85})
    return s


def _steps(b):
    return [x for x in package._assembly_md(b, package.bom(b)).splitlines() if "hex key" in x]


def test_a_tyre_in_the_keys_way_is_taken_off_first():
    b = assemble(_tyres())
    c = _check(b, "fasteners")
    assert c["status"] == "warn" and "wheel_l's tire is in the straight way in for the key" in c["detail"]
    assert {"wheel_l", "wheel_r"} <= set(c["parts"])
    assert all("take off Left wheel's tire first" in x or "take off Right wheel's tire first" in x for x in _steps(b)) and len(_steps(b)) == 2
    assert _check(b, "interference")["status"] == "pass"         # nothing overlaps: only the way in is blocked


def test_a_guard_in_the_keys_way_is_named():
    b = assemble(_guard())
    assert b.interference["clashes"] == []
    c = _check(b, "fasteners")
    assert c["status"] == "warn" and "guard is in the straight way in for the key" in c["detail"] and "guard" in c["parts"]
    assert sum("take off" in x for x in _steps(b)) == 1


def test_the_stock_wheel_has_a_clear_way_in():
    b = assemble(examples.robot_chassis())
    assert _check(b, "fasteners")["status"] == "pass" and not any("take off" in x for x in _steps(b))


# ---------------------------------------------------------------- 5: the key's reach as it was computed
def test_the_reach_is_not_rounded_down():
    b = assemble(examples.robot_chassis())
    reach = next(j["key_reach_mm"] for j in b.joints if j.get("key_reach_mm"))
    said = float(_steps(b)[0].split("must be longer than ")[1].split(" mm")[0])
    assert said >= reach - 1e-9 and said - reach < 0.1


# ---------------------------------------------------------------- 6: what the CAD fit rests on
def test_the_printed_bore_allowance_is_an_assumption():
    c = _check(assemble(examples.robot_chassis()), "coupling")
    assert c["status"] == "pass" and "usually comes out" not in c["detail"] and "Assumed, not measured" in c["detail"]
    assert any("rule of thumb" in a and "0.1 to 0.2 mm" in a for a in c["assumptions"])
