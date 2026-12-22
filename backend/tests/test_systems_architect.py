"""The Systems Architect with a scripted stand-in for the model. No real model is called here;
whether a real one produces sound systems is a separate question, recorded in the brief."""
import copy
import json
import re

import pytest
from fastapi.testclient import TestClient
from test_agent_bench import StubModel

from forge import engine
from forge.api import app
from forge.bench import architect_eval
from forge.systems import architect, examples, repair, view
from forge.systems.interfaces import TEMPLATE_INTERFACES
from forge.systems.library import LIBRARY

KEY = "stub-SECRET-key-0123456789"
H = {"X-Forge-Client": "architect-tests-0001", "X-LLM-Provider": "custom", "X-LLM-Key": KEY}


def verify(spec):
    try:
        return view.build_view(copy.deepcopy(spec)), []
    except engine.DesignError as e:
        return None, list(e.errors) or [str(e)]


def reply(spec, notes=("because",)):
    return json.dumps({"spec": spec, "notes": list(notes)})


def scripted(*texts):
    seen, left = [], list(texts)

    def chat(messages):
        seen.append(copy.deepcopy(messages))
        return left.pop(0), 1000
    return chat, seen


def narrow():
    s = examples.robot_chassis()
    s["parts"][0]["params"]["width"] = 40      # the motors now overlap
    return s


# ------------------------------------------------------------------ what the model is told
def test_the_catalogue_is_generated_from_what_the_builder_accepts():
    text = architect.catalogue()
    for tid in TEMPLATE_INTERFACES:
        assert f"\n{tid}: " in text
    for item in LIBRARY.values():
        assert f"  {item.id}: " in text and item.source in text
    for name in ("base_bottom", "upright_inner", "base_hole_1", "bore", "mount_1", "pilot", "shaft_flat_across"):
        assert name in text
    assert len(architect.first_messages("x")[0]["content"]) < 30_000   # fits a small model's context


def test_the_example_the_model_is_shown_really_builds_and_passes():
    b = view.build_view(examples.motor_stand())
    # but for one warning: the wheel is held on its shaft by the fit alone
    assert {c["id"]: c["status"] for c in b["checks"] if c["status"] != "pass"} == {"retention": "warn"} and len(b["parts"]) == 10
    assert json.dumps(examples.motor_stand()["mates"]) in architect.first_messages("x")[0]["content"].replace("\\u00d7", "×")


def test_replies_are_read_bare_or_fenced_and_junk_is_named():
    spec = examples.motor_stand()
    assert architect.read_reply(reply(spec))[0] == spec
    assert architect.read_reply("Here you go:\n```json\n" + reply(spec) + "\n```")[0] == spec
    assert architect.read_reply(json.dumps(spec))[0] == spec                     # the spec alone
    assert architect.read_reply("I cannot do that")[2] == "The answer held no JSON object."
    assert "not valid JSON" in architect.read_reply("{oops")[2]
    assert "no SystemSpec" in architect.read_reply('{"spec": {"kind": "part"}}')[2]


# ------------------------------------------------------------------ propose, check, repair
def test_a_failing_proposal_goes_back_with_forges_reasons_and_the_repair_is_accepted():
    chat, seen = scripted(reply(narrow()), reply(examples.robot_chassis(), ["wider deck"]))
    events = []
    out = architect.design(chat, "a two-wheel robot base that carries 1 kg", verify, events.append)
    assert out["ok"] and out["notes"] == ["wider deck"] and out["tokens"] == 2000
    assert [(a["n"], a["ok"], a["built"]) for a in out["attempts"]] == [(1, False, True), (2, True, True)]
    assert "Interference between parts" in out["attempts"][0]["problems"][0]
    back = seen[1][-1]["content"]                 # what the model was told after its first proposal
    assert "motor_l/Motor and motor_r/Motor" in back and "corrected JSON" in back
    # eng-fix 2026-12-14: the base's new row, Torque through the flats, warns; a warning does not send a proposal back
    assert {c["id"]: c["status"] for c in out["build"]["checks"] if c["status"] != "pass"} == {"flat_torque": "warn"}
    assert [e["type"] for e in events].count("attempt") == 2


