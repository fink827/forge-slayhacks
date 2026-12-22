"""Newcomer requests, including what the offline reply says was left out."""
import pytest

from forge.ai import RuleInterpreter


def parse(text, current=None):
    return RuleInterpreter().interpret(text, current)


def built(text):
    r = parse(text)
    assert r.spec and not r.errors, (r.action.explanation, r.errors)
    return r.spec


def unused(r):
    return [a for a in r.action.assumptions if a.startswith("Not used:")]


@pytest.mark.parametrize("text", [
    "NEMA 17 mounting plate", "pillow block for a 608 bearing", "6061 aluminum plate",
    "shaft coupler with M3 set screws", "3D printable bracket", "mounting plate for 8020 extrusion",
    "bracket to hold 10 kg", "bracket for 25 N with safety factor 2.5",
    "wheel with 6 spokes", "enclosure with 8 vent slots", "plate with 4 holes",
    "L bracket with 2 holes on each leg", "gear with 24 teeth, module 1.5",
    "30-tooth spur gear", "gear pair with an 18-tooth pinion and 54-tooth gear",
    "a 3:1 gear pair", "box 80 by 55 by 30 mm", "block with 3 holes in a row",
    "a 2 inch wheel half an inch wide", "a 3 inch wheel with a 1/4 inch bore",
    "round rod 3/8 dia x 7 long all inches", "bearing housing for a 6202 bearing",
])
def test_no_dropped_size_warning(text):
    r = parse(text)
    assert r.spec and not unused(r), (r.action.explanation, r.action.assumptions)


@pytest.mark.parametrize("phrase,shown", [
    ("3/8", "3/8"), ("3/8 inch", "3/8 inch"), ("half inch", "0.5 inch"),
    ("an inch long", "1 inch"), ("22 mm", "22 mm"),
])
def test_dropped_size_leads_reply(phrase, shown):
    r = parse("bearing housing, shaft offset " + phrase)
    assert r.spec and shown in unused(r)[0]
    assert "sizes" in r.action.explanation.split(".")[0]


def test_same_value_can_have_two_roles():
    r = parse("bracket 30 mm wide, hole offset 30 mm")
    assert r.spec["params"]["width"] == 30
    assert unused(r)[0].startswith("Not used: 30 mm —")


def test_inch_stock():
    tube = built("need a bushing 1/4 inch inside half inch outside and an inch long")["params"]
    assert (tube["inner_diameter"], tube["diameter"], tube["height"]) == pytest.approx((6.35, 12.7, 25.4))
    rod = built("round rod 3/8 dia x 7 long all inches")["params"]
    assert (rod["diameter"], rod["height"]) == pytest.approx((9.525, 177.8))
    assert built("wheel 3 inches across, inch and a half wide")["params"]["width"] == pytest.approx(38.1)
    plate = built("plate 8 wide, 12 long and 0.5 cm thick")["params"]
    assert (plate["width"], plate["length"], plate["thickness"]) == (80, 120, 5)


def test_blind_hole():
    s = built("2 inch square block 3/4 thick. drill a 1/2 inch hole dead center but only go down 1/4 inch")
    p = s["params"]
    assert (p["length"], p["width"], p["height"]) == pytest.approx((50.8, 50.8, 19.05))
    h, = s["features"]
    assert (h["diameter"], h["depth"], h["x"], h["y"]) == pytest.approx((12.7, 6.35, 0, 0))


@pytest.mark.parametrize("text", [
    "bolt a skateboard bearing to a piece of plywood", "clothes peg", "washer but square",
    "a hard case for my airpods", "banana shaped pencil case", "square washer for a bolt",
    "strap to hold a 22mm copper pipe against the wall", "clip to secure a pipe to the ceiling",
])
def test_ask_with_buttons(text):
    r = parse(text)
    assert r.spec is None and r.help["jobs"]


def test_spacers():
    s = built("round things that go between two nuts to keep them apart")
    assert s["params"]["base_shape"] == "tube"
    s = built("m3 screw goes through it to lift the board 8mm")
    assert s["params"]["height"] == 8 and s["params"]["inner_diameter"] == 3.4


