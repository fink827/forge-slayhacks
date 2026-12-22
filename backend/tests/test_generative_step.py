"""STEP export of generative results (forge/topopt/to_step.py): quadric-error simplification, the
faceted OpenCascade solid, and the checks a file has to pass before it is delivered.

Closed-form references: a sphere (radius, volume, the chord sag of an ideal triangulation), a
box (volume, six faces, eight corners), a plate with a hole (two loops on its flat faces), and
hand-computed point-to-surface distances."""
import json
import math
import os
import tempfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.engine import DesignError, mesh_signed_volume, read_stl
from forge.topopt import to_step as ts
from forge.topopt.reconstruct import mesh_topology

R = 10.0


def sphere_mesh(cell: float = 0.4, allow_degenerate: bool = False):
    """A marching-cubes sphere of radius R, like a generative mesh: ~23k triangles."""
    from skimage.measure import marching_cubes

    ax = np.arange(-R - 2 * cell, R + 2 * cell + 1e-9, cell)
    g = np.stack(np.meshgrid(ax, ax, ax, indexing="ij"), axis=-1)
    v, t, _, _ = marching_cubes(R - np.linalg.norm(g, axis=-1), level=0.0, spacing=(cell,) * 3,
                                allow_degenerate=allow_degenerate)
    P, I = v + ax[0], t.astype(np.int64)
    return (P, I) if mesh_signed_volume(P, I) > 0 else (P, I[:, ::-1])


def box_mesh(L: float, W: float, H: float, n: int = 1, rot: np.ndarray | None = None):
    """A closed box mesh, each side an n × n grid of squares cut in two (12 n² triangles)."""
    ids: dict[tuple, int] = {}
    tris = []
    dims = (L, W, H)

    def vid(p):
        return ids.setdefault(tuple(round(c, 9) for c in p), len(ids))

    for axis in range(3):
        a1, a2 = [(1, 2), (2, 0), (0, 1)][axis]
        for side in (0, 1):
            for i in range(n):
                for j in range(n):
                    def pt(ii, jj):
                        p = [0.0, 0.0, 0.0]
                        p[axis], p[a1], p[a2] = side * dims[axis], ii / n * dims[a1], jj / n * dims[a2]
                        return p
                    q = [vid(pt(i, j)), vid(pt(i + 1, j)), vid(pt(i + 1, j + 1)), vid(pt(i, j + 1))]
                    q = q if side else q[::-1]
                    tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
    P = np.array(list(ids.keys()), dtype=np.float64)
    if rot is not None:
        P = (P @ rot.T).astype(np.float32).astype(np.float64)  # as a generative mesh arrives: 32-bit
    return P, np.array(tris, dtype=np.int64)


def rotation(axis, deg: float) -> np.ndarray:
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    t = math.radians(deg)
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K


@pytest.fixture(scope="module")
def sphere():
    return sphere_mesh()


# ----------------------------------------------------------------------------- simplification
@pytest.mark.parametrize("target", [4000, 2000, 1000])
def test_decimated_sphere_stays_closed_and_within_the_chord_sag_of_the_true_sphere(sphere, target):
    P, I = sphere
    assert len(I) > 20_000 and abs(np.linalg.norm(P, axis=1) - R).max() < 0.003  # the reference itself
    P1, I1, info = ts.decimate(P, I, target)
    assert len(I1) == target == info["triangles_out"] and not info["stalled"]
    topo = mesh_topology(I1, len(P1))
    assert topo["watertight"] and topo["oriented"] and topo["shells"] == 1
    assert len(P1) - 3 * len(I1) // 2 + len(I1) == 2  # Euler: still a sphere
    # N equal equilateral triangles with their corners on a sphere sag 8πR / (3√3 N) at their
    # centres. A real triangulation isn't that regular: allow twice the ideal, both ways.
    sag = 8 * math.pi * R / (3 * math.sqrt(3) * target)
    dev = ts.deviation(P, I, P1, I1)
    assert dev["max_mm"] < 2 * sag and dev["back_max_mm"] < 2 * sag, (dev, sag)
    assert dev["mean_mm"] < sag
    assert abs(np.linalg.norm(P1, axis=1) - R).max() < 2 * sag  # every vertex against the true radius
    # volume: a polyhedron inside-and-outside a sphere by `sag` is off by about 3·sag/R at most
    exact = 4 / 3 * math.pi * R ** 3
    assert abs(mesh_signed_volume(P1, I1) / exact - 1) < 3 * sag / R
    assert ts.self_intersections(P1, I1) == 0


