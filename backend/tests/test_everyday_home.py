"""The second set of everyday objects (forge/everyday_home.py): a storage bin, a cable holder, a key rack, a toilet roll
holder, a soap dish, a plant pot and its saucer, a bowl, a bookend, a battery holder, a tea light holder and a napkin
holder. Each is a recipe of forge/everyday.py, so tests/test_everyday.py's tests over `E.RECIPES` (a valid printable
default, every size across its range, Params the same as chat, what the reply says) run for these too. Here: what is
particular to them. The phrases were written for these tests; none comes from a held-out set."""
import math

import pytest

from forge import everyday as E, everyday_home as H, fea
from forge.ai import RuleInterpreter
from forge.engine import build_components, export_bytes, volume
from forge.materials import MATERIALS
from forge.spec import default_spec

R = RuleInterpreter()
PLAIN = RuleInterpreter.interpret.__wrapped__   # the parser without the everyday hook


def made(msg, current=None):
    r = R.interpret(msg, current)
    assert r.spec is not None and not r.errors and r.engine == "rules", (msg, r.action.action, r.errors, r.action.explanation)
    recipe, sizes, tail = E.recipe_of(r.spec)
    return r, recipe, sizes


def notes(r):
    return " ".join(r.action.assumptions)


def refused(msg):
    r = R.interpret(msg, None)
    assert r.spec is None and r.errors, (msg, r.action.explanation)
    return " ".join(r.errors)


def test_they_are_registered_as_everyday_recipes_and_the_first_set_is_unchanged():
    assert len(H.HOME) == 12 and all(E.RECIPES[k] is v for k, v in H.HOME.items())
    assert list(E.RECIPES)[:14] == ["phone_stand", "headphone_stand", "desk_hook", "wall_hook", "knob", "drawer_handle", "hose_adapter", "funnel",
                                    "coaster", "pen_holder", "furniture_foot", "leg_cap", "door_stop", "cup_holder"]
    for recipe in H.HOME.values():
        assert PLAIN(R, recipe.example, None).spec is None, recipe.id        # the parser refused each of these: nothing it answered was taken over
        r, got, p = made(recipe.example)
        assert got.id == recipe.id and r.spec["name"] == recipe.name and E.panel(r.spec)["id"] == recipe.id


