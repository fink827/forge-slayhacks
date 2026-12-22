"""The third system, a two-finger gripper, through the same code as the robot base and the gearbox:
no branch in build.py knows what a gripper is. Closed-form values are worked out here by hand.

The example: two 31-tooth, module-1.5 gears 46.5 mm apart; each finger is 80 × 12 × 6 mm, its
inner face 2 mm short of the midline (21.25 mm from its gear's axis; the last 20 mm cut back 1 in 4), 8 mm of it behind the axis,
so its tip is 72 mm and the contact line (10 mm back) 62 mm from the axis.
"""
import copy
import inspect
import io
import math
import zipfile

import numpy as np
import pytest

from forge.systems import build, examples, gears, gripper, package
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change
from forge.systems.spec import SystemSpec

ALL = ("mates", "interference", "fasteners", "mesh", "coupling", "travel", "jaw", "grip", "teeth", "retention",
       "shaft_stress", "bearing_load")


def _check(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def _status(built):
    return {c["id"]: c["status"] for c in built.checks}


PAD = 21.25 - 10.5 / 4    # mm from the axis to the far edge of the contact strip on the example's sloped pad


def _open_gap(axes_apart, inner, lever, deg):
    """Gap between two mirrored 1 mm strips after each finger turns `deg` away from the other: the
    nearest point of a strip is its inner corner at the low edge of the strip, (inner, lever − 0.5)
    from the axis; turned, it is inner cos θ − (lever − 0.5) sin θ toward the midline."""
    t = math.radians(deg)
    return axes_apart - 2 * (inner * math.cos(t) - (lever - 0.5) * math.sin(t))


@pytest.fixture(scope="module")
def built():
    return assemble(examples.gripper())


def test_it_builds_and_every_check_passes(built):
    # eng-fix 2026-12-14: a 13th row, what the drive gear's printed flat carries at twice the holding torque, warns
    assert _status(built) == {cid: "pass" for cid in ALL} | {"flat_torque": "warn"}
    assert built.failing == []
    assert len(built.components) == 31                      # 14 parts (the motor is two solids) and 16 screws


def test_build_py_has_no_gripper_case():
    assert "grip" not in inspect.getsource(build).lower()


def test_every_check_says_what_it_rests_on(built):
    basis = {c["id"]: c["basis"] for c in built.checks}
    assert basis == {"mates": "measured", "interference": "measured", "fasteners": "measured", "mesh": "measured",
                     "coupling": "calculated", "travel": "measured", "jaw": "measured", "grip": "calculated",
                     "teeth": "calculated", "retention": "measured",
                     "shaft_stress": "calculated", "bearing_load": "calculated", "flat_torque": "calculated"}
    assert {c["id"] for c in built.checks if c.get("gate", True)} == {"mates", "interference", "fasteners", "mesh", "travel"}
    for cid in ("grip", "teeth"):
        assert _check(built, cid)["formula"] and _check(built, cid)["assumptions"]
    assert any("friction coefficient 0.3" in a for a in _check(built, "grip")["assumptions"])
    assert "Not checked:" in _check(built, "travel")["detail"]        # what the travel check leaves out is said in it


def test_the_mesh_and_the_lever_arms_are_measured_on_the_placed_parts(built):
    d = built.duty
    assert d["ratio"] == 1.0 and d["centre_distance_mm"] == pytest.approx(1.5 * (31 + 31) / 2, abs=1e-6)    # 46.5
    assert d["face_in_mesh_mm"] == pytest.approx(10.0)
    assert d["lever_mm"] == pytest.approx([80 - 8 - 10, 80 - 8 - 10], abs=1e-6)                             # 62


def test_jaw_opening_by_hand(built):
    jaw = built.duty["jaw"]
    # the tips are 21.25 mm from the axes, 4 mm apart; the pads slope 1 in 4 from there, so the strip 9.5 to 10.5 mm back
    # is 18.875 mm from the axis at its near edge and PAD = 18.625 at its far one
    assert jaw["closed_mm"] == pytest.approx(46.5 - 2 * 18.875, abs=1e-5)                # 8.75 mm, as built
    want = 46.5 - 2 * (18.625 * math.cos(math.radians(30)) - 61.5 * 0.5)                # 75.741
    assert want == pytest.approx(75.741, abs=1e-3)
    assert jaw["open_mm"] == pytest.approx(want, abs=1e-4)
    assert jaw["open_mm"] == pytest.approx(_open_gap(46.5, PAD, 62, 30), abs=1e-4)


def _turn_for(width, inner, lever):
    """The turn (degrees) at which two mirrored strips are `width` apart, by bisection on _open_gap."""
    lo, hi = 0.0, 30.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _open_gap(46.5, inner, lever, mid) < width else (lo, mid)
    return lo


def _hold(inner, lever, turn, tilt, mu=0.3):
    """Statics of one mirrored pair, written out: each finger presses with F across the object, and the
    friction cone lets it hold V = F tan(φ − tilt) against a pull toward the tips, F tan(φ + tilt) against
    one the other way. The contact point, (inner, lever) from the axis when closed, is at (x, y) once
    turned; about the axis F y ± V x is what the gears must give, and finger B's share comes through
    the mesh (0.9). Returns (F, the weight the two sides hold) for the weaker way."""
    t, ways = math.radians(turn), []
    x, y = inner * math.cos(t) - lever * math.sin(t), lever * math.cos(t) + inner * math.sin(t)
    for s in (1, -1):
        v = math.tan(math.atan(mu) - s * math.radians(tilt))
        F = 590 / ((y + s * x * v) * (1 + 1 / 0.9))
        ways.append((2 * F * v, F))
    W, F = min(ways)
    return F, W


def straight():
    """The gripper with plain box fingers, as it was before its pads were cut at an angle."""
    s = examples.gripper()
    for p in s["parts"]:
        if p["id"].startswith("finger"):
            p.pop("features", None)
    return s


def test_straight_fingers_squeeze_a_40_mm_object_out():
    b = assemble(straight())
    turn = _turn_for(40, 21.25, 62)
    assert turn == pytest.approx(16.199, abs=2e-3)                    # and friction lets go at atan 0.3 = 16.699°
    H, W = _hold(21.25, 61.5, turn, turn)                             # they open toward the tips: touched at the strip's back edge
    assert W == pytest.approx(0.08, abs=0.01)                         # N, of the 0.98 N that 100 g weigh
    g, c = b.duty["grip"], _check(b, "grip")
    assert g["face_tilt_deg"] == pytest.approx([turn, turn], abs=1e-3) and g["force_n"] == pytest.approx(H, rel=1e-4)
    assert g["margin"] == pytest.approx(W / (0.1 * 9.80665), rel=2e-3)
    assert c["status"] == "fail" and "16.2°" in c["detail"] and _check(b, "jaw")["status"] == "pass"


def test_a_tilt_past_the_friction_angle_fails_whatever_the_motor():
    s = straight()
    s["duty"] |= {"object_width": 45, "payload_kg": 0.001}            # turned 18.4°
    b = assemble(s)
    assert _check(b, "grip")["status"] == "fail" and "squeezed out" in _check(b, "grip")["detail"]
    assert b.duty["grip"]["margin"] == 0


def test_a_rounded_finger_is_not_judged():
    s = straight()
    for p in s["parts"]:
        if p["id"].startswith("finger"):      # a Ø3 post in each side face at the contact line: it stands 1.5 mm into the gap
            p["features"] = [{"op": "sweep", "profile": "circle", "diameter": 3, "mode": "add",
                              "path": [[30, 6, 0], [30, 6, 6]]}, {"op": "sweep", "profile": "circle", "diameter": 3, "mode": "add",
                              "path": [[30, -6, 0], [30, -6, 6]]}]
    c = _check(assemble(s), "grip")
    assert c["status"] == "unknown" and "not flat" in c["detail"]


def test_grip_force_by_hand(built):
    # The pads rise 1 in 4 toward the tips: atan(1/4) = 14.04°. The tips, (21.25, 72) from the axes, are 40 mm apart
    # at 21.25 cos β − 72 sin β = 23.25 − 20 = 3.25: R cos(β + atan(72 / 21.25)) = 3.25, R = √(21.25² + 72²)
    g = built.duty["grip"]
    turn, lean = g["turn_deg"], math.degrees(math.atan(0.25))
    beta = math.degrees(math.acos(3.25 / math.hypot(21.25, 72)) - math.atan2(72, 21.25))
    assert beta == pytest.approx(13.9621, abs=1e-4) and turn == pytest.approx(beta, abs=1e-5)
    assert g["face_tilt_deg"] == pytest.approx([beta - lean] * 2, abs=1e-3)          # −0.07°: the tips touch first
    assert g["from_tip_mm"] == pytest.approx([0, 0], abs=1e-6)
    # a tip's edge on the object's flat side pushes square to that side, a little worse here than along the pad's normal
    H, W = _hold(21.25, 72, beta, 0)
    assert W < _hold(21.25, 72, beta, beta - lean)[1] < _hold(18.75, 62, 13.951, 13.951 - lean)[1]
    assert g["force_n"] == pytest.approx(H, rel=1e-6) and g["margin"] == pytest.approx(W / (0.1 * 9.80665), rel=1e-6)
    # y = 72 cos β + 21.25 sin β = 75.0 and x = 3.25: 590 / ((75.0 + 3.25 × 0.3) × 2.111) = 3.68 N; 2 × 0.3 of that is 2.21 N
    assert H == pytest.approx(3.68, abs=0.005) and g["margin"] == pytest.approx(2.25, abs=0.005)
    assert g["needed_n"] == pytest.approx(H / g["margin"])
    assert "2.25 times" in _check(built, "grip")["detail"] and "at their tips" in _check(built, "grip")["detail"]
    # unequal gears, no loss: 600 N·mm, levers 50 and 50, 20 teeth driving 40: 600 / (50 + 50 × 20 / 40) = 8 N
    assert gripper.grip_force(600, 50, 50, 20, 40, 1.0) == pytest.approx(8.0)


def test_a_load_the_tips_cannot_hold_twice_over_warns():
    s = examples.gripper()
    s["duty"]["payload_kg"] = 0.12                                     # 2.25 × 100 / 120 = 1.88; at the contact line it was 2.18
    b = assemble(s)
    assert _check(b, "grip")["status"] == "warn" and b.duty["grip"]["margin"] == pytest.approx(1.8755, abs=1e-3)


def test_a_lip_at_the_tips_is_not_judged():
    s = straight()
    for p in s["parts"]:
        if p["id"].startswith("finger"):                               # Ø3 posts in both side faces 3 mm from the tip, clear of the strip
            p["features"] = [{"op": "sweep", "profile": "circle", "diameter": 3, "mode": "add", "path": [[37, y, 0], [37, y, 6]]} for y in (6, -6)]
    c = _check(assemble(s), "grip")
    assert c["status"] == "unknown" and "stands out" in c["detail"]


def test_the_weaker_pull_counts_when_one_jaw_helps_the_motor():
    # away from the tips, φ = atan 0.3 = 16.699°: the sides hold tan 26.699° = 0.5029 and tan 0.699° = 0.0122 of F. Arms:
    # 5 − 10 × 0.5029 = −0.029 (the pull closes finger A a little) and 5; 590 / (−0.029 + 5 × 180 / (18 × 0.9)) = 10.625 N
    F, K = gripper.hold(590, [(10, 5, 10), (0, 5, -16)], 180, 18, 0.9, 0.3)
    assert F == pytest.approx(10.6255, abs=1e-3) and F * K == pytest.approx(5.4736, abs=1e-3)      # not 7.26


def test_a_mesh_driven_backward_or_locking_itself_is_not_judged():
    # finger B's arm away from the tips is 5 − 20 × 0.3 < 0: the object would drive the mesh backward
    assert math.isnan(gripper.hold(590, [(0, 50, 0), (20, 5, 0)], 20, 20, 0.9, 0.3)[0])
    # finger A's is 5 − 60 × 0.3 = −13, more than B's 5 / 0.9 gives back: it would lock itself
    assert math.isnan(gripper.hold(590, [(60, 5, 0), (0, 5, 0)], 20, 20, 0.9, 0.3)[0])
    # squeezed out one way is a fail, whatever the other way does
    assert gripper.hold(590, [(60, 5, -20), (0, 5, 0)], 20, 20, 0.9, 0.3) == (0, 0)


def test_teeth_the_travel_never_reaches_may_be_cut():
    from test_systems_gearbox import cut_gear
    # gear A turns 30°. A Ø16 hole 23 mm from its axis: on the far side its teeth never meet gear B's; on the near side they do
    far, near = (assemble(cut_gear(examples.gripper(), "gear_b", 16, dx)) for dx in (23, -23))
    assert _check(far, "mesh")["status"] == "pass" and _check(far, "grip")["status"] == "pass"
    assert _check(near, "mesh")["status"] == "fail" and _check(near, "grip")["status"] == "unknown"


def test_tooth_stress_by_hand(built):
    # the whole 590 N·mm through the mesh at pitch radius 23.25 mm: 25.38 N on 10 mm of face, module 1.5,
    # Y(31) between Y(30) = 0.359 and Y(34) = 0.371
    y = 0.359 + (0.371 - 0.359) / 4
    sigma = (590 / 23.25) / (10 * 1.5 * y)
    assert gears.tooth_stress(590, 1.5, 31, 10.0) == pytest.approx(sigma)
    # eng-fix 2026-12-14: judged at twice the holding torque, so 10.7 / 2
    assert built.duty["tooth_safety_factor"] == pytest.approx(50 / (2 * sigma), rel=1e-6)     # PETG 50 MPa: 5.35


def test_a_turn_about_an_axis():
    # a quarter turn about the z line through (1, 0, 0) takes (2, 0, 0) to (1, 1, 0)
    m = gripper.turn(np.array([1.0, 0, 0]), np.array([0, 0, 1.0]), 90)
    assert m @ np.array([2.0, 0, 0, 1]) == pytest.approx([1, 1, 0, 1], abs=1e-12)


def test_the_way_open_is_measured_in_steps(built):
    t = built.duty["travel"]
    assert t["angles_deg"] == pytest.approx([10, 20, 30]) and t["clashes"] == []
    assert "10°, 20°, 30°" in _check(built, "travel")["detail"]


def test_the_finger_screws_sit_where_the_fingers_are(built):
    rows = [j for j in built.joints if j["kind"] == "bolt" and (j.get("into") or "").startswith("gear_")]
    assert len(rows) == 4
    for r in rows:
        assert r["clamp_mm"] == pytest.approx(6.0) and r["stack"][0]["part"].startswith("finger_")
        assert r["thread_material_mm"] == pytest.approx(10.0) and r["meets_minimum"]      # the gear's face width
    # finger A's centre line is 23.25 − 15.25 = 8 mm left of the midline; its first screw is 5 mm from the
    # finger's back end, which is 8 mm behind the axis; the head sits on the finger: 5 + 4 + 10 + 6 = 25 mm up
    first = next(r for r in rows if r["title"] == "Finger A, screw 1")
    assert built.parts[first["screw_id"]].transform[:3, 3] == pytest.approx([-8.0, -3.0, 25.0], abs=1e-9)


def test_a_tooth_count_travels_through_the_links_and_the_fingers_stay_put(built):
    spec = built.resolved.canonical()
    ch = apply_change(spec, [{"part": "gear_a", "param": "teeth", "value": 30}], check_for_change)   # even: half-pitch turn
    assert ch.ok, ch.errors
    got = {c["ref"]: (c["before"], c["after"]) for c in ch.changed}
    assert got == {"gear_a.teeth": (31, 30), "gear_b.teeth": (31, 30), "back.length": (126.0, 123.0),
                   "front.length": (126.0, 123.0)}
    assert _status(ch.result) == {cid: "pass" for cid in ALL} | {"flat_torque": "warn"}
    d = ch.result.duty
    assert d["centre_distance_mm"] == pytest.approx(45.0, abs=1e-6)
    assert d["jaw"]["closed_mm"] == pytest.approx(8.75, abs=1e-5)      # the driven gear turned 6°; its finger did not
    assert d["jaw"]["open_mm"] == pytest.approx(_open_gap(45.0, PAD - 0.75, 62, 30), abs=1e-4)


def test_a_thicker_finger_moves_the_front_plate(built):
    ch = apply_change(built.resolved.canonical(), [{"part": "finger_a", "param": "height", "value": 8}], check_for_change)
    assert ch.ok, ch.errors
    got = {c["ref"]: c["after"] for c in ch.changed}
    assert got == {"finger_a.height": 8.0, "finger_b.height": 8.0, "shaft.height": 36.0,
                   # the hubs grow with the space: 26 − 4 − 10 − 0.5 to the front plate, 26 − 4 − 10 − 1 − 0.2 to the bearing
                   "gear_a.hub_length": 11.5, "gear_b.hub_length": pytest.approx(10.8),
                   **{f"spacer_{i}.height": 26.0 for i in (1, 2, 3, 4)}}
    assert _check(ch.result, "interference")["status"] == "pass" and _check(ch.result, "travel")["status"] == "pass"


def test_a_finger_widened_over_its_own_shaft_is_refused(built):
    spec = built.resolved.canonical()
    ch = apply_change(spec, [{"part": "finger_a", "param": "width", "value": 40}], check_for_change)
    assert not ch.ok and ch.spec == SystemSpec.model_validate(spec).model_dump()
    # the gear's hub, round the shaft, is the larger overlap and the one named first; the shaft is hit too
    assert any("overlap" in e and "gear_a and finger_a" in e for e in ch.errors)
    assert {"motor/Shaft", "finger_a"} in [{c["a"], c["b"]} for c in ch.result.interference["clashes"]]


def test_opening_too_far_is_refused_because_a_finger_meets_a_spacer(built):
    # finger A's outer face is 9.25 mm from its axis and spacer 2 (Ø9) is at (−32.75, 38) from it. They
    # touch when 9.25 + 32.75 cos θ − 38 sin θ = 4.5, θ = 46.2°: clear at 40°, blocked at 50°.
    t = math.radians(46.2)
    assert 9.25 + 32.75 * math.cos(t) - 38 * math.sin(t) == pytest.approx(4.5, abs=0.05)
    spec = built.resolved.canonical()
    ch = apply_change(spec, [{"part": "duty", "param": "open_deg", "value": 60}], check_for_change)
    assert not ch.ok and ch.spec["duty"]["open_deg"] == 30.0
    assert "Way open" in ch.errors[0] and "at 50° " in ch.errors[0] and "spacer_2 and finger_a" in ch.errors[0]
    assert [c["deg"] for c in ch.result.duty["travel"]["clashes"]][0] == pytest.approx(50.0)
    ok = apply_change(spec, [{"part": "duty", "param": "open_deg", "value": 40}], check_for_change)
    assert ok.ok and ok.result.duty["jaw"]["open_mm"] == pytest.approx(_open_gap(46.5, PAD, 62, 40), abs=1e-4)


def test_fingers_whose_back_ends_meet_on_the_way_are_caught(built):
    # 12 mm behind the axis instead of 8: the back inner corner is √(21.25² + 12²) = 24.4 mm from the axis,
    # more than half the 46.5 mm between the axes, so the two corners cross the midline as they turn
    assert math.hypot(21.25, 12) > 46.5 / 2 > math.hypot(21.25, 8)
    spec = built.resolved.canonical()
    for m in spec["mates"]:
        if m["a"].startswith("finger_"):
            m["dx"] = m["dx"].replace("8 -", "12 -")
    b = assemble(spec)
    assert _check(b, "interference")["status"] == "pass"            # closed, nothing touches
    travel = _check(b, "travel")
    assert travel["status"] == "fail" and travel in b.failing and "finger_a and finger_b overlap" in travel["detail"]
    assert _check(b, "jaw")["status"] == "fail" and "blocked" in _check(b, "jaw")["detail"]


def test_a_screw_that_pins_a_finger_to_a_plate_is_caught(built):
    spec = built.resolved.canonical()
    spec["joints"].append({"kind": "bolt", "at": "finger_a.top", "size": "M3", "through": ["front"], "into": "finger_a",
                           "title": "Stray screw"})
    b = assemble(spec)
    travel = _check(b, "travel")
    assert travel["status"] == "fail" and "Stray screw fastens finger_a to front: it cannot turn" in travel["detail"]


def test_a_finger_with_no_screws_is_not_given_a_grip_force(built):
    spec = built.resolved.canonical()
    spec["joints"] = [j for j in spec["joints"] if j.get("into") != "gear_b"]
    b = assemble(spec)
    assert _check(b, "coupling")["status"] == "fail" and "nothing fastens finger_b" in _check(b, "coupling")["detail"]
    assert _check(b, "grip")["status"] == "unknown" and "grip" not in b.duty


def test_a_payload_past_the_motor_fails_the_grip_check_but_is_accepted(built):
    ch = apply_change(built.resolved.canonical(), [{"part": "duty", "param": "payload_kg", "value": 1}], check_for_change)
    assert ch.ok
    grip = _check(ch.result, "grip")                               # needs 16.3 N a side, has 4.3
    assert grip["status"] == "fail" and "slips" in grip["detail"]
    assert ch.result.duty["grip"]["margin"] == pytest.approx(built.duty["grip"]["margin"] / 10)     # ten times the weight


def test_missing_inputs_are_not_passes(built):
    spec = built.resolved.canonical()
    spec["duty"] |= {"payload_kg": 0, "object_width": 0}
    b = assemble(spec)
    grip, jaw = _check(b, "grip"), _check(b, "jaw")
    assert grip["status"] == "unknown" and grip["basis"] == "calculated" and "4.51 N" in grip["detail"]
    assert jaw["status"] == "unknown" and jaw["basis"] == "measured" and "75.74 mm" in jaw["detail"]


def test_a_motor_with_no_torque_on_record_gives_unknown_not_a_number():
    b = assemble(examples.gripper("nema17"))        # the generic frame: round shaft, no holding torque
    s = _status(b)
    assert s["grip"] == "unknown" and s["teeth"] == "unknown" and _check(b, "grip")["basis"] == "not checked"
    assert s["coupling"] == "fail" and "round bore" in _check(b, "coupling")["detail"]
    assert s["travel"] == "pass" and s["jaw"] == "pass" and b.failing == []


def test_a_duty_must_name_parts_of_the_system():
    spec = examples.gripper()
    spec["duty"]["finger_b"] = "nothing"
    with pytest.raises(ValueError, match="nothing"):
        SystemSpec.model_validate(spec)


def test_the_build_package_reads_back(built):
    data, report, name = package.build_package(built)
    assert report["ok"] and name == "two_finger_gripper_build_package.zip"
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"assembly.step", "parts/finger_a.stl", "parts/gear_b.step", "bom.csv", "ASSEMBLY.md", "VALIDATION.md",
            "system.json"} <= names
    text = z.read("VALIDATION.md").decode()
    for line in ("Way open: PASS", "Jaw opening: PASS", "Grip force: PASS", "Tooth strength: PASS"):
        assert line in text
    assert "friction coefficient 0.3" in text and "Not checked:" in text
    assert "Finger A, screw 1: one ISO 4762 M3×16 into Drive gear" in z.read("ASSEMBLY.md").decode()
    assert assemble(copy.deepcopy(__import__("json").loads(z.read("system.json")))).failing == []