def test_decimation_is_deterministic(sphere):
    P, I = sphere
    a, b = ts.decimate(P, I, 1500), ts.decimate(P, I, 1500)
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


def test_triangles_without_area_do_not_block_the_simplification():
    """Marching cubes with degenerate triangles left in (a level-set value exactly on a grid
    point): they once vetoed every collapse around them and the run stalled far from the target."""
    P, I = sphere_mesh(allow_degenerate=True)
    area2 = np.linalg.norm(np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]]), axis=1)
    assert (area2 == 0).sum() > 50
    P1, I1, info = ts.decimate(P, I, 1000)
    assert len(I1) == 1000 and not info["stalled"]
    sag = 8 * math.pi * R / (3 * math.sqrt(3) * 1000)
    assert abs(np.linalg.norm(P1, axis=1) - R).max() < 2 * sag
    assert np.linalg.norm(np.cross(P1[I1[:, 1]] - P1[I1[:, 0]], P1[I1[:, 2]] - P1[I1[:, 0]]), axis=1).min() > 0


def test_a_finely_meshed_box_simplifies_back_to_its_eight_corners_exactly():
    P, I = box_mesh(30, 20, 10, n=12)
    assert len(I) == 1728 and mesh_signed_volume(P, I) == pytest.approx(6000, rel=1e-12)
    label, planes = ts.find_planes(P, I)
    assert len(planes) == 6 and (label >= 0).all()
    assert sorted(np.round(planes, 9).tolist()) == sorted([[-1, 0, 0, 0], [1, 0, 0, 30], [0, -1, 0, 0],
                                                           [0, 1, 0, 20], [0, 0, -1, 0], [0, 0, 1, 10]])
    P1, I1, info = ts.decimate(P, I, 12)
    assert len(I1) == 12 and len(P1) == 8
    corners = {(x, y, z) for x in (0, 30) for y in (0, 20) for z in (0, 10)}
    assert {tuple(float(c) for c in np.round(p, 9) + 0.0) for p in P1} == corners
    assert mesh_signed_volume(P1, I1) == pytest.approx(6000, rel=1e-12)
    assert (info["label"] >= 0).all()  # every triangle still knows its plane
    dev = ts.deviation(P, I, P1, I1)
    assert dev["max_mm"] < 1e-9 and dev["back_max_mm"] < 1e-9


def test_decimation_refuses_an_open_mesh(sphere):
    P, I = sphere
    with pytest.raises(DesignError, match="closed"):
        ts.decimate(P, I[:-1], 1000)
    with pytest.raises(DesignError, match="closed"):
        ts.mesh_to_step(P, I[:-1])
    with pytest.raises(DesignError, match="closed"):
        ts.faceted_solid(P, I[:-1])


# ----------------------------------------------------------------------------- distance
def test_surface_distance_matches_hand_computed_distances_to_a_box():
    P, I = box_mesh(2, 2, 2)
    Q = np.array([[1, 1, 2.3],        # above a face: 0.3
                  [1, 1, 1.9],        # inside, 0.1 under the top
                  [2.3, 2.4, 1.0],    # off an edge: √(0.3² + 0.4²)
                  [2.1, 2.2, 2.2],    # off a corner: √(0.1² + 0.2² + 0.2²)
                  [1, 1, 1],          # the centre: 1
                  [0, 0.5, 1.5]])     # on the surface
    d = ts.surface_distance(Q, P, I)
    assert d == pytest.approx([0.3, 0.1, 0.5, 0.3, 1.0, 0.0], abs=1e-12)


