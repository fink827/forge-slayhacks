"""Sheet-metal bracket: the bend-allowance formulas, the bent solid against them, and the DXF
flat pattern read back with an independent parser."""
import math

import pytest
from fastapi.testclient import TestClient

from forge import dxf
from forge.api import app
from forge.engine import build_components, build_design, exact_bbox, export_bytes
from forge.spec import default_spec, resolve
from forge.templates.sheet_metal import bend_math


def sm(**over):
    s = default_spec("sheet_metal_bracket")
    s["params"].update(over)
    return s


def test_bend_formulas_worked_example():
    """2 mm sheet, R = 2, K = 0.44, 90°, 40 + 30 mm flanges."""
    m = bend_math(2.0, 2.0, 0.44, 90.0, 40.0, 30.0)
    assert m["BA"] == pytest.approx(math.pi / 2 * 2.88)          # 4.5239
    assert m["OSSB"] == pytest.approx(4.0)                        # (R + T)·tan 45°
    assert m["BD"] == pytest.approx(8.0 - math.pi / 2 * 2.88)     # 3.4761
    assert m["L"] == pytest.approx(70.0 - 3.4761, abs=1e-4)       # 66.5239
    # a sharp-cornered estimate (A + B) would be 3.5 mm too long; inside dimensions (A−T)+(B−T) 0.5 mm too short
    assert m["flat_a"] == 36.0 and m["flat_b"] == 26.0


@pytest.mark.parametrize("angle", [30.0, 60.0, 90.0, 120.0])
@pytest.mark.parametrize("T,R", [(1.0, 1.0), (2.0, 3.0), (3.0, 1.5)])
def test_bent_solid_matches_the_flat_blank(angle, T, R):
    """With the neutral axis in the middle (K = 0.5) bending conserves volume exactly: the bent
    solid's volume equals flat length × width × thickness. This checks the 3D geometry, the
    setback and the allowance against each other for any angle."""
    s = sm(thickness=T, bend_radius=R, k_factor=0.5, bend_angle=angle, flange_a=50, flange_b=40, width=30, holes_a=0, holes_b=0)
    _, (c,) = build_components(s)
    m = bend_math(T, R, 0.5, angle, 50, 40)
    assert c.shape.Volume() == pytest.approx(m["L"] * 30 * T, rel=1e-9)
    # and the outside dimensions are the flange lengths: the base's outer face runs to x = flat_a,
    # the outside corner is OSSB further
    bb = exact_bbox(c.shape)
    th = math.radians(angle)
    tip_x = m["flat_a"] + (R + T) * math.sin(th) + m["flat_b"] * math.cos(th)  # outer face's far end
    assert bb.xmin == pytest.approx(0, abs=1e-9)
    if angle <= 90:
        assert bb.xmax == pytest.approx(max(tip_x, m["flat_a"] + (R + T) * math.sin(th)), abs=1e-6)
    assert bb.ylen == pytest.approx(30)


def test_right_angle_bracket_outside_dimensions():
    _, (c,) = build_components(sm(holes_a=0, holes_b=0))  # 40 × 30 flanges, T = R = 2
    bb = exact_bbox(c.shape)
    assert (bb.xlen, bb.zlen) == (pytest.approx(40.0), pytest.approx(30.0))  # exactly the two flange lengths


def test_holes_remove_their_cylinders_and_sit_where_the_flat_says():
    s = sm()
    _, (c,) = build_components(s)
    _, (solid,) = build_components(sm(holes_a=0, holes_b=0))
    assert solid.shape.Volume() - c.shape.Volume() == pytest.approx(4 * math.pi / 4 * 4.5 ** 2 * 2.0, rel=1e-9)
    tpl = resolve(s).template
    flat = tpl.flat_pattern(resolve(s).params)
    L = flat["length"]
    want = sorted([(10.0, -50 / 6), (10.0, 50 / 6), (L - 10.0, -50 / 6), (L - 10.0, 50 / 6)])
    assert [v for h in sorted(flat["holes"]) for v in h] == pytest.approx([v for h in want for v in h])
    assert flat["bend_x"] == pytest.approx(36.0 + flat["bend_allowance"] / 2)


