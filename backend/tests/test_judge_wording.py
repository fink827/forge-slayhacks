"""Sentences an engineer reads on the page and stops at (2026-12-09): wording only, no check's verdict
changes here. Each test holds the sentence against the numbers it is about, worked out by hand."""
import math
import pathlib
import re

import pytest

from forge.ai import RuleInterpreter
from forge.systems import examples, repair, strength
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change
from forge.systems.spec import SystemSpec
from forge.templates import TEMPLATES
from forge.templates.gear_pair import hunting

R = RuleInterpreter()


def _params(sentence):
    r = R.interpret(sentence, None, [])
    assert r.spec is not None and r.action.action == "create", (sentence, r.action.explanation)
    return r.spec["template"], r.spec["params"], r.action.assumptions


# ----------------------------------------------------------------------------- which way is down
def test_a_part_with_no_derivable_load_is_told_so_without_an_arguments_name():
    """ "pass `up`, an interface whose z points away from the ground" is what a caller of the API does: the page
    has no such field. The reason stays; how to give `up` is said by the MCP tool, which takes it
    (test_mcp_systems.py)."""
    box = assemble(SystemSpec.model_validate(examples.gear_reduction()))
    c = strength.check(box, "shaft", quality="coarse")
    assert c["status"] == "unknown" and c["detail"] == "Not checked: " + strength.NO_UP
    assert "which way is down" in strength.NO_UP and "`" not in strength.NO_UP and "pass" not in strength.NO_UP.lower()


# ----------------------------------------------------------------------------- a screw off the edge of its plate
def test_a_gear_too_large_for_the_plate_says_where_the_motor_screw_went():
    """Gearbox example, gear 45 → 90 teeth. Centre distance = m (z₁ + z₂) / 2 = 1.5 × (18 + 90) / 2 = 81 mm; the
    motor's axis is at x = −81 / 2 − 8 = −48.5 mm on a plate that ends at x = −60, and a NEMA 17's holes are
    ±15.5 mm from its axis: the outer two are at x = −64, 4 mm beyond the plate's edge."""
    box = examples.gear_reduction()
    plate = next(p for p in box["parts"] if p["id"] == "back")["params"]["length"]
    assert -(1.5 * (18 + 90) / 2) / 2 - 8 - 15.5 == -64.0 and plate / 2 == 60.0
    ch = apply_change(box, [{"part": "gear", "param": "teeth", "value": 90}], check_for_change)
    assert not ch.ok
    said = [e for e in ch.errors if "Motor screw" in e]
    assert len(said) == 2, ch.errors
    for e in said:
        assert "nothing of back is under its head" in e and "off the edge of back" in e, e
    more = repair.explain(said)                    # the repair step still reads the sentence (one hint for the plate)
    assert len(more) == 1 and more[0].startswith("back is not where the screw's head should sit")


# ----------------------------------------------------------------------------- hunting tooth
def _teeth_met(z1, z2):
    """Gear teeth one pinion tooth meets, by turning the pair: on its k-th turn it meets gear tooth k·z₁ mod z₂."""
    return len({k * z1 % z2 for k in range(z2)})


@pytest.mark.parametrize("z1,z2", [(18, 54), (20, 40), (18, 26), (12, 12), (17, 51)])
def test_tooth_counts_with_a_common_factor_are_not_called_coprime(z1, z2):
    """Was "gcd(z₁, z₂) = 18 — coprime tooth counts spread wear evenly" for 18 : 54, which reads as if they were."""
    text, g = hunting(z1, z2), math.gcd(z1, z2)
    assert g > 1 and text.startswith(f"gcd(z₁, z₂) = {g}: {z1} and {z2} have a common factor greater than one")
    assert f"only ever meets {_teeth_met(z1, z2)} of the gear's {z2} teeth" in text and _teeth_met(z1, z2) == z2 // g
    near = int(re.search(r"such as (\d+) ", text)[1])
    assert math.gcd(z1, near) == 1 and abs(near - z2) == 1 and _teeth_met(z1, near) == near
    assert f"({near / z1:.3f} : 1)" in text


