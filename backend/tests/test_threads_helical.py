"""Real ISO threads and helical gears: exact volumes, mating (with positive controls), validation,
fast simplified drawings, exports and the offline parser."""
import json
import math
import time

import cadquery as cq
import pytest

from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, drawing_views, export_bytes, thumbnail_svg
from forge.spec import default_spec, resolve
from forge.templates.gear import gear_geom, gear_solid, involute_gear_wire
from forge.threads import iso, section_wire, threaded_cylinder, thread_dims


def fs(**params):
    s = default_spec("threaded_fastener")
    s["params"].update(params)
    return s


def overlap(a: cq.Shape, b: cq.Shape) -> float:
    r = a.intersect(b)
    return r.Volume() if r.Solids() else 0.0


# ----------------------------------------------------------------------------- threads
@pytest.mark.parametrize("size", ["m3", "m8", "m12"])
def test_thread_volume_matches_iso_basic_profile(size):
    """Screw-motion solid: V = π·r_min²·L + (L/P)·A_tooth·2π·r̄ (Pappus), exact for L = k·P."""
    t = iso(size)
    d, P = t["d"], t["P"]
    L = 16 * P
    R, r = d / 2, d / 2 - thread_dims(d, P)["depth"]
    w_root, w_crest = 3 * P / 4, P / 8
    A = (w_root + w_crest) / 2 * (R - r)
    rc = r + (R - r) * (w_root + 2 * w_crest) / (3 * (w_root + w_crest))
    expected = math.pi * r ** 2 * L + (L / P) * A * 2 * math.pi * rc
    s = threaded_cylinder(d, P, L)
    assert s.isValid()
    assert s.Volume() == pytest.approx(expected, rel=1e-4)  # flanks are splines through exact points


@pytest.mark.parametrize("size", ["m3", "m8", "m12", "1/4_20_unc"])
@pytest.mark.parametrize("turns", [5.17, 8.17, 8.5])
def test_thread_volume_is_section_area_times_length_for_any_turns(size, turns):
    """A twisted extrusion keeps its section's area at every height (Cavalieri): V = A·L exactly,
    for any number of turns. 8.17 turns came out of the kernel inside out (negative volume) for
    every size until 2026-11-28; that is the M12 nut's tap tool, whose cut then left two bodies."""
    t = iso(size)
    d, P = t["d"], t["P"]
    for offset in (0.0, 0.15):
        L = turns * P
        A = cq.Face.makeFromWires(section_wire(d, P, offset)).Area()
        v = threaded_cylinder(d, P, L, 0, offset).Volume()
        assert v == pytest.approx(A * L, rel=1e-4)


@pytest.mark.parametrize("size", ["m8", "m12", "m16", "1/4_20_unc"])
def test_nut_volume_is_hex_body_minus_tap_section_times_height(size):
    """A nut without countersinks is its hex body less the tap tool's cross-section times the nut
    height (the tool is a twisted extrusion, so its area is the same at every height). The hex
    body comes from the drawing stand-in: hex body − a Ø(d + 2c) bore. M12 used to split in two."""
    _, (nut,) = build_components(fs(kind="hex_nut", size=size, lead_chamfer=False))
    assert len(nut.shape.Solids()) == 1
    t = iso(size)
    d, P = t["d"], t["P"]
    from forge.templates import TEMPLATES
    tpl = TEMPLATES["threaded_fastener"]
    p = {**tpl.defaults(), "kind": "hex_nut", "size": size, "lead_chamfer": False}
    c, m = tpl.clearance(p), tpl._t(p)[0]["m"]
    hex_body = nut.display_shape.Volume() + math.pi * (d / 2 + c) ** 2 * m
    tap_area = cq.Face.makeFromWires(section_wire(d, P, c)).Area()
    assert nut.shape.Volume() == pytest.approx(hex_body - tap_area * m, rel=1e-4)


def test_printed_bolt_and_nut_mate_with_positive_controls():
    _, (bolt,) = build_components(fs(kind="hex_bolt", size="m8", length=30, lead_chamfer=False))
    _, (nut,) = build_components(fs(kind="hex_nut", size="m8", lead_chamfer=False))
    P = 1.25
    on = nut.shape.translate(cq.Vector(0, 0, 8 * P))  # threads in phase every pitch
    assert overlap(bolt.shape, on) == pytest.approx(0, abs=1e-6)
    # control 1: half a pitch out of phase → the teeth collide
    assert overlap(bolt.shape, nut.shape.translate(cq.Vector(0, 0, 8.5 * P))) > 5
    # control 2: zero clearance in phase still fits (flanks touch) but a turned nut collides
    _, (nut0,) = build_components(fs(kind="hex_nut", size="m8", clearance=0, lead_chamfer=False))
    turned = nut0.shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 180).translate(cq.Vector(0, 0, 8 * P))
    assert overlap(bolt.shape, turned) > 5


