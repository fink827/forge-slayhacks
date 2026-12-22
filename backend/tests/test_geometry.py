"""Geometry invariants checked against hand calculations."""
import math

import pytest

from forge.engine import build_components, build_design
from forge.spec import default_spec, resolve
from forge.templates import TEMPLATES


def spec(tid, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return s


def test_plain_wheel_volume_matches_hand_calc():
    s = spec("wheel", tire_groove=False, bore_type="round", bore_clearance=0.0, bore_diameter=4)
    _, comps = build_components(s)
    R, W, rt, web, hub, bore = 32.5, 15, 5, 4, 7, 2
    expected = (math.pi * (R**2 - (R - rt)**2) * W + math.pi * ((R - rt)**2 - hub**2) * web
                + math.pi * hub**2 * W - math.pi * bore**2 * W)
    assert comps[0].shape.Volume() == pytest.approx(expected, rel=2e-3)


def test_plate_volume_exact():
    s = spec("mounting_plate", corner_radius=0, corner_holes=False, pattern="none")
    _, comps = build_components(s)
    assert comps[0].shape.Volume() == pytest.approx(100 * 60 * 4, rel=1e-9)


def test_gear_diameters():
    b = build_design(spec("spur_gear", module=2, teeth=30))
    od = b["analysis"]["totals"]["bbox_size"][0]
    assert od == pytest.approx(2 * (30 + 2), abs=0.02)  # d_a = m(z+2)


def test_mass_uses_material_density():
    b = build_design(spec("mounting_plate") | {"material": "al6061"})
    t = b["analysis"]["totals"]
    assert t["mass_g"] == pytest.approx(t["volume_mm3"] * 2.70 / 1000)


def test_wall_thickness_raycast_on_known_plate():
    b = build_design(spec("mounting_plate", thickness=3))
    assert b["analysis"]["wall_thickness"]["min"] == pytest.approx(3.0, abs=0.01)


@pytest.mark.parametrize("tid,bad", [
    ("wheel", {"bore_diameter": 13}),
    ("wheel", {"tire_groove_depth": 6}),
    ("spur_gear", {"teeth": 10}),
    ("bracket", {"thickness": 30}),
    ("enclosure", {"wall": 40}),
    ("shaft_coupler", {"bore_a_diameter": 18}),
])
def test_constraint_violations_are_caught_before_cad(tid, bad):
    assert not resolve(spec(tid, **bad)).ok


def test_all_template_defaults_valid():
    for tid in TEMPLATES:
        assert resolve(default_spec(tid)).ok, tid


def test_gear_pair_meshes_without_interference():
    import cadquery as cq
    rd, comps = build_components(default_spec("gear_pair"))
    pinion, gear = comps[0].shape, comps[1].shape
    assert pinion.intersect(gear).Volume() < 1e-6          # no interference when phased
    assert 0 < pinion.distance(gear) < 0.2                   # but in mesh (backlash gap only)
    a = rd.params["module"] * (rd.params["pinion_teeth"] + rd.params["gear_teeth"]) / 2
    mis = gear.rotate(cq.Vector(a, 0, 0), cq.Vector(a, 0, 1), 180 / rd.params["gear_teeth"])
    assert pinion.intersect(mis).Volume() > 1                # phasing constraint matters
    plate = comps[2].shape
    assert plate.intersect(gear).Volume() < 1e-6 and plate.intersect(pinion).Volume() < 1e-6
