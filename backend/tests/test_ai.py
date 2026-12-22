"""AI layer tests. The Claude client is replaced by a stub that returns scripted structured
outputs, so these tests exercise FORGE's own orchestration: schema parsing, spec merging,
validation, the error-feedback repair loop and refusal handling (no network)."""
import json
from types import SimpleNamespace

import pytest

from forge import ai
from forge.ai import DesignAction, LLMError, LLMInterpreter, RuleInterpreter, apply_action, action_schema
from forge.spec import default_spec


class StubMessages:
    def __init__(self, outputs, stop="end_turn"):
        self.outputs = list(outputs)
        self.calls = []
        self.stop = stop

    def create(self, **kw):
        self.calls.append(kw)
        out = self.outputs.pop(0)
        return SimpleNamespace(stop_reason=self.stop,
                               content=[SimpleNamespace(type="text", text=json.dumps(out))])


def make_llm(outputs, stop="end_turn"):
    llm = LLMInterpreter.__new__(LLMInterpreter)
    import anthropic
    llm._anthropic = anthropic
    stub = StubMessages(outputs, stop)
    llm.client = SimpleNamespace(beta=SimpleNamespace(messages=stub), messages=stub)
    llm.model, llm.effort = "claude-opus-5-5", "low"
    llm.system = ai.SYSTEM_PROMPT + ai.catalog_text()
    return llm, stub


def act(**kw):
    base = dict(action="create", template="wheel", name="Wheel", material="", param_updates=[],
                features_json="", explanation="ok", assumptions=[], warnings=[])
    base.update(kw)
    return base


def test_schema_is_strict():
    s = action_schema()
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(s["properties"])
    assert "wheel" in s["properties"]["template"]["enum"]


def test_llm_create_and_request_shape():
    llm, stub = make_llm([act(param_updates=[{"name": "diameter", "value": 80}, {"name": "bore_type", "value": "d_shaft"}])])
    r = llm.interpret("80 mm wheel with D shaft", None, [])
    assert r.spec["params"]["diameter"] == 80 and r.engine == "llm"
    kw = stub.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert "thinking" not in kw and "temperature" not in kw


def test_llm_repair_loop_feeds_back_validation_errors():
    bad = act(param_updates=[{"name": "bore_diameter", "value": 30}])          # bore bigger than hub
    good = act(param_updates=[{"name": "bore_diameter", "value": 6}])
    llm, stub = make_llm([bad, good])
    r = llm.interpret("wheel with a 30mm bore", None, [])
    assert r.spec and r.spec["params"]["bore_diameter"] == 6 and r.attempts == 2
    feedback = stub.calls[1]["messages"][-1]["content"]
    assert "validation rejected" in feedback and "Hub" in feedback


def test_llm_gives_up_after_bounded_repairs():
    bad = act(param_updates=[{"name": "bore_diameter", "value": 30}])
    llm, _ = make_llm([bad, bad, bad])
    r = llm.interpret("x", None, [])
    assert r.spec is None and r.errors and r.attempts == 3


def test_llm_unknown_param_and_material_rejected():
    llm, _ = make_llm([act(param_updates=[{"name": "__class__", "value": 1}], material="unobtanium")] * 3)
    r = llm.interpret("x", None, [])
    assert r.spec is None


def test_llm_refusal_raises():
    llm, _ = make_llm([act()], stop="refusal")
    with pytest.raises(LLMError):
        llm.interpret("x", None, [])


def test_modify_preserves_unrelated_params():
    cur = default_spec("wheel")
    cur["params"].update(bore_type="double_d", bore_diameter=5.4, flat_depth=0.85)
    a = DesignAction(action="modify", template="wheel", param_updates=[{"name": "width", "value": 20}])
    spec, errs = apply_action(a, cur)
    assert not errs
    assert spec["params"]["width"] == 20
    assert (spec["params"]["bore_type"], spec["params"]["bore_diameter"], spec["params"]["flat_depth"]) == ("double_d", 5.4, 0.85)


def test_unsupported_creates_nothing():
    spec, errs = apply_action(DesignAction(action="unsupported", explanation="no lofts"), None)
    assert spec is None and errs == []


