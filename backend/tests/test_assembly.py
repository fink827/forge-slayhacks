"""Assemblies: fastener selection against the ISO tables, mates measured on the built solids,
interference between parts (zero by design, and a deliberate clash with a closed-form volume),
exploded-view data and the assembly BOM."""
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from forge import assembly, fasteners
from forge.api import app
from forge.engine import build_components, build_design, exact_bbox
from forge.spec import default_spec, resolve
from forge.templates.base import Component


def mm(**over):
    s = default_spec("motor_mount")
    s["params"].update(over)
    return s


# ----------------------------------------------------------------------------- fasteners
def test_iso_tables():
    assert fasteners.SOCKET_HEAD["M3"][:3] == (5.5, 3.0, 2.5)      # ISO 4762: dk, k, s
    assert fasteners.SOCKET_HEAD["M6"][:3] == (10.0, 6.0, 5.0)
    assert fasteners.clearance_hole("M3", "medium") == 3.4          # ISO 273
    assert fasteners.clearance_hole("m4", "fine") == 4.3 and fasteners.clearance_hole("M5", "coarse") == 5.8
    assert fasteners.major_max("M3") == pytest.approx(2.980)        # 6g: d − 0.020
    assert fasteners.major_max("M6") == pytest.approx(5.974)        # 6g: d − 0.026
    assert fasteners.standard_lengths("M3") == [5, 6, 8, 10, 12, 16, 20, 25, 30]


@pytest.mark.parametrize("plate,length,engaged", [(3.0, 6, 3.0), (4.0, 8, 4.0), (5.0, 8, 3.0), (6.0, 10, 4.0), (7.0, 10, 3.0)])
def test_screw_selection_for_a_blind_tapped_hole(plate, length, engaged):
    """Longest standard length that stays inside the motor's 4.5 mm thread, at least 1 × d engaged."""
    s = fasteners.select_screw("M3", plate, hole_depth_mm=4.5)
    assert (s["length_mm"], s["engagement_mm"]) == (length, engaged)
    assert 3.0 <= s["engagement_mm"] <= 4.5 and s["designation"] == f"ISO 4762 M3×{length}"


def test_screw_selection_gaps_through_holes_and_no_fit():
    # the standard lengths are 2 mm apart here, so a 3.2 mm plate can't reach 1 × d: best effort, flagged
    s = fasteners.select_screw("M3", 3.2, hole_depth_mm=4.5)
    assert (s["length_mm"], s["meets_minimum"]) == (6, False) and s["engagement_mm"] == pytest.approx(2.8)
    assert fasteners.select_screw("M4", 10.0, min_engagement_d=1.5)["length_mm"] == 16  # through hole: shortest with ≥ 6 mm
    with pytest.raises(ValueError, match="No standard M3 screw length fits"):
        fasteners.select_screw("M3", 40, hole_depth_mm=4.5)  # the longest M3 is 30 mm


def test_screw_solid_volume():
    s = fasteners.socket_head_screw("M3", 8)
    head = math.pi / 4 * 5.5 ** 2 * 3.0 - (3 * math.sqrt(3) / 2 * (2.5 / math.sqrt(3)) ** 2) * 1.5  # minus the hex socket
    shank = math.pi / 4 * 2.98 ** 2 * 8
    assert s.Volume() == pytest.approx(head + shank, rel=1e-6)
    bb = exact_bbox(s)
    assert (bb.zmin, bb.zmax) == pytest.approx((-8.0, 3.0))


# ----------------------------------------------------------------------------- measuring
def test_min_distance_and_interference_on_plain_solids():
    a = Component("A", cq.Workplane("XY").box(10, 10, 10).val())
    b = Component("B", cq.Workplane("XY").box(10, 10, 10).translate((12, 0, 0)).val())
    c = Component("C", cq.Workplane("XY").box(10, 10, 10).translate((8, 0, 0)).val())   # overlaps A by 2 × 10 × 10
    t = Component("T", cq.Workplane("XY").box(10, 10, 10).translate((-10, 0, 0)).val())  # touches A
    assert assembly.min_distance(a.shape, b.shape) == pytest.approx(2.0)
    assert assembly.min_distance(a.shape, t.shape) == pytest.approx(0.0, abs=1e-9)
    r = assembly.interference([a, b, c, t])
    assert r["pairs_checked"] == 6
    got = {(x["a"], x["b"]): x["volume_mm3"] for x in r["clashes"]}
    assert got == {("A", "C"): pytest.approx(200.0), ("B", "C"): pytest.approx(600.0)}
    assert r["clashes"][0]["center"] == pytest.approx([4.0, 0, 0])


