"""The size-and-object reader (forge/sizes.py, forge/objects.py, forge/reading.py), 2026-12-16.

Every part here is built for real and its volume and bounding box compared with a hand calculation written next
to the assertion. The sentences are written for these tests, in the manner of what newcomers type.
"""
import math

import pytest

from forge.ai import RuleInterpreter
from forge.engine import build_components
from forge.objects import find_head, read
from forge.sizes import read_sizes, scan

PI = math.pi


def parse(text, current=None):
    return RuleInterpreter().interpret(text, current)


def built(text):
    r = parse(text)
    assert r.spec and not r.errors, (r.action.explanation, r.errors)
    return r.spec


def solid(text):
    """(spec, volume, sorted bounding box) of the part a sentence builds."""
    spec = built(text)
    shape = build_components(spec)[1][0].shape
    box = shape.BoundingBox()
    return spec, shape.Volume(), sorted((box.xlen, box.ylen, box.zlen))


def asked(text):
    r = parse(text)
    assert r.spec is None and r.action.action in ("clarify", "unsupported"), r.action.explanation
    return r


# ------------------------------------------------------------------------------------------------ sizes as tuples
@pytest.mark.parametrize("text,want", [
    ("bush needed OD 22 ID 14 length 30 all mm", [(22, "outer", None), (14, "inner", None), (30, "length", None)]),
    ("a plate 8 wide, 12 long and 0.5 cm thick", [(80, "width", "plate"), (120, "length", None), (5, "thickness", None)]),
    ("a rod a foot long and half an inch thick", [(304.8, "length", "rod"), (12.7, "thickness", None)]),
    ("curtain rod, diameter 1 inch and length 1.2 metres", [(25.4, "diameter", None), (1200, "length", None)]),
    ("washer 7 cm outside and 6 cm inside", [(70, "outer", None), (60, "inner", None)]),
    ("two 6 mm holes on 4 inch centres", [(6, None, "hole"), (101.6, "spacing", None)]),
])
def test_every_size_is_read_with_its_unit_cue_and_noun(text, want):
    got = [(s.mm, s.cue, s.noun) for s in read_sizes(text)]
    assert len(got) == len(want), got
    for (mm, cue, noun), (wmm, wcue, wnoun) in zip(got, want):
        assert mm == pytest.approx(wmm) and cue == wcue and noun == wnoun, got


def test_a_thread_name_is_not_a_size_and_a_count_is_not_a_size():
    sc = scan("hex standoff 15 mm tall threaded M2.5 both ends, with eight holes")
    assert [s.mm for s in sc.sizes] == [15.0]
    assert sc.threads and sc.count_of("hole") == 8


# ------------------------------------------------------------------------------------------------ the head noun
@pytest.mark.parametrize("text,head", [
    ("for my arcade buttons put two 28 mm holes in a 100 by 50 mm panel", "panel"),
    ("in woodshop we have to draw a block 4 in long", "block"),
    ("a washer to go over a 1/2 inch axle", "washer"),
    ("we use a peg board in class and I need a straight peg 9 mm thick", "peg"),
    ("put a 12 mm hole down the middle of a 30 mm cube", "cube"),
    ("a spacer for an M5 bolt", "spacer"),
])
def test_the_object_is_the_head_noun_not_what_it_is_for(text, head):
    kind, _, word, _ = find_head(scan(text).text)
    assert (kind, word) == ("made", head)


@pytest.mark.parametrize("text,word", [("a hook that screws to the wall", "hook"), ("a pipe clamp for 22 mm copper", "pipe clamp"),
                                       ("the whole little winch with a crank", "winch")])
def test_a_thing_forge_does_not_make_is_named_as_such(text, word):
    kind, _, got, _ = find_head(scan(text).text)
    assert kind in ("everyday", "machine") and got == word


# ------------------------------------------------------------------------------------------------ stock shapes, built
def test_rod_diameter_and_length():
    spec, v, box = solid("I need a rod 10 mm in diameter and 100 mm long")
    assert v == pytest.approx(PI * 5 ** 2 * 100, rel=1e-4)          # 7853.98
    assert box == pytest.approx([10, 10, 100], abs=1e-3)


