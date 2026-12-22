"""Codex's review of a working branch ([revision omitted]): each finding as a test that failed before its fix."""
import copy
import math

import numpy as np
import pytest

from forge import fea
from forge.systems import examples, gripper as grp, strength
from forge.systems.build import assemble


def _built(width=None, cover=False):
    raw = copy.deepcopy(examples.gripper())
    if width is not None:
        raw["duty"]["object_width"] = width
    if cover:
        raw["parts"].append({"id": "cover", "name": "Steel cover", "template": "custom", "material": "steel1018",
                             "params": {"base_shape": "box", "length": 60, "width": 50, "height": 25}})
        raw["mates"].append({"a": "front.top", "b": "cover.bottom", "kind": "against", "dx": 30})
    return assemble(raw)


@pytest.fixture(scope="module")
def stock():
    return _built()


@pytest.fixture(scope="module")
def wide():                      # a 42 mm object: the contact is 10.5 mm back from the tips, the faces 0.8° off
    return _built(width=42.0)


def _closed_contact(built, k):
    """Finger k's contact point in the closed (as built) frame, found from the build's own Grip force numbers."""
    g = built.duty["grip"]
    fr = {n: np.array(v, float) for n, v in g["frame"].items() if n != "origins"}
    origins = [np.array(o, float) for o in g["frame"]["origins"]]
    x, y, _ = g["contacts"][k]
    world = origins[k] + (x if k == 0 else -x) * fr["across"] + y * fr["along"]
    theta = g["turn_deg"] * (1.0 if k == 0 else -1.0)           # two equal gears: z1 / z2 = 1
    R = grp.turn(origins[k], fr["axis"], theta)[:3, :3]
    ids = ("finger_a", "finger_b")
    world = world + fr["axis"] * float((strength._centre(built.parts[ids[k]]) - origins[k]) @ fr["axis"])   # in the finger's plane
    return origins[k] + R.T @ (world - origins[k]), R


# ----------------------------------------------------------------------------- 1: the patch follows the contact
@pytest.mark.parametrize("which", ["stock", "wide"])
def test_the_patch_ends_at_the_contact_the_grip_check_found_and_keeps_its_moment(which, request):
    built = request.getfixturevalue(which)
    c = strength.check(built, "finger_a")
    assert c["status"] == "pass", c["detail"]
    p = c["results"]["patch"]
    contact, R = _closed_contact(built, 0)
    pad = np.array(p["along_pad"])
    centre = np.array(p["centre_mm"])
    assert abs(float((centre - contact) @ pad)) == pytest.approx(p["length_mm"] / 2, abs=1e-3)
    assert abs(float((centre - contact) @ np.cross(pad, p["normal"]))) < 1e-3          # across the pad it is centred
    # the two halves of the patch carry the contact's force AND its moment: their sum is the contact's force, and their
    # moment about the contact is zero (as the force at the contact itself has none about it)
    ms = strength.gripper_statics(built)
    half = p["length_mm"] / 4
    for case in c["loads"]:
        st = next(s for s in ms["states"] if s["kind"] != "blocked_b" and case["case"].startswith(strength._state_name(s, "finger_a")))
        f_contact = R.T @ st["finger_force"]["finger_a"] * 2.0
        f_out, f_in = (np.array(x["force_n"]) for x in case["loads"])
        assert f_out + f_in == pytest.approx(f_contact, rel=1e-9, abs=1e-9)
        moment = np.cross(centre + half * pad - contact, f_out) + np.cross(centre - half * pad - contact, f_in)
        # the kernel puts the patch at the contact to about 1e-8 mm (the patch's shift is 3.00000001 mm), so the moment closes to
        # that fraction of force × patch length, not to machine precision
        assert moment == pytest.approx(np.zeros(3), abs=1e-7 * float(np.linalg.norm(f_contact)) * p["length_mm"])