def test_surface_distance_is_exact_against_brute_force(sphere):
    P, I = ts.decimate(*sphere, 800)[:2]
    rng = np.random.default_rng(3)
    Q = rng.normal(size=(300, 3))
    Q = Q / np.linalg.norm(Q, axis=1)[:, None] * rng.uniform(4, 14, 300)[:, None]
    fast = ts.surface_distance(Q, P, I)
    A, B, C = P[I[:, 0]], P[I[:, 1]], P[I[:, 2]]
    brute = np.array([ts._point_triangle(np.repeat(q[None], len(I), axis=0), A, B, C).min() for q in Q])
    assert np.abs(fast - brute).max() < 1e-12
    # and against the sphere itself: the polyhedron is within its sag of radius R
    assert np.abs(fast - np.abs(np.linalg.norm(Q, axis=1) - R)).max() < 0.2


def test_self_intersection_is_counted():
    P, I = box_mesh(2, 2, 2)
    assert ts.self_intersections(P, I) == 0
    both_P = np.concatenate([P, P + [1.0, 0.7, 0.4]])  # a second box pushed half-way into the first
    both_I = np.concatenate([I, I + len(P)])
    assert ts.self_intersections(both_P, both_I) > 0
    data, rep = ts.mesh_to_step(both_P, both_I, "two boxes")
    assert not rep["ok"] and rep["failed"] == ["self_intersections"] and data == b""
    apart_P = np.concatenate([P, P + [5.0, 0.7, 0.4]])
    assert ts.self_intersections(apart_P, both_I) == 0
    data, rep = ts.mesh_to_step(apart_P, both_I, "two bodies")  # sound, but not one solid: refused too
    assert not rep["ok"] and rep["failed"] == ["one_solid"] and rep["reimported_solids"] == 2


# ----------------------------------------------------------------------------- the solid and the file
def test_box_becomes_a_six_face_solid_with_the_exact_volume():
    P, I = box_mesh(30, 20, 10)
    data, rep = ts.mesh_to_step(P, I, "Box")
    assert rep["ok"] and rep["failed"] == []
    assert rep["triangles_in"] == rep["triangles"] == 12 and rep["faces"] == 6 and rep["flat_faces"] == 6
    assert rep["reimported_solids"] == 1 and rep["reimported_shells"] == 1 and rep["all_valid"] and rep["closed"]
    assert rep["reimported_volume_mm3"] == pytest.approx(6000, rel=1e-12)
    assert rep["deviation_max_mm"] == 0 and rep["self_intersections"] == 0
    assert data.startswith(b"ISO-10303-21;") and len(data) == rep["bytes"] < 10_000
    assert data.count(b"ADVANCED_FACE") == 6 and data.count(b"= PLANE(") == 6 and b"PCURVE" not in data
    assert data.count(b"VERTEX_POINT") == 8 and data.count(b"EDGE_CURVE") == 12  # the diagonals are gone
    # FORGE's own STEP reader (the import feature) sees the same part
    import cadquery as cq

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "box.step")
        with open(path, "wb") as fh:
            fh.write(data)
        solids = cq.importers.importStep(path).solids().vals()
    assert len(solids) == 1 and solids[0].isValid() and len(solids[0].Faces()) == 6
    assert solids[0].Volume() == pytest.approx(6000, rel=1e-12)
    bb = solids[0].BoundingBox()
    assert (bb.xlen, bb.ylen, bb.zlen) == pytest.approx((30, 20, 10), abs=1e-6)


def test_a_tilted_box_in_32_bit_coordinates_still_gets_six_exactly_flat_faces():
    P, I = box_mesh(30, 20, 10, n=6, rot=rotation([1, 2, 3], 37.0))
    label, planes = ts.find_planes(P, I)
    assert len(planes) == 6 and (label >= 0).all()
    data, rep = ts.mesh_to_step(P, I, "Tilted box", target_triangles=12)
    assert rep["ok"] and rep["triangles"] == 12 and rep["faces"] == 6
    # the 32-bit corners were moved onto their planes: by less than the flatness tolerance, reported
    assert 0 < rep["flattening_moved_max_mm"] < 4 * ts.FLAT_REL * 40
    assert rep["deviation_max_mm"] < 4 * ts.FLAT_REL * 40
    assert rep["reimported_volume_mm3"] == pytest.approx(6000, rel=2e-6)  # float32 corners: ~1e-7 relative each
    assert rep["step_vs_simplified_pct"] < 1e-9


