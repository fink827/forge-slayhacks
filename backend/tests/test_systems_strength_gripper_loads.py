"""The gripper's load case (2026-12-11). Hand-worked values against the code's, as the gearbox's are in
test_systems_strength.py. The gripper: motor holding torque T = 59 N·cm (datasheet), two equal gears of
pitch radius r = half their centre distance, 20° teeth, fingers of equal reach.

The strength loads are those of the motor at standstill (nothing turns, so the mesh dissipates nothing: each gear's torque
balance has efficiency 1, which gives the larger finger loads than the build's Grip force, which keeps its η = 0.9):
With both fingers pressing F at the same arm A:      T = F A + F_t r,   F_t r = F A   =>   F_t = T / (2 r)
With one finger blocked and the other free:           F_t = T / r  (the whole torque through the mesh), F_b A_b = F_t r
"""
import io
import math
import zipfile

import numpy as np
import pytest

from forge.systems import examples, package, strength
from forge.systems.build import assemble

T, ETA = 590.0, 0.9
MADE = ["back", "front", "gear_a", "gear_b", "shaft", "finger_a", "finger_b", "spacer_1", "spacer_2", "spacer_3", "spacer_4"]


@pytest.fixture(scope="module")
def gripper():
    return assemble(examples.gripper())


@pytest.fixture(scope="module")
def ms(gripper):
    return strength.gripper_statics(gripper)


def _pitch_radius(g):
    a, b = (np.array(g.parts[i].interfaces["bore"].matrix()[:3, 3]) + g.parts[i].transform[:3, 3] for i in ("gear_a", "gear_b"))
    return float(np.linalg.norm(b - a)) / 2


def test_the_torque_and_pitch_radius_are_the_motors_and_the_gears(gripper, ms):
    assert ms["torque_nmm"] == pytest.approx(T) and ms["efficiency"] == pytest.approx(ETA)
    assert ms["pitch_radius_mm"] == pytest.approx(_pitch_radius(gripper), rel=1e-6)


def _state(ms, kind, s):
    return next(x for x in ms["states"] if x["kind"] == kind and x["s"] == s)


@pytest.mark.parametrize("s", [1, -1])
def test_gripping_the_tooth_force_is_the_torque_over_twice_r_at_standstill(ms, s):
    st = _state(ms, "grip", s)
    r = ms["pitch_radius_mm"]
    assert st["f_t"] == pytest.approx(T / (2 * r), rel=2e-3)              # arms equal to within the faces' lean
    assert st["f_r"] == pytest.approx(st["f_t"] * math.tan(math.radians(20)), rel=1e-9)
    # each finger presses with the grip force of that way of pulling: the same torque balance the build's Grip force has
    for f, n in zip(st["finger_force"].values(), st["grip_n"]):
        assert abs(float(np.dot(f, ms["across"]))) == pytest.approx(n, rel=1e-9)


def test_the_builds_grip_force_keeps_its_efficiency_and_the_strength_load_is_the_larger_standstill_one(gripper, ms):
    grips = [st for st in ms["states"] if st["kind"] == "grip"]
    got = min(st["build_grip_n"] for st in grips)
    assert got == pytest.approx(ms["grip_force_n"], rel=1e-9) == pytest.approx(gripper.duty["grip"]["force_n"], rel=1e-9)
    # by hand: F = T / (A (1 + 1/η)) with the arm A the build measured (the contact is out at the fingertips)
    a = next(st["arms_mm"][0] for st in grips if st["build_grip_n"] == got)
    assert got == pytest.approx(T / (a * (1 + 1 / ETA)), rel=1e-9)
    for st in grips:                                       # standstill, η = 1: F = T / (2 A), above the build's value
        assert st["grip_n"][0] == pytest.approx(T / (2 * st["arms_mm"][0]), rel=1e-9) and st["grip_n"][0] > st["build_grip_n"]


def test_each_gears_torque_balance_closes_at_standstill_with_no_loss_couple(ms):
    """Item 3 of the review: the driven gear's free body. Torque in = torque out for both gears, so no couple is missing."""
    r = ms["pitch_radius_mm"]
    for st in ms["states"]:
        a_arm, b_arm = st["arms_mm"]
        fa, fb = (abs(float(st["finger_force"][i] @ ms["across"])) for i in ("finger_a", "finger_b"))
        if st["kind"] == "grip":
            assert T == pytest.approx(fa * a_arm + st["f_t"] * r, rel=1e-9)         # driving gear
            assert st["f_t"] * r == pytest.approx(fb * b_arm, rel=1e-9)             # driven gear: nothing left over
        elif st["kind"] == "blocked_b":
            assert T == pytest.approx(st["f_t"] * r, rel=1e-9) and st["f_t"] * r == pytest.approx(fb * b_arm, rel=1e-9)
        else:
            assert fa * a_arm == pytest.approx(T, rel=1e-9)