def test_gear_pair_teeth_mesh_without_touching():
    """Measured, not assumed: the default gear pair has no overlap, and the smallest gap
    between the flanks is the backlash seen along the line of action, j·cos α (j = 0.1 mm)."""
    _, comps = build_components(default_spec("gear_pair"))
    r = assembly.interference(comps)
    assert r["pairs_checked"] == 3 and r["clashes"] == []
    gap = assembly.min_distance(comps[0].shape, comps[1].shape)
    assert gap == pytest.approx(0.1 * math.cos(math.radians(20)), rel=0.02)


# ----------------------------------------------------------------------------- the assembly
@pytest.fixture(scope="module")
def built():
    return build_design(mm())


def test_motor_mount_builds_with_zero_interference(built):
    names = [c["name"] for c in built["components"]]
    assert names == ["Mount", "Motor", "Motor shaft", "Coupler", "Output shaft", "Screw 1", "Screw 2", "Screw 3", "Screw 4"]
    asm = built["assembly"]
    assert asm["pairs_checked"] == 36 and asm["clashes"] == []
    chk = {c["id"]: c for c in built["analysis"]["checks"]}
    assert chk["interference"]["status"] == "pass" and "36 pairs" in chk["interference"]["detail"]


def test_every_mate_is_measured_and_holds(built):
    mates = built["assembly"]["mates"]
    assert len(mates) == 5 + 3 * 4 and all(m["ok"] for m in mates), [m for m in mates if not m["ok"]]
    by = {m["title"]: m for m in mates}
    assert by["Motor pilot in the plate's pilot hole"]["measured"]["diametral_clearance_mm"] == pytest.approx(0.3)
    assert by["Motor shaft in the coupler"]["measured"]["diametral_clearance_mm"] == pytest.approx(0.15)
    assert by["Output shaft in the coupler"]["measured"]["axis_offset_mm"] == pytest.approx(0.0, abs=1e-9)
    assert by["Gap between the two shaft ends"]["measured"]["distance_mm"] == pytest.approx(1.0)
    assert by["Motor flange against the back of the plate"]["measured"]["distance_mm"] == pytest.approx(0.0, abs=1e-9)
    assert by["Screw 1 through its clearance hole"]["measured"]["diametral_clearance_mm"] == pytest.approx(3.4 - 2.98)
    assert built["analysis"]["checks"] and any(c["id"] == "mates" and c["status"] == "pass" for c in built["analysis"]["checks"])


def test_screws_are_selected_and_listed_in_the_bom(built):
    assert built["analysis"]["derived"]["Motor screws"] == "4 × ISO 4762 M3×8"
    rows = {r["part"]: r for r in built["bom"]}
    assert rows["ISO 4762 M3×8 socket head cap screw"]["qty"] == 4
    assert rows["ISO 4762 M3×8 socket head cap screw"]["process"] == "Purchased"
    motor = next(r for r in built["bom"] if r["part"].startswith("NEMA 17 stepper motor"))
    assert motor["qty"] == 1 and motor["process"] == "Purchased" and motor["mass_g"] == ""  # an envelope, not a mass model
    assert "Motor shaft" not in rows  # part of the motor
    # a thicker plate gets a longer screw
    assert build_design(mm(plate_thickness=6))["analysis"]["derived"]["Motor screws"] == "4 × ISO 4762 M3×10"


def test_a_deliberate_clash_is_found_with_the_right_volume():
    """A 12 mm screw through a 4 mm plate runs 3.5 mm past the motor's 4.5 mm tapped hole."""
    b = build_design(mm(screw_length=12))
    clashes = b["assembly"]["clashes"]
    assert sorted((c["a"], c["b"]) for c in clashes) == [("Motor", f"Screw {i}") for i in range(1, 5)]
    want = math.pi / 4 * 2.98 ** 2 * (12 - 4 - 4.5)
    for c in clashes:
        assert c["volume_mm3"] == pytest.approx(want, rel=1e-6)
        assert c["mesh"]["count"] > 0
    chk = {c["id"]: c for c in b["analysis"]["checks"]}
    assert chk["interference"]["status"] == "fail" and "Motor and Screw 1" in chk["interference"]["detail"]
    assert chk["screw"]["status"] == "fail" and "bottoms out" in chk["screw"]["detail"]


def test_validation_messages():
    assert any("too narrow" in e for e in resolve(mm(width=46)).errors)
    assert any("motor shaft is too short" in e for e in resolve(mm(motor_shaft_length=14)).errors)
    assert any("doesn't reach through" in e for e in resolve(mm(screw_length=3)).errors)
    assert resolve(mm(gussets=False, width=44)).ok


