"""Custom-part loft and sweep: closed-form volumes, add/cut, base bodies, validation, parser."""
import json
import math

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
    assert comps[0].shape.isValid()
    return comps[0].shape.Volume()


def circ(z, d):
    return {"z": z, "shape": "circle", "diameter": d}


def rect(z, length, w, r=0):
    return {"z": z, "shape": "rect", "length": length, "width": w, "corner_radius": r}


def test_ruled_circle_loft_is_a_frustum():
    s = cs("loft", [{"op": "loft", "ruled": True, "sections": [circ(0, 40), circ(30, 20)]}])
    assert vol(s) == pytest.approx(math.pi * 30 / 3 * (20 ** 2 + 20 * 10 + 10 ** 2), rel=1e-9)


def test_ruled_rect_loft_is_a_prismatoid():
    s = cs("loft", [{"op": "loft", "ruled": True, "sections": [rect(0, 40, 20), rect(25, 20, 30)]}])
    assert vol(s) == pytest.approx(25 / 6 * (40 * 20 + 4 * 30 * 25 + 20 * 30), rel=1e-9)


def test_smooth_rect_to_circle_duct_shelled_open_both_ends():
    s = cs("loft", [{"op": "loft", "sections": [rect(0, 40, 20, 4), circ(25, 26), circ(50, 18)]},
                    {"op": "shell", "thickness": 2, "open": "both"}])
    b = build_design(s)
    # smooth lofts: the cavity is lofted through shrunk sections, so the wall is exact only at
    # the defining sections — the measured minimum must stay close and is what FORGE reports
    assert 1.4 < b["analysis"]["wall_thickness"]["min"] <= 2.05
    faces = b["components"][0]["mesh"]["faces"]
    planes = [f for f in faces if f["type"] == "PLANE"]
    assert len(planes) == 2 and all(abs(f["normal"][2]) == 1 for f in planes)  # two annular end rings


@pytest.mark.parametrize("opening,cap", [("both", 0), ("top", 1), ("none", 2)])
def test_ruled_loft_shell_exact(opening, cap):
    """Ruled rect→rect loft: shrunk sections give an exact in-plane wall, so the cavity is the
    prismatoid of the shrunk sections, trimmed by t at each closed end."""
    s = cs("loft", [{"op": "loft", "ruled": True, "sections": [rect(0, 40, 30), rect(30, 30, 20)]},
                    {"op": "shell", "thickness": 2, "open": opening}])
    def prism(z0, z1):  # shrunk sections interpolate linearly: L(z) = 36 − z/3, W(z) = 26 − z/3
        def area(z):
            return (36 - z / 3) * (26 - z / 3)
        return (z1 - z0) / 6 * (area(z0) + 4 * area((z0 + z1) / 2) + area(z1))
    outer = 30 / 6 * (40 * 30 + 4 * 35 * 25 + 30 * 20)
    lo, hi = (0, 30) if opening == "both" else (2, 30) if opening == "top" else (2, 28)
    assert vol(s) == pytest.approx(outer - prism(lo, hi), rel=1e-9)
    for fmt in ("step", "stl"):
        assert export_bytes(s, fmt)[1]["ok"]


def test_tapered_boss_added_on_box_with_face_attribution():
    s = cs("box", [{"op": "loft", "ruled": True, "sections": [circ(10, 20), circ(25, 10)]}],
           length=50, width=50, height=10)
    assert vol(s) == pytest.approx(50 * 50 * 10 + math.pi * 15 / 3 * (100 + 50 + 25), rel=1e-9)
    tags = {f["feature"] for f in build_design(s)["components"][0]["mesh"]["faces"]}
    assert tags == {"Base box", "1. loft"}


@pytest.mark.parametrize("inner", [0, 5])
def test_sweep_with_radiused_bend_matches_pappus(inner):
    R, r = 15, 4
    s = cs("sweep", [{"op": "sweep", "path": [[0, 0, 0], [0, 0, 40], [50, 0, 40]], "bend_radius": R,
                      "diameter": 2 * r, "inner_diameter": inner}])
    centreline = (40 - R) + (50 - R) + math.pi * R / 2
    assert vol(s) == pytest.approx(math.pi * (r ** 2 - (inner / 2) ** 2) * centreline, rel=1e-9)


