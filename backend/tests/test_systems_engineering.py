"""Findings of the independent engineering review of 2026-12-08 (an unsafe pass or a wrong number
each), pinned one by one. Every expected value is worked out here by hand."""
import copy
import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import fea
from forge.api import app
from forge.systems import examples, gears, gripper, joints, strength
from forge.systems.build import assemble, check_for_change
from forge.systems.frames import Interface
from forge.systems.graph import apply_change, resolve
from forge.systems.library import LIBRARY
from forge.systems.spec import JointSpec

G = 9.80665


def _check(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def _part(spec, pid):
    return next(p for p in spec["parts"] if p["id"] == pid)


@pytest.fixture(scope="module")
def box():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def grip():
    return assemble(examples.gripper())


# ------------------------------------------------------------------ a screw of the wrong thread
def test_a_screw_that_is_not_the_tapped_holes_size_fails():
    s = examples.robot_chassis()
    next(j for j in s["joints"] if j["at"] == "motor_l.mount_1")["size"] = "M2"
    b = assemble(s)
    row = next(r for r in b.joints if r["at"] == "motor_l.mount_1")
    # an M2 is 1.98 mm over its thread; the M3 thread's minor diameter is 3 − 1.0825 × 0.5 = 2.46 mm: it drops in
    assert row["ok"] is False and row["engagement_mm"] == 0 and "screw" not in row
    f = _check(b, "fasteners")
    assert f["status"] == "fail" and f in b.failing and "M2 screw does not thread into the M3 hole" in f["detail"]
    # naming the right size changes nothing
    s = examples.motor_stand()
    next(j for j in s["joints"] if j["at"] == "motor.mount_1")["size"] = "m3"
    assert _check(assemble(s), "fasteners")["status"] == "pass"


# ------------------------------------------------------------------ a cut that takes the clamp away
def clamped_cover(opening: float | None, at: float = 0.0) -> dict:
    """A collared Ø6 pin through a plate and a cover, the cover on one Ø9 post with an M3 (head Ø5.5) down
    through both. `opening`: a later joint cuts a hole that size in the cover, `at` mm off the screw's axis."""
    def block(pid, h):
        return {"id": pid, "template": "custom", "params": {"base_shape": "box", "length": 60, "width": 40, "height": h}}
    parts = [block("plate", 10), block("cover", 5),
             {"id": "pin", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 6, "height": 40},
              "features": [{"op": "revolve", "profile": [[2, 16], [6, 16], [6, 19], [2, 19]]}]},
             {"id": "post", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 9, "height": 4.5}}]
    jn = [{"kind": "pass", "at": "pin.axis", "through": ["plate", "cover"]},
          {"kind": "bolt", "at": "plate.top", "dx": 22, "size": "M3", "through": ["cover", "post"], "into": "plate", "title": "Cover screw"}]
    if opening is not None:
        jn.append({"kind": "pass", "at": "post.axis", "dx": at, "through": ["cover"], "clearance": opening - 9})
    return {"kind": "system", "ground": "plate", "parts": parts, "joints": jn, "mates": [
        {"a": "plate.bottom", "b": "pin.bottom", "offset": 5},
        {"a": "plate.top", "b": "post.bottom", "kind": "against", "dx": 22},
        {"a": "plate.top", "b": "cover.bottom", "kind": "against", "offset": 4.5}]}


def _up(built, pid):
    return next(w for r in built.retention if r["part"] == pid for w in r["ways"] if w["direction"][2] > 0.5)


def test_a_cut_round_the_screws_head_takes_the_clamp_and_the_stop_away():
    b = assemble(clamped_cover(None))                       # intact: collar to cover, 14.5 − 14 = 0.5 mm
    assert _check(b, "fasteners")["status"] == "pass" and _up(b, "pin")["travel_mm"] == pytest.approx(0.5)
    row = next(r for r in b.joints if r["kind"] == "bolt")
    ring = math.pi / 4 * (5.5 ** 2 - 3.4 ** 2)              # head Ø5.5 over the Ø3.4 hole: 14.68 mm²
    assert row["head_bearing_mm2"] == pytest.approx(ring, rel=1e-3)
    b = assemble(clamped_cover(9.4))                        # Ø9.4 round a Ø5.5 head: it passes through
    f = _check(b, "fasteners")
    assert f["status"] == "fail" and "Cover screw" in f["detail"] and "nothing of cover is left under its head" in f["detail"]
    assert not _up(b, "pin")["held"] and _check(b, "retention")["status"] == "warn"


