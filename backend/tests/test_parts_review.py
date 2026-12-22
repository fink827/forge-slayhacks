"""The independent review of the single-part engineering code (2026-12-08), each finding reproduced
against a reference worked out here, not with FORGE's own formula. Written before the fixes; every
test failed on the code as it was before the fixes unless it says otherwise."""
from __future__ import annotations

import base64
import math
from unittest.mock import patch

import cadquery as cq
import numpy as np
import pytest

from forge import engine, fasteners, fea, requirements, review
from forge.engine import build_design
from forge.materials import get_material
from forge.spec import default_spec, resolve
from forge.templates import TEMPLATES
from forge.threads import iso, thread_dims


def spec(template, material=None, **params):
    s = default_spec(template)
    s["params"].update(params)
    if material:
        s["material"] = material
    return s


def checks(template, material=None, **params):
    return {c["id"]: c for c in build_design(spec(template, material, **params))["analysis"]["checks"]}


def errors(template, **params):
    return resolve(spec(template, **params)).errors


# ----------------------------------------------------------------------------- strength: a neck
A = 4.0    # side of the square neck
LN = 16.0  # its length
BLOCK = 40.0


def _neck(direction, stress_mpa, h=5.0):
    """Two 40 mm steel cubes joined by a 4 × 4 × 16 mm neck (0.2 % of the volume), the far face of
    one held and a force on the far face of the other. `stress_mpa`: the beam-theory stress wanted
    in the neck: F / A² for a pull, 6 M / A³ at the neck's middle for a push across."""
    b = cq.Workplane("XY").box(BLOCK, BLOCK, BLOCK)
    shape = (b.union(cq.Workplane("XY").box(LN + 2, A, A).translate(((BLOCK + LN) / 2, 0, 0)))
             .union(b.translate((BLOCK + LN, 0, 0)))).val()
    arm = BLOCK + LN / 2
    force = stress_mpa * A ** 2 if direction[0] else stress_mpa * A ** 3 / 6 / arm
    X, tets, surf = fea._mesh(shape, h, 12)
    if h > 1:  # a mesh size that puts several elements across the neck, only there
        X, tets, surf = _fine_neck_mesh(shape)
    faces = shape.Faces()
    fix = next(i for i, f in enumerate(faces) if f.Center().x < -BLOCK / 2 + 1e-6)
    load = next(i for i, f in enumerate(faces) if f.Center().x > 1.5 * BLOCK + LN - 1e-6)
    m = fea._match_faces(shape, surf, [fix, load])
    mat = get_material("steel1018")
    a = fea._analyse_mesh(X, tets, surf[m[fix]][2], [{"tri": surf[m[load]][2], "force_n": force, "direction": direction}], mat)
    a["mesh"]["size_mm"] = 1.0
    return a, force


def _fine_neck_mesh(shape):
    import gmsh

    real = gmsh.model.mesh.generate

    def generate(dim):
        f = gmsh.model.mesh.field
        f.add("Box", 1)
        for k, v in {"VIn": 1.0, "VOut": 8.0, "XMin": 19, "XMax": 37, "YMin": -3, "YMax": 3, "ZMin": -3, "ZMax": 3,
                     "Thickness": 12}.items():
            f.setNumber(1, k, v)
        f.setAsBackgroundMesh(1)
        real(dim)

    with patch.object(gmsh.model.mesh, "generate", generate):
        return fea._mesh(shape, 8.0, 12)


def _graded(a, force, target=2):
    setup = {"component": "x", "fixtures": [0], "load_faces": [1], "direction": [1, 0, 0], "description": "a neck"}
    with patch.object(fea, "suggest", return_value=setup), patch.object(fea, "run_fea", return_value=a):
        return requirements.load_rows({}, {"force_n": force, "min_safety_factor": target})["rows"][0]