# ----------------------------------------------------------------------------- 2: parts the plate carries
def test_a_front_plate_that_carries_another_part_is_unknown_with_the_reason():
    built = _built(cover=True)
    c = strength.check(built, "front")
    assert c["status"] == "unknown" and "results" not in c
    assert "cover" in c["detail"].lower() and "carries" in c["detail"]
    assert strength.check(built, "finger_a")["status"] == "pass"       # the fingers do not depend on it


# ----------------------------------------------------------------------------- 3: the weights
def test_weights_are_taken_at_each_masss_own_station_the_seat_bearing_directly_and_the_body_weight_is_reported(stock):
    c = strength.check(stock, "front")
    w = c["results"]["weights"]
    seat = next(r for r in w["riding"] if r["part"] == "bearing_front")
    assert seat["share_on_seat"] == pytest.approx(1.0)
    ids = {r["part"] for r in w["riding"]}
    assert {"gear_b", "shaft", "finger_b", "bearing_front", "bearing_back"} <= ids and any(i.startswith("screw") for i in ids)
    for r in w["riding"]:
        if r["part"] in ("bearing_front", "bearing_back"):
            continue
        z = strength._centre(stock.parts[r["part"]])[2]
        assert r["station_mm"] == pytest.approx(z, abs=1e-6)
        assert r["share_on_seat"] == pytest.approx((z - 3.5) / 27.0, abs=1e-9)
    own = strength._mass_upper_g(stock, "front") / 1000 * strength.G
    assert w["own_n"] == pytest.approx(own) and c["results"]["own_weight_n"] == pytest.approx(own)


def test_the_weights_in_every_direction_are_covered_pointwise_by_the_eight_corners_of_a_cube(stock):
    """Codex's counterexample to adding each field's 99th percentile: 1000 equal-volume elements, load 4 MPa and weight 1 MPa
    baseline, each field 20 MPa in a different set of 9 elements (strength 15, target 2). The sum of the fields' p99s
    (4 + 1 = 5 MPa → passes) is far under the stress of the combined field (21 MPa in those 18 elements → fails)."""
    n = 1000
    load = np.full(n, 4.0)
    load[:9] = 20.0
    weight = np.full(n, 1.0)
    weight[9:18] = 20.0
    p99 = lambda x: np.sort(x)[math.ceil(0.99 * n) - 1]            # noqa: E731
    assert p99(load) + p99(weight) == pytest.approx(5.0)            # what the old rule reported
    assert p99(load + weight) == pytest.approx(21.0)                # the combined field, pointwise
    assert 15.0 / 5.0 >= 2.0 > 15.0 / 21.0                          # pass reported, fail true
    # the check now does the pointwise one: every weight corner is analysed together with the load, and the p99 is of the worst
    c = strength.check(stock, "front")
    r = c["results"]
    corner = [k for k in r["cases"] if "weights toward" in k["name"]]
    assert len(corner) == 16 * len({k["name"].split("; weights")[0] for k in corner})
    b = r["weights"]["bound"]
    assert b["pointwise"] is True and b["corners"] == 8 and b["thrust_paths"] == 2
    assert r["p99_von_mises_mpa"] == pytest.approx(b["p99_stress_mpa"])
    assert r["p99_von_mises_mpa"] >= max(k["p99_von_mises_mpa"] for k in corner) - 1e-9     # the envelope is above every corner
    assert r["max_von_mises_mpa"] >= max(k["max_von_mises_mpa"] for k in corner) - 1e-9