def test_a_head_left_half_in_the_air_is_not_a_clamp():
    # a Ø9.4 hole 4.7 mm off the axis runs through it: about half of the head's ring is cut away
    b = assemble(clamped_cover(9.4, at=4.7))
    row = next(r for r in b.joints if r["kind"] == "bolt")
    ring = math.pi / 4 * (5.5 ** 2 - 3.4 ** 2)
    assert 0.5 * ring < row["head_bearing_mm2"] < 0.75 * ring       # the hole's edge curves away from the far side
    assert _check(b, "fasteners")["status"] == "warn" and "of the ring under its head" in _check(b, "fasteners")["detail"]
    b = assemble(clamped_cover(9.4, at=3.0))                         # 1.7 mm past the axis: under half is left
    assert _check(b, "fasteners")["status"] == "fail" and not _up(b, "pin")["held"]


# ------------------------------------------------------------------ a wheel that is not on its shaft
def _wheels_at(offset) -> dict:
    s = examples.robot_chassis()
    s["joints"] = [j for j in s["joints"] if j["kind"] != "set_screw"]
    for m in s["mates"]:
        if m["b"] in ("wheel_l.bore", "wheel_r.bore"):
            m["offset"] = offset
    return s


def test_wheels_past_the_end_of_the_shaft_fail_the_fit_the_coupling_and_the_drive():
    # the wheel is 15 mm wide round its middle: at 35 mm it starts at 27.5, its bore a lead-in of 0.5 × √3 = 0.87 mm
    # later, and the shaft ends at 24
    b = assemble(_wheels_at(35))
    m = next(m for m in b.mates if m["b"] == "wheel_l.bore")
    assert m["engaged_mm"] == 0 and not m["ok"] and "4.37 mm short of the bore" in m["detail"]
    assert _check(b, "mates") in b.failing
    assert _check(b, "coupling")["status"] == "fail" and _check(b, "drive")["status"] == "unknown"
    assert "running_margin" not in b.duty["drive"]


def test_a_wheel_on_the_tip_of_the_flat_is_a_warning_and_a_full_one_passes():
    # at 28 mm the wheel starts at 20.5 and its bore 0.87 later: 24 − 21.37 = 2.63 mm on the flat, less than the shaft's 5 mm diameter
    b = assemble(_wheels_at(28))
    m = next(m for m in b.mates if m["b"] == "wheel_l.bore")
    assert m["ok"] and m["engaged_mm"] == pytest.approx(3.5 - 0.5 * math.sqrt(3))
    c = _check(b, "coupling")
    assert c["status"] == "warn" and "2.6 mm" in c["detail"] and _check(b, "drive")["status"] == "unknown"


def test_every_shaft_in_the_examples_reaches_through_its_bore(box, grip):
    got = {(m["a"], m["b"]): m["engaged_mm"] for b in (box, grip) for m in b.mates if m.get("engaged_mm") is not None}
    # pinion: from 10 mm out to the shaft's end at 24; drive gear of the gripper: from 9 mm
    assert got[("motor.shaft", "pinion.bore")] == pytest.approx(14.0) and got[("motor.shaft", "gear_a.bore")] == pytest.approx(15.0)
    assert got[("bearing_back.bore", "shaft.axis")] == pytest.approx(5.0) and min(got.values()) >= 5.0 - 1e-6


