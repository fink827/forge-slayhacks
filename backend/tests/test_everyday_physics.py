"""The physics behind the everyday objects' replies, worked here by hand from the sizes alone and compared with what
FORGE says, refuses and builds. docs/evidence/everyday-checks-2026-12-16.md has the runs these came from."""
from __future__ import annotations

import math

import cadquery as cq
import pytest

from forge import everyday as E, fea
from forge.ai import RuleInterpreter
from forge.engine import build_components

R = RuleInterpreter()
G = 9.81


def made(msg):
    r = R.interpret(msg, None)
    assert r.spec is not None and not r.errors, (msg, r.errors)
    return r, E.recipe_of(r.spec)[1]


def notes(r):
    return " ".join(r.action.assumptions)


def bend(w, t):
    return math.ceil(math.hypot(w, t) / 2 + 1)


# ----------------------------------------------------------------------------- the desk hook's screw hole
def desk_net_stress(p, kg):
    """By hand: load at mid-reach, the plate held at its first screw 9 mm past the bend, where the hole leaves w − d."""
    a = p["reach"] / 2 + bend(p["width"], p["thickness"]) + 9
    return 6 * kg * G * a / ((p["width"] - p["hole"]) * p["thickness"] ** 2)


def test_the_desk_hook_is_judged_on_the_width_left_beside_its_screw_hole():
    # 6 × 156.96 N × 46.5 mm / (20.5 mm × 8.5² mm²) = 29.6 MPa: 50 / 29.6 = 1.69, under the 2 FORGE refuses below
    p = {"width": 25.0, "thickness": 8.5, "reach": 45.0, "hole": 4.5}
    assert desk_net_stress(p, 16) == pytest.approx(29.57, abs=0.01)
    r = R.interpret("a desk hook for 16 kg, 25 mm wide, 8.5 mm thick", None)
    assert r.spec is None and "20.5 mm of it beside the screw hole" in r.errors[0] and "a safety factor of 1.7" in r.errors[0]
    assert "hung at the middle of the reach" in r.errors[0]
    # sized for a load: the strap FORGE chooses reaches its aim of 4 on the net section, and one step thinner does not
    r, p = made("an under-desk hook for 8 kg")
    assert 50 / desk_net_stress(p, 8) >= E.SF_AIM > 50 / desk_net_stress({**p, "thickness": p["thickness"] - 0.5}, 8)
    assert f"gives {desk_net_stress(p, 8):.0f} MPa at the first screw: a safety factor of {50 / desk_net_stress(p, 8):.1f}" in notes(r)
    assert "σ = 6·F·a / ((w − d)·t²)" in notes(r) and "For 8 kg hung at the middle of the reach" in notes(r)
    # and the stress it shows without a load is the same section's
    r, p = made("an under-desk hook")
    assert f"Beam estimate: {desk_net_stress(p, 1):.1f} MPa of bending at the first screw per kilogram hung at the middle of the reach" in notes(r)
    assert E.hook_stress(p, E.desk_arm(p), p["hole"]) == pytest.approx(desk_net_stress(p, 1))
    r, p3 = made("an under-desk hook with 3 mm holes")           # a smaller hole leaves more of the strap
    assert desk_net_stress(p3, 1) < desk_net_stress(p, 1) and f"{desk_net_stress(p3, 1):.1f} MPa" in notes(r)


def test_the_wall_hooks_screw_holes_are_not_in_the_section_it_is_judged_on():
    """The wall hook is judged where its lower bend meets the back. Its screws are above the tip: the lower one at least
    8 mm plus the hole's radius above it, so the hole is clear of the bend whatever the sizes."""
    for sizes in ({}, {"width": 14, "thickness": 12}, {"width": 60, "thickness": 3, "reach": 120, "tip": 60, "height": 140}):
        spec = E.resize(made("a wall hook")[0].spec, sizes)[0] if sizes else made("a wall hook")[0].spec
        p = E.recipe_of(spec)[1]
        lower = p["height"] - 35.0
        assert lower - p["hole"] / 2 >= p["tip"] + p["thickness"] / 2 + 8 - 1e-9 and p["tip"] >= bend(p["width"], p["thickness"]) + 3