def test_tapped_hole_accepts_matching_bolt():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=30, width=30, height=10)  # 8 pitches of M8
    s["features"] = [{"op": "threaded_hole", "size": "m8", "depth": 0}]
    _, (block,) = build_components(s)
    _, (rod,) = build_components(fs(kind="threaded_rod", size="m8", length=15, lead_chamfer=False))
    rod_s = rod.shape.translate(cq.Vector(0, 0, -2.5))
    assert block.shape.isValid()
    assert overlap(block.shape, rod_s) == pytest.approx(0, abs=1e-6)
    assert overlap(block.shape, rod_s.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 180)) > 5


def test_clearance_capped_for_fine_threads():
    # 12 mm, not the template's default 30: an M3 bolt threaded for 30 mm is 60 turns, over the
    # 52-turn limit (it took longer than the app's 45 s CAD timeout); see forge/threads.py
    tpl = resolve(fs(size="m3", length=12, clearance=0.15)).template
    p = resolve(fs(size="m3", length=12, clearance=0.15)).params
    depth = thread_dims(3, 0.5)["depth"]
    assert tpl.clearance(p) == pytest.approx(round(depth / 4, 3))
    b = build_design(fs(size="m3", length=12, clearance=0.15))
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    assert "capped" in checks["profile"]["detail"]
    assert checks["pitch"]["status"] == "fail"  # 0.5 mm pitch doesn't print on FDM: say so


@pytest.mark.parametrize("params,needle", [
    ({"kind": "hex_bolt", "length": 20, "thread_length": 25}, "exceed"),
    ({"kind": "hex_bolt", "thread_length": 1}, "two pitches"),
    ({"kind": "threaded_rod", "length": 2}, "three pitches"),
])
def test_fastener_validation(params, needle):
    errs = resolve(fs(**params)).errors
    assert any(needle in e for e in errs), errs


def test_threaded_parts_analysis_drawings_exports():
    for kind in ("hex_bolt", "hex_nut", "threaded_rod"):
        s = fs(kind=kind)
        b = build_design(s)
        checks = {c["id"]: c for c in b["analysis"]["checks"]}
        wr = checks["wall_raycast"]
        assert (wr["status"], "not sampled" in wr["detail"]) == ("pass", True) or (
            kind == "threaded_rod" and wr["status"] == "info" and "Not measured" in wr["detail"])
        assert checks["mesh"]["status"] == "pass"
        feats = {f["feature"] for f in b["components"][0]["mesh"]["faces"]}
        assert feats == {n["name"] for n in b["feature_tree"] if n["enabled"]}
        t = time.perf_counter()
        views = drawing_views(s)
        thumbnail_svg(s)
        assert time.perf_counter() - t < 5  # true-helix HLR took > 10 min; simplified is instant
        assert "ISO 6410" in views["front"]["note"]
        for fmt in ("step", "stl"):
            _, rep = export_bytes(s, fmt)
            assert rep["ok"], rep
    bb = build_design(fs(kind="threaded_rod", size="m8", length=30))["analysis"]["totals"]["bbox"]
    assert bb["max"][0] == pytest.approx(4 - 0.15, abs=1e-3)  # crest radius, exact B-rep bounds


def test_tapped_hole_pattern_custom_part():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=40, width=20, height=10)
    s["features"] = [{"op": "threaded_hole", "x": -12, "size": "m6"},
                     {"op": "linear_pattern", "target": 1, "count": 3, "dx": 12}]
    b = build_design(s)
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    assert checks["wall_raycast"]["status"] == "pass"  # countersinks remove the run-out feather edge
    assert checks["thread_1"]["status"] == "pass"
    tags = {f["feature"] for f in b["components"][0]["mesh"]["faces"]}
    assert {"1. threaded hole", "2. linear pattern"} <= tags
    for fmt in ("step", "stl"):
        _, rep = export_bytes(s, fmt)
        assert rep["ok"], rep