@pytest.mark.parametrize("z1,z2", [(18, 55), (17, 50), (13, 40)])
def test_coprime_tooth_counts_are_said_to_be(z1, z2):
    assert hunting(z1, z2).startswith(f"gcd(z₁, z₂) = 1: {z1} and {z2} have no common factor greater than one") and _teeth_met(z1, z2) == z2


def test_the_start_screens_gear_pair_reads_its_own_counts():
    tid, p, _ = _params("Design a 3:1 helical gear pair, module 1.5, 20° helix.")
    c = next(c for c in TEMPLATES[tid].checks(p) if c.id == "hunting")
    assert (p["pinion_teeth"], p["gear_teeth"]) == (18, 54) and c.status == "info"      # the status is as it was
    assert "18 and 54 have a common factor greater than one" in c.detail and "only ever meets 3 of the gear's 54 teeth" in c.detail


# ----------------------------------------------------------------------------- the start screen's sentences
def _start_screen():
    src = (pathlib.Path(__file__).parents[2] / "frontend/src/components/Workspace.tsx").read_text()
    block = src[src.index("const EXAMPLES = ["):]
    return re.findall(r'^\s*"(.+)",\s*$', block[:block.index("];")], re.M)


def test_no_start_screen_sentence_builds_a_part_whose_own_check_fails():
    """The fifth sentence was a 20-tooth GT2 pulley, and its page opened on a red "Land between grooves: 0.43 mm".
    That fail is real (below), so the sentence changed, not the check. These are each template's own checks, from
    its dimensions; the wall measured on the mesh is not among them."""
    sentences = _start_screen()
    assert len(sentences) == 16
    for s in sentences:
        tid, p, _ = _params(s)
        assert [(c.id, c.detail) for c in TEMPLATES[tid].checks(p) if c.status == "fail"] == [], s
    for t in TEMPLATES.values():        # and the sentence each part type offers as its example (MCP: example_request)
        tid, p, _ = _params(t.example_prompt)
        assert tid == t.id and [(c.id, c.detail) for c in t.checks(p) if c.status == "fail"] == [], t.id


def test_the_pulley_sentence_and_the_land_it_avoids():
    """Land at the outside diameter = p · OD / PD − groove width there, with PD = z p / π and OD = PD − 2 · PLD.
    GT2, 20 grooves: PD = 12.732, OD = 12.732 − 0.508 = 12.224, land = 2 × 12.224 / 12.732 − 1.494 = 0.426 mm:
    under the check's own fail line (it passes from 0.8 mm and warns from 0.5 mm), and no tooth count lifts it past a
    warning (2 − 1.494 = 0.506 mm at most).
    HTD 5M, 24 grooves: PD = 38.197, OD = 38.197 − 1.143 = 37.054, land = 5 × 37.054 / 38.197 − 3.422 = 1.43 mm."""
    tpl = TEMPLATES["timing_pulley"]
    sentence = next(s for s in _start_screen() if "pulley" in s and "belt drive" not in s)
    tid, p, notes = _params(sentence)
    assert tid == "timing_pulley" and notes == [] and sentence == tpl.example_prompt
    assert (p["profile"], p["teeth"], p["belt_width"], p["bore_type"], p["bore_diameter"], p["set_screws"]) == \
        ("htd5m", 24, 15.0, "d_shaft", 8.0, 2)
    assert p["set_screw_diameter"] == 3.3      # radial pilot holes for the M4 set screws: the M4 × 0.7 tap drill
    g = tpl._g(p)
    assert g["pd"] == pytest.approx(24 * 5 / math.pi) and g["od"] == pytest.approx(38.1972 - 1.143, abs=1e-4)
    assert g["land"] == pytest.approx(5 * 37.0542 / 38.1972 - g["groove_w"], abs=1e-4) and g["land"] == pytest.approx(1.43, abs=0.005)
    assert next(c for c in tpl.checks(p) if c.id == "land").status == "pass"
    # the check itself is as it was: the GT2 pulley still fails it, with the number worked out above
    _, old, _ = _params("Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.")
    land = next(c for c in tpl.checks(old) if c.id == "land")
    assert tpl._g(old)["land"] == pytest.approx(2 * 12.2244 / 12.7324 - 1.494, abs=1e-4) and land.status == "fail"
    assert land.detail.startswith("0.43 mm at the OD")


