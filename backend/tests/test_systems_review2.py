"""The six findings of the second systems review (2026-12-08), each written as a test before the code changed."""
import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest

from forge import fasteners
from forge.systems import examples, part_sheets, printing, retention, strength
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec


# ---------------------------------------------------------------- 1: the same motor counted twice
@pytest.mark.parametrize("drives", [
    [("motor_l", "wheel_l"), ("motor_r", "wheel_r")] * 3,
    [("motor_l", "wheel_l"), ("motor_l", "wheel_r")],
    [("motor_l", "wheel_l"), ("motor_r", "wheel_l")]])
def test_a_motor_or_wheel_drives_once(drives):
    """Since the release review (test_systems_rel2.py) a failed check, not a refusal, so a system saved before still opens."""
    s = examples.robot_chassis()
    s["duty"]["drives"] = [{"motor": m, "wheel": w} for m, w in drives]
    c = next(c for c in assemble(SystemSpec(**s)).checks if c["id"] == "drive")
    assert c["status"] == "fail" and c["gate"] and "more than one drive" in c["detail"]


# ---------------------------------------------------------------- 2: feet on the ground nobody declared
def _level(supports: list[str]):
    """The robot base with both skids touching the ground, and these declared."""
    s = examples.robot_chassis()
    for x in s["links"]:
        if x["set"] == "skid_front.height":          # the rear one follows it
            x["to"] = x["to"].removesuffix(" - 0.5")
    s["duty"]["supports"] = supports
    return assemble(s)


def test_undeclared_feet_on_the_ground_leave_the_deck_and_bracket_loads_unknown():
    b = _level([])
    for derive in (lambda: strength.base_case(b, "deck"), lambda: strength.derive(b, "bracket_l")):
        with pytest.raises(strength.NotDerivable, match="skid_front.*touch"):
            derive()


def test_a_skid_clear_of_the_ground_changes_nothing():
    b = assemble(examples.robot_chassis())
    assert strength.base_case(b, "deck")["cases"]


# ---------------------------------------------------------------- 3: a set screw touching only with its side
def _press(block: cq.Shape) -> dict:
    """An M3×6 at the origin, its tip at z = 0 pointing down, and a block as the part it should press on."""
    screw = SimpleNamespace(world=[SimpleNamespace(shape=fasteners.set_screw("M3", 6))], transform=np.eye(4))
    onto = SimpleNamespace(world=[SimpleNamespace(shape=block)], transform=np.eye(4))
    r = {"press_on": "shaft", "screw_id": "s", "into": "hub", "ok": True, "notes": [], "meets_minimum": True}
    retention.press({"s": screw, "shaft": onto}, [r])
    return r


def test_only_the_tip_of_a_set_screw_presses():
    side = _press(cq.Workplane("XY", origin=(1.49 + 0.25, 0, 3)).box(0.5, 0.5, 0.5).val())
    assert not side["pressed"] and not side["ok"] and side["notes"]
    under = lambda z: _press(cq.Workplane("XY", origin=(0, 0, z - 1)).box(5, 5, 2).val())  # noqa: E731
    assert under(0)["pressed"] and under(0)["tip_on_flat_mm2"] == pytest.approx(math.pi)
    short = under(-0.4)
    assert not short["pressed"] and short["tip_gap_mm"] == pytest.approx(0.4, abs=1e-4)
    # a round shaft across the tip: a line
    assert _press(cq.Workplane("YZ", origin=(-5, 0, -2.5)).circle(2.5).extrude(10).val())["pressed"]
    # beside the tip and level with it: nearest to the tip, but tightening moves the screw past it
    assert not _press(cq.Workplane("XY", origin=(1.5 + 1, 0, -1)).box(2, 2, 2).val())["pressed"]


# ---------------------------------------------------------------- 4: a thin floor is a floor
@pytest.mark.parametrize("deep, text", [(4.97, "4.97 deep from +Z"), (4.9, "4.9 deep from +Z"), (5, "through")])
def test_a_blind_hole_with_a_thin_floor_is_not_drawn_as_through(deep, text):
    plate = cq.Workplane("XY").box(20, 20, 5, centered=(True, True, False)).faces(">Z").workplane().hole(4, deep).val()
    assert [h.depth for h in part_sheets.measure(plate)[0]] == [text]


# ---------------------------------------------------------------- 5 and 6: how a part lies on the bed
def _up(shape, bed=printing.BED):
    return next(o for o in printing.orientations(shape, bed) if o["modelled"])


def test_a_part_whose_weight_is_beside_its_foot_does_not_stand():
    box = lambda x, z, at: cq.Workplane("XY", origin=at).box(x, 30, z, centered=(False, True, False))  # noqa: E731
    slab = box(50, 6, (0, 0, 4))
    assert not _up(slab.union(box(10, 4, (0, 0, 0))).val())["steady"]
    assert _up(slab.union(box(10, 4, (20, 0, 0))).val())["steady"]
    # two feet: the weight is over neither, but between them
    assert _up(slab.union(box(10, 4, (0, 0, 0))).union(box(10, 4, (40, 0, 0))).val())["steady"]


def test_the_bed_is_compared_with_the_exact_size():
    disk = cq.Workplane("XY").circle(20).extrude(5).val()
    assert not _up(disk, (39.999, 39.999, 5))["fits"] and _up(disk, (40, 40, 5))["fits"]