@pytest.mark.parametrize("direction, wanted", [([1, 0, 0], 0.7), ([0, 0, 1], 0.5)], ids=["pulled", "bent"])
def test_a_neck_too_small_for_the_percentile_cannot_pass(direction, wanted):
    """Finding U1. The neck is over the yield strength by beam theory; the 99th percentile by volume
    never sees it and read a comfortable factor."""
    strength = get_material("steel1018")["yield_mpa"]
    a, force = _neck(direction, strength / wanted)
    assert a["results"]["safety_factor_p99"] > 5  # what the old verdict rested on
    row = _graded(a, force)
    assert not row["passed"]
    from forge.topopt.pipeline import stress_check

    out, notes = stress_check({k: a[k] for k in ("results", "material")}, 1.0)
    assert not out["ok"] and notes
    g = fea.governing(a["results"])
    assert g["safety_factor"] == pytest.approx(wanted, rel=0.25)  # the beam-theory value


def test_a_pulled_neck_below_the_target_but_not_yielding_cannot_pass_either():
    """The whole section of the neck is at strength / 1.5: no reading of the stress field makes that 2."""
    a, force = _neck([1, 0, 0], get_material("steel1018")["yield_mpa"] / 1.5)
    assert a["results"]["safety_factor_p99"] > 5 and not _graded(a, force)["passed"]
    assert fea.governing(a["results"])["safety_factor"] == pytest.approx(1.5, rel=0.1)
    assert _graded(a, force, target=1.2)["passed"]


def test_a_rigid_support_alone_does_not_fail_a_part():
    """The other side of U1 (passes before and after the gate's thresholds): a plain cantilever's
    peak at its clamped edge is an artefact, and grows as the mesh is refined."""
    s = {"template": "bracket", "material": "petg", "params": {}}
    r = fea.run_fea(s, requirements.strength_setup(fea.suggest(s), 50.0, "normal"))["results"]
    assert r["safety_factor"] < 0.5 * r["safety_factor_p99"]
    assert fea.governing(r)["safety_factor"] == r["safety_factor_p99"] and fea.governing(r)["reason"] is None
    assert r["peak_at"] == "support"


# ----------------------------------------------------------------------------- recovery from the solution
TET = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
NONE = np.empty((0, 3), dtype=int)


def _recovered(X, tets, fix, field):
    """What FORGE reports for a displacement field given on the P2 nodes."""
    def prescribed(_K, _fixed, locs, *_a):
        return lambda _f: field(locs).T.ravel()

    with patch.object(fea, "_solver", side_effect=prescribed):
        return fea._analyse_mesh(X, tets, fix, [], dict(get_material("steel1018"), e_mpa=100, nu=0))["results"]


def test_deflection_between_the_corners_counts():
    """Finding U2: u = 0.04 x (1 − x) is zero at every corner and 0.01 at x = ½. With x (1 − x) (x − y
    shifted) the largest value is not at a node at all, and still has to be found."""
    r = _recovered(TET, np.array([[0, 1, 2, 3]]), np.array([[0, 2, 3]]),
                   lambda x: np.array([0.04 * x[0] * (1 - x[0]), 0 * x[0], 0 * x[0]]))
    assert r["max_displacement_mm"] == pytest.approx(0.01, rel=1e-9)
    # 0.04 x (1.5 − x) peaks at x = 0.75, between the nodes at ½ and 1: 0.0225 there, 0.02 at both
    r = _recovered(TET, np.array([[0, 1, 2, 3]]), NONE, lambda x: np.array([0.04 * x[0] * (1.5 - x[0]), 0 * x[0], 0 * x[0]]))
    assert r["max_displacement_mm"] == pytest.approx(0.0225, rel=2e-3)


