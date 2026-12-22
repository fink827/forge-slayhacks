"""Sheet metal with two bends: a U-channel (both bends the same way) and a Z (opposite ways).

Each bend is unfolded with the same formulas as the one-bend bracket (forge/templates/sheet_metal.py):
bend allowance BA = θ(R + K·T), outside setback OSSB = (R + T)·tan(θ/2), bend deduction
BD = 2·OSSB − BA. Flanges are dimensioned to the outside mould lines of the bends they touch, so
the flat parts are A − OSSB, B − 2·OSSB and C − OSSB, and the blank is L = A + B + C − 2·BD.
Every number below is checked against those closed forms, the bent solid against the blank
(volume is conserved exactly at K = 0.5), and the DXF is read back with the independent parser."""
import math

import pytest

from forge import dxf
from forge.engine import build_components, build_design, exact_bbox, export_bytes
from forge.spec import default_spec, resolve
from forge.templates.sheet_metal import bend_math


def sm(**over):
    s = default_spec("sheet_metal_bracket")
    s["params"].update(over)
    return s


def blank(T, R, K, angle, A, B, C):
    m = bend_math(T, R, K, angle, A, B)
    return {**m, "flat_a": A - m["OSSB"], "flat_b": B - 2 * m["OSSB"], "flat_c": C - m["OSSB"],
            "L": A + B + C - 2 * m["BD"]}


def test_the_one_bend_bracket_is_unchanged():
    """The default stays an L; its numbers are the ones the one-bend tests and the evidence quote."""
    p = resolve(sm()).params
    assert p["form"] == "l_bracket"
    flat = resolve(sm()).template.flat_pattern(p)
    assert flat["length"] == pytest.approx(bend_math(2, 2, 0.44, 90, 40, 30)["L"])
    assert flat["bend_xs"] == [pytest.approx(flat["bend_x"])]


@pytest.mark.parametrize("form", ["u_channel", "z_bracket"])
@pytest.mark.parametrize("angle", [45.0, 90.0])
@pytest.mark.parametrize("T,R", [(1.0, 1.0), (2.0, 3.0)])
def test_bent_solid_matches_the_flat_blank(form, angle, T, R):
    """At K = 0.5 bending conserves volume: bent solid = L × W × T, for both bends together."""
    s = sm(form=form, thickness=T, bend_radius=R, k_factor=0.5, bend_angle=angle, flange_a=40, flange_b=50,
           flange_c=30, width=25, holes_a=0, holes_b=0, holes_c=0)
    _, (c,) = build_components(s)
    m = blank(T, R, 0.5, angle, 40, 50, 30)
    assert c.shape.isValid() and len(c.shape.Solids()) == 1
    assert c.shape.Volume() == pytest.approx(m["L"] * 25 * T, rel=1e-9)
    assert exact_bbox(c.shape).ylen == pytest.approx(25)


def test_right_angle_u_channel_outside_dimensions():
    """90° bends, outside mould lines: the channel is B wide outside and A and C tall outside."""
    _, (c,) = build_components(sm(form="u_channel", flange_a=30, flange_b=50, flange_c=30, holes_a=0, holes_b=0, holes_c=0))
    bb = exact_bbox(c.shape)
    assert (bb.xlen, bb.zlen) == (pytest.approx(30.0), pytest.approx(50.0))  # base (A) flat, web (B) up, C back over A
    _, (c,) = build_components(sm(form="u_channel", flange_a=30, flange_b=50, flange_c=20, holes_a=0, holes_b=0, holes_c=0))
    assert exact_bbox(c.shape).xlen == pytest.approx(30.0)  # the shorter top flange stays inside the base's length


def test_right_angle_z_outside_dimensions():
    """A Z with 90° bends: base along x, web up, top flange continuing along +x. Outside to
    outside: A + C − T across (the two flanges' outer faces are on opposite sides of the web), B tall."""
    T = 2.0
    _, (c,) = build_components(sm(form="z_bracket", thickness=T, flange_a=30, flange_b=50, flange_c=25, holes_a=0, holes_b=0, holes_c=0))
    bb = exact_bbox(c.shape)
    assert bb.zlen == pytest.approx(50.0)
    assert bb.xlen == pytest.approx(30.0 + 25.0 - T)


@pytest.mark.parametrize("form", ["u_channel", "z_bracket"])
def test_holes_sit_where_the_flat_says_and_remove_their_cylinders(form):
    T, d = 2.0, 4.5
    s = sm(form=form, flange_a=40, flange_b=50, flange_c=35, holes_a=2, holes_b=1, holes_c=2, hole_diameter=d)
    _, (c,) = build_components(s)
    _, (solid,) = build_components(sm(form=form, flange_a=40, flange_b=50, flange_c=35, holes_a=0, holes_b=0, holes_c=0))
    assert solid.shape.Volume() - c.shape.Volume() == pytest.approx(5 * math.pi / 4 * d ** 2 * T, rel=1e-9)
    r = resolve(s)
    flat = r.template.flat_pattern(r.params)
    m = blank(T, 2.0, 0.44, 90, 40, 50, 35)
    assert flat["length"] == pytest.approx(m["L"])
    xs = sorted({round(h[0], 9) for h in flat["holes"]})
    assert xs == pytest.approx([10.0, m["flat_a"] + m["BA"] + m["flat_b"] / 2, m["L"] - 10.0])
    assert flat["bend_xs"] == pytest.approx([m["flat_a"] + m["BA"] / 2, m["flat_a"] + 1.5 * m["BA"] + m["flat_b"]])


