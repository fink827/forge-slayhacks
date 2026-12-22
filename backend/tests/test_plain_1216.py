"""The plain sentence on top of a check (`plain`) and what the print card rests on.

A sentence is built from the check's own values: it may not say more than the check, a check that
is not checked must say so, and a recipe's printing note must agree with the measured best way up."""
import re

import pytest

from forge import engine, everyday
from forge.systems import examples, plain, view
from forge.templates.base import Check, plain_thickness


@pytest.fixture(scope="module")
def machines():
    return {n: view.build_view(getattr(examples, n)())["checks"] for n in ("robot_chassis", "gear_reduction", "gripper")}


def by_id(checks, cid):
    return next(c for c in checks if c["id"] == cid)


def test_every_check_of_the_three_machines_has_a_sentence(machines):
    for name, checks in machines.items():
        for c in checks:
            assert c.get("plain"), (name, c["id"])
            assert c["plain"].endswith(".") and len(c["plain"]) <= 240, (name, c["id"], c["plain"])
            assert c["detail"] and c["plain"] != c["detail"]
            if c["status"] == "unknown":           # "not checked" never sounds fine
                assert c["plain"].startswith("Not checked"), (name, c["id"])
            else:
                assert "Not checked" not in c["plain"]


SAYS_ITS_NUMBERS = ("stability", "drive", "teeth", "shaft_stress", "bearing_load", "flat_torque", "jaw", "grip", "mesh", "motor_shaft_load", "travel")


def test_a_sentence_has_no_number_its_check_does_not_have(machines):
    for name, checks in machines.items():
        for c in checks:
            if c["id"] not in SAYS_ITS_NUMBERS:
                continue
            for n in re.findall(r"\d+(?:\.\d+)?", c["plain"]):
                assert re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", c["detail"]), (name, c["id"], n, c["plain"])


def test_the_sentences_as_built(machines):
    r, g, p = machines["robot_chassis"], machines["gear_reduction"], machines["gripper"]
    assert by_id(r, "drive")["plain"] == "At this speed each motor has 5.3 times the torque its wheel needs; 2 times is asked."
    assert by_id(r, "stability")["plain"] == "It tips only beyond a 47.3° slope; the duty asks for 5°."
    assert by_id(g, "shaft_stress")["plain"] == "At its worst section Output shaft has a safety factor of 2.31; 2 or more is asked."
    assert by_id(p, "grip")["plain"] == "Each finger presses with 3.68 N, 2.25 times what holding 0.1 kg needs; at least 2 times is asked."
    # a warning says what to do, in the words the check already has
    flat = by_id(g, "flat_torque")
    assert flat["status"] == "warn" and "safety factor of 0.29; 2 or more is asked" in flat["plain"]
    assert "a metal hub or a clamping hub pinned or screwed to the part" in flat["plain"] and "a metal hub or a clamping hub pinned or screwed to the part" in flat["detail"]
    assert flat["plain"].startswith("By a first-order estimate")
    held = by_id(g, "retention")
    assert held["status"] == "warn" and held["plain"] == "Output shaft is free toward Back bearing: only friction in the fit holds it."
    # not checked: the sentence opens with it, and gives the one number the check has
    motor = by_id(g, "motor_shaft_load")
    assert motor["status"] == "unknown" and motor["basis"] == "not checked"
    assert motor["plain"].startswith("Not checked: ") and "46.5 N" in motor["plain"]
    assert motor["detail"].startswith("Not checked: no sourced radial rating.")     # the text itself is as it was


def test_a_failing_machine_says_so():
    spec = examples.gear_reduction()
    spec["duty"]["load_torque_ncm"] = 200.0
    checks = view.build_view(spec)["checks"]
    drive = by_id(checks, "drive")
    assert drive["status"] == "fail"
    assert drive["plain"] == "At standstill the output has 0.7 times the torque the load needs: not enough."
    assert "0.7 times the load" in drive["detail"] and "cannot hold the load" in drive["detail"]