def test_a_plate_with_a_hole_keeps_its_flat_faces_whole_with_the_hole_as_an_inner_loop():
    import cadquery as cq

    part = cq.Workplane("XY").box(40, 30, 5).faces(">Z").workplane().hole(10)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "plate.stl")
        cq.exporters.export(part, path, tolerance=0.01, angularTolerance=0.1)
        P, I = read_stl(path)
    topo = mesh_topology(I, len(P))
    assert topo["watertight"] and topo["oriented"]
    label, planes = ts.find_planes(P, I)
    assert len(planes) == 6  # the six flat sides; the bore's facets are not "flat faces"
    data, rep = ts.mesh_to_step(P, I, "Plate")
    assert rep["ok"] and rep["flat_faces"] == 6 and rep["reimported_solids"] == 1 and rep["all_valid"]
    alone, flats = ts.flat_faces(P, I, label, planes)
    loops = sorted(len(f["loops"]) for f in flats)
    assert loops == [1, 1, 1, 1, 2, 2]  # top and bottom: an outer loop and the hole
    n_wall = int(alone.sum())  # the bore's wall: two triangles per facet of the polygon
    assert rep["faces"] == 6 + n_wall and n_wall % 2 == 0 and n_wall >= 2 * 32
    # volume: the STEP is the mesh exactly, and the mesh is the plate minus an inscribed polygon
    assert rep["step_vs_simplified_pct"] < 1e-9
    k = n_wall // 2
    polygon = 0.5 * k * 5.0 ** 2 * math.sin(2 * math.pi / k)
    assert rep["reimported_volume_mm3"] == pytest.approx(40 * 30 * 5 - polygon * 5, rel=1e-6)
    assert rep["reimported_volume_mm3"] == pytest.approx(40 * 30 * 5 - math.pi * 25 * 5, rel=2e-3)


def test_sphere_to_step_is_one_valid_solid_with_the_meshes_volume(sphere):
    P, I = sphere
    data, rep = ts.mesh_to_step(P, I, "Ball", target_triangles=2000)
    assert rep["ok"], rep
    assert rep["triangles_in"] == len(I) and rep["triangles"] == 2000 and rep["faces"] == 2000
    assert rep["flat_faces"] == 0  # nothing on a sphere is flat
    assert rep["reimported_solids"] == 1 and rep["all_valid"] and rep["closed"]
    # the solid IS the simplified mesh: same polyhedron, so the same volume to round-off
    assert rep["reimported_volume_mm3"] == pytest.approx(rep["simplified_mesh_volume_mm3"], rel=1e-9)
    assert rep["step_vs_simplified_pct"] < ts.STEP_VOLUME_TOL * 100
    # and close to the original mesh and the true sphere (see the sag argument above)
    sag = 8 * math.pi * R / (3 * math.sqrt(3) * 2000)
    assert rep["volume_error_pct"] < 100 * 3 * sag / R < ts.RESULT_VOLUME_TOL * 100 * 2
    assert rep["reimported_volume_mm3"] == pytest.approx(4 / 3 * math.pi * R ** 3, rel=3 * sag / R)
    assert rep["deviation_max_mm"] < 2 * sag and rep["deviation_back_max_mm"] < 2 * sag
    assert rep["deviation_max_mm"] <= rep["deviation_limit_mm"] == pytest.approx(ts.DEVIATION_EDGES * rep["mesh_median_edge_mm"])
    assert rep["deviation_points"] == len(P) and rep["self_intersections"] == 0
    assert len(data) == rep["bytes"] and data.count(b"ADVANCED_FACE") == 2000
    json.dumps(rep)  # goes into a response header


