"""Axial retention: what stops a part along its axis, blind bearing seats, expressions in features,
and torque through the shape of a shaft. Distances are worked by hand beside each assertion."""
import copy
import math

import pytest

from forge import fasteners
from forge.systems import examples, gears, retention
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import SystemError_, apply_change, resolve
from forge.systems.library import LIBRARY
from forge.systems.spec import SystemSpec


def _check(built, cid="retention"):
    return next((c for c in built.checks if c["id"] == cid), None)


def _ways(built, pid):
    """{"+z": way, "-z": way} of one part (every axis in these tests is the world's z or y)."""
    row = next(r for r in built.retention if r["part"] == pid)
    out = {}
    for w in row["ways"]:
        k = max(range(3), key=lambda i: abs(w["direction"][i]))
        out[("+" if w["direction"][k] > 0 else "-") + "xyz"[k]] = w
    return out


def pin_in_plate(collar: bool = False, cover: float | None = None, screwed: bool = True) -> dict:
    """A 10 mm plate with a Ø6 pin through it, the pin's foot 5 mm below the plate. `collar`: a Ø12
    collar on the pin from 11 to 14 mm above the plate's underside. `cover`: a second plate with a
    Ø6.4 hole, that many mm above the collar, on two posts (screwed down, or only standing there)."""
    parts = [{"id": "plate", "template": "custom", "params": {"base_shape": "box", "length": 60, "width": 40, "height": 10}},
             {"id": "pin", "template": "custom", "material": "al6061", "params": {"base_shape": "cylinder", "diameter": 6, "height": 40},
              "features": [{"op": "revolve", "profile": [[2, 16], [6, 16], [6, 19], [2, 19]]}] if collar else []}]
    # the pin has no bore to be mated to until one is cut, so it is placed by its foot
    mates = [{"a": "plate.bottom", "b": "pin.bottom", "kind": "align", "offset": 5}]
    joints = [{"kind": "pass", "at": "pin.axis", "through": ["plate"], "clearance": 0.4}]
    if cover is not None:
        gap = 4 + cover                       # collar's top is 14 − 10 = 4 mm above the plate
        parts.append({"id": "cover", "template": "custom", "params": {"base_shape": "box", "length": 60, "width": 40, "height": 5}})
        mates.append({"a": "plate.top", "b": "cover.bottom", "kind": "against", "offset": gap})
        joints.append({"kind": "pass", "at": "pin.axis", "through": ["cover"], "clearance": 0.4})
        for i, x in enumerate((-22, 22), start=1):
            parts.append({"id": f"post_{i}", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 9, "height": gap}})
            mates.append({"a": "plate.top", "b": f"post_{i}.bottom", "kind": "against", "dx": x})
            if screwed:
                joints.append({"kind": "bolt", "at": "plate.top", "dx": x, "size": "M3", "through": ["cover", f"post_{i}"], "into": "plate"})
    return {"kind": "system", "ground": "plate", "parts": parts, "mates": mates, "joints": joints}


# ------------------------------------------------------------------------------ hand-built cases
def test_a_plain_pin_in_a_hole_is_free_both_ways():
    b = assemble(pin_in_plate())
    w = _ways(b, "pin")
    assert [(x["held"], x["travel_mm"], x["by"]) for x in w.values()] == [(False, None, [])] * 2
    c = _check(b)
    assert c["status"] == "warn" and c["basis"] == "measured" and c["gate"] is False and c["assumptions"]
    assert c["detail"].count("pin is free") == 2 and b.failing == []


def test_a_collar_holds_the_pin_one_way():
    w = _ways(assemble(pin_in_plate(collar=True)), "pin")
    assert w["-z"]["held"] and w["-z"]["by"] == ["plate"]
    assert w["-z"]["travel_mm"] == pytest.approx(1.0)                  # collar from 11, plate's top at 10
    assert not w["+z"]["held"]


def test_a_collar_between_two_plates_is_held_both_ways():
    b = assemble(pin_in_plate(collar=True, cover=0.5))
    w = _ways(b, "pin")
    assert w["+z"]["by"] == ["cover"] and w["+z"]["travel_mm"] == pytest.approx(0.5)
    assert w["-z"]["by"] == ["plate"] and w["-z"]["travel_mm"] == pytest.approx(1.0)
    assert _check(b)["status"] == "pass"