@pytest.mark.parametrize("msg,rid", [
    ("a storage bin", "storage_bin"), ("a drawer organizer", "storage_bin"), ("a container", "storage_bin"), ("a desk organizer", "storage_bin"),
    ("a cable organizer", "cable_holder"), ("a cable holder for the edge of my desk", "cable_holder"), ("a cable comb", "cable_holder"),
    ("a key rack", "key_rack"), ("a key holder for the wall", "key_rack"), ("a rack for my keys", "key_rack"),
    ("a toilet paper holder", "roll_holder"), ("a loo roll holder", "roll_holder"),
    ("a soap dish with drain slots", "soap_dish"), ("a sponge holder", "soap_dish"),
    ("a flower pot with drainage holes", "plant_pot"), ("a planter", "plant_pot"), ("a plant pot saucer", "saucer"), ("a saucer for a plant pot", "saucer"),
    ("a bowl", "bowl"), ("a dog bowl", "bowl"), ("a trinket dish", "bowl"), ("a bookend", "bookend"), ("two book ends", "bookend"),
    ("an AA battery holder", "battery_holder"), ("a battery holder for 4 AA batteries", "battery_holder"),
    ("a tea light holder", "tea_light_holder"), ("a candle holder", "tea_light_holder"), ("a napkin holder", "napkin_holder"), ("a letter holder", "napkin_holder"),
])
def test_ordinary_names_for_them_are_read(msg, rid):
    r, recipe, _ = made(msg)
    assert recipe.id == rid and "not AI" in notes(r) and not any(a.startswith("Not ") for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("msg,rid,want", [
    ("a storage bin 150 x 100 x 50 mm with 2 dividers", "storage_bin", {"length": 150, "width": 100, "height": 50, "dividers": 2}),
    ("a drawer organizer 200x120x40mm", "storage_bin", {"length": 200, "width": 120, "height": 40}),
    ("a parts bin 20cm long, 8 cm wide with three compartments", "storage_bin", {"length": 200, "width": 80, "dividers": 2}),
    ("a storage bin 6 inches long with 3 mm walls", "storage_bin", {"length": 152.4, "wall": 3}),
    ("a cable organizer for 4 cables", "cable_holder", {"slots": 4, "cable": 5}),
    ("a cable holder for six 8 mm cables", "cable_holder", {"slots": 6, "cable": 8}),
    ("a cable holder with 3 slots, 30 mm deep", "cable_holder", {"slots": 3, "depth": 30}),
    ("a key rack with seven hooks", "key_rack", {"hooks": 7}), ("a 3 hook key rack", "key_rack", {"hooks": 3}),
    ("a key rack for 4 keys, peg spacing 40 mm, with 5 mm screw holes", "key_rack", {"hooks": 4, "spacing": 40, "hole": 5}),
    ("a toilet paper holder with an arm length of 130 mm", "roll_holder", {"reach": 130}),
    ("a soap dish 12 cm long and 70 mm wide", "soap_dish", {"length": 120, "width": 70}),
    ("a soap dish 140 by 80 mm", "soap_dish", {"length": 140, "width": 80}),
    ("a flower pot 6 inches across with 3 drainage holes", "plant_pot", {"top": 152.4, "holes": 3}),
    ("a planter 15 cm tall with 6 holes", "plant_pot", {"height": 150, "holes": 6}),
    ("a plant pot saucer 150 mm", "saucer", {"diameter": 150}), ("a 150 mm bowl 60 mm deep", "bowl", {"diameter": 150, "height": 60}),
    ("a bookend 180 mm tall and 12 cm wide", "bookend", {"height": 180, "width": 120}),
    ("a 8 AA battery holder", "battery_holder", {"cells": 8, "cell": 14.5}),
    ("a battery holder for six AAA batteries", "battery_holder", {"cells": 6, "cell": 10.5, "depth": 22}),
    ("a battery holder for 18.5 mm cells, pocket depth 40 mm", "battery_holder", {"cell": 18.5, "depth": 40}),
    ("a tea light holder for a 40 mm tealight with 8 mm walls", "tea_light_holder", {"cup": 40, "wall": 8}),
    ("a napkin holder 15 cm wide with a 40 mm slot", "napkin_holder", {"width": 150, "slot": 40}),
])
def test_stated_sizes_and_counts_are_the_parts(msg, rid, want):
    r, recipe, p = made(msg)
    assert recipe.id == rid and {k: p[k] for k in want} == pytest.approx(want, abs=1e-3), (p, notes(r))
    assert "Not used" not in notes(r) and "Not understood" not in notes(r) and "Print it" not in r.action.assumptions[0], r.action.assumptions


@pytest.mark.parametrize("msg,why", [
    ("a storage bin with 9 dividers", "The dividers of a storage bin can be 0 to 5 pcs; 9 pcs was asked for."),
    ("a storage bin 60 mm long with 5 dividers", "FORGE keeps at least 12 mm"),
    ("a storage bin 1 m long", "The length of a storage bin can be 40 to 300 mm; 1000 mm was asked for."),
    ("a key rack with 12 hooks", "The hooks of a key rack can be 2 to 7 pcs; 12 pcs was asked for."),
    ("a key rack with pegs 20 mm apart and a peg diameter of 12 mm", "must be at least 24 mm apart"),
    ("a battery holder for 7 AA batteries", "their number must be even (7 was asked for): say 6 or 8."),
    ("a plant pot 200 mm across and 40 mm tall", "must be at least 60 mm tall"),
    ("a bowl 50 mm across with 6 mm walls", "under 16 mm of floor inside"),
    ("a tea light holder for a 20 mm tealight", "The tea light diameter of a tea light holder can be 30 to 80 mm; 20 mm was asked for."),
])
def test_a_size_that_cannot_be_met_is_refused_with_the_reason(msg, why):
    assert why in refused(msg)


def test_a_count_that_is_not_whole_is_refused_from_params():
    for msg, name in (("a key rack", "hooks"), ("a storage bin", "dividers"), ("a holder for 4 AA batteries", "cells"), ("a plant pot", "holes"),
                      ("a cable organizer", "slots")):
        spec = made(msg)[0].spec
        with pytest.raises(Exception) as bad:
            E.resize(spec, {name: 2.5})
        assert "must be a whole number (2.5 was asked for)" in " ".join(bad.value.errors), name
        new, _ = E.resize(spec, {name: 3})
        assert E.recipe_of(new)[1][name] == 3 and build_components(new)[1][0].shape.isValid()


def test_what_a_request_says_it_has_is_made_or_said_first():
    r, _, _ = made("a container with a lid")
    assert r.action.assumptions[0].startswith("Not made: “with a lid”") and "No lid." in notes(r)
    r, _, _ = made("a plant pot with a saucer")
    assert r.action.assumptions[0].startswith("Not made: “with a saucer”") and "say “a saucer for a 90 mm pot”" in notes(r)
    r, _, _ = made("a bookend that holds 5 kg")
    assert r.action.assumptions[0].startswith("Not used: 5 kg — FORGE has no estimate of what a bookend carries.")
    r, _, p = made("two bookends")
    assert r.action.assumptions[0] == "This is one bookend: FORGE builds one part per request. Print it 2 times."
    r = R.interpret("a plant pot and a saucer", None)
    assert r.spec is None and "That names two things, a plant pot and a saucer" in r.help["reason"]
    r = R.interpret("a salad bowl", None)          # a word beside the name that no rule knows: asked, not guessed
    assert r.spec is None and "don't know “salad bowl”" in r.help["reason"]


def test_the_pot_and_its_saucer_fit_each_other():
    r, _, pot = made("a plant pot")
    base = H._POT["foot"] * pot["top"]
    assert f"say “a saucer for a {base:g} mm pot”" in notes(r)
    r, _, s = made(f"a saucer for a {base:g} mm pot")
    assert "Read 90 mm as the pot's diameter at its base." in notes(r)
    inside = H._saucer_inside(s)
    assert base + H._SAUCER_ROOM <= inside < base + H._SAUCER_ROOM + 2 and s["diameter"] == round(s["diameter"])
    # measured on the solid: the saucer's floor is flat and open that far out, the pot has its holes
    shape = build_components(r.spec)[1][0].shape
    floor = max(2.0, s["wall"])
    assert shape.isInside((inside / 2 - 0.3, 0, floor - 0.3)) and not shape.isInside((inside / 2 - 0.3, 0, floor + 0.3))
    pot_shape = build_components(made("a plant pot with 4 drainage holes")[0].spec)[1][0].shape
    ring = base / 4                                   # the holes stand on a circle half as wide as the base
    assert not pot_shape.isInside((ring, 0, 1.5)) and pot_shape.isInside((ring * math.cos(math.pi / 4), ring * math.sin(math.pi / 4), 1.5))
    one = build_components(made("a plant pot with 1 drainage hole")[0].spec)[1][0].shape
    assert not one.isInside((0, 0, 1.5)) and one.isInside((ring, 0, 1.5))


def test_the_bins_compartments_are_the_size_the_reply_says():
    r, _, p = made("a storage bin 150 x 100 x 50 mm with 2 dividers")
    assert "3 compartments, each 47.33 × 96 mm inside and 48 mm deep" in notes(r)
    shape = build_components(r.spec)[1][0].shape
    cell = (150 - 2 * 2 - 2 * 2) / 3
    first_divider = -75 + 2 + cell + 1
    assert shape.isInside((first_divider, 0, 25)) and not shape.isInside((first_divider - 2, 0, 25)) and not shape.isInside((first_divider + 2, 0, 25))
    solid = 150 * 100 * 50 - (4 - math.pi) * 16 * 50
    inner_radius = 4 - 2  # outside radius less the wall
    hollow = 3 * (cell * 96 - (4 - math.pi) * inner_radius**2) * 48
    assert volume(shape) == pytest.approx(solid - hollow, rel=1e-3)


def test_the_battery_pockets_are_the_cited_cell_plus_room():
    assert (H.AA, H.AAA) == ({"d": 14.5, "l": 50.5}, {"d": 10.5, "l": 44.5})      # as read in Wikipedia on 2026-12-16; named in the module
    r, _, p = made("a holder for 4 AA batteries")
    assert "it has no contacts and powers nothing" in notes(r) and "IEC 60086-2, as given in Wikipedia" in notes(r) and "stands 25.5 mm out" in notes(r)
    assert [f["diameter"] for f in r.spec["features"][1:]] == [15.0] * 4 and all(f["depth"] == 25 for f in r.spec["features"][1:])
    r, _, p = made("a battery holder for 12 AAA batteries")
    assert "Sized for AAA cells." in r.action.assumptions and "12 pockets in two rows, each 11 mm across" in notes(r) and len(r.spec["features"]) == 13
    r, _, p = made("a battery holder for 18.5 mm cells")        # a cell with no cited size: no standard is claimed
    assert "Measure your cells." in notes(r) and "IEC" not in notes(r)


def test_heat_water_and_food_are_said_where_they_matter():
    r, _, _ = made("a tea light holder")
    assert "made for an LED tea light" in notes(r) and "has not been checked with a flame" in notes(r) and "Never leave a burning candle in it." in notes(r)
    assert f"PLA at about {MATERIALS['pla']['max_temp_c']:g} °C in FORGE's table" in notes(r) and "about 38 mm across and 16 mm high (Wikipedia)" in notes(r)
    assert "Read it as a holder for a tea light; FORGE has no recipe for a taller candle." in made("a candle holder")[0].action.assumptions
    assert "not rated for food" in notes(made("a dog bowl")[0]) and "not rated for food" in notes(made("a storage bin")[0])
    assert "the water runs out underneath" in notes(made("a soap dish")[0])
    said = notes(made("a plant pot")[0])
    assert "water runs out" in said and "watertight between its layers is not checked" in said and "can sag" in said
    for rid in H.HOME:          # nothing promises that it holds
        said = notes(made(H.HOME[rid].example)[0]).lower()
        assert "will hold" not in said.replace("“will it hold", "") and "guarantee" not in said and "safe" not in said.replace("safety factor", "")


# ----------------------------------------------------------------------------- a load is read as a load
def _peg_sf(p, kg, material="pla"):
    """By hand: a round cantilever with the load at its end, σ = 32·F·L / (π·d³), against the material's listed strength."""
    return MATERIALS[material]["tensile_mpa"] / (32 * kg * 9.81 * (p["reach"] + (1.5 if "hooks" in p else 2)) / (math.pi * p["diameter"] ** 3))


def test_a_load_on_the_key_rack_or_the_roll_holder_is_estimated_by_hand_with_its_formula():
    r, _, p = made("a key rack with 5 hooks")
    assert f"Beam estimate: {H.peg_stress(8, 26.5):.1f} MPa" in notes(r) and "σ = 32·F·L / (π·d³)" in notes(r) and "the weakest way" in notes(r)
    assert H.peg_stress(8, 26.5) == pytest.approx(32 * 9.81 * 26.5 / (math.pi * 8 ** 3))
    r, _, p = made("a key rack that holds 2 kg")
    assert p["diameter"] == 8 and f"a safety factor of {_peg_sf(p, 2):.1f} on PLA's listed 50 MPa" in notes(r) and "An estimate, not a promise" in notes(r)
    r, _, p = made("a key rack that holds 5 kg")                  # the default peg has 1.9: made thicker, and the reply says so
    assert p["diameter"] > 8 and _peg_sf(p, 5) >= E.SF_AIM and _peg_sf({**p, "diameter": p["diameter"] - 0.5}, 5) < E.SF_AIM
    assert f"Pegs made {p['diameter']:g} mm across for the 5 kg" in notes(r)
    r, _, p = made("a key rack with a peg diameter of 8 mm that holds 4 kg")     # a stated size is kept; between 2 and 4 it says so
    assert p["diameter"] == 8 and E.SF_LEAST <= _peg_sf(p, 4) < E.SF_AIM and "under the 4 FORGE aims for" in notes(r)
    why = refused("a key rack that holds 40 kg")
    assert "FORGE does not build it for a load with less than 2" in why and "safety factor of 1.3" in why
    r, _, p = made("a toilet roll holder that holds 3 kg in PETG")
    assert f"a safety factor of {_peg_sf(p, 3, 'petg'):.1f} on PETG's listed" in notes(r)


def test_strength_checks_hold_and_load_them_as_they_are_used():
    for msg, sentence in (("a key rack with 5 hooks", "Screwed to the wall by its back face; the load pulls down the wall on the end of the leftmost peg."),
                          ("a toilet roll holder", "Screwed to the wall by its back face; the load pulls down the wall on the end of its arm.")):
        r, recipe, p = made(msg)
        s = fea.suggest(r.spec)
        assert s["description"] == sentence and s["direction"] == [0.0, -1.0, 0.0]
        faces = {f["id"]: f for f in fea._faces_info(build_components(r.spec)[1][0].shape)}
        assert s["fixtures"] and all(faces[i]["normal"][2] < -0.99 and faces[i]["center"][2] == pytest.approx(0) for i in s["fixtures"])
        top = p["thickness"] + p["reach"] + (1.5 if recipe.id == "key_rack" else 2.0)
        assert len(s["load_faces"]) == 1 and all(faces[i]["center"][2] == pytest.approx(top) for i in s["load_faces"])
        if recipe.id == "key_rack":
            assert faces[s["load_faces"][0]]["center"][0] == pytest.approx(-(p["hooks"] - 1) * p["spacing"] / 2)
    # the ones that stand on their bottom face keep the general suggestion, and the first set's are as they were
    assert fea.suggest(made("a bowl")[0].spec)["description"] == "Standing on its bottom face; the load pushes down on its top face."
    assert "Screwed to the wall by its back face; the load hangs on the hook's arm" in fea.suggest(made("a coat hook")[0].spec)["description"]


@pytest.mark.skipif(not fea.available(), reason="needs gmsh")
def test_the_arms_beam_estimate_agrees_with_the_finite_element_run():
    """1 kg on the end of the roll holder's arm: FORGE's linear-static run against σ = 32·F·L / (π·d³), measured from the
    plate's face to the load. The run's peak sits in the sharp corner at the root, so it may read higher, never far lower."""
    r, _, p = made("a toilet roll holder")
    s = fea.suggest(r.spec)
    out = fea.run_fea(r.spec, {"fixtures": s["fixtures"], "quality": "normal",
                               "loads": [{"faces": s["load_faces"], "force_n": 9.81, "direction": s["direction"]}]})["results"]
    beam = H.peg_stress(p["diameter"], p["reach"] + 2)
    assert 0.7 * beam <= out["max_von_mises_mpa"] <= 2.5 * beam, (beam, out["max_von_mises_mpa"])
    assert out["safety_factor_p99"] > 10


# ----------------------------------------------------------------------------- nothing that worked changes
SAME = ["a cable clip for a 5 mm cable", "a cable clip for my desk", "a storage tray", "a toothbrush holder", "a shelf bracket",
        "a curtain rod bracket", "a desk name plate", "a towel hook", "a coat hook", "a pen holder", "a cup holder", "a small box with a lid",
        "a ring dish", "a cup", "a shelf pin", "a pegboard hook", "a key hook", "a wall hook with two hooks", "a paper towel holder",
        "what is a bowl?", "a bowl gear", "a coaster 150 x 100", "a phone stand and a coaster"]


@pytest.mark.parametrize("msg", SAME)
def test_requests_for_other_things_are_answered_as_before(msg, monkeypatch):
    """With the second set registered and without it: the same answer, to requests the parser builds itself, to the first
    set's objects and to things nothing here makes."""
    with_home = R.interpret(msg, None)
    for k in H.HOME:
        monkeypatch.delitem(E.RECIPES, k)
    monkeypatch.setattr(E, "_norm", H._norm.__defaults__[0])
    without = R.interpret(msg, None)
    assert (with_home.action.model_dump(), with_home.spec, with_home.errors, with_home.help) == (without.action.model_dump(), without.spec, without.errors, without.help)


def test_a_change_to_a_made_part_is_read_and_another_object_starts_a_new_one():
    cur = made("a key rack with 5 hooks")[0].spec
    r = R.interpret("6 hooks", cur)
    assert r.action.action == "modify" and E.recipe_of(r.spec)[1]["hooks"] == 6 and "hooks 5 → 6 pcs" in r.action.explanation
    r = R.interpret("make the pegs 10 mm longer", cur)
    assert E.recipe_of(r.spec)[1]["reach"] == 35
    r = R.interpret("9 hooks", cur)
    assert r.spec is None and r.errors == ["The hooks of a key rack can be 2 to 7 pcs; 9 pcs was asked for."]
    r, recipe, _ = made("a soap dish", cur)
    assert recipe.id == "soap_dish" and r.action.action == "create"
    r, recipe, _ = made("a bowl", default_spec("enclosure"))
    assert recipe.id == "bowl"


def test_every_default_is_a_closed_mesh_of_the_solids_volume():
    for recipe in H.HOME.values():
        spec = made(recipe.example)[0].spec
        data, report = export_bytes(spec, "stl")
        assert report["ok"] and len(data) > 1000, recipe.id


def test_r6_peg_end():
    assert "28 MPa" in refused("a key rack for 3 kg, peg diameter 5 mm, peg length 10 mm")


@pytest.mark.parametrize("msg", ["a saucer for a 300 mm pot", "a saucer for a 150 mm pot, diameter 100 mm"])
def test_r6_saucer_limit(msg):
    assert "flat floor" in refused(msg)


def test_r6_saucer_clearance():
    r, _, p = made("a saucer for a 100 mm pot, diameter 160 mm")
    assert f"{H._saucer_inside(p) - 100:g} mm more than the pot" in notes(r)


@pytest.mark.parametrize("part", ["key rack", "toilet roll holder"])
def test_r6_screws(part):
    assert "4 mm screws" not in notes(made(f"a {part} with 3 mm holes")[0])


def test_a_storage_box_is_an_open_bin_and_one_with_a_lid_is_the_enclosure():
    """Changed on purpose in the second release of Dec 17: a household box was the electronics enclosure before."""
    r = R.interpret("a storage box", None)
    assert E.recipe_of(r.spec)[0].id == "storage_bin" and any("Say “an enclosure”" in a for a in r.action.assumptions)
    assert R.interpret("a storage box with a lid", None).spec["template"] == "enclosure"