# ------------------------------------------------------------------ the motor's torque once it turns
def test_drive_torque_is_judged_by_the_makers_curve_at_the_wheels_speed():
    s = examples.robot_chassis()
    b = assemble(s)
    d, c = b.duty["drive"], _check(b, "drive")
    # 0.3 m/s on a 45 mm wheel: 63.7 rev/min, below the curve's first point, 41.2 N·cm at 100
    m = b.mass["made_g"] / 1000 + 1
    tau = m * (G * (math.sin(math.radians(5)) + 0.03 * math.cos(math.radians(5))) + 0.5) * 0.045 / 2
    assert d["running_torque_nm"] == pytest.approx(0.412) and d["running_margin"] == pytest.approx(0.412 / tau)
    assert d["margin"] == pytest.approx(0.59 / tau) and c["status"] == "pass"
    assert "41.2 N·cm" in c["detail"] and any("24 V" in a and "DM542T" in a for a in c["assumptions"])
    # 10 m/s: 10 / (2π 0.045) × 60 = 2122 rev/min, past the curve's end at 1200
    ch = apply_change(s, [{"part": "duty", "param": "speed_m_s", "value": 10}], check_for_change)
    c = _check(ch.result, "drive")
    assert c["status"] == "unknown" and "2122 rev/min" in c["detail"] and "1200 rev/min" in c["detail"]
    # 5 m/s: 1061 rev/min, between 23.2 at 1000 and 20.0 at 1100: 21.25 N·cm
    ch = apply_change(s, [{"part": "duty", "param": "speed_m_s", "value": 5}], check_for_change)
    rpm = 5 / (2 * math.pi * 0.045) * 60
    assert ch.result.duty["drive"]["running_torque_nm"] == pytest.approx((23.2 - 3.2 * (rpm - 1000) / 100) / 100)
    # 2.72 times is still enough; 3 kg more makes it too little: a warning, though the holding torque has over 3 times
    assert _check(ch.result, "drive")["status"] == "pass"
    ch = apply_change(s, [{"part": "duty", "param": "speed_m_s", "value": 5}, {"part": "duty", "param": "payload_kg", "value": 4}],
                      check_for_change)
    d = ch.result.duty["drive"]
    assert d["margin"] > 3 and 1 < d["running_margin"] < 2 and _check(ch.result, "drive")["status"] == "warn"


def test_the_torque_curve_names_its_source_and_test_conditions():
    it = LIBRARY["stepperonline_17hs19_2004s1"]
    assert it.torque_curve["points"][0] == (100, 41.2) and it.torque_curve["points"][-1] == (1200, 17.2)
    assert len(it.torque_curve["points"]) == 12 and "omc-stepperonline.com" in it.torque_curve["source"]
    assert LIBRARY["nema17"].torque_curve is None


def test_a_motor_without_a_curve_is_not_a_pass():
    s = examples.robot_chassis("nema17")
    for m in ("motor_l", "motor_r"):
        _part(s, m)["params"] = {"mass_g": 280, "holding_torque_ncm": 40}
    c = _check(assemble(s), "drive")
    assert c["status"] == "unknown" and "curve" in c["detail"] and "40.0 N·cm" in c["detail"]


# ------------------------------------------------------------------ torque through a connection that is not there
def test_no_output_torque_through_a_pinion_that_slips(box):
    s = box.resolved.canonical()
    _part(s, "pinion")["params"]["bore_type"] = "round"
    b = assemble(s)
    assert _check(b, "coupling")["status"] == "fail"
    c = _check(b, "drive")
    assert c["status"] == "unknown" and "output_holding_ncm" not in b.duty and "margin" not in b.duty


def test_no_output_torque_through_a_gear_held_by_friction_or_out_of_mesh(box):
    s = box.resolved.canonical()
    _part(s, "gear")["params"]["bore_type"] = "round"
    b = assemble(s)
    assert _check(b, "coupling")["status"] == "warn" and _check(b, "drive")["status"] == "unknown"
    s = box.resolved.canonical()
    for m in s["mates"]:
        if m["b"] in ("bearing_back.side_b", "bearing_front.side_b"):
            m["dx"] = f"({m['dx']}) + 1"
    b = assemble(s)
    assert _check(b, "mesh")["status"] == "fail" and _check(b, "drive")["status"] == "unknown"


@pytest.mark.parametrize("width, why", [(1, "8.75 mm"), (90, "75.74 mm"), (0, "width")])
def test_no_grip_on_an_object_the_fingers_do_not_press_on(grip, width, why):
    spec = grip.resolved.spec
    spec = spec.model_copy(update={"duty": spec.duty.model_copy(update={"object_width": width})})
    checks, duty = gripper.run(spec, grip.parts, grip.resolved.values, grip.joints)
    c = next(c for c in checks if c["id"] == "grip")
    assert c["status"] == "unknown" and why in c["detail"] and "margin" not in duty["grip"]


# ------------------------------------------------------------------ a safety factor under one
def test_a_target_below_one_never_turns_an_overstressed_part_into_a_pass():
    assert [strength.judge(sf, t) for sf, t in ((0.894, 0.1), (1.5, 0.1), (1.5, 2), (2, 2), (0.5, 2))] == [
        "fail", "pass", "warn", "pass", "fail"]
    client = TestClient(app)
    spec = examples.robot_chassis()
    assert client.post("/api/systems/strength", json={"spec": spec, "part": "wheel_l", "target_sf": 0.9}).status_code == 422
    assert client.post("/api/systems/export/package/zip", json={"spec": spec, "strength": {"target_sf": 0.9}}).status_code == 422


