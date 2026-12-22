"""Regressions from the judge's-eye pass: things a first-time
user hit that were wrong or a dead end. Geometry is checked against closed-form volumes."""
import math

import pytest

from forge.ai import RuleInterpreter
from forge.templates import TEMPLATES


def _solid(tid: str, component: int = 0, **params):
    tpl = TEMPLATES[tid]
    p = {**tpl.defaults(), **params}
    assert tpl.validate(p) == []
    shape = tpl.build(p)[component].shape
    return shape.val() if hasattr(shape, "val") else shape


def _ring_faces(solid, kind: str) -> list[tuple[float, float, float]]:
    """(outer radius, z min, z max) of every face of that surface type."""
    out = []
    for f in solid.Faces():
        if f.geomType() == kind:
            bb = f.BoundingBox()
            out.append((round((bb.xmax - bb.xmin) / 2, 3), round(bb.zmin, 3), round(bb.zmax, 3)))
    return sorted(out)


# ---- wheel: "Round the outer edges" rounded the hub, not the rim (log #18) -----------------

def test_wheel_rim_fillet_is_on_the_rim_and_removes_the_closed_form_volume():
    """A fillet of radius r on the convex circular edge of a cylinder of radius R removes, by
    Pappus, 2π·(R − r + r/(6(1 − π/4)))·r²(1 − π/4). The default wheel has two such edges
    (R = 32.5 mm). The old selector took the smallest circles instead (the hub: two convex and two
    concave edges), which changed the volume by +1 mm³ and left the rim sharp."""
    R, r = 32.5, 1.0
    plain, filleted = _solid("wheel"), _solid("wheel", edge_fillet=r)
    spandrel = r * r * (1 - math.pi / 4)
    expected = 2 * 2 * math.pi * (R - r + r / (6 * (1 - math.pi / 4))) * spandrel
    assert plain.Volume() - filleted.Volume() == pytest.approx(expected, rel=1e-6)  # 87.04 mm³
    # exactly two rounded faces, both at the rim's outer radius, at the two ends of the width
    assert _ring_faces(filleted, "TORUS") == [(R, -7.5, -6.5), (R, 6.5, 7.5)]
    assert _ring_faces(plain, "TORUS") == []


def test_wheel_rim_chamfer_is_on_the_rim_and_removes_the_closed_form_volume():
    """A c × c chamfer on the same edge removes a triangle of area c²/2 whose centroid is at
    R − c/3: 2π·(R − c/3)·c²/2 per edge."""
    R, c = 32.5, 1.0
    plain, chamfered = _solid("wheel"), _solid("wheel", edge_chamfer=c)
    expected = 2 * 2 * math.pi * (R - c / 3) * c * c / 2
    assert plain.Volume() - chamfered.Volume() == pytest.approx(expected, rel=1e-6)  # 202.11 mm³
    assert _ring_faces(chamfered, "CONE") == [(R, -7.5, -6.5), (R, 6.5, 7.5)]


def test_wheel_rim_fillet_without_a_tire_groove_and_with_a_long_hub():
    """The same two edges whatever else is on the wheel: no groove, and a hub that sticks out."""
    R, r = 32.5, 1.5
    for extra in ({"tire_groove": False}, {"hub_extension": 6.0}, {"tire_groove": False, "web_position": "flush"}):
        plain, filleted = _solid("wheel", **extra), _solid("wheel", edge_fillet=r, **extra)
        expected = 2 * 2 * math.pi * (R - r + r / (6 * (1 - math.pi / 4))) * r * r * (1 - math.pi / 4)
        assert plain.Volume() - filleted.Volume() == pytest.approx(expected, rel=1e-6), extra
        assert [t[0] for t in _ring_faces(filleted, "TORUS")] == [R, R], extra


def test_round_the_outer_edges_from_the_chat_rounds_the_rim():
    """The suggestion chip, end to end through the offline interpreter and the kernel."""
    rules = RuleInterpreter()
    cur = rules.interpret("Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a groove "
                          "for a rubber tire.", None, []).spec
    new = rules.interpret("Round the outer edges", cur, []).spec
    assert new["params"]["edge_fillet"] == 1.0
    before, after = _solid("wheel", **cur["params"]), _solid("wheel", **new["params"])
    assert before.Volume() - after.Volume() == pytest.approx(87.0425, abs=0.01)
    assert [t[0] for t in _ring_faces(after, "TORUS")] == [32.5, 32.5]


