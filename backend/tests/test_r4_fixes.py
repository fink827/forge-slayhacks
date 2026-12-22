"""Fixtures are [saved spec, sizes after 'make it bigger'] from release rc27's RuleInterpreter.
Used each recipe.example, adding '2 mm thick' to both eyes, and the tall handle below.
"""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from forge import ai, everyday as ev, everyday_legacy

READER = ai.RuleInterpreter()
OLD = json.loads(Path(__file__).with_name("r4_rc27.json").read_text())
TALL = "a drawer handle 50 mm tall with 25 mm deep holes"


def test_legacy_coverage():
    assert set(OLD) == {r.id for r in everyday_legacy.DRAWINGS} | {"drawer_handle"}


@pytest.mark.parametrize("key", OLD)
def test_saved_project(key):
    spec, expected = OLD[key]
    recipe, sizes, tail = ev.recipe_of(spec)
    assert recipe is ev.RECIPES[key] and not tail
    result = READER.interpret("make it bigger", spec)
    assert result.action.action == "modify" and not result.errors
    assert ev.recipe_of(result.spec) == (recipe, expected, [])
    assert result.spec["features"] == ev._spec(recipe, expected, "pla")[1]["features"]


def test_old_bin_edits():
    spec = deepcopy(OLD["storage_bin"][0])
    taller = READER.interpret("make it 10 mm taller", spec)
    assert ev.recipe_of(taller.spec)[1]["height"] == 60
    drilled = READER.interpret("add a 5 mm hole", spec)
    assert drilled.spec, drilled.action.explanation
    tail = ev.recipe_of(drilled.spec)[2]
    assert len(tail) == 1
    assert drilled.spec["features"][:-1] == ev.RECIPES["storage_bin"].build(ev.RECIPES["storage_bin"].defaults())
    bigger = READER.interpret("make it bigger", drilled.spec)
    assert ev.recipe_of(bigger.spec)[2] == tail
    spec["features"][1]["sections"][0]["corner_radius"] += .1
    assert ev.recipe_of(spec) is None


@pytest.mark.parametrize("message", [
    "a carabiner for climbing", "a carabiner for rock climbing", "a carabiner for fall protection",
    "climbing carabiner", "a carabiner for my harness", "a carabiner to hold my weight",
    "a carabiner for fall-arrest", "a backpack clip to support a person", "a carabiner for belaying",
])
def test_person_support(message):
    result = READER.interpret(message, None)
    assert result.spec is None and result.action.action == "unsupported"
    assert "won't make a clip to hold a person" in result.action.explanation and "carabiner for my keys" in result.action.explanation


@pytest.mark.parametrize("message", ["a carabiner for my dog harness", "a carabiner for a rescue dog's leash", "a backpack clip"])
def test_not_person_support(message):
    assert ev.recipe_of(READER.interpret(message, None).spec)[0].id == "carabiner_clip"


@pytest.mark.parametrize("message", [
    "a tea light shade for a tea light candle", "a tea light shade with flame shaped cutouts", "a tea light shade, no real flame",
    "a lantern for an LED candle, not a real candle"])
def test_not_flame(message):
    assert ev.recipe_of(READER.interpret(message, None).spec)[0].id == "lamp_shade"


def test_flame_in_a_lamp_shade():
    result = READER.interpret("a lamp shade for a real candle", None)
    assert result.spec is None and "Plastic can burn" in result.action.explanation


@pytest.mark.parametrize("edit", ["make it fire red", "make it wax coloured"])
def test_open_shade_words_that_are_no_flame(edit):
    shade = READER.interpret("a tea light shade", None).spec
    assert "Plastic can burn" not in READER.interpret(edit, shade).action.explanation


def test_snowflake_ornament():
    for message in ("an ornament with a snowflake", "a snowflake ornament"):
        assert ev.recipe_of(READER.interpret(message, None).spec)[0].id.startswith("snowflake")


def test_keys():
    assert ev.recipe_of(READER.interpret("a carabiner for my keys", None).spec)[0].id == "carabiner_clip"


@pytest.mark.parametrize("message", [
    "a candle shade for a real flame", "a lantern for a real candle", "a candle cover for a lit candle",
    "a candle cover for an open flame", "a lantern for a burning tea light",
])
def test_flame(message):
    result = READER.interpret(message, None)
    assert result.spec is None
    assert "Plastic can burn" in result.action.explanation and "LED tea lights only" in result.action.explanation


@pytest.mark.parametrize("message", ["a tea light shade", "a lantern", "a candle cover"])
def test_led(message):
    result = READER.interpret(message, None)
    assert ev.recipe_of(result.spec)[0].id == "lamp_shade"
    assert "LED tea lights only" in " ".join(result.action.assumptions)


def test_handle():
    spec = READER.interpret(TALL, None).spec
    assert spec == OLD["drawer_handle"][0]
    assert next(p["max"] for p in ev.panel(spec)["params"] if p["name"] == "hole_depth") == 38
    assert ev.recipe_of(ev.resize(spec, {"hole_depth": 38})[0])[1]["hole_depth"] == 38
    assert ev.recipe_of(spec)[1]["hole_depth"] == 25
    for message in ("a drawer handle with 21 mm deep holes", TALL.replace("25", "39"),
                    "a drawer handle 50 mm tall 15 mm thick with 34 mm deep holes"):
        result = READER.interpret(message, None)
        assert result.spec is None and "inside the legs" in " ".join(result.errors)


@pytest.mark.parametrize("noun", ["credit card", "bank card", "card holder", "card"])
def test_card_sleeve(noun):
    assert ev.recipe_of(READER.interpret(f"a {noun} sleeve", None).spec)[0].id == "wallet"


@pytest.mark.parametrize("noun", ["shaft", "bearing"])
def test_mechanical_sleeve(noun):
    assert READER.interpret(f"a {noun} sleeve", None).spec["template"] == "shaft_coupler"


@pytest.mark.parametrize("key", ["leaf", "leaf_charm"])
def test_midrib(key):
    recipe = ev.RECIPES[key]
    p = recipe.defaults()
    groove = recipe.build(p)[4]
    assert groove["mode"] == "cut" and groove["op"] == "sweep"
    assert groove["path"] == [[round(x*p["width"]/100, 3), 0, p["thickness"]] for x in (-22, 40)]


@pytest.mark.parametrize("key", OLD)
def test_appended_cut(key):
    spec, _ = OLD[key]
    hole = {"op": "hole", "diameter": 5, "x": 0, "y": 0}
    saved = {**spec, "features": [*spec["features"], hole]}
    recipe, sizes, tail = ev.recipe_of(saved)
    assert recipe.id == key and tail == [hole]
    rebuilt, _ = ev.resize(saved, sizes)
    assert ev.recipe_of(rebuilt) == (recipe, sizes, tail)


@pytest.mark.parametrize("noun,edit", [
    ("a carabiner", "make it bigger for my climbing harness"),
    ("a lantern", "make it wider for a candle that is lit"),
])
def test_unsafe_edit(noun, edit):
    spec = READER.interpret(noun, None).spec
    assert spec and READER.interpret(edit, spec).spec is None