def test_an_overstressed_bracket_fails_whatever_was_asked():
    s = examples.robot_chassis()
    s["duty"]["payload_kg"] = 3.0
    c = strength.check(assemble(s), "bracket_l", load_factor=20.0, target_sf=0.1, quality="coarse")
    assert c["results"]["p99_von_mises_mpa"] > 50 and c["status"] == "fail"


# ------------------------------------------------------------------ the ground's push on a bracket
def test_a_bracket_gets_the_wheel_load_left_after_the_skid():
    s = examples.robot_chassis()
    for m in s["mates"]:
        if m["b"].startswith("bracket"):
            m["dx"] = 10                       # the wheels 10 mm forward of the middle: the weight falls behind them
    b = assemble(s)
    forces, _ = strength.external_forces(b, np.array([0, 0, 1.0]))
    down = [f for f in forces if f.kind != "reaction"]
    push = {f.part: f.vec[2] for f in forces if f.kind == "reaction"}
    W = sum(-f.vec[2] for f in down)
    skid = sum(-f.vec[2] * (10 - f.at[0]) for f in down) / 81          # moments about the wheels; the skid is at x = −71
    assert skid == pytest.approx(1.407, abs=2e-3)
    assert push == pytest.approx({"wheel_l": (W - skid) / 2, "wheel_r": (W - skid) / 2, "skid_rear": skid}, rel=1e-5)
    total = sum(np.cross(f.at, f.vec) for f in forces)
    assert total == pytest.approx(np.zeros(3), abs=1e-6)
    g = strength.derive(b, "bracket_l", 1)["groups"][0]
    own = sum(f.vec[2] for f in down if f.part in g["parts"])
    assert g["resultant_n"][2] == pytest.approx((W - skid) / 2 + own, rel=1e-6)


def test_a_bracket_on_a_base_with_four_contacts_is_unknown():
    s = examples.robot_chassis()
    ln = next(x for x in s["links"] if x["set"] == "skid_front.height")
    ln["to"] = ln["to"].replace(" - 0.5", "")
    c = strength.check(assemble(s), "bracket_l", quality="coarse")
    assert c["status"] == "unknown" and "statically indeterminate" in c["detail"]


def test_a_skid_outside_the_wheels_can_load_the_far_wheel_more():
    # wheels at x = 0 and 100, a skid at (150, 50), 20 N at (50, 10). About the wheels' line: 20 × 10 / 50 = 4 N on
    # the skid. Along it: 100 R2 + 150 × 4 = 20 × 50, R2 = 4, and R1 = 20 − 4 − 4 = 12 (more than half)
    wheels = [np.zeros(3), np.array([100.0, 0, 0])]
    rw, rs, _ = strength.standing_reactions(20, np.array([50.0, 10, 40]), wheels,
                                            [{"id": "s", "at": np.array([150.0, 50, 0]), "gap": 0.0}], np.array([0, 0, 1.0]))
    assert rw == pytest.approx([12, 4]) and rs == pytest.approx({"s": 4})


# ------------------------------------------------------------------ the hole of a joint that was moved
def test_strength_finds_the_hole_where_the_joint_drilled_it():
    def part(face_z, z0, h):
        return SimpleNamespace(kind="made", transform=np.eye(4), interfaces={"face": Interface("face", "face", (0, 0, face_z))},
                               shape=cq.Workplane("XY").box(40, 30, h, centered=(True, True, False)).translate((0, 0, z0)).val())
    parts = {"plate": part(0, -6, 6), "strap": part(4, 0, 4)}
    jn = [JointSpec(kind="bolt", at="plate.face", dx=dx, size="M3", through=["strap"], into="plate") for dx in (10, -5)]
    plan = joints.plan(jn, parts, lambda p: p.shape)
    strap = parts["strap"].shape
    for c in plan.cuts:
        if c.part == "strap":
            strap = strap.cut(c.tool)
    info = fea._faces_info(strap)
    for row, x in zip(plan.rows, (10, -5)):
        (f,) = strength._bolt_faces(SimpleNamespace(parts=parts), info, "strap", row)
        assert f["origin"][0] == pytest.approx(x) and f["radius"] == pytest.approx(1.7)