# ----------------------------------------------------------------------------- the knob's set screw
def test_a_round_shafts_set_screw_meets_the_shaft():
    r = R.interpret("a knob for a round shaft, stem length 20 mm, hole depth 4 mm", None)
    assert r.spec is None and "the set screw must meet the shaft inside it (it is 4 mm)" in r.errors[0]
    with pytest.raises(Exception) as e:                         # and the same change in Params is refused
        E.resize(made("a knob for a round shaft")[0].spec, {"stem": 20, "bore_depth": 4})
    assert "set screw must meet the shaft" in " ".join(getattr(e.value, "errors", []))
    for msg in ("a knob for a round shaft, stem length 20 mm, hole depth 6 mm", "a knob for a round shaft", "a knob for a round shaft, stem length 6 mm"):
        r, p = made(msg)
        total, bore = p["height"] + p["stem"], p["shaft"] + E.SNUG
        z = total - min(p["stem"], p["bore_depth"]) / 2          # by hand: the middle of the stem's part the shaft is in
        assert total - p["bore_depth"] + 1.25 <= z - 1e-9 and z + 1.25 <= total and z - 1.25 >= total - p["stem"]
        shape = build_components(r.spec)[1][0].shape
        wall = bore / 2 + 1.0                                    # a point of the stem's wall on the screw's line: drilled away
        assert not shape.isInside(cq.Vector(0, wall, z)) and shape.isInside(cq.Vector(0, -wall, z))


# ----------------------------------------------------------------------------- screws are named only for the hole that takes them
def test_screw_advice_follows_the_hole_that_is_there():
    assert "4.5 mm holes for 4 mm wood screws" in notes(made("an under-desk hook")[0])
    assert "4.5 mm holes for 4 mm screws" in notes(made("a wall hook")[0]) and "4.5 mm holes for 4 mm screws" in notes(made("a cup holder")[0])
    assert "(M4 tap-drill size: the screws cut their thread)" in notes(made("a drawer handle")[0])
    for msg in ("an under-desk hook with 3 mm holes", "a wall hook with 6 mm holes", "a cup holder with 3 mm holes"):
        assert "4 mm" not in notes(made(msg)[0]).split("Beam estimate")[0].split("; the")[0], msg
    said = notes(made("a drawer handle with 4.5 mm holes")[0])
    assert "M4" not in said and "cut their thread" not in said and "into 4.5 mm holes 12 mm deep (not a tap-drill size FORGE lists" in said
    assert "(M6 tap-drill size: the screws cut their thread)" in notes(made("a drawer handle with 5 mm holes")[0])   # 6 − 1 = 5.0


# ----------------------------------------------------------------------------- a push that cannot tip the stand
def test_a_stand_that_a_push_cannot_tip_back_says_so_and_never_inf():
    r, p = made("a phone stand 300 mm deep at 45 degrees")
    a = math.radians(45)
    top = (18 + 160 * math.cos(a) - 12 * math.sin(a), 4 + 160 * math.sin(a) + 12 * math.cos(a))   # the phone's top front edge
    arm = top[1] * math.sin(a) + (top[0] - 300) * math.cos(a)     # of a push square on the screen, about the rear edge
    assert arm == pytest.approx(-36.6, abs=0.05)                  # it passes inside the rear edge: the push presses the stand down
    assert "inf" not in notes(r) and "nan" not in notes(r) and "cannot tip it back" in notes(r) and "tips it back" not in notes(r)
    assert "a push over 1.9 N on the top of the screen tips it back" in notes(made("a stand for my phone")[0])


# ----------------------------------------------------------------------------- the bends of the hooks
def winkler(R_c, t):
    """Curved-beam theory (Winkler–Bach) for a rectangle bent to centre-line radius R_c: the inside fibre's stress over
    the straight beam's 6·M / (w·t²). Neutral radius rn = t / ln(ro / ri); σ_i = M·(rn − ri) / (A·(R_c − rn)·ri)."""
    ri, ro = R_c - t / 2, R_c + t / 2
    rn = t / math.log(ro / ri)
    return (rn - ri) / (t * (R_c - rn) * ri) * t * t / 6