def test_thick_on_a_round_part_is_its_diameter():
    spec, v, box = solid("We use a peg board in class and I need a straight peg 9 mm thick and 40 mm long")
    assert v == pytest.approx(PI * 4.5 ** 2 * 40, rel=1e-4)         # 2544.69
    assert box == pytest.approx([9, 9, 40], abs=1e-3)


def test_dia_a_x_b_is_diameter_by_length_and_cut_to_is_the_length():
    _, v, box = solid("3 mm diameter dowel pin cut to 2 cm")
    assert v == pytest.approx(PI * 1.5 ** 2 * 20, rel=1e-4) and box == pytest.approx([3, 3, 20], abs=1e-3)
    _, v, box = solid("an axle 90mm end to end and 5mm round")
    assert v == pytest.approx(PI * 2.5 ** 2 * 90, rel=1e-4) and box == pytest.approx([5, 5, 90], abs=1e-3)


def test_a_rod_longer_than_forge_makes_is_asked_about_not_shortened():
    r = asked("Round rod for a curtain, diameter 1 inch and length 1.2 metres, solid")
    assert "1200 mm" in r.action.explanation and "1000 mm" in r.action.explanation
    assert len(r.action.explanation) < 200


def test_shaft_with_a_flat_of_stated_size():
    spec, v, box = solid("shaft dia 4mm x 180mm with a flat 12 mm long and 0.5 mm deep on one end")
    # a chord 0.5 mm into a 4 mm circle cuts a segment of r²·acos((r-h)/r) - (r-h)·sqrt(2rh-h²) = 0.90662 mm²
    segment = 4 * math.acos(0.75) - 1.5 * math.sqrt(1.75)
    assert v == pytest.approx(PI * 2 ** 2 * 180 - segment * 12, rel=1e-4)     # 2251.07
    assert box == pytest.approx([4, 4, 180], abs=1e-3)


def test_a_flat_without_sizes_says_which_sizes_it_used():
    r = parse("shaft for rc boat dia 4mm x 180mm with a flat filed on one end")
    assert r.spec["params"]["diameter"] == 4 and r.spec["params"]["height"] == 180
    assert any("flat" in a and "12 mm long" in a and "0.5 mm deep" in a for a in r.action.assumptions)


def test_stepped_shaft_from_diameters_each_with_its_length():
    _, v, box = solid("a stepped shaft with a 20 mm diameter for the first 50 mm then 12 mm diameter for another 30 mm")
    assert v == pytest.approx(PI * 10 ** 2 * 50 + PI * 6 ** 2 * 30, rel=1e-4)   # 19100.88
    assert box == pytest.approx([20, 20, 80], abs=1e-3)


def test_pin_with_a_cross_hole_at_a_stated_distance():
    spec, v, box = solid("a hinge pin 6 mm diameter by 45 mm long with a 2 mm cross hole 5 mm from the end")
    plain = PI * 3 ** 2 * 45
    # the hole's length through the pin is between sqrt(6² - 2²) = 5.657 mm (at its edge) and 6 mm (on the axis)
    assert plain - PI * 1 ** 2 * 6 < v < plain - PI * 1 ** 2 * math.sqrt(32)
    assert box == pytest.approx([6, 6, 45], abs=1e-3)
    assert spec["features"][0]["path"][0][2] == 5


def test_square_bar_side_and_length():
    _, v, box = solid("want a bit of square bar 10mm on a side by a foot long")
    assert v == pytest.approx(10 * 10 * 304.8, rel=1e-4)            # 30480
    assert box == pytest.approx([10, 10, 304.8], abs=1e-3)


def test_block_in_inches_and_fractions():
    _, v, box = solid("In woodshop we have to draw a block 4 in long 2 in wide and 3/4 in high.")
    assert v == pytest.approx(101.6 * 50.8 * 19.05, rel=1e-4)       # 98322.4
    assert box == pytest.approx([19.05, 50.8, 101.6], abs=1e-3)


def test_cube_with_a_hole_down_the_middle():
    _, v, box = solid("Put a 12mm hole straight down the middle of a 30 mm cube for me.")
    assert v == pytest.approx(30 ** 3 - PI * 6 ** 2 * 30, rel=1e-4)  # 23607.08
    assert box == pytest.approx([30, 30, 30], abs=1e-3)