@pytest.mark.parametrize("feat,needle", [
    ({"op": "threaded_hole", "x": 18, "size": "m6"}, "breaks out"),
    ({"op": "threaded_hole", "size": "m6", "depth": 2}, "three pitches"),
    ({"op": "threaded_hole", "size": "m7"}, "Feature"),
])
def test_threaded_hole_validation(feat, needle):
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=40, width=20, height=10)
    s["features"] = [feat]
    errs = resolve(s).errors
    assert any(needle in e for e in errs), errs


# ----------------------------------------------------------------------------- helical gears
@pytest.mark.parametrize("beta", [0, 15, 30])
def test_helical_gear_volume_is_section_area_times_width(beta):
    """Cavalieri: a screw-swept section has volume = area × face width."""
    g = gear_geom(1.5, 24, 20, beta)
    w = involute_gear_wire(g["m_t"], 24, math.degrees(g["alpha_t"]), 0.1 / math.cos(g["beta"]),
                           addendum=1.5, dedendum=1.875)
    s = gear_solid(1.5, 24, 20, 0.1, 10, beta)
    assert s.isValid()
    # 2e-5: OCC's volume integration precision (the β = 0 straight extrusion shows the same spread)
    assert s.Volume() == pytest.approx(cq.Face.makeFromWires(w).Area() * 10, rel=2e-5)


def test_helical_pair_meshes_only_with_opposite_hands():
    s = default_spec("gear_pair")
    s["params"].update(helix_angle=20, base_plate=False, face_width=10)
    rd, comps = build_components(s)
    g = rd.template._g(rd.params)
    assert g["a"] == pytest.approx(1.5 / math.cos(math.radians(20)) * (18 + 54) / 2)
    assert overlap(comps[0].shape, comps[1].shape) == pytest.approx(0, abs=1e-6)
    # control: a same-hand gear in the same place collides
    same = gear_solid(1.5, 54, 20, 0.1, 10, 20, +1)
    same = same.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 180 + 180 / 54).translate(cq.Vector(g["a"], 0, 0))
    assert overlap(comps[0].shape, same) > 1
    b = build_design(s)
    ids = {c["id"]: c for c in b["analysis"]["checks"]}
    assert "overlap" in ids and "thrust" in ids
    assert b["analysis"]["derived"]["Centre distance"] == f"{g['a']:.3f} mm"


def test_helical_undercut_limit_is_lower():
    s = default_spec("spur_gear")
    s["params"].update(teeth=15)
    assert resolve(s).errors  # spur: z_min ≈ 17
    s["params"].update(helix_angle=30)
    assert resolve(s).ok, resolve(s).errors  # helical 30°: z_min = 2cosβ/sin²α_t ≈ 11.3


# ----------------------------------------------------------------------------- parser
@pytest.mark.parametrize("prompt,tid,expect", [
    ("Make an M8 x 30 hex bolt", "threaded_fastener", {"size": "m8", "length": 30, "kind": "hex_bolt"}),
    ("I need an M5 nut", "threaded_fastener", {"size": "m5", "kind": "hex_nut"}),
    ("Make a 100 mm M10 threaded rod", "threaded_fastener", {"size": "m10", "kind": "threaded_rod", "length": 100}),
    ("Make an M6 bolt 40 mm long with 20 mm of thread", "threaded_fastener", {"thread_length": 20, "length": 40}),
    ("Make a helical gear with 30 teeth, module 1, 25° helix, left-hand", "spur_gear",
     {"teeth": 30, "helix_angle": 25, "helix_hand": "left"}),
    ("Design a 3:1 helical gear pair", "gear_pair", {"helix_angle": 20, "gear_teeth": 54}),
])
def test_parser_threads_and_helical(prompt, tid, expect):
    a = RuleInterpreter().interpret(prompt, None).action
    assert a.template == tid
    got = {u.name: u.value for u in a.param_updates}
    for k, v in expect.items():
        assert got[k] == v


def test_parser_tapped_holes():
    r = RuleInterpreter()
    a = r.interpret("Make a 60 x 30 x 8 mm bar with a row of 4 M4 tapped holes 12 mm apart", None).action
    assert json.loads(a.features_json) == [
        {"op": "threaded_hole", "x": -18.0, "y": 0, "size": "m4", "depth": 0},
        {"op": "linear_pattern", "target": 1, "count": 4, "dx": 12.0, "dy": 0}]
    res = r.interpret("add an M5 threaded hole 8 mm deep at x=10 y=5", default_spec("custom"))
    assert json.loads(res.action.features_json) == [
        {"op": "threaded_hole", "x": 10.0, "y": 5.0, "size": "m5", "depth": 8.0}]
    assert "M5 tapped hole 8 mm deep" in res.action.explanation
