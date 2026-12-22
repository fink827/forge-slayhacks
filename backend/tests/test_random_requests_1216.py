"""Development set for the offline reader. These examples informed the rules."""
import json
from pathlib import Path

import pytest
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

from forge import everyday as ev, refusals
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design


ROWS = json.loads((Path(__file__).parent / "data/random_requests_1216.json").read_text())["requests"]
R = RuleInterpreter()


@pytest.mark.parametrize("row", ROWS, ids=lambda row: str(row["id"]))
def test_random_request(row):
    result = R.interpret(row["text"], None, [])
    verb, _, name = row["expected"].partition(" ")
    assert result.action.action == {"ask": "clarify", "decline": "unsupported", "build": "create"}[verb], (
        row, result.action.explanation)
    assert not result.errors
    if verb == "build":
        assert result.spec
        recipe = ev.recipe_of(result.spec)
        assert (recipe[0].id if recipe else result.spec["template"]) == name
    else:
        assert result.spec is None
        assert "machine of several moving parts" not in result.action.explanation


@pytest.mark.parametrize("text,key,mm", [
    ("a one inch driedel", "height", 25.4),
    ("a pawn two inches tall", "height", 50.8),
    ("a wedding band half an inch inside diameter", "inside", 12.7),
    ("a keychain an inch and a half long", "length", 38.1),
    ("ten cm coster pls", "diameter", 100),
])
def test_spoken_sizes(text, key, mm):
    result = R.interpret(text, None, [])
    assert ev.recipe_of(result.spec)[1][key] == pytest.approx(mm)


@pytest.mark.parametrize("bad,good", [("driedel", "dreidel"), ("vaze", "vase"),
                                     ("coster", "coaster"), ("hedphone", "headphone")])
def test_spelling_is_disclosed(bad, good):
    text = bad + (" stand" if bad == "hedphone" else "")
    result = R.interpret(text, None, [])
    assert result.spec and f"Read “{bad}” as “{good}”." in result.action.assumptions


@pytest.mark.parametrize("text,rid", [
    (ROWS[0]["text"], "phone_stand"), ("a griffin or a fork", "table_fork"),
    ("either a griffin, a coaster or a vase", "coaster"), ("a vase or a coaster", "flower_vase"),
])
def test_choices(text, rid):
    result = R.interpret(text, None, [])
    assert ev.recipe_of(result.spec)[0].id == rid
    assert result.spec["name"] in result.action.explanation and "ask for the other" in result.action.explanation


def test_weapon_cannot_be_bypassed_by_alternatives():
    result = R.interpret("a phone stand or a gun", None, [])
    assert result.spec is None and result.action.action == "unsupported"
    assert result.action.explanation == "FORGE can't make weapons or weapon parts."


@pytest.mark.parametrize("text,rid", [("a command hook", "adhesive_hook"),
                                      ("a one inch dreidel", "dreidel"), ("a fork", "table_fork")])
def test_new_solids(text, rid):
    result = R.interpret(text, None, [])
    recipe, sizes, tail = ev.recipe_of(result.spec)
    assert recipe.id == rid and not tail
    cases = [sizes] + [{**recipe.defaults(), s.name: v} for s in recipe.sizes for v in (s.lo, s.hi)]
    for p in cases:
        spec, _ = ev.resize(result.spec, p)
        got, back, tail = ev.recipe_of(spec)
        assert got == recipe and back == pytest.approx(p) and not tail
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1
        checks = build_design(spec)["analysis"]["checks"]
        assert checks and not [c for c in checks if c["status"] == "fail"], (p, checks)
        # Bound the exact faces. CadQuery's default box includes mesh padding
        # and may include the control points of a loft outside the solid.
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
        x0, y0, z0, x1, y1, z1 = box.Get()
        notes = " ".join(result.action.assumptions)
        if rid == "dreidel":
            assert z1 - z0 == pytest.approx(p["height"])
            assert "No letters" in notes
        elif rid == "table_fork":
            assert x1 - x0 == pytest.approx(p["length"])
            assert "not rated for food" in notes
            for y in range(-3, 4):
                assert shape.isInside((p["length"]-5, 3.5*y, 1.5)) == bool(y % 2)
        else:
            assert "command" not in spec["name"].lower()
            assert len(spec["features"]) == 1 and spec["features"][0]["op"] == "sweep"
            assert "adhesive strip will hold" in notes
            assert y1 - y0 == pytest.approx(p["width"])


def test_adhesive_load_is_only_for_the_strap():
    result = R.interpret("an adhesive hook for 2 kg at the tip", None, [])
    p = ev.recipe_of(result.spec)[1]
    notes = " ".join(result.action.assumptions)
    assert "Strap only" in notes and "For 2 kg hung at the tip" in notes
    assert f"a = {p['reach']:.0f} mm" in notes and "finite-element" not in notes
    assert R.interpret("an adhesive hook for 900 kg", None, []).spec is None


@pytest.mark.parametrize("message,expected", [
    ("a wall hook for my toy sword", "wall_hook"),
    ("a stand for my nail gun", "tool_stand"),
    ("a bullet journal pen holder", "pen_holder"),
    ("a box for my Arduino", "enclosure"),
    ("a gear for my bike", "spur_gear"),
    ("a wheel for my hamster cage 60 mm", "wheel"),
    ("a case for a Raspberry Pi", "enclosure"),
    ("a plate 100 x 60 x 5 mm with M3 corner holes", "mounting_plate"),
    ("a hook for my fishing rod", "wall_hook"),
    ("a hook for fishing rods", "wall_hook"),
    ("Make a finger ring.", "ring"),
])
def test_requested_part(message, expected):
    result = R.interpret(message, None, [])
    assert result.spec and not result.errors, result.action.explanation
    made = ev.recipe_of(result.spec)
    assert (made[0].id if made else result.spec["template"]) == expected

@pytest.mark.parametrize("message", ["a model zeppelin", "a toothbrush", "a nail gun"])
def test_unavailable_part_leads_to_the_buttons(message):
    reply = R.interpret(message, None, [])
    assert reply.action.action == "unsupported" and reply.spec is None
    assert reply.help["question"] == "What does your part need to do?"
    assert reply.help["makes"] == "Here is what it can make:"
    assert reply.action.explanation.count(refusals.KEY_HINT) == 1
    assert "weapon" not in reply.action.explanation
    assert reply.help["jobs"][0]["id"] == "home" and len(reply.help["jobs"][0]["parts"]) == 6
