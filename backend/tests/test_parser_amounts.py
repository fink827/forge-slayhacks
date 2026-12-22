"""Changes BY an amount, the part's one obvious hole, and sizes written the way people write them.

Found on 2026-12-06 by sending about 500 everyday requests through the offline parser: "reduce the
width by 10mm" set the width TO 10 mm, "make the hole bigger" on a wheel grew the wheel, "M3x16
bolt" built an M8 bolt, and "L-bracket 40x30x5" made a bracket 5 mm wide.
"""
import pytest

from forge.ai import RuleInterpreter

R = RuleInterpreter()


def _start(msg):
    spec = R.interpret(msg, None).spec
    assert spec, msg
    return spec


def _edit(spec, msg):
    r = R.interpret(msg, spec)
    assert r.action.action == "modify" and not r.errors, (msg, r.action.explanation, r.errors)
    return {c["name"] if "name" in c else c.get("param"): c for c in r.changes}, r


BRACKET = "L bracket 50 mm base, 40 mm tall, 30 mm wide, 4 mm thick"
WHEEL = "a 65 mm wheel 15 mm wide with a 4 mm shaft"


@pytest.mark.parametrize("msg, param, want", [
    ("reduce the width by 10mm", "width", 20.0),
    ("decrease thickness by 1mm", "thickness", 3.0),
    ("increase the height by 15", "upright_height", 55.0),
    ("make the base 10mm shorter", "base_length", 40.0),
    ("lengthen the base by 20mm", "base_length", 70.0),
    ("cut 5mm off the height", "upright_height", 35.0),
    ("remove 10 mm from the base", "base_length", 40.0),
    ("reduce the width by 10%", "width", 27.0),
    ("add 1 cm to the width", "width", 40.0),
    ("make it 5 mm taller", "upright_height", 45.0),
])
def test_a_change_by_an_amount_moves_the_value_by_that_amount(msg, param, want):
    spec = _start(BRACKET)
    r = R.interpret(msg, spec)
    assert not r.errors, r.errors
    assert r.spec["params"][param] == pytest.approx(want), r.action.explanation
    others = {k: v for k, v in r.spec["params"].items() if k != param}
    assert others == {k: v for k, v in spec["params"].items() if k != param}  # nothing else moved
    assert not any("Not used" in a for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("msg, param, want", [
    ("add 2mm to the diameter", "diameter", 67.0),
    ("subtract 5mm from the width", "width", 10.0),
    ("make the hole 6mm", "bore_diameter", 6.0),
    ("make the hole bigger", "bore_diameter", 5.0),
])
def test_a_wheel_keeps_its_size_when_the_request_is_about_something_else(msg, param, want):
    spec = _start(WHEEL)
    r = R.interpret(msg, spec)
    assert not r.errors, r.errors
    assert r.spec["params"][param] == pytest.approx(want)
    if param != "diameter":
        assert r.spec["params"]["diameter"] == 65.0


def test_hole_sizes_before_the_word_holes():
    r = R.interpret("add six 3 mm mounting holes", _start(WHEEL))
    assert (r.spec["params"]["mounting_holes"], r.spec["params"]["mounting_hole_diameter"], r.spec["params"]["diameter"]) == (6, 3.0, 65.0)
    p = _start("plate 100x60x4 with four 5 mm holes")["params"]
    assert (p["length"], p["width"], p["thickness"], p["corner_hole_diameter"]) == (100.0, 60.0, 4.0, 5.0)
    assert _start("a 60 mm wheel with a 5 mm hole")["params"]["bore_diameter"] == 5.0


def test_bigger_holes_on_a_plate_do_not_scale_the_plate():
    spec = _start("mounting plate 100 x 60 mm, 4 mm thick")
    r = R.interpret("bigger holes", spec)
    p = r.spec["params"]
    assert (p["length"], p["width"]) == (100.0, 60.0)
    assert p["corner_hole_diameter"] > spec["params"]["corner_hole_diameter"]


@pytest.mark.parametrize("msg, size, length", [
    ("M3x16 bolt", "m3", 16.0), ("flat head bolt M3x10", "m3", 10.0), ("M8 x 30 bolt", "m8", 30.0),
    ("M8x1x30 bolt", "m8x1", 30.0), ("M8x1 bolt 25 mm", "m8x1", 25.0),
])
def test_bolt_sizes_written_with_an_x(msg, size, length):
    p = _start(msg)["params"]
    assert (p["size"], p["length"]) == (size, length)


def test_a_small_third_number_on_a_bracket_is_its_thickness():
    r = R.interpret("L-bracket 40x30x5", None)
    p = r.spec["params"]
    assert (p["base_length"], p["upright_height"], p["thickness"]) == (40.0, 30.0, 5.0) and not r.errors
    assert any("thickness" in a for a in r.action.assumptions)
    p = _start("L bracket 40x50x30")["params"]
    assert (p["base_length"], p["upright_height"], p["width"]) == (40.0, 50.0, 30.0)


@pytest.mark.parametrize("msg, template, want", [
    ("helical gear 24 teeth 15 degrees", "spur_gear", {"teeth": 24, "helix_angle": 15.0}),
    ("spur gear 20 teeth 20 degree pressure angle", "spur_gear", {"teeth": 20, "pressure_angle": 20.0, "helix_angle": 0.0}),
    ("gear pair 18 teeth and 45 teeth module 2", "gear_pair", {"pinion_teeth": 18, "gear_teeth": 45, "module": 2.0}),
    ("gears with a 3:1 ratio", "gear_pair", {"pinion_teeth": 18, "gear_teeth": 54}),
    ("belt drive 16:48", "belt_drive", {"driver_teeth": 16, "driven_teeth": 48}),
    ("open top box 80x50x30", "enclosure", {"length": 80.0, "width": 50.0, "height": 30.0, "lid": False}),
    ("robot wheel with rubber tire 70mm", "wheel", {"diameter": 70.0, "include_tire": True}),
])
def test_first_requests_that_used_to_lose_something_silently(msg, template, want):
    r = R.interpret(msg, None)
    assert r.action.action == "create" and r.spec["template"] == template and not r.errors, (r.action.explanation, r.errors)
    got = {k: r.spec["params"][k] for k in want}
    assert got == want


def test_a_nema_17_shaft_is_5_mm_and_the_reply_says_so():
    r = R.interpret("coupler for NEMA 17 shaft to 8mm rod", None)
    p = r.spec["params"]
    assert (p["bore_a_diameter"], p["bore_b_diameter"]) == (5.0, 8.0)
    assert any("NEMA 17" in a and "5 mm" in a for a in r.action.assumptions)


def test_what_is_not_available_is_said():
    r = R.interpret("T5 pulley 20 teeth", None)
    assert r.spec["params"]["teeth"] == 20 and any("T5" in a and "GT2" in a for a in r.action.assumptions)
    r = R.interpret("wheel with 8 spokes", None)
    assert r.spec["params"]["lightening_holes"] == 8 and any("no spokes" in a for a in r.action.assumptions)


@pytest.mark.parametrize("msg, feature", [
    ("block 50x30x20 with 4 holes", {"rows": 2, "cols": 2, "diameter": 5.0}),
    ("block 60x40x15 with a 8mm hole in each corner", {"rows": 2, "cols": 2, "diameter": 8.0, "spacing_x": 36.0, "spacing_y": 16.0}),
    ("block 60x40x15 with four 5 mm holes", {"rows": 2, "cols": 2, "diameter": 5.0}),
    ("block 80x20x10 with 3 holes", {"rows": 1, "cols": 3}),
    ("block 60x60x10 with a 3x3 grid of 4 mm holes", {"rows": 3, "cols": 3, "diameter": 4.0}),
])
def test_several_holes_on_a_block_are_several_holes(msg, feature):
    """These used to make one hole in the middle, with the count read as its diameter."""
    r = R.interpret(msg, None)
    assert r.action.action == "create" and r.spec["template"] == "custom" and not r.errors, r.errors
    (f,) = r.spec["features"]
    assert f["op"] == "grid_holes" and {k: f[k] for k in feature} == feature
    assert any("in from the edges" in a for a in r.action.assumptions)  # the reply says where they went
    assert (f["cols"] - 1) * f["spacing_x"] + f["diameter"] < r.spec["params"]["length"]


def test_one_hole_on_a_block_is_still_one_hole():
    r = R.interpret("block 40x40x10 with a 6 mm hole at x=5 y=5", None)
    assert r.spec["features"] == [{"op": "hole", "x": 5.0, "y": 5.0, "diameter": 6.0, "depth": 0}]


@pytest.mark.parametrize("msg, template, want", [
    ("plate 100x60x4 with a 3x3 grid of holes", "mounting_plate",
     {"length": 100.0, "width": 60.0, "thickness": 4.0, "pattern": "grid", "grid_rows": 3, "grid_cols": 3,
      "grid_spacing_x": 38.0, "grid_spacing_y": 18.0}),
    ("plate 120x80 with a 4x2 grid of 5 mm holes", "mounting_plate",
     {"pattern": "grid", "grid_rows": 2, "grid_cols": 4, "pattern_hole_diameter": 5.0, "corner_hole_diameter": 3.4}),
    ("mounting plate 5 inch x 3 inch", "mounting_plate", {"length": 127.0, "width": 76.2}),
    ("case 5cm x 5cm x 2cm with 1.5mm walls", "enclosure", {"length": 50.0, "width": 50.0, "height": 20.0, "wall": 1.5}),
    ('box 4" x 3" x 2"', "enclosure", {"length": 101.6, "width": 76.2, "height": 50.8}),
    ("plate 100mm square 5 mm thick", "mounting_plate", {"length": 100.0, "width": 100.0, "thickness": 5.0}),
    ("enclosure with width and length 80 mm", "enclosure", {"length": 80.0, "width": 80.0}),
])
def test_grids_units_on_every_number_and_square(msg, template, want):
    r = R.interpret(msg, None)
    assert r.action.action == "create" and r.spec["template"] == template and not r.errors, (r.action.explanation, r.errors)
    assert {k: r.spec["params"][k] for k in want} == pytest.approx(want)


def test_two_sizes_named_together_both_change():
    box = R.interpret("enclosure 100x60x40", None).spec
    r = R.interpret("make the width and length 80 mm", box)
    assert (r.spec["params"]["length"], r.spec["params"]["width"], r.spec["params"]["height"]) == (80.0, 80.0, 40.0)
    r = R.interpret("set width and height to 50", box)
    assert (r.spec["params"]["length"], r.spec["params"]["width"], r.spec["params"]["height"]) == (100.0, 50.0, 50.0)


@pytest.mark.parametrize("msg, template, typed, read", [
    ("brakcet 60x40", "bracket", "brakcet", "bracket"),
    ("wheal 80mm", "wheel", "wheal", "wheel"),
    ("enclosre 100x60x40", "enclosure", "enclosre", "enclosure"),
    ("pully 20 teeth", "timing_pulley", "pully", "pulley"),
    ("mountng plate 100x60", "mounting_plate", "mountng", "mounting"),
])
def test_a_part_name_with_one_typing_slip_is_read_and_the_reply_says_so(msg, template, typed, read):
    r = R.interpret(msg, None)
    assert r.action.action == "create" and r.spec["template"] == template, r.action.explanation
    assert f"Read “{typed}” as “{read}”." in r.action.assumptions


@pytest.mark.parametrize("msg", ["tennis racket", "wheat grinder", "nickel plated bracket 60x40", "geared motor mount",
                                 "bracket 60x40", "firmly mounted bracket"])
def test_real_words_are_not_corrected(msg):
    assert not any(a.startswith("Read “") and "” as “" in a for a in R.interpret(msg, None).action.assumptions)


@pytest.mark.parametrize("start, msg, name, want, note", [
    ("spur gear 30 teeth module 2", "add 20 teeth", "teeth", 50, "Added 20: 30 → 50."),
    ("spur gear 30 teeth module 2", "remove 4 teeth", "teeth", 26, "Removed 4: 30 → 26."),
    ("spur gear 30 teeth module 2", "add 10 more teeth", "teeth", 40, None),
    ("spur gear 30 teeth module 2", "40 teeth", "teeth", 40, None),
    ("spur gear 30 teeth module 2", "use 24 teeth instead of 30", "teeth", 24, None),
    ("hinge 60mm", "add 2 knuckles", "knuckles", 7, "Added 2: 5 → 7."),
    ("mounting plate 100x60 with 6 holes on a bolt circle", "4 holes instead of 6", "circle_count", 4, None),
    ("mounting plate 100x60 with 6 holes on a bolt circle", "change it to 8 holes", "circle_count", 8, None),
    ("mounting plate 100x60 with 6 holes on a bolt circle", "add 2 holes", "circle_count", 8, "Added 2: 6 → 8."),
    ("mounting plate 100x60", "add six mounting holes", "circle_count", 6, "bolt circle"),
    ("mounting plate 100x60", "make the corner holes 5 mm", "corner_hole_diameter", 5.0, None),
    ("mounting plate 100x60", "remove the corner holes", "corner_holes", False, None),
])
def test_counts_added_removed_and_replaced(start, msg, name, want, note):
    spec = R.interpret(start, None).spec
    r = R.interpret(msg, spec)
    assert r.action.action == "modify" and not r.errors, (r.action.explanation, r.errors)
    assert r.spec["params"][name] == want
    if note:
        assert any(note in a for a in r.action.assumptions), r.action.assumptions
    else:
        assert not any(a.startswith(("Added", "Removed", "Not used")) for a in r.action.assumptions), r.action.assumptions


def test_holes_asked_for_on_a_plate_without_a_layout_go_on_a_bolt_circle_and_the_reply_says_so():
    r = R.interpret("plate 100x60 with 6 holes", None)
    assert (r.spec["params"]["pattern"], r.spec["params"]["circle_count"]) == ("circular", 6)
    assert any("bolt circle" in a for a in r.action.assumptions)
    r = R.interpret("plate 80x80x5 with 4 m5 holes", None)  # four on a new plate are its corner holes
    assert r.spec["params"]["pattern"] == "none" and r.spec["params"]["corner_hole_diameter"] == 5.5


@pytest.mark.parametrize("msg, size, length", [
    ("bolt 1/4 inch 2 inch long", "1/4_20_unc", 50.8),
    ("3/8 inch bolt 50mm", "3/8_16_unc", 50.0),
    ("a quarter inch fine thread bolt, 1 inch long", "1/4_28_unf", 25.4),
    ("0.5 inch long m6 bolt", "m6", 12.7),
])
def test_an_inch_diameter_names_the_thread_and_never_the_length(msg, size, length):
    r = R.interpret(msg, None)
    p = r.spec["params"]
    assert not r.errors and (p["size"], p["length"]) == (size, pytest.approx(length))
    assert size.startswith("m") or any("as the thread size" in a for a in r.action.assumptions)
