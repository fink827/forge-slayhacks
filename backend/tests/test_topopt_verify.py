"""Independent verification of generative results (forge/topopt/verify.py): the reconstructed
mesh is tet-meshed and analysed with the P2 FEA that tests/test_fea.py validates, and that
result is compared with the optimiser's own prediction and with the original part."""
import numpy as np
import pytest

from forge.engine import DesignError, build_components, mesh_signed_volume
from forge.spec import default_spec
from forge.topopt import optimize
from forge.topopt.problem import problem_from_part
from forge.topopt.reconstruct import clean_density, reconstruct
from forge.topopt.solver import HEX, node_id
from forge.topopt.verify import map_faces, tet_mesh, verify, verify_voxels

FORCE = 30.0


def beam_spec():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=12, height=24)
    s["features"] = []
    s["material"] = "pla"
    return s


def beam_setup(s):
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 30) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 30) < 1e-6]
    return {"fixtures": fix, "loads": [{"faces": tip, "force_n": FORCE, "direction": [0, 0, -1]}]}


@pytest.fixture(scope="module")
def cantilever_case():
    s = beam_spec()
    pp = problem_from_part(s, beam_setup(s), {"target": {"mass_fraction": 0.5}, "voxels": 9000, "max_iter": 70})
    r = optimize(pp.problem)
    m = reconstruct(pp.problem, r["density"], pp.holes, pp.boundary())
    v = verify(pp, m, quality="coarse")
    return pp, r, m, v


def test_verified_deflection_agrees_with_the_optimisers_prediction(cantilever_case):
    pp, r, m, v = cantilever_case
    p = pp.problem
    # the SIMP model's own answer for its final design: largest displacement of a solid voxel's node
    i, j, k = np.nonzero(r["density"] > 0.5)
    nodes = np.unique(node_id(p.shape, i, j, k)[:, None] + node_id(p.shape, HEX[:, 0], HEX[:, 1], HEX[:, 2])[None, :])
    simp = float(np.linalg.norm(r["displacement"][0][nodes], axis=1).max())
    fea = v["results"]["max_displacement_mm"]
    # Two different models of the same shape: voxels (trilinear elements, some grey cells whose
    # stiffness SIMP penalises) against a body-fitted quadratic mesh of the smoothed surface.
    # Measured: SIMP 0.0855 mm, P2 0.0809 mm on the coarse verification mesh (−5.3 %; −4.0 % on
    # the normal one; the thresholded 0/1 voxel model gives 0.0793 mm). The limit is 15 %.
    assert fea == pytest.approx(simp, rel=0.15)
    assert v["method"] == "p2-tet" and v["mesh"]["element"] == "10-node quadratic tetrahedron"


def test_verified_mass_is_the_mesh_volume_times_density(cantilever_case):
    pp, r, m, v = cantilever_case
    res = v["results"]
    assert res["mass_g"] == res["volume_mm3"] * pp.material["density"] / 1000  # exactly
    assert abs(v["mesh_volume_vs_surface_pct"]) < 2.0  # tet mesh vs the exported surface
    assert res["volume_mm3"] == pytest.approx(m["checks"]["volume_mm3"], rel=0.02)
    # and that mass is what was asked for: half the original
    assert res["mass_g"] == pytest.approx(0.5 * pp.original_mass_g, rel=0.04)
    assert v["comparison"]["mass_saved_pct"] == pytest.approx(50.0, abs=2.5)