def test_keep_open_design():
    plate = built("a mounting plate")
    for text in ("m3 screw goes through it to lift the board 8mm", "add a gear to my plate", "clothes peg"):
        assert parse(text, plate).spec is None


def test_disc_hole():
    r = parse("puck 50mm across with a pencil sized hole in the middle")
    assert "pencil sized" in unused(r)[0]
    s = built("a 60mm disk with a 7mm central hole")
    assert s["params"]["diameter"] == 60
    h, = s["features"]
    assert (h["diameter"], h["x"], h["y"]) == (7, 0, 0)


def test_lengths_and_grid():
    p = built("angle bracket legs 75 and 40 mm")["params"]
    assert (p["base_length"], p["upright_height"]) == (75, 40)
    p = built("Base plate 120 x 80 x 6 mm. Four Ø5 holes on a centered 100 x 60 rectangle.")["params"]
    assert not p["corner_holes"] and p["pattern"] == "grid"
    assert (p["grid_cols"], p["grid_rows"], p["grid_spacing_x"], p["grid_spacing_y"],
            p["pattern_hole_diameter"]) == (2, 2, 100, 60, 5)


def test_inside():
    p = built("open top box, INSIDE needs to be 90 by 55 by 28 mm, 2mm walls and 3mm bottom")["params"]
    assert not p["lid"] and (p["length"], p["width"], p["height"], p["floor"]) == (94, 59, 31, 3)


def test_bearing_dimensions():
    r = parse("bearing housing for a 35mm OD bearing 11mm wide, block 65 wide 40 tall 20 deep, axis height 22mm")
    assert r.spec["params"]["bearing"] == "6202"
    assert "65, 40, 20" in unused(r)[0] and "22 mm" not in unused(r)[0]
    assert r.spec["params"]["wall"] == pytest.approx(22 - (35 + 0.15) / 2)
    assert not parse("bearing housing for a 22mm OD bearing 7mm wide, 12mm thru behind bearing").spec


def test_gear():
    p = built("32T spur, mod 1.5, 20 degree pressure angle, 10mm face, 8mm round bore")["params"]
    assert (p["teeth"], p["module"], p["pressure_angle"], p["face_width"], p["bore_diameter"]) == (32, 1.5, 20, 10, 8)


def test_shaft():
    text = "shaft 100 mm overall, middle 70 mm is dia 12, turn both ends down to 8 mm for 15 mm each"
    f, = built(text)["features"]
    assert f["op"] == "revolve"
    assert f["profile"] == [[0, 0], [4, 0], [4, 15], [6, 15], [6, 85], [4, 85], [4, 100], [0, 100]]
    assert not parse(text.replace("100", "110")).spec


def test_informal_names():
    p = built("the little L thing that holds a shelf up, with a screw hole on each side")["params"]
    assert p["base_holes"] == p["upright_holes"] == 1
    assert built("flat round cover with 6 screws evenly spaced")["features"][0]["count"] == 6
    assert built("brick with 3 holes in a row")["features"][0]["cols"] == 3
    # the parser's own answer; since the merge with everyday objects the hook around it builds a knob instead (test_everyday.py)
    button = RuleInterpreter.interpret.__wrapped__(RuleInterpreter(), "knob for a dresser drawer", None).help["jobs"][0]["parts"][0]
    assert built(button["prompt"])["params"]["base_shape"] == "cylinder"


def test_label_before_measurement():
    s = built("bearing housing, bearing outer diameter 22 mm, width 7 mm")
    assert s["params"]["bearing"] == "608"
    s = built("a disk with a hole in the middle 7 mm across")
    assert s["features"][0]["diameter"] == 7


def test_each_end_offset_is_reported_separately():
    r = parse("L bracket legs 75 and 40 mm, 25 wide, 3 thick, one 6mm hole 10mm from each free end")
    p = r.spec["params"]
    assert p["base_holes"] == p["upright_holes"] == 1
    assert unused(r)[0].startswith("Not used: 10 mm —")


