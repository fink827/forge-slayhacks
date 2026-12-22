"""The engineering fixes of 2026-12-14 (after the audit of the Systems checks): what a D-bore's flat carries, the
pinion's push on the motor, the load factor and strength basis of Tooth strength, one verdict scale for a torque
margin, the stress-concentration factor at a shaft's flat, and where each strength figure comes from. Every number
is compared with a hand calculation written out here."""
import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest

from forge.materials import MATERIALS, UNSOURCED, strength_basis
from forge.systems import examples, fits, gears, shaft, torque
from forge.systems.build import assemble


def _c(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def _part(spec, pid):
    return next(p for p in spec["parts"] if p["id"] == pid)


@pytest.fixture(scope="module")
def gearbox():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def gripper():
    return assemble(examples.gripper())


@pytest.fixture(scope="module")
def robot():
    return assemble(examples.robot_chassis())


# ------------------------------------------------------------------ the flat's formula
def test_flat_pressure_is_the_moment_of_a_linear_pressure_integrated_numerically():
    w, L, T = 3.0, 14.0, 1180.0                  # a Ø5 shaft, flat 2.0 mm from the axis: w = 2 √(2.5² − 2²) = 3.0
    n = torque.flat_pressure(T, {"i_mm4": L * w ** 3 / 24, "s_mm3": L * w ** 2 / 8, "reach_mm": w / 2})
    assert n["p_max_mpa"] == pytest.approx(12 * 1180 / (14 * 9))          # 112.4 MPa
    x = np.linspace(0, w / 2, 200001)                                      # half the flat presses, 0 at the middle
    p = n["p_max_mpa"] * x / (w / 2)
    assert float(np.trapezoid(p * x * L, x)) == pytest.approx(T, rel=1e-6)   # its moment about the axis is the torque
    assert float(np.trapezoid(1.0 * x * L, x)) == pytest.approx(n["per_mpa_nmm"], rel=1e-6)   # yielded across: L w² / 8


def test_no_flat_is_refused():
    with pytest.raises(ValueError):
        torque.flat_pressure(100.0, {"i_mm4": 0.0, "s_mm3": 0.0, "reach_mm": 0.0})


def _patch(built, motor, wheel):
    M, W = built.parts[motor], built.parts[wheel]
    return fits.flat_patch(M, M.interfaces["shaft"], W, W.interfaces["bore"], 2.5)


def test_the_patch_of_a_whole_flat_has_the_rectangles_moments(gearbox):
    p = _patch(gearbox, "motor", "pinion")
    assert (p["from_axis"], p["width_mm"], p["length_mm"]) == pytest.approx((2.0, 3.0, 14.0), abs=1e-6)
    assert p["share"] == pytest.approx(1.0, abs=1e-6) and p["reach_mm"] == pytest.approx(1.5, abs=1e-6)
    assert p["i_mm4"] == pytest.approx(14.0 * 27 / 24, rel=1e-6) and p["s_mm3"] == pytest.approx(14.0 * 9 / 8, rel=1e-6)


def test_the_set_screws_hole_and_the_lead_in_are_taken_off_the_wheels_patch(robot):
    """By hand: the M3 set screw's tapped hole (Ø2.5) through the middle of the 3 mm flat takes out less than its circle,
    and most of what it takes lies near the middle line, where the pressure is low."""
    p = _patch(robot, "motor_l", "wheel_l")
    gone = 3.0 * p["length_mm"] * (1 - p["share"])
    hole = math.pi * 1.25 ** 2                                             # 4.9 mm²
    assert hole - 0.05 < gone < hole + 2.5                                 # and the cone at the bore's mouth, under 1 mm long
    whole = p["length_mm"] * 27 / 24
    assert whole * (1 - 2 * gone / (3.0 * p["length_mm"])) < p["i_mm4"] < whole
    half_hole = math.pi * 1.25 ** 4 / 8                                     # ∫ x² dA over half of that circle
    assert p["i_mm4"] < whole - half_hole + 1e-6


# ------------------------------------------------------------------ the three examples
def test_gearbox_flats_warn_with_hand_numbers(gearbox):
    c = _c(gearbox, "flat_torque")
    assert (c["status"], c["basis"], c["gate"]) == ("warn", "calculated", False)
    by = {b["part"]: b for b in c["numbers"]["bores"]}
    # pinion on the motor: flat across 4.5 on Ø5 → 2.0 from the axis → 3.0 wide; 14.0 mm of it inside (measured)
    assert by["pinion"]["width_mm"] == pytest.approx(3.0) and by["pinion"]["length"] == pytest.approx(14.0, abs=0.01)
    assert by["pinion"]["p_max_mpa"] == pytest.approx(12 * 2 * 590 / (14.0 * 9), rel=1e-3)          # 112.4 MPa
    assert by["pinion"]["safety_factor"] == pytest.approx(50 / 112.38, rel=1e-3)                     # 0.44
    # output gear on the bought shaft: 1 mm cut on Ø5 → 1.5 from the axis → 4.0 wide; hub 4.8 + face 8 = 12.8 inside
    g = by["gear"]
    assert g["width_mm"] == pytest.approx(4.0) and g["length"] == pytest.approx(12.8, abs=0.01)
    assert g["torque_nmm"] == pytest.approx(590 * 45 / 18)                                           # 1475 N·mm
    assert g["p_max_mpa"] == pytest.approx(12 * 2 * 1475 / (12.8 * 16), rel=1e-3)                    # 172.9 MPa
    assert g["safety_factor"] == pytest.approx(50 / 172.85, rel=1e-3)                                # 0.29
    assert g["yielded_over_unfactored"] == pytest.approx(50 * 12.8 * 16 / 8 / 1475, rel=1e-3)        # 0.87
    assert c["numbers"]["part"] == "gear" and c["numbers"]["strength_kind"] == "tensile"
    assert "tensile strength of 50 MPa for PETG" in c["detail"] and "it warns and does not fail" in c["detail"]
    assert any(UNSOURCED in a for a in c["assumptions"])
    assert set(c["parts"]) == {"gear", "pinion"}
    assert "What the flat really holds is not known" in c["detail"] and "strip" not in c["detail"]
    # 0.87 < 1: the assumed cap does not carry the unfactored torque, and the row says so of the gear only
    assert "the flat of Output gear would carry less than the torque the motor's holding torque puts on it" in c["detail"]


def test_gripper_and_robot_flats(gripper, robot):
    g = _c(gripper, "flat_torque")
    assert g["status"] == "warn" and [b["part"] for b in g["numbers"]["bores"]] == ["gear_a"]
    assert g["numbers"]["p_max_mpa"] == pytest.approx(12 * 2 * 590 / (15.0 * 9), rel=1e-3)           # 104.9 MPa
    assert "Even at that cap" not in g["detail"]                         # 1.43 × at the cap: the plainer sentence is not said
    r = _c(robot, "flat_torque")
    assert "Left wheel on Left motor and Right wheel on Right motor, each: the flat is 3.0 mm wide" in r["detail"]
    assert r["status"] == "warn" and {b["part"] for b in r["numbers"]["bores"]} == {"wheel_l", "wheel_r"}
    n = r["numbers"]
    # by hand, not from the row: 15 mm of flat, less the cone at the bore's mouth. It is 0.5 mm × √3 long at the cylinder's
    # wall and reaches further in where it meets the bore's flat, which is nearer to the axis
    assert 15 - 0.5 * math.sqrt(3) - 0.2 < n["flat_length_mm"] < 15 - 0.5 * math.sqrt(3) + 1e-6
    whole = 12 * 2 * 590 / (n["flat_length_mm"] * 9)                       # 111.7 MPa if the flat were whole
    assert n["p_max_mpa"] == pytest.approx(121.8, abs=0.1) and n["p_max_mpa"] > whole
    assert "leave 85 % of that touching" in r["detail"]
    assert "motor_shaft_load" not in {c["id"] for c in gripper.checks + robot.checks}


def test_a_flat_that_is_strong_enough_passes(monkeypatch, gearbox):
    # the same bores in a material ten times as strong: 500 / 172.9 = 2.9 for the gear, 500 / 112.4 = 4.4 for the pinion
    monkeypatch.setitem(MATERIALS, "petg", MATERIALS["petg"] | {"tensile_mpa": 500})
    c = torque.flat_check(gearbox)
    assert c["status"] == "pass" and c["numbers"]["safety_factor"] == pytest.approx(500 / 172.85, rel=1e-3)
    assert c["parts"] == []


def _loose_wheels(which):
    """The robot base with the bore's flat of these wheels cut only 0.1 mm deep, in steel, so that strength alone would pass."""
    s = examples.robot_chassis()
    s["links"] = [x for x in s["links"] if not any(x["set"] == f"{w}.flat_depth" for w in which)]
    for w in ("wheel_l", "wheel_r"):
        _part(s, w)["material"] = "steel1018"
    for w in which:
        _part(s, w)["params"]["flat_depth"] = 0.1
    return assemble(s)


def test_a_flat_that_does_not_touch_the_shafts_flat_gets_no_strength_pass():
    """Codex's review of rc25: the two cylinders overlap, so a length was measured and the strength passed at 3.32,
    while the bore's flat lay 0.55 mm away from the shaft's, outside the shaft."""
    b = _loose_wheels(("wheel_l", "wheel_r"))
    assert _c(b, "coupling")["status"] == "fail"
    c = _c(b, "flat_torque")
    assert (c["status"], c["basis"]) == ("unknown", "not checked")
    assert "0.55 mm between them" in c["detail"] and "credited with no torque" in c["detail"]


def test_one_wheel_whose_flat_does_not_touch_is_named_beside_the_one_that_is_judged():
    c = _c(_loose_wheels(("wheel_l",)), "flat_torque")
    assert c["status"] == "warn" and [x["part"] for x in c["numbers"]["bores"]] == ["wheel_r"]
    assert c["numbers"]["safety_factor"] > torque.FLAT_SF                 # the judged one is strong enough: the warning is for the other
    assert "Not judged: the flat of Left wheel's bore does not sit on the flat of Left motor's shaft" in c["detail"]


def _opened(example, steel, part, **cut):
    """An example in steel, with a round opening of the shaft's size cut through `part`'s D-bore by a later joint."""
    s = getattr(examples, example)()
    for p in steel:
        _part(s, p)["material"] = "steel1018"
    s["joints"].append({"kind": "pass", "at": "motor.shaft", "through": [part], "clearance": 0, "title": "Round", **cut})
    return assemble(s)


@pytest.mark.parametrize("example, part, steel, claim", [
    ("gear_reduction", "pinion", ("pinion", "gear"), "drive"), ("gripper", "gear_a", ("gear_a",), "grip")])
def test_a_bore_whose_flat_a_later_cut_took_away_carries_nothing(example, part, steel, claim):
    """Codex's second review: the bore was fully round, its cylinder still overlapped the shaft's, and coupling, strength
    and the torque delivered all read "pass"."""
    b = _opened(example, steel, part)
    assert _patch(b, "motor", part)["length_mm"] == 0.0
    assert _c(b, "coupling")["status"] == "fail" and _c(b, claim)["status"] == "unknown"
    c = _c(b, "flat_torque")
    assert c["status"] != "pass" and part not in {x["part"] for x in c.get("numbers", {}).get("bores", [])}
    assert "no flat of Motor's shaft is measured on a flat of" in c["detail"]


def test_a_flat_a_later_cut_shortened_counts_for_what_is_left():
    b = _opened("gear_reduction", ("pinion", "gear"), "pinion", depth=12)
    assert _c(b, "coupling")["status"] == "warn" and _c(b, "drive")["status"] == "unknown"
    by = {x["part"]: x for x in _c(b, "flat_torque")["numbers"]["bores"]}
    assert by["pinion"]["length"] == pytest.approx(2.5, abs=0.01)          # 14.5 mm of bore less the seat's 12
    assert by["pinion"]["safety_factor"] == pytest.approx(370 * 2.5 * 9 / (12 * 2 * 590), rel=1e-3)      # 0.588


def test_a_flat_that_is_left_on_one_side_only_is_not_said_to_drive():
    """Codex's third review: a cut beside the axis took one half of the pinion's flat. The half that was left is 14 mm
    long, so the pinion passed, but turned the other way it runs 6° with nothing between it and the shaft's flat."""
    b = _opened("gear_reduction", ("pinion", "gear"), "pinion", dx=1.25)
    p = _patch(b, "motor", "pinion")
    assert p["length_mm"] == pytest.approx(14.0, abs=0.01) and p["s_mm3"] == 0.0 and fits.whole_length(p) == 0.0
    c = _c(b, "coupling")
    assert c["status"] == "unknown" and "on one side of its middle only" in c["detail"]
    assert _c(b, "drive")["status"] == "unknown"
    f = _c(b, "flat_torque")
    assert f["status"] != "pass" and "touches" in f["detail"] and "pinion" not in {x["part"] for x in f["numbers"]["bores"]}


def test_the_weaker_half_of_a_flat_is_measured_as_a_length_of_whole_flat(robot, gearbox):
    # a whole flat is its own length; a half that keeps x from 0 to w/4 does (1/2)² of it
    assert fits.whole_length(_patch(gearbox, "motor", "pinion")) == pytest.approx(14.0, abs=0.01)
    assert fits.whole_length({"s_mm3": 14.0 * 0.75 ** 2 / 2, "width_mm": 3.0}) == pytest.approx(14.0 / 4)
    on = {"length_mm": 14.0, "whole_mm": 14.0 / 4}
    word, how = fits.judge_flat("pinion", "motor", on, 5.0)
    assert word == "short" and "3.5 mm of a whole flat" in how
    # the stock wheel, with its set screw's hole through the flat, still has more than the 5 mm asked
    assert fits.whole_length(_patch(robot, "motor_l", "wheel_l")) == pytest.approx(12.6, abs=0.1)


def test_an_overlap_is_not_a_stop_for_the_output_gear():
    """Codex's third review: with the shaft's flat on the far side, gear and shaft share material before anything turns,
    and the search for the stop called that "meets the flat within 0.0°"."""
    s = examples.gear_reduction()
    for p in ("pinion", "gear"):
        _part(s, p)["material"] = "steel1018"
    _part(s, "shaft")["features"][0]["y"] = "=-shaft.diameter / 2"
    b = assemble(s)
    assert b.duty["gear_free_turn_deg"] == [0.0, 0.0]
    c = _c(b, "coupling")
    assert c["status"] == "unknown" and "share material as they are placed" in c["detail"] and "meets the flat" not in c["detail"]
    assert _c(b, "drive")["status"] == "unknown" and _c(b, "interference")["status"] == "fail"


def test_a_flat_at_the_limit_of_its_play_stays_accepted_when_the_parts_are_turned():
    """The same two solids turned together: at 45° the plane read 2.1500000000000004 mm from the axis, and all the contact was lost."""
    def rod(flat, deg):
        shape = cq.Workplane("XY").circle(2.5).extrude(10).cut(cq.Workplane("XY").box(10, 10, 30).translate((0, 5 + flat, 0))).val()
        shape = shape.rotate(cq.Vector(), cq.Vector(0, 0, 1), deg)
        return SimpleNamespace(transform=np.eye(4), world_of=lambda _: SimpleNamespace(shape=shape))

    axis = SimpleNamespace(matrix=lambda: np.eye(4))
    for deg in (0, 17, 45, 90, 133, 180):
        assert fits.flat_patch(rod(2.0, deg), axis, rod(2.15, deg), axis, 2.5)["length_mm"] == pytest.approx(10.0), deg
        assert fits.flat_patch(rod(2.0, deg), axis, rod(2.16, deg), axis, 2.5)["length_mm"] == 0.0, deg
    assert fits.flats_meet(2.1500000000000004 - 2.0) and not fits.flats_meet(0.151) and not fits.flats_meet(-0.001)


def test_a_rubber_bore_is_not_judged(monkeypatch, gearbox):
    monkeypatch.setitem(MATERIALS, "petg", MATERIALS["petg"] | {"e_mpa": MATERIALS["tpu"]["e_mpa"]})
    c = torque.flat_check(gearbox)
    assert c["status"] == "unknown" and "too soft" in c["detail"]


def test_motor_shaft_load_is_derived_and_not_compared(gearbox):
    c = _c(gearbox, "motor_shaft_load")
    assert (c["status"], c["basis"]) == ("unknown", "not checked")
    assert c["detail"].startswith("Not checked: no sourced radial rating.")
    ft = 590 / (1.5 * 18 / 2)                                            # 43.7 N at the pinion's pitch radius
    f = ft / math.cos(math.radians(20))                                  # with the radial part: 46.5 N
    assert c["numbers"]["force_n"] == pytest.approx(f, rel=1e-3)
    assert c["numbers"]["overhang_mm"] == pytest.approx(15.0, abs=0.01)   # the middle of the face in mesh, from the motor's face
    assert c["numbers"]["moment_nmm"] == pytest.approx(f * 15.0, rel=1e-3)
    assert f"{2 * f:.1f} N" in c["detail"]
    from forge.systems.library import LIBRARY
    assert not any("radial_load_n" in item.props for item in LIBRARY.values())      # none is on record: nothing to compare


# ------------------------------------------------------------------ tooth strength
def test_tooth_strength_carries_the_load_factor_and_names_its_strength(gearbox, gripper):
    c = _c(gearbox, "teeth")
    ft = 2 * 590 / (1.5 * 18 / 2)                                        # 87.4 N with the factor of 2
    sig_p = ft / (8 * 1.5 * gears.lewis_y(18))                           # 23.6 MPa (Y = 0.309)
    sig_g = ft / (8 * 1.5 * gears.lewis_y(45))
    assert gears.TOOTH_LOAD_FACTOR == 2.0 == shaft.st.LOAD_FACTOR
    assert c["numbers"]["safety_factor"] == pytest.approx(50 / sig_p, rel=1e-6)     # 2.12, was 4.24 without the factor
    assert c["status"] == "pass"
    assert f"{sig_p:.1f} MPa in pinion" in c["detail"] and f"{sig_g:.1f} MPa in gear" in c["detail"]
    assert "against its tensile strength" in c["detail"] and "At 2 × the motor's holding torque" in c["detail"]
    assert any("PETG: tensile strength 50 MPa" in a and UNSOURCED in a for a in c["assumptions"])
    g = _c(gripper, "teeth")
    assert g["status"] == "pass" and g["numbers"]["safety_factor"] == pytest.approx(
        50 / (2 * 590 / (1.5 * 31 / 2) / (10 * 1.5 * gears.lewis_y(31))), rel=1e-3)          # face 10 mm: 5.35, was 10.7


def test_a_tpu_pinion_does_not_pass_tooth_strength():
    s = examples.gear_reduction()
    _part(s, "pinion")["material"] = "tpu"
    b = assemble(s)
    c = _c(b, "teeth")
    assert c["status"] == "unknown" and c["basis"] == "not checked"       # by the formula alone it was "pass" at 3.0
    assert "TPU" in c["detail"] and "too soft for the Lewis formula" in c["detail"]
    f = _c(b, "flat_torque")
    assert f["status"] == "warn" and "too soft" in f["detail"]            # the gear's bore is still judged, the pinion's is not
    assert [x["part"] for x in f["numbers"]["bores"]] == ["gear"]


def test_strength_basis_says_yield_or_tensile_and_whether_it_is_sourced():
    assert strength_basis(MATERIALS["petg"]) == (50.0, "tensile", UNSOURCED)
    v, kind, src = strength_basis(MATERIALS["al6061"])
    assert (v, kind) == (240.0, "yield") and src == MATERIALS["al6061"]["yield_source"]
    for mid, m in MATERIALS.items():                                      # every strength shown is either sourced or says it is not
        v, kind, src = strength_basis(m)
        assert v and kind in ("yield", "tensile") and src, mid
        if not m.get("yield_source"):
            assert src == UNSOURCED, mid


# ------------------------------------------------------------------ one scale for a torque margin
@pytest.mark.parametrize("load, status", [(120.0, "warn"), (133.0, "fail"), (140.0, "fail")])
def test_a_gear_drive_margin_between_1_and_2_warns_like_the_other_systems(load, status):
    s = examples.gear_reduction()
    s["duty"]["load_torque_ncm"] = load                                   # the output gives 59 × 2.5 × 0.9 = 132.75 N·cm
    c = _c(assemble(s), "drive")
    assert c["status"] == status                                          # 1.11 × warns (it failed before); 0.95 × fails
    assert ("under that it may stall or lose steps" in c["detail"]) == (status == "warn")
    assert ("at the assumed mesh efficiency of 0.9" in c["detail"]) == (status == "fail")
    if load == 133.0:                                                     # 0.998 ×: never printed as "1.0 times" beside a fail
        assert "0.998 times the load" in c["detail"]


# ------------------------------------------------------------------ the shaft's flat
def test_shaft_stress_at_a_flat_carries_the_assumed_factor(gearbox, gripper):
    c = _c(gearbox, "shaft_stress")
    n = c["numbers"]
    assert shaft.KT_FLAT == 2.0 and n["stress_concentration"] == 2.0
    nominal = math.sqrt(n["sigma_b_mpa"] ** 2 + 3 * (n["tau_mpa"] + n["tau_transverse_mpa"]) ** 2)      # 367.3 MPa
    assert n["von_mises_mpa"] == pytest.approx(2.0 * nominal, rel=1e-9)
    assert n["safety_factor"] == pytest.approx(1700 / (2.0 * nominal), rel=1e-9)                        # 2.31, was 4.63
    assert c["status"] == "pass" and "stress-concentration factor of 2 assumed at a flat" in c["detail"]
    assert any("an assumed factor" in a for a in c["assumptions"])
    g = _c(gripper, "shaft_stress")["numbers"]                            # a plain round pin: no factor, as before
    assert g["stress_concentration"] == 1.0 and g["safety_factor"] == pytest.approx(7.62, abs=0.01)


# ------------------------------------------------------------------ threads
def test_the_fasteners_row_says_when_a_tapped_hole_has_the_steel_minimum(gearbox):
    c = _c(gearbox, "fasteners")
    assert c["status"] == "pass"
    assert "the least is 1.00 × d: the 1 × d asked is the figure for a steel thread" in c["detail"]