def test_a_stop_further_than_the_allowed_travel_is_named_but_does_not_hold():
    b = assemble(pin_in_plate(collar=True, cover=3.0))
    w = _ways(b, "pin")["+z"]
    assert not w["held"] and w["by"] == ["cover"] and w["travel_mm"] == pytest.approx(3.0)
    assert "first stop is cover, after 3.0 mm" in _check(b)["detail"]


def test_a_loose_part_in_the_way_is_pushed_along_and_holds_nothing():
    w = _ways(assemble(pin_in_plate(collar=True, cover=0.5, screwed=False)), "pin")
    assert w["-z"]["held"] and not w["+z"]["held"] and w["+z"]["by"] == []


def test_gaps_add_up_along_a_chain_and_the_shortest_chain_counts():
    g = {"a": {"b": {"gap_mm": 0.3, "by": "b"}, "fix": {"gap_mm": 1.0, "by": "wall"}},
         "b": {"fix": {"gap_mm": 0.4, "by": "lid"}, "a": {"gap_mm": 0.0, "by": "a"}}, "fix": {}}
    travel, via = retention.chain(g, "a", "fix")
    assert travel == pytest.approx(0.7) and via == ["b", "lid"]
    assert retention.chain({"a": {"b": {"gap_mm": 0, "by": "b"}}, "b": {}, "fix": {}}, "a", "fix") is None


def test_a_system_with_nothing_on_an_axis_has_no_such_check():
    b = assemble({"kind": "system", "parts": [{"id": "p", "template": "mounting_plate"}]})
    assert _check(b) is None and b.retention == []


# ------------------------------------------------------------------------------ blind seats
def bearing_in_plate(**seat) -> dict:
    """A 625 bearing (5 × 16 × 5) in an 8 mm plate, its lower side 3 mm above the plate's underside."""
    return {"kind": "system", "ground": "plate", "parts": [
        {"id": "plate", "template": "custom", "params": {"base_shape": "box", "length": 40, "width": 40, "height": 8}},
        {"id": "bearing", "hardware": "bearing_625"}],
        "mates": [{"a": "plate.top", "b": "bearing.side_b", "kind": "against", "offset": -5}],
        "joints": [{"kind": "pass", "at": "bearing.outer", "through": ["plate"], "clearance": 0, **seat}]}


def test_a_through_seat_lets_the_bearing_out_both_ways():
    w = _ways(assemble(bearing_in_plate()), "bearing")
    assert not w["+z"]["held"] and not w["-z"]["held"]


def test_a_blind_seat_keeps_a_lip_that_holds_the_bearing():
    b = assemble(bearing_in_plate(depth=5, opening=13.4))
    plate = b.parts["plate"].world[0].shape
    # 40 × 40 × 8, less a Ø16 seat 5 deep and a Ø13.4 hole through the 3 mm lip
    assert plate.Volume() == pytest.approx(12800 - math.pi / 4 * (16 ** 2 * 5 + 13.4 ** 2 * 3), rel=1e-9)
    (t,) = b.joints[0]["through"]
    assert t["lip_mm"] == pytest.approx(3.0) and t["lip_opening_mm"] == 13.4
    w = _ways(b, "bearing")
    assert w["-z"]["held"] and w["-z"]["by"] == ["plate"] and w["-z"]["travel_mm"] == pytest.approx(0.0, abs=1e-6)
    assert not w["+z"]["held"] and _check(b, "interference")["status"] == "pass"


def test_a_seat_can_be_an_expression_open_from_the_other_side_or_closed():
    s = bearing_in_plate(depth="plate.height - 3", reverse=True)
    s["mates"][0]["offset"] = -8                                        # at the underside, seat open downward
    b = assemble(s)
    assert b.parts["plate"].world[0].shape.Volume() == pytest.approx(12800 - math.pi / 4 * 16 ** 2 * 5, rel=1e-9)
    w = _ways(b, "bearing")
    assert w["+z"]["held"] and not w["-z"]["held"]