def test_the_bend_factor_is_curved_beam_theory():
    assert winkler(14, 5) == pytest.approx(1.134, abs=0.001) and winkler(11, 12) == pytest.approx(1.61, abs=0.005)
    assert winkler(1000, 5) == pytest.approx(1.0, abs=0.002)                      # a straight strap
    for w, t in ((25, 5), (14, 12), (60, 12), (14, 3), (25, 10)):
        assert E.bend_factor({"width": w, "thickness": t}) == pytest.approx(winkler(bend(w, t), t), rel=1e-9)
    # the wall hook's estimate carries it, and says so
    r, p = made("a wall hook")
    by_hand = winkler(14, 5) * 6 * G * 19 / (25 * 5 ** 2)
    assert by_hand == pytest.approx(2.03, abs=0.005) and f"Beam estimate: {by_hand:.1f} MPa" in notes(r) and "k = 1.13 for the inside of the bend" in notes(r)
    # a thicker strap has a tighter bend for its thickness: 20 kg needs 10 mm, where a straight strap's formula stopped at 8.5
    r, p = made("a wall hook for 20 kg")
    sf = lambda t: 50 / (winkler(bend(25, t), t) * 6 * 20 * G * 19 / (25 * t * t))   # noqa: E731
    assert p["thickness"] == 10 and sf(10) >= 4 > sf(9.5) and 3.2 < sf(8.5) < 3.3


def test_the_desk_hook_is_judged_in_its_bend_where_that_is_worse_than_at_the_screw():
    spec = E.resize(made("an under-desk hook")[0].spec, {"width": 20, "thickness": 12, "reach": 200, "drop": 60})[0]
    p = E.recipe_of(spec)[1]
    r_c = bend(20, 12)
    at_screw = 6 * G * (100 + r_c + 9) / ((20 - 4.5) * 144)
    in_bend = winkler(r_c, 12) * 6 * G * (100 + r_c) / (20 * 144)
    assert in_bend > at_screw and E.desk_section(p)["where"] == "in the bend under the plate"
    assert E.hook_stress(p, **{k: v for k, v in E.desk_section(p).items() if k != "where"}) == pytest.approx(in_bend)
    assert E.desk_section(made("an under-desk hook")[1])["where"] == "at the first screw"       # the default: 5.2 against 3.9 MPa per kg


@pytest.mark.skipif(not fea.available(), reason="needs gmsh")
def test_a_thick_hooks_bend_in_the_finite_element_run():
    """A wall hook 14 mm wide and 12 mm thick, 5 kg, normal mesh, FORGE's suggested supports. The run's highest stress away
    from the supports is in the bend: within a quarter of the curved-beam estimate, and more than a quarter over the straight
    strap's 6·F·a / (w·t²) that the reply gave before."""
    spec = E.resize(made("a wall hook")[0].spec, {"width": 14, "thickness": 12})[0]
    p = E.recipe_of(spec)[1]
    s = fea.suggest(spec)
    out = fea.run_fea(spec, {"fixtures": s["fixtures"], "quality": "normal",
                             "loads": [{"faces": s["load_faces"], "force_n": 5 * G, "direction": s["direction"]}]})["results"]
    straight = 6 * 5 * G * 19 / (14 * 144)
    sec = E.wall_section(p)
    says = E.hook_stress(p, sec["arm"], sec["hole"], sec["k"]) * 5
    assert says == pytest.approx(winkler(11, 12) * straight) and out["smooth_von_mises_mpa"] == pytest.approx(says, rel=0.25)
    assert out["smooth_von_mises_mpa"] > 1.25 * straight


def test_the_desk_hooks_strength_check_holds_it_by_its_screws():
    r, p = made("an under-desk hook")
    s = fea.suggest(r.spec)
    faces = {f["id"]: f for f in fea._faces_info(build_components(r.spec)[1][0].shape)}
    assert len(s["fixtures"]) == 2 and all(faces[i].get("hole") and faces[i]["radius"] == pytest.approx(p["hole"] / 2) for i in s["fixtures"])
    assert "held at its two screw holes" in s["description"]