def test_hardware_that_does_not_exist_is_refused_by_the_spec_not_built():
    s = examples.motor_stand()
    s["parts"][2]["hardware"] = "nema23_super"
    chat, seen = scripted(reply(s), reply(examples.motor_stand()))
    out = architect.design(chat, "a motor stand", verify)
    assert out["attempts"][0]["built"] is False and "not in the hardware library" in out["attempts"][0]["problems"][0]
    assert out["ok"] and out["attempts"][1]["ok"]


def test_a_fixed_dimension_of_purchased_hardware_cannot_be_overridden():
    s = examples.motor_stand()
    s["parts"][2]["params"] = {"shaft_diameter": 8}
    out = architect.design(scripted(reply(s))[0], "a motor stand", verify, rounds=1)
    assert not out["ok"] and out["build"] is None
    assert "fixed" in out["attempts"][0]["problems"][0] and "NEMA ICS 16" in out["attempts"][0]["problems"][0]


def test_a_model_that_never_gets_there_yields_no_design():
    chat, _ = scripted("no", "{bad", reply({"kind": "part"}))
    out = architect.design(chat, "anything at all", verify, rounds=3)
    assert not out["ok"] and out["build"] is None and out["stopped_by"] == "its limit of 3 proposals"
    assert [a["built"] for a in out["attempts"]] == [False, False, False]


def test_a_system_that_builds_but_fails_a_check_is_returned_as_failing_not_as_sound():
    chat, _ = scripted(reply(narrow()), reply(narrow()))
    out = architect.design(chat, "a base", verify, rounds=2)
    assert not out["ok"] and out["build"] is not None
    assert out["build"]["checks"][1]["status"] == "fail"


def test_the_token_limit_stops_the_run():
    chat, seen = scripted(reply(narrow()), reply(examples.robot_chassis()))
    out = architect.design(chat, "a base", verify, max_tokens=500)
    assert not out["ok"] and out["stopped_by"] == "its token limit" and len(seen) == 1


# ------------------------------------------------------------------ what it is told when a proposal fails
def test_the_patterns_in_the_rules_build_and_pass():
    """Each fragment in RULES, filled in: two plates on spacers, an arm across a motor's shaft, a shaft in
    bearings in two bracket uprights."""
    plates = {"kind": "system", "ground": "lower", "parts": [
        {"id": "lower", "template": "mounting_plate", "params": {"length": 80, "width": 60, "thickness": 5, "corner_holes": False}},
        {"id": "upper", "template": "mounting_plate", "params": {"length": 80, "width": 60, "thickness": 5, "corner_holes": False}},
        *[{"id": f"spacer_{i}", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 9, "height": 25}} for i in (1, 2)]],
        "mates": [{"a": "lower.top", "b": "upper.bottom", "kind": "against", "offset": "spacer_1.height"},
                  *[{"a": "lower.top", "b": f"spacer_{i}.bottom", "kind": "against", "dx": x} for i, x in ((1, -30), (2, 30))]],
        "joints": [{"kind": "bolt", "at": f"spacer_{i}.{end}", "size": "M3", "through": [pl], "into": f"spacer_{i}"}
                   for i in (1, 2) for end, pl in (("bottom", "lower"), ("top", "upper"))]}
    arm = {"kind": "system", "ground": "plate", "parts": [
        {"id": "plate", "template": "mounting_plate", "params": {"length": 70, "width": 70, "thickness": 5, "corner_holes": False}},
        {"id": "motor", "hardware": "nema17"},
        {"id": "arm", "template": "custom", "params": {"base_shape": "box", "length": 60, "width": 12, "height": 6}}],
        "mates": [{"a": "plate.bottom", "b": "motor.face", "kind": "against"},
                  {"a": "motor.shaft", "b": "arm.bottom", "kind": "against", "offset": 15, "dx": 22}],
        "joints": [{"kind": "pass", "at": "motor.pilot", "through": ["plate"], "clearance": 0.3},
                   {"kind": "pass", "at": "motor.shaft", "through": ["arm"], "clearance": 0.1},
                   *[{"kind": "bolt", "at": f"motor.mount_{i}", "through": ["plate"]} for i in (1, 2, 3, 4)]]}
    seat = {"kind": "pass", "clearance": 0, "depth": "bearing.width - 1", "opening": "bearing.outer_diameter - 2.6"}
    held = {"kind": "system", "ground": "bracket", "parts": [
        {"id": "bracket", "template": "bracket", "params": {"base_length": 40, "upright_height": 50, "width": 40, "upright_holes": 0}},
        {"id": "bearing", "hardware": "bearing_608"},
        {"id": "shaft", "template": "custom", "material": "al6061", "params": {"base_shape": "cylinder", "height": 40}}],
        "links": [{"set": "bracket.thickness", "to": "bearing.width"}, {"set": "shaft.diameter", "to": "bearing.bore_diameter"}],
        "mates": [{"a": "bracket.upright_inner", "b": "bearing.side_b", "kind": "against", "offset": "1 - bearing.width"},
                  {"a": "bearing.bore", "b": "shaft.axis", "kind": "align", "offset": -20}],
        "joints": [{**seat, "at": "bearing.outer", "through": ["bracket"]}]}
    for s in (plates, arm, held):
        assert repair.precheck(s) == []
        assert [c for c in view.build_view(s)["checks"] if c["status"] == "fail"] == []