def test_tire_is_rounded_on_its_outer_edges():
    """The separate TPU tire: its fillets belong on the tread side (largest radius), so the inner
    face still fills the groove it sits in."""
    tire = _solid("wheel", component=1, include_tire=True)
    outer = 32.5 + 3.0  # wheel radius + tire thickness
    assert [t[0] for t in _ring_faces(tire, "TORUS")] == [outer, outer]
    inner = [t for t in _ring_faces(tire, "CYLINDER") if t[0] == 30.5]  # groove floor: R − groove depth
    assert inner == [(30.5, -4.5, 4.5)]  # the full groove width, not rounded away


# ---- offline parser: requests a first-time user typed that came back wrong or stuck -------

def _create(msg: str):
    r = RuleInterpreter().interpret(msg, None, [])
    assert r.action.action == "create", (r.action.action, r.action.explanation)
    return r


def _wheel():
    return _create("Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a groove for a rubber tire.").spec


def test_a_30_tooth_gear_has_30_teeth():
    """Log #6: the hyphen hid the count and a default 18-tooth gear came back."""
    for msg in ("a 30-tooth gear", "a 30 tooth gear", "30T gear", "a thirty-tooth gear"):
        r = _create(msg)
        assert r.spec["params"]["teeth"] == 30, msg
        assert not any(a.startswith("Not used") for a in r.action.assumptions), (msg, r.action.assumptions)


@pytest.mark.parametrize("msg,param,value", [
    ("a 2 inch wheel, half an inch wide, with a 1/4 inch bore", "width", 12.7),
    ("a 2 inch wheel, a half inch wide", "width", 12.7),
    ("a 2 inch wheel with a quarter of an inch bore", "bore_diameter", 6.35),
    ("a 2 inch wheel with a quarter inch bore", "bore_diameter", 6.35),
    ("a 2 inch wheel three quarters of an inch wide", "width", 19.05),
    ("a 4 inch wheel an inch and a half wide", "width", 38.1),
    ("a 4 inch wheel 2 and a half inches wide", "width", 63.5),
])
def test_inch_fractions_in_words(msg, param, value):
    """Log #7: "half an inch wide" was dropped without a word (15 mm default)."""
    r = _create(msg)
    assert r.errors == [] and r.spec["params"][param] == pytest.approx(value)
    assert r.spec["params"]["diameter"] == pytest.approx(25.4 * float(msg.split()[1]))
    assert not any(a.startswith("Not used") for a in r.action.assumptions)


def test_half_the_width_is_still_a_relative_change():
    cur = _create("a bracket").spec
    for msg in ("half the width", "make it half as wide"):
        assert RuleInterpreter().interpret(msg, cur, []).spec["params"]["width"] == 15.0


LONG_BRACKET = ("I need an L-shaped bracket to hold a shelf in my garage, it should be about 80 mm tall and 60 mm deep, "
                "40 mm wide, 5 mm thick, with two 5 mm screw holes in each leg, made of aluminium, and please round the "
                "inside corner with a 6 mm fillet and by the way my garage is cold in winter so make it strong, also I "
                "may want to paint it blue")


def test_long_bracket_request_builds_what_it_says():
    """Log #9: a dead end. "tall"/"deep" were not read, "two 5 mm screw holes" became FIVE holes,
    and "the inside corner" went to the legs' outer corners; the result was refused as invalid."""
    r = _create(LONG_BRACKET)
    assert r.errors == [] and r.spec is not None
    p = r.spec["params"]
    assert (p["upright_height"], p["base_length"], p["width"], p["thickness"]) == (80.0, 60.0, 40.0, 5.0)
    assert (p["base_holes"], p["upright_holes"], p["hole_diameter"]) == (2, 2, 5.0)
    assert p["bend_radius"] == 6.0 and p["edge_fillet"] == TEMPLATES["bracket"].defaults()["edge_fillet"]
    assert r.spec["material"] == "al6061"
    # since 2026-12-17 "shelf" is understood: it is what the bracket is for
    assert any(a.startswith("Not understood, so ignored: garage") for a in r.action.assumptions)
    solid = _solid("bracket", **p)  # and the kernel builds it at that size
    bb = solid.BoundingBox()
    assert (round(bb.xlen, 6), round(bb.ylen, 6), round(bb.zlen, 6)) == (60.0, 40.0, 80.0)


