"""Fine-pitch metric and Unified inch threads: the tables, exact thread volumes, and bolts and
nuts that mate with zero interference (with positive controls that collide)."""
import math

import cadquery as cq
import pytest

from forge.ai import RuleInterpreter, apply_action
from forge.engine import build_components, build_design
from forge.spec import default_spec, resolve
from forge.threads import ISO_FINE, SIZES, UNIFIED, find_size, iso, threaded_cylinder, thread_dims


def fs(**params):
    s = default_spec("threaded_fastener")
    s["params"].update(params)
    return s


def overlap(a: cq.Shape, b: cq.Shape) -> float:
    r = a.intersect(b)
    return r.Volume() if r.Solids() else 0.0


def test_tables():
    # ISO 261 fine pitches; head and nut sizes follow the diameter (ISO 8765 / 8673)
    assert ISO_FINE["M8x1"] == 1.0 and ISO_FINE["M10x1.25"] == 1.25 and ISO_FINE["M12x1.5"] == 1.5
    t = iso("m8x1")
    assert (t["d"], t["P"], t["s"], t["k"], t["m"]) == (8.0, 1.0, 13.0, 5.3, 6.8) and t["label"] == "M8×1"
    # ASME B1.1: 1/4-20 UNC is 0.25 in × 20 threads per inch; B18.2.1 / B18.2.2: 7/16 in across flats,
    # 5/32 in head, 7/32 in nut
    u = iso("1/4_20_unc")
    assert u["d"] == pytest.approx(6.35) and u["P"] == pytest.approx(1.27) and u["tpi"] == 20
    assert (u["s"], u["k"], u["m"]) == (pytest.approx(11.1125), pytest.approx(3.96875), pytest.approx(5.55625))
    assert iso("1/4-20 UNC") is u and iso("M8x1") is t           # labels resolve too
    assert UNIFIED["3/8-16 UNC"][:3] == (3 / 8, 16, 9 / 16) and UNIFIED["1/2-20 UNF"][1] == 20
    assert iso("1/2_13_unc")["s"] == pytest.approx(19.05) and iso("5/16_24_unf")["P"] == pytest.approx(25.4 / 24)
    assert len(SIZES) == 12 + 8 + 8 and SIZES[:12] == ("m2", "m2.5", "m3", "m4", "m5", "m6", "m8", "m10", "m12", "m16", "m20", "m24")
    # tensile stress area of M8×1 from ISO 898-1's formula: 39.2 mm² (coarse M8: 36.6 mm²)
    assert thread_dims(8.0, 1.0)["As"] == pytest.approx(39.2, abs=0.05)
    assert thread_dims(8.0, 1.25)["As"] == pytest.approx(36.6, abs=0.05)


@pytest.mark.parametrize("size", ["m8x1", "m12x1.25", "1/4_20_unc", "3/8_24_unf"])
def test_thread_volume_matches_the_basic_profile(size):
    """Same closed form as the coarse threads: core cylinder plus the tooth swept along the helix."""
    t = iso(size)
    d, P = t["d"], t["P"]
    L = 12 * P
    R, r = d / 2, d / 2 - thread_dims(d, P)["depth"]
    w_root, w_crest = 3 * P / 4, P / 8
    A = (w_root + w_crest) / 2 * (R - r)
    rc = r + (R - r) * (w_root + 2 * w_crest) / (3 * (w_root + w_crest))
    expected = math.pi * r ** 2 * L + (L / P) * A * 2 * math.pi * rc
    s = threaded_cylinder(d, P, L)
    assert s.isValid() and s.Volume() == pytest.approx(expected, rel=1e-4)


def screwed_on(nut: cq.Shape, P: float, turns: float, angle: float = 90.0, off_pitch: float = 0.0) -> cq.Shape:
    """The nut moved along the thread by a screw motion: turned by `angle` and advanced by
    angle/360 of a pitch, so it stays in phase with a right-hand thread, plus whole turns."""
    return (nut.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), angle)
            .translate(cq.Vector(0, 0, (turns + angle / 360 + off_pitch) * P)))


@pytest.mark.parametrize("size,other", [("m8x1", "m8"), ("1/4_20_unc", "1/4_28_unf")])
def test_bolt_and_nut_mate_with_zero_interference(size, other):
    t = iso(size)
    P = t["P"]
    _, (bolt,) = build_components(fs(kind="hex_bolt", size=size, length=24 * P, lead_chamfer=False))
    _, (nut,) = build_components(fs(kind="hex_nut", size=size, lead_chamfer=False))
    for angle in (37.0, 90.0, 120.0):                             # anywhere along the screw motion
        assert overlap(bolt.shape, screwed_on(nut.shape, P, 8, angle)) == pytest.approx(0, abs=1e-6)
    # control 1: half a pitch out of phase, the teeth collide
    assert overlap(bolt.shape, screwed_on(nut.shape, P, 8, off_pitch=0.5)) > 5
    # control 2: a nut of the same diameter but the other pitch does not fit this bolt
    _, (wrong,) = build_components(fs(kind="hex_nut", size=other, lead_chamfer=False))
    assert overlap(bolt.shape, screwed_on(wrong.shape, P, 8)) > 1


