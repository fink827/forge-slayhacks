"""Butt hinge: knuckle layout, measured clearances, no overlap at any opening angle, and the
pin-joint strength estimates."""
import math

import pytest

from forge import assembly
from forge.engine import build_components, build_design, exact_bbox
from forge.materials import get_material
from forge.spec import default_spec, resolve


def hinge(**over):
    s = default_spec("hinge")
    s["params"].update(over)
    return s


def test_knuckles_share_the_length_and_the_pin_is_a_plain_rod():
    s = hinge()
    rd = resolve(s)
    g = rd.template._g(rd.params)
    assert len(g["a"]) == 3 and len(g["b"]) == 2                       # the fixed leaf holds both ends
    assert g["seg"] == pytest.approx((40 - 4 * 0.3) / 5)
    assert g["spans"][0][0] == pytest.approx(-20) and g["spans"][-1][1] == pytest.approx(20)
    _, comps = build_components(s)
    pin = next(c for c in comps if c.name == "Pin")
    assert pin.shape.Volume() == pytest.approx(math.pi / 4 * 3 ** 2 * 40, rel=1e-9)
    assert pin.purchased and pin.bom_name == "Steel pin Ø3 × 40 mm"


@pytest.mark.parametrize("angle", [0, 45, 90, 135, 180, 270])
def test_no_overlap_at_any_opening_angle(angle):
    _, comps = build_components(hinge(open_angle=angle))
    r = assembly.interference(comps)
    assert r["pairs_checked"] == 3 and r["clashes"] == []
    a, b = comps[0].shape, comps[1].shape
    bb = exact_bbox(b)   # the shape's own BoundingBox() follows its mesh once one exists
    if angle == 180:   # flat: 25 mm either side of the pin, as thick as the knuckles
        assert (bb.xmax, bb.zmax) == (pytest.approx(25.0), pytest.approx(6.0))
    if angle == 90:    # standing up: the leaf's edge is 25 mm above the pin axis (which is 3 mm up)
        assert bb.zmax == pytest.approx(28.0)
    if angle == 0:     # folded shut: leaf B lies on leaf A, touching it
        assert bb.zmin == pytest.approx(0.0, abs=1e-9) and bb.zmax == pytest.approx(6.0)
        assert assembly.min_distance(a, b) == pytest.approx(0.0, abs=1e-9)


def test_measured_clearances():
    b = build_design(hinge(open_angle=120))
    mates = {m["title"]: m for m in b["assembly"]["mates"]}
    assert all(m["ok"] for m in mates.values())
    assert mates["Pin in leaf A's knuckles"]["measured"]["diametral_clearance_mm"] == pytest.approx(0.3)
    assert mates["Pin in leaf B's knuckles"]["measured"]["axis_offset_mm"] == pytest.approx(0.0, abs=1e-9)
    assert mates["Gap between the two leaves' knuckles"]["measured"]["distance_mm"] == pytest.approx(0.3, abs=1e-6)
    # folded nearly shut the plates come closer than the knuckle gap, so that mate is not claimed
    assert len(build_design(hinge(open_angle=10))["assembly"]["mates"]) == 2


def test_pin_joint_estimates():
    s = hinge()
    rd = resolve(s)
    c = rd.template.capacity(rd.params)
    steel = get_material("steel1018")
    tau = 0.577 * float(steel.get("yield_mpa") or steel["tensile_mpa"])
    assert c["shear_planes"] == 4
    # 5 knuckles, 3 on leaf A and 2 on leaf B: each B knuckle carries F/2, and the three A knuckles share F as
    # F/3 each, so the planes carry F/3, F/6, F/6, F/3. The outer two reach τ first, at F = 3·A·τ, not 4·A·τ.
    assert c["pin_capacity_n"] == pytest.approx(3 * math.pi / 4 * 9 * tau)
    assert c["bearing_length_mm"] == pytest.approx(2 * (40 - 1.2) / 5)   # leaf B has the fewer knuckles
    assert c["bearing_stress_mpa"] == pytest.approx(c["pin_capacity_n"] / (3 * c["bearing_length_mm"]))
    chk = {x["id"]: x for x in build_design(s)["analysis"]["checks"]}
    assert chk["knuckle_bearing"]["status"] == "warn" and "knuckles give way first" in chk["knuckle_bearing"]["detail"]
    assert "4 shear planes" in chk["pin_shear"]["detail"]
    s["material"] = "steel1018"   # steel leaves carry the pin's full capacity only if bearing stays under yield
    chk = {x["id"]: x for x in build_design(s)["analysis"]["checks"]}
    assert chk["knuckle_bearing"]["status"] in ("pass", "warn")
    assert ("within" in chk["knuckle_bearing"]["detail"]) == (c["bearing_stress_mpa"] <= float(steel.get("yield_mpa") or steel["tensile_mpa"]))


def test_validation_parser_and_bom():
    assert any("odd number of knuckles" in e for e in resolve(hinge(knuckles=4)).errors)
    assert any("knuckle wall around the pin" in e for e in resolve(hinge(pin_diameter=5)).errors)
    assert any("would be" in e and "long" in e for e in resolve(hinge(knuckles=15, length=20)).errors)
    from forge.ai import RuleInterpreter, apply_action

    i = RuleInterpreter().interpret("Make a hinge 60 mm long with 30 mm leaves, 4 mm thick, 7 knuckles and a 4 mm pin, opened 90 degrees", None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "hinge"
    got = {k: spec["params"][k] for k in ("length", "leaf_width", "thickness", "knuckles", "pin_diameter", "open_angle")}
    assert got == {"length": 60.0, "leaf_width": 30.0, "thickness": 4.0, "knuckles": 7, "pin_diameter": 4.0, "open_angle": 90.0}
    bom = build_design(hinge())["bom"]
    pin = next(r for r in bom if r["part"].startswith("Steel pin"))
    assert pin["process"] == "Purchased" and pin["qty"] == 1