def test_panel_with_two_holes_on_a_spacing():
    spec, v, box = solid("For mounting my arcade buttons put two 28 mm holes 40 mm apart centre to centre in a 100 by 50 mm panel.")
    assert v == pytest.approx(100 * 50 * 3 - 2 * PI * 14 ** 2 * 3, rel=1e-4)    # 11305.49, at the 3 mm said in the reply
    assert box == pytest.approx([3, 50, 100], abs=1e-3)
    assert sorted(f["x"] for f in spec["features"]) == [-20, 20]
    assert any("Thickness not given" in a for a in parse(
        "put two 28 mm holes 40 mm apart in a 100 by 50 mm panel").action.assumptions)


def test_strip_with_two_holes_on_inch_centres():
    spec, v, box = solid("two holes in a strip of steel please, strip is 5 inches by 1 inch by 1/8 inch and holes are 6mm dia on 4 inch centers")
    assert v == pytest.approx(127 * 25.4 * 3.175 - 2 * PI * 3 ** 2 * 3.175, rel=1e-4)   # 10062.37
    assert box == pytest.approx([3.175, 25.4, 127], abs=1e-3)
    assert sorted(f["x"] for f in spec["features"]) == pytest.approx([-50.8, 50.8])
    assert all(f["diameter"] == 6 for f in spec["features"])


def test_plate_with_corner_holes_at_a_stated_inset():
    spec, v, box = solid("a flat plate 120 x 70 x 4 mm with a 5 mm hole in each corner, centres 8 mm in from both edges")
    assert v == pytest.approx(120 * 70 * 4 - 4 * PI * 2.5 ** 2 * 4, rel=1e-4)    # 33285.84
    assert box == pytest.approx([4, 70, 120], abs=1e-3)
    assert sorted((abs(f["x"]), abs(f["y"])) for f in spec["features"]) == [(52, 27)] * 4


def test_washer_outside_and_inside():
    spec, v, box = solid("Big flat rubber washer for a jam jar lid, 7 cm outside and 6 cm inside, 3 mm thick")
    assert v == pytest.approx(PI / 4 * (70 ** 2 - 60 ** 2) * 3, rel=1e-4)        # 3063.05
    assert box == pytest.approx([3, 70, 70], abs=1e-3)


def test_washer_over_an_axle_takes_the_hole_that_is_stated():
    _, v, box = solid("washer for my garden cart, it goes over a 1/2 inch axle, make the hole 13 mm and 32 mm outside, 2 mm thick")
    assert v == pytest.approx(PI / 4 * (32 ** 2 - 13 ** 2) * 2, rel=1e-4)        # 1343.03
    assert box == pytest.approx([2, 32, 32], abs=1e-3)


def test_tube_and_bush_outside_inside_length():
    _, v, box = solid("brass bush 16mm od 12mm id length 25mm no lip on it")
    assert v == pytest.approx(PI / 4 * (16 ** 2 - 12 ** 2) * 25, rel=1e-4)       # 2199.11
    assert box == pytest.approx([16, 16, 25], abs=1e-3)
    _, v, box = solid("Spaver tube pls 3/8 inch long, outside 10mm inside 4mm")
    assert v == pytest.approx(PI / 4 * (10 ** 2 - 4 ** 2) * 9.525, rel=1e-4)     # 628.39
    assert box == pytest.approx([9.525, 10, 10], abs=1e-3)


def test_spacer_tube_with_a_cross_hole():
    spec, v, box = solid("spacer tube OD 16 ID 10.5 length 32 all mm, cross drill 3mm through both walls 5mm from one end")
    plain = PI / 4 * (16 ** 2 - 10.5 ** 2) * 32
    wall = (16 - 10.5) / 2
    assert plain - 2 * PI * 1.5 ** 2 * wall * 1.1 < v < plain - 2 * PI * 1.5 ** 2 * wall * 0.9   # two walls drilled
    assert box == pytest.approx([16, 16, 32], abs=1e-3)


