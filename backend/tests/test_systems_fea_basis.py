"""Superposition of the gripper front plate's load cases (2026-12-12): each case's fields built as a linear combination of
basis solutions must equal the same case solved directly, to the solver's tolerance (CG to 1e-10 relative)."""
import json
import math
import platform
import sys

import numpy as np
import pytest

from forge import engine, fea
from forge.materials import get_material
from forge.systems import examples, fea_basis, strength
from forge.systems.build import assemble


@pytest.fixture(scope="module")
def setup():
    built = assemble(examples.gripper())
    gc = strength._gripper_cases(built, "front", 2.0)
    shape, mat = built.parts["front"].world[0].shape, get_material(built.parts["front"].material)
    X, tets, surf, _ = fea._mesh_for(shape, "coarse")
    ids = sorted(set(gc["fixed_faces"]) | {i for v in gc["basis"].values() for p in v["loads"] for i in p["faces"]})
    fmap = fea._match_faces(shape, surf, ids)
    tris = lambda face_ids: np.concatenate([surf[fmap[i]][2] for i in face_ids])  # noqa: E731
    spec = {k: {"loads": [{"tri": tris(p["faces"]), "force_n": float(np.linalg.norm(p["force_n"])),
                           "direction": list(map(float, p["force_n"]))} for p in v["loads"]], "gravity": v.get("gravity")}
            for k, v in gc["basis"].items()}
    bas = fea_basis.Basis(X, tets, tris(gc["fixed_faces"]), mat, spec)
    bb = engine.exact_bbox(shape)

    def direct(cases):
        dc = [{"name": c["name"], "gravity": c.get("gravity"),
               "loads": [{"tri": tris(p["faces"]), "force_n": float(np.linalg.norm(p["force_n"])),
                          "direction": list(map(float, p["force_n"]))} for p in c["loads"]]} for c in cases]
        return fea._analyse_mesh(X, tets, tris(gc["fixed_faces"]), [], mat, None, (bb.xlen, bb.ylen, bb.zlen), cases=dc)
    def explicit(case):
        """The load vector of a case from its own patches and gravity (not from its combination)."""
        loads = [{"tri": tris(p["faces"]), "force_n": float(np.linalg.norm(p["force_n"])),
                  "direction": list(map(float, p["force_n"]))} for p in case["loads"]]
        return fea_basis._rhs(bas.mdl, loads, case.get("gravity"), mat)[0]
    loads_of = lambda case: [(tris(p["faces"]), float(np.linalg.norm(p["force_n"]))) for p in case["loads"]]  # noqa: E731
    return gc, bas, direct, explicit, loads_of


def _picked(gc):
    g0, g1 = gc["groups"][0]["cases"], gc["groups"][-1]["cases"]
    # a corner with the thrust on the lip, one without, a corner with all three weight signs negative, another load state
    return [g0[0], g0[1], g0[15], g1[6], g1[9]]


def test_each_superposed_case_equals_the_same_case_solved_directly(setup):
    gc, bas, direct, _, _ = setup
    cases = _picked(gc)
    assert {bool(any(x["faces"] == [gc["weights"]["lip_face"]] for x in c["loads"])) for c in cases} == {True, False}
    got = direct(cases)["cases"]
    w = bas.weight["ga"]
    for c, d in zip(cases, got):
        r = bas.case(c["combo"], body_force_n=2.0 * 3 ** 0.5 * w)["results"]
        for k in ("max_von_mises_mpa", "p99_von_mises_mpa", "safety_factor_p99", "max_displacement_mm", "body_force_n"):
            assert r[k] == pytest.approx(d["results"][k], rel=1e-6), (c["name"], k)
        assert np.array(r["applied_n"]) == pytest.approx(np.array(d["results"]["applied_n"]), rel=1e-6, abs=1e-9)
        assert np.array(r["reaction_n"]) == pytest.approx(np.array(d["results"]["reaction_n"]), rel=1e-6, abs=1e-9)
        assert r["equilibrium_error"] < strength.EQUILIBRIUM_TOL


def test_the_superposed_envelope_equals_the_directly_solved_one(setup):
    gc, bas, direct, _, _ = setup
    cases = _picked(gc)
    env = direct(cases)["envelope"]
    mine = bas.envelope([bas.case(c["combo"], body_force_n=0.0) for c in cases])
    for k in ("max_von_mises_mpa", "p99_von_mises_mpa", "safety_factor_p99", "max_displacement_mm"):
        assert mine[k] == pytest.approx(env[k], rel=1e-6), k