def test_a_seat_at_the_wrong_depth_is_caught_by_the_overlap_check():
    assert _check(assemble(bearing_in_plate(depth=4, opening=13.4)), "interference")["status"] == "fail"


@pytest.mark.parametrize("seat, says", [({"depth": 8}, "leaves no lip"), ({"depth": 5, "opening": 16}, "smaller than the seat"),
                                        ({"depth": 0}, "depth above 0"), ({"depth": "plate.nothing"}, "seat of the joint")])
def test_a_seat_that_makes_no_sense_is_refused(seat, says):
    with pytest.raises(SystemError_) as e:
        assemble(bearing_in_plate(**seat))
    assert says in " ".join(e.value.errors)


# ------------------------------------------------------------------------------ expressions in features
def test_a_number_in_a_feature_may_follow_another_part():
    s = bearing_in_plate(depth=5, opening=13.4)
    s["parts"][0]["features"] = [{"op": "hole", "x": 15, "diameter": "=bearing.bore_diameter / 2", "depth": "=plate.height - 6"}]
    res = resolve(s)
    assert res.ok and res.features["plate"][0]["diameter"] == 2.5 and res.features["plate"][0]["depth"] == 2.0
    assert res.canonical()["parts"][0]["features"][0]["depth"] == "=plate.height - 6"          # what the page sends back
    assert res.spec.model_dump()["parts"][0]["features"][0]["depth"] == "=plate.height - 6"    # the saved spec keeps the rule
    ch = apply_change(s, [{"part": "plate", "param": "height", "value": 9}])
    row = next(c for c in ch.changed if c["ref"] == "plate.feature 1.depth")
    assert ch.ok and (row["before"], row["after"], row["via"]) == (2.0, 3.0, "plate.height - 6")


@pytest.mark.parametrize("text, says", [("=ghost.width", "doesn't exist"), ("=plate.ghost", "doesn't exist"),
                                        ("=__import__('os')", "allowed"), ("=", "empty")])
def test_a_bad_expression_in_a_feature_is_refused_by_name(text, says):
    s = bearing_in_plate()
    s["parts"][0]["features"] = [{"op": "hole", "diameter": text}]
    res = resolve(s)
    assert not res.ok and says in res.errors[0] and "plate: feature 1.diameter" in res.errors[0]


# ------------------------------------------------------------------------------ the three examples
@pytest.fixture(scope="module")
def box():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def grip():
    return assemble(examples.gripper())


def _no_set_screws() -> dict:
    s = examples.robot_chassis()
    s["joints"] = [j for j in s["joints"] if j["kind"] != "set_screw"]
    return s


def test_without_set_screws_the_robot_base_says_its_wheels_can_come_off():
    b = assemble(_no_set_screws())
    assert {r["part"] for r in b.retention} == {"wheel_l", "wheel_r"}        # the motors are screwed on
    l, r = _ways(b, "wheel_l"), _ways(b, "wheel_r")
    assert not l["+y"]["held"] and not r["-y"]["held"]
    # the bore's lead-in keeps the D off the end of the shaft's flat (9 mm out, where the wheel starts). The next flat
    # stop inward is the heads of the motor's screws, which reach 4 + 3 mm
    assert b.parts[l["-y"]["by"][0]].label == "ISO 4762 M3×8" and l["-y"]["travel_mm"] == pytest.approx(2.0)
    c = _check(b)
    assert c["status"] == "warn" and "wheel_l is free away from motor_l" in c["detail"] and b.failing == []
    assert "Nothing but the fit" in _check(b, "coupling")["detail"]


@pytest.fixture(scope="module")
def base():
    return assemble(examples.robot_chassis())


def test_a_set_screw_on_the_flat_clamps_each_wheel(base):
    c = _check(base)
    assert c["status"] == "pass" and base.resolved.get("wheel_r.hub_diameter") == 16
    for pid, sid in (("wheel_l", "screw_15"), ("wheel_r", "screw_16")):
        for w in _ways(base, pid).values():      # inward too: the screw heads are 2 mm away, the set screw grips at once
            assert w["clamped"] and w["by"] == [sid] and w["travel_mm"] == 0
    # the check does not call friction a stop
    assert "friction under the tightened screw, not a stop" in c["detail"] and any("stays tight" in a for a in c["assumptions"])