def test_the_example_is_listed_by_the_api():
    from forge.routes.systems import examples as listed

    got = {e["id"]: e["spec"] for e in listed()["examples"]}
    assert got["gripper"] == examples.gripper()


# ------------------------------------------------------------------------------- the motion the page draws
def _rodrigues(origin, axis, deg):
    """A turn about a line, written out again here so the test does not lean on gripper.turn."""
    o, k, t = np.array(origin, float), np.array(axis, float), math.radians(deg)

    def at(P):
        r = P - o
        return o + r * math.cos(t) + np.cross(k, r) * math.sin(t) + np.outer(r @ k, k) * (1 - math.cos(t))
    return at


def _strip_points(P, I, y, lo, hi):
    """Corners of the part of a triangle mesh with lo ≤ y ≤ hi: its own vertices in the band and
    the points where its edges cross the two planes. `y` is one number per vertex."""
    pts = [P[(y >= lo - 1e-6) & (y <= hi + 1e-6)]]
    for a, b in ((0, 1), (1, 2), (2, 0)):
        pa, pb, ya, yb = P[I[:, a]], P[I[:, b]], y[I[:, a]], y[I[:, b]]
        for cut in (lo, hi):
            m = (ya - cut) * (yb - cut) < 0
            s = ((cut - ya[m]) / (yb[m] - ya[m]))[:, None]
            pts.append(pa[m] + s * (pb[m] - pa[m]))
    return np.vstack(pts)