def test_each_corner_cases_gravity_and_thrust_are_the_combination_it_names(setup):
    gc, _, _, _, _ = setup
    w = gc["weights"]
    for g in gc["groups"]:
        for c in g["cases"]:
            co = dict(c["combo"])
            gv = c["gravity"]["g"] * np.array(c["gravity"]["direction"], float) / np.linalg.norm(c["gravity"]["direction"])
            combo_g = sum(co[k] * np.array(gc["basis"][k]["gravity"]["direction"], float) for k in ("gp", "gq", "ga"))
            assert combo_g == pytest.approx(gv, rel=1e-9)
            lip = [x for x in c["loads"] if x["faces"] == [w["lip_face"]]]
            assert (("lip" in co) == bool(lip))
            if lip:
                assert co["lip"] * np.array(gc["basis"]["lip"]["loads"][0]["force_n"]) == pytest.approx(np.array(lip[0]["force_n"]), rel=1e-9)


def test_every_corners_assembled_load_vector_is_the_directly_built_one(setup):
    """All 64 corner cases: the load vector summed from the basis loads and their coefficients equals the one built from the
    case's own patches and gravity. A wrong sign or size on any coefficient (the transverse seat force, the lip, a gravity
    axis) at any corner fails this."""
    gc, bas, _, explicit, _ = setup
    n = 0
    for g in gc["groups"]:
        for c in g["cases"]:
            want = explicit(c)
            got = bas.load_vector(c["combo"])
            assert got == pytest.approx(want, rel=1e-9, abs=1e-9 * float(np.abs(want).max())), c["name"]
            n += 1
    assert n == 64


def test_the_superposed_notes_are_the_direct_paths_notes(setup):
    gc, bas, direct, _, loads_of = setup
    cases = _picked(gc)
    got = direct(cases)["cases"]
    w = bas.weight["ga"]
    for c, d in zip(cases, got):
        run = bas.case(c["combo"], body_force_n=2.0 * 3 ** 0.5 * w)
        notes = bas.notes(run, loads_of(c), c["gravity"]["g"])
        assert notes == d["notes"], c["name"]
        assert "Linear-static, small-displacement, isotropic material." in notes
        for k in ("safety_factor_section", "safety_factor_smooth", "section_von_mises_mpa", "smooth_von_mises_mpa"):
            assert run["results"][k] == pytest.approx(d["results"][k], rel=1e-6), k


def test_the_front_plates_check_carries_those_notes():
    built = assemble(examples.gripper())
    c = strength.check(built, "front", quality="coarse")
    assert "Linear-static, small-displacement, isotropic material." in c["notes"]
    assert any("as a body force" in n for n in c["notes"])


# ---------------------------------------------------------------------------------------- security review of rc21 (2026-12-13)
def test_the_stock_front_plate_is_admitted_at_every_quality_and_the_estimate_covers_what_was_measured():
    """Measured on this part (fine, under load: peak 2,277 MiB resident, 546 MiB of it before the analysis): 37,397 tets and
    195,687 unknowns. Every quality of the stock plate is inside the budget, and the estimate is above the measured 1.7 GiB."""
    built = assemble(examples.gripper())
    shape = built.parts["front"].world[0].shape
    for quality in ("coarse", "normal", "fine"):
        _, tets, _, _ = fea._mesh_for(shape, quality)
        assert len(tets) <= fea_basis.MAX_ELEMENTS and fea_basis.admit(tets, 10) is None, quality
    if sys.platform == "darwin" and platform.machine() == "arm64":
        # gmsh's mesh of the same plate differs a little by machine: 37,332 tets on x86-64 Linux
        assert len(tets) == 37397
    assert fea_basis.working_set_bytes(37397, 195687, 10) >= 1.7 * 2 ** 30


def test_a_mesh_over_the_budget_is_not_checked_with_a_reason_and_never_reaches_the_solver(monkeypatch):
    built = assemble(examples.gripper())
    reached = []
    monkeypatch.setattr(fea_basis, "Basis", lambda *a, **k: reached.append(1))
    for knob, value in (("MAX_ELEMENTS", 100), ("MAX_DOFS", 1000), ("MAX_BYTES", 1e6)):
        monkeypatch.setattr(fea_basis, knob, value)
        c = strength.check(built, "front", quality="coarse")
        assert c["status"] == "unknown" and "mesh too large for this server" in c["detail"], (knob, c["detail"])
        monkeypatch.undo()
        monkeypatch.setattr(fea_basis, "Basis", lambda *a, **k: reached.append(1))
    assert not reached


