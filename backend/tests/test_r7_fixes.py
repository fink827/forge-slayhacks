"""Codex round 7, the findings in the everyday objects (17 December 2026)."""
import subprocess
import sys

import pytest

from forge import ai
from forge import everyday as E
from forge.engine import build_components, build_design
from forge.everyday_bridge import TAB

R = ai.RuleInterpreter()


def ask(text, current=None):
    return R.interpret(text, current, [])


def size(text):
    solid = build_components(ask(text).spec)[1][0].shape
    b = solid.BoundingBox()
    return b.xlen, b.ylen, b.zlen


@pytest.mark.parametrize("where", ["at the tip", "at the very tip", "on its very end", "at the far outer end", "hung from the front edge", "on the nose"])
def test_a_load_at_the_tip_is_judged_at_the_tip(where):
    r = ask(f"a wall hook for 10 kg {where}, 5 mm thick, 25 mm wide")
    assert r.errors and not r.spec, r.action.assumptions
    assert ask("a wall hook for 10 kg, 5 mm thick, 25 mm wide").spec


@pytest.mark.parametrize("text", ["a wall hook for 2 kg or 20 kg", "a wall hook for 2 or 20 kg", "a wall hook for 2 and 20 kg", "a wall hook for 5 lbs or 20 kg"])
def test_two_loads_ask_for_one(text):
    r = ask(text)
    assert r.spec is None and "one load" in r.action.explanation
    assert E.recipe_of(ask("a wall hook or a coaster").spec)[0].id == "wall_hook"


def test_a_hook_along_the_rim_does_not_replace_the_open_coaster():
    r = ask("a hook along the rim", ask("a coaster").spec)
    assert not (r.spec and r.action.action == "create")


@pytest.mark.parametrize("module", ["everyday_home", "everyday_fun", "everyday_shapes", "everyday_bridge", "everyday_text"])
def test_any_module_can_be_imported_first(module):
    out = subprocess.run([sys.executable, "-c", f"import forge.{module}, forge.everyday as e; print(len(e.RECIPES))"], capture_output=True, text=True)
    assert out.returncode == 0 and int(out.stdout) == len(E.RECIPES), out.stderr


@pytest.mark.parametrize("height", [36, 72, 120])
def test_the_king_is_as_tall_as_it_says_with_its_cross(height):
    text = f"a chess king {height} mm tall"
    assert size(text)[2] == pytest.approx(height, abs=0.01)
    assert E.recipe_of(ask(text).spec)[1]["height"] == pytest.approx(height)


@pytest.mark.parametrize("width", [30, 70, 180])
def test_a_star_is_as_wide_as_it_says_and_its_points_are_thick_enough(width):
    text = f"a star {width} mm wide"
    assert size(text)[0] == pytest.approx(width, abs=0.02)
    assert E.recipe_of(ask(text).spec)[1]["width"] == pytest.approx(width)
    solid = build_components(ask(text).spec)[1][0].shape
    rim = [f for f in solid.Faces() if f.geomType() == "CYLINDER"]
    assert len(rim) == 5 and min(f.Area() for f in rim) / 5 >= 0.9        # each end, 5 mm thick, is 0.9 mm wide or more: two lines of a 0.4 mm nozzle


@pytest.mark.parametrize("text,span", [("a bridge 100 mm overall length", 60), ("a bridge with a total length of 100 mm", 60), ("a bridge 100 mm end to end", 60), ("a bridge 100 mm long", 100), ("a bridge for a 100 mm gap", 100)])
def test_overall_length_includes_the_tabs(text, span):
    assert E.recipe_of(ask(text).spec)[1]["span"] == span
    assert size(text)[0] == pytest.approx(span + 2 * TAB)


def test_the_size_of_a_hole_is_not_the_span():
    r = ask("a bridge with 6 mm holes")
    assert not any("Read 6 mm as" in a for a in r.action.assumptions) and not r.errors


def test_a_flat_too_shallow_to_drive_the_knob_is_refused():
    r = ask("a knob for a 6 mm shaft with a 0.05 mm flat")
    assert r.spec is None and any("too shallow" in e for e in r.errors)
    assert ask("a knob for a 6 mm shaft with a 1 mm flat").spec and ask("a knob for a 6 mm round shaft").spec


def test_a_headphone_mass_that_is_not_used_is_said():
    assert any("Not used: 3 kg" in a for a in ask("a headphone stand for 3 kg").action.assumptions)
    assert any("with 350 g headphones" in a for a in ask("a headphone stand for 350 g").action.assumptions)


@pytest.mark.parametrize("text", ["a wall hook to hold a phone charger", "a wall hook for a phone charger", "a wall hook to hang a dog collar"])
def test_what_a_hook_holds_is_not_what_is_asked_for(text):
    assert E.recipe_of(ask(text).spec)[0].id == "wall_hook"


def test_an_egg_cup_is_not_a_cup():
    assert E.recipe_of(ask("an egg cup").spec)[0].id == "egg_cup" and E.recipe_of(ask("a cup").spec)[0].id == "cup"


def test_the_small_star_passes_the_checks():
    assert not [c for c in build_design(ask("a star 30 mm wide").spec)["analysis"]["checks"] if c["status"] == "fail"]