def test_one_finger_blocked_puts_the_whole_torque_through_the_mesh(ms):
    st = _state(ms, "blocked_b", 1)
    r = ms["pitch_radius_mm"]
    assert st["f_t"] == pytest.approx(T / r, rel=1e-9)
    # finger B then presses with F_t r / A_b = T / A_b (r_1 = r_2): more than when both press
    assert abs(float(np.dot(st["finger_force"]["finger_b"], ms["across"]))) > ms["grip_force_n"]


def test_the_shaft_loads_balance_with_the_bearing_reactions(gripper, ms):
    for st in ms["states"]:
        if st["kind"] == "blocked_a":
            continue
        total = st["on_gear_b"] + st["finger_force"]["finger_b"]
        got = sum(b["force_n"] for b in st["bearings"])
        assert got == pytest.approx(total, abs=1e-9)
    # lever rule by hand: the front bearing at 30.5 mm, the back at 3.5, along the shaft
    st = _state(ms, "grip", 1)
    f_front = next(b for b in st["bearings"] if b["id"] == "bearing_front")
    sg, sf = st["s_gear_mm"], st["s_finger_mm"]
    want = st["on_gear_b"] * (sg - 3.5) / 27.0 + st["finger_force"]["finger_b"] * (sf - 3.5) / 27.0
    assert f_front["force_n"] == pytest.approx(want, rel=1e-9)


def test_front_plate_and_both_fingers_have_a_real_result_the_rest_say_why_not(gripper):
    out = {p: strength.check(gripper, p) for p in MADE}
    for p in ("front", "finger_a", "finger_b"):
        c = out[p]
        assert c["status"] in ("pass", "warn", "fail") and c["basis"] == "calculated", (p, c["detail"])
        r = c["results"]
        assert r["safety_factor_p99"] > 0 and r["equilibrium_error"] < strength.EQUILIBRIUM_TOL
        assert "which way is down" not in c["detail"]
    for p in ("back", "gear_a", "gear_b", "shaft", "spacer_1", "spacer_2", "spacer_3", "spacer_4"):
        assert out[p]["status"] == "unknown" and "results" not in out[p], p
        assert "which way is down" not in out[p]["detail"], p
    assert "everything else is placed from" in out["back"]["detail"]
    assert "statically indeterminate" in out["spacer_1"]["detail"]


def test_the_finger_load_equals_the_grip_force_and_friction_it_was_derived_from(gripper, ms):
    c = strength.check(gripper, "finger_b")
    # the two patches of a case together are the contact's force exactly (the contact's own force, load factor 2)
    mags = [float(np.linalg.norm(np.sum([p["force_n"] for p in case["loads"]], axis=0))) for case in c["loads"]]
    want = 2.0 * max(float(np.linalg.norm(st["finger_force"]["finger_b"])) for st in ms["states"] if st["kind"] != "blocked_a")
    assert max(mags) == pytest.approx(want, rel=1e-9)
    normal = T / ms["states"][1]["arms_mm"][1]
    assert normal == pytest.approx(max(st["grip_n"][1] for st in ms["states"] if st["s"] == 1), rel=1e-9)


@pytest.mark.parametrize("pid", ["finger_a", "finger_b"])
def test_the_finger_stress_at_its_root_is_the_cantilever_stress_by_hand(gripper, pid):
    """The push acts on the 6 × 6 mm patch at the pad's outer end (the Grip force check's contact), so the finger is a
    cantilever: section 12 × 6 mm (t = 6 along the axis, w = 12 across), loaded across its width at the patch, last
    unsupported at the outer screw hole. Nominal bending stress at that section, σ = 6 M / (t w²) + F_axial / (t w), with
    M = F_across × (distance along the finger from that hole to the contact: the two patches carry the contact's force and
    its moment exactly).
    The beam is the stress at one section; the FEA's 99th percentile by volume sits a little under it (the stress falls
    linearly toward the load, so little volume is at the root value), so it must lie between 0.7 and 1.0 times the beam
    stress: 0.7 is the allowance for that falling-off and for the two holes the beam leaves out. The single highest
    point carries the holes' concentration and lies above the beam stress, but under 2 times it."""
    from forge import fea

    c = strength.check(gripper, pid)
    assert c["status"] == "pass" and c["results"]["patch"]["length_mm"] == pytest.approx(6.0) and c["results"]["patch"]["width_mm"] == pytest.approx(6.0)
    f = max((np.sum([p["force_n"] for p in case["loads"]], axis=0) for case in c["loads"]), key=np.linalg.norm)   # the contact's force
    arm_to = c["results"]["patch"]["contact_mm"][1]
    holes = [float(h["center"][1]) for h in fea._faces_info(gripper.parts[pid].world[0].shape) if h["type"] == "CYLINDER" and h.get("hole")]
    arm = arm_to - max(holes)
    t, w = 6.0, 12.0
    beam = 6 * abs(f[0]) * arm / (t * w ** 2) + abs(f[1]) / (t * w)
    r = c["results"]
    assert 0.7 * beam <= r["p99_von_mises_mpa"] <= 1.0 * beam, (r["p99_von_mises_mpa"], beam)
    assert beam < r["max_von_mises_mpa"] < 2 * beam, (r["max_von_mises_mpa"], beam)