@pytest.mark.parametrize("msg,expect", [
    ("a bracket 50 mm long", {"base_length": 50.0}),
    ("a bracket 80 high, 60 long", {"upright_height": 80.0, "base_length": 60.0}),
    ("an L bracket 3 inches tall and 2 inches deep", {"upright_height": 76.2, "base_length": 50.8}),
    ("a bracket with 6 mm holes", {"hole_diameter": 6.0}),
    ("bracket with 3 holes on each leg", {"base_holes": 3, "upright_holes": 3}),
    ("Create an L-shaped mounting bracket 40 mm by 50 mm, 30 mm wide and 4 mm thick with two M4 holes on each leg and a gusset.",
     {"base_length": 40.0, "upright_height": 50.0, "width": 30.0, "thickness": 4.0, "base_holes": 2, "upright_holes": 2,
      "hole_diameter": 4.5, "gusset": True}),
])
def test_bracket_sizes_in_everyday_words(msg, expect):
    p = _create(msg).spec["params"]
    for k, v in expect.items():
        assert p[k] == pytest.approx(v), (msg, k)


def test_a_size_is_never_read_as_a_count():
    from forge.ai import _count
    assert _count("two 5 mm screw holes in each leg", r"holes?") == 2
    assert _count("5 mm holes", r"holes?") is None
    assert _count("two 0.25 inch holes", r"holes?") == 2
    assert _count("4 m3 holes", r"holes?") == 4  # unchanged
    assert _count("12 2 mm slots", r"slots?") == 12


def test_a_second_part_in_the_request_is_named_not_dropped():
    """Log #14: "a 65 mm wheel and a 30 tooth gear" made the wheel and said nothing of the gear."""
    r = _create("a 65 mm wheel and a 30 tooth gear")
    assert r.action.template == "wheel" and r.spec["params"]["diameter"] == 65.0
    note = [a for a in r.action.assumptions if a.startswith("FORGE builds one part per request")]
    assert len(note) == 1 and "Left out: Spur / Helical Gear" in note[0]


def test_details_of_one_part_are_not_reported_as_a_second_part():
    """A belt drive's pulleys, a motor mount's plate, a gear pair's gear … belong to the part asked
    for. Every example prompt and suggestion on the start screen must stay free of the note."""
    prompts = [t.example_prompt for t in TEMPLATES.values()] + [
        "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
        "Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.",
        "Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.",
        "Make a hinge 40 mm long with 25 mm leaves, 3 mm thick, 5 knuckles and a 3 mm pin.",
        "Sheet metal u-channel from 2 mm aluminium, 30, 50 and 30 mm flanges, 60 mm wide.",
        "a gear pair: a pinion and a gear", "a wheel with a hub and a ring of holes",
        "Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.",
    ]
    for msg in prompts:
        r = RuleInterpreter().interpret(msg, None, [])
        assert not any(a.startswith("FORGE builds one part") for a in r.action.assumptions), (msg, r.action.assumptions)


@pytest.mark.parametrize("msg,param,value", [
    ("make it 2x bigger", "diameter", 130.0),       # log #20: was +25 % with "Not used: 2"
    ("make it 2x wider", "width", 30.0),
    ("make it 3 times as wide", "width", 45.0),
    ("1.5x thicker", "width", 22.5),
    ("make it 2x smaller", "diameter", 32.5),
    ("make it twice as big", "diameter", 130.0),    # unchanged
    ("Make the wheel 20% wider", "width", 18.0),    # unchanged
])
def test_n_times_bigger(msg, param, value):
    r = RuleInterpreter().interpret(msg, _wheel(), [])
    assert r.spec["params"][param] == pytest.approx(value)
    assert r.action.assumptions == []


def test_a_chamfer_size_is_not_also_the_wheel_diameter():
    """Log #21: "chamfer the edges 2mm" set the chamfer AND read 2 mm as the outer diameter."""
    rules, cur = RuleInterpreter(), _wheel()
    r = rules.interpret("chamfer the edges 1.5mm", cur, [])
    assert r.errors == [] and r.spec["params"]["edge_chamfer"] == 1.5 and r.spec["params"]["diameter"] == 65.0
    r = rules.interpret("round the edges 1.5 mm", cur, [])
    assert r.spec["params"]["edge_fillet"] == 1.5 and r.spec["params"]["diameter"] == 65.0
    # 2 mm really is too much beside the tire groove, and the refusal now says that
    r = rules.interpret("chamfer the edges 2mm", cur, [])
    assert r.spec is None and r.errors == ["Rim edge rounding must be < 1.90 mm with the current rim / groove geometry."]
    # a bare size still means the diameter
    assert rules.interpret("make it 75mm", cur, []).spec["params"]["diameter"] == 75.0


