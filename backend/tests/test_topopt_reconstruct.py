"""Density field → printable mesh (forge/topopt/reconstruct.py): clean-up that reports what it
removes, a closed single-shell surface with the right volume, exact bores, and exports that
read back identical."""
import os
import tempfile

import numpy as np
import pytest

from forge.engine import DesignError, build_components, is_watertight, mesh_signed_volume, read_stl
from forge.spec import default_spec
from forge.topopt import optimize
from forge.topopt.benchmarks import cantilever
from forge.topopt.problem import problem_from_part
from forge.topopt.reconstruct import (clean_density, mesh_payload, mesh_topology, read_threemf, reconstruct, stl_bytes,
                                      taubin, threemf_bytes)


@pytest.fixture(scope="module")
def optimised():
    p = cantilever(28, 6, 14, h=1.5, E=3500.0, nu=0.36, force=20.0, volfrac=0.4, rmin=3.0, max_iter=45)
    r = optimize(p)
    return p, r, reconstruct(p, r["density"])


def test_reconstructed_mesh_passes_every_check(optimised):
    p, r, m = optimised
    c = m["checks"]
    assert c["watertight"] and c["oriented"] and c["shells"] == 1 and c["positive_volume"]
    assert is_watertight(m["I"])  # the engine's own test agrees
    assert c["volume_ok"] and abs(c["volume_error_pct"]) < 3.0
    assert c["volume_mm3"] == pytest.approx(mesh_signed_volume(m["P"], m["I"]))
    # the volume it must match is the cleaned voxel volume, i.e. the optimised design's
    assert c["voxel_volume_mm3"] == pytest.approx(r["density"].sum() * p.h ** 3, rel=0.02)
    assert c["inside_domain"]
    lo, hi = np.array(p.origin) - p.h, np.array(p.origin) + (np.array(p.shape) + 1) * p.h
    assert (m["P"].min(axis=0) >= lo).all() and (m["P"].max(axis=0) <= hi).all()
    assert c["min_wall_mm"] is not None and 0.3 < c["min_wall_mm"] <= c["wall_median_mm"]
    assert c["ok"] and m["triangles"] == len(m["I"]) > 1000
    pay = mesh_payload(m["P"], m["I"])
    assert pay["vertex_count"] == len(m["P"]) and len(pay["positions"]) > 100


def test_stl_and_3mf_exports_read_back_identical(optimised):
    _, _, m = optimised
    vol = mesh_signed_volume(m["P"], m["I"])
    stl = stl_bytes(m["P"], m["I"])
    assert b"not B-rep" in stl[:80] and len(stl) == 84 + 50 * len(m["I"])
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "g.stl")
        with open(path, "wb") as fh:
            fh.write(stl)
        P, I = read_stl(path)
    assert len(I) == len(m["I"]) and is_watertight(I)
    assert mesh_signed_volume(P, I) == pytest.approx(vol, rel=1e-4)  # float32 coordinates
    V, T = read_threemf(threemf_bytes(m["P"], m["I"]))
    assert (T == m["I"]).all() and np.abs(V - m["P"]).max() < 1e-4
    assert mesh_signed_volume(V, T) == pytest.approx(vol, rel=1e-5)
    # the 3MF is the STL's mesh exactly: the same 32-bit coordinates (judge-pass log #52: written with
    # 5 decimals, the rounding alone made 6 self-crossings on a generated enclosure where the STL had none)
    assert np.array_equal(V.astype(np.float32), m["P"].astype(np.float32))


def _bar(extra=None):
    """A solid bar from the clamped face to the load, in a 20×6×8 cantilever grid."""
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.zeros(p.shape)
    rho[:, 1:5, 0:4] = 1.0
    if extra is not None:
        extra(rho)
    return p, rho


def test_islands_are_removed_and_reported():
    def blob(rho):
        rho[8:11, 2:4, 6:8] = 0.9  # floats above the bar, touching nothing

    p, rho = _bar(blob)
    clean, rep = clean_density(p, rho)
    assert rep["islands"]["count"] == 1
    assert rep["islands"]["volume_mm3"] == pytest.approx(0.9 * 3 * 2 * 2)
    assert rep["islands"]["with_support"] == 0 and rep["islands"]["with_load"] == 0
    assert clean[8:11, 2:4, 6:8].max() == 0 and (clean[:, 1:5, 0:4] == 1).all()
    assert rep["voxel_volume_mm3"] == pytest.approx(20 * 4 * 4) and rep["optimised_volume_mm3"] > rep["voxel_volume_mm3"]
    m = reconstruct(p, rho)
    assert m["checks"]["ok"] and m["checks"]["shells"] == 1 and m["report"]["islands"]["count"] == 1
    assert m["P"][:, 2].max() < 5.5  # nothing left up where the blob was