SOLVED = {"front", "finger_a", "finger_b"}


def test_a_direction_changes_nothing_and_no_part_asks_for_one(gripper):
    """Kept from the first commit's test ([revision omitted]): the gripper's loads need no 'up'; giving one changes no verdict, no
    result and no reason, and no reason blames a missing direction."""
    for pid in MADE:
        plain = strength.check(gripper, pid, quality="coarse")
        given = strength.check(gripper, pid, quality="coarse", up="back.top")
        assert plain["status"] == given["status"], pid
        assert "which way is down" not in plain["detail"] and "which way is down" not in given["detail"], pid
        assert plain["detail"] == given["detail"], pid
        if pid in SOLVED:
            assert plain["status"] in ("pass", "warn", "fail")
            assert plain["results"]["safety_factor_p99"] == given["results"]["safety_factor_p99"], pid
        else:
            assert plain["status"] == "unknown" and "results" not in plain and "results" not in given, pid
            assert plain["detail"].startswith("Not checked: ") and len(plain["detail"]) > 60, pid


def test_hand_checked_loads_of_the_stock_gripper(ms):
    """Codex's hand check of the stock case (59 N·cm, two 31-tooth module-1.5 gears, μ 0.3, η 0.9, a 40 mm object at the
    tips, square contact at (3.25, 75) mm), N: tooth force; per finger across / along; bearings (across, along)."""
    u, v = ms["across"], ms["along"]
    want = {  # (kind, s): f_t, f_r, finger A (across, along), finger B (across, along), back bearing, front bearing
        # Codex's table was worked with the build's η = 0.9; the strength loads are the motor at standstill, η = 1
        # (T = F A + F_t r with F_t r = F A: F = T / 2A, F_t = F A / r; one finger blocked: F_t = T / r, F_b = T / A_b).
        ("grip", 1): (12.688, 4.618, (3.883, 1.165), (3.883, 1.165), (4.045, -7.387), (4.456, -4.136)),
        ("blocked_b", 1): (25.376, 9.236, (0, 0), (7.766, 2.330), (8.089, -14.774), (8.913, -8.272)),
        ("blocked_a", 1): (0, 0, (7.766, 2.330), (0, 0), (0, 0), (0, 0)),
        ("grip", -1): (12.688, 4.618, (3.985, -1.196), (3.985, -1.196), (4.077, -8.130), (4.526, -5.753)),
        ("blocked_b", -1): (25.376, 9.236, (0, 0), (7.970, -2.391), (8.154, -16.261), (9.053, -11.507)),
        ("blocked_a", -1): (0, 0, (7.970, -2.391), (0, 0), (0, 0), (0, 0)),
    }
    for (kind, s), (ft, fr, fa, fb, back, front) in want.items():
        st = _state(ms, kind, s)
        assert st["f_t"] == pytest.approx(ft, abs=2e-3) and st["f_r"] == pytest.approx(fr, abs=2e-3), (kind, s)
        for fid, (ac, al) in (("finger_a", fa), ("finger_b", fb)):
            f = st["finger_force"][fid]
            assert abs(float(f @ u)) == pytest.approx(ac, abs=2e-3) and float(f @ v) == pytest.approx(al, abs=2e-3), (kind, s, fid)
        for bid, (ac, al) in (("bearing_back", back), ("bearing_front", front)):
            f = next(b for b in st["bearings"] if b["id"] == bid)["force_n"]
            assert (float(f @ u), float(f @ v)) == pytest.approx((ac, al), abs=2e-3), (kind, s, bid)


def test_the_package_with_strength_checks_the_gripper_inside_its_time_limit(gripper):
    data, report, _ = package.build_package(gripper, {"parts": "all"})
    got = report["strength"]["parts"]
    assert set(got) == set(MADE)                                      # no part is dropped from the report
    assert {p for p, v in got.items() if v != "unknown"} == SOLVED
    assert {got[p] for p in SOLVED} <= {"pass", "warn", "fail"}
    assert report["strength"]["seconds"] < package.STRENGTH_BUDGET_S
    md = zipfile.ZipFile(io.BytesIO(data)).read("VALIDATION.md").decode()
    for p in SOLVED:
        assert f"### Strength of {gripper.parts[p].label}" in md
    for p in set(MADE) - SOLVED:                                      # each unknown part is listed with its own reason, in full
        assert f"({p}): " in md, p
        reason = strength.check(gripper, p)["detail"]
        assert reason.removeprefix("Not checked: ").split(". ")[0] in md, (p, reason)
    assert strength.NO_UP not in md and "no up direction" not in md