def test_structural_mistakes_are_named_all_at_once_before_the_build():
    s = examples.motor_stand()
    s["mates"][1]["b"] = "motor.front"                                   # no such interface
    s["mates"] = s["mates"][:2]                                          # nothing places the wheel
    s["joints"].append({"kind": "bolt", "at": "base.top", "through": ["lid"], "into": "motor", "size": "M3"})
    built = []
    out = architect.design(scripted(reply(s))[0], "a motor stand", lambda x: built.append(x), rounds=1)
    text = "\n".join(out["attempts"][0]["problems"])
    assert built == [] and "motor has no interface 'front' (it has: shaft, face, pilot" in text
    assert "Nothing places wheel: no mate names it. A joint does not place a part." in text
    assert "cuts 'lid', but there is no such part" in text and "cuts motor, which is purchased hardware" in text
    for ok in (examples.motor_stand, examples.robot_chassis, examples.gear_reduction, examples.gripper):
        assert repair.precheck(ok()) == []


def test_parts_mated_only_to_each_other_are_called_a_loose_group():
    s = examples.motor_stand()
    s["mates"] = s["mates"][1:]
    assert repair.precheck(s)[0].startswith("Nothing places bracket: it is mated only to motor, and no mate ties that group to base.")


def big_wheel():
    s = examples.motor_stand()
    s["parts"][3]["params"]["diameter"] = 80      # reaches below the base's top
    s["parts"][0]["params"]["length"] = 120       # and the base is under it
    return s


def test_the_advice_about_an_overlap_names_the_number_to_change_and_following_it_works():
    (line,) = repair.advice(view.build_view(big_wheel()))
    up = re.search(r"make bracket\.upright_height ([\d.]+) mm larger", line)
    away = re.search(r"add (-[\d.]+) to `dx` of the mate base\.top → bracket\.base_bottom \(now 0\)", line)
    assert line.startswith("base and wheel overlap by") and up and away
    s = big_wheel()
    s["links"][1]["to"] += f" + {up[1]}"
    assert architect.judge(view.build_view(s)) == []
    chat, seen = scripted(reply(big_wheel()), reply(s))
    assert architect.design(chat, "a motor stand", verify)["ok"] and line in seen[1][-1]["content"]


