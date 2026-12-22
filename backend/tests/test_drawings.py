"""Orthographic drawing views follow drafting convention (third-angle, Z up)."""
import pytest

from forge.engine import drawing_views
from forge.spec import default_spec


def test_view_axes_follow_convention():
    s = default_spec("custom")
    # asymmetric probe: 60 (X) × 30 (Y) × 10 (Z) box with a boss near +X, +Y on top
    s["params"].update(base_shape="box", length=60, width=30, height=10)
    s["features"] = [{"op": "boss", "x": 20, "y": 8, "diameter": 6, "height": 15}]
    v = drawing_views(s)
    # front (from −Y): +X to the right, Z up → width 60, height 25, boss on the right half
    x0, y0, x1, y1 = v["front"]["bounds"]
    assert (x1 - x0, y1 - y0) == pytest.approx((60, 25), abs=0.05)
    top_pts = [p for pl in v["front"]["visible"] for p in pl if p[1] > 10 + 1]
    assert top_pts and min(p[0] for p in top_pts) > (x0 + x1) / 2
    # right (from +X): +Y to the right, Z up → width 30, height 25, boss right of centre
    x0, y0, x1, y1 = v["right"]["bounds"]
    assert (x1 - x0, y1 - y0) == pytest.approx((30, 25), abs=0.05)
    top_pts = [p for pl in v["right"]["visible"] for p in pl if p[1] > y0 + 11]
    assert top_pts and min(p[0] for p in top_pts) > (x0 + x1) / 2
    # top (from +Z): +X right, +Y up → width 60, height 30, boss in the upper-right quadrant
    x0, y0, x1, y1 = v["top"]["bounds"]
    assert (x1 - x0, y1 - y0) == pytest.approx((60, 30), abs=0.05)
