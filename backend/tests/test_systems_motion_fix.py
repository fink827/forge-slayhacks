"""After a collision in motion: the change of one value that clears it (forge/systems/motion_fix.py), on three machines a
language model proposed and FORGE's other checks accepted or refused (docs/evidence/systems/architect_runs)."""
import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import worker
from forge.api import app
from forge.systems import build_cache, examples, motion, motion_fix, view
from forge.systems.build import assemble
from forge.systems.graph import apply_change

RUNS = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "systems" / "architect_runs"
H = {"X-Forge-Client": "f" * 32}
_done: dict = {}


def recorded(name):
    run = json.loads((RUNS / ("development" if name.startswith("dev") else "heldout") / f"{name}.json").read_text())
    return run["spec"], run["request"]


def short_shaft():
    """The arm of dev_arm_90 at 50 mm on a shaft that ends flush with its top: raising it would take it off the shaft."""
    spec, _ = recorded("dev_arm_90")
    spec = copy.deepcopy(spec)
    next(p for p in spec["parts"] if p["id"] == "motor")["params"]["shaft_length"] = 16.0
    next(p for p in spec["parts"] if p["id"] == "arm")["params"]["length"] = 50.0
    spec["links"][0]["to"] = 50.0
    return spec, "A NEMA 17 motor under a 100 × 100 mm plate with its shaft pointing up, turning a flat arm 50 mm long above it."


def test_the_recording_in_the_app_is_the_evidence_file_byte_for_byte():
    shown = RUNS.parents[3] / "frontend" / "src" / "components" / "systems" / "recorded" / "dev_arm_90.json"
    assert shown.read_bytes() == (RUNS / "development" / "dev_arm_90.json").read_bytes()


@pytest.fixture
def searched():
    def get(name):
        if name not in _done:
            spec, request = short_shaft() if name == "short" else recorded(name)
            built = assemble(spec)
            m = motion.plan(built)["motion"]
            got = motion.check(built, m)
            assert got["status"] == "collision"
            _done[name] = (built, motion_fix.search(built, m, got, request))
        return _done[name]
    return get


# ---------------------------------------------------------------- a mate's number, as an edit like any other
def test_a_mate_can_be_changed_as_one_edit_and_the_rule_in_it_is_kept():
    spec, _ = recorded("dev_arm_90")
    was = copy.deepcopy(spec)
    ch = apply_change(spec, [{"mate": 1, "param": "offset", "value": "(plate.thickness) + 3.5"}])
    assert ch.ok and spec == was and ch.spec["mates"][1]["offset"] == "(plate.thickness) + 3.5"
    assert ch.changed == [{"ref": "arm on motor.shaft, offset", "before": 6.0, "after": 9.5, "via": None}]
    thicker = apply_change(ch.spec, [{"part": "plate", "param": "thickness", "value": 8}])      # what the arm stood on still carries it
    assert thicker.ok and thicker.spec["mates"][1]["offset"] == "(plate.thickness) + 3.5"


@pytest.mark.parametrize("edit, says", [
    ({"mate": 9, "param": "offset", "value": 1}, "no mate number 9"), ({"mate": -1, "param": "offset", "value": 1}, "no mate number -1"),
    ({"mate": True, "param": "offset", "value": 1}, "no mate number"), ({"mate": 1, "param": "kind", "value": 1}, "not 'kind'"),
    ({"mate": 1, "param": "offset", "value": True}, "not a length"), ({"mate": 1, "param": "offset", "value": None}, "not a length"),
    ({"mate": 1, "param": "offset", "value": float("inf")}, "not a length"), ({"mate": 1, "param": "offset", "value": "nothing.there"}, "nothing.there"),
    ({"mate": 1, "param": "offset", "value": "__import__('os')"}, "offset")])
def test_an_edit_of_a_mate_that_makes_no_sense_changes_nothing(edit, says):
    spec, _ = recorded("dev_arm_90")
    ch = apply_change(spec, [edit])
    assert not ch.ok and ch.spec["mates"] == apply_change(spec, []).spec["mates"] and says in ch.errors[0]


