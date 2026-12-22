"""Clamp-stack continuity along every screw: the rule is described in the code (forge/systems/joints.py).

tests/test_systems_stack.py pins the rule itself (2026-12-08). This file pins what the review of 2026-12-11
added: the tolerance at its edge and the area that is reported there, a loose layer that a bridge beside the
screw used to excuse, the joints the rule has to hold for (a counterbored head, a washer, a made nut, a tapped
hole in purchased hardware), every built-in example, the two ways a change is made, and what the architect's
model is told.
"""
import copy
import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_systems_stack import bolt, box, on, rod, run, standoff, system

from forge.api import app
from forge.systems import architect, examples, repair, view
from forge.systems.build import assemble, frames
from forge.systems.spec import SystemSpec

SEAT = math.pi / 4 * (9 ** 2 - 3.4 ** 2)      # what an M3 clearance hole leaves of a Ø9 spacer's end: 54.54 mm²


def table(lift, spacers=4):
    """A plate over a base on four Ø9 spacers 20 mm long, a screw through the plate into each: the plate `lift` mm
    clear of them. With 12 this is the design the architect's held-out run got accepted on 2026-12-08."""
    at = [(-30, -20), (30, -20), (-30, 20), (30, 20)][:spacers]
    return {"kind": "system", "name": "Table", "ground": "base",
            "parts": [box("base", 80, 60, 6), box("plate", 80, 60, 4),
                      *[rod(f"spacer_{i}", 9, 20) for i in range(1, spacers + 1)]],
            "mates": [on("base.top", "plate.bottom", 20 + lift),
                      *[on("base.top", f"spacer_{i}.bottom", dx=x, dy=y) for i, (x, y) in enumerate(at, start=1)]],
            "joints": [{"kind": "bolt", "at": f"spacer_{i}.top", "size": "M3", "through": ["plate"], "into": f"spacer_{i}",
                        "title": f"Plate screw {i}"} for i in range(1, spacers + 1)]}


def fasteners(built):
    return next(c for c in built.checks if c["id"] == "fasteners")


# ------------------------------------------------------------------ the case this was asked for
def test_a_plate_floating_over_its_spacers_fails_and_the_same_plate_on_them_passes():
    built = assemble(SystemSpec(**table(12)))
    check = fasteners(built)
    assert check["status"] == "fail" and check in built.failing
    rows = [r for r in built.joints if r["kind"] == "bolt"]
    assert len(rows) == 4 and not any(r["ok"] for r in rows)
    # in plain words: how far, which two parts, and what that means for the screw
    assert "Plate screw 1: 12.00 mm gap under plate: plate and spacer_1 do not touch, so this screw holds nothing tight" in check["detail"]
    assert {"plate", "spacer_1", "spacer_2", "spacer_3", "spacer_4"} <= set(check["parts"])
    assert all(r["open"] == [{"upper": "plate", "lower": f"spacer_{i}", "gap_mm": pytest.approx(12)}] for i, r in enumerate(rows, start=1))

    built = assemble(SystemSpec(**table(0)))
    assert fasteners(built)["status"] == "pass" and not built.failing
    rows = [r for r in built.joints if r["kind"] == "bolt"]
    assert all(r["ok"] and "open" not in r and r["contacts"][0]["area_mm2"] == pytest.approx(SEAT, rel=0.01) for r in rows)


# ------------------------------------------------------------------ the tolerance
@pytest.mark.parametrize("gap", [0.0, 0.01, 0.015, 0.019, 0.0199])
def test_under_the_tolerance_is_contact_and_the_whole_seat_is_reported(gap):
    """A gap below 0.02 mm is closed by the screw. The area used to shrink with the gap (half of it at 0.01 mm), so a
    seat near the tolerance was reported as a sliver and warned about."""
    _, check, row = run(standoff(gap))
    assert check["status"] == "pass" and row["ok"] and row["notes"] == []
    assert row["contacts"] == [{"upper": "plate", "lower": "spacer", "area_mm2": pytest.approx(SEAT, rel=0.01)}]


@pytest.mark.parametrize("gap", [0.02, 0.0201, 0.021, 0.05, 0.1])
def test_from_the_tolerance_up_is_a_gap(gap):
    built, check, row = run(standoff(gap))
    assert check["status"] == "fail" and not row["ok"] and row["contacts"] == [] and check in built.failing
    assert row["open"][0]["gap_mm"] == pytest.approx(gap, abs=1e-6)