def test_replies_carry_no_floating_point_noise():
    """Log #19: "Outer diameter 65.0 → 76.19999999999999 mm"."""
    rules, cur = RuleInterpreter(), _wheel()
    assert rules.interpret("Make it 3 inches across", cur, []).action.explanation == "Updated Outer diameter 65.0 → 76.2 mm."
    assert rules.interpret("set the width to 0.75 in", cur, []).action.explanation == "Updated Width 15.0 → 19.05 mm."
    assert rules.interpret("Make it 18 mm wide", cur, []).action.explanation == "Updated Width 15.0 → 18.0 mm."


def test_an_l_bracket_takes_an():
    assert _create("a bracket").action.explanation == "Created an L-Bracket with default parameters."


def test_without_a_feature_leaves_it_out():
    """Found while rewording replies: "an enclosure without a lid" came back WITH a lid, and "a
    bearing housing without slots" with slots ("without a …" was not read as "no …")."""
    for msg, param in (("an enclosure without a lid", "lid"), ("a wheel without a tire groove", "tire_groove"),
                       ("a bracket without a gusset", "gusset"), ("a pillow block without slots", "slotted"),
                       ("a pillow block for a 608 bearing with no mounting slots", "slotted"),
                       ("a gear pair without a base plate", "base_plate")):
        assert _create(msg).spec["params"][param] is False, msg
    assert _create("Design a pillow block for a 608 bearing with M5 mounting slots.").spec["params"]["slotted"] is True
    assert _create("an enclosure with a lid").spec["params"]["lid"] is True


def test_removing_the_lid_takes_its_vent_slots_along():
    """"Remove the lid" on the start-screen enclosure was refused with "Vent slots are placed in
    the lid — enable the lid": a dead end for the very change that was asked for."""
    rules = RuleInterpreter()
    cur = _create("Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, M3 screw bosses, a lid and ventilation slots.").spec
    assert cur["params"]["vent_slots"] == 8
    for msg in ("remove the lid", "make it without a lid", "take off the lid", "remove the lid and the vents"):
        r = rules.interpret(msg, cur, [])
        assert r.errors == [], (msg, r.errors)
        assert (r.spec["params"]["lid"], r.spec["params"]["vent_slots"]) == (False, 0), msg
        assert "The vent slots are cut in the lid, so they go with it." in r.action.assumptions, msg
    # asking for both at once is still refused, with the reason
    r = rules.interpret("no lid but keep 4 vents", cur, [])
    assert r.spec is None and r.errors == ["Vent slots are placed in the lid — enable the lid."]
    solid = _solid("enclosure", **rules.interpret("remove the lid", cur, []).spec["params"])
    assert solid.isValid()


def test_created_replies_name_switches_in_words():
    """Shot 1's reply read "… tire groove True."."""
    r = _create("Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a groove for a rubber tire.")
    assert r.action.explanation == ("Created a Motor Wheel: outer diameter 65 mm, width 15 mm, bore type d shaft, "
                                    "bore diameter 4 mm, tire groove.")
    assert _create("an enclosure without a lid").action.explanation == "Created an Electronics Enclosure: no lid."
    for t in TEMPLATES.values():
        text = RuleInterpreter().interpret(t.example_prompt, None, []).action.explanation
        assert " True" not in text and " False" not in text, text


# ---- generative design: a result whose surface cut through itself (log #40) ----------------

def _box(lo, hi):
    """A closed box as 12 outward-facing triangles (every edge once in each direction)."""
    import numpy as np
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    P = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    I = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return P, I