def test_flanged_bush():
    _, v, box = solid("Model a flanged bush for me in mm, bore 8, body diameter 12, flange diameter 18, flange thickness 2 and overall length 14.")
    assert v == pytest.approx(PI / 4 * ((12 ** 2 - 8 ** 2) * 12 + (18 ** 2 - 8 ** 2) * 2), rel=1e-4)   # 1162.39
    assert box == pytest.approx([14, 18, 18], abs=1e-3)


def test_blind_flange_with_a_bolt_circle():
    spec, v, box = solid("Could I have a blind flange 6 inches across, 10mm thick, with eight 9mm holes on a 120mm bolt circle?")
    assert v == pytest.approx(PI / 4 * 152.4 ** 2 * 10 - 8 * PI / 4 * 9 ** 2 * 10, rel=1e-4)           # 177325.3
    assert box == pytest.approx([10, 152.4, 152.4], abs=1e-3)


def test_flange_without_its_sizes_asks_for_exactly_those():
    r = asked("a round flange with four bolt holes and a clear opening of 2 inches")
    for name in ("outside diameter", "thickness", "bolt circle", "bolt hole diameter"):
        assert name in r.action.explanation
    assert "bore" not in r.action.explanation.split("need")[1]      # the clear opening is the bore: not asked again


def test_wedge_tapering_to_nothing():
    _, v, box = solid("A little wedge block to level the bookcase, taper it from 8mm down to nothing over 60mm, 20 mm wide.")
    assert v == pytest.approx(0.5 * 60 * 8 * 20, rel=2e-3)          # 4800: a triangle 60 x 8, 20 wide
    assert box == pytest.approx([8, 20, 60], abs=1e-2)


def test_grooved_pulley_keeps_outside_and_bore():
    spec, v, box = solid("Let's see a V belt pulley for my old lathe, 3 inches outside with a 14 mm shaft hole, 15 mm wide.")
    assert box == pytest.approx([15, 76.2, 76.2], abs=1e-3)
    plain = PI / 4 * (76.2 ** 2 - 14 ** 2) * 15                     # 65097: the same pulley with no groove
    assert 0.8 * plain < v < plain
    assert min(r for r, _ in spec["features"][0]["profile"]) == 7   # the 14 mm hole


def test_a_pulley_for_string_without_sizes_asks_for_them():
    r = asked("Our physics class needs a pulley we can run a bit of string over.")
    assert "outside diameter" in r.action.explanation and "axle" in r.action.explanation


def test_u_bracket_between_the_cheeks():
    spec, v, box = solid("After a U bracket with 42mm between the cheeks and an 8mm hole through both for a pivot.")
    p = spec["params"]
    assert spec["template"] == "sheet_metal_bracket" and p["form"] == "u_channel"
    assert p["flange_b"] - 2 * p["thickness"] == pytest.approx(42)   # inside to inside
    assert (p["holes_a"], p["holes_c"], p["holes_b"], p["hole_diameter"]) == (1, 1, 0, 8)
    assert any(d == pytest.approx(46, abs=1e-3) for d in box)        # 42 + two 2 mm cheeks, measured on the solid


# ------------------------------------------------------------------------------------------------ part types
def test_bracket_legs_by_what_the_sentence_says_of_each():
    p = built("Little L bracket for the shelf over my bench, 2 inches up the wall and 35mm under the wood please")["params"]
    assert (p["upright_height"], p["base_length"]) == (pytest.approx(50.8), 35)
    p = built("Will you do a triangular shelf support with equal 150 mm arms and a diagonal brace")["params"]
    assert (p["upright_height"], p["base_length"], p["gusset"]) == (150, 150, True)


def test_box_sizes_and_a_lid_kind_forge_does_not_make_is_said_first():
    r = parse("Could the box be 8cm long by 5cm wide by 3cm high on the outside with 2mm walls and a lid that snaps on?")
    p = r.spec["params"]
    assert r.spec["template"] == "enclosure" and (p["length"], p["width"], p["height"], p["wall"]) == (80, 50, 30, 2)
    assert "lift-off" in r.action.explanation.split("Created")[0]


def test_inside_sizes_of_a_box_are_inside():
    p = built("a box 60 mm long, 40 mm wide and 20 mm high inside, with 2 mm walls")["params"]
    assert (p["length"], p["width"]) == (64, 44) and p["height"] == pytest.approx(20 + p["floor"])