def test_the_file_says_what_it_is(sphere):
    P, I = sphere
    data, rep = ts.mesh_to_step(P, I, "Ball's \\ bracket ü", target_triangles=2000)
    assert rep["ok"], rep["failed"]
    head = data[:1200].decode("ascii")
    assert head.startswith("ISO-10303-21;") and "FORGE" in head
    assert "faceted solid" in " ".join(head.split()) and "not smooth NURBS" in " ".join(head.split())
    assert b"PRODUCT('Ball_s _ bracket _ (faceted solid)','Ball_s _ bracket _ (faceted solid)'" in data.replace(b"\n", b"").replace(b"  ", b"")
    assert "faceted" in rep["kind"] and "not smooth NURBS" in rep["kind"]
    assert "AI" not in rep["kind"] and b"AI" not in data[:1200]
    assert b"SI_UNIT(.MILLI.,.METRE.)" in data


def test_a_result_that_fails_a_check_is_not_delivered(sphere):
    P, I = sphere
    # a volume that isn't this mesh's
    data, rep = ts.mesh_to_step(P, I, "Ball", expected_volume_mm3=2 * mesh_signed_volume(P, I), target_triangles=1000)
    assert not rep["ok"] and rep["failed"] == ["result_volume"] and rep["volume_error_pct"] > 49
    # a distance limit the simplification can't meet anywhere (not a local slip, so no place to
    # protect): it tries with twice the triangles, twice, then refuses
    data, rep = ts.mesh_to_step(P, I, "Ball", target_triangles=500, max_deviation_mm=0.02)
    assert not rep["ok"] and rep["failed"] == ["deviation"] and data == b"" and rep["bytes"] == 0
    assert [a["target_triangles"] for a in rep["attempts"]] == [500, 1000, 2000]
    devs = [a["deviation_max_mm"] for a in rep["attempts"]]
    assert devs[0] > devs[1] > devs[2] > 0.02  # more triangles, closer — but not close enough
    # the same limit is met from 4000 triangles on, at the first attempt after one doubling
    data, rep = ts.mesh_to_step(P, I, "Ball", target_triangles=2000, max_deviation_mm=0.02)
    assert rep["ok"] and [a["target_triangles"] for a in rep["attempts"]] == [2000, 4000] and rep["triangles"] == 4000


def test_the_same_size_retry_does_not_use_up_a_size(sphere, monkeypatch):
    """A simplification that is only off in a few small places is redone once at the same size with
    those places left alone. That extra try used to count as one of the three: a result that needed it
    stopped at 12k triangles and was refused, although 24k would have passed (a generated gear at the
    Fast resolution, judge-pass log #42). Now three sizes are tried whether or not it happens."""
    P, I = sphere

    def few_places(P_, I_, fwd, back, back_at, tol):  # "off in three places", whatever the real picture is
        off = np.zeros(len(P_), bool)
        off[:3] = True
        return off

    monkeypatch.setattr(ts, "_off_places", few_places)
    data, rep = ts.mesh_to_step(P, I, "Ball", target_triangles=500, max_deviation_mm=0.02)
    assert not rep["ok"] and rep["failed"] == ["deviation"] and data == b""
    assert [a["target_triangles"] for a in rep["attempts"]] == [500, 500, 1000, 2000]
    assert [a["vertices_kept"] for a in rep["attempts"]] == [0, 3, 3, 3]
    assert ts.MAX_ATTEMPTS == 3