def test_shared_unit_reaches_fraction_before_hole():
    s = built("2 inch square block, .5 thick with a 1/4 hole")
    assert s["params"]["height"] == pytest.approx(12.7)
    assert s["features"][0]["diameter"] == pytest.approx(6.35)


# ---------------------------------------------------------------------------------------- round 2
# Shapes the reader builds from `custom` once every size is given: built, then measured against a hand calculation.
import math

from forge.engine import build_components
from forge.spec import default_spec


def solid(text):
    spec = built(text)
    _, comps = build_components(spec)
    shape = comps[0].shape
    box = shape.BoundingBox()
    return shape.Volume(), sorted((round(box.xlen, 3), round(box.ylen, 3), round(box.zlen, 3)))


def said_nothing_lost(text):
    """No size or feature was left out of the reply: nothing "Not used", nothing "Not made", no leading warning."""
    r = parse(text)
    assert r.spec, (r.action.explanation, r.errors)
    notes = " ".join(r.action.assumptions)
    assert "Not used" not in notes and "Not made" not in notes, notes
    assert not r.action.explanation.startswith(("Some sizes", "Not made", "No chamfer")), r.action.explanation
    return r


def test_bush_with_od_id_length():
    v, size = solid("bush needed OD 22 ID 14 length 30 all mm no lip")
    assert v == pytest.approx(math.pi / 4 * (22**2 - 14**2) * 30, rel=1e-6) and size == [22, 22, 30]
    said_nothing_lost("bush needed OD 22 ID 14 length 30 all mm no lip")
    # the same sizes said the other way round, and in inches
    v2, size2 = solid("sleeve, 30 long, 22 mm OD, 14 mm ID")
    assert v2 == pytest.approx(v) and size2 == [22, 22, 30]
    v3, _ = solid("bushing 1 inch OD, 5/8 ID, 1.5 inches long")
    assert v3 == pytest.approx(math.pi / 4 * (25.4**2 - 15.875**2) * 38.1, rel=1e-6)


def test_bush_asks_for_what_is_missing_and_is_never_guessed():
    r = parse("My calipers say 9.5mm on the pin so make the hole in the nylon sleeve 10mm and the outside 5/8 inch.")
    assert r.spec is None and "length" in r.action.explanation.split(".")[0]
    r = parse("bush OD 22 length 30")
    assert r.spec is None and "bore" in r.action.explanation.split(".")[0]


def test_square_washer_and_round_disc():
    v, size = solid("Square washer for a timber post, 50 by 50 by 4 mm, hole in middle 13 mm.")
    assert v == pytest.approx(50 * 50 * 4 - math.pi * 6.5**2 * 4, rel=1e-6) and size == [4, 50, 50]
    said_nothing_lost("square washer 40mm side, 5mm thick, 12mm hole")
    v, size = solid("Flat round disc 90mm dia x 5mm with a dead centre hole 12mm across, that's it.")
    assert v == pytest.approx(math.pi * (45**2 - 6**2) * 5, rel=1e-6) and size == [5, 90, 90]
    said_nothing_lost("Flat round disc 90mm dia x 5mm with a dead centre hole 12mm across, that's it.")
    assert parse("square washer 50 by 40 by 4 mm, hole 10").spec is None      # not square: asked, not guessed


def test_washer_from_its_sizes_or_the_iso_row():
    v, _ = solid("washer 1/4 in hole 3/4 in outside about a sixteenth thick")
    assert v == pytest.approx(math.pi * (9.525**2 - 3.175**2) * 1.5875, rel=1e-6)
    r = parse("washer for M8 bolt")
    p = r.spec["params"]
    assert (p["diameter"], p["height"], r.spec["features"][0]["diameter"]) == (16, 1.6, 8.4)
    assert "ISO 7089" in r.action.explanation