# ---------------------------------------------------------------- the search
def test_the_arm_is_raised_over_the_screw_heads_by_the_number_geometry_gives(searched):
    """The arm's underside is 6 mm above the motor's face, level with the plate; the M3 heads on the plate end 3 mm higher.
    3 mm and half a millimetre of air is 3.5. The plate's 100 and the arm's 90 are in the request."""
    built, out = searched("dev_arm_90")
    top = max(p.world[0].shape.BoundingBox().zmax for k, p in built.parts.items() if k.startswith("screw_"))
    under = built.parts["arm"].world[0].shape.BoundingBox().zmin
    assert top - under == pytest.approx(3.0, abs=1e-6)
    assert [c["text"] for c in out["choices"]] == ["Raise Arm by 3.5 mm"]
    c = out["choices"][0]
    assert c["edit"] == {"mate": 1, "param": "offset", "value": "(plate.thickness) + 3.5"} and c["mm"] == 3.5
    assert c["result"] == "turns all the way round, all 3 checks pass" and c["number"].endswith("6 → 9.5 mm")
    assert out["finished"] and out["stated"] is None and out["failing"] == []


def test_the_arm_stops_on_two_screws_at_once_and_both_are_named(searched):
    """The arm turns about its middle, over four heads on a square: it meets two opposite ones at the same angle."""
    built, _ = searched("dev_arm_90")
    for c in motion.check(built, motion.plan(built)["motion"])["clashes"]:
        assert c["parts"][0] == "arm" and len(c["parts"]) == 3
        one, two = (built.parts[p].transform[:2, 3] for p in c["parts"][1:])
        assert np.allclose(one, -two, atol=1e-6)


def test_a_choice_holds_when_it_is_applied_through_the_change_route_and_run_again(searched):
    _, out = searched("dev_arm_90")
    spec, _ = recorded("dev_arm_90")
    got = view.change_view(spec, [out["choices"][0]["edit"]])
    assert got["ok"] and [c["status"] for c in got["build"]["checks"]] == ["pass"] * 3
    again = assemble(got["spec"])
    after = motion.check(again, motion.plan(again)["motion"])
    assert after["status"] == "clear" and after["tested"] == motion.POSITIONS
    heads = max(p.world[0].shape.BoundingBox().zmax for k, p in again.parts.items() if k.startswith("screw_"))
    assert again.parts["arm"].world[0].shape.BoundingBox().zmin - heads == pytest.approx(0.5, abs=1e-6)


def test_the_bracket_moves_out_and_the_sizes_the_request_states_stay(searched):
    """The arm hangs 3 to 9 mm in from the base's edge, seen along the shaft: 9 mm and half a millimetre of air is 9.5."""
    built, out = searched("held_gripper_arm")
    first = out["choices"][0]
    assert first["edit"] == {"mate": 0, "param": "dx", "value": -9.5} and "Motor bracket 9.5 mm" in first["text"]
    assert first["also"] == "Motor and Swing arm go with it."
    assert 1 <= len(out["choices"]) <= motion_fix.CHOICES and [c["mm"] for c in out["choices"]] == sorted(c["mm"] for c in out["choices"])
    for c in out["choices"]:
        ch = apply_change(built.resolved.canonical(), [c["edit"]])
        base, arm = ch.spec["parts"][0]["params"], ch.spec["parts"][3]["params"]
        assert (base["length"], base["width"], arm["length"], arm["width"]) == (90, 90, 110, 14)
    # the arm could be pulled off its shaft instead: that was tried, and is no fix
    assert any("Swing arm" in t["text"] and "of the shaft" in t["why"] for t in out["tried"])


def test_a_machine_one_number_cannot_save_gets_no_offer(searched):
    _, out = searched("held_gripper_120")
    assert out["choices"] == [] and out["stated"] is None and out["finished"]
    assert out["headline"] == "FORGE found no single change that clears it." and "Interference between parts" in out["failing"]
    assert out["looked"] > 40


def test_a_fix_that_changes_a_stated_size_is_said_and_not_offered(searched):
    built, out = searched("short")
    assert out["choices"] == [] and out["stated"]["why"] == "your request says 50 mm"
    assert out["stated"]["text"].startswith("Make Arm") and out["stated"]["text"].endswith("shorter") and "edit" not in out["stated"]
    # an arm this long, turned about its middle, passes inside the screw heads
    new = float(out["stated"]["number"].split("→")[1].split()[0])
    near = math.hypot(15.5, 15.5) - 5.5 / 2
    assert near - 1.5 < math.hypot(new / 2, 10) < near
    assert any("of the shaft" in t["why"] for t in out["tried"])


def test_a_length_in_the_request_is_known_in_any_unit():
    assert {100, 50, 90, 25.4} <= motion_fix._numbers("a 10 x 5 cm plate, an arm 90 mm long and 1 inch wide")
    assert motion_fix._numbers("") == set()