def test_a_set_screw_does_not_hold_the_hub_it_is_in():
    # nothing but its own set screw is in the wheel: it must not become the support of an analysis
    b = assemble(examples.robot_chassis())
    row = next(r for r in b.joints if r.get("press_on") == "motor_l")
    info = fea._faces_info(b.parts["wheel_l"].world[0].shape)
    assert strength._bolt_faces(b, info, "wheel_l", row)             # the hole is found, in the wheel's hub
    assert all(j["row"] is not row for j in strength._holding(b, "wheel_l"))


# ------------------------------------------------------------------ helical pairs
def helical(distance: float, hands=("left", "right"), angles=(30, 30)):
    spec = {"kind": "system", "parts": [{"id": n, "template": "spur_gear", "params": {
        "module": 1.5, "teeth": 20, "helix_angle": a, "helix_hand": h}} for n, h, a in zip(("one", "two"), hands, angles)],
        "mates": [{"a": "one.bore", "b": "two.bore", "dx": distance}]}
    res = resolve(spec)
    bore = {"bore": Interface("bore", "bore", (0, 0, 0))}
    parts = {n: SimpleNamespace(transform=t, interfaces=bore, cuts=[]) for n, t in (("one", np.eye(4)), ("two", np.eye(4)))}
    parts["two"].transform = np.eye(4)
    parts["two"].transform[0, 3] = distance
    return gears.mesh(res.spec, parts, res.values, "one", "two")


def test_helical_centre_distance_uses_the_transverse_module():
    # m_t = 1.5 / cos 30° = 1.7321; a = m_t (20 + 20) / 2 = 34.641 mm
    a = 1.5 / math.cos(math.radians(30)) * 20
    check, numbers, state = helical(a)
    assert a == pytest.approx(34.641, abs=1e-3) and numbers["centre_nominal_mm"] == pytest.approx(a)
    assert not state["bad"] and check["status"] == "warn" and "contact ratio" in check["detail"]
    check, _, _ = helical(30.0)                  # the spur formula's distance is wrong for them
    assert check["status"] == "fail" and "34.641" in check["detail"]


@pytest.mark.parametrize("hands, angles, says", [(("left", "left"), (30, 30), "same hand"), (("left", "right"), (30, 20), "helix angles differ"),
                                                 (("left", "right"), (30, 0), "helix angles differ")])
def test_helical_gears_that_do_not_match_fail(hands, angles, says):
    check, _, state = helical(34.641, hands, angles)
    assert check["status"] == "fail" and state["bad"] and says in check["detail"]


# ------------------------------------------------------------------ the material a gear is made of
def test_tooth_strength_uses_the_material_the_gear_is_built_from():
    s = examples.gear_reduction()
    for pid in ("pinion", "gear"):
        _part(s, pid).pop("material")
    b = assemble(s)
    assert b.parts["pinion"].material == "nylon"
    sigma = (590 / 13.5) / (8 * 1.5 * 0.309)                                 # 11.79 MPa in the pinion
    # eng-fix 2026-12-14: judged at twice the holding torque
    assert b.duty["tooth_safety_factor"] == pytest.approx(48 / (2 * sigma))  # nylon PA12, 48 MPa: 2.04, not PLA's 2.12
    assert "Nylon" in _check(b, "teeth")["detail"]


# ------------------------------------------------------------------ rules that survive saving
def test_a_saved_system_keeps_the_rules_in_its_features():
    s = {"kind": "system", "parts": [{"id": "plate", "template": "custom", "params": {"base_shape": "box", "length": 40, "width": 30, "height": 8},
                                      "features": [{"op": "hole", "diameter": 4, "depth": "=plate.height - 6"}]}]}
    saved = assemble(s).summary()["spec"]
    assert saved["parts"][0]["features"][0]["depth"] == "=plate.height - 6"
    ch = apply_change(copy.deepcopy(saved), [{"part": "plate", "param": "height", "value": 9}], check_for_change)
    assert ch.ok and ch.result.resolved.features["plate"][0]["depth"] == 3.0


def test_a_mod_link_resolves_and_its_mistakes_are_sentences():
    def link(to):
        return resolve({"kind": "system", "parts": [{"id": i, "template": "custom"} for i in "ab"],
                        "links": [{"set": "b.width", "to": to}]})
    r = link("10 + mod(a.height, a.width)")
    v = r.values["a"]
    assert r.ok and r.get("b.width") == pytest.approx(10 + v["height"] % v["width"])
    for to, says in (("mod(a.height)", "wrong number"), ("mod(a.height, 0)", "zero"), ("mod(a.height, a.width - a.width)", "zero")):
        r = link(to)
        assert not r.ok and says in r.errors[0] and "b.width" in r.errors[0]
