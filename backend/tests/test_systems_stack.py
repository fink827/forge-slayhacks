"""A screw clamps only what touches: from its head, through every part of its stack, to its thread.

The unsafe pass this closes (docs/evidence/systems/ARCHITECT.md, `held_three_plates`): a plate 12 mm clear of
the spacer it was screwed to was accepted with a warning.
"""
import pytest

from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change
from forge.systems.spec import SystemSpec


def box(pid, x, y, z, **kw):
    return {"id": pid, "template": "custom", "material": "petg", "params": {"base_shape": "box", "length": x, "width": y, "height": z}, **kw}


def rod(pid, d, z, **kw):
    return {"id": pid, "template": "custom", "material": "petg", "params": {"base_shape": "cylinder", "diameter": d, "height": z}, **kw}


def on(a, b, offset=0.0, **kw):
    return {"a": a, "b": b, "kind": "against", "offset": offset, **kw}


def system(parts, mates, joints):
    return SystemSpec(name="Stack", ground=parts[0]["id"], parts=parts, mates=mates, joints=joints)


def bolt(at, through, into, **kw):
    return {"kind": "bolt", "at": at, "size": "M3", "through": through, "into": into, "title": "The screw", **kw}


def run(spec):
    built = assemble(spec)
    return built, next(c for c in built.checks if c["id"] == "fasteners"), next(r for r in built.joints if r["title"] == "The screw")


def standoff(gap):
    """A plate over a base, on one spacer, `gap` mm clear of it."""
    return system([box("base", 40, 40, 6), rod("spacer", 9, 20), box("plate", 40, 40, 4)],
                  [on("base.top", "spacer.bottom"), on("base.top", "plate.bottom", 20 + gap)],
                  [bolt("spacer.top", ["plate"], "spacer")])


def test_a_plate_floating_over_its_spacer_fails_and_is_not_held():
    built, check, row = run(standoff(12))
    assert check["status"] == "fail" and not row["ok"]
    assert "12.00 mm gap under plate" in check["detail"]
    assert check in built.failing                     # so a change that leads here is refused
    assert {"plate", "spacer"} <= set(check["parts"])


@pytest.mark.parametrize("gap", [0.0, 0.5])
def test_contact_passes_and_half_a_millimetre_does_not(gap):
    _, check, row = run(standoff(gap))
    assert check["status"] == ("fail" if gap else "pass")
    if not gap:
        # what the plate's clearance hole leaves of the spacer's end: pi/4 (9² − 3.4²)
        assert row["contacts"] == [{"upper": "plate", "lower": "spacer", "area_mm2": pytest.approx(54.54, rel=0.01)}]


def test_a_change_that_lifts_the_plate_is_refused():
    spec = standoff(0)
    res = apply_change(spec, [{"part": "spacer", "param": "height", "value": 18}], check_for_change)
    assert not res.ok and "2.00 mm gap under plate" in res.errors[0]


def test_a_gap_between_two_clamped_parts_fails():
    _, check, row = run(system([box("base", 30, 30, 12), box("shim", 20, 20, 2), box("cover", 30, 30, 3)],
                               [on("base.top", "shim.bottom"), on("base.top", "cover.bottom", 3)],
                               [bolt("base.top", ["shim", "cover"], "base")]))
    assert check["status"] == "fail" and "1.00 mm gap under cover" in check["detail"]


def test_ends_that_meet_in_height_but_not_in_area_do_not_touch():
    """A Ø3.2 post ends level with the plate's underside, in the middle of the plate's Ø3.4 hole."""
    _, check, row = run(system([rod("post", 3.2, 12), box("plate", 30, 30, 4)], [on("post.top", "plate.bottom")],
                               [bolt("post.top", ["plate"], "post")]))
    assert check["status"] == "fail" and "nothing of plate rests on post" in check["detail"]


def test_a_relief_round_the_screw_is_a_warning():
    """Deliberate and common: the lid is cut 0.3 mm back round the screw, so it seats on its outer area."""
    lid = box("lid", 40, 40, 4, features=[{"op": "revolve", "mode": "cut", "profile": [[0, 0], [8, 0], [8, 0.3], [0, 0.3]]}])
    _, check, row = run(system([box("base", 40, 40, 12), lid], [on("base.top", "lid.bottom")], [bolt("base.top", ["lid"], "base")]))
    assert check["status"] == "warn" and row["ok"]
    assert "lid rests on base only further than 5.5 mm from the screw" in check["detail"]