# ------------------------------------------------------------------ a bridge excuses only what it reaches
def test_a_spacer_beside_the_screw_does_not_excuse_a_loose_shim_under_it():
    """The cover stands on a spacer beside the screw, 3 mm over a shim that lies on the base under the head. The
    bridge reaches the base, not the shim: nothing presses on the shim."""
    def stack(cover_at):
        return system([box("base", 60, 40, 12), box("shim", 20, 20, 2), rod("spacer", 9, 5), box("cover", 60, 40, 3)],
                      [on("base.top", "shim.bottom"), on("base.top", "spacer.bottom", dx=22), on("base.top", "cover.bottom", cover_at)],
                      [bolt("base.top", ["shim", "cover"], "base")])
    _, check, row = run(stack(5))
    assert check["status"] == "fail" and not row["ok"]
    assert "nothing presses on shim" in check["detail"]


# ------------------------------------------------------------------ the joints FORGE can write
def counterbored(lift):
    """A Ø7 counterbore 3 mm deep in a 6 mm lid: the head sits on its floor."""
    lid = box("lid", 40, 40, 6, features=[{"op": "revolve", "mode": "cut", "profile": [[0, 3], [3.5, 3], [3.5, 6], [0, 6]]}])
    return system([box("base", 40, 40, 12), lid], [on("base.top", "lid.bottom", lift)], [bolt("base.top", ["lid"], "base")])


def test_a_counterbored_head_clamps_from_the_floor_of_its_counterbore():
    _, check, row = run(counterbored(0))
    assert check["status"] == "pass" and row["clamp_mm"] == pytest.approx(3)      # not the lid's 6 mm
    assert [(c["upper"], c["lower"]) for c in row["contacts"]] == [("lid", "base")]
    _, check, row = run(counterbored(1))
    assert check["status"] == "fail" and "1.00 mm gap under lid: lid and base do not touch" in check["detail"]


def washered(lift):
    """FORGE has no purchased washers: a made Ø7 ring 0.5 mm thick under the head stands in for one."""
    return system([box("base", 40, 40, 12), box("plate", 40, 40, 4), rod("washer", 7, 0.5)],
                  [on("base.top", "plate.bottom"), on("plate.top", "washer.bottom", lift)],
                  [bolt("base.top", ["plate", "washer"], "base")])


def test_a_washer_is_one_more_layer_that_must_touch():
    _, check, row = run(washered(0))
    assert check["status"] == "pass" and row["clamp_mm"] == pytest.approx(4.5)
    assert [(c["upper"], c["lower"]) for c in row["contacts"]] == [("plate", "base"), ("washer", "plate")]
    _, check, row = run(washered(0.5))
    assert check["status"] == "fail" and "0.50 mm gap under washer: washer and plate do not touch" in check["detail"]


def nutted(drop, apart=0.0):
    """FORGE has no purchased nuts: a made block the screw threads into, under two plates, stands in for one."""
    return system([box("lower", 40, 40, 4), box("upper", 40, 40, 4), box("nut", 10, 10, 6)],
                  [on("lower.top", "upper.bottom", apart), on("lower.bottom", "nut.top", drop)],
                  [bolt("nut.top", ["lower", "upper"], "nut")])


def test_a_nut_must_sit_against_the_last_plate_and_the_plates_on_each_other():
    _, check, row = run(nutted(0))
    assert row["ok"] and [(c["upper"], c["lower"]) for c in row["contacts"]] == [("lower", "nut"), ("upper", "lower")]
    assert not [n for n in row["notes"] if "gap" in n or "rests" in n or "presses" in n]
    _, check, row = run(nutted(1))
    assert check["status"] == "fail" and "1.00 mm gap under lower: lower and nut do not touch" in check["detail"]
    _, check, row = run(nutted(0, apart=1))
    assert check["status"] == "fail" and "1.00 mm gap under upper: upper and lower do not touch" in check["detail"]