def test_flanged_bush_and_flanges():
    v, size = solid("could i see a flanged bush 8mm bore 12mm od 15mm long overall lip 18mm across by 2mm thick")
    assert v == pytest.approx(math.pi * ((6**2 - 4**2) * 13 + (9**2 - 4**2) * 2), rel=1e-6) and size == [15, 18, 18]
    v, size = solid("flange 100 mm OD, 10 mm thick, bore 40, 4 bolt holes of 9 mm on a 70 mm bolt circle")
    assert v == pytest.approx(math.pi * (50**2 - 20**2) * 10 - 4 * math.pi * 4.5**2 * 10, rel=1e-6) and size == [10, 100, 100]
    v, size = solid("pipe flange 150 OD, 20 thick, 60 bore, 6 holes 12 mm on 110 PCD")      # "6 holes" is the count, not 6 mm
    assert v == pytest.approx(math.pi * (75**2 - 30**2) * 20 - 6 * math.pi * 6**2 * 20, rel=1e-6)
    v, _ = solid("blind flange 150 mm OD, 15 thick, eight 14 mm holes on a 115 mm bolt circle")
    assert v == pytest.approx(math.pi * 75**2 * 15 - 8 * math.pi * 7**2 * 15, rel=1e-6)
    r = parse("Model a blind flange for the end of our water line, 150 mm outside with eight 14 mm holes on a 115 mm bolt circle.")
    assert r.spec is None and "thickness" in r.action.explanation.split(".")[0]
    r = parse("Need flange for pipe 42 mm outside, make flange 100 mm across and 8 mm thick with four bolt holes.")
    assert r.spec is None and "bolt circle" in r.action.explanation.split(".")[0]


def test_stepped_spindle_one_end_turned_down():
    v, size = solid("For my loom can I have a stepped spindle 80 mm overall with a 12 mm body tapering nowhere and the last 20 mm turned down to 8 mm?")
    assert v == pytest.approx(math.pi * (6**2 * 60 + 4**2 * 20), rel=1e-6) and size == [12, 12, 80]
    v, size = solid("shaft 100 long 20 dia with one end turned down to 12 for 30 mm")
    assert v == pytest.approx(math.pi * (10**2 * 70 + 6**2 * 30), rel=1e-6) and size == [20, 20, 100]
    assert parse("stepped shaft 60 long 10 dia, last 70 mm turned down to 6").spec is None      # the step is longer than the shaft


def test_knob_with_blind_hole_and_the_knurl_is_not_made():
    text = "my amp knob cracked so im after a knurled cylinder 25mm wide 18mm tall with a 6mm hole going 12mm up the bottom"
    v, size = solid(text)
    assert v == pytest.approx(math.pi * (12.5**2 * 18 - 3**2 * 12), rel=1e-6) and size == [18, 25, 25]
    r = parse(text)
    assert r.action.explanation.startswith("The knurl is not made")
    v, _ = solid("round knob 40 mm wide 25 mm tall blind hole 6 mm diameter 12 mm deep")      # from the top: a plain blind hole
    assert v == pytest.approx(math.pi * (20**2 * 25 - 3**2 * 12), rel=1e-6)
    assert parse("knob 30 mm across 20 tall with a 6 mm hole 25 mm deep").spec is None       # deeper than the knob


def test_cross_hole_is_cut_across_the_shaft():
    text = "A plain shaft please, half inch diameter by 120 mm long with a 3 mm cross hole 10 mm in from one end."
    v, size = solid(text)
    R, a = 6.35, 1.5
    n = 20000       # volume of the two crossing cylinders: the integral of 4·sqrt(R²-y²)·sqrt(a²-y²) over the hole's width
    crossing = sum(4 * math.sqrt(R**2 - y**2) * math.sqrt(a**2 - y**2) * (2 * a / n)
                   for y in (-a + (i + 0.5) * 2 * a / n for i in range(n)))
    assert v == pytest.approx(math.pi * R**2 * 120 - crossing, rel=2e-5) and size == [12.7, 12.7, 120]
    said_nothing_lost(text)