@pytest.mark.parametrize("form", ["u_channel", "z_bracket"])
def test_dxf_has_both_bend_lines_and_reads_back(form):
    s = sm(form=form, flange_a=40, flange_b=50, flange_c=35)
    data, report = export_bytes(s, "dxf")
    su = dxf.summary(dxf.read(data.decode()))
    m = blank(2.0, 2.0, 0.44, 90, 40, 50, 35)
    assert su["bend_lines"] == 2 and su["bend_x"] == pytest.approx(
        [m["flat_a"] + m["BA"] / 2, m["flat_a"] + 1.5 * m["BA"] + m["flat_b"]], abs=1e-5)
    assert su["width"] == pytest.approx(m["L"], abs=1e-5) and su["height"] == pytest.approx(50.0)
    assert su["holes"] == 6
    assert report["ok"] and report["checks"]["bend_lines"] == 2


def test_two_bend_validation_says_what_to_change():
    assert any("middle flange is too short" in e for e in resolve(sm(form="u_channel", flange_b=8, bend_radius=3)).errors)
    assert any("U-channel" in e and "90°" in e for e in resolve(sm(form="u_channel", bend_angle=120)).errors)
    assert not resolve(sm(form="z_bracket", bend_angle=120, flange_a=40, flange_b=50, flange_c=30)).errors  # a Z can open wider
    assert any("end flange" in e for e in resolve(sm(form="z_bracket", flange_c=5, bend_radius=3)).errors)  # 0 mm would stay flat
    assert any("middle flange" in e and "don't fit" not in e for e in resolve(sm(form="u_channel", flange_b=14, holes_b=1, hole_diameter=8)).errors)


def test_two_bend_checks_derived_and_feature_tree():
    b = build_design(sm(form="u_channel", flange_a=40, flange_b=50, flange_c=35))
    m = blank(2.0, 2.0, 0.44, 90, 40, 50, 35)
    chk = {c["id"]: c for c in b["analysis"]["checks"]}
    assert "2 bends" in chk["flat_length"]["detail"] and f"{m['L']:.3f}" in chk["flat_length"]["detail"]
    assert {"flange_base", "flange_middle", "flange_end"} <= set(chk)
    assert b["flat_pattern"]["length"] == pytest.approx(m["L"])
    assert b["analysis"]["derived"]["Flat blank"].startswith(f"{m['L']:.2f}")
    names = {n["name"] for n in b["feature_tree"]}
    assert {"Sheet", "Base holes", "Middle holes", "End holes", "Flat pattern"} <= names


@pytest.mark.parametrize("form", ["u_channel", "z_bracket"])
def test_every_face_maps_to_its_feature_node(form):
    """The build history's step names equal the feature tree's nodes, so every face is traced:
    the hole walls of each flange to that flange's hole node, the rest to the sheet."""
    from collections import Counter

    b = build_design(sm(form=form, flange_a=40, flange_b=50, flange_c=35, holes_a=2, holes_b=1, holes_c=2))
    tags = Counter(f.get("feature") for f in b["components"][0]["mesh"]["faces"])
    assert None not in tags and set(tags) <= {n["name"] for n in b["feature_tree"]}
    assert tags["Base holes"] == 2 and tags["Middle holes"] == 1 and tags["End holes"] == 2  # one wall per hole
    assert tags["Sheet"] > 0


def test_offline_parser_reads_a_u_channel_and_a_z():
    from forge.ai import RuleInterpreter, apply_action

    i = RuleInterpreter().interpret("sheet metal u-channel from 2 mm aluminium, 30, 50 and 30 mm flanges, 60 mm wide", None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "sheet_metal_bracket"
    assert {k: spec["params"][k] for k in ("form", "flange_a", "flange_b", "flange_c", "width")} == \
        {"form": "u_channel", "flange_a": 30.0, "flange_b": 50.0, "flange_c": 30.0, "width": 60.0}
    i = RuleInterpreter().interpret("sheet metal z bracket, 1.5 mm steel, 25, 40 and 25 mm flanges", None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["params"]["form"] == "z_bracket"


@pytest.mark.parametrize("form", ["u_channel", "z_bracket"])
def test_fea_preset_fixes_the_base_and_loads_the_other_flanges(form):
    from forge.fea import suggest

    g = suggest(sm(form=form, flange_a=40, flange_b=50, flange_c=35, holes_a=2, holes_b=0, holes_c=2))
    assert len(g["fixtures"]) == 2 and len(g["load_faces"]) == 2
