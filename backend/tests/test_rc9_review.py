"""Regression tests for the findings of the RC9 review that were confirmed by hand. Finding 1 (a load
case's own factor on the stress card) is tested in test_fea_depth.py and e2e/fea.spec.ts."""
import math

import pytest

from forge.ai import RuleInterpreter
from forge.parsing import inches_to_mm
from forge.requirements import _pair
from forge.templates import TEMPLATES
from forge.templates.gear_pair import hunting

R = RuleInterpreter()
IN = 25.4


def _make(sentence):
    r = R.interpret(sentence, None, [])
    assert r.spec is not None, (sentence, r.action.explanation, r.errors)
    return r.spec["template"], r.spec["params"], r.action.assumptions


# ----------------------------------------------------------------------------- 2: fractions and leading-dot decimals in inches
def test_a_list_of_inch_fractions_is_each_converted():
    """ "1/2, 3/4 and 1/2 inch flanges" became 101.6 / 12.7 / 30 mm: only the last fraction was turned into a decimal, and
    the slashes left in "1/2, 3/4" were read as list separators. By hand: 0.5 × 25.4 = 12.7, 0.75 × 25.4 = 19.05."""
    tid, p, notes = _make("a sheet metal U-channel with 1/2, 3/4 and 1/2 inch flanges, no holes")
    assert tid == "sheet_metal_bracket" and notes == []
    assert (p["flange_a"], p["flange_b"], p["flange_c"]) == pytest.approx((12.7, 19.05, 12.7))
    tid, p, _ = _make("Make a 3 x 1-1/2 x 1/4 inch block")
    assert (p["length"], p["width"], p["height"]) == pytest.approx((3 * IN, 1.5 * IN, 0.25 * IN))
    tid, p, _ = _make("a 1/2 x 3/4 inch block, 10 mm tall")
    assert (p["length"], p["width"], p["height"]) == pytest.approx((12.7, 19.05, 10.0))


@pytest.mark.parametrize("sentence,param,mm", [
    ("sheet metal bracket from .063 inch aluminium, 1.5 and 1 inch flanges", "thickness", 0.063 * IN),   # was 2.0, no note
    ("Make a NEMA 17 motor mount assembly with a .25 inch plate", "plate_thickness", 0.25 * IN),         # was 4.0, no note
])
def test_a_decimal_without_its_leading_zero(sentence, param, mm):
    _, p, _ = _make(sentence)
    assert p[param] == pytest.approx(mm)


def test_the_helper_reads_a_slash_as_a_fraction_not_a_list():
    assert inches_to_mm(".063 inch") == "1.6002 mm"
    assert inches_to_mm("1.5 and 1 inch flanges") == "38.1 mm and 25.4 mm flanges"
    assert inches_to_mm("a 3/4 inch plate") == "a 19.05 mm plate"        # a fraction is one number, 0.75 in
    assert inches_to_mm("1/2, 3/4 and 1/2 inch flanges") == "12.7 mm, 19.05 mm and 12.7 mm flanges"


# ----------------------------------------------------------------------------- 3: an inch length after a coarse thread
def test_a_coarse_thread_then_an_inch_length():
    """ "an M8x1.25 inch long bolt" is M8, 1.25 in = 31.75 mm long (RC9 read 1.25 as the pitch and made it 30 mm)."""
    tid, p, notes = _make("Make an M8x1.25 inch long bolt")
    assert tid == "threaded_fastener" and (p["size"], p["length"]) == ("m8", pytest.approx(31.75)) and notes == []
    for sentence, length in (("Make an M8x1.25 bolt 40 mm long", 40.0), ("Make an M8 x 1.25 x 40 bolt", 40.0),
                             ("Make an M8×1.25×40 bolt", 40.0)):
        _, p, _ = _make(sentence)
        assert (p["size"], p["length"]) == ("m8", length), sentence