def test_a_shaft_with_no_opening_is_answered_with_the_joint_that_cuts_one():
    s = examples.motor_stand()
    s["joints"] = s["joints"][1:]
    line = next(x for x in repair.advice(view.build_view(s)) if x.startswith(("bracket and motor", "motor and bracket")))
    assert '{"kind": "pass", "at": "motor.pilot", "through": ["bracket"]}' in line


def test_a_skid_below_the_ground_is_told_its_height():
    s = examples.robot_chassis()
    s["links"][0]["to"] = 20
    lines = repair.advice(view.build_view(s))
    assert lines[0].startswith("skid_front is 11.15 mm too low: make its height 8.35 mm (now 20)")
    s["links"][0]["to"] = 8.35
    assert architect.judge(view.build_view(s)) == []


def test_a_gripper_that_opens_too_far_or_not_enough_is_told_the_turn():
    s = examples.gripper()
    s["duty"]["open_deg"] = 10
    line, = repair.advice(view.build_view(s))
    need = float(re.search(r"set open_deg to ([\d.]+)", line)[1])
    s["duty"]["open_deg"] = need
    assert architect.judge(view.build_view(s)) == []


def test_a_screw_that_misses_its_part_is_explained():
    e = "The joint 'Top 2': post_2 has no material behind lid.corner_2 for the screw to thread into."
    assert "`post_2.top` or `post_2.bottom`" in repair.explain([e])[0] and repair.explain(["something else"]) == []


def test_a_part_over_screw_heads_is_told_how_far_to_lift():
    s = examples.motor_stand()
    s["parts"][3] = {"id": "disc", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 56, "height": 6}}
    s["links"] = s["links"][:3]
    s["mates"][2] = {"a": "motor.shaft", "b": "disc.bottom", "kind": "against", "offset": 5}      # in the motor screws' heads
    s["joints"].append({"kind": "pass", "at": "motor.shaft", "through": ["disc"], "clearance": 0.1})
    line = next(x for x in repair.advice(view.build_view(s)) if "disc" in x and "screw_" in x)
    s["mates"][2]["offset"] += float(re.search(r"add \+([\d.]+) to `offset` of the mate motor\.shaft → disc\.bottom", line)[1])
    assert architect.judge(view.build_view(s)) == []


def test_a_number_in_a_field_forge_does_not_read_is_not_dropped_in_silence():
    s = examples.motor_stand()
    s["parts"][2]["options"] = {"body_length": 60}
    s["mates"][0]["note"] = "words are fine"
    (line,) = repair.precheck(s)
    assert line.startswith("The part motor has a field 'options' that FORGE does not read") and 'go in "params"' in line


@pytest.mark.parametrize("reverse,depth", [(True, "bearing.width - 1"), (False, 4)])
def test_a_bearing_seat_on_the_wrong_side_or_too_shallow_is_told_the_one_that_fits(reverse, depth):
    s = {"kind": "system", "ground": "plate", "parts": [
        {"id": "plate", "template": "custom", "params": {"base_shape": "box", "height": 10}}, {"id": "bearing", "hardware": "bearing_608"}],
        "mates": [{"a": "plate.top", "b": "bearing.side_b", "kind": "against", "offset": "-bearing.width"}],
        "joints": [{"kind": "pass", "at": "bearing.outer", "through": ["plate"], "clearance": 0, "depth": depth, "opening": 19, "reverse": reverse}]}
    (line,) = repair.advice(view.build_view(s))
    assert 'set "depth": 7 and "reverse": false (that leaves a 3.0 mm lip)' in line
    s["joints"][0] |= {"depth": 7, "reverse": False}
    assert architect.judge(view.build_view(s)) == []


def test_a_gear_that_outgrew_its_plates_is_told_the_plate_size_that_clears_it():
    s = examples.gear_reduction()
    next(p for p in s["parts"] if p["id"] == "gear")["params"]["teeth"] = 64        # reaches the spacers in the corners
    lines = repair.advice(view.build_view(s))
    size = next(m for x in lines if "spacer" in x and (m := re.search(r"make back\.(length|width) ([\d.]+) \(now", x)))
    s["parts"][0]["params"][size[1]] = float(size[2])
    assert not [x for x in repair.advice(view.build_view(s)) if "gear and spacer" in x]