def test_slots_in_a_plate_and_a_blind_hole_from_below():
    v, size = solid("motor plate 120 x 80 x 6 with two parallel slots each 6mm wide and 40mm long")
    slot = (40 - 6) * 6 + math.pi * 3**2
    assert v == pytest.approx((120 * 80 - 2 * slot) * 6, rel=1e-6) and size == [6, 80, 120]
    assert parse("one of those slotted plates, two parallel slots each 6mm wide and 40mm long").spec is None   # no plate size
    v, _ = solid("a block 30 x 30 x 20 with a 6mm hole going 12mm up the bottom")
    assert v == pytest.approx(30 * 30 * 20 - math.pi * 3**2 * 12, rel=1e-6)


def test_inside_space_gets_the_walls_and_floor_added_once():
    p = built("A box for my pedal circuit with screw on top, inside space 110 long 60 wide 35 deep in mm plus 2mm walls.")["params"]
    assert (p["length"], p["width"], p["height"], p["wall"]) == (114, 64, 37, 2)


def test_solid_spacers_are_not_tubes_and_keep_their_diameter():
    p = built("spacer block 1 x 2 x 0.5 inches solid no holes thanks")
    assert p["params"].get("base_shape", "box") == "box" and not p.get("features")
    assert (p["params"]["length"], p["params"]["width"], p["params"]["height"]) == pytest.approx((25.4, 50.8, 12.7))
    p = built("solid spacer 25 mm long 10 mm diameter")["params"]
    assert (p["base_shape"], p["diameter"], p["height"]) == ("cylinder", 10, 25)
    p = built("spacer 8mm long with 3.2 mm hole and 6mm outside")["params"]
    assert (p["base_shape"], p["diameter"], p["inner_diameter"], p["height"]) == ("tube", 6, 3.2, 8)


def test_dowel_round_is_its_diameter_and_a_chamfer_without_a_size_is_said_first():
    text = "A smooth dowel pin with a slight chamfer both ends would do, 3/16 inch round and 30 mm long."
    s = built(text)
    assert s["params"]["diameter"] == pytest.approx(4.7625) and not s.get("features")
    assert parse(text).action.explanation.startswith("No chamfer was added")
    s = built("dowel pin 5 mm dia 30 long with 0.5 mm chamfer both ends")
    assert [f["op"] for f in s["features"]] == ["chamfer"]
    said_nothing_lost("dowel pin 5 mm dia 30 long with 0.5 mm chamfer both ends")
    assert built("spacer 20 mm long, solid, 8 mm round")["params"]["diameter"] == 8


@pytest.mark.parametrize("text,size,extra", [
    ("hex nut for an 8mm bolt", "m8", {"kind": "hex_nut"}),
    ("pls make hex nut to fit a 10mm bolt with 1.5mm thread pitch", "m10", {"kind": "hex_nut"}),
    ("make a nut, 8 mm thread", "m8", {"kind": "hex_nut"}),
    ("nut for M8 bolt 1 mm pitch", "m8x1", {"kind": "hex_nut"}),
    ("Make a bolt 6 mm thread diameter and 30 mm long", "m6", {"length": 30}),
    ("an 8mm bolt 30 mm long", "m8", {"length": 30}),
    ("bolt with 8mm thread 50mm long", "m8", {"length": 50}),
    ("Make a 1/4-20 bolt 1 inch long", "1/4_20_unc", {"length": 25.4}),
])
def test_thread_size_is_never_a_length(text, size, extra):
    p = built(text)["params"]
    assert p["size"] == size and all(p[k] == pytest.approx(v) for k, v in extra.items()) and p["thread_length"] == 0


def test_pitch_that_does_not_belong_to_the_size_is_asked():
    for text in ("nut for 8mm bolt 1.5mm thread pitch", "M6 bolt 1.5mm thread pitch"):
        r = parse(text)
        assert r.spec is None and "No matching thread" in r.action.explanation
    assert built("M10 bolt with 1.5mm thread pitch")["params"]["size"] == "m10"


def test_a_bare_bolt_size_is_said_to_be_a_length():
    r = parse("a 10mm bolt")
    assert r.spec["params"]["length"] == 10 and r.action.explanation.startswith("I read 10 mm as the length")