def test_the_wording_follows_the_status():
    assert plain.times("The output has", 2.7, 2, "the torque the load needs") == "The output has 2.7 times the torque the load needs; 2 times is asked."
    assert plain.times("The output has", 1.3, 2, "the torque the load needs", "under that it may stall") == \
        "The output has only 1.3 times the torque the load needs; 2 times is asked, under that it may stall."
    assert plain.times("The output has", 0.66, 2, "the torque the load needs") == "The output has 0.7 times the torque the load needs: not enough."
    # 1.996 against 2 is never printed as "2.0" beside a warning
    assert plain.times("It has", 1.996, 2, "that") == "It has only 1.996 times that; 2 times is asked."
    assert plain.factor("The shaft has", 1.4, 2, then="Make it thicker.") == "The shaft has a safety factor of 1.40; 2 or more is asked. Make it thicker."
    assert plain.factor("The shaft has", 2.4, 2, then="Make it thicker.") == "The shaft has a safety factor of 2.40; 2 or more is asked."
    assert plain.overlap(0, 0) == "No two parts overlap."
    assert plain.overlap(2, 0) == "2 pairs of parts overlap."
    assert plain.overlap(0, 1) == "No overlap was found, but 1 pair could not be checked."
    weak = [{"title": "Screw 3", "notes": ["4.0 mm of thread is 1.33 × d; the rule of thumb is 1.5 × d"]}]
    assert plain.fasteners(8, [], weak) == "1 of 8 screw joints holds, with a remark. The first: Screw 3: 4.0 mm of thread is 1.33 × d; the rule of thumb is 1.5 × d."
    assert plain.fasteners(8, weak, []).startswith("1 of 8 screw joints does not hold.")
    assert plain.field(None) == {} and plain.field("") == {}


def test_a_single_part_check_keeps_its_text_and_gains_a_sentence():
    assert "plain" not in Check("x", "X", "pass", "1.00 mm").to_json()           # none written: no field, the card shows the text
    for t, status, words in ((4.0, "pass", "The plate is 4.00 mm thick; 2 mm or more is asked."),
                             (1.5, "warn", "The plate is 1.50 mm thick, under the 2 mm asked."),
                             (1.0, "fail", "The plate is 1.00 mm thick, under the 1.2 mm at which this check fails; 2 mm or more is asked.")):
        assert plain_thickness("The plate", t, 2, 1.2) == words
    a = engine.build_design({"template": "mounting_plate", "params": {"thickness": 1.5}})["analysis"]
    c = by_id(a["checks"], "thickness")
    assert (c["status"], c["detail"], c["plain"]) == ("warn", "1.50 mm", "The plate is 1.50 mm thick, under the 2 mm asked.")
    wall = by_id(a["checks"], "wall_raycast")
    assert wall["detail"].startswith("min 1.50 mm, 5th pct") and wall["plain"].startswith("The thinnest wall found is 1.50 mm")
    way = by_id(a["checks"], "orientation")
    assert way["detail"].startswith("Best: +Z up (as modelled)") and way["plain"].startswith("Best way up to print: +Z up (as modelled)")
    for c in a["checks"]:
        assert c.get("plain", "x") != "" and c["detail"]


def _way(note: str) -> str:
    """Which way up a recipe's printing note names, as the first letters of the engine's label."""
    if "on its side" in note:
        return "XY"
    return "−Z" if "turned over" in note else "+Z"


@pytest.mark.parametrize("rid", sorted(everyday.RECIPES))
def test_a_recipes_printing_note_names_the_best_way_up_the_engine_measures(rid):
    """The print card shows the engine's best way up; the recipe's own note is in the answer above it."""
    recipe = everyday.RECIPES[rid]
    _, spec = everyday._spec(recipe, recipe.defaults(), "pla")
    a = engine.build_design(spec)["analysis"]
    best = a["orientations"][0]
    label = best["orientation"]
    want = _way(recipe.printing)
    assert (label[1] in want) if want == "XY" else label.startswith(want), (rid, recipe.printing, label)
    assert ("brim" in recipe.printing) == (not best["stable"]), (rid, recipe.printing, best)     # little to stand on: both say a brim
    assert a["fdm"] and a["fdm"]["filament_mass_g"] > 0
