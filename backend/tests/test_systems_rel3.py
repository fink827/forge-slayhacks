"""Findings 1, 2, 3, 4, 6 and 7 of the review of [revision omitted] → [revision omitted] (REL3_REVIEW.md, 2026-12-09), with the review's
inputs, each written as a test before the code changed."""
import copy

import numpy as np

from forge.systems import architect, examples, package
from forge.systems.build import assemble
from forge.systems.frames import inverse


def _check(b, cid):
    return next(c for c in b.checks if c["id"] == cid)


def _frame(b, pid, name):
    p = b.parts[pid]
    return p.transform @ p.interfaces[name].matrix()


# ---------------------------------------------------------------- 1: a round mate exempted the whole fixed solid
def _stop_on_the_bore():
    """A hollow stop on the left wheel's (round) bore, with a 2° finger out in a tread groove at 44 to 44.8 mm."""
    s = examples.robot_chassis()
    next(p for p in s["parts"] if p["id"] == "wheel_l")["params"].update(bore_type="round", traction_grooves=4, traction_groove_width=3, traction_groove_depth=2)
    s["parts"].append({"id": "stop", "template": "custom", "material": "petg", "params": {"base_shape": "cylinder", "diameter": 5.25, "height": 5},
                       "features": [{"op": "revolve", "angle": 2, "mode": "add", "profile": [[1, 4], [44.8, 4], [44.8, 1.5], [44, 1.5], [44, 3.5], [1, 3.5]]},
                                    {"op": "hole", "diameter": 5.05}]})
    s["mates"].append({"a": "wheel_l.bore", "b": "stop.axis", "kind": "align", "offset": 5, "angle": -1})
    return s


def test_a_part_mated_round_to_a_wheel_is_still_hit_away_from_the_fit():
    b = assemble(_stop_on_the_bore())
    assert b.mates[-1]["ok"] and b.interference["clashes"] == []
    c = _check(b, "interference")
    assert c["status"] == "fail" and "wheel_l hits stop as it turns" in c["detail"]


def test_a_shaft_in_its_bore_is_still_clear():
    for s in (examples.robot_chassis(), examples.gear_reduction()):
        assert _check(assemble(s), "interference")["status"] == "pass"


# ---------------------------------------------------------------- 2: when a skid can touch
def _stepped_skids():
    """120 mm wheels; 60 × 16 mm skids 45 mm fore and aft, a 3 mm gap under the inner pads and 8 mm under the outer shelves."""
    s = examples.robot_chassis()
    for p, sign in zip(s["parts"][1:3], (1, -1)):
        p["params"] = {"length": 60, "width": 16}
        p["features"] = [{"op": "loft", "mode": "cut", "ruled": True, "sections": [{"z": z, "shape": "rect", "x": sign * 7.5, "length": 47, "width": 20} for z in (-1, 5)]}]
    for m, x in zip(s["mates"], (45, -45)):
        m["dx"] = x
    s["links"][0]["to"] = s["links"][0]["to"].replace(" - 0.5", " - 3")
    s["joints"] = s["joints"][2:]
    next(p for p in s["parts"] if p["id"] == "wheel_l")["params"]["diameter"] = 120
    return s


def _runners():
    """Stock wheels; flat 48 × 16 mm runners 51 mm fore and aft with 5 mm under them: their outer ends touch before 5°."""
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p["id"].startswith("skid"):
            p["params"] = {"length": 48, "width": 16}
    for m, x in zip(s["mates"], (51, -51)):
        m["dx"] = x
    next(x for x in s["links"] if x["set"] == "skid_front.height")["to"] = s["links"][0]["to"].replace(" - 0.5", " - 5")
    return s


def test_a_skid_whose_nearest_point_needs_more_than_5_degrees_is_left_out():
    c = _check(assemble(_stepped_skids()), "stability")
    assert c["status"] == "unknown" and "more than 5°" in c["detail"]


def test_a_skid_whose_outer_end_touches_within_5_degrees_counts():
    b = assemble(_runners())
    c = _check(b, "stability")
    assert c["status"] != "unknown" and "more than 5°" not in c["detail"]
    # the outer end, 75 mm from the axle and 5 mm up, the axle 45 mm up: 45 − 40 cos θ − 75 sin θ = 0 at θ = 3.9°
    assert {r["part"]: round(r["touch_deg"], 1) for r in b.duty["ground"]["supports"]} == {"skid_front": 3.9, "skid_rear": 3.9}


def test_the_stock_skids_are_as_before():
    b = assemble(examples.robot_chassis())
    assert _check(b, "stability")["status"] == "pass" and round(b.duty["stability"]["tip_angle_deg"], 1) == 47.3