@pytest.mark.parametrize("text,word", [
    ("Looking for a working combination padlock with three number wheels and a shackle that pops up.", "padlock"),
    ("Could the whole thing be a wind up music box with a pinned drum, comb and key that plays a tune?", "music box"),
    ("Is a 36 tooth bevel gear with a quarter inch center hole possible on here?", "bevel gear"),
    ("Just a T shaped flat joining plate with a hole at each tip for mending a garden gate.", "t shaped"),
    ("We use 30mm square tube on the robot and I need a U bracket that fits over it with a hole through both ears.", "u bracket"),
    ("Gotta mount a camera under a plank, can you draw a Z braket with a 1 inch offset?", "z braket"),
    ("Any chance of a split shaft collar to clamp onto a 1/2 inch bar with just one pinch screw?", "split"),
    ("can u do a clip to keep my iphone cord on my desk its like 4mm round", "cord"),
    ("I'm short one of those little pegs that holds up the shelf in a bookcase, the hole is 5 mm.", "peg"),
    ("scalloped edge plate 100 x 50 x 5", "scalloped"),
    ("Make a countersunk bolt 6 mm thread diameter and 30 mm long counting the head, Allen key type.", "countersunk"),
])
def test_a_word_that_changes_the_shape_is_named_and_a_nearest_part_offered(text, word):
    r = parse(text)
    assert r.spec is None and word in r.action.explanation.lower()
    assert r.help["jobs"][0]["id"] == "alternative" and r.help["jobs"][0]["parts"]


def test_the_chips_that_name_a_shape_still_work_on_the_part_that_has_it():
    r = RuleInterpreter().interpret("Make it a Z-bracket", default_spec("sheet_metal_bracket"))
    assert r.spec and r.spec["params"]["form"] == "z_bracket"


def test_plain_sizes():
    p = built("Could I get an L bracket with a 2 inch leg and a 3 inch leg, inch wide, 3mm thick?")["params"]
    assert (p["base_length"], p["upright_height"], p["width"], p["thickness"]) == pytest.approx((50.8, 76.2, 25.4, 3))
    p = built("my quad needs a flat motor plate 32mm square with four 3mm holes on a 16 by 19 mm pattern")["params"]
    assert (p["length"], p["width"], p["grid_spacing_x"], p["grid_spacing_y"], p["pattern_hole_diameter"]) == (32, 32, 16, 19, 3)
    p = built("Box with a lift off lid to put my hearing aid batteries in, maybe 2 inches square and an inch high.")["params"]
    assert (p["length"], p["width"], p["height"]) == pytest.approx((50.8, 50.8, 25.4))
    p = built("A base plate for a little statue, 6 inches across by 4 inches front to back, 5mm thick with a hole in each corner.")["params"]
    assert (p["length"], p["width"], p["thickness"]) == pytest.approx((152.4, 101.6, 5))
    assert built("Hex head bolt, 3/8 inch coarse thread, 2 and a half inches under the head and threaded all the way up.")["params"]["length"] == pytest.approx(63.5)
    assert built("wheel 3 inches across, inch and a half wide")["params"]["width"] == pytest.approx(38.1)


def test_belt_pitch_picks_the_profile_or_asks():
    assert built("Print me a 20 tooth timing pulley for a 2mm pitch belt, bore should be 5mm.")["params"].get("profile", "gt2") == "gt2"
    assert built("timing pulley 20 teeth for 3mm pitch belt 6 mm bore")["params"]["profile"] == "htd3m"
    r = parse("pulley 20 teeth 4mm pitch belt")
    assert r.spec is None and "belt profile" in r.action.explanation


def test_a_part_that_is_open_is_replaced_only_by_a_request_that_describes_another_part():
    bush = built("bush OD 22 ID 14 length 30")
    r = parse("make it 40 mm long", bush)
    assert r.action.action == "modify" and r.spec["params"]["height"] == 40
    r = parse("make the flange thicker", bush)          # half a request about a part: not a new flange
    assert r.action.action == "modify"
    r = parse("flange 100 OD 10 thick 40 bore 4 holes 9 mm on 70 PCD", bush)
    assert r.action.action == "create" and r.spec["params"]["diameter"] == 100