def test_a_hub_that_runs_into_the_bearing_is_told_its_length():
    s = examples.gear_reduction()
    s["links"] = [ln for ln in s["links"] if ln["set"] != "gear.hub_length"]
    next(p for p in s["parts"] if p["id"] == "gear")["params"]["hub_length"] = 7
    line = next(x for x in repair.advice(view.build_view(s)) if "gear" in x and "bearing_front" in x)
    next(p for p in s["parts"] if p["id"] == "gear")["params"]["hub_length"] = float(re.search(r"make gear\.hub_length ([\d.]+)", line)[1])
    assert architect.judge(view.build_view(s)) == []


def test_the_advice_never_grows_the_part_that_has_to_move_nor_lifts_a_plate_off_its_spacers():
    """Both were wrong in the held-out runs of 2026-12-08 (docs/evidence/systems/ARCHITECT.md)."""
    s = examples.motor_stand()
    s["parts"][3]["params"]["hub_diameter"] = 46
    s["mates"][2]["offset"] = "bracket.thickness + wheel.width / 2"           # the hub turns in the motor screws' heads
    text = " ".join(repair.advice(view.build_view(s)))
    assert "to `offset` of the mate motor.shaft → wheel.bore" in text and "make wheel.width" not in text
    plates, spacers = ("low", "mid", "top"), ("s1", "s2")      # screws from both sides meet on one axis in the middle plate
    g = {"kind": "system", "ground": "low", "parts": [
        *[{"id": p, "template": "mounting_plate", "params": {"length": 60, "width": 40, "thickness": 4, "corner_holes": False}} for p in plates],
        *[{"id": p, "template": "custom", "params": {"base_shape": "cylinder", "diameter": 9, "height": 30}} for p in spacers]],
        "mates": [m for lo, sp, up in (("low", "s1", "mid"), ("mid", "s2", "top")) for m in (
            {"a": f"{lo}.top", "b": f"{sp}.bottom", "kind": "against"},
            {"a": f"{lo}.top", "b": f"{up}.bottom", "kind": "against", "offset": f"{sp}.height"})],
        "joints": [{"kind": "bolt", "at": f"{sp}.{end}", "size": "M3", "through": [pl], "into": sp}
                   for sp, end, pl in (("s1", "bottom", "low"), ("s1", "top", "mid"), ("s2", "bottom", "mid"), ("s2", "top", "top"))]}
    lines = [x for x in repair.advice(view.build_view(g)) if "To clear the screw" in x]
    assert lines and any("to `dx` of the mate" in x for x in lines) and not any("`offset`" in x for x in lines)


def test_a_missing_field_says_where():
    s = examples.motor_stand()
    del s["joints"][0]["through"]
    # `through` is optional in the schema since set screws (which have none); a bolt without it is refused
    # by the spec's own rule, which names the joint and the field
    assert repair.precheck(s) == ["The joint 'Pilot boss and shaft through the bracket' needs at least one part in `through`."]


def test_only_the_last_proposal_goes_back_and_a_repeated_failure_is_called_one():
    chat, seen = scripted(*[reply(narrow())] * 3)
    architect.design(chat, "a base", verify, rounds=3)
    assert [len(m) for m in seen] == [2, 4, 4]
    assert "Reported before and still wrong: motor_l and motor_r overlap; " in seen[2][-1]["content"]
    assert "Reported before" not in seen[1][-1]["content"]


def test_a_model_may_say_forge_has_no_parts_for_it():
    out = architect.design(scripted('{"cannot": "FORGE has no springs."}')[0], "a spring scale", verify)
    assert not out["ok"] and out["build"] is None and out["attempts"] == []
    assert out["stopped_by"] == "the conclusion that FORGE has no parts for this (FORGE has no springs)"
    assert architect.declined(reply(examples.motor_stand())) is None and architect.declined("no") is None