# ---------------------------------------------------------------- 3: a thin slice along the axis
def test_a_block_a_hair_into_the_wheels_side_is_hit():
    s = examples.robot_chassis()
    next(p for p in s["parts"] if p["id"] == "wheel_l")["params"].update(traction_grooves=4, traction_groove_width=3, traction_groove_depth=2)
    b = assemble(s)
    at = inverse(_frame(b, "deck", "top")) @ _frame(b, "wheel_l", "bore") @ [44.5, 0, 7.985, 1]     # 0.015 mm inside its face
    s["parts"].append({"id": "stop", "template": "custom", "material": "petg", "params": {"length": 1, "width": 1, "height": 1}})
    s["mates"].append({"a": "deck.top", "b": "stop.bottom", "kind": "align", "dx": float(at[0]), "dy": float(at[1]), "offset": float(at[2] - 0.5)})
    c = _check(assemble(s), "interference")
    assert c["status"] == "fail" and "wheel_l hits stop" in c["detail"]


# ---------------------------------------------------------------- 4: the order of two round mates
def _plate(angles, part=None):
    parts = [{"id": "base", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 4, "height": 10}},
             part or {"id": "plate", "template": "mounting_plate", "params": {"length": 80, "width": 40, "thickness": 2, "center_hole_diameter": 4.2,
                                                                            "corner_holes": False, "corner_radius": 0}},
             {"id": "stop", "template": "custom", "params": {"length": 2, "width": 2, "height": 2}}]
    iface = "center" if part is None else "axis"
    mates = [{"a": "base.top", "b": "stop.bottom", "kind": "align", "dx": 30, "offset": -2}]
    mates += [{"a": "base.axis", "b": f"{parts[1]['id']}.{iface}", "kind": "align", "angle": a, "offset": 8} for a in angles]
    return assemble({"parts": parts, "mates": mates})


def test_two_round_mates_that_turn_a_part_differently_conflict_in_either_order():
    for angles in ((0, 90), (90, 0)):
        b = _plate(angles)
        assert [m["ok"] for m in b.mates] == [True, True, False] and _check(b, "mates") in b.failing
        assert "turned 90° from where another mate placed it" in b.mates[-1]["detail"]


def test_two_round_mates_that_agree_or_turn_a_round_part_do_not():
    assert all(m["ok"] for m in _plate((90, 90)).mates)
    ring = {"id": "ring", "template": "custom", "params": {"base_shape": "cylinder", "diameter": 20, "height": 2},
            "features": [{"op": "hole", "diameter": 4.2}]}
    assert all(m["ok"] for m in _plate((0, 90), ring).mates)


# ---------------------------------------------------------------- 6: what blocks the key and what only the thread former
def _guard_beside_the_key():
    s = examples.robot_chassis()
    b = assemble(s)
    r = next(j for j in b.joints if j.get("press_on") == "motor_l")
    at = inverse(_frame(b, "deck", "top")) @ np.array(r["frame"]) @ [2.25, 0, r["access_to_mm"] + 2, 1]
    s["parts"].append({"id": "guard", "template": "custom", "material": "petg", "params": {"length": 1, "width": 1, "height": 1}})
    s["mates"].append({"a": "deck.top", "b": "guard.bottom", "kind": "align", "dx": float(at[0]), "dy": float(at[1]), "offset": float(at[2] - 0.5)})
    return assemble(s)


def test_a_part_only_in_the_thread_formers_way_is_no_obstacle():
    """The thread is cut in the wheel by itself, before it goes on its shaft, so the guard is not there yet; the key
    passes it."""
    b = _guard_beside_the_key()
    r = next(j for j in b.joints if j.get("press_on") == "motor_l")
    assert r["key_blocked_ids"] == [] and r["former_blocked_by"] == []
    assert _check(b, "fasteners")["status"] == "pass"
    step = next(x for x in package._assembly_md(b, package.bom(b)).splitlines() if "Left wheel set screw" in x)
    assert "take off" not in step


def test_a_guard_on_the_keys_axis_is_still_named():
    b = _guard_beside_the_key()
    s = b.resolved.spec.model_dump()
    m = s["mates"][-1]
    r = next(j for j in b.joints if j.get("press_on") == "motor_l")
    off = inverse(_frame(b, "deck", "top"))[:3, :3] @ np.array(r["frame"])[:3, 0] * 2.25        # back onto the axis
    m.update(dx=m["dx"] - float(off[0]), dy=m["dy"] - float(off[1]), offset=m["offset"] - float(off[2]))
    c = _check(assemble(s), "fasteners")
    assert c["status"] == "warn" and "guard is in the straight way in for the key" in c["detail"] and "guard" in c["parts"]


# ---------------------------------------------------------------- 7: joint offsets a set screw does not take
def test_the_architect_rules_scope_joint_offsets():
    text = " ".join(architect.RULES.split())
    assert ("For bolt and pass joints, `dx`, `dy` move a joint along its interface's x and y and `reverse` flips the interface's z; "
            "a set_screw ignores them and is placed by `along` and `angle`.") in text


def test_offsets_on_a_set_screw_are_reported():
    s = examples.robot_chassis()
    next(j for j in s["joints"] if j["kind"] == "set_screw").update(dx=1, dy=2, reverse=True)
    c = _check(assemble(s), "fasteners")
    assert c["status"] == "warn" and "dx, dy and reverse do not move a set screw" in c["detail"]
    clean = copy.deepcopy(examples.robot_chassis())
    assert _check(assemble(clean), "fasteners")["status"] == "pass"