def test_the_places_where_a_simplification_cuts_through_itself_are_found_on_the_original_mesh():
    """A simplified surface that cuts through itself in one place: the original mesh's vertices near that
    place (and two rings around them) are the ones a retry leaves alone; the rest stay free."""
    P, I = box_mesh(30, 20, 10, n=20)
    # the "simplified" surface: two triangles through each other near the corner (0, 0, 0), and one far away
    P1 = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0],                 # in the plane z = 0
                   [1, 1, -1], [1, 1, 1], [3, 3, 1],                # pierces it at (1, 1, 0)
                   [28, 18, 10], [30, 18, 10], [28, 20, 10]], float)
    I1 = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]])
    assert len(ts.crossing_vertices(P1, I1)) > 0
    off = ts._crossing_places(P, I, P1, I1, reach=1.5)
    assert off.any() and off.sum() < 0.2 * len(P)
    assert np.linalg.norm(P[off], axis=1).max() < 12      # all of them around that corner
    assert off[np.linalg.norm(P, axis=1) < 1.4].all()     # and every vertex right at it
    assert not off[np.linalg.norm(P - [30, 20, 10], axis=1) < 5].any()
    # a sound surface: nothing to protect
    assert not ts._crossing_places(P, I, P1[[0, 1, 2, 6, 7, 8]], np.array([[0, 1, 2], [3, 4, 5]]), reach=1.5).any()


def test_kept_vertices_survive_the_simplification_untouched(sphere):
    P, I = sphere
    keep = P[:, 0] > 9.0  # a cap of the sphere
    assert 200 < keep.sum() < 2000
    P1, I1, info = ts.decimate(P, I, 1000, keep=keep)
    after = {tuple(p) for p in P1.tolist()}
    assert all(tuple(p) in after for p in P[keep].tolist())  # every one still there, bit for bit
    assert (P1[:, 0] > 9.0).sum() == keep.sum()  # and the cap got no new vertices
    topo = mesh_topology(I1, len(P1))
    assert topo["watertight"] and topo["oriented"] and topo["shells"] == 1


def test_a_thin_fin_lost_by_the_simplification_is_put_back_instead_of_doubling_the_file():
    """Quadrics can't see a thin fin: folding it flat along its own faces costs almost nothing.
    (Found on a real result: a 0.05 mm fin standing 0.8 mm out of the bracket's base; that fin
    was a reconstruction bug, since fixed, but a design can still have thin features.) The
    distance check sees it, and the second try keeps the same size and leaves that place alone."""
    P, I = box_mesh(30, 20, 10, n=20)
    mid = (P[:, 0] > 7) & (P[:, 0] < 23)
    edge = mid & (np.abs(P[:, 1] - 20) < 1e-9) & (np.abs(P[:, 2]) < 1e-9)  # the bottom edge at y = 20 …
    row = mid & (np.abs(P[:, 1] - 19) < 1e-9) & (np.abs(P[:, 2]) < 1e-9)   # … and the row beside it
    P[edge, 2] = -2.0   # the edge goes 2 mm down, still in the side's plane,
    P[row, 1] = 19.95   # and the fin it makes is 0.05 mm thick at its root
    assert edge.sum() == row.sum() == 11
    volume = mesh_signed_volume(P, I)
    assert 6000.5 < volume < 6002
    data, rep = ts.mesh_to_step(P, I, "Fin", target_triangles=12)
    first, second = rep["attempts"]
    assert first["vertices_kept"] == 0 and first["deviation_max_mm"] > rep["deviation_limit_mm"]  # the fin was gone
    assert first["deviation_max_mm"] > 1.0
    assert second["target_triangles"] == first["target_triangles"] == 12 and 0 < second["vertices_kept"] < 0.05 * len(P)
    assert second["deviation_max_mm"] <= 1e-9
    assert rep["ok"] and rep["triangles"] < 300 and rep["reimported_solids"] == 1 and rep["all_valid"]
    assert rep["reimported_volume_mm3"] == pytest.approx(volume, rel=1e-9)  # with the fin
    back = ts.read_step(data)
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(back, box, False, False)
    assert box.CornerMin().Z() == pytest.approx(-2.0, abs=1e-6)


