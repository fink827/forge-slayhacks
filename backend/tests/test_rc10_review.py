"""Regression tests for the findings of the RC10 second-pass review, each reproduced by hand
first. Finding 2 (the stress card's hot-spot line across a factor of 1) is in e2e/fea.spec.ts."""
import re
from unittest.mock import patch

import pytest

from forge import fea, requirements
from forge.ai import RuleInterpreter
from forge.parsing import inches_to_mm

R = RuleInterpreter()
IN = 25.4
BAR = "Make a 60 x 30 x 8 mm bar with "


def _make(sentence):
    r = R.interpret(sentence, None, [])
    assert r.spec is not None, (sentence, r.action.explanation, r.errors)
    return r.spec["template"], r.spec["params"], r.action.assumptions


def _clarify(sentence):
    r = R.interpret(sentence, None, [])
    assert r.spec is None and r.action.action == "clarify", (sentence, r.spec and r.spec.get("features"))
    return r.action.explanation


# ----------------------------------------------------------------------------- 1: inch tapped holes with a class or "through"
@pytest.mark.parametrize("holes,named", [
    ("four 1/4-20 UNC-2B tapped holes.", "1/4-20 UNC-2B"),            # made twenty Ø5 holes
    ("four 1/4-20 UNC tapped through holes.", "1/4-20 UNC"),          # the same
    ("four 1/4-20 UNC 2B tapped holes.", "1/4-20 UNC 2B"),
    ("two 10-32 UNF threaded blind holes.", "10-32 UNF"),
])
def test_an_inch_tapped_hole_with_a_class_or_through_is_not_made(holes, named):
    text = _clarify(BAR + holes)
    assert named in text and "inch thread" in text


# ----------------------------------------------------------------------------- 3: a row's diameter said after its pitch
@pytest.mark.parametrize("row", [
    "a row of 4 holes 12 mm apart, 8 mm diameter.",             # was Ø5 and "Hole size not given"
    "a row of 4 holes 12 mm apart, 8 mm in diameter.",
    "a row of 4 holes 12 mm apart, diameter 8 mm.",
])
def test_a_row_keeps_a_diameter_said_after_its_pitch(row):
    _, _, notes = _make(BAR + row)
    feats = R.interpret(BAR + row, None, []).spec["features"]
    assert feats[0]["op"] == "hole" and feats[0]["diameter"] == 8.0
    assert feats[1] == {"op": "linear_pattern", "target": 1, "count": 4, "dx": 12.0, "dy": 0}
    assert not any("Hole size not given" in n for n in notes)


# ----------------------------------------------------------------------------- 4: "1/4-inch", "in.", "1 / 16 inch"
@pytest.mark.parametrize("sizes", [
    "1/4-inch plate and a 3/8-inch output shaft 3 inches long.",     # kept the default 4 mm plate and Ø8 shaft
    "1/4 in. plate and a 3/8 in. output shaft 3 in. long.",          # was refused: "Output shaft Ø must be ≤ 16 mm"
    "0.25-inch plate and a 0.375-inch output shaft 3-inch long.",
])
def test_motor_mount_hyphenated_and_abbreviated_inches(sizes):
    _, p, _ = _make("Make a NEMA 17 motor mount assembly with a " + sizes)
    assert (p["plate_thickness"], p["shaft_diameter"], p["shaft_length"]) == pytest.approx((6.35, 9.525, 76.2))


def test_a_fraction_written_with_spaces_round_its_slash():
    _, p, _ = _make("Sheet metal bracket from 1 / 16 inch steel")     # was "1 / 406.4 mm" and refused
    assert p["thickness"] == pytest.approx(IN / 16)


def test_the_helper_reads_hyphenated_and_abbreviated_inches():
    assert inches_to_mm("a 0.25-inch plate") == "a 6.35 mm plate"
    assert inches_to_mm("a 0.25 in. plate") == "a 6.35 mm plate"
    assert inches_to_mm("3 in. long") == "76.2 mm long"


# ----------------------------------------------------------------------------- 5: compact metric size, inch length
@pytest.mark.parametrize("sentence", [
    "Make an M10x1.5 inch long hex bolt.",          # was M8 (the size was not read)
    "Make an M10 x 1.5 inch long hex bolt.",        # was refused: 1.5 read as millimetres
    "Make an M10 hex bolt, 1.5 inches long.",       # control
])
def test_a_metric_bolt_with_an_inch_length(sentence):
    tid, p, _ = _make(sentence)
    assert tid == "threaded_fastener" and (p["size"], p["length"]) == ("m10", pytest.approx(1.5 * IN))