# ------------------------------------------------------------------------------------------------ never the wrong part
@pytest.mark.parametrize("text,word", [
    ("What would a bolt with a loop instead of a head look like?", "eye bolt"),
    ("Knurled thumb nut to fit M5 please, my fingers keep slipping", "thumb nut"),
    ("an M6 wing nut", "wing nut"),
    ("a gear with the teeth on the inside of a ring", "internal ring gear"),
])
def test_a_kind_of_part_forge_does_not_make_is_named_and_the_nearest_offered(text, word):
    r = asked(text)
    assert word in r.action.explanation and r.help["jobs"][0]["id"] == "alternative"
    assert len(r.action.explanation) < 200


@pytest.mark.parametrize("text,word", [
    ("A two ear saddle clip to screw 25mm conduit down onto a joist please.", "saddle clip"),
    ("a C clamp to hold my patchwork to the table", "c clamp"),
    ("a hose clamp for 40 mm hose", "hose clamp"),
])
def test_an_everyday_thing_is_not_built_as_something_else(text, word):
    r = asked(text)
    assert f"no part type for a {word}" in r.action.explanation
    assert "Offline rule-based parser" in r.action.explanation       # never posing as a model


def test_a_thing_the_reader_declines_goes_to_the_everyday_objects_and_is_never_a_wheel():
    """forge/everyday.py is tried where the reader declines: "coaster" was once read as "caster" and built a wheel."""
    r = parse("Just a coaster 90 mm across and 4 mm thick")
    assert r.spec and r.spec["name"] == "Coaster" and r.spec["template"] == "custom"
    assert "diameter 90 mm" in r.action.explanation and "thickness 4 mm" in r.action.explanation


@pytest.mark.parametrize("text,word", [
    ("a working bench vise complete with the screw, sliding jaw and little handle that goes through the end", "vise"),
    ("can you make a comb with the handle shaped like a mermaid tail", "comb"),
    ("For the bakery I was thinking a big scalloped knob for the dough sheeter", "scalloped"),
    ("we need a forked wall hook with 55mm clear between the arms", "forked"),
    ("I want an S hook, both ends the same, for hanging pots from a rail", "s hook"),
])
def test_an_everyday_recipe_is_not_used_for_another_thing_or_another_shape(text, word):
    """Seen after the merge with everyday objects: a vise "with a little handle" came out as a drawer handle, a comb
    too; a scalloped knob as the round one; a forked hook and an S hook as the plain wall hook."""
    r = asked(text)
    assert word in r.action.explanation.lower()


@pytest.mark.parametrize("text", [
    "Can you build me the whole clock movement so the minute hand drives the hour hand through the gears?",
    "i need the whole little winch with a crank that turns the drum",
    "plz make a pair of scissors that actually open and shut on a rivet",
])
def test_a_machine_is_declined_as_one_part_at_a_time(text):
    r = asked(text)
    assert "one part at a time" in r.action.explanation and len(r.action.explanation) < 320


def test_a_size_that_cannot_be_placed_is_never_dropped_silently():
    r = parse("a washer 20 mm outside with an 8 mm hole, 2 mm thick, 35 mm")       # the phrase rules build it and say so
    assert r.spec["params"]["diameter"] == 20 and any(a.startswith("Not used: 35 mm") for a in r.action.assumptions)
    r = parse("a tube 20 mm outside, 16 mm inside, 30 mm long, 7 mm")
    assert r.spec["params"]["inner_diameter"] == 16 and any(a.startswith("Not used: 7 mm") for a in r.action.assumptions)
    assert "sizes" in r.action.explanation.split(".")[0]               # and the reply leads with it


def test_a_hole_wider_than_the_part_is_asked_about():
    r = asked("a washer 10 mm outside with a 12 mm hole, 1 mm thick")
    assert "12 mm" in r.action.explanation and "10 mm" in r.action.explanation