def test_the_axial_thrust_of_the_weights_is_a_load_on_the_seats_lip_not_a_bending_share(stock):
    gc = strength._gripper_cases(stock, "front", 2.0)
    w = gc["weights"]
    ride = sum(r["weight_n"] for r in w["riding"])
    assert w["thrust_n"] == pytest.approx(ride) and w["transverse_n"] < w["thrust_n"]       # the split by station is not the thrust
    shape = stock.parts["front"].world[0].shape
    lip = next(f for f in fea._faces_info(shape) if f["id"] == w["lip_face"])
    assert lip["type"] == "PLANE"
    assert np.array(w["thrust_direction"]) == pytest.approx(-np.array(lip["normal"]))      # it pushes into the material
    # Spec change (review of [revision omitted]): the lip's load can relieve other stress, so BOTH ends of the thrust are enveloped at
    # every weight corner: the whole thrust on the lip, and none on it (the opposite stop takes it). Full thrust at every
    # corner is no longer enough.
    for g in gc["groups"]:
        assert len(g["cases"]) == 16
        on = [c for c in g["cases"] if any(x["faces"] == [w["lip_face"]] for x in c["loads"])]
        off = [c for c in g["cases"] if c not in on]
        assert len(on) == len(off) == 8
        for case in on:
            ld = next(x for x in case["loads"] if x["faces"] == [w["lip_face"]])
            assert np.array(ld["force_n"]) == pytest.approx(np.array(w["thrust_direction"]) * ride * 2.0)
        assert {c["name"].split("; weights")[1].rsplit(",", 1)[0] for c in on} == {c["name"].split("; weights")[1].rsplit(",", 1)[0] for c in off}


def test_a_load_factor_of_zero_or_less_is_unknown_not_a_crash(stock):
    for pid in ("front", "finger_a", "finger_b"):
        for lf in (0, -1.0):
            c = strength.check(stock, pid, load_factor=lf)
            assert c["status"] == "unknown" and "load factor" in c["detail"], (pid, lf)


def test_a_fingers_own_weight_is_small_against_its_load_and_is_said_so(stock):
    c = strength.check(stock, "finger_a")
    f = c["results"]["weights"]
    assert f["own_n"] == pytest.approx(strength._mass_upper_g(stock, "finger_a") / 1000 * strength.G)
    assert f["share_of_smallest_load"] < strength.WEIGHT_SMALL and "left out" in c["detail"].lower()


# ----------------------------------------------------------------------------- 5: friction on the cone
def test_the_longitudinal_load_is_on_the_friction_cone_at_the_measured_tilt(wide):
    ms = strength.gripper_statics(wide)
    tilts = [t for *_, t in wide.duty["grip"]["contacts"]]
    assert abs(tilts[0]) > 0.5                                          # the 42 mm object: faces 0.8° off
    for st in ms["states"]:
        if st["kind"] != "grip":
            continue
        for k, fid in enumerate(("finger_a", "finger_b")):
            f = st["finger_force"][fid]
            across, along = abs(float(f @ ms["across"])), float(f @ ms["along"])
            share = math.tan(math.atan(0.3) - st["s"] * math.radians(tilts[k]))
            assert along / across == pytest.approx(st["s"] * share, rel=1e-9)
            assert share != pytest.approx(0.3, rel=1e-3)
    c = strength.check(wide, "finger_a")
    text = " ".join(c["assumptions"])
    assert "cone" in text and "tilt" in text and "μ = 0.3 times the push" not in text


# ----------------------------------------------------------------------------- 6: reasons from roles
def test_each_part_gets_its_own_reason_when_the_grip_is_not_established():
    built = _built(width=5.0)                 # narrower than the closed gap: the fingers do not touch the object
    reasons = {p: strength.check(built, p)["detail"] for p in ("gear_a", "gear_b", "shaft", "finger_a", "front")}
    assert all(strength.check(built, p)["status"] == "unknown" for p in reasons)
    for p in ("finger_a", "front"):
        assert "grip" in reasons[p].lower()
    for p in ("gear_a", "gear_b", "shaft"):
        assert "not established" not in reasons[p], reasons[p]
    assert "Tooth strength" in reasons["gear_a"] and "Tooth strength" in reasons["gear_b"] and "Tooth strength" not in reasons["shaft"]


def test_no_reason_claims_a_fit_or_a_missing_bolt_as_the_load_path(stock):
    for p in ("gear_a", "gear_b", "shaft"):
        d = strength.check(stock, p)["detail"]
        assert "turns on a fit" not in d and "no screw holds" not in d, d