def test_a_full_size_generated_bracket_converts_in_a_worker_process():
    """The real thing: the part-only bracket of docs/evidence/generative (about 130,000 triangles,
    generated inside the original part, so most of its surface is the part's own flat faces and bores), through
    the same worker job the server uses."""
    from forge.worker import POOL

    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "docs", "evidence", "generative")
    if not os.path.exists(os.path.join(folder, "bracket_part.stl")):
        pytest.skip("the evidence meshes are not in this checkout")
    P, I = read_stl(os.path.join(folder, "bracket_part.stl"))
    with open(os.path.join(folder, "results.json")) as fh:
        run = json.load(fh)["runs"]["bracket_part"]
    expected, n_in = run["checks"]["volume_mm3"], run["triangles"]
    assert len(I) == n_in and 120_000 < n_in < 140_000  # the file is the run's mesh, at full size
    data, rep = POOL.run_sync("generative_step", P, I, "Bracket", expected, timeout=300)
    assert rep["ok"], rep["failed"]
    assert rep["triangles_in"] == n_in and rep["triangles"] == ts.TARGET_TRIANGLES and len(rep["attempts"]) == 1
    assert rep["reimported_solids"] == 1 and rep["all_valid"] and rep["closed"] and rep["self_intersections"] == 0
    assert rep["expected_volume_mm3"] == expected and rep["volume_error_pct"] < 0.05  # measured 0.006 % (2026-11-29)
    assert rep["step_vs_simplified_pct"] < 1e-8
    # a quarter of a voxel: the mesh's median edge is its 0.25 mm marching-cubes cell
    assert rep["mesh_median_edge_mm"] == pytest.approx(0.25, abs=1e-3) and rep["deviation_limit_mm"] == pytest.approx(0.125, abs=1e-3)
    assert max(rep["deviation_max_mm"], rep["deviation_back_max_mm"]) < rep["deviation_limit_mm"]
    assert rep["deviation_mean_mm"] < 0.005
    # the bracket's own flat sides are whole faces again, far fewer faces than triangles
    assert rep["flat_faces"] >= 6 and rep["faces"] < rep["triangles"] - 300
    assert len(data) == rep["bytes"] < 8_000_000
    # the base's top and bottom are whole planar faces again, each with its two bolt holes as inner
    # loops. The L-bracket's base holes are Ø4.3 at x = 13 and 31, y = 15; in the generated mesh
    # the rim where a bore meets the face is rounded by up to one 0.25 mm cell, and the loop follows it.
    import cadquery as cq

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "b.step")
        with open(path, "wb") as fh:
            fh.write(data)
        solid = cq.importers.importStep(path).solids().vals()[0]
    big = sorted(solid.Faces(), key=lambda f: -f.Area())[:2]
    assert [f.geomType() for f in big] == ["PLANE", "PLANE"]
    assert sorted(f.normalAt().z for f in big) == pytest.approx([-1, 1])
    for f in big:
        assert f.Area() > 590
        centres = []
        for w in f.innerWires():
            xy = np.array([v.toTuple() for v in w.Vertices()])[:, :2]
            c = xy.mean(axis=0)
            centre = min([(13.0, 15.0), (31.0, 15.0)], key=lambda h: np.hypot(*(c - h)))
            radius = np.linalg.norm(xy - centre, axis=1)
            assert len(xy) >= 12 and radius.min() > 2.15 - 0.05 and radius.max() < 2.15 + 0.5, (len(xy), radius.min(), radius.max())
            centres.append(centre)
        assert sorted(centres) == [(13.0, 15.0), (31.0, 15.0)]


# ----------------------------------------------------------------------------- the API
HEADERS = {"X-Forge-Client": "generative-step-workspace-0001"}


@pytest.fixture(scope="module")
def generated():
    """A small real generative run (as tests/test_generative_api.py), then its STEP download."""
    from forge.api import app
    from tests.test_generative_api import body

    with TestClient(app) as client:
        with client.stream("POST", "/api/generative/stream", json=body(), headers=HEADERS) as res:
            assert res.status_code == 200
            events = [json.loads(line) for line in res.iter_lines() if line]
        assert events[-1]["type"] == "result", events[-1]
        yield client, events[-1]["data"]