@pytest.mark.parametrize("msg,check", [
    ("Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
     lambda p: p["diameter"] == 65 and p["width"] == 15 and p["bore_diameter"] == 4 and p["bore_type"] == "d_shaft" and p["tire_groove"]),
    ("a 2.5 inch wheel", lambda p: abs(p["diameter"] - 63.5) < 1e-6),
    ("Generate a module 1.5 spur gear with 24 teeth, 8 mm face width and a 5 mm D-shaft bore.",
     lambda p: p["module"] == 1.5 and p["teeth"] == 24 and p["face_width"] == 8 and p["bore_type"] == "d_shaft"),
    ("Make a 100 x 60 x 4 mm mounting plate with M3 corner holes and a NEMA 17 bolt pattern.",
     lambda p: p["length"] == 100 and p["thickness"] == 4 and p["grid_spacing_x"] == 31 and p["corner_hole_diameter"] == 3.4),
    ("Design a rigid shaft coupler from a 5 mm motor shaft to an 8 mm lead screw, 25 mm long with M3 set screws.",
     lambda p: p["bore_a_diameter"] == 5 and p["bore_b_diameter"] == 8 and p["length"] == 25 and p["set_screws"] == 1),
])
def test_rules_create(msg, check):
    r = RuleInterpreter().interpret(msg, None, [])
    assert r.spec, r.errors
    assert check(r.spec["params"])


@pytest.mark.parametrize("msg,param,expected", [
    ("Make the wheel 20% wider.", "width", 18.0),
    ("Change the shaft hole to 6 mm.", "bore_diameter", 6.0),
    ("Add six evenly spaced mounting holes.", "mounting_holes", 6),
    ("Round the outer edges.", "edge_fillet", 1.0),
    ("make it out of PETG", None, None),
])
def test_rules_modify(msg, param, expected):
    cur = RuleInterpreter().interpret("65 mm wheel 15 mm wide with a tire groove", None, []).spec
    r = RuleInterpreter().interpret(msg, cur, [])
    assert r.spec, r.errors
    if param:
        assert r.spec["params"][param] == expected
    else:
        assert r.spec["material"] == "petg"
    # shaft interface untouched unless asked
    if param != "bore_diameter":
        assert r.spec["params"]["bore_diameter"] == cur["params"]["bore_diameter"]


def test_rules_unsupported():
    r = RuleInterpreter().interpret("Design a turbofan jet engine", None, [])
    assert r.action.action == "unsupported" and r.spec is None


def test_rules_gear_pair():
    r = RuleInterpreter().interpret("Make a 3:1 gear reduction with module 1.5, an 18-tooth pinion on a 5 mm D-shaft and an 8 mm gear bore, on a base plate.", None, [])
    assert r.spec, r.errors
    p = r.spec["params"]
    assert r.spec["template"] == "gear_pair"
    assert (p["pinion_teeth"], p["gear_teeth"], p["module"]) == (18, 54, 1.5)
    assert p["pinion_bore"] == 5 and p["pinion_bore_type"] == "d_shaft" and p["gear_bore"] == 8 and p["base_plate"]


def test_templates_parse_their_own_phrases_through_the_hook(monkeypatch):
    """New part families add vocabulary in their own file (Template.parse_text), not in ai.py."""
    from forge.parsing import NUM, ParseContext
    from forge.templates import TEMPLATES

    seen = {}

    def parse_text(self, ctx: ParseContext) -> str:
        seen["action"] = ctx.action
        m = ctx.find(rf"{NUM}\s*zorbs?\b")  # a made-up unit only this hook understands
        if m:
            ctx.set("diameter", float(m.group(1)) * 10, "1 zorb = 10 mm.")
            ctx.set("no_such_param", 1)  # ignored: not a parameter of this template
            ctx.consume(m)
        return ctx.text

    monkeypatch.setattr(type(TEMPLATES["wheel"]), "parse_text", parse_text)
    res = RuleInterpreter().interpret("Make a wheel 7 zorbs across, 20 mm wide", None)
    assert res.spec["template"] == "wheel" and seen["action"] == "create"
    assert res.spec["params"]["diameter"] == 70 and res.spec["params"]["width"] == 20
    assert "no_such_param" not in res.spec["params"] and "1 zorb = 10 mm." in res.action.assumptions
