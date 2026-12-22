"""Belt drive: exact centre distance for a whole-tooth belt, belt geometry, validation,
kinematics, BOM, exports and the offline parser."""
import math

import pytest

from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, export_bytes
from forge.spec import default_spec, resolve
from forge.templates.belt_drive import belt_length, centre_for_length


def bd(**p):
    s = default_spec("belt_drive")
    s["params"].update(p)
    return s


def test_belt_length_formula_matches_construction():
    # independent check: two arcs + two tangent segments on the pitch circles
    D, d, C = 38.197, 12.732, 70.0
    R, r = D / 2, d / 2
    beta = math.asin((R - r) / C)
    tangent = math.sqrt(C ** 2 - (R - r) ** 2)
    arcs = R * (math.pi + 2 * beta) + r * (math.pi - 2 * beta)
    assert belt_length(C, D, d) == pytest.approx(2 * tangent + arcs, rel=1e-12)
    assert centre_for_length(belt_length(C, D, d), D, d) == pytest.approx(C, abs=1e-9)


@pytest.mark.parametrize("z1,z2,c", [(20, 40, 80), (16, 60, 60), (20, 20, 100), (30, 18, 90)])
def test_whole_tooth_belt_and_solved_centre(z1, z2, c):
    s = bd(driver_teeth=z1, driven_teeth=z2, centre_distance=c, driven_bore=5 if z2 < 20 else 8)
    rd = resolve(s)
    assert rd.ok, rd.errors
    g = rd.template._g(rd.params)
    p = 2.0
    assert g["L"] == g["belt_teeth"] * p and float(g["belt_teeth"]).is_integer()
    D, d = max(z1, z2) * p / math.pi, min(z1, z2) * p / math.pi
    assert belt_length(g["C"], D, d) == pytest.approx(g["L"], abs=1e-9)
    assert abs(g["C"] - c) < p  # nearest whole tooth moves C by less than one pitch


def test_assembly_geometry_kinematics_bom_exports():
    s = bd(driver_teeth=20, driven_teeth=60, centre_distance=80, base_plate=True)
    b = build_design(s)
    assert [c["name"] for c in b["components"]] == ["Driver pulley", "Driven pulley", "Belt", "Base plate"]
    rd, comps = build_components(s)
    g = rd.template._g(rd.params)
    belt = next(c for c in comps if c.name == "Belt").shape
    bb = belt.BoundingBox()
    # driven pulley sits at the solved centre distance; the belt wraps both outside diameters
    assert bb.xmax == pytest.approx(g["C"] + 60 * 2 / math.pi / 2 - 0.254 + 0.63, abs=0.05)
    kin = {k["component"]: k for k in b["kinematics"]}
    assert kin["Driven pulley"]["ratio"] == pytest.approx(20 / 60)
    assert kin["Driven pulley"]["origin"][0] == pytest.approx(g["C"])
    parts = [r["part"] for r in b["bom"]]
    assert "Belt" not in parts and any("closed-loop timing belt, %d teeth" % g["belt_teeth"] in x for x in parts)
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    assert checks["teeth_mesh"]["status"] == "pass" and checks["mesh"]["status"] == "pass"
    for fmt in ("step", "stl"):
        assert export_bytes(s, fmt)[1]["ok"]


def test_validation():
    assert any("collide" in e for e in resolve(bd(driver_teeth=20, driven_teeth=60, centre_distance=30)).errors)
    assert any(e.startswith("Driver pulley:") for e in resolve(bd(driver_teeth=12, driver_bore=10)).errors)


def test_parser_belt_drive():
    r = RuleInterpreter()
    a = r.interpret("Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart", None).action
    assert a.template == "belt_drive"
    assert {u.name: u.value for u in a.param_updates} == {"profile": "gt2", "driver_teeth": 20, "driven_teeth": 60,
                                                          "centre_distance": 80}
    a = r.interpret("Design a 3:1 belt reduction with HTD 3M pulleys, 120 mm centre distance, on a base plate", None).action
    u = {x.name: x.value for x in a.param_updates}
    assert u == {"profile": "htd3m", "driven_teeth": 60, "base_plate": True, "centre_distance": 120}