@pytest.mark.parametrize("text,load", [("a shelf bracket that holds 10 kg", "10 kg"), ("an l-bracket for a 20 N load", "20 N"), ("a shelf bracket 80 mm wide that holds 5 kg", "5 kg"), ("a hinge for 3 kg", "3 kg")])
def test_a_load_the_sizes_were_not_chosen_for_is_said_and_the_question_it_names_works(text, load):
    r = ask(text)
    assert r.action.assumptions[0] == f"The sizes were not chosen for {load}. Ask “will it hold {load}?” and FORGE runs a strength check."
    assert "ignored" not in " ".join(r.action.assumptions)
    assert ask(f"will it hold {load}?", r.spec).action.action == "simulate"


def test_a_part_without_a_load_says_nothing_about_one():
    assert not any("not chosen for" in a for a in ask("a shelf bracket").action.assumptions + ask("a wall hook for 2 kg").action.assumptions)


# ---- round 8
def test_the_tip_of_the_hook_by_any_name_and_a_second_load_after_or():
    for text in ("a wall hook for 10 kg at the hook's tip, 5 mm thick, 25 mm wide", "a wall hook for 10 kg at the tip, 5 mm thick, 25 mm wide"):
        assert ask(text).errors
    for text in ("a wall hook for 2 kg or up to 20 kg", "a wall hook for 2 kg, or maybe 20 kg"):
        r = ask(text)
        assert r.spec is None and "one load" in r.action.explanation


@pytest.mark.parametrize("said,newtons", [("500 g", 4.905), ("6000 g", 58.86), ("500 grams", 4.905), ("5 kg", 49.05), ("20 N", 20)])
def test_the_strength_question_reads_grams(said, newtons):
    bracket = ask(f"a shelf bracket for {said}")
    assert f"will it hold {said}?" in bracket.action.assumptions[0]
    r = ask(f"will it hold {said}?", bracket.spec)
    assert r.action.load_n == pytest.approx(newtons, abs=0.01) and not any("Load not given" in a for a in r.action.assumptions)


def test_an_overall_length_that_leaves_no_gap_is_refused_and_a_width_is_not_a_length():
    assert ask("a bridge 40 mm overall length").spec is None and "at least 60 mm overall" in ask("a bridge 40 mm overall length").action.explanation
    assert not any("overall" in a for a in ask("a bridge 100 mm overall width").action.assumptions)


def test_the_size_of_letters_is_not_the_size_of_the_plate():
    assert ask('a sign "OPEN" with 100 x 30 mm letters').spec is None
    assert ask("raise the letters 30 mm high", ask('a sign "OPEN"').spec).spec is None
    assert ask("raise the letters", ask('a sign "OPEN" engraved').spec).spec


def test_a_quoted_inscription_is_kept_whole():
    assert any("a sign that says Class of 2026!”" in a for a in ask('a mug that says "Class of 2026!"').action.assumptions)


def test_several_equal_loads_are_added():
    text = " ".join(ask("a hook for two 5 kg bags").action.assumptions)
    assert "For 10 kg hung" in text and "For 5 kg hung" not in text
    assert "For 5 kg hung" in " ".join(ask("two hooks for a 5 kg bag").action.assumptions)


# ---- round 9
@pytest.mark.parametrize("text", ["a wall hook for 2 or up to 20 kg", "a wall hook for 2 kg or up to 20", "a wall hook for 2 kg, or maybe even 20", "a wall hook for 2 to 20 kg", "a desk hook for 5 or 50 lbs"])
def test_two_numbers_that_share_a_weight_ask_for_one(text):
    r = ask(text)
    assert r.spec is None and "one load" in r.action.explanation


@pytest.mark.parametrize("text,rid", [("a wall hook 30 mm wide for 2 kg", "wall_hook"), ("a wall hook for 2 kg or a coaster", "wall_hook"), ("a wall hook for 2 kg, 30 mm wide", "wall_hook"),
                                      ("a wall hook 5 mm thick to hold 2 kg", "wall_hook"), ("a coaster 90 mm or so", "coaster")])
def test_one_load_beside_a_size_is_still_built(text, rid):
    assert E.recipe_of(ask(text).spec)[0].id == rid


def test_letters_and_plate_sizes_are_told_apart():
    assert ask('a sign "OPEN" with letters 100 x 30 mm').spec is None
    r = ask("raise the letters and make the plate 200 mm wide", ask('a sign "OPEN" engraved').spec)
    assert E.panel(r.spec)["values"]["width"] == 200 and r.spec["features"][-1]["mode"] == "add"


def test_an_overall_width_is_the_width():
    assert E.panel(ask("a bridge 100 mm overall width").spec)["values"]["width"] == 100


def test_a_year_in_quotes_and_the_number_of_a_load_are_no_sizes():
    for text in ('a mug that says "Class of 2026!"', "a shelf bracket for 500 grams", "a shelf bracket for 500 g"):
        assert not any(a.startswith("Not used: ") for a in ask(text).action.assumptions), text


@pytest.mark.parametrize("text,mass", [("a wall hook to hold 2 bags of 10 kg each", 20), ("a wall hook for three bags of 2 kg", 6)])
def test_bags_of_a_weight_are_added_but_hooks_are_not(text, mass):
    assert f"For {mass} kg hung" in " ".join(ask(text).action.assumptions)
    rack = " ".join(ask("a key rack with 6 hooks for 1 kg each").action.assumptions)
    assert "1 kg" in rack and "6 kg" not in rack


@pytest.mark.parametrize("text", ["a wall hook for 10 kg to fit 2 screws", "a wall hook for 20 kg to mount with 2 screws", "a key rack for 2 kg to hold 5 sets of keys"])
def test_a_count_after_a_load_is_no_second_load(text):
    assert ask(text).spec