# ----------------------------------------------------------------------------- a belt drive by another belt's name
@pytest.mark.parametrize("sentence,profile,z1,z2,centre", [
    ("Make an HTD 5M belt drive with a 20-tooth driver and a 60-tooth driven pulley about 150 mm apart.", "htd5m", 20, 60, 150.0),
    ("Make an HTD 3M belt drive with a 16-tooth driver and a 48-tooth driven pulley about 100 mm apart.", "htd3m", 16, 48, 100.0),
    ("htd 5m pulleys: a 20 tooth driver and a 40 tooth driven, 120 mm apart", "htd5m", 20, 40, 120.0),
    ("Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.", "gt2", 20, 60, 80.0),
])
def test_a_belt_drive_is_a_belt_drive_whatever_the_belt(sentence, profile, z1, z2, centre):
    """The start screen's belt-drive sentence with "HTD 5M" for "GT2" built ONE pulley and said "Not used: 60,
    150 mm": the belt's name and the word "pulley" outscored "belt drive" when the part type was picked."""
    tid, p, notes = _params(sentence)
    assert tid == "belt_drive" and notes == []
    assert (p["profile"], p["driver_teeth"], p["driven_teeth"], p["centre_distance"]) == (profile, z1, z2, centre)


@pytest.mark.parametrize("sentence", [
    "a GT2 timing pulley for a belt drive", "20 tooth htd 5m pulley for my belt drive", "an idler pulley for a 5m belt",
    "Make a 24-tooth HTD 5M pulley for a 15 mm belt with an 8 mm D-shaft bore and two M4 set screws.",
])
def test_one_pulley_meant_for_a_belt_drive_is_still_one_pulley(sentence):
    assert _params(sentence)[0] == "timing_pulley"


# ----------------------------------------------------------------------------- a requirement on the edge of its limit
def test_a_requirement_row_never_prints_the_limit_itself_as_a_value_that_misses_it():
    """ "weighs under 11.34 g" on the default bracket, whose mass prints as 11.34 g: the row read "≤ 11.34 g: 11.34 g",
    not met. The mass is 11.343 g; the row now prints the digits that show which side it is on. Verdicts are as before."""
    from forge import requirements
    from forge.spec import default_spec

    spec = default_spec("bracket")
    mass = requirements.evaluate(spec, {"max_mass_g": 1000}, run_load=False)["results"][0]["value"]
    assert round(mass, 2) == 11.34 and mass > 11.34
    row = requirements.evaluate(spec, {"max_mass_g": 11.34}, run_load=False)["results"][0]
    assert row["passed"] is False and row["wanted"] == "≤ 11.34 g" and row["measured"] == "11.343 g"
    assert float(row["measured"].split()[0]) > 11.34
    row = requirements.evaluate(spec, {"min_mass_g": 11.35}, run_load=False)["results"][0]
    assert row["passed"] is False and row["measured"] == "11.34 g"                  # already on its side: two decimals
    row = requirements.evaluate(spec, {"max_mass_g": 11.35}, run_load=False)["results"][0]
    assert row["passed"] is True and row["measured"] == "11.34 g"
    row = requirements.evaluate(spec, {"max_size_mm": [40, 40, 29.99]}, run_load=False)["results"][0]
    assert row["passed"] is False and row["measured"].startswith("40.00 × 40.00 × 30.00 mm")


@pytest.mark.parametrize("v,limit,ok,places,at_most,text", [
    (11.3418, 11.34, False, 2, True, "11.342"),     # over a largest mass by less than a hundredth
    (11.336, 11.337, True, 2, True, "11.336"),      # under it by less: "11.34" would read as over
    (30.004, 30.0, False, 2, True, "30.004"),       # a box 4 µm too small
    (1.996, 2.0, False, 2, False, "1.996"),         # a safety factor that misses 2 never prints as 2.00
    (2.004, 2.0, True, 2, False, "2.00"),
    (0.2996, 0.3, True, 3, True, "0.300"),          # inside its limit and printing as the limit: "≤ 0.3: 0.300, met" agrees
    (11.3418, 12.0, True, 2, True, "11.34"),        # away from the limit: as before
])
def test_digits_shown_beside_a_limit(v, limit, ok, places, at_most, text):
    from forge.requirements import _shown

    got = _shown(v, limit, ok, places, at_most)
    assert (float(got) <= limit if at_most else float(got) >= limit) == ok
    assert got == text