def test_the_direct_fallback_is_capped_by_the_unknowns(monkeypatch):
    seen = []
    real = fea._solver
    monkeypatch.setattr(fea, "_solver", lambda *a, **k: seen.append(a[4]) or real(*a, **k))
    built = assemble(examples.gripper())
    strength.check(built, "front", quality="coarse")
    assert seen and all(x == fea_basis.DIRECT_DOFS for x in seen)


def test_the_mesher_does_not_mesh_a_volume_whose_surface_alone_is_over_the_limit(monkeypatch):
    """Over the budget on its surface alone: no size is meshed whole in the fallback (the volume mesh is never built)."""
    import cadquery as cq

    calls = []

    def fake(shape, h, curvature=24, max_nodes=None):
        calls.append(max_nodes)
        if max_nodes is None:
            return np.zeros((4, 3)), np.array([[0, 1, 2, 3]]), {}
        raise fea._TooManyNodes(10_000)

    monkeypatch.setattr(fea, "_mesh", fake)
    with pytest.raises(engine.DesignError):
        fea._mesh_for(cq.Workplane().box(10, 10, 10).val(), "normal", {"normal": (1.5, 18, 100)})
    assert calls and None not in calls


def test_the_notes_come_from_the_governing_group_and_say_they_are_one_corners():
    built = assemble(examples.gripper())
    c = strength.check(built, "front", quality="coarse", with_field=True)
    r = c["results"]
    corner = c["notes"][0]
    assert corner.startswith("The notes below are those of one corner case")
    state = r["governing_case"].split(", the weights")[0]
    assert state in corner                                        # the governing group, not the first
    row = next(k for k in r["cases"] if k["name"] in corner)
    peak = [n for n in c["notes"] if n.startswith("The peak ")]
    for n in peak:
        assert f"{row['max_von_mises_mpa']:.3g} MPa" in n         # that corner's own peak, as in the reproduction
    assert c["field"]["surface"]["count"] > 0


def test_a_load_factor_under_the_floor_is_refused_and_a_zero_stress_case_is_finite_and_json_safe(setup):
    from forge.routes.systems import PackageStrength, StrengthRequest
    from pydantic import ValidationError

    for bad in (0, 1e-162, 0.05, -1, float("nan")):
        with pytest.raises(ValidationError):
            StrengthRequest(spec={}, part="front", load_factor=bad)
        with pytest.raises(ValidationError):
            PackageStrength(load_factor=bad)
    assert StrengthRequest(spec={}, part="front", load_factor=0.1).load_factor == 0.1
    built = assemble(examples.gripper())
    for bad in (0, 1e-162, 0.05):
        c = strength.check(built, "front", load_factor=bad)
        assert c["status"] == "unknown" and "at least 0.1" in c["detail"]
    gc, bas, _, _, _ = setup
    # a case whose coefficients underflow the stress to zero: finite safety factors, strict JSON, no division by zero
    run = bas.case([(k, 1e-300) for k, _ in gc["groups"][0]["cases"][0]["combo"]], body_force_n=0.0)
    r = run["results"]
    assert r["max_von_mises_mpa"] == 0.0 and r["safety_factor"] == fea_basis.SF_MAX == r["safety_factor_p99"]
    json.dumps(r, allow_nan=False)
    grp = fea_basis.Group(bas)
    grp.add("zero", run)
    json.dumps(grp.envelope(), allow_nan=False)
    assert all(math.isfinite(v) for v in grp.envelope().values())


def test_only_the_winning_groups_surface_is_encoded(monkeypatch):
    built = assemble(examples.gripper())
    calls = []
    real = fea_basis.Basis.field
    monkeypatch.setattr(fea_basis.Basis, "field", lambda self, *a, **k: calls.append(1) or real(self, *a, **k))
    c = strength.check(built, "front", quality="coarse", with_field=True)
    assert len(calls) == 1 and c["field"]["surface"]["count"] > 0
    calls.clear()
    assert "field" not in strength.check(built, "front", quality="coarse")
    assert not calls