def test_the_set_screw_is_placed_from_the_solids(base):
    rows = [r for r in base.joints if r.get("press_on")]
    assert [r["screw"] for r in rows] == ["ISO 4026 M3×6"] * 2
    for r in rows:
        # the flat is 4.5 − 2.5 = 2 from the axis and the hub's outside 8: 6 mm, so an M3×6 ends level with it
        assert r["seat_mm"] == pytest.approx(2.0) and r["tip_gap_mm"] == pytest.approx(0, abs=1e-6)
        assert r["tip_on_flat_mm2"] == pytest.approx(math.pi / 4 * 2.0 ** 2)      # the whole Ø2 point; the flat is 3 wide
        # the key goes in through a Ø6 hole in the rim (40 to 45): 45 − 8 to the screw, and 1.2 into its socket
        assert r["key_room_mm"] is None and r["access_hole_mm"] == 6 and r["access_to_mm"] == pytest.approx(45)
        assert r["access_from_mm"] == pytest.approx(40, abs=0.06) and r["key_reach_mm"] == pytest.approx(38.2)
        # full thread from where the 45° chamfer ends (2 + 0.49) to the hub's round outside, plus a sliver of chamfer
        assert 8 - 0.14 - 2.49 < r["engagement_mm"] < 8 - 2.05
        assert r["thread_measured_mm"] == pytest.approx(r["engagement_mm"], abs=1e-4)
    # on the shaft 24 − 7.5 + 2 = 18.5 mm from the motor's face: inside the flat, which runs from 9 to 24
    m = base.parts["motor_l"].transform
    p = base.parts["screw_15"].transform[:3, 3] - m[:3, 3]
    assert p @ m[:3, 2] == pytest.approx(18.5) and p @ m[:3, 1] == pytest.approx(2.0)


def test_the_set_screw_solid():
    # cylinder Ø2.98 × 6, less the 45° chamfer down to Ø2 and a 1.5 mm hexagon 1.2 deep
    r, h = 1.49, 0.49
    cone = math.pi * h / 3 * (r * r + r + 1)
    hexagon = math.sqrt(3) / 2 * 1.5 ** 2 * 1.2
    assert fasteners.set_screw("M3", 6).Volume() == pytest.approx(math.pi * r * r * (6 - h) + cone - hexagon, rel=1e-6)
    assert [fasteners.set_screw_length("M3", x) for x in (2.9, 3, 6, 7.9)] == [None, 3, 6, 6]


@pytest.mark.parametrize("hub, screw, held", [(12, "M3×4", False), (14, "M3×5", True), (20, "M3×8", True)])
def test_a_hub_edit_picks_the_screw_again_for_both_wheels(hub, screw, held):
    ch = apply_change(examples.robot_chassis(), [{"part": "wheel_l", "param": "hub_diameter", "value": hub}], check_for_change)
    assert ch.ok and [c["ref"] for c in ch.changed] == ["wheel_l.hub_diameter", "wheel_r.hub_diameter"]
    assert [r["screw"] for r in ch.result.joints if r.get("press_on")] == [f"ISO 4026 {screw}"] * 2
    # 6 − 2 = 4 mm of hub is under 1.5 × 3 mm of thread: the screw is there, but it is not counted as a hold
    assert _check(ch.result)["status"] == ("pass" if held else "warn")
    assert _check(ch.result, "fasteners")["status"] == ("pass" if held else "warn")


def test_a_hub_too_thin_for_any_set_screw_is_refused():
    ch = apply_change(examples.robot_chassis(), [{"part": "wheel_l", "param": "hub_diameter", "value": 9}], check_for_change)
    assert not ch.ok and "too little for the shortest M3 set screw (3 mm)" in " ".join(ch.errors)


def test_a_wheel_too_small_for_the_key_is_reported():
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p["id"].startswith("wheel"):
            p["params"]["rim_thickness"] = 24                              # rim from 21: 13 mm past the hub, the key needs 14
    for j in s["joints"]:
        j.pop("access", None)                                              # with a hole in the rim the long arm goes straight in
    f = _check(assemble(s), "fasteners")
    assert f["status"] == "warn" and "the short arm of a 1.5 mm L-key is 14 mm" in f["detail"]