# ----------------------------------------------------------------------------- 4: one pulley for a belt drive
@pytest.mark.parametrize("sentence", [
    "Make a HTD 5M timing pulley for the printer's belt drive",
    "24 tooth GT2 timing pulley for my very small printer belt drive",
    "Make a 20-tooth GT2 pulley for a belt drive",
    "Make a 20-tooth GT2 driver pulley; the driven one comes later",
])
def test_a_pulley_for_a_belt_drive_is_one_pulley(sentence):
    assert _make(sentence)[0] == "timing_pulley"


@pytest.mark.parametrize("sentence,z1,z2", [
    ("Make an HTD 5M belt drive with a 20-tooth driver and a 60-tooth driven pulley", 20, 60),
    ("HTD 5M pulleys: driver 20 teeth, driven 60 teeth", 20, 60),      # the 60 was dropped: driven stayed 40, no note
    ("Make a GT2 belt drive: driver pulley with 16 teeth, driven pulley with 48 teeth", 16, 48),
])
def test_a_belt_drive_with_both_counts(sentence, z1, z2):
    tid, p, _ = _make(sentence)
    assert tid == "belt_drive" and (p["driver_teeth"], p["driven_teeth"]) == (z1, z2)


# ----------------------------------------------------------------------------- 5: a row of holes with no size
def _ops(sentence):
    r = R.interpret(sentence, None, [])
    return r, (r.spec or {}).get("params", {}).get("features") or (r.spec or {}).get("features") or []


def test_a_close_row_gets_holes_that_fit_between():
    """ "4 holes spaced 3 mm apart" took Ø5 holes and then overlapped them. A hole is at most half the spacing."""
    r, feats = _ops("Make a 60 x 30 x 8 mm bar with a row of 4 holes spaced 3 mm apart")
    assert r.errors == [] and feats[0]["op"] == "hole" and feats[0]["diameter"] == 1.5 and feats[1]["dx"] == 3.0
    assert "Hole size not given: used Ø1.5 mm." in r.action.assumptions


def test_a_bare_length_after_a_size_free_row_is_not_its_spacing():
    r, feats = _ops("Make a 60 x 30 x 8 mm bar with a row of 4 holes 12 mm")
    assert not any(f["op"] == "linear_pattern" for f in feats)
    assert any(a.startswith("Not used: 12 mm") for a in r.action.assumptions)


def test_a_tapped_row_with_no_thread_size_says_its_holes_are_plain():
    r, feats = _ops("Make a 60 x 30 x 8 mm bar with a row of 4 tapped holes 12 mm apart")
    assert [f["op"] for f in feats] == ["hole", "linear_pattern"]
    assert any(a.startswith("Tapped holes need a metric thread size") and "plain Ø5 mm holes" in a for a in r.action.assumptions)


# ----------------------------------------------------------------------------- 6: every inch thread, nothing made
def test_two_inch_threads_are_both_named_and_nothing_is_made():
    r = R.interpret("Make a 60 x 30 x 8 mm bar with four 10-32 tapped holes and four 1/4-20 tapped holes", None, [])
    assert r.spec is None and r.action.action == "clarify"
    assert r.action.explanation.startswith("10-32 and 1/4-20 are inch threads: FORGE cuts ISO metric threads in holes")


def test_a_range_is_not_an_inch_thread():
    r = R.interpret("Make a 60 x 30 x 8 mm bar with 3-5 tapped holes", None, [])
    assert "inch thread" not in r.action.explanation and not any("inch thread" in a for a in r.action.assumptions)


def test_an_inch_threaded_rod_is_still_a_fastener():
    tid, p, _ = _make("Make a 1/4-20 threaded rod 50 mm long")
    assert tid == "threaded_fastener" and p["size"] == "1/4_20_unc" and p["kind"] == "threaded_rod"