@pytest.mark.parametrize("text", [
    "bush needed OD 22 ID 14 length 30 all mm no lip",
    "Square washer for a timber post, 50 by 50 by 4 mm, hole in middle 13 mm.",
    "stepped shaft 10 mm diameter, 60 long, with the last 15 mm turned down to 6 mm",
    "flange 100 mm OD, 10 mm thick, bore 40, 4 bolt holes of 9 mm on a 70 mm bolt circle",
    "hex nut for an 8mm bolt", "an 8mm bolt 30 mm long", "motor plate 120 x 80 x 6 with two parallel slots each 6mm wide and 40mm long",
])
def test_complete_requests_leave_nothing_unsaid(text):
    r = parse(text)
    assert r.spec and not [a for a in r.action.assumptions if a.startswith(("Not used", "Not made"))]


# ---- round 2, last pass ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, inside", [
    ("box that is 100 mm long, 60 wide and 30 high on the inside", (100, 60, 30)),
    ("enclosure with a usable space of 80 x 40 x 25 mm", (80, 40, 25)),
    ("box with a clear space 80 long 40 wide 25 deep", (80, 40, 25)),
])
def test_the_inside_of_a_box_gets_its_walls_added_whatever_the_wording(text, inside):
    p = built(text)["params"]
    wall = p.get("wall", 2.0)
    assert (p["length"], p["width"], p["height"]) == pytest.approx(
        (inside[0] + 2 * wall, inside[1] + 2 * wall, inside[2] + wall))


def test_a_bushing_with_fractions_and_a_round_plate_are_built_to_size():
    v, box = solid("bushing 5/16 bore, 1/2 OD, 3/4 long")
    od, bore, length = 12.7, 25.4 * 5 / 16, 19.05
    assert box == pytest.approx(sorted([od, od, length]), abs=0.01)
    assert v == pytest.approx(math.pi / 4 * (od ** 2 - bore ** 2) * length, rel=1e-3)
    v, box = solid("plate round 100 mm diameter 4 mm thick with 6 mm hole")
    assert v == pytest.approx(math.pi / 4 * (100 ** 2 - 6 ** 2) * 4, rel=1e-3)
    p = built("plate with 6 x 40 slot, 100 x 50 x 5")
    assert (p["params"]["length"], p["params"]["height"]) == (100.0, 5.0)


@pytest.mark.parametrize("text, word", [
    ("mounting plate with T slots", "t slots"),
    ("standoff with a flange", "flange"),
    ("worm gear 20 teeth", "worm gear"),
    ("star washer M8", "star washer"),
])
def test_more_shape_words_are_named_not_dropped(text, word):
    r = parse(text)
    assert word in r.action.explanation.lower() or word in r.help["reason"].lower()
    assert any(j["id"] == "alternative" for j in r.help["jobs"])


def test_a_split_coupler_is_the_clamp_coupler_it_always_was():
    p = built("split clamp shaft coupler 5mm to 8mm")
    assert p["template"] == "shaft_coupler"
    assert p["params"]["bore_a_diameter"] == 5 and p["params"]["bore_b_diameter"] == 8 and p["params"]["clamp_slot"]


def test_a_head_kind_the_bolt_cannot_have_is_said_not_dropped():
    r = parse("socket head bolt M6 20 long")
    assert r.spec["params"]["size"] == "m6" and r.spec["params"]["length"] == 20
    assert "hex" in r.action.explanation.lower() and "socket head" in r.action.explanation.lower()
    r = parse("hex bolt M6 20 long")
    assert "not available" not in r.action.explanation


def test_a_belt_name_and_a_pitch_that_disagree_are_asked():
    r = parse("GT2 pulley 20 teeth 5mm pitch")
    assert "has a 2 mm pitch, not 5 mm" in r.action.explanation
    assert built("HTD 5M pulley 5 mm pitch 16 teeth")["params"]["teeth"] == 16


def test_a_metric_size_with_a_pitch_after_an_x_is_not_a_diameter():
    p = built("M12 x 1.25 nut")["params"]
    assert p["size"] == "m12x1.25" and p["kind"] == "hex_nut"