def test_a_set_screw_turned_off_the_flat_rests_on_the_round_and_says_so():
    s = examples.robot_chassis()
    next(j for j in s["joints"] if j["kind"] == "set_screw")["angle"] = 180
    b = assemble(s)
    r = next(r for r in b.joints if r.get("press_on"))
    assert r["seat_mm"] == pytest.approx(2.5) and r["tip_on_flat_mm2"] == 0 and r["pressed"]
    assert "wheel_l's set screw presses on the round of the shaft, not on its flat" in _check(b, "coupling")["detail"]


def test_a_motor_without_a_flat_is_refused_by_name_and_its_own_base_is_only_clamped():
    ch = apply_change(examples.robot_chassis(), [{"part": m, "hardware": "nema17"} for m in ("motor_l", "motor_r")], check_for_change)
    assert not ch.ok and "no shaft_flat_across is on record for the NEMA 17 stepper motor" in ch.errors[0]
    b = assemble(examples.robot_chassis("nema17"))                        # round bores: no shoulder either way
    assert all(w["clamped"] for pid in ("wheel_l", "wheel_r") for w in _ways(b, pid).values())
    assert len(b.retention) == 2 and _check(b)["status"] == "pass"
    assert _check(b, "coupling")["status"] == "warn" and "only friction under that tip" in _check(b, "coupling")["detail"]


@pytest.mark.parametrize("change, says", [({"along": 30}, "has no shaft where"), ({"at": "wheel_l.hub_front"}, "is a face"),
                                          ({"size": "M16"}, "ISO 4026 data"), ({"onto": "ghost"}, "not a part"),
                                          ({"along": "wheel_l.ghost"}, "The place of the joint")])
def test_a_set_screw_that_makes_no_sense_is_refused(change, says):
    s = examples.robot_chassis()
    next(j for j in s["joints"] if j["kind"] == "set_screw").update(change)
    with pytest.raises(SystemError_) as e:
        assemble(s)
    assert says in " ".join(e.value.errors)


def test_joints_must_be_complete():
    for bad in ({"kind": "set_screw", "at": "a.bore", "into": "a", "size": "M3"}, {"kind": "bolt", "at": "a.top", "size": "M3", "into": "a"}):
        with pytest.raises(ValueError, match="needs"):
            SystemSpec.model_validate({"kind": "system", "parts": [{"id": "a", "template": "wheel"}], "joints": [bad]})


def test_gear_reduction_is_held_both_ways(box):
    # the bought D-shaft has no collar, so the shaft is held one way only: the check warns, and says which way is free
    assert _check(box)["status"] == "warn" and "shaft is free toward bearing_back (−z)" in _check(box)["detail"]
    assert {r["part"] for r in box.retention} == {"pinion", "shaft", "gear", "bearing_back", "bearing_front"}
    # plates 0–5 and 25–30; bearings 1–6 and 24–29; sleeve 6–11 (bearing's inner ring to the gear); gear 11–19 with its hub to 23.8
    s = _ways(box, "shaft")
    assert s["-z"]["held"] is False and s["-z"]["by"] == [] and s["-z"]["travel_mm"] is None
    assert s["+z"]["by"] == ["gear", "bearing_front", "front"] and s["+z"]["travel_mm"] == pytest.approx(0.2)
    g = _ways(box, "gear")                          # the gear is held both ways: by the sleeve behind it and the front bearing before it
    assert g["-z"]["by"] == ["sleeve", "bearing_back", "back"] and g["+z"]["by"] == ["bearing_front", "front"]
    # pinion 10–20 with its hub to 24.5; the motor shaft's flat starts at 9
    p = _ways(box, "pinion")
    assert p["+z"]["by"] == ["front"] and p["+z"]["travel_mm"] == pytest.approx(0.5)
    assert p["-z"]["by"] == ["motor"] and p["-z"]["travel_mm"] == pytest.approx(1.0)


