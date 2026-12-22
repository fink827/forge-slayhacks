"""A tested fix for a warning of the build (forge/systems/warn_fix.py), on the machines FORGE ships: what each rule offers, that a
change which breaks something else or a number of the request is not offered, and that nothing is offered where none exists."""
import gzip
import json

import pytest
from fastapi.testclient import TestClient

from forge import worker
from forge.api import app
from forge.systems import build_cache, examples, made, view, warn_fix
from forge.systems.graph import apply_change

H = {"X-Forge-Client": "f" * 32}
_built: dict = {}
_found: dict = {}


def machine(name):
    """(the machine built, the words it was asked for or None): an example, or a machine of /made."""
    if name not in _built:
        if hasattr(examples, name):
            _built[name] = (view._assemble(getattr(examples, name)()), None)
        else:
            m = json.loads(gzip.decompress(made.packed(name)))
            _built[name] = (view._assemble(m["build"]["spec"]), m["request"])
    return _built[name]


def found(name, cid):
    if (name, cid) not in _found:
        built, request = machine(name)
        _found[name, cid] = warn_fix.search(built, cid, request)
    return _found[name, cid]


def row(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def test_the_two_wheels_of_the_robot_base_change_together_and_the_factor_is_measured():
    built, _ = machine("robot_chassis")
    assert row(built, "flat_torque")["status"] == "warn"
    out = found("robot_chassis", "flat_torque")
    assert out["estimate"] and out["finished"] and 1 <= len(out["choices"]) <= warn_fix.CHOICES
    for c in out["choices"]:
        assert sorted(e["part"] for e in c["edits"]) == ["wheel_l", "wheel_r"] and len({e["material"] for e in c["edits"]}) == 1
        assert c["text"].startswith("Make both wheels ") and "safety factor 0.41 → " in c["result"] and "none fails" in c["result"] + " none fails"
        again = apply_change(built.resolved.spec, c["edits"], view.check_for_change)           # the same change a click makes
        assert again.ok and row(again.result, "flat_torque")["status"] == "pass"
        assert not [x for x in again.result.checks if x["status"] == "fail"]
        assert {r["ref"] for r in again.changed} >= {"wheel_l.material", "wheel_r.material"}
        assert float(c["result"].split("→ ")[1].split(";")[0]) == pytest.approx(row(again.result, "flat_torque")["numbers"]["safety_factor"], abs=0.06)
    # ordered by the size of the step: the weakest material that is enough comes first
    strength = [warn_fix.MATERIALS[c["edits"][0]["material"]]["tensile_mpa"] for c in out["choices"]]
    assert strength == sorted(strength)
    assert not any(c["edits"][0]["material"] == "al6061" for c in out["choices"])       # 240 MPa yield: 1.97, under the 2 that is asked


def test_a_material_is_a_change_of_the_format_like_any_other():
    built, _ = machine("robot_chassis")
    bad = apply_change(built.resolved.spec, [{"part": "motor_l", "material": "brass"}])
    assert not bad.ok and "purchased hardware" in bad.errors[0]
    bad = apply_change(built.resolved.spec, [{"part": "wheel_l", "material": "unobtainium"}])
    assert not bad.ok and "not one of FORGE's materials" in bad.errors[0]


def test_nothing_is_offered_where_no_part_could_clear_it_and_it_says_so():
    out = found("gear_reduction", "retention")
    assert out["choices"] == [] and out["finished"] and "a part to add" in out["none"]
    out = found("p03", "shaft_stress")
    assert out["choices"] == [] and "strongest FORGE has" in out["none"] and out["headline"] == "FORGE found no change that clears it."
    assert warn_fix.search(machine("robot_chassis")[0], "retention")["headline"] == "This check does not warn, so there is nothing to fix."


def test_the_output_torque_of_a_gear_drive_is_raised_by_its_teeth_and_not_by_asking_less():
    out = found("p03", "drive")
    assert out["choices"], out
    for c in out["choices"]:
        assert c["edits"][0]["param"] == "teeth" and "times the torque the load needs" in c["result"]
        assert not any(e.get("part") == "duty" for e in c["edits"])
    assert [float(c["result"].split("→ ")[1].split(" ")[0]) >= 2.0 for c in out["choices"]] == [True] * len(out["choices"])


def test_a_thread_that_is_too_short_gets_a_thicker_part_and_the_smallest_step_that_works():
    out = found("m2104728", "fasteners")
    assert out["choices"] and len(out["choices"]) == 1
    c = out["choices"][0]
    assert c["edits"][0]["param"] == "thickness" and c["text"].endswith("mm thicker") and "× d" in c["result"]


def test_a_change_that_breaks_another_check_is_not_offered(monkeypatch):
    built, request = machine("robot_chassis")
    # brass wheels clear the flat; a payload that heavy on top of them does not leave the rest of the machine as it was
    heavy = warn_fix.Cand("test", [{"part": "wheel_l", "material": "steel1018"}, {"part": "wheel_r", "material": "steel1018"},
                                   {"part": "duty", "param": "payload_kg", "value": 40}], "x", "y")
    t = warn_fix._Try(built, row(built, "flat_torque"), request, 600)
    got = t.prove(heavy)
    assert isinstance(got, str), got       # said why, not offered
    monkeypatch.setitem(warn_fix.RULES, "flat_torque", lambda b, r: warn_fix.Rule([heavy], "no"))
    out = warn_fix.search(built, "flat_torque", request)
    assert out["choices"] == [] and out["tried"][0]["text"] == "x" and out["none"] == "no"


def test_a_number_of_the_request_that_matched_must_still_match():
    built, _ = machine("robot_chassis")
    request = "A two-wheel robot base with 90 mm wheels."
    steel = {"part": "wheel_l", "material": "steel1018"}, {"part": "wheel_r", "material": "steel1018"}
    t = warn_fix._Try(built, row(built, "flat_torque"), request, 600)
    ok = t.prove(warn_fix.Cand("a", list(steel), "a", "a"))
    assert isinstance(ok, dict)
    # the same fix with wheels that are 100 mm: the machine does not match the 90 any more
    big = warn_fix.Cand("b", [*steel, {"part": "wheel_l", "param": "diameter", "value": 100}], "b", "b")
    no = t.prove(big)
    assert isinstance(no, str) and "90 mm" in no


def test_the_route_keeps_the_answer_and_a_page_applies_it_as_an_ordinary_change(monkeypatch):
    spec = machine("robot_chassis")[0].resolved.canonical()
    jobs, real = [], worker.POOL.run

    async def run(kind, *args, **kw):
        jobs.append(kind)
        return await real(kind, *args, **kw)
    monkeypatch.setattr(build_cache, "_warn_fixes", type(build_cache._warn_fixes)())
    monkeypatch.setattr(worker.POOL, "run", run)
    with TestClient(app) as c:
        def post(path, body):
            r = c.post(f"/api/systems/{path}", json=body, headers=H)
            assert r.status_code == 200, r.text
            return r.json()
        fix = post("warnings/fix", {"spec": spec, "check": "flat_torque"})
        assert post("warnings/fix", {"spec": spec, "check": "flat_torque"}) == fix and jobs == ["system_warn_fix"]
        new = post("change", {"spec": spec, "edits": fix["choices"][0]["edits"]})
        assert new["ok"] and {r["ref"] for r in new["changed"]} >= {"wheel_l.material", "wheel_r.material"}
        assert next(x for x in new["build"]["checks"] if x["id"] == "flat_torque")["status"] == "pass"
        assert c.post("/api/systems/warnings/fix", json={"spec": spec}, headers=H).status_code == 422