def test_a_tapped_hole_in_purchased_hardware_needs_the_clamped_part_on_its_face():
    s = examples.motor_stand()
    s["mates"][1]["offset"] = 2          # the motor 2 mm off the bracket it is screwed to
    built = assemble(SystemSpec(**s))
    check = fasteners(built)
    assert check["status"] == "fail" and check in built.failing
    assert "Motor screw 1: 2.00 mm gap under bracket: bracket and motor do not touch" in check["detail"]
    bolts = [r for r in built.joints if r["kind"] == "bolt" and r["stack"]]
    motor = [r for r in bolts if r["title"].startswith("Motor screw")]
    rest = [r for r in bolts if r not in motor]
    assert len(bolts) == 6 and motor and rest, [r["title"] for r in bolts]
    assert not any(r["ok"] for r in motor) and all(r["ok"] for r in rest)      # only the screws into the motor


# ------------------------------------------------------------------ the built-in examples
@pytest.mark.parametrize("make, screws", [(examples.motor_stand, 6), (examples.robot_chassis, 14),
                                          (examples.gear_reduction, 12), (examples.gripper, 16)])
def test_every_headed_screw_of_a_built_in_example_clamps_parts_that_touch(make, screws):
    built = assemble(SystemSpec(**make()))
    assert fasteners(built)["status"] == "pass", fasteners(built)["detail"]
    rows = [r for r in built.joints if r["kind"] == "bolt" and r["stack"]]
    assert len(rows) == screws
    for r in rows:
        assert r["ok"] and "open" not in r and not r["notes"], r["title"]
        # one layer under each head, on the part with the thread, on at least half the ring under the head
        base = r["into"] or r["at"].split(".")[0]
        assert [(c["upper"], c["lower"]) for c in r["contacts"]] == [(r["stack"][0]["part"], base)], r["title"]
        assert r["contacts"][0]["area_mm2"] >= 50, r["title"]
    # the placement the advice tries its edits on (no solid built) is the placement of the build itself
    placed = frames(make())
    assert set(placed) == {p["id"] for p in make()["parts"]}      # the build adds its screws to these
    for pid, p in placed.items():
        assert np.allclose(p.transform, built.parts[pid].transform, atol=1e-9), pid
        assert p.placed_by == built.parts[pid].placed_by and set(p.interfaces) == set(built.parts[pid].interfaces), pid


# ------------------------------------------------------------------ a change that opens a gap is refused
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_change_system_refuses_a_change_that_opens_a_gap_and_says_why(client):
    def change(edits):
        r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "change_system", "arguments": {"spec": standoff(0).model_dump(), "edits": edits}}})
        assert r.status_code == 200, r.text
        return r.json()["result"]["isError"], json.loads(r.json()["result"]["content"][0]["text"])

    err, d = change([{"part": "spacer", "param": "height", "value": 18}])
    said = json.dumps(d)
    assert err and "Fasteners" in said and "2.00 mm gap under plate: plate and spacer do not touch" in said
    err, d = change([{"part": "plate", "param": "height", "value": 5}])      # a change that opens none goes through
    assert not err, d


def test_the_systems_page_refuses_the_same_change():
    """view.change_view is the job the Systems page runs for an edit."""
    d = view.change_view(standoff(0).model_dump(), [{"part": "spacer", "param": "height", "value": 18}])
    assert d["ok"] is False and d["build"] is None and {"plate", "spacer"} <= set(d["error_parts"])
    assert any("2.00 mm gap under plate: plate and spacer do not touch" in e for e in d["errors"])


# ------------------------------------------------------------------ what the architect's model is told
def test_the_advice_for_a_floating_plate_names_the_number_and_following_it_works():
    s = table(12)
    lines = repair.advice(view.build_view(copy.deepcopy(s)))
    (line,) = [x for x in lines if "plate" in x]
    assert line.startswith("plate is 12.00 mm clear of spacer_1, spacer_2, spacer_3 and spacer_4 along their screws")
    assert "set `offset` of the mate base.top → plate.bottom to 20 (now 32)" in line
    assert "make spacer_1.height, spacer_2.height, spacer_3.height and spacer_4.height 32 (now 20)" in line
    lowered = copy.deepcopy(s)
    lowered["mates"][0]["offset"] = 20
    assert architect.judge(view.build_view(lowered)) == []
    longer = copy.deepcopy(s)
    for p in longer["parts"][2:]:
        p["params"]["height"] = 32
    assert architect.judge(view.build_view(longer)) == []


def test_the_advice_does_not_offer_a_length_the_plate_would_follow():
    """The plate is placed by the spacer's own height plus 12: a longer spacer lifts the plate with it."""
    s = table(0, spacers=1)
    s["mates"][0]["offset"] = "spacer_1.height + 12"
    (line,) = repair.advice(view.build_view(s))
    assert "Add -12 to `offset` of the mate base.top → plate.bottom (now 'spacer_1.height + 12')" in line
    assert "spacer_1.height 32" not in line