# ----------------------------------------------------------------------------- the start screen's sentences, in inches
def test_the_sheet_metal_sentence_reads_the_same_in_inches():
    """The start screen's bracket with inch sizes lost its thickness and both flanges ("Not used: 0.063 inch, 1.5 inch,
    1 inch") and built the 2 mm, 40 / 30 mm default. By hand, 0.063 in = 1.6002 mm, 1.5 in = 38.1 mm, 1 in = 25.4 mm:
    bend allowance = π/2 × (R + K t) = π/2 × (2 + 0.44 × 1.6002) = 4.248 mm, outside setback = R + t = 3.600 mm,
    bend deduction = 2 × 3.600 − 4.248 = 2.953 mm, flat length = 38.1 + 25.4 − 2.953 = 60.547 mm."""
    tid, p, notes = _params("Make a sheet metal bracket from 0.063 inch aluminium, 1.5 inch and 1 inch flanges, 2 inches wide, "
                            "with two M4 holes in each flange.")
    assert tid == "sheet_metal_bracket" and notes == []
    assert (p["thickness"], p["flange_a"], p["flange_b"], p["width"]) == pytest.approx((1.6002, 38.1, 25.4, 50.8))
    assert (p["holes_a"], p["holes_b"], p["hole_diameter"]) == (2, 2, 4.5)
    ba = math.pi / 2 * (2 + 0.44 * 1.6002)
    flat = next(c for c in TEMPLATES[tid].checks(p) if c.id == "flat_length").detail
    assert f"− {2 * 3.6002 - ba:.3f} = {38.1 + 25.4 - (2 * 3.6002 - ba):.3f} mm" in flat and "= 60.547 mm" in flat
    # the unit said once, after the last number of a list; a fraction; the inch mark
    _, p, notes = _params('Sheet metal u-channel from 0.08" aluminium, 1.25, 2 and 1.25 inch flanges, 2.5 inch wide.')
    assert notes == [] and (p["form"], p["thickness"]) == ("u_channel", pytest.approx(2.032))
    assert (p["flange_a"], p["flange_b"], p["flange_c"], p["width"]) == pytest.approx((31.75, 50.8, 31.75, 63.5))
    _, p, notes = _params("sheet metal bracket 1/16 inch steel, flanges 2 and 1.5 inches, 2 in wide, bend radius 0.125 in, two holes in each flange")
    assert notes == [] and (p["thickness"], p["flange_a"], p["flange_b"], p["bend_radius"], p["holes_a"]) == pytest.approx((1.5875, 50.8, 38.1, 3.175, 2))
    # and the sentence as the start screen has it reads as it did
    _, p, notes = _params("Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.")
    assert notes == [] and (p["thickness"], p["flange_a"], p["flange_b"], p["width"], p["holes_a"]) == (2.0, 40.0, 30.0, 50.0, 2)


@pytest.mark.parametrize("sentence,gauge", [
    ("Make a sheet metal bracket from 16 gauge steel, 40 mm and 30 mm flanges, 50 mm wide", "16"),
    ("a 14 gauge aluminium u-channel 30, 50 and 30 mm flanges", "14"), ("sheet metal bracket, 18 ga steel", "18"),
])
def test_a_gauge_number_is_not_a_thickness_in_millimetres(sentence, gauge):
    """ "16 gauge steel" was read as a sheet 16 mm thick and refused: "Sheet thickness must be ≤ 6 mm". A gauge is a
    different thickness in each metal and FORGE has no gauge table on record, so the number is named and not used."""
    tid, p, notes = _params(sentence)
    assert tid == "sheet_metal_bracket" and p["thickness"] == 2.0
    assert len(notes) == 1 and notes[0].startswith(f"Gauge numbers are not read ({gauge} gauge is a different thickness")
    assert "the sheet is 2 mm thick until you give its thickness in mm or inches" in notes[0]