def test_supports_and_loads_are_mapped_with_the_right_areas(cantilever_case):
    pp, r, m, v = cantilever_case
    mp = v["mapping"]
    assert mp["load_area_original_mm2"] == pytest.approx(12 * 24, rel=1e-3)
    # The limit verify() itself enforces: 10 %, plus the half-cell bevel marching cubes cuts around
    # the face's outline (perimeter × cell / 2). This used to be a flat ±10 %, which the design sat
    # close to: 0.926 on macOS, 0.847 on Linux CI (2026-11-11), and 0.854 to 0.957 on macOS when
    # the voxel count or iteration count is changed by 2 to 3 % (decided by the author, option A).
    from forge.topopt.verify import AREA_TOL

    smp = pp.samples["loads"][0][0]
    bevel = smp["perimeter"] * 0.5 * m["checks"]["cell_mm"] / float(smp["areas"].sum())
    assert 1 - AREA_TOL - bevel <= mp["load_area_ratio"] <= 1 + AREA_TOL
    assert bevel < 0.10                       # the allowance itself stays small: about 0.07 here
    assert mp["fixed_area_ratio"] == pytest.approx(1.0, abs=0.10)
    res = v["results"]
    assert res["applied_n"] == pytest.approx([0, 0, -FORCE], abs=1e-9)
    assert res["reaction_n"] == pytest.approx([0, 0, FORCE], abs=1e-6)
    assert res["equilibrium_error"] < 1e-8


def test_comparison_with_the_original_part(cantilever_case):
    pp, r, m, v = cantilever_case
    o, res, cmp_ = v["original"], v["results"], v["comparison"]
    # the original is a plain 60×12×24 cantilever: δ = FL³/3EI + shear ≈ 0.0131 mm
    I = 12 * 24 ** 3 / 12
    G = 3500 / (2 * 1.36)
    beam = FORCE * 60 ** 3 / (3 * 3500 * I) + FORCE * 60 / (5 / 6 * 12 * 24 * G)
    assert o["max_displacement_mm"] == pytest.approx(beam, rel=0.08)  # a stubby beam: beam theory is approximate
    assert o["mass_g"] == pytest.approx(60 * 12 * 24 * 1.24 / 1000)
    assert cmp_["stiffness_ratio"] == pytest.approx(o["max_displacement_mm"] / res["max_displacement_mm"])
    assert 0.3 < cmp_["stiffness_ratio"] < 1.0  # half the material can't be stiffer than the solid beam
    assert res["safety_factor_p99"] == pytest.approx(50.0 / res["p99_von_mises_mpa"])
    assert res["safety_factor_p99"] > 1
    assert len(v["surface"]["positions"]) > 1000 and v["surface"]["count"] > 100  # stress map for the viewer


def test_voxel_fallback_agrees_and_is_labelled_as_weaker(cantilever_case):
    pp, r, m, v = cantilever_case
    vv = verify_voxels(pp, clean_density(pp.problem, r["density"])[0])
    assert vv["method"] == "voxel" and "weaker evidence" in vv["label"]
    assert vv["results"]["max_displacement_mm"] == pytest.approx(v["results"]["max_displacement_mm"], rel=0.15)
    assert vv["results"]["mass_g"] == pytest.approx(v["results"]["mass_g"], rel=0.05)
    assert "plausibility" in vv["notes"][0]


def test_tet_mesh_of_a_box_surface():
    P = np.array([[x, y, z] for x in (0, 10.0) for y in (0, 6.0) for z in (0, 4.0)])
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    I = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    assert mesh_signed_volume(P, I) == pytest.approx(240.0)
    for remesh in (True, False):
        X, tets, btri = tet_mesh(P, I, 2.0, remesh=remesh)
        d = X[tets[:, 1:]] - X[tets[:, :1]]
        assert np.abs(np.linalg.det(d)).sum() / 6 == pytest.approx(240.0, rel=1e-9)
        assert mesh_signed_volume(X, btri) == pytest.approx(240.0, rel=1e-9)  # closed, outward boundary
    # faces are found by position and normal: the x = 10 end, but not the side faces next to it
    end = {"points": np.array([[10.0, y, z] for y in np.arange(0.25, 6, 0.5) for z in np.arange(0.25, 4, 0.5)]),
           "normals": np.tile([1.0, 0, 0], (12 * 8, 1))}
    sel = map_faces(X, btri, end, tol=0.8)
    cen = X[btri].mean(axis=1)
    assert sel.any() and (np.abs(cen[sel, 0] - 10) < 1e-9).all()
    area = 0.5 * np.linalg.norm(np.cross(X[btri[:, 1]] - X[btri[:, 0]], X[btri[:, 2]] - X[btri[:, 0]]), axis=1)
    assert area[sel].sum() == pytest.approx(24.0, rel=1e-6)