# ----------------------------------------------------------------------------- 7: a measured figure and its limit, printed as a pair
def test_a_limit_that_is_not_a_short_number_is_printed_to_the_figures_digits():
    """The review's bracket: mass 11.343456847814 g against a limit 1e-7 g lower printed "≤ 11.3435 g: 11.3435 g", not met."""
    v, lim = 11.343456847814394, 11.343456747814395
    vt, lt = _pair(v, lim, False, 2, True)
    assert float(vt) > float(lt) and vt == "11.3434568" and lt == "11.3434567"


@pytest.mark.parametrize("v,limit,ok,at_most,places", [
    (0.30000001, 0.3, False, True, 3),        # deflection over its limit by 10 nm
    (11.3418, 11.34, False, True, 2),          # mass
    (40.004, 40.0, False, True, 2),            # a side of the bounding box
    (1.996, 2.0, False, False, 2),             # a safety factor that misses 2
    (2.0, 2.0, True, False, 2),
])
def test_printed_figures_compare_as_the_verdict_does(v, limit, ok, at_most, places):
    vt, lt = _pair(v, limit, ok, places, at_most)
    assert (float(vt) <= float(lt) if at_most else float(vt) >= float(lt)) == ok


def test_a_miss_too_small_to_print_is_said_in_words():
    vt, lt = _pair(0.3 + 1e-13, 0.3, False, 3, True)
    assert vt.startswith("0.300, above the limit by 1e-13") and lt == "0.3"


def test_requirement_rows_print_the_pair():
    from forge import requirements
    from forge.spec import default_spec

    spec = default_spec("bracket")
    mass = requirements.evaluate(spec, {"max_mass_g": 1000}, run_load=False)["results"][0]["value"]
    row = requirements.evaluate(spec, {"max_mass_g": mass - 1e-7}, run_load=False)["results"][0]
    lim, got = row["wanted"].split()[1], row["measured"].split()[0]
    assert row["passed"] is False and float(got) > float(lim)


# ----------------------------------------------------------------------------- 8, 9: one note each
def test_a_narrow_plate_names_one_bolt_circle():
    _, p, notes = _make("An 80 x 40 x 6 mm plate with 3 M4 holes")
    assert p["circle_pcd"] == 28.0
    assert [n for n in notes if "bolt circle" in n] == [n for n in notes if n.startswith("Put the 3 holes evenly on a 28 mm bolt circle")]
    assert len([n for n in notes if "bolt circle" in n]) == 1 and "at least 6 mm in from the edge" in notes[0]


def test_a_gauge_beside_a_stated_thickness():
    _, p, notes = _make("Sheet metal bracket from 16 gauge steel, 1.5 mm thick, 40 mm and 30 mm flanges")
    assert p["thickness"] == 1.5
    assert notes[0].startswith("Gauge numbers are not read (16 gauge") and notes[0].endswith("the thickness you gave is used.")
    assert not any("2 mm thick until" in n for n in notes)
    _, p, notes = _make("Sheet metal bracket from 16 gauge steel, 40 mm and 30 mm flanges")
    assert p["thickness"] == 2.0 and "the sheet is 2 mm thick until you give its thickness" in notes[0]


# ----------------------------------------------------------------------------- 10: a legal example count
def test_the_hunting_example_count_is_one_the_gear_can_have():
    """18 : 400 suggested 401 teeth; the gear has at most 400. 399 = 3 · 7 · 19 and 398 are not coprime with 18;
    397 is prime, so it is the nearest legal count."""
    hi = int(TEMPLATES["gear_pair"].param("gear_teeth").max)
    text = hunting(18, 400, 8, hi)
    assert hi == 400 and "such as 397 (22.056 : 1)" in text and "401" not in text
    assert math.gcd(18, 397) == 1 and math.gcd(18, 399) > 1 and math.gcd(18, 398) > 1
    assert "repeats every 55 turns of the pinion" in hunting(18, 55)
    assert "wear" not in hunting(18, 54) + hunting(18, 55)