def test_a_degenerate_boolean_is_not_reported_as_a_clash():
    """With the nut placed by a pure translation the two helical seams line up exactly and the
    kernel's boolean returns the whole nut as the 'overlap' (668.56 mm³, the nut's own volume),
    which is impossible: the hex lies outside the bolt. The assembly check must catch that."""
    from forge import assembly
    from forge.templates.base import Component

    _, (bolt,) = build_components(fs(kind="hex_bolt", size="m8x1", length=24, lead_chamfer=False))
    _, (nut,) = build_components(fs(kind="hex_nut", size="m8x1", lead_chamfer=False))
    lined_up = nut.shape.translate(cq.Vector(0, 0, 8.0))
    raw = overlap(bolt.shape, lined_up)
    r = assembly.interference([Component("Bolt", bolt.shape), Component("Nut", lined_up)])
    if raw > 1:   # the kernel artefact is present in this OpenCascade version
        assert raw == pytest.approx(nut.shape.Volume(), rel=1e-6)
        assert r["clashes"] == [] and r["unverified"] == [{"a": "Bolt", "b": "Nut"}]
    else:
        assert r["clashes"] == [] and r["unverified"] == []
    # the same nut a quarter turn further along the thread is checked and clear
    ok = assembly.interference([Component("Bolt", bolt.shape), Component("Nut", screwed_on(nut.shape, 1.0, 8))])
    assert ok["clashes"] == [] and ok["unverified"] == []
    # and a real clash still passes the sanity test
    bad = assembly.interference([Component("Bolt", bolt.shape), Component("Nut", screwed_on(nut.shape, 1.0, 8, off_pitch=0.5))])
    assert len(bad["clashes"]) == 1 and bad["clashes"][0]["volume_mm3"] > 5


def test_inch_bolt_dimensions_and_report():
    b = build_design(fs(kind="hex_bolt", size="1/4_20_unc", length=25.4))
    bb = b["analysis"]["totals"]["bbox_size"]
    k, s = 5 / 32 * 25.4, 7 / 16 * 25.4
    assert bb[2] == pytest.approx(25.4 + k, abs=1e-3)                       # 1 in under the head, 5/32 in head
    assert max(bb[0], bb[1]) == pytest.approx(s / math.cos(math.pi / 6), rel=0.01)  # across corners of a 7/16 in hex
    d = b["analysis"]["derived"]
    assert d["Thread"] == "1/4-20 UNC (UNC)" and "20 threads per inch" in d["Pitch"] and d["Standard"].startswith("ASME B1.1")
    names = [n["detail"] for n in b["feature_tree"]]
    assert any("ASME B18.2.1" in x for x in names) and any(x.startswith("1/4-20 UNC") for x in names)
    chk = {c["id"]: c for c in b["analysis"]["checks"]}
    assert "ASME B1.1 basic profile" in chk["profile"]["detail"]
    fine = build_design(fs(kind="hex_nut", size="m10x1.25"))
    assert fine["analysis"]["derived"]["Thread"] == "M10×1.25 (ISO fine)"
    assert any("ISO 8673" in n["detail"] for n in fine["feature_tree"])


@pytest.mark.parametrize("prompt,expect", [
    ("Make an M8x1 bolt 30 mm long", {"size": "m8x1", "kind": "hex_bolt", "length": 30.0}),
    ("M10 x 1.25 nut", {"size": "m10x1.25", "kind": "hex_nut"}),
    ("Make a 1/4-20 bolt 1 inch long", {"size": "1/4_20_unc", "kind": "hex_bolt", "length": 25.4}),
    ("3/8-24 UNF nut", {"size": "3/8_24_unf", "kind": "hex_nut"}),
    ("Make a 1/2-13 threaded rod 100 mm long", {"size": "1/2_13_unc", "kind": "threaded_rod", "length": 100.0}),
    ("M12x1.5x40 bolt", {"size": "m12x1.5", "kind": "hex_bolt", "length": 40.0}),
    ("Make an M8 x 30 hex bolt.", {"size": "m8", "kind": "hex_bolt", "length": 30.0}),   # coarse: unchanged
])
def test_offline_parser_reads_fine_and_inch_sizes(prompt, expect):
    i = RuleInterpreter().interpret(prompt, None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "threaded_fastener", i.action.explanation
    for k, v in expect.items():
        assert spec["params"][k] == (pytest.approx(v) if isinstance(v, float) else v), (k, spec["params"])
    assert resolve(spec).ok


def test_find_size_leaves_coarse_and_lengths_alone():
    assert find_size("m8 x 30 hex bolt") is None and find_size("an m6 nut") is None
    assert find_size("m10x1x40 bolt")[0] == "m10x1"
    assert find_size("a 1/4 inch thick plate") is None