def test_an_island_on_a_support_is_still_an_island():
    def stub(rho):
        rho[0:2, 1:5, 6:8] = 1.0  # attached to the clamped face but not to the load

    p, rho = _bar(stub)
    _, rep = clean_density(p, rho)
    assert rep["islands"]["count"] == 1 and rep["islands"]["with_support"] == 1 and rep["islands"]["with_load"] == 0


def test_enclosed_voids_are_filled_and_reported():
    def hollow(rho):
        rho[9:11, 2:4, 1:3] = 0.0  # a sealed pocket inside the bar

    p, rho = _bar(hollow)
    clean, rep = clean_density(p, rho)
    assert rep["cavities"]["count"] == 1 and rep["cavities"]["filled_mm3"] == pytest.approx(8.0)
    assert (clean[9:11, 2:4, 1:3] == 1).all()
    assert reconstruct(p, rho)["checks"]["shells"] == 1


def test_a_design_that_does_not_reach_the_load_is_refused():
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.zeros(p.shape)
    rho[:10, 1:5, 0:4] = 1.0  # stops half-way
    with pytest.raises(DesignError, match="doesn't connect"):
        reconstruct(p, rho)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")  # scikit-image internals on NumPy 2.5
def test_taubin_smoothing_keeps_the_volume():
    from skimage.measure import marching_cubes

    g = np.stack(np.meshgrid(*[np.arange(40)] * 3, indexing="ij"), axis=-1) - 19.5
    P, I, _, _ = marching_cubes((np.linalg.norm(g, axis=-1) < 15).astype(float), 0.5)
    if mesh_signed_volume(P, I) < 0:
        I = I[:, ::-1]
    S = taubin(P, I, 8)
    v0, v1 = mesh_signed_volume(P, I), mesh_signed_volume(S, I)
    assert v1 == pytest.approx(v0, rel=0.01)  # Laplacian smoothing alone would shrink it by several %
    rough = lambda X: np.abs(np.linalg.norm(X - 19.5, axis=1) - 15).std()  # noqa: E731
    assert rough(S) < 0.75 * rough(P)  # and the staircase is smoothed (measured: 0.66)
    assert mesh_topology(I, len(P))["shells"] == 1


def test_bores_are_recut_exactly_and_a_solid_part_keeps_its_volume():
    """Reconstructing the untouched (fully solid) part must give the part back: volume within
    1 % of the exact B-rep, and its hole a true cylinder — not a voxel staircase."""
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=40, width=24, height=6)
    s["features"] = [{"op": "hole", "diameter": 8}]
    s["material"] = "pla"
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 20) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 20) < 1e-6]
    pp = problem_from_part(s, {"fixtures": fix, "loads": [{"faces": tip, "force_n": 10, "direction": [0, 0, -1]}]},
                           {"voxels": 9000, "target": {"mass_fraction": 0.5}})
    assert len(pp.holes) == 1 and pp.holes[0]["full"] and pp.holes[0]["radius"] == pytest.approx(4.0)
    assert pp.holes[0]["extent"][1] - pp.holes[0]["extent"][0] == pytest.approx(6.0, abs=1e-6)
    solid = pp.inside.astype(float)
    m = reconstruct(pp.problem, solid, pp.holes)
    assert m["checks"]["ok"] and m["checks"]["exact_holes"] == 1 and m["checks"]["hole_vertices"] > 50
    assert m["checks"]["volume_mm3"] == pytest.approx(c.shape.Volume(), rel=0.01)
    P = m["P"]
    radial = np.hypot(P[:, 0], P[:, 1])  # the hole runs along z through the origin
    wall = (radial < 4.0 + 0.3 * pp.h) & (P[:, 2] > 1.0) & (P[:, 2] < 5.0)
    assert wall.sum() > 50
    assert np.abs(radial[wall] - 4.0).max() < 0.02  # mm; the voxels are 0.9 mm
    assert radial.min() > 4.0 - 0.05  # nothing intrudes into the bore anywhere
    # without the re-cut the same wall wanders by a good fraction of a voxel
    rough = reconstruct(pp.problem, solid)["P"]
    rr = np.hypot(rough[:, 0], rough[:, 1])
    rw = (rr < 4.0 + 0.6 * pp.h) & (rough[:, 2] > 1.0) & (rough[:, 2] < 5.0)
    assert np.abs(rr[rw] - 4.0).max() > 5 * np.abs(radial[wall] - 4.0).max()
    assert m["report"]["holes"] == {"total": 1, "kept": 1, "lost": []}
    # a design that drops the material around the hole: the hole is reported as lost, not re-cut
    g = np.stack(np.meshgrid(*[np.arange(n) for n in pp.problem.shape], indexing="ij"), axis=-1)
    C = (g + 0.5) * pp.h + np.array(pp.problem.origin)
    rails = solid.copy()
    rails[np.hypot(C[..., 0], C[..., 1]) < 7.5] = 0.0
    m2 = reconstruct(pp.problem, rails, pp.holes)
    assert m2["checks"]["ok"] and m2["checks"]["exact_holes"] == 0
    assert m2["report"]["holes"] == {"total": 1, "kept": 0, "lost": [pp.holes[0]["id"]]}