# ------------------------------------------------------------------------------------------------ what stays as it was
def test_words_that_say_nothing_about_the_part_are_not_reported():
    r = parse("Anyone got a butt hinge for a dollhouse door, maybe 15 mm tall?")
    assert r.spec["template"] == "hinge" and r.spec["params"]["length"] == 15
    said = " ".join(a for a in r.action.assumptions if a.startswith("Not understood"))
    assert not any(w in said for w in ("anyone", "got", "maybe"))


def test_a_request_with_a_part_open_is_left_to_the_phrase_rules():
    plate = built("Make a 100 x 60 x 5 mm mounting plate with M3 corner holes")
    r = parse("make it 8 mm thick", plate)
    assert r.action.action == "modify" and r.spec["params"]["thickness"] == 8


def test_the_reader_never_raises():
    for text in ("", "???", "x" * 500, "1/0 inch rod", "a rod 0 mm long", "washer washer washer 3 3 3"):
        assert read(text).kind in ("build", "ask", "none")


@pytest.mark.parametrize("row", ["two 5 mm holes 3 mm apart", "two 5 mm holes 5 mm apart",
                                 "30 1 mm holes 0.1 mm apart", "25 1 mm holes 2 mm apart"])
def test_r6_invalid_row(row):
    text = "a plate 80 mm by 50 mm by 5 mm with " + row
    assert read(text).kind == "ask"
    assert parse(text).spec is None


def test_r6_rounded_row():
    r = parse("a plate 80 mm by 50 mm by 5 mm with two 5 mm holes 40 mm apart and rounded corners")
    assert [f["x"] for f in r.spec["features"]] == [-20, 20]
    assert "corners" in r.action.explanation.lower()


@pytest.mark.parametrize("text,word", [
    ("a rod 10 mm in diameter and 100 mm long, threaded on both ends", "threaded"),
    ("a peg 9 mm thick, 50 mm long with a slot", "slot"),
])
def test_r6_missing_feature(text, word):
    r = parse(text)
    assert r.spec is None
    assert word in r.action.explanation.lower()


def test_row_centres_stay_separate_after_rounding():
    text = "a plate 80 mm by 50 mm by 5 mm with two 5 mm holes 5.00006 mm apart"
    assert read(text).kind == "ask"
    assert parse(text).spec is None


def test_row_uses_the_full_feature_budget():
    from forge.templates.custom import MAX_FEATURES
    row = read(f"a plate 80 mm by 50 mm by 5 mm with {MAX_FEATURES} 1 mm holes 2 mm apart")
    assert row.kind == "build"
    assert len(row.features) == MAX_FEATURES


@pytest.mark.parametrize("text,offer", [
    ("an M8 bolt with a left-hand thread", "hex bolt"), ("a left-handed M10 bolt 50 mm long", "hex bolt"), ("M8 bolt, LH thread", "hex bolt"),
    ("an M8 bolt 40 mm long, the thread is left-handed", "hex bolt"), ("a left hand thread M8 nut", "hex nut"), ("a reverse threaded M6 nut", "hex nut"),
    ("an M8 nut for a left-hand threaded rod", "hex nut"), ("an M8 threaded rod 40 mm long, left-hand thread", "hex bolt"),
])
def test_a_left_hand_thread_is_not_silently_made_right_handed(text, offer):
    """Seen by a judge on the live site, 2026-12-21: an ordinary bolt came back, with no word about the hand."""
    said = asked(text).action.explanation
    assert "does not make a left-hand thread" in said and offer in said


@pytest.mark.parametrize("text,template,params", [
    ("an M8 bolt 40 mm long", "threaded_fastener", {"size": "m8", "length": 40, "kind": "hex_bolt"}),
    ("an M8 bolt for the left-hand side of my bench", "threaded_fastener", {"size": "m8", "kind": "hex_bolt"}),
    ("an M6 bolt 20 mm long for a left-handed guitar", "threaded_fastener", {"size": "m6", "length": 20}),
    ("a bracket with a hole on the left-hand side", "bracket", {}),
    ("a helical gear 30 teeth module 1, 25 degree helix, left-hand", "spur_gear", {"helix_hand": "left"}),
])
def test_left_hand_said_of_anything_but_a_thread_still_builds(text, template, params):
    r = parse(text)
    assert r.spec and r.spec["template"] == template, r.action.explanation
    assert {k: r.spec["params"][k] for k in params} == params