def test_api_delivers_a_verified_step_solid_for_a_generative_result(generated):
    client, r = generated
    res = client.get(f"/api/generative/{r['job']}/export.step", headers=HEADERS)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "model/step"
    assert "test_beam_generative.step" in res.headers["content-disposition"]
    rep = json.loads(res.headers["x-forge-verification"])
    assert rep["ok"] and rep["format"] == "step" and "faceted solid" in rep["kind"] and "not smooth NURBS" in rep["kind"]
    assert rep["reimported_solids"] == 1 and rep["all_valid"] and rep["closed"]
    assert rep["triangles_in"] == r["mesh"]["triangle_count"] and 0 < rep["faces"] <= rep["triangles"] <= rep["triangles_in"]
    # against the result's own volume, and the distance to the generated surface in the header
    assert rep["expected_volume_mm3"] == pytest.approx(r["checks"]["volume_mm3"])
    assert rep["volume_error_pct"] < ts.RESULT_VOLUME_TOL * 100
    assert rep["step_vs_simplified_pct"] < ts.STEP_VOLUME_TOL * 100
    assert 0 <= rep["deviation_mean_mm"] <= rep["deviation_max_mm"] <= rep["deviation_limit_mm"]
    assert rep["deviation_back_max_mm"] <= rep["deviation_limit_mm"] and rep["self_intersections"] == 0
    assert rep["flat_faces"] >= 4  # the beam's own flat sides come back as flat faces
    assert res.content.startswith(b"ISO-10303-21;") and len(res.content) == rep["bytes"]
    # an independent read of the delivered bytes
    back = ts.solid_checks(ts.read_step(res.content))
    assert back["solids"] == 1 and back["all_valid"] and back["closed"]
    assert back["volume_mm3"] == pytest.approx(r["checks"]["volume_mm3"], rel=ts.RESULT_VOLUME_TOL)
    assert back["volume_mm3"] == pytest.approx(rep["reimported_volume_mm3"], rel=1e-12)


def test_api_step_is_private_to_the_workspace_and_stp_is_the_same_file(generated):
    client, r = generated
    stp = client.get(f"/api/generative/{r['job']}/export.stp", headers=HEADERS)
    assert stp.status_code == 200 and stp.headers["content-type"] == "model/step"
    assert stp.headers["content-disposition"].endswith('_generative.step"')
    other = client.get(f"/api/generative/{r['job']}/export.step", headers={"X-Forge-Client": "another-workspace-00000003"})
    assert other.status_code == 404
    assert client.get(f"/api/generative/{'0' * 32}/export.step", headers=HEADERS).status_code == 404
    # the mesh formats are untouched
    stl = client.get(f"/api/generative/{r['job']}/export.stl", headers=HEADERS)
    assert stl.status_code == 200 and json.loads(stl.headers["x-forge-verification"])["kind"] == "triangle mesh (not B-rep)"
    assert any("faceted solid" in x and "not smooth NURBS" in x for x in r["limits"])
    assert not any("AI" in x for x in r["limits"])


def test_api_step_is_built_once_and_an_altered_copy_is_built_again(generated):
    """Building the STEP file takes a CAD worker seconds to a minute: the next download of the
    same result is the file already built and checked, unless that copy no longer matches."""
    from forge.routes import generative as gen

    client, r = generated
    url = f"/api/generative/{r['job']}/export.step"
    first = client.get(url, headers=HEADERS)
    again = client.get(url, headers=HEADERS)
    assert first.status_code == again.status_code == 200
    assert again.content == first.content and json.loads(again.headers["x-forge-verification"])["cached"] is True
    step, _ = gen._step_paths(r["job"])
    with open(step, "ab") as fh:  # a torn or altered copy on disk is never delivered
        fh.write(b"\n/* altered */\n")
    rebuilt = client.get(url, headers=HEADERS)
    rep = json.loads(rebuilt.headers["x-forge-verification"])
    assert rebuilt.status_code == 200 and rep["ok"] and "cached" not in rep
    assert rebuilt.content.split(b"DATA;")[1] == first.content.split(b"DATA;")[1]  # the same solid (header has a date)
    # another workspace still can't have it, cached or not
    assert client.get(url, headers={"X-Forge-Client": "another-workspace-00000003"}).status_code == 404