def test_a_spacer_beside_the_screw_carries_the_clamp_and_is_a_warning():
    parts = [box("base", 60, 40, 12), rod("spacer", 9, 10), box("plate", 60, 40, 4)]
    mates = [on("base.top", "spacer.bottom", dx=10), on("base.top", "plate.bottom", 10)]
    _, check, row = run(system(parts, mates, [bolt("base.top", ["plate"], "base")]))
    assert check["status"] == "warn" and row["ok"] and "spacer" in check["detail"]
    parts[1]["params"]["height"] = 9
    _, check, _ = run(system(parts, mates, [bolt("base.top", ["plate"], "base")]))
    assert check["status"] == "fail" and "10.00 mm gap under plate" in check["detail"]


def test_one_short_spacer_is_not_excused_by_the_others():
    """The plate stands on spacer b and the base carries both, but nothing is between the plate and a."""
    _, check, _ = run(system([box("base", 60, 40, 6), rod("a", 9, 19), rod("b", 9, 20), box("plate", 60, 40, 4)],
                             [on("base.top", "a.bottom", dx=-20), on("base.top", "b.bottom", dx=20), on("base.top", "plate.bottom", 20)],
                             [bolt("a.top", ["plate"], "a")]))
    assert check["status"] == "fail" and "1.00 mm gap under plate" in check["detail"]


def test_two_halves_side_by_side_must_both_rest():
    def halves(lift):
        return system([box("base", 60, 30, 12), box("left", 30, 30, 4), box("right", 30, 30, 4 - lift)],
                      [on("base.top", "left.bottom", dx=-15), on("base.top", "right.bottom", lift, dx=15)],
                      [bolt("base.top", ["left", "right"], "base")])
    assert run(halves(0))[1]["status"] == "pass"
    _, check, _ = run(halves(1))
    assert check["status"] == "fail" and "right" in check["detail"]


def test_a_round_underside_touches_along_a_line():
    """No two flat faces meet, and it is a real clamp: reported as little contact, never as none. A Ø20 underside
    pushed 0.02 mm into a flat leaves a segment 2 √(2 · 10 · 0.02) = 1.265 mm wide and 2/3 of 0.02 mm deep on average, over
    11 − 3.4 mm of length near the screw: 2/3 · 1.265 · 7.6 = 6.4 mm²."""
    bar = box("bar", 60, 20, 10, features=[{"op": "sweep", "mode": "add", "profile": "circle", "diameter": 20, "path": [[-30, 0, 0], [30, 0, 0]]}])
    _, check, row = run(system([box("base", 60, 40, 12), bar], [on("base.top", "bar.bottom", 10)], [bolt("base.top", ["bar"], "base")]))
    assert row["contacts"][0]["area_mm2"] == pytest.approx(6.4, abs=0.1)
    assert row["ok"] and check["status"] == "warn" and "6.4 mm² of bar rests on base near the screw" in check["detail"]


def test_the_jaws_of_a_split_clamp_need_not_touch():
    """One part on both sides of its own 2 mm slot: closing the slot is what the screw is for. The joint is
    placed from a block beside the clamp, whose top is level with the lower jaw."""
    slot = {"op": "sweep", "mode": "cut", "profile": "rect", "width": 40, "height": 2, "path": [[0, 0, 11], [20, 0, 11]]}
    _, check, row = run(system([box("base", 120, 40, 5), box("clamp", 30, 30, 20, features=[slot]), box("block", 20, 20, 10)],
                               [on("base.top", "clamp.bottom"), on("base.top", "block.bottom", dx=40)],
                               [bolt("block.top", ["clamp"], "clamp", dx=-32)]))
    assert row["ok"] and row["contacts"] == [] and not [n for n in row["notes"] if "rests" in n or "gap" in n]
    # the clearance hole used to bite 0.01 mm into the lower jaw's thread, which is exactly the play the check allows:
    # 9.99 mm passed on a Mac and failed on Linux, by the last digit of a double (GitHub's run of 2026-12-16)
    assert row["thread_measured_mm"] == pytest.approx(10.0, abs=1e-6) and row["notes"] == []


def test_the_shipped_examples_touch_everywhere():
    from forge.systems import examples

    for make in (examples.robot_chassis, examples.gear_reduction):
        built = assemble(SystemSpec(**make()))
        check = next(c for c in built.checks if c["id"] == "fasteners")
        assert check["status"] == "pass", check["detail"]
        rows = [r for r in built.joints if r["kind"] == "bolt" and r["stack"]]
        assert rows and all(len(r["contacts"]) == len(r["stack"]) for r in rows)