def test_crossing_vertices_names_the_vertices_of_what_crosses():
    import numpy as np
    from forge.topopt import to_step as ts
    from forge.topopt.reconstruct import mesh_topology

    big, big_i = _box((0, 0, 0), (2, 2, 2))
    assert mesh_topology(big_i, 8)["watertight"] and mesh_topology(big_i, 8)["oriented"]
    assert ts.self_intersections(big, big_i) == 0 and len(ts.crossing_vertices(big, big_i)) == 0

    def both(z0: float):
        small, small_i = _box((0.6, 0.8, z0), (1.1, 1.3, z0 + 0.5))
        return np.concatenate([big, small]), np.concatenate([big_i, small_i + 8])

    P, I = both(2.25)  # the small box floats above the big one: nothing crosses
    assert ts.self_intersections(P, I) == 0 and len(ts.crossing_vertices(P, I)) == 0
    P, I = both(1.75)  # half sunk through the big box's top face (z = 2)
    # its 4 upright edges and the 4 diagonals of its side faces each pass through that face once,
    # and the top face's own diagonal (x = y) goes in through the small box's side y = 0.8 and out
    # through x = 1.1
    assert ts.self_intersections(P, I) == 10
    # the vertices involved: the top face of the big box (4, 5, 6, 7) and all of the small box
    assert ts.crossing_vertices(P, I).tolist() == [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]


def _enclosure_problem():
    from forge import fea
    from forge.spec import default_spec
    from forge.topopt.problem import problem_from_part

    spec = default_spec("enclosure")
    sg = fea.suggest(spec)  # standing on its bottom face, the load on its rim: what Suggest gives in the app
    setup = {"component": sg["component"], "fixtures": sg["fixtures"],
             "loads": [{"faces": sg["load_faces"], "force_n": 50.0, "direction": sg["direction"]}]}
    return problem_from_part(spec, setup, {"target": {"mass_fraction": 0.6}, "min_member_mm": 2.0, "resolution": "draft",
                                           "domain": "part", "keep_outs": [], "verify_quality": None})


@pytest.fixture(scope="module")
def enclosure_draft():
    """The default enclosure, Suggest, Draft, 60 % mass, meshed twice from the optimiser's output for exactly
    that run (tests/data/enclosure_draft_density.npz, so no 90 s optimisation): as it was before the thin
    sheets were repaired (judge-pass log #42; `min_sheet_mm=None`), and as it is delivered now."""
    import os
    import numpy as np
    from forge.topopt.reconstruct import reconstruct

    pp = _enclosure_problem()
    rho = np.load(os.path.join(os.path.dirname(__file__), "data", "enclosure_draft_density.npz"))["density"]
    assert rho.shape == tuple(pp.problem.shape) == (60, 40, 24)
    return pp, reconstruct(pp.problem, rho, pp.holes, pp.boundary(), min_sheet_mm=None), \
        reconstruct(pp.problem, rho, pp.holes, pp.boundary())


def test_smoothing_never_leaves_the_generated_surface_crossing_itself(enclosure_draft):
    """The default enclosure, Suggest, Draft, 60 % mass: its 2 mm walls are 1.3 voxels thick, and
    the smoothing step pushed free vertices through the pinned ones next to them. The delivered
    STL/3MF cut through itself in 46 places while the result said "watertight · 1 shell", and the
    STEP export of it was refused. Marching cubes' own surface had none.

    Since judge-pass log #42 the paper-thin sheets this happened in are repaired before meshing, and
    the smoothing no longer crosses on this density at all (second half). The undoing is still needed
    wherever it does, so it is tested on the surface as it was: with that repair switched off."""
    import numpy as np
    from forge.topopt import to_step as ts

    _, m, d = enclosure_draft
    c = m["checks"]
    assert c["self_intersections_before"] > 0  # the smoothing does cross here (46 on the Mac that found it)
    P32 = m["P"].astype(np.float32).astype(np.float64)  # what the viewer, the stored result and the STL carry
    assert ts.self_intersections(P32, m["I"]) == 0 and ts.self_intersections(m["P"], m["I"]) == 0
    assert ts.self_intersections(np.round(m["P"], 5), m["I"]) == 0  # and at the 3MF file's 5 decimals
    assert c["self_intersections"] == 0 and c["ok"] and c["watertight"] and c["shells"] == 1
    # undone locally: a few dozen vertices of 45,098 went back to where marching cubes put them
    assert 0 < c["unsmoothed_vertices"] < 0.01 * len(m["P"])
    assert c["outside_part_mm"] < 1e-9 and abs(c["volume_error_pct"]) < 0.5  # still inside the part, same volume

    # as delivered now: the same checks on the same density, and no crossing for the smoothing to make
    c = d["checks"]
    assert ts.self_intersections(d["P"].astype(np.float32).astype(np.float64), d["I"]) == 0
    assert c["self_intersections"] == 0 and c["ok"] and c["watertight"] and c["shells"] == 1
    assert c["self_intersections_before"] == 0 and c["unsmoothed_vertices"] == 0
    assert c["outside_part_mm"] < 1e-9 and abs(c["volume_error_pct"]) < 0.5