def test_two_faces_with_one_centre_and_area_are_told_apart():
    """Finding W1: a disc of radius 1 and a ring of radii 2 and √5 around it: both π mm², one centre.
    Here through the real mesher."""
    part = (cq.Workplane("XY").circle(3).extrude(1)
            .union(cq.Workplane("XY").workplane(offset=1).circle(1).extrude(1))
            .union(cq.Workplane("XY").workplane(offset=1).circle(math.sqrt(5)).circle(2).extrude(1))).val()
    ids = [i for i, f in enumerate(part.Faces()) if abs(f.Center().z - 2) < 1e-8]
    X, _, surf = fea._mesh(part, 0.6, 12)
    m = fea._match_faces(part, surf, ids)
    assert len(set(m.values())) == 2
    assert all(len(rec) == 3 for rec in surf.values())   # systems/strength.py unpacks three
    for i in ids:
        r = np.linalg.norm(X[surf[m[i]][2]].mean(axis=1)[:, :2], axis=1)
        assert (r.max() < 1) if len(part.Faces()[i].Wires()) == 1 else (r.min() > 1.5)
    # records without a mesh to look at: refused, not guessed
    bare = {j: (np.array([0., 0., 2.]), math.pi, NONE) for j in (9, 12)}
    with pytest.raises(engine.DesignError, match="same centre and area"):
        fea._match_faces(part, bare, ids)


