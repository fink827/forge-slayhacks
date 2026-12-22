"""Screw sizing across a gapped stack and refusal when no length fits."""

from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest

from forge import engine
from forge.systems import joints
from forge.systems.frames import Interface
from forge.systems.spec import JointSpec


@pytest.fixture
def joint():
    return JointSpec(kind="bolt", at="base.top", through=["cover", "washer"], into="base", size="M3", fit="fine")


def plan(joint, base_depth):
    parts = {}
    for name, z0, z1 in (("base", -base_depth, 0), ("washer", 0, 2), ("cover", 3, 5)):
        shape = cq.Workplane("XY").box(12, 12, z1 - z0).translate((0, 0, (z0 + z1) / 2)).val()
        parts[name] = SimpleNamespace(kind="made", shape=shape, transform=np.eye(4), interfaces={})
    parts["base"].interfaces["top"] = Interface("top", "face", (0, 0, 0))
    return joints.plan([joint], parts, lambda part: part.shape)


def test_screw_length_includes_stack_gap_and_pilot_has_a_bottom(joint):
    result = plan(joint, base_depth=6.5)
    assert result.errors == []
    row, = result.rows
    # Washer spans 0–2, cover 3–5. Gap=3-2=1 mm, head height above origin=2+1+2=5 mm.
    assert row["gaps"] == [{"before": "cover", "gap_mm": 3 - 2}]
    assert row["clamp_mm"] == pytest.approx(2 + 1 + 2)
    # ISO lengths near the 5+6.5=11.5 mm envelope are 10 and 12. 10 gives 10-5=5 mm engagement.
    assert row["screw"] == "ISO 4762 M3×10"
    assert row["engagement_mm"] == pytest.approx(10 - 5)
    # M3 coarse pitch is 0.5 mm. The pilot allows 1 mm beyond the screw tip, totaling 5+1=6 mm.
    assert row["tap_drill_mm"] == pytest.approx(3 - 0.5)
    assert row["pilot_depth_mm"] == pytest.approx(5 + 1)
    pilot, = (cut for cut in result.cuts if cut.part == "base")
    # The pilot ends at z=-(5+1), leaving 6.5-(5+1)=0.5 mm of material at the bottom.
    assert engine.exact_bbox(pilot.tool).zmin == pytest.approx(-(5 + 1))


def test_no_fitting_screw_leaves_no_cuts_or_screw(joint):
    result = plan(joint, base_depth=0.75)
    row, = result.rows
    # At clamp 5 a screw of length 5 cannot engage. The next M3 length is 6, which needs 6-5=1 > 0.75 mm.
    assert row["ok"] is False and "No standard M3 screw length" in row["notes"][0]
    assert result.cuts == result.screws == []