def test_gripper_is_held_both_ways(grip):
    assert _check(grip)["status"] == "pass"
    g = _ways(grip, "gear_b")                      # moves with the finger screwed to it
    assert g["+z"]["by"] == ["bearing_front", "front"] and g["+z"]["travel_mm"] == pytest.approx(0.2)
    assert g["-z"]["by"] == ["shaft", "bearing_back", "back"]
    a = _ways(grip, "gear_a")
    assert a["-z"]["by"] == ["motor"] and a["+z"]["travel_mm"] == pytest.approx(0.5)


def test_without_the_hub_or_the_lip_the_check_says_what_is_free():
    s = examples.gear_reduction()
    s["links"] = [x for x in s["links"] if not x["set"].startswith("gear.hub")]
    for j in s["joints"]:
        if j["at"] == "bearing_back.outer":
            j["depth"] = None                       # a through seat again
    b = assemble(s)
    d = _check(b)["detail"]
    # forward the bare gear face, 19, meets the bearing at 24: 5 mm is too far; backward nothing stops the stack
    assert _check(b)["status"] == "warn" and "shaft is free" in d and "bearing_back is free" in d
    assert _ways(b, "shaft")["+z"]["travel_mm"] == pytest.approx(5.0) and _ways(b, "shaft")["-z"]["by"] == []


def test_collar_and_lip_touch_one_ring_each(box):
    p = LIBRARY["bearing_625"].props                # abutment diameters from SKF's page for the 625-2Z
    assert "SKF" in LIBRARY["bearing_625"].source and "SKF" not in LIBRARY["bearing_608"].source
    for d in (box.resolved.get("gear.hub_diameter"), box.resolved.get("sleeve.diameter")):     # hub and sleeve: 8 mm
        assert d == 8 and p["shaft_abutment_min"] <= d <= p["shaft_abutment_max"]
    seats = [r["through"][0]["lip_opening_mm"] for r in box.joints if r["kind"] == "pass" and r["at"].endswith(".outer")]
    assert len(seats) == 2 and all(p["recess_diameter"] < d <= p["housing_abutment_max"] for d in seats)


# ------------------------------------------------------------------------------ torque through the shape of the shaft
def test_the_output_gear_is_driven_by_the_flat(box):
    c = _check(box, "coupling")
    assert c["status"] == "pass" and "meets the flat of shaft" in c["detail"] and "set screw" not in c["detail"]
    assert all(t is not None and t <= 0.1 for t in box.duty["gear_free_turn_deg"])


def test_an_even_tooth_count_turns_shaft_and_gear_together():
    ch = apply_change(examples.gear_reduction(), [{"part": "gear", "param": "teeth", "value": 44}], check_for_change)
    assert ch.ok, ch.errors
    assert _check(ch.result, "coupling")["status"] == "pass" and _check(ch.result)["status"] == "warn"    # the same warning: no collar


def test_free_turn_by_hand_and_a_round_shaft_still_warns():
    # 0.1 mm of play over the flat: the flat is 1.5 from the axis, its corner 2.0 out and 1.5 up; turned by θ it reaches
    # 2 sin θ + 1.5 cos θ, and the bore's flat is at 1.6
    s = examples.gear_reduction()
    shaft = next(p for p in s["parts"] if p["id"] == "shaft")
    loose = copy.deepcopy(s)
    next(p for p in loose["parts"] if p["id"] == "shaft")["features"][0]["width"] = 2.0     # the shaft keeps its 1 mm flat
    next(p for p in loose["parts"] if p["id"] == "gear")["params"]["flat_depth"] = 0.9      # the bore's is shallower
    b = assemble(loose)
    want = next(t / 1000 for t in range(1, 10000) if 2 * math.sin(math.radians(t / 1000)) + 1.5 * math.cos(math.radians(t / 1000)) > 1.6)
    assert b.duty["gear_free_turn_deg"] == [pytest.approx(want, abs=0.1)] * 2
    # round on round: the old warning, from the measurement
    shaft["features"] = []
    next(p for p in s["parts"] if p["id"] == "gear")["params"]["bore_type"] = "round"
    r = assemble(s)
    assert gears.free_turn(r.parts["gear"], r.parts["shaft"]) == [None, None]
    assert _check(r, "coupling")["status"] == "warn" and "only friction" in _check(r, "coupling")["detail"]
