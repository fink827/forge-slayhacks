"""Custom-part revolve / linear pattern / shell: hand-calculated volumes, validation, parser."""
import json
import math
from collections import Counter

import pytest

from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, export_bytes
from forge.spec import default_spec, resolve


def cs(base, feats, **params):
    s = default_spec("custom")
    s["params"].update(base_shape=base, **params)
    s["features"] = feats
    return s


def vol(s):
    _, comps = build_components(s)
    return comps[0].shape.Volume()


def test_revolve_base_is_exact_solid_of_revolution():
    # cylinder r=10, h=5 plus a cone frustum r 10→4 over 6 mm (Pappus / frustum formula)
    s = cs("revolve", [{"op": "revolve", "profile": [[0, 0], [10, 0], [10, 5], [4, 11], [0, 11]]}])
    frustum = math.pi * 6 / 3 * (10**2 + 10 * 4 + 4**2)
    assert vol(s) == pytest.approx(math.pi * 100 * 5 + frustum, rel=1e-9)


def test_revolve_cut_groove_on_cylinder():
    # rectangular groove 2 mm deep × 3 mm tall in a Ø40 × 20 cylinder
    s = cs("cylinder", [{"op": "revolve", "mode": "cut", "profile": [[18, 8], [21, 8], [21, 11], [18, 11]]}],
           diameter=40, height=20)
    expected = math.pi * 20**2 * 20 - math.pi * (20**2 - 18**2) * 3
    assert vol(s) == pytest.approx(expected, rel=1e-9)


def test_partial_revolve_scales_with_angle():
    prof = [[2, 0], [10, 0], [10, 5], [2, 5]]
    full = vol(cs("revolve", [{"op": "revolve", "profile": prof}]))
    quarter = vol(cs("revolve", [{"op": "revolve", "profile": prof, "angle": 90}]))
    assert quarter == pytest.approx(full / 4, rel=1e-9)


def test_linear_pattern_of_pockets_volume():
    s = cs("box", [{"op": "pocket", "x": -15, "y": 0, "length": 8, "width": 20, "depth": 5},
                   {"op": "linear_pattern", "target": 1, "count": 4, "dx": 10}], length=60, width=40, height=10)
    assert vol(s) == pytest.approx(60 * 40 * 10 - 4 * 8 * 20 * 5, rel=1e-9)


def test_two_direction_hole_pattern_faces_and_volume():
    s = cs("box", [{"op": "hole", "x": -20, "y": -10, "diameter": 4},
                   {"op": "linear_pattern", "target": 1, "count": 5, "dx": 10, "count2": 3, "dy2": 10}],
           length=60, width=40, height=5)
    assert vol(s) == pytest.approx(60 * 40 * 5 - 15 * math.pi * 4 * 5, rel=1e-6)
    b = build_design(s)
    tags = Counter(f["feature"] for f in b["components"][0]["mesh"]["faces"])
    assert tags["1. hole"] == 1 and tags["2. linear pattern"] == 14


@pytest.mark.parametrize("opening,inner_h", [("top", 18), ("bottom", 18), ("none", 16)])
def test_shell_volume(opening, inner_h):
    s = cs("box", [{"op": "shell", "thickness": 2, "open": opening}], length=40, width=30, height=20)
    assert vol(s) == pytest.approx(40 * 30 * 20 - 36 * 26 * inner_h, rel=1e-9)


def test_shell_measured_wall_and_exports():
    s = cs("box", [{"op": "fillet", "edges": "vertical", "size": 5}, {"op": "shell", "thickness": 2}],
           length=40, width=30, height=20)
    b = build_design(s)
    assert b["analysis"]["wall_thickness"]["min"] == pytest.approx(2.0, abs=0.05)
    assert any(c["id"].startswith("shell_") and c["status"] == "pass" for c in b["analysis"]["checks"])
    for fmt in ("step", "stl"):
        _, rep = export_bytes(s, fmt)
        assert rep["ok"], rep


@pytest.mark.parametrize("feats,needle", [
    ([{"op": "linear_pattern", "target": 1, "count": 3, "dx": 5}], "earlier feature"),
    ([{"op": "hole", "diameter": 8}, {"op": "linear_pattern", "target": 1, "count": 3, "dx": 5}], "overlap"),
    ([{"op": "hole", "diameter": 4, "x": 20}, {"op": "linear_pattern", "target": 1, "count": 3, "dx": 10}], "past the edge"),
    ([{"op": "shell", "thickness": 2}, {"op": "linear_pattern", "target": 1, "count": 2, "dx": 5}], "can only pattern"),
    ([{"op": "revolve", "profile": [[0, 0], [10, 10], [10, 0], [0, 10]]}], "cross"),
    ([{"op": "revolve", "profile": [[-1, 0], [5, 0], [5, 5]]}], "≥ 0"),
    ([{"op": "shell", "thickness": 15}], "shell thickness"),
])
def test_invalid_ops_rejected(feats, needle):
    errs = resolve(cs("box", feats)).errors
    assert any(needle in e for e in errs), errs


def test_revolve_base_requires_revolve_first():
    errs = resolve(cs("revolve", [{"op": "hole", "diameter": 3}])).errors
    assert errs and "first feature must be a revolve" in errs[0]


def test_rule_parser_shell_and_hole_row():
    r = RuleInterpreter()
    a = r.interpret("Make a 60 x 40 x 20 mm block, hollow with 2 mm walls", None).action
    assert json.loads(a.features_json) == [{"op": "shell", "thickness": 2.0, "open": "top"}]
    a = r.interpret("Make a 80 x 30 x 6 mm block with a row of five 4 mm holes spaced 12 mm", None).action
    feats = json.loads(a.features_json)
    assert feats[1] == {"op": "linear_pattern", "target": 1, "count": 5, "dx": 12.0, "dy": 0}
    s = cs("box", feats, length=80, width=30, height=6)
    assert resolve(s).ok
    assert vol(s) == pytest.approx(80 * 30 * 6 - 5 * math.pi * 4 * 6, rel=1e-6)