@pytest.fixture(scope="module")
def drawn(built):
    from forge.systems.view import view
    return view(built)


def test_the_motion_is_the_turn_the_checks_measure(built):
    m = built.duty["motion"]
    assert (m["id"], m["label"], m["kind"], m["unit"], m["min"], m["max"]) == ("open", "Open", "turn", "°", 0.0, 30.0)
    z1, z2 = built.duty["teeth"]
    a, b = m["groups"]
    assert a["per_unit"] == 1.0 and b["per_unit"] == pytest.approx(-z1 / z2)        # the driven gear turns the other way
    for g, gear in ((a, "gear_a"), (b, "gear_b")):
        o, k = gears._axis(built.parts[gear])
        assert abs(np.array(g["axis"]) @ k) == pytest.approx(1.0, abs=1e-9)         # along the gear's own axis
        off = np.array(g["origin"]) - o
        assert np.linalg.norm(off - (off @ k) * k) == pytest.approx(0.0, abs=1e-6)  # and on it
    assert a["axis"] == b["axis"]
    # who turns: each gear, its finger and the screws between them; the motor's shaft with the first
    name = lambda pid: [c.name for c in built.parts[pid].world]                     # noqa: E731
    assert set(name("gear_a") + name("finger_a")) < set(a["components"])
    assert set(name("gear_b") + name("finger_b")) < set(b["components"])
    assert not set(a["components"]) & set(b["components"])
    screws = lambda g: {n for n in g["components"] if "screw" in n}                 # noqa: E731
    assert len(screws(a)) == len(screws(b)) == 2
    shaft = built.parts["motor"].world_of(built.parts["motor"].interfaces["shaft"]).name
    assert shaft in a["components"] and len(a["components"]) == len(b["components"]) + 1
    # the same 4×4 the travel and jaw checks used, and its sense: +30° takes finger A's tip away from finger B
    assert gripper.moved(a, 30) == pytest.approx(gripper.turn(np.array(a["origin"]), np.array(a["axis"]), 30))
    assert gripper.moved(b, 30) == pytest.approx(gripper.turn(np.array(b["origin"]), np.array(b["axis"]), -30 * z1 / z2))
    u = np.array(b["origin"]) - np.array(a["origin"])
    tip = np.array(a["origin"]) + 72 * np.cross(a["axis"], u / np.linalg.norm(u))
    assert ((gripper.moved(a, 30) @ np.append(tip, 1))[:3] - tip) @ u < -30