@pytest.mark.parametrize("sentence,thread", [
    ("Make a 60 x 30 x 8 mm bar with four 1/4-20 tapped holes", "1/4-20"),               # was 20 holes in a row
    ("a 60 x 30 x 8 mm bar with a row of 4 #8-32 threaded holes 12 mm apart", "#8-32"),   # was refused: 32 holes do not fit
    ("Make a 60 x 30 x 8 mm bar with a 10-32 tapped hole in the middle", "10-32"),        # was dropped without a word
])
def test_an_inch_thread_on_a_hole_is_said_not_counted(sentence, thread):
    """The tapped-hole feature cuts ISO metric threads only. Plain holes in their place were a different part from the
    one asked for (RC9 review, finding 6): the thread is named and nothing is made until the request says which."""
    r = R.interpret(sentence, None, [])
    assert r.spec is None and r.action.action == "clarify"
    assert r.action.explanation.startswith(f"{thread} is an inch thread: FORGE cuts ISO metric threads in holes")
    assert "nothing was made or changed" in r.action.explanation


def test_a_row_of_holes_with_no_size_is_still_a_row():
    """ "a row of 4 holes 0.5 inch apart" made four corner holes and "Not used: 0.5 inch"."""
    r = R.interpret("Make a 3 x 1 x 0.25 inch bar with a row of 4 holes 0.5 inch apart.", None, [])
    hole, row = r.spec["features"]
    assert (hole["op"], hole["x"], hole["y"]) == ("hole", pytest.approx(-19.05), 0)            # −1.5 × 12.7: centred
    assert (row["op"], row["count"], row["dx"], row["dy"]) == ("linear_pattern", 4, pytest.approx(12.7), 0)
    assert r.action.assumptions == ["Hole size not given: used Ø4.2 mm.", "Hole row is centred on the part along X."]
    r = R.interpret("Make a 60 x 30 x 8 mm bar with a row of 4 M5 tapped holes 12 mm apart.", None, [])      # as before
    assert [f["op"] for f in r.spec["features"]] == ["threaded_hole", "linear_pattern"] and r.action.assumptions == ["Hole row is centred on the part along X."]


def test_a_narrow_plate_gets_a_bolt_circle_that_fits_it():
    """ "an 80 x 40 x 6 mm plate with 3 M4 holes" was refused: the 40 mm bolt circle nobody asked for put a hole on the
    40 mm plate's edge. The circle is now 40 − 2 × 6 = 28 mm (holes 6 mm in, like the corner holes); a circle that was
    asked for and does not fit is still refused."""
    tid, p, notes = _params("an 80 x 40 x 6 mm plate with 3 M4 holes")
    assert tid == "mounting_plate" and (p["pattern"], p["circle_count"], p["circle_pcd"], p["corner_hole_inset"]) == ("circular", 3, 28.0, 6.0)
    assert TEMPLATES[tid].validate(p) == [] and any("on a 28 mm bolt circle" in n and "does not fit a plate 40 mm wide" in n for n in notes)
    assert not any("on a 40 mm bolt circle" in n for n in notes)       # the default circle, not made, is not named as the layout
    tid, p, notes = _params("Make a 100 x 60 x 4 mm mounting plate with 3 holes")
    assert p["circle_pcd"] == 40.0 and not any("does not fit" in n for n in notes)              # the default, where it fits
    r = R.interpret("an 80 x 40 x 6 mm plate with 3 M4 holes on a 50 mm bolt circle", None, [])
    assert r.spec is None and r.errors == ["A Ø4.5 hole at (0.0, 25.0) is outside the plate (80 × 40 mm)."]


def test_a_new_part_that_cannot_be_built_is_not_called_a_change():
    """ "That change would make the design invalid." was also the answer to a first request, with nothing to change."""
    from forge.spec import default_spec

    r = R.interpret("a 12 x 12 x 3 mm plate with 3 holes", None, [])
    assert r.spec is None and r.errors and r.action.explanation == "That part can't be built as asked."
    r = R.interpret("change the shaft hole to 80 mm", default_spec("wheel"), [])
    assert r.spec is None and r.errors and r.action.explanation == "That change would make the design invalid."