def test_examples_are_chosen_by_keyword_else_by_shared_words():
    def shown(r):
        return [e[1]["name"] for e in architect.worked_examples(r)]
    assert shown("a rover") == ["Motor stand", "Two-wheel robot base"]
    assert shown("an output shaft in two ball bearings") == ["Motor stand", "Single-stage gear reduction"]
    assert shown("a box") == ["Motor stand"]


def test_the_measurement_judges_the_stated_numbers_not_only_ok():
    b = view.build_view(examples.gripper())
    entry = {"expect": [{"bar": 80, "width": 12, "n": 2}, {"ratio": 1}, {"duty": "payload_kg", "is": 0.1}, {"plate_gap": 24}]}
    assert architect_eval.judge(entry, {"ok": True, "build": b}) == (True, [])
    assert architect_eval.judge({"expect": [{"bar": 90, "n": 2}]}, {"ok": True, "build": b})[0] is False
    assert architect_eval.judge(entry, {"ok": False, "build": b})[0] is False
    assert architect_eval.judge({"cannot": True, "expect": []}, {"ok": True, "build": b})[0] is False
    assert architect_eval.judge({"cannot": True, "expect": []}, {"ok": False, "build": None, "error": None})[0] is True


# ------------------------------------------------------------------ the route
def body(text):
    return {"id": "x", "model": "stub-model", "choices": [{"message": {"role": "assistant", "content": text},
            "finish_reason": "stop"}], "usage": {"total_tokens": 4321}}


@pytest.fixture
def stub(monkeypatch):
    s = StubModel()
    monkeypatch.setenv("FORGE_LLM_BASE_URL", s.url)
    monkeypatch.setenv("FORGE_LLM_MODEL", "stub-model")
    yield s
    s.close()


@pytest.fixture(scope="module")
def api():
    with TestClient(app) as c:
        yield c


def test_the_route_streams_attempts_and_a_result_checked_by_forge(api, stub):
    stub.script = [body(reply(narrow())), body(reply(examples.robot_chassis()))]
    r = api.post("/api/systems/architect", json={"request": "A two-wheel robot base that carries 1 kg"}, headers=H)
    assert r.status_code == 200, r.text
    events = [json.loads(x) for x in r.text.splitlines()]
    assert [e["ok"] for e in events if e["type"] == "attempt"] == [False, True]
    res = events[-1]
    assert res["type"] == "result" and res["data"]["ok"] and res["data"]["model"] == "stub-model"
    assert res["data"]["tokens"] == 8642 and len(res["data"]["build"]["components"]) == 27
    # the key went to the model's address in the Authorization header, and nowhere into what came back
    assert stub.auth == [f"Bearer {KEY}"] * 2 and KEY not in r.text
    assert "tools" not in stub.requests[0] and "Design this system" in stub.requests[0]["messages"][1]["content"]


def test_the_route_needs_a_key_and_says_so(api, stub):
    no_key = {k: v for k, v in H.items() if k != "X-LLM-Key"}
    r = api.post("/api/systems/architect", json={"request": "A two-wheel robot base"}, headers={**no_key, "X-LLM-Provider": "gemini"})
    assert r.status_code == 400 and "own key" in r.json()["detail"]
    r = api.post("/api/systems/architect", json={"request": "A two-wheel robot base"}, headers={"X-Forge-Client": H["X-Forge-Client"]})
    assert r.status_code == 400 and "Claude key" in r.json()["detail"]
    assert stub.requests == []


def test_a_provider_error_is_said_in_forges_words(api, stub):
    stub.script = [{"__http__": 401, "body": {"error": f"bad key {KEY}"}, "headers": {}}]
    r = api.post("/api/systems/architect", json={"request": "A two-wheel robot base"}, headers=H)
    events = [json.loads(x) for x in r.text.splitlines()]
    assert events[-1]["type"] == "error" and KEY not in r.text and "rejected" in events[-1]["message"]