def test_surface_over_strength_is_the_clipped_area():
    """Finding W3: 400, 100 and 100 MPa at the corners, 250 MPa allowed. The line of 250 MPa crosses two
    sides at half their length: a quarter of the triangle is over. The second triangle (100, 400, 400)
    is the other way round: three quarters."""
    from forge.topopt.pipeline import stress_check

    def b64(a, t):
        return base64.b64encode(np.array(a, t).tobytes()).decode()

    res = {"safety_factor_p99": 3.0, "p99_von_mises_mpa": 80.0, "max_von_mises_mpa": 400.0, "safety_factor": 0.6}
    for vm, pct in (([400, 100, 100], 25), ([100, 400, 400], 75), ([300, 300, 300], 100), ([100, 250, 90], 0)):
        out, notes = stress_check({"results": res, "material": {"strength_mpa": 250.0}, "surface": {
            "positions": b64([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32), "indices": b64([[0, 1, 2]], np.uint32),
            "von_mises": b64(vm, np.float32)}}, 1.0)
        assert out["surface_over_strength_pct"] == pytest.approx(pct, abs=1e-6)
        assert any("above the material's strength" in n for n in notes) == (pct > 0)


def test_modal_notes_do_not_claim_convergence():
    """Finding M4: nothing compares two meshes, so the result must not say the frequencies settled."""
    s = {"template": "custom", "material": "al6061", "params": {"base_shape": "box", "length": 60, "width": 20, "height": 5}}
    text = " ".join(fea.modal(s, {"fixtures": [], "quality": "coarse", "modes": 2})["notes"])
    assert "not checked on a finer mesh" in text and "settle within a few percent" not in text


# ----------------------------------------------------------------------------- measured checks
def _faces_mesh(shape):
    P, I, ranges = [], [], []
    for f in shape.Faces():
        v, t = f.tessellate(0.01)
        ranges.append([len(I), len(t)])
        I += [[a + len(P) for a in tri] for tri in t]
        P += [x.toTuple() for x in v]
    return np.array(P), np.array(I), ranges


def test_a_small_thin_tab_is_measured():
    """Finding U3: a 2 × 2 × 0.5 mm tab on a 900 mm plate. Area-weighted samples never land on it."""
    plate = cq.Workplane("XY").box(900, 900, 10, centered=(False, False, False))
    part = plate.union(cq.Workplane("XY").box(3, 2, .5, centered=(False, False, False)).translate((899, 450, 4))).val()
    P, I, ranges = _faces_mesh(part)
    assert engine.wall_thickness(P, I, faces=ranges)["min"] == pytest.approx(0.5, abs=1e-3)


def test_low_bed_contact_is_not_a_pass():
    """Finding U8: a 2 mm cube touches the bed with 4 mm², under the check's own 20 mm² rule."""
    c = checks("custom", base_shape="box", length=2, width=2, height=2)["orientation"]
    assert c["status"] == "warn" and "bed contact" in c["detail"] and "brim" in c["detail"]
    assert checks("custom", base_shape="box", length=20, width=20, height=20)["orientation"]["status"] == "pass"


def test_mass_is_not_called_exact():
    """Finding M2: the volume is integrated numerically (1.7 parts in 10⁶ off on a helical gear)."""
    out = requirements.evaluate(spec("custom", base_shape="box", length=20, width=20, height=20), {"max_mass_g": 100})
    assert "exact solid" not in out["results"][0]["how"] and "integrated numerically" in out["results"][0]["how"]
    assert "volume and area are exact" not in out["measured"]["how"]


# ----------------------------------------------------------------------------- templates
def test_a_hole_under_the_gusset_is_reported():
    """Finding U4, on FORGE's own example request: the base hole at x = 4 + 36/4 = 13 mm is under the rib
    (4 to 24 mm). Measured here: a screw-sized probe just above the plate runs into the rib."""
    p = dict(base_length=40, upright_height=50, width=30, thickness=4, hole_diameter=4.5, gusset=True)
    part = TEMPLATES["bracket"].build(resolve(spec("bracket", **p)).params)[0].shape
    assert part.intersect(cq.Solid.makeCylinder(1, 1, cq.Vector(13, 15, 4.1))).Volume() == pytest.approx(math.pi, rel=1e-6)
    c = checks("bracket", **p)["gusset_access"]
    assert c["status"] == "warn" and "1 of 2 base holes" in c["detail"] and "1 of 2 upright holes" in c["detail"]
    # no hole of a leg left usable: a fail. Out of the rib's way, with room for the head: a pass
    assert checks("bracket", **{**p, "gusset_size": 33})["gusset_access"]["status"] == "fail"
    assert checks("bracket", **{**p, "gusset_size": 4})["gusset_access"]["status"] == "pass"
    assert "gusset_access" not in checks("bracket")
    # both cures are offered, and both are the user's decision: a rib takes load
    opts = review.options(resolve(spec("bracket", **p)).canonical(), "gusset_access")
    assert [o["changes"][0]["param"] for o in opts] == ["gusset_size", "gusset"] and all(o["ask"] for o in opts)
    # a slot reaches further towards the corner than a round hole
    q = {**p, "upright_height": 80, "gusset_size": 14, "base_holes": 0, "bend_radius": 0}
    assert checks("bracket", **q)["gusset_access"]["status"] == "pass"
    assert checks("bracket", **{**q, "slotted_holes": True, "slot_length": 12})["gusset_access"]["status"] == "warn"


def test_bracket_edge_rule_is_the_one_it_states():
    """Finding W10: 1.5 d from the centre is a ligament of d: 5.5 mm meets 5 mm, 4.9 does not."""
    assert checks("bracket", width=16, hole_diameter=5)["edge_dist"]["status"] == "pass"
    assert checks("bracket", width=14.8, hole_diameter=5)["edge_dist"]["status"] == "warn"


def test_hex_bore_wall_is_measured_at_the_corners():
    """Finding U5: Ø20 around a 15 mm hex: 10 − 15/√3 = 1.340 mm at the corners, under the 1.5 mm floor."""
    p = dict(outer_diameter=20, bore_a_type="hex", bore_a_diameter=15, bore_clearance=0, set_screws=0, chamfer=0)
    assert any("1.34 mm" in e for e in errors("shaft_coupler", **p))
    c = checks("shaft_coupler", **{**p, "outer_diameter": 22})
    assert c["wall_a"]["detail"].startswith(f"{11 - 15 / math.sqrt(3):.2f} mm") and c["wall_a"]["status"] == "warn"
    assert not errors("shaft_coupler", **{**p, "bore_a_type": "round"})


def test_slit_coupler_gets_no_closed_tube_torsion():
    """Finding W4: a slit tube is an open section: at Ø154 / Ø150, 2π·76·2³/3 ≈ 1273 mm⁴ against 5.5 million."""
    c = checks("shaft_coupler", clamp_slot=True)["torsion"]
    assert c["status"] == "info" and "MPa" not in c["detail"] and "J =" not in c["detail"] and "slit" in c["detail"]
    # a hex bore: the closed tube around its corners, the smaller (safe) section
    J = math.pi * (19 ** 4 - (2 * 8.15 / math.sqrt(3)) ** 4) / 32
    assert f"J = {J:.0f} mm⁴" in checks("shaft_coupler", bore_b_type="hex")["torsion"]["detail"]


def test_bend_radius_depends_on_the_material():
    """Finding U6: the check's own text asks 2 to 3 × T of 6061-T6 and passed it at 1 × T."""
    assert checks("sheet_metal_bracket", "al6061", thickness=2, bend_radius=2)["bend_radius"]["status"] == "warn"
    assert checks("sheet_metal_bracket", "al6061", thickness=2, bend_radius=4)["bend_radius"]["status"] == "pass"
    assert checks("sheet_metal_bracket", "steel1018", thickness=2, bend_radius=2)["bend_radius"]["status"] == "pass"
    assert checks("sheet_metal_bracket", "steel1018", thickness=2, bend_radius=1)["bend_radius"]["status"] == "warn"


def test_blank_length_is_an_estimate():
    """Finding M1: the same bent part has a blank of 66.524 mm at K = 0.44 and 66.712 at 0.50."""
    c = checks("sheet_metal_bracket")["flat_length"]
    assert c["kind"] == "estimate" and "K = 0.44" in c["detail"]


@pytest.mark.parametrize("form, flip", [("u_channel", 1), ("z_bracket", -1)])
def test_two_bend_blank_against_the_drawn_profile(form, flip):
    """The weak test: blank length and bend lines of a 60° two-bend part, from the tangent points of the
    drawn profile and arcs of the neutral radius, without `bend_math`. (Passes before the fixes: the
    arithmetic was right. A wrong bend allowance in the code fails it.)"""
    T, R, K, th = 1.5, 3.0, 0.4, math.radians(60)
    a, b, c = 30.0, 45.0, 25.0
    # walk the outside mould line; each corner's tangent point lies (R + T)·tan(θ/2) before and after it
    corners = [np.zeros(2)]
    ang = 0.0
    for length, turn in ((a, th), (b, flip * th), (c, 0)):
        corners.append(corners[-1] + length * np.array([math.cos(ang), math.sin(ang)]))
        ang += turn
    back = (R + T) * math.sin(th / 2) / math.cos(th / 2)
    flats = [np.linalg.norm(q - p) - n * back for p, q, n in zip(corners, corners[1:], (1, 2, 1))]
    arc = (R + K * T) * th
    fp = TEMPLATES["sheet_metal_bracket"].flat_pattern(resolve(spec(
        "sheet_metal_bracket", form=form, thickness=T, bend_radius=R, k_factor=K, bend_angle=60, flange_a=a, flange_b=b,
        flange_c=c, holes_a=0, holes_b=0, holes_c=0)).params)
    assert fp["length"] == pytest.approx(sum(flats) + 2 * arc, abs=1e-9)
    assert fp["length"] == pytest.approx(97.147, abs=1e-3)  # worked by hand: 100 − 4 × 2.59808 + 2 × 3.76991
    assert fp["bend_xs"] == pytest.approx([flats[0] + arc / 2, flats[0] + arc + flats[1] + arc / 2], abs=1e-9)


def test_a_snap_that_jams_fails():
    """Finding U7: μ tan α = 0.8 × tan 60° = 1.39 ≥ 1: no push is enough."""
    c = checks("snap_fit", lead_angle=60, friction=0.8)["snap_force"]
    assert c["status"] == "fail" and "inf" not in c["detail"] and "jams" in c["detail"]
    assert checks("snap_fit")["snap_force"]["status"] == "info"


@pytest.mark.parametrize("n", [3, 5, 7, 9])
def test_hinge_pin_shear_from_equilibrium(n):
    """Finding W5: equal knuckle loads; cutting the pin after each knuckle gives the shear there."""
    k = [1 / ((n + 1) / 2) if i % 2 == 0 else -1 / ((n - 1) / 2) for i in range(n)]
    worst = max(abs(sum(k[:i])) for i in range(1, n))
    t = TEMPLATES["hinge"]
    c = t.capacity(resolve(spec("hinge", knuckles=n, length=60)).params)
    tau = 0.577 * get_material("steel1018")["yield_mpa"]
    assert c["pin_capacity_n"] == pytest.approx(math.pi / 4 * 9 * tau / worst)


def test_unified_stress_area():
    """Finding W6: the mean of the pitch diameter d − 3H/4 and the root d − 3H/2, H = √3 P / 2: d − 0.9743 P.
    1/4-20 UNC: 0.0318 in² in the published inch tables."""
    for size in ("1/4_20_unc", "1/2_20_unf"):
        t = iso(size)
        H = math.sqrt(3) / 2 * t["P"]
        want = math.pi / 4 * (((t["d"] - 0.75 * H) + (t["d"] - 1.5 * H)) / 2) ** 2
        c = checks("threaded_fastener", size=size, length=20)["stress_area"]
        assert f"{want:.2f} mm²" in c["detail"] and "0.9743" in c["formula"]
        assert build_design(spec("threaded_fastener", size=size, length=20))["analysis"]["derived"]["Tensile stress area"] == f"{want:.2f} mm²"
    t = iso("1/4_20_unc")
    assert thread_dims(t["d"], t["P"], inch=True)["As"] / 25.4 ** 2 == pytest.approx(0.0318, abs=5e-5)
    assert "0.9382" in checks("threaded_fastener")["stress_area"]["formula"]


def test_bolt_standard_follows_its_thread():
    """Finding W7: ISO 8676 and 4017 are threaded to the head, ISO 8765 and 4014 have a shank."""
    d = TEMPLATES["threaded_fastener"].derived
    for size, full, part in (("m10x1.25", "ISO 8676", "ISO 8765"), ("m8", "ISO 4017", "ISO 4014")):
        assert full in d(resolve(spec("threaded_fastener", size=size, length=60 if size != "m8" else 30)).params)["Standard"]
        assert part in d(resolve(spec("threaded_fastener", size=size, length=60, thread_length=26)).params)["Standard"]


def test_printed_bolt_advice_names_the_weak_way_up():
    """Finding W11: the pull on an upright bolt is square to its layers; on one lying down it runs along them."""
    text = checks("threaded_fastener")["stress_area"]["detail"]
    assert "printed upright" in text and "lying down" not in text.split("layer-bond")[1].split(";")[0]


def test_a_screw_shank_does_not_enter_the_tapped_hole():
    """Finding W8: M6 × 60 has 24 mm of thread. Through 5 mm into a 55 mm hole, 31 mm of plain shank would
    have to go into the thread. The longest that seats: L − 24 ≤ 5, so 25 mm (ISO 888 lengths)."""
    s = fasteners.select_screw("M6", 5, 55)
    assert s["length_mm"] == 25 and s["engagement_mm"] == 20
    assert fasteners.select_screw("M6", 36, 55)["length_mm"] == 60          # the shank ends in the clamped part
    assert fasteners.select_screw("M3", 4, hole_depth_mm=4.5)["length_mm"] == 8
    with pytest.raises(ValueError):                                          # through hole, nothing has enough thread
        fasteners.select_screw("M6", 5, min_engagement_d=6)


def test_helical_pitch_names_its_plane():
    """Finding W9: module 1, 45°: π in the normal plane, π / cos 45° = 4.443 mm round the pitch circle."""
    d = TEMPLATES["spur_gear"].derived(resolve(spec("spur_gear", module=1, helix_angle=45)).params)
    assert "Circular pitch" not in d
    assert d["Normal circular pitch"] == "3.142 mm" and d["Transverse circular pitch"] == "4.443 mm"
    assert TEMPLATES["spur_gear"].derived(resolve(spec("spur_gear", module=1)).params)["Circular pitch"] == "3.142 mm"


def test_gear_flank_is_not_called_exact():
    """Finding M3: the flank is a spline through points of the involute, about 1 µm off between them."""
    assert "exact" not in TEMPLATES["spur_gear"].description.lower()
