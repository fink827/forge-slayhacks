"""Axial contact must have enough area to count as a stop."""

from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest

from forge.systems import retention


@pytest.mark.parametrize("overlap", [0.25, 0.5, 0.75])
def test_stop_requires_minimum_projected_face_area(overlap):
    moving = cq.Workplane("XY").box(1, 1, 2).val()
    fixed = cq.Workplane("XY").box(1, 1, 2).translate((1 - overlap, 0, 3)).val()
    direction = np.array([0.0, 0.0, 1.0])
    shapes = {"pin": moving, "wall": fixed}
    flats = {
        name: retention._flats(SimpleNamespace(world=[SimpleNamespace(shape=shape)]), direction)
        for name, shape in shapes.items()
    }
    stops = retention.stops(flats, {"pin": "pin", "wall": "wall"}, "wall", direction)
    # The projected intersection is overlap × 1 mm. The cutoff is 0.5 mm².
    if overlap < 0.5:
        assert stops["pin"] == {}
    else:
        stop = stops["pin"]["wall"]
        assert stop["by"] == "wall"
        assert stop["area_mm2"] == pytest.approx(overlap * 1)
        # The moving top is at z=1 and the fixed bottom is at z=3-1=2. Travel is 2-1=1 mm.
        assert stop["gap_mm"] == pytest.approx((3 - 1) - 1)