def test_a_missing_load_face_fails_with_a_reason():
    s = beam_spec()
    pp = problem_from_part(s, beam_setup(s), {"target": {"mass_fraction": 0.5}, "voxels": 4000})
    p = pp.problem
    rho = np.zeros(p.shape)
    rho[:, :, : p.shape[2] // 2] = 1.0  # only the lower half of the beam: half of both end faces gone
    # The fixed face is checked face by face now (judge pass rc21 finding 2): half the clamped end gone is
    # refused for that, before the load is mapped.
    with pytest.raises(DesignError, match="fixed face"):
        verify(pp, reconstruct(p, rho), quality="coarse")
    rho[: p.shape[0] // 2] = 1.0  # the clamped half of the beam whole: only half the loaded face is gone
    m = reconstruct(p, rho)
    with pytest.raises(DesignError, match="didn't survive"):
        verify(pp, m, quality="coarse")


def test_a_loaded_face_found_too_large_says_so(monkeypatch):
    """Judge-pass log #44: a loaded face whose generated surface came out larger than the original
    was refused with "the optimiser left the material under part of that face unconnected"; the
    refusal now says the face came out larger. How much larger a face comes out depends on the
    mesher: the default bracket re-meshed whole at the draft budget found 121 mm² on its 104 mm² leg
    end on the development Mac, but stayed within 10 % on Linux CI. So here the face is made larger
    on purpose: every boundary triangle facing the same way as the loaded face counts as it."""
    from forge.topopt import verify as V

    real = V.map_faces

    def wide(X, btri, samples, tol, others=None):
        sel = real(X, btri, samples, tol, others)
        _, nrm, _ = V._tri_area_normal(X, btri)
        n = samples["normals"].mean(axis=0)
        return sel | (nrm @ (n / np.linalg.norm(n)) > 0.99)

    s = default_spec("bracket")
    setup = {"fixtures": [4], "loads": [{"faces": [13], "force_n": 50, "direction": [0, 0, -1]}]}
    pp = problem_from_part(s, setup, {"domain": "part", "target": {"mass_fraction": 0.8}, "voxels": 8000})
    m = reconstruct(pp.problem, np.ones(pp.problem.shape))
    monkeypatch.setattr(V, "map_faces", wide)
    with pytest.raises(DesignError) as e:
        verify(pp, m, quality="coarse")
    msg = str(e.value)
    assert "more surface was found on it" in msg and "finer resolution" in msg and "unconnected" not in msg
    a_new, a_old = (float(x) for x in msg.split("mapped area ")[1].split(" mm²)")[0].replace(" mm²", "").split(" vs "))
    assert a_new > 1.1 * a_old and a_old == pytest.approx(104.0, abs=0.5)
    monkeypatch.setattr(V, "map_faces", real)
    # the same part on a finer grid, mapped as usual, is not refused
    fine = problem_from_part(s, setup, {"domain": "part", "target": {"mass_fraction": 0.8}, "voxels": 16000})
    verify(fine, reconstruct(fine.problem, np.ones(fine.problem.shape)), quality="coarse")


def test_gmsh_runs_in_a_child_process_that_is_killed_on_timeout():
    """gmsh's surface classification can run for minutes on some meshes and can't be interrupted
    in-process, so each attempt is a subprocess with a time limit."""
    from forge.topopt.verify import MeshTimeout

    P = np.array([[x, y, z] for x in (0, 10.0) for y in (0, 6.0) for z in (0, 4.0)])
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    I = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    with pytest.raises(MeshTimeout, match="did not finish"):
        tet_mesh(P, I, 2.0, timeout=0.001)
    # and a surface gmsh can't mesh reports gmsh's reason instead of hanging or crashing the caller
    with pytest.raises(RuntimeError):
        tet_mesh(P, I[:-1], 2.0)  # one triangle missing: not a closed surface