def test_a_single_voxel_layer_of_a_wall_is_not_delivered_as_a_paper_thin_sheet(enclosure_draft):
    """Judge-pass log #42, on the same density (2 mm walls, 1.51 mm voxels): where the optimiser kept one
    voxel layer of a wall, the mesh had sheets a few hundredths of a millimetre thick, in panels up to
    12 × 20 mm, and the result said "Thinnest measured wall: 0.03 mm". Every triangle's wall is measured
    here, before and after. The limits are loose on purpose: the exact figures (561 mm² and 0.002 mm
    before, 5.9 mm² and 0.59 mm after, on the Mac that measured them) depend on where marching cubes puts
    each vertex."""
    import numpy as np
    from forge.topopt.reconstruct import MIN_SHEET_MM, thin_sheets

    pp, old, new = enclosure_draft
    part = pp.tess[:2]

    def walls(mesh, limit):
        return thin_sheets(mesh["P"].astype(np.float32).astype(np.float64), mesh["I"], limit, part=part)

    before = walls(old, MIN_SHEET_MM)
    assert old["checks"]["thin_walls"] is None                    # switched off: not measured, not repaired
    assert before["area_mm2"] > 300 and before["min_mm"] < 0.05   # the flakes
    assert walls(old, 0.4)["area_mm2"] > 200                      # most of them under one nozzle line

    c = new["checks"]
    after = c["thin_walls"]
    assert after == walls(new, MIN_SHEET_MM)                      # the result carries the same measurement
    assert c["sheet_samples"] > 1000                              # the layers that were given their thickness
    assert after["area_mm2"] < 0.1 * before["area_mm2"] and after["min_mm"] > 0.3
    assert walls(new, 0.4)["triangles"] == 0                      # nothing under one nozzle line is left
    assert after["own_area_mm2"] == 0.0                           # the part's own walls are 2 mm
    # and everything a delivered mesh must be
    assert c["ok"] and c["watertight"] and c["shells"] == 1 and c["self_intersections"] == 0
    assert c["outside_part_mm"] < 1e-9 and abs(c["volume_error_pct"]) < 0.5 and c["level_guard"] == 0.0
    # the same design: its volume is the voxels' either way
    assert c["volume_mm3"] == pytest.approx(old["checks"]["volume_mm3"], rel=0.01)


def test_putting_bore_walls_on_their_cylinders_never_leaves_the_surface_crossing_itself():
    """The second step that moves vertices after marching cubes. Shaft coupler, Suggest, Draft,
    print direction +Z, mirror symmetry X: its two Ø2.5 set-screw holes are 2.5 cells in radius,
    and putting their wall vertices on the exact cylinder (a move of up to half a cell) folded
    the surface through itself in 9 places at the bore mouths. Those vertices now stay where
    marching cubes put them. The density is that run's optimiser output
    (tests/data/coupler_draft_density.npz)."""
    import os
    import numpy as np
    from forge import fea
    from forge.spec import default_spec
    from forge.topopt import to_step as ts
    from forge.topopt.problem import problem_from_part
    from forge.topopt.reconstruct import reconstruct

    spec = default_spec("shaft_coupler")
    sg = fea.suggest(spec)
    setup = {"component": sg["component"], "fixtures": sg["fixtures"],
             "loads": [{"faces": sg["load_faces"], "force_n": 50.0, "direction": sg["direction"]}]}
    pp = problem_from_part(spec, setup, {"target": {"mass_fraction": 0.6}, "min_member_mm": 2.0, "resolution": "draft",
                                         "domain": "part", "keep_outs": [], "verify_quality": None,
                                         "overhang": "+z", "symmetry": "x"})
    rho = np.load(os.path.join(os.path.dirname(__file__), "data", "coupler_draft_density.npz"))["density"]
    assert rho.shape == tuple(pp.problem.shape)
    m = reconstruct(pp.problem, rho, pp.holes, pp.boundary())
    c = m["checks"]
    assert c["self_intersections_before"] > 0  # 9 on the Mac that found it
    assert ts.self_intersections(m["P"].astype(np.float32).astype(np.float64), m["I"]) == 0
    assert c["self_intersections"] == 0 and c["ok"] and c["exact_holes"] == 2
    # a few of the bore-wall vertices went back (41 of 526); the rest are still on their cylinders
    assert 0 < c["unsnapped_hole_vertices"] < 0.2 * (c["hole_vertices"] + c["unsnapped_hole_vertices"])
    assert c["outside_part_mm"] < 1e-9