def test_coarse_cells_mesh_the_same_design_with_far_fewer_triangles(optimised):
    """The verification's fallback boundary: the same design meshed on cells two voxels wide."""
    p, r, m = optimised
    c = reconstruct(p, r["density"], coarsen=2)
    assert c["checks"]["ok"] and c["checks"]["cell_mm"] == pytest.approx(2 * p.h)
    assert c["triangles"] < m["triangles"] / 6
    # same volume within the mesh check's 3 % (measured −2.4 %: 3 mm cells on 3 mm members)
    assert c["checks"]["volume_ok"] and c["checks"]["volume_mm3"] == pytest.approx(m["checks"]["volume_mm3"], rel=0.03)
    assert np.abs(np.array(c["bbox"]["max"]) - np.array(m["bbox"]["max"])).max() < 1.5 * p.h


def _outside_of(shape, P: np.ndarray) -> np.ndarray:
    """How far each point is outside the B-rep solid (0 inside), by OpenCascade itself."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    cls = BRepClass3d_SolidClassifier(shape.wrapped)
    out = np.zeros(len(P))
    for i, x in enumerate(P):
        p = gp_Pnt(*map(float, x))
        cls.Perform(p, 1e-7)
        if cls.State() == TopAbs_OUT:
            out[i] = BRepExtrema_DistShapeShape(shape.wrapped, BRepBuilderAPI_MakeVertex(p).Vertex()).Value()
    return out


def _bracket_problem():
    from forge.fea import suggest

    s = default_spec("bracket")
    g = suggest(s)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 50.0, "direction": [0, 0, -1]}]}
    # the UI's default (draft) grid, 0.975 mm voxels: where the old limit let the design out
    pp = problem_from_part(s, setup, {"resolution": "draft", "target": {"mass_fraction": 0.9}})
    _, (c, *_) = build_components(s)
    return pp, c.shape


def test_part_surface_distance_and_side_agree_with_the_cad_kernel():
    """The exact signed distance that limits a generated design to the original part, checked
    against OpenCascade's own classifier and distance on points scattered around the bracket's
    faces, edges, fillet and holes — including just past a sharp edge, where the nearest
    surface sample's plane gives the wrong side."""
    from forge.topopt.reconstruct import PartSurface

    pp, shape = _bracket_problem()
    b = pp.boundary()
    surf = PartSurface(b, reach=3.0)
    rng = np.random.default_rng(7)
    Q = b["points"][rng.choice(len(b["points"]), 400)]
    Q = Q + rng.normal(size=Q.shape) * rng.uniform(0, 1.2, (len(Q), 1))
    # under the base, a hair inside the plane of its side face y = 30 (outside the part)
    Q = np.concatenate([Q, [[6.0, 29.98, -0.25], [12.0, 29.9, -0.6], [6.0, 30.007, -0.8]]])
    sd = surf.signed(Q)
    assert np.isfinite(sd).mean() > 0.9  # the rest are more than `reach` (3 mm) away: checked below
    assert sd[-3:] == pytest.approx([0.25, 0.6, np.hypot(0.007, 0.8)], abs=1e-6)  # the last is past the edge
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT

    cls = BRepClass3d_SolidClassifier(shape.wrapped)
    for q, d in zip(Q, sd):
        p = gp_Pnt(*map(float, q))
        cls.Perform(p, 1e-7)
        exact = BRepExtrema_DistShapeShape(shape.wrapped, BRepBuilderAPI_MakeVertex(p).Vertex()).Value()
        if not np.isfinite(d):
            assert exact > 3.0 - 5e-3, (q, exact)
            continue
        if abs(d) > 2e-3:  # the tessellation is within ~1 µm of the B-rep (measured 0.0013 mm)
            assert cls.State() == (TopAbs_OUT if d > 0 else TopAbs_IN), (q, d)
        assert abs(abs(d) - exact) < 5e-3, (q, d, exact)


def test_a_design_never_reaches_outside_the_original_part():
    """Regression (found by the STEP export work): a solid design's mesh stood up to 0.8 mm out
    below the bracket's base, a 0.05 mm sheet along the edge with the side face y = 30 (on the
    old code: 57 vertices, up to 0.816 mm out). Every vertex must now be inside the original
    part, measured by OpenCascade."""
    pp, shape = _bracket_problem()
    m = reconstruct(pp.problem, pp.inside.astype(float), pp.holes, pp.boundary())
    assert m["checks"]["ok"]
    out = _outside_of(shape, m["P"])
    assert out.max() < 5e-3, (out.max(), m["P"][np.argmax(out)])  # the fillet's facets: ~1 µm
    assert m["checks"]["outside_part_mm"] < 1e-9 and m["checks"]["outside_part_before_mm"] < 0.1 * pp.h