def test_explode_kinematics_and_endpoint(built):
    ex = {e["component"]: e for e in built["explode"]}
    assert ex["Motor"]["direction"] == [-1.0, 0.0, 0.0] and ex["Output shaft"]["direction"] == [1.0, 0.0, 0.0]
    assert "Mount" not in ex and set(ex) == {c["name"] for c in built["components"]} - {"Mount"}
    assert {k["component"] for k in built["kinematics"]} == {"Motor shaft", "Coupler", "Output shaft"}
    with TestClient(app) as c:
        r = c.post("/api/build", json={"spec": mm(screw_length=12)})
        assert r.status_code == 200, r.text
        assert len(r.json()["assembly"]["clashes"]) == 4


def test_offline_parser_reads_the_assembly_and_leaves_plates_alone():
    from forge.ai import RuleInterpreter, apply_action

    R = RuleInterpreter()
    i = R.interpret("motor mount for a nema 17 with a 5 mm thick plate, no gussets and a 10 mm shaft 100 mm long", None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "motor_mount"
    got = {k: spec["params"][k] for k in ("plate_thickness", "gussets", "shaft_diameter", "shaft_length")}
    assert got == {"plate_thickness": 5.0, "gussets": False, "shaft_diameter": 10.0, "shaft_length": 100.0}
    tpl = resolve(default_spec("motor_mount")).template
    assert apply_action(R.interpret(tpl.example_prompt, None).action, None)[0]["params"]["shaft_length"] == 60.0
    # a motor-mount *plate* is still the flat plate, and an unsupported frame size is said out loud
    assert R.interpret("Make a NEMA 17 motor mount plate, 5 mm thick", None).action.template == "mounting_plate"
    assert any("Only NEMA 17" in a for a in R.interpret("NEMA 23 motor mount assembly", None).action.assumptions)


def test_fea_preset_for_the_mount():
    from forge.fea import suggest

    g = suggest(mm())
    assert g["component"] == "Mount" and len(g["fixtures"]) == 2 and len(g["load_faces"]) == 4
    assert "foot holes" in g["description"]


def test_assembly_exports_every_part():
    from forge.engine import export_bytes

    _, rep = export_bytes(mm(), "step")
    assert rep["ok"] and rep["reimported_solids"] == 9 and rep["volume_error_pct"] < 0.01
    _, rep = export_bytes(mm(), "stl", "Mount")
    assert rep["ok"] and rep["watertight"]


def test_reference_parts_carry_no_mass(built):
    comps = {c["name"]: c for c in built["analysis"]["components"]}
    assert comps["Motor"]["reference"] and comps["Motor"]["mass_g"] == 0.0
    made = sum(c["mass_g"] for c in comps.values())
    assert built["analysis"]["totals"]["mass_g"] == pytest.approx(made)
    # the output shaft is a plain steel rod: π/4 · 8² · 60 mm³ at 7.87 g/cm³
    assert comps["Output shaft"]["volume_mm3"] == pytest.approx(math.pi / 4 * 64 * 60, rel=1e-9)
    assert comps["Output shaft"]["mass_g"] == pytest.approx(math.pi / 4 * 64 * 60 * comps["Output shaft"]["density"] / 1000)


def test_interference_measures_each_part_once_and_answers_as_pairwise_overlap():
    """`interference` hands `_overlap` the boxes and face counts it measured once per part (2026-12-13):
    the answer is the pairwise `_overlap` one, pair for pair."""
    import cadquery as cq

    from forge import assembly as asm
    from forge.templates.base import Component

    def comp(name, x):
        return Component(name, cq.Workplane("XY").box(10, 10, 10).translate((x, 0, 0)).val())

    comps = [comp("a", 0), comp("b", 6), comp("c", 40)]
    calls = []
    real = cq.Shape.BoundingBox
    out = asm.interference(comps)
    assert out["pairs_checked"] == 3 and [(c["a"], c["b"]) for c in out["clashes"]] == [("a", "b")]
    direct = asm._overlap(comps[0].shape, comps[1].shape)
    assert abs(out["clashes"][0]["volume_mm3"] - direct.Volume()) < 1e-9
    assert asm._overlap(comps[0].shape, comps[2].shape) is None
    # each part's box is taken once, not once per pair
    import unittest.mock as m
    with m.patch.object(cq.Shape, "BoundingBox", autospec=True, side_effect=real) as bb:
        asm.interference(comps)
    assert bb.call_count == 3 + 1  # three boxes, and the one the overlap's volume check reads
    del calls