def test_a_surface_that_did_not_cross_is_left_exactly_as_it_was():
    """The repair only acts where something crosses: on the cantilever benchmark nothing does, so
    every vertex is the smoothed one (or pinned), as before the fix."""
    from forge.topopt import optimize
    from forge.topopt.benchmarks import cantilever
    from forge.topopt.reconstruct import reconstruct, taubin

    p = cantilever(28, 6, 14, h=1.5, E=3500.0, nu=0.36, force=20.0, volfrac=0.4, rmin=3.0, max_iter=45)
    m = reconstruct(p, optimize(p)["density"])
    c = m["checks"]
    assert (c["self_intersections"], c["self_intersections_before"], c["unsmoothed_vertices"],
            c["unsnapped_hole_vertices"]) == (0, 0, 0, 0) and c["ok"]
    assert taubin is not None and len(m["P"]) > 1000


def test_a_step_refusal_says_why_and_what_still_works():
    from forge.routes.generative import refusal

    msg = refusal("step", {"failed": ["self_intersections"], "triangles": 24000, "self_intersections": 21})
    assert msg.startswith("No STEP file for this result: simplified to 24,000 facets, its surface still cut through "
                          "itself in 21 places.")
    assert "The STL and 3MF downloads are the full mesh and are not affected." in msg
    assert "a finer resolution or a larger minimum member size" in msg
    msg = refusal("step", {"failed": ["deviation"], "triangles": 24000, "deviation_max_mm": 0.9,
                           "deviation_back_max_mm": 0.4, "deviation_limit_mm": 0.378})
    assert "it was up to 0.90 mm from the generated mesh (the limit is 0.38 mm)" in msg
    msg = refusal("step", {"failed": ["one_solid"], "triangles": 6000})
    assert "failed its checks (one solid)" in msg and "thin walls" not in msg
    assert refusal("stl", {"ok": False}) == "Export failed verification — refusing to deliver an invalid file."


def test_updated_replies_read_switches_and_choices_in_words():
    """"Updated Gusset False → True." and "Style flange_round → pillow_block" (chip replies)."""
    from forge.spec import default_spec

    rules = RuleInterpreter()
    assert rules.interpret("Add a gusset", default_spec("bracket"), []).action.explanation == "Updated Gusset off → on."
    assert rules.interpret("Remove the base plate", default_spec("gear_pair"), []).action.explanation == "Updated Base plate on → off."
    assert rules.interpret("Make it a pillow block", default_spec("bearing_housing"), []).action.explanation == \
        "Updated Style flange round → pillow block."
    # numbers are untouched (the demo's shot 2)
    assert rules.interpret("Make it 18 mm wide and add traction grooves", _wheel(), []).action.explanation == \
        "Updated Width 15.0 → 18.0 mm; Traction grooves 0 → 24."


@pytest.mark.parametrize("tid,msg,param,factor", [
    ("snap_fit", "make it thicker", "thickness", 1.25),
    ("snap_fit", "make it 20% wider", "width", 1.2),
    ("hinge", "make it longer", "length", 1.25),
    ("hinge", "make the leaves 10% thicker", "thickness", 1.1),
    ("standoff", "make it 50% taller", "length", 1.5),
    ("sheet_metal_bracket", "make it wider", "width", 1.25),
    ("motor_mount", "make it thicker", "plate_thickness", 1.25),
    ("threaded_fastener", "make it 10% longer", "length", 1.1),
])
def test_thicker_wider_longer_on_the_newer_part_types(tid, msg, param, factor):
    """These answered "I couldn't identify a supported change" (no entry in DIM_MAP)."""
    from forge.spec import default_spec

    cur = default_spec(tid)
    r = RuleInterpreter().interpret(msg, cur, [])
    assert r.action.action == "modify" and r.errors == [], (r.action.explanation, r.errors)
    assert r.spec["params"][param] == pytest.approx(cur["params"][param] * factor)
    changed = [k for k in cur["params"] if r.spec["params"][k] != cur["params"][k]]
    assert changed == [param]  # nothing else moved


# ---- two requests at once: a job that overruns must not fail the one beside it (log #62) ----

