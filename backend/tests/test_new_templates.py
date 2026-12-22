"""Timing-belt pulley and bearing housing: geometry vs. standards, validation, exports, parser."""
import math

import cadquery as cq
import pytest

from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, exact_bbox, export_bytes
from forge.spec import default_spec, resolve
from forge.templates.bearing_housing import BEARINGS
from forge.templates.pulley import PROFILES


def spec(tid, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return s


def cyl_radii(build, comp=0):
    return [f["radius"] for f in build["components"][comp]["mesh"]["faces"] if f.get("radius")]


@pytest.mark.parametrize("profile,teeth,bore,hub", [("gt2", 20, 5, 16), ("htd3m", 24, 6, 18), ("htd5m", 30, 8, 22)])
def test_pulley_outside_diameter_matches_belt_standard(profile, teeth, bore, hub):
    pr = PROFILES[profile]
    b = build_design(spec("timing_pulley", profile=profile, teeth=teeth, bore_diameter=bore, hub_diameter=hub))
    od = teeth * pr["p"] / math.pi - 2 * pr["pld"]
    radii = cyl_radii(b)
    assert any(abs(r - od / 2) < 1e-4 for r in radii)  # face info is rounded to 1e-4, (od / 2, sorted(set(radii)))
    faces = b["components"][0]["mesh"]["faces"]
    if profile == "gt2":  # one measured-profile spline face per groove, exactly 0.764 mm deep
        grooves = [f for f in faces if f["feature"] == "Belt grooves" and f["type"] != "CYLINDER"]
        assert len(grooves) == teeth
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        _, comps = build_components(spec("timing_pulley", profile=profile, teeth=teeth, bore_diameter=bore,
                                         hub_diameter=hub))
        axis = cq.Edge.makeLine(cq.Vector(0, 0, -50), cq.Vector(0, 0, 50))
        groove_faces = [fc for fc in comps[0].shape.Faces() if fc.geomType() not in ("CYLINDER", "PLANE")]
        d = min(BRepExtrema_DistShapeShape(axis.wrapped, fc.wrapped).Value() for fc in groove_faces)
        assert d == pytest.approx(od / 2 - 0.76447, abs=1e-6)
    else:  # one groove-bottom face per tooth, at the nominal groove radius
        bottoms = [f for f in faces if f.get("radius") == pytest.approx(pr["r"], abs=1e-6)]
        assert len(bottoms) == teeth
        assert all(f["feature"] == "Belt grooves" for f in bottoms)
    assert b["analysis"]["derived"]["Belt travel per rev"] == f"{teeth * pr['p']:g} mm"


def test_pulley_axial_stack_and_exports():
    s = spec("timing_pulley", belt_width=6, width_clearance=1, flange_thickness=1.2, hub_length=7)
    _, comps = build_components(s)
    bb = exact_bbox(comps[0].shape)
    assert bb.zlen == pytest.approx(7 + 1.2 + 7 + 1.2, abs=1e-6)
    for fmt in ("step", "stl"):
        _, rep = export_bytes(s, fmt)
        assert rep["ok"], rep


@pytest.mark.parametrize("params,needle", [
    ({"teeth": 8, "bore_diameter": 5}, "groove root"),
    ({"hub_diameter": 7, "bore_diameter": 5}, "Hub wall"),
    ({"hub_diameter": 0, "set_screws": 2}, "need a hub"),
    ({"hub_length": 3, "set_screw_diameter": 2.5}, "Hub length"),
])
def test_pulley_validation(params, needle):
    errs = resolve(spec("timing_pulley", **params)).errors
    assert any(needle in e for e in errs), errs


def test_pulley_flags_thin_lands_honestly():
    b = build_design(default_spec("timing_pulley"))
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    assert checks["profile"]["status"] == "info" and "not Gates' proprietary data" in checks["profile"]["detail"]
    # measured GT2 groove is 1.494 mm wide at the OD: land = 2·OD/PD − 1.494 ≈ 0.43 mm < 0.5 mm
    assert checks["land"]["status"] == "fail" and checks["land"]["detail"].startswith("0.43 mm")
    htd = {c["id"]: c for c in build_design(spec("timing_pulley", profile="htd5m", teeth=24, bore_diameter=8,
                                                   hub_diameter=22))["analysis"]["checks"]}
    assert "not the ISO 13050" in htd["profile"]["detail"]
    assert b["analysis"]["wall_thickness"]["min"] < 0.8  # the ray-cast agrees


@pytest.mark.parametrize("bearing", ["608", "6001", "6204"])
def test_round_flange_housing_volume_exact(bearing):
    d, D, B = BEARINGS[bearing]
    p = dict(bearing=bearing, style="flange_round", fit_allowance=0.15, lip_thickness=1.5, wall=4,
             bolt_count=3, bolt_diameter=3.4)
    rd = resolve(spec("bearing_housing", **p))
    assert rd.ok, rd.errors
    g = rd.template._g(rd.params)
    T = B + 1.5
    expected = (math.pi * (g["fs"] / 2) ** 2 * T - math.pi * (g["pocket"] / 2) ** 2 * B
                - math.pi * (g["lip_d"] / 2) ** 2 * 1.5 - 3 * math.pi * 1.7 ** 2 * T)
    _, comps = build_components(spec("bearing_housing", **p))
    assert comps[0].shape.Volume() == pytest.approx(expected, rel=1e-9)
    assert g["pocket"] == pytest.approx(D + 0.15)
    assert d + 0.35 * (D - d) < g["lip_d"] < g["pocket"]


def test_pillow_block_pocket_axis_and_height():
    b = build_design(spec("bearing_housing", style="pillow_block", bearing="608", wall=4))
    pocket = [f for f in b["components"][0]["mesh"]["faces"] if f.get("radius") == pytest.approx((22 + 0.15) / 2)]
    assert pocket and all(f["feature"] == "Bearing pocket" for f in pocket)
    assert all([abs(x) for x in f["axis"]] == pytest.approx([0, 1, 0]) for f in pocket)
    # exact cylinder location from the B-rep: shaft axis sits at D_pocket/2 + wall above the base
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    _, comps = build_components(spec("bearing_housing", style="pillow_block", bearing="608", wall=4))
    cyl = next(BRepAdaptor_Surface(fc.wrapped).Cylinder() for fc in comps[0].shape.Faces()
               if fc.geomType() == "CYLINDER" and abs(BRepAdaptor_Surface(fc.wrapped).Cylinder().Radius() - 11.075) < 1e-9)
    loc = cyl.Axis().Location()
    assert (loc.X(), loc.Z()) == pytest.approx((0, (22 + 0.15) / 2 + 4), abs=1e-9)
    assert b["analysis"]["totals"]["bbox"]["min"][2] == pytest.approx(0, abs=1e-6)
    for fmt in ("step", "stl"):
        _, rep = export_bytes(spec("bearing_housing", style="pillow_block"), fmt)
        assert rep["ok"], rep


@pytest.mark.parametrize("params,needle", [
    ({"lip_diameter": 10}, "inner race"),
    ({"lip_diameter": 21.5}, "no lip"),
    ({"style": "pillow_block", "bolt_spacing": 20}, "under the bearing boss"),
    ({"style": "flange_round", "flange_size": 30}, "too small"),
])
def test_bearing_housing_validation(params, needle):
    errs = resolve(spec("bearing_housing", **params)).errors
    assert any(needle in e for e in errs), errs


def test_rule_parser_new_templates():
    r = RuleInterpreter()
    a = r.interpret("Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.", None).action
    u = {x.name: x.value for x in a.param_updates}
    assert a.template == "timing_pulley"
    assert u["teeth"] == 20 and u["belt_width"] == 6 and u["bore_diameter"] == 5 and u["set_screws"] == 2
    assert u["bore_type"] == "d_shaft"
    a = r.interpret("Design a pillow block for a 608 bearing with M5 mounting slots.", None).action
    u = {x.name: x.value for x in a.param_updates}
    assert a.template == "bearing_housing"
    assert u == {"bearing": "608", "style": "pillow_block", "bolt_diameter": 5.5, "slotted": True}