def test_a_floating_proposal_goes_back_with_the_advice_and_is_not_accepted():
    seen = []

    def chat(messages):
        seen.append(copy.deepcopy(messages))
        return json.dumps({"spec": table(12 if len(seen) == 1 else 0), "notes": ["a table"]}), 1000

    def verify(spec):
        return view.build_view(copy.deepcopy(spec)), []

    out = architect.design(chat, "a plate on four 20 mm spacers over a base", verify)
    assert [(a["ok"], a["built"]) for a in out["attempts"]] == [(False, True), (True, True)] and out["ok"]
    assert any("12.00 mm gap under plate" in p for p in out["attempts"][0]["problems"])
    assert "set `offset` of the mate base.top → plate.bottom to 20 (now 32)" in seen[1][-1]["content"]


# ------------------------------------------------------------------ found by the review of the branch, 2026-12-11
@pytest.mark.parametrize("first", ["tall", "short"])
def test_two_bridges_read_the_same_whichever_post_is_listed_first(first):
    """The cover is 3 mm over a shim on the base. A 5 mm post stands on the base and a 3 mm post on the shim, both
    beside the screw, both under the cover: the shim is pressed through the short post. The search used to stop at
    the first post it found, so with the tall one listed first the shim was called loose and the build failed."""
    posts = [box("tall", 4, 4, 5), box("short", 4, 4, 3)]
    _, check, row = run(system(
        [box("base", 60, 40, 12), box("shim", 20, 20, 2), *(posts if first == "tall" else posts[::-1]), box("cover", 60, 40, 3)],
        [on("base.top", "shim.bottom"), on("base.top", "tall.bottom", dx=22), on("shim.top", "short.bottom", dx=7),
         on("base.top", "cover.bottom", 5)],
        [bolt("base.top", ["shim", "cover"], "base")]))
    assert check["status"] == "warn" and row["ok"], check["detail"]
    assert row["notes"] == ["3.00 mm gap under cover, filled beside the screw by short and tall: tightening it bends cover"]


def test_the_advice_does_not_offer_a_length_the_plate_follows_through_another_part():
    """The plate is placed from an arm that stands on the spacer's top: a longer spacer lifts the arm, and the plate
    with it, so the gap stays. Only the offset closes it."""
    s = table(0, spacers=1)
    s["parts"].append(box("arm", 4, 4, 6))
    s["mates"][0] = on("arm.top", "plate.bottom", 6, dx=-12)
    s["mates"].append(on("spacer_1.top", "arm.bottom", dx=12))
    (line,) = [x for x in repair.advice(view.build_view(copy.deepcopy(s))) if "clear of" in x]
    assert line == ("plate is 12.00 mm clear of spacer_1 along its screw, and a screw holds only parts that touch. "
                    "Set `offset` of the mate arm.top → plate.bottom to -6 (now 6).")
    s["mates"][0]["offset"] = -6
    assert next(c for c in view.build_view(s)["checks"] if c["id"] == "fasteners")["status"] != "fail"


def test_a_seat_too_small_to_count_is_reported_with_its_area_and_the_least_that_counts():
    """A Ø3.45 spacer under the plate's Ø3.4 hole, level with it: 0.27 mm² of it is under the plate, and contact
    starts at 0.5 mm². That is a failure, as before, but it is not "nothing"."""
    s = standoff(0)
    s.parts[1].params["diameter"] = 3.45
    area = math.pi / 4 * (3.45 ** 2 - 3.4 ** 2)
    built, check, row = run(s)
    assert check["status"] == "fail" and not row["ok"] and check in built.failing
    assert row["notes"] == ["only 0.27 mm² of plate rests on spacer round the screw, and less than 0.5 mm² does not count "
                            "as touching, so this screw holds nothing tight"]
    assert row["open"] == [{"upper": "plate", "lower": "spacer", "gap_mm": 0.0, "area_mm2": pytest.approx(area, rel=0.02)}]
    (line,) = [x for x in repair.advice(view.build_view(s.model_dump())) if "plate" in x]
    assert line == ("plate rests on spacer on only 0.27 mm² round the screw, and less than 0.5 mm² does not count as touching: "
                    "make spacer wider round the screw's clearance hole, or move the joint.")