# ----------------------------------------------------------------------------- tipping, against the CAD kernel's solid
def _solid(spec):
    shape = build_components(spec)[1][0].shape
    c = cq.Shape.centerOfMass(shape)
    return shape.Volume() * 1.24 / 1000, c


@pytest.mark.parametrize("msg, sizes, device", [
    ("a stand for my phone", {}, E.PHONE),
    ("a stand for my tablet", {}, E.TABLET),
    ("a stand for my phone", {"height": 150, "angle": 80, "depth": 60, "thickness": 2.4}, E.PHONE),       # tall and upright on the shallowest base
    ("a stand for my tablet", {"height": 250, "angle": 60, "depth": 230}, E.TABLET),
    ("a stand for my phone", {"width": 40, "thickness": 2.4}, {**E.PHONE, "mass_g": 2000.0}),              # the narrowest base, a heavy device
])
def test_the_stands_tipping_push_from_the_cad_solid(msg, sizes, device):
    """Mass and centre of mass from the kernel's solid, the device as a slab leaning in the corner, moments about the rear
    edge of the base: the reply's push is within 1 % of that."""
    spec = E.resize(made(msg)[0].spec, sizes)[0] if sizes else made(msg)[0].spec
    p = E.recipe_of(spec)[1]
    m, c = _solid(spec)
    a, t = math.radians(p["angle"]), p["thickness"]
    foot = t + p["slot"]
    dx = foot + device["tall"] / 2 * math.cos(a) - device["thick"] / 2 * math.sin(a)
    top = (foot + device["tall"] * math.cos(a) - device["thick"] * math.sin(a), t + device["tall"] * math.sin(a) + device["thick"] * math.cos(a))
    weight = (m + device["mass_g"]) / 1000 * G
    cx = (m * c.x + device["mass_g"] * dx) / (m + device["mass_g"])
    tip = weight * (p["depth"] - cx) / (top[1] * math.sin(a) + (top[0] - p["depth"]) * math.cos(a))
    s = E.stand_statics(p, "pla", device)
    assert s["mass_g"] == pytest.approx(m, rel=0.005) and s["margin_rear"] == pytest.approx(p["depth"] - cx, abs=0.1)
    assert s["tip_n"] == pytest.approx(tip, rel=0.01) and abs(c.y) < 1e-6


def test_the_headphone_stands_tipping_push_from_the_cad_solid():
    for sizes, grams in (({}, 300.0), ({"height": 300, "top": 140, "band": 90, "post": 16}, 2000.0), ({"height": 150, "base": 220, "post": 50}, 300.0)):
        spec = E.resize(made("a headphone stand")[0].spec, sizes)[0] if sizes else made("a headphone stand")[0].spec
        p = E.recipe_of(spec)[1]
        m, c = _solid(spec)
        assert abs(c.x) < 1e-6 and abs(c.y) < 1e-6               # its weight acts at the middle of the base: the lever is half the base
        assert E.headphone_statics(p, "pla", grams)["tip_n"] == pytest.approx((m + grams) / 1000 * G * (p["base"] / 2) / p["height"], rel=0.002)
    with pytest.raises(Exception):                               # the tallest stand on the narrowest base is refused: under 1 N tips it
        E.resize(made("a headphone stand")[0].spec, {"height": 300, "base": 80, "top": 30})


def test_tipping_notes_say_the_stand_may_slide_first():
    """By hand for the default phone stand: 0.32 kg stands on the table; a push square on a 65° screen slides it when
    F·sin 65° = μ·(W + F·cos 65°), 0.76 N at μ = 0.2, under the 1.9 N that tips it. The reply does not calculate friction and says so."""
    r, p = made("a stand for my phone")
    s = E.stand_statics(p, "pla", E.PHONE)
    W, a = (s["mass_g"] + 230) / 1000 * G, math.radians(65)
    slide = 0.2 * W / (math.sin(a) - 0.2 * math.cos(a))
    assert slide == pytest.approx(0.76, abs=0.01) and slide < s["tip_n"]
    assert "tips it back, unless it slides first (friction is not calculated)" in notes(r)
    assert "tips it, unless it slides first (friction is not calculated)" in notes(made("a headphone stand")[0])