def test_a_metric_bolt_with_a_unit_length_still_reads_mm():
    for sentence in ("Make an M10x40 mm hex bolt", "Make an M10 x 4 cm hex bolt", "Make an M10 x 40 in stainless steel hex bolt",
                     "Make an M10 x 40 hex bolt"):
        _, p, _ = _make(sentence)
        assert (p["size"], p["length"]) == ("m10", pytest.approx(40.0)), sentence
    _, p, _ = _make("Make an M10x1.5 in. long hex bolt")
    assert (p["size"], p["length"]) == ("m10", pytest.approx(1.5 * IN))


# ----------------------------------------------------------------------------- 6: a zero denominator inside a list
@pytest.mark.parametrize("sentence", [
    "Sheet metal bracket from 1/16 inch steel, flanges 1/0 and 1 inch",   # was refused for "flange must be ≥ 5 mm"
    "Sheet metal bracket from 1 / 0 inch steel",
    "a 1/0-inch plate",
])
def test_a_zero_denominator_in_a_list_asks(sentence):
    text = _clarify(sentence)
    assert "0 below the line" in text


# ----------------------------------------------------------------------------- 7: SF row prints a pair that reads as judged
def _sf_row(sf, sf_min):
    result = {"results": {"safety_factor_p99": sf, "max_displacement_mm": 0.1, "p99_von_mises_mpa": 50 / sf,
                          "equilibrium_error": 0},
              "material": {"strength_kind": "yield", "name": "synthetic", "strength_mpa": 50},
              "mesh": {"elements": 1, "element": "synthetic element", "size_mm": 1}}
    with patch.object(fea, "suggest", return_value={"description": "synthetic supports"}), \
            patch.object(requirements, "strength_setup"), patch.object(fea, "run_fea", return_value=result):
        return requirements.load_rows({}, {"force_n": 100, "min_safety_factor": sf_min})["rows"][0]


@pytest.mark.parametrize("sf,sf_min", [(2.1234565, 2.1234564), (2.1234563, 2.1234564), (2.5, 2.0), (1.996, 2.0)])
def test_the_safety_factor_row_reads_as_judged(sf, sf_min):
    row = _sf_row(sf, sf_min)
    wanted = float(re.match(r"≥ (\S+) under", row["wanted"]).group(1))
    measured = float(re.match(r"[\d.]+", row["measured"]).group(0))
    assert row["passed"] == (sf >= sf_min)
    assert (measured >= wanted) == row["passed"], row


# ============================================================================= branch review
# ----------------------------------------------------------------------------- High 1: a row must not take another set's size
def test_a_row_does_not_take_the_diameter_of_the_corner_holes():
    feats = R.interpret(BAR + "a row of 4 holes 12 mm apart, and diameter 8 mm holes in each corner", None, []).spec["features"]
    assert feats[0]["op"] == "hole" and feats[0]["diameter"] == 5.0          # the row's default, as on main
    grid = next(f for f in feats if f["op"] == "grid_holes")
    assert grid["diameter"] == 8.0                                           # the corner holes keep their own size


# ----------------------------------------------------------------------------- High 2 / Medium 4: bolt length with a unit
def test_an_inch_length_keeps_an_explicit_fine_thread():
    _, p, notes = _make("Make an M10 x 2 inches long fine thread hex bolt")
    assert (p["size"], p["length"]) == ("m10x1.25", pytest.approx(2 * IN))
    assert any("fine pitch" in n for n in notes)


def test_a_pitch_sized_number_with_an_inch_unit_is_a_length():
    _, p, _ = _make("Make an M10 x 1.25 inch long hex bolt")                 # was M10x1.25, 30 mm
    assert (p["size"], p["length"]) == ("m10", pytest.approx(1.25 * IN))
    _, p, _ = _make("Make an M10x1.25 bolt 40 mm long")                      # a real fine pitch is still read
    assert (p["size"], p["length"]) == ("m10x1.25", pytest.approx(40.0))


# ----------------------------------------------------------------------------- Medium 3: more inch tapped-hole spellings
@pytest.mark.parametrize("holes,named", [
    ("four 1 / 4-20 UNC-2B tapped holes", "1/4-20 UNC-2B"),
    ("four 1/4-20 UNC-2B through tapped holes", "1/4-20 UNC-2B"),
])
def test_more_inch_tapped_hole_spellings_are_not_made(holes, named):
    text = _clarify(BAR + holes)
    assert named in text and "inch thread" in text