def test_a_group_with_another_ratio_turns_by_that_ratio():
    g = {"origin": [1.0, 0, 0], "axis": [0, 0, 1.0], "per_unit": -0.5}
    assert gripper.moved(g, 180) @ np.array([2.0, 0, 0, 1]) == pytest.approx([1, -1, 0, 1], abs=1e-12)


def test_the_drawn_meshes_turned_by_the_motion_show_the_measured_jaw(built, drawn):
    """What the page does, on the page's own data: turn each group's meshes about its line. The gap
    between the fingers' contact strips, read from the turned triangles, is the Jaw opening check's."""
    import base64
    m = drawn["motion"]
    assert m == built.duty["motion"]
    a, b = m["groups"]
    u = np.array(b["origin"]) - np.array(a["origin"])
    v = np.cross(a["axis"], u / np.linalg.norm(u))                                  # along the closed fingers
    comps = {c["name"]: c for c in drawn["components"]}
    assert set(a["components"]) | set(b["components"]) <= set(comps)

    def gap(deg):
        strips = []
        for g, finger, lever in zip((a, b), ("finger_a", "finger_b"), built.duty["lever_mm"]):
            (name,) = [c.name for c in built.parts[finger].world]
            assert name in g["components"]
            P = np.frombuffer(base64.b64decode(comps[name]["mesh"]["positions"]), dtype=np.float32).reshape(-1, 3).astype(float)
            I = np.frombuffer(base64.b64decode(comps[name]["mesh"]["indices"]), dtype=np.uint32).reshape(-1, 3)
            S = _strip_points(P, I, (P - np.array(g["origin"])) @ v, lever - gripper.BAND / 2, lever + gripper.BAND / 2)
            strips.append(_rodrigues(g["origin"], g["axis"], deg * g["per_unit"])(S))
        return float(np.min(np.linalg.norm(strips[0][:, None, :] - strips[1][None, :, :], axis=2)))

    jaw = built.duty["jaw"]
    assert gap(0) == pytest.approx(jaw["closed_mm"], abs=1e-3)                      # 8.75 mm
    assert gap(m["max"]) == pytest.approx(jaw["open_mm"], abs=1e-3)                 # 75.741 mm
    assert gap(m["max"]) == pytest.approx(_open_gap(46.5, PAD, 62, 30), abs=1e-3)


def test_a_gripper_that_cannot_turn_has_no_motion(built):
    spec = built.resolved.canonical()
    spec["joints"].append({"kind": "bolt", "at": "finger_a.top", "size": "M3", "through": ["front"], "into": "finger_a",
                           "title": "Stray screw"})
    b = assemble(spec)
    assert "it cannot turn" in _check(b, "travel")["detail"] and "motion" not in b.duty


def test_systems_that_do_not_move_have_no_motion():
    from forge.systems.view import view
    for make in (examples.robot_chassis, examples.gear_reduction):
        got = view(assemble(make()))
        assert got["motion"] is None and "motion" not in (got["duty"] or {})