def test_mitred_sweep_and_rect_profile():
    s = cs("sweep", [{"op": "sweep", "path": [[0, 0, 0], [0, 0, 40], [50, 0, 40]], "diameter": 8}])
    assert vol(s) == pytest.approx(math.pi * 16 * 90, rel=1e-9)  # mitre halves sum to the legs
    s = cs("sweep", [{"op": "sweep", "path": [[0, 0, 0], [60, 0, 0]], "profile": "rect", "width": 6, "height": 4}])
    assert vol(s) == pytest.approx(6 * 4 * 60, rel=1e-9)


def test_swept_cut_channel_and_spline_handle():
    s = cs("box", [{"op": "sweep", "mode": "cut", "path": [[-30, 0, 10], [30, 0, 10]], "diameter": 6}],
           length=50, width=20, height=20)
    assert vol(s) == pytest.approx(50 * 20 * 20 - math.pi * 9 * 50, rel=1e-9)
    s = cs("sweep", [{"op": "sweep", "path_type": "spline", "path": [[0, 0, 0], [30, 0, 20], [60, 20, 10], [80, 0, 0]],
                      "profile": "circle", "diameter": 8}])
    assert vol(s) > 0
    for fmt in ("step", "stl"):
        assert export_bytes(s, fmt)[1]["ok"]


@pytest.mark.parametrize("feats,needle", [
    ([{"op": "loft", "sections": [circ(10, 20), circ(5, 10)]}], "strictly increase"),
    ([{"op": "loft", "sections": [{"z": 0, "shape": "rect", "length": 10}, circ(5, 10)]}], "needs length and width"),
    ([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 40], [50, 0, 40]], "bend_radius": 3, "diameter": 8}], "half-size"),
    ([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 10], [50, 0, 10]], "bend_radius": 20, "diameter": 8}], "doesn't fit"),
    ([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 0]], "diameter": 8}], "repeated"),
    ([{"op": "sweep", "path": [[0, 0, 0], [5, 0, 5], [0, 0, 10]], "path_type": "spline", "diameter": 12}], "fold onto itself"),
    ([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 40]], "diameter": 8, "inner_diameter": 7.5}], "inner diameter"),
])
def test_invalid_loft_sweep(feats, needle):
    errs = resolve(cs("loft" if feats[0]["op"] == "loft" else "sweep", feats)).errors
    assert any(needle in e for e in errs), errs


def test_base_shape_requires_matching_first_feature():
    errs = resolve(cs("sweep", [{"op": "hole", "diameter": 3}])).errors
    assert errs and "first feature must be a sweep" in errs[0]


@pytest.mark.parametrize("prompt,feat", [
    ("Make a duct transition from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm",
     {"op": "loft", "ruled": False, "sections": [{"z": 0, "shape": "rect", "length": 40.0, "width": 20.0},
                                                 {"z": 50.0, "shape": "circle", "diameter": 25.0}]}),
    ("Design a cone with a 30 mm base, 10 mm top, 40 mm tall",
     {"op": "loft", "ruled": True, "sections": [circ(0, 30.0), circ(40.0, 10.0)]}),
    ("Make a bent tube 8 mm OD, 6 mm ID with a 90° bend, legs 40 and 50 mm, bend radius 15 mm",
     {"op": "sweep", "path": [[0, 0, 0], [0, 0, 40.0], [50.0, 0, 40.0]], "bend_radius": 15.0,
      "profile": "circle", "diameter": 8.0, "inner_diameter": 6.0}),
])
def test_parser_loft_sweep(prompt, feat):
    res = RuleInterpreter().interpret(prompt, None)
    feats = json.loads(res.action.features_json)
    assert res.action.template == "custom" and feats[0] == feat
    assert res.spec and resolve(res.spec).ok, res.errors
    vol(res.spec)


def test_parser_hollow_duct_open_both_ends():
    res = RuleInterpreter().interpret(
        "Make a hollow duct from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm with 2 mm walls", None)
    feats = json.loads(res.action.features_json)
    assert feats[-1] == {"op": "shell", "thickness": 2.0, "open": "both"}
    vol(res.spec)