def test_dxf_round_trip_and_export():
    s = sm()
    data, report = export_bytes(s, "dxf")
    text = data.decode()
    assert text.startswith("0\nSECTION") and text.rstrip().endswith("EOF")
    ents = dxf.read(text)
    su = dxf.summary(ents)
    m = bend_math(2.0, 2.0, 0.44, 90.0, 40.0, 30.0)
    assert su["width"] == pytest.approx(m["L"], abs=1e-5) and su["height"] == pytest.approx(50.0)
    assert su["holes"] == 4 and su["bend_lines"] == 1
    assert su["bend_x"] == [pytest.approx(36.0 + m["BA"] / 2, abs=1e-5)]
    assert su["cut_length"] == pytest.approx(2 * (m["L"] + 50) + 4 * math.pi * 4.5, abs=1e-4)
    assert {e["layer"] for e in ents} == {"CUT", "BEND"}
    assert report["ok"] and report["format"] == "dxf"
    assert report["checks"]["flat_length_mm"] == pytest.approx(m["L"], abs=1e-5)


def test_dxf_writer_reader_primitives():
    ents = [{"type": "line", "a": (0, 0), "b": (10, 0), "layer": "CUT"},
            {"type": "arc", "c": (10, 5), "r": 5, "start_deg": 270, "end_deg": 90, "layer": "CUT"},
            {"type": "circle", "c": (3, 3), "r": 1.5, "layer": "CUT"}]
    back = dxf.read(dxf.write(ents))
    assert back == [{**e, "a": tuple(map(float, e["a"])), "b": tuple(map(float, e["b"]))} if e["type"] == "line"
                    else {**e, "c": tuple(map(float, e["c"])), "r": float(e["r"]),
                          **({"start_deg": 270.0, "end_deg": 90.0} if e["type"] == "arc" else {})} for e in ents]
    assert dxf.summary(back)["cut_length"] == pytest.approx(10 + math.pi * 5 + 2 * math.pi * 1.5)


def test_validation_and_checks():
    assert any("too short for this bend" in e for e in resolve(sm(flange_b=6, bend_radius=4)).errors)  # 6 mm of setback
    assert any("run into the bend" in e for e in resolve(sm(hole_edge=24)).errors)
    assert any("don't fit across" in e for e in resolve(sm(holes_a=6, width=30)).errors)
    b = build_design(sm(bend_radius=1.0))
    chk = {c["id"]: c for c in b["analysis"]["checks"]}
    assert chk["bend_radius"]["status"] == "warn" and "0.50 × thickness" in chk["bend_radius"]["detail"]
    assert chk["flat_length"]["status"] == "info"
    assert b["analysis"]["derived"]["Flat blank"].endswith("× 50 mm")
    assert b["flat_pattern"]["length"] == pytest.approx(bend_math(2, 1, 0.44, 90, 40, 30)["L"])


def test_other_templates_have_no_flat_pattern():
    with TestClient(app) as c:
        r = c.post("/api/export/dxf", json={"spec": default_spec("bracket")})
        assert r.status_code in (400, 422) and "flat pattern" in r.text
        r = c.post("/api/export/dxf", json={"spec": sm()})
        assert r.status_code == 200 and r.headers["content-disposition"].endswith('.dxf"')


def test_offline_parser_reads_sheet_metal_phrases():
    from forge.ai import RuleInterpreter, apply_action

    i = RuleInterpreter().interpret("sheet metal bracket from 1.5 mm steel, 60 mm and 25 mm flanges, 80 mm wide, bent 60 degrees "
                                    "with a 3 mm bend radius, three M5 holes in each flange", None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "sheet_metal_bracket" and spec["material"] == "steel1018"
    got = {k: spec["params"][k] for k in ("thickness", "flange_a", "flange_b", "width", "bend_angle", "bend_radius", "holes_a", "holes_b", "hole_diameter")}
    assert got == {"thickness": 1.5, "flange_a": 60.0, "flange_b": 25.0, "width": 80.0, "bend_angle": 60.0, "bend_radius": 3.0,
                   "holes_a": 3, "holes_b": 3, "hole_diameter": 5.5}


def test_fea_preset_and_manufacturing_route():
    from forge.fea import suggest

    g = suggest(sm())
    assert len(g["fixtures"]) == 2 and len(g["load_faces"]) == 2 and "base flange" in g["description"]
    b = build_design(sm())
    assert b["analysis"]["fdm"] is None and b["analysis"]["cnc"] is None      # cut and bent: not printed, not milled from a block
    assert not any(c["id"] == "orientation" for c in b["analysis"]["checks"])
    assert b["bom"][0]["process"] == "Laser cut and bend"