def test_without_time_nothing_is_offered_and_that_is_what_is_said(searched):
    built, _ = searched("dev_arm_90")
    m = motion.plan(built)["motion"]
    out = motion_fix.search(built, m, motion.check(built, m), None, budget=0.0)
    assert out["choices"] == [] and not out["finished"] and "time" in out["headline"]


def test_the_machine_searched_is_left_as_it_was(searched):
    built, _ = searched("dev_arm_90")
    assert json.dumps(built.resolved.canonical()) == json.dumps(assemble(recorded("dev_arm_90")[0]).resolved.canonical())
    assert np.allclose(built.parts["arm"].world[0].shape.BoundingBox().zmin, built.parts["plate"].world[0].shape.BoundingBox().zmax)


# ---------------------------------------------------------------- as a check, and for the model
def test_the_motion_is_a_check_in_the_words_of_its_own_result():
    m = {"assumed": ["x"]}
    for status, want in (("clear", "pass"), ("collision", "fail"), ("unknown", "unknown")):
        clash = [{"parts": ["arm", "screw_1"]}, {"parts": ["arm", "screw_2"]}] if status == "collision" else []
        r = motion.row(m, {"status": status, "headline": "So.", "lines": ["a", "b"], "clashes": clash})
        assert (r["id"], r["status"], r["detail"]) == ("motion", want, "a b") and r["plain"].startswith("So.")
        assert r["parts"] == (["arm", "screw_1", "screw_2"] if clash else [])


def test_the_model_is_told_what_ran_into_what_and_the_number_that_was_tried():
    spec, request = recorded("dev_arm_90")
    problems, advice = motion_fix.advice(spec, request, limit=150)
    assert problems[0] == ("In motion, arm runs into screw_1 (the screw of the joint 'Motor screw 1') after turning 9.5°: "
                           "they share 0.692 mm³ there.")
    assert advice == ["To keep arm clear of screw_1 in motion: add +3.5 to `offset` of the mate motor.shaft → arm.bottom (now plate.thickness). "
                      "FORGE tried this: it turns freely and no check fails."]


def test_the_model_hears_nothing_of_a_machine_that_runs_clear_or_has_no_motion():
    assert motion_fix.advice(examples.motor_stand()) == ([], [])
    still = copy.deepcopy(examples.motor_stand())
    still["parts"], still["mates"], still["joints"], still["links"] = still["parts"][:1], [], [], []
    still["ground"] = still["parts"][0]["id"]
    assert motion_fix.advice(still) == ([], [])


def test_out_of_time_the_model_gets_the_problem_and_no_claim():
    spec, request = recorded("dev_arm_90")
    built = assemble(spec)
    real = motion_fix._Search.run
    problems, advice = motion_fix.advice(built, request, limit=0.0)
    assert real is motion_fix._Search.run and not any("tried this" in a or "no single number" in a for a in advice)
    assert bool(problems) == bool(advice)


# ---------------------------------------------------------------- the route
def test_the_route_answers_once_and_the_fixed_machine_is_not_stepped_again(monkeypatch):
    spec, request = recorded("dev_arm_90")
    jobs, real = [], worker.POOL.run

    async def run(kind, *args, **kw):
        jobs.append(kind)
        return await real(kind, *args, **kw)
    for name in ("_motion", "_fixes"):
        monkeypatch.setattr(build_cache, name, type(build_cache._motion)())
    monkeypatch.setattr(worker.POOL, "run", run)
    with TestClient(app) as c:
        def post(path, body):
            r = c.post(f"/api/systems/{path}", json=body, headers=H)
            assert r.status_code == 200, r.text
            return json.loads(r.text, parse_float=build_cache._number)      # as a browser reads it
        build = post("build", {"spec": spec})
        ran = post("motion", {"spec": build["spec"]})
        assert ran["row"]["status"] == "fail" and ran["row"]["title"] not in [x["title"] for x in build["checks"]]
        fix = post("motion/fix", {"spec": build["spec"], "request": request})
        assert post("motion/fix", {"spec": build["spec"], "request": request}) == fix and "_proven" not in fix
        assert jobs == ["system_build", "system_motion", "system_motion_fix"]
        new = post("change", {"spec": build["spec"], "edits": [fix["choices"][0]["edit"]]})
        assert new["ok"] and new["changed"][0]["after"] == 9.5
        after = post("motion", {"spec": new["build"]["spec"]})
        assert after["row"]["status"] == "pass" and jobs[3:] == ["system_change"]
        assert c.post("/api/systems/motion/fix", json={"spec": {"kind": "system"}}, headers=H).status_code == 422
