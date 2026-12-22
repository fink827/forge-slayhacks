"""The overlap check's fast path for parts with many faces (forge/assembly.py, brief 03 task 4).

Two parts with 400 faces or more are first cut down to the overlap of their bounding boxes (the
common volume can only lie there), then their exact minimum distance decides "apart" before any
boolean runs. These tests check that the fast path gives the same answers as the plain boolean,
including the two cases a distance test alone would get wrong."""
import math

import cadquery as cq
import pytest

from forge import assembly
from forge.engine import build_components
from forge.spec import default_spec

M, Z1, Z2, BETA, FACE = 1.5, 60, 110, 20.0, 20.0


def gears(phase_teeth: float = 0.0):
    """The gear_pair template's helical pair (pinion right hand, gear left hand, standard centre
    distance, phased to mesh), or with the pinion turned by `phase_teeth` of a pitch more, which
    drives tooth into tooth."""
    from forge.templates.gear_pair import GearPairTemplate

    t = GearPairTemplate()
    p = {**t.defaults(), "module": M, "pinion_teeth": Z1, "gear_teeth": Z2, "helix_angle": BETA, "face_width": FACE,
         "base_plate": False, "backlash": 0.1}
    pin, gr = (c.shape for c in t.build(p)[:2])
    if phase_teeth:
        pin = pin.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 360.0 / Z1 * phase_teeth)
    return pin, gr


def plain(a, b) -> float:
    c = a.intersect(b)
    try:
        return c.Volume()
    except Exception:  # noqa: BLE001
        return 0.0


def test_the_fast_path_applies_to_these_gears():
    pin, gr = gears()
    assert len(pin.Faces()) + len(gr.Faces()) >= assembly.CLIP_MIN_FACES


def test_meshed_gears_are_apart_on_the_fast_path_and_the_plain_boolean_agrees():
    pin, gr = gears()
    assert assembly._overlap(pin, gr) is None
    assert plain(pin, gr) <= assembly.VOLUME_TOL


def test_gears_turned_into_each_other_clash_with_the_same_volume_as_the_plain_boolean():
    pin, gr = gears(phase_teeth=0.5)  # half a pitch: every tooth in the mesh zone hits a tooth
    common = assembly._overlap(pin, gr)
    assert common is not None and not isinstance(common, str)
    ref = plain(pin, gr)
    assert ref > 1.0
    assert common.Volume() == pytest.approx(ref, rel=1e-6)


def test_a_part_swallowed_whole_by_another_is_still_reported():
    """Distance alone would call these apart: the gear sits wholly inside a block, so their
    surfaces never come near each other. The containment test must catch it."""
    _, pin = gears()  # the 110-tooth gear: enough faces for the fast path on its own
    bb = pin.BoundingBox()
    block = cq.Solid.makeBox(bb.xlen + 20, bb.ylen + 20, bb.zlen + 20, pnt=cq.Vector(bb.xmin - 10, bb.ymin - 10, bb.zmin - 10))
    assert len(pin.Faces()) + len(block.Faces()) >= assembly.CLIP_MIN_FACES
    common = assembly._overlap(pin, block)
    assert common is not None and not isinstance(common, str)
    assert common.Volume() == pytest.approx(pin.Volume(), rel=1e-6)
    # and the other way round
    common = assembly._overlap(block, pin)
    assert common is not None and common.Volume() == pytest.approx(pin.Volume(), rel=1e-6)


def test_the_gear_pair_template_still_reports_no_overlap_and_holding_mates():
    s = default_spec("gear_pair")
    s["params"].update(module=M, pinion_teeth=Z1, gear_teeth=Z2, helix_angle=BETA, face_width=FACE)
    _, comps = build_components(s)
    res = assembly.interference(comps)
    assert res["pairs_checked"] >= 1 and not res["clashes"] and not res["unverified"]


def test_parts_far_apart_are_not_clipped_into_nothing_by_mistake():
    pin, gr = gears()
    moved = gr.translate(cq.Vector(0, 0, 3 * FACE))
    assert assembly._overlap(pin, moved) is None
    assert math.isfinite(pin.Volume())