def test_the_motor_mount_sentence_reads_the_same_in_inches():
    """ "a 1/4 inch plate and a 3/8 inch output shaft 3 inches long" kept the shaft's diameter and dropped the rest
    ("Not used: 0.25 inch, 3 inches"). 1/4 in = 6.35 mm, 3/8 in = 9.525 mm, 3 in = 76.2 mm."""
    tid, p, notes = _params("Make a NEMA 17 motor mount assembly with a 1/4 inch plate and a 3/8 inch output shaft 3 inches long.")
    assert tid == "motor_mount" and notes == []
    assert (p["plate_thickness"], p["shaft_diameter"], p["shaft_length"]) == pytest.approx((6.35, 9.525, 76.2))
    tid, p, notes = _params("Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.")
    assert notes == [] and (p["plate_thickness"], p["shaft_diameter"], p["shaft_length"]) == (4.0, 8.0, 60.0)


def test_inch_lengths_written_as_millimetres():
    from forge.parsing import inches_to_mm

    assert inches_to_mm("0.063 inch aluminium, 1.5 inch and 1 inch flanges") == "1.6002 mm aluminium, 38.1 mm and 25.4 mm flanges"
    assert inches_to_mm("1.25, 2 and 1.25 inch flanges") == "31.75 mm, 50.8 mm and 31.75 mm flanges"
    assert inches_to_mm('a 0.08" sheet, 2 in wide') == "a 2.032 mm sheet, 50.8 mm wide"
    assert inches_to_mm("40 mm and 1 inch flanges") == "40 mm and 25.4 mm flanges"            # a length with its own unit keeps it
    assert inches_to_mm("two holes, 2 in each flange") == "two holes, 2 in each flange"      # "in" the preposition
    assert inches_to_mm("30 mm long, 8 teeth, 20 degrees") == "30 mm long, 8 teeth, 20 degrees"


# ----------------------------------------------------------------------------- a thread written with its pitch
@pytest.mark.parametrize("sentence,size,length,kind", [
    ("Make an M8x1.25 bolt 40 mm long", "m8", 40.0, "hex_bolt"),         # was refused: "Length must be ≥ 2 mm" (the pitch)
    ("Make an M10x1.5 hex bolt 50 mm long", "m10", 50.0, "hex_bolt"),    # was built as the default M8, without a word
    ("Make an M6x1 bolt 30 mm long", "m6", 30.0, "hex_bolt"),
    ("Make an M8 x 1.25 x 40 bolt", "m8", 40.0, "hex_bolt"),
    ("Make an M16 x 2 x 60 bolt", "m16", 60.0, "hex_bolt"),
    ("Make an M5x0.8 nut", "m5", None, "hex_nut"),
    ("Make an M8 x 30 hex bolt.", "m8", 30.0, "hex_bolt"),               # diameter × length, as the start screen has it
    ("Make an M8x1 bolt 30 mm long", "m8x1", 30.0, "hex_bolt"),          # a fine pitch is still its own size
    ("Make an M10x1.25 bolt 40 mm long", "m10x1.25", 40.0, "hex_bolt"),
])
def test_a_coarse_thread_written_with_its_pitch_is_that_thread(sentence, size, length, kind):
    """M8×1.25, M10×1.5, M6×1, M16×2, M5×0.8 are the ISO 261 coarse pitches: "M8x1.25" is how a drawing writes M8.
    A length equal to the pitch is never a bolt (the shortest FORGE builds is three pitches)."""
    tid, p, notes = _params(sentence)
    assert tid == "threaded_fastener" and notes == [] and (p["size"], p["kind"]) == (size, kind)
    if length:
        assert p["length"] == length


def test_the_m10_bolt_is_an_m10():
    """Tensile stress area of M10×1.5 = π/4 × (10 − 0.9382 × 1.5)² = 57.99 mm² (58.0 in the tables); M8's is 36.61."""
    tid, p, _ = _params("Make an M10x1.5 hex bolt 50 mm long")
    d = TEMPLATES[tid].derived(p)
    assert d["Thread"].startswith("M10×1.5") and d["Tensile stress area"] == f"{math.pi / 4 * (10 - 0.9382 * 1.5) ** 2:.2f} mm²" == "57.99 mm²"