def test_a_job_stopped_by_someone_elses_timeout_is_run_again():
    """A process pool can't stop one task: when a job overruns its limit every worker is killed.
    The job beside it used to fail with "CAD worker crashed: A process in the process pool was
    terminated abruptly" (seen in the app: a bolt build hit 45 s while a finite-element run was
    going). It did nothing wrong, so it is run again in the new pool."""
    import threading
    import time

    from forge import worker
    from forge.spec import default_spec

    pool = worker.CadPool(2)
    try:
        pool.warm()  # both workers are up, so the slow job is really running when the other overruns
        out: dict = {}

        def bystander() -> None:
            try:
                out["build"] = pool.run_sync("build", default_spec("gear_pair"), timeout=120)  # takes seconds
            except Exception as e:  # noqa: BLE001
                out["error"] = e

        t = threading.Thread(target=bystander)
        t.start()
        time.sleep(0.4)
        with pytest.raises(worker.CadTimeout):
            pool.run_sync("build", default_spec("spur_gear"), timeout=0.01)  # someone else's job overruns
        t.join(120)
        assert "error" not in out, out.get("error")
        assert [c["name"] for c in out["build"]["analysis"]["components"]] == ["Pinion", "Gear", "Base plate"]
        # and the next request finds a working pool
        assert pool.run_sync("build", default_spec("bracket"))["analysis"]["totals"]["mass_g"] == pytest.approx(11.34, abs=0.01)
    finally:
        pool.shutdown()


def test_a_bystanders_cleanup_leaves_the_new_pool_alone():
    """The stopped job's own error handling called `_reset()`, which killed whatever pool was
    current by then: the new one, with the next visitor's job in it."""
    from forge import worker
    from forge.spec import default_spec

    pool = worker.CadPool(1)
    try:
        first = pool._get()
        pool._reset(first, timed_out=True)  # killed for a job that overran
        second = pool._get()                # the next request has started a new pool
        pool._reset(first)                  # a job of the first pool cleans up after itself
        assert pool._pool is second
        assert pool.run_sync("build", default_spec("bracket"))["spec"]["template"] == "bracket"
    finally:
        pool.shutdown()


# ---- the bolt's own suggestion chip ran into the 45 s build limit (log #63) -----------------

def _chips(template: str) -> list[str]:
    """The suggestion chips the Assistant tab shows for a part type (frontend/src/lib/suggest.ts)."""
    from chips import chips
    return chips()[template]


def test_the_bolt_chips_stay_clear_of_the_length_whose_thread_meshes_to_700k_triangles():
    """An M8 bolt threaded over 50 mm is a bad case for the kernel's mesher: 711,000 triangles
    and 45 to 48 s in a fresh worker, against 335,000 at 45 mm and 461,000 at 55 mm, so the
    chip "Make it 50 mm long" ended in "CAD operation exceeded 45 s" whenever the machine was
    busy. "Make it M10" took 22 s on the same Mac (388,000 triangles), too close to the limit
    for a small server. The chips now ask for 40 mm and M6; every chip of the bolt must give a
    part whose mesh is far below that (measured: at most 210,000 triangles, 12 s)."""
    from forge import engine
    from forge.spec import default_spec

    rules, cur = RuleInterpreter(), default_spec("threaded_fastener")
    chips = _chips("threaded_fastener")
    assert len(chips) == 4 and "Make it 50 mm long" not in chips and "Make it M10" not in chips
    for msg in chips:
        r = rules.interpret(msg, cur, [])
        assert r.action.action == "modify" and r.errors == [], (msg, r.action.explanation)
        mesh = engine.build_design(r.spec)["components"][0]["mesh"]
        assert mesh["triangle_count"] < 300_000, (msg, mesh["triangle_count"])


def test_sizing_refusal_names_part_types_not_ids():
    """"Make it as light as possible for 5 kg" on a wheel answered "No sizing parameter for a
    Motor Wheel; supported: bearing_housing, bracket, custom, enclosure, mounting_plate."."""
    from forge import fea
    from forge.engine import DesignError
    from forge.spec import default_spec

    with pytest.raises(DesignError) as e:
        fea.optimize(default_spec("wheel"), 49.05, 2.0)
    assert str(e.value) == ("Sizing isn't available for a Motor Wheel: it has no single thickness to size. It works on: "
                            "Bearing Housing, L-Bracket, Custom Part (feature-based), Electronics Enclosure, Mounting Plate.")
