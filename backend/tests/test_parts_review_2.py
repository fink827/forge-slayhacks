"""The second review of the single-part code (2026-12-08),
each claim reproduced against a value worked out here or measured on the solid. Written before the
fixes: every test failed on the code before the fixes, but for the 4.95 mm bore and the drawn lines (controls)."""
from __future__ import annotations

import math

import cadquery as cq
import pytest
from OCP.BRepAdaptor import BRepAdaptor_Surface

from forge import engine, importer, requirements, review
from forge.ai import RuleInterpreter
from forge.spec import default_spec, resolve

R3 = math.sqrt(3)  # a hex of across-flats size A reaches A/√3 from its centre


def spec(tid, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return s


def errors(tid, **params):
    return resolve(spec(tid, **params)).errors


def checks(tid, **params):
    rd = resolve(spec(tid, **params))
    assert rd.ok, rd.errors
    return {c.id: c.to_json() for c in rd.template.checks(rd.params)}


def solids(tid, **params):
    rd = resolve(spec(tid, **params))
    assert rd.ok, rd.errors
    return {c.name: c.shape for c in rd.template.build(rd.params)}


def holes(shape, diameter):
    return [f for f in shape.Faces() if f.geomType() == "CYLINDER" and abs(BRepAdaptor_Surface(f.wrapped).Cylinder().Radius() - diameter / 2) < 1e-6]


# Claims 1, 2 and 4 asked for a refusal. Saved designs rest on what used to be accepted, so these are failed checks.
# ----------------------------------------------------------------------------- 1: hex bores
def test_hex_bore_in_a_gear():
    p = dict(teeth=24, module=2, bore_type="hex", hub_diameter=0, lightening_holes=0)   # root radius 24 − 2.5 = 21.5
    assert 21.5 - 33 / R3 < 3 and checks("spur_gear", bore_diameter=33, **p)["rim"]["status"] == "fail"
    assert checks("spur_gear", bore_diameter=33, **{**p, "bore_type": "round"})["rim"]["status"] == "pass"
    c = checks("spur_gear", bore_diameter=31, **p)["rim"]
    assert c["status"] == "warn" and c["detail"].startswith(f"{21.5 - 31 / R3:.2f} mm")
    # the hub and the lightening holes are measured to the corners too (17.90 mm out)
    c = checks("spur_gear", bore_diameter=31, **{**p, "hub_diameter": 36})["hex_bore"]
    assert c["status"] == "fail" and c["detail"].startswith(f"{18 - 31 / R3:.2f} mm")
    assert checks("spur_gear", bore_diameter=31, **{**p, "hub_diameter": 40})["hex_bore"]["status"] == "pass"
    q = {**p, "teeth": 40, "lightening_holes": 6}                                       # between 17.5 and 34.5: centred 26.0 mm out
    c = checks("spur_gear", bore_diameter=31, lightening_hole_diameter=15, **q)["hex_bore"]
    assert c["status"] == "fail" and c["detail"].startswith(f"{26 - 7.5 - 31 / R3:.2f} mm")


def test_hex_bore_in_a_gear_pair():
    p = dict(module=2, pinion_teeth=24, gear_teeth=40, gear_bore=8, gear_bore_type="round", pinion_bore=33)
    assert "hex_bore" not in checks("gear_pair", pinion_bore_type="round", **p)
    c = checks("gear_pair", pinion_bore_type="hex", **p)["hex_bore"]
    assert c["status"] == "fail" and c["detail"].startswith(f"{21.5 - 33 / R3:.2f} mm below the pinion")
    # the plate's hole lets the hex shaft through: wider than its corners
    plate = solids("gear_pair", module=2, pinion_teeth=24, gear_teeth=40, gear_bore_type="hex", gear_bore=10,
                   base_plate=True, shaft_clearance=0.4)["Base plate"]
    assert len(holes(plate, 20 / R3 + 0.4)) == 1


def test_hex_bore_in_a_pulley():
    hub = dict(teeth=48, bore_type="hex", bore_diameter=13.85, bore_clearance=0.15, hub_diameter=20, set_screws=0)
    c = checks("timing_pulley", **hub)["hub_wall"]
    assert c["status"] == "warn" and c["detail"].startswith(f"{10 - 14 / R3:.2f} mm")    # 1.92, not 3.00
    bare = dict(teeth=48, bore_diameter=23.85, bore_clearance=0.15, hub_diameter=0, set_screws=0)
    assert checks("timing_pulley", bore_type="round", **bare)["root_wall"]["status"] == "pass"
    assert checks("timing_pulley", bore_type="hex", **bare)["root_wall"]["status"] == "fail"


def test_hex_bore_in_a_wheel():
    p = dict(bore_clearance=0.1, hub_diameter=19, bore_diameter=14.9)
    assert checks("wheel", bore_type="round", **p)["hub_wall"]["status"] == "pass"
    c = checks("wheel", bore_type="hex", **p)["hub_wall"]
    assert c["status"] == "fail" and c["detail"].startswith(f"{9.5 - 15 / R3:.2f} mm")   # 0.84


# ----------------------------------------------------------------------------- 2: rounded plate
def test_a_hole_cut_off_by_a_rounded_corner_fails():
    """Corner radius 25, inset 6: the hole's centre is 19·√2 = 26.87 mm from the arc's centre, outside it."""
    assert holes(solids("mounting_plate", corner_radius=25)["Plate"], 3.4) == []
    c = checks("mounting_plate", corner_radius=25)["edge"]
    assert c["status"] == "fail" and "no material left" in c["detail"]
    s = resolve(spec("mounting_plate", corner_radius=25)).canonical()
    fix = next(o for o in review.options(s, "edge") if o["changes"][0]["param"] == "corner_radius")
    assert fix["ask"] and fix["reaches"] == "pass"


def test_hole_to_edge_is_measured_to_the_rounded_outline():
    part = solids("mounting_plate", corner_radius=12)["Plate"]
    sides = [f for f in part.Faces() if f.geomType() == "CYLINDER" and f not in holes(part, 3.4)]
    real = min(h.distance(f) for h in holes(part, 3.4) for f in sides)
    assert real == pytest.approx(12 - 6 * math.sqrt(2) - 1.7, abs=1e-6)                  # 1.815, the straight sides say 4.30
    c = checks("mounting_plate", corner_radius=12)["edge"]
    assert c["status"] == "warn" and float(c["detail"].split()[0]) == pytest.approx(real, abs=0.006)


def test_countersink_and_chamfer_count_at_the_top_face():
    """Inset 6, Ø6.5 countersink: 2.75 mm left at the top; a 2 mm chamfer takes it to 0.75, under 1.2."""
    c = checks("mounting_plate", countersink=True)["edge"]
    assert c["status"] == "pass" and "2.75 mm at the top face" in c["detail"]
    c = checks("mounting_plate", countersink=True, edge_chamfer=2)["edge"]
    assert c["status"] == "warn" and "0.75 mm at the top face" in c["detail"]
    assert checks("mounting_plate", countersink=True, edge_chamfer=3)["edge"]["status"] == "fail"


# ----------------------------------------------------------------------------- 3: the wall repair
def test_a_wall_fix_that_moves_the_shaft_or_the_bolts_is_the_users_decision():
    """608: Ø22.15 pocket. Pillow block: the axis is pocket/2 + wall above the base, the slots 2·(that) + 14.8 apart."""
    out = review.run(spec("bearing_housing", style="pillow_block", wall=2.0))
    assert out["spec"]["params"]["wall"] == 2.0
    item = next(i for i in out["remaining"]["items"] if i["id"] == "wall")
    assert not item["auto"] and item["options"][0]["ask"]
    why = item["options"][0]["why"]
    assert "shaft height 13.075 → 14.075 mm" in why and "bolt spacing 40.95 → 42.95 mm" in why
    # round flange: the bolt circle moves. A square flange of a given size: nothing moves, so it is fixed
    assert review.options(resolve(spec("bearing_housing", wall=2.0)).canonical(), "wall")[0]["ask"]
    free = review.options(resolve(spec("bearing_housing", style="flange_square", flange_size=50, wall=2.0)).canonical(), "wall")[0]
    assert not free["ask"]


# ----------------------------------------------------------------------------- 4: enclosure
def test_rounding_that_cuts_the_screw_posts_fails():
    """(4.95·√2 − 2.4) / (√2 − 1) = 11.1 mm leaves 0.8 mm outside the lid's Ø3.2 holes."""
    assert [checks("enclosure", corner_radius=r)["boss"]["status"] for r in (11.1, 12, 22)] == ["pass", "fail", "fail"]
    assert any("cuts the screw bosses off" in e for e in errors("enclosure", corner_radius=28))   # this one never built
    assert errors("enclosure", corner_radius=28, bosses=False) == []
    opts = review.options(resolve(spec("enclosure", corner_radius=22)).canonical(), "boss")
    assert any(o["changes"][0] == {**o["changes"][0], "param": "corner_radius", "to": 11.1} for o in opts), [o["text"] for o in opts]


def test_four_screw_pairs_at_the_largest_radius():
    s = solids("enclosure", corner_radius=11.1)
    at = [sorted((round(f.Center().x, 3), round(f.Center().y, 3)) for f in holes(s[n], d)) for n, d in (("Base", 2.5), ("Lid", 3.2))]
    assert len(at[0]) == 4 and at[0] == at[1]


# ----------------------------------------------------------------------------- 5: STEP bores
@pytest.mark.parametrize("depth", [4.95, 4.97, 4.991])
def test_two_blind_bores_with_a_thin_web_stay_two(depth):
    part = (cq.Workplane("XY").box(16, 16, 10).faces(">Z").workplane().circle(2).cutBlind(-depth)
            .faces("<Z").workplane().circle(2).cutBlind(-depth)).val()
    r = importer.recognise(part)
    assert [round(h["depth"], 3) for h in r["holes"]] == [depth, depth] and r["recesses"] == []
    assert sorted(h["open"] for h in r["holes"]) == [[False, True], [True, False]]


# ----------------------------------------------------------------------------- 6 and 9: units
def read(text):
    i = RuleInterpreter().interpret(text, None)
    return i, {u.name: u.value for u in i.action.param_updates}


@pytest.mark.parametrize("text", ["Make a 50 x 60 mm x 1/4 inch mounting plate", "Make a 50 by 60 mm by 1/4 inch mounting plate"])
def test_each_size_has_the_unit_that_follows_it(text):
    _, p = read(text)
    assert [float(p[k]) for k in ("length", "width", "thickness")] == pytest.approx([50, 60, 6.35])


def test_a_zero_denominator_is_a_sentence():
    i, p = read("Make a 1/0 inch diameter wheel")
    assert i.action.action == "clarify" and "1/0" in i.action.explanation and not p


# ----------------------------------------------------------------------------- 7: grading
def test_a_check_of_another_part_type_is_not_met_rather_than_an_error():
    out = requirements.evaluate(default_spec("mounting_plate"), {"part_type": "timing_pulley", "checks_pass": ["flange"]})
    assert [r["passed"] for r in out["results"]] == [False, False]
    assert checks("timing_pulley")["flange"]["status"] == "pass"
    assert checks("timing_pulley", flange_height=0.5)["flange"]["status"] == "warn"


def test_a_check_named_twice_counts_once():
    out = requirements.evaluate(spec("mounting_plate", thickness=1.5), {"checks_pass": ["thickness", "edge", "edge"]})
    assert (out["met"], out["total"]) == (1, 2)


# ----------------------------------------------------------------------------- 8: drawing
def test_drawing_dimensions_are_the_solids():
    s = spec("wheel", diameter=200.0052, tire_groove=False)
    v = engine.drawing_views(s)
    x0, y0, x1, y1 = v["top"]["bounds"]
    assert f"{x1 - x0:.2f}" == f"{y1 - y0:.2f}" == "200.01"


@pytest.mark.parametrize("tid", ["bracket", "bearing_housing", "spur_gear"])
def test_drawn_lines_lie_in_the_dimensioned_box(tid):
    for k, v in engine.drawing_views(default_spec(tid)).items():
        pts = [p for pl in v["visible"] + v["hidden"] for p in pl]
        drawn = [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]
        assert v["bounds"] == pytest.approx(drawn, abs=0.02), k
