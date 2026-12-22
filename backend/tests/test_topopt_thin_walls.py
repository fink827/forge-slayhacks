"""Generative design, thin walls (judge-pass log #42): the measurement of walls on every
triangle of a mesh (`thin_sheets`), the measurement of sheets on the implicit field before
meshing (`_run_thickness`) and their repair (`_repair_sheets`).

Everything here is checked against a number worked out by hand on a shape built for the test: no
optimiser runs, no CAD kernel and no tetrahedral mesher, so the results are the same on every
platform."""
import numpy as np
import pytest

from forge.engine import mesh_signed_volume, wall_thickness
from forge.topopt.reconstruct import MIN_SHEET_MM, _repair_sheets, _run_thickness, mesh_topology, thin_sheets


# ----------------------------------------------------------------------------- shapes with known walls
def _grid_face(o, u, v, nu: int, nv: int):
    """A parallelogram o + s·u + t·v as nu × nv × 2 triangles; its normal is u × v."""
    s, t = np.meshgrid(np.linspace(0, 1, nu + 1), np.linspace(0, 1, nv + 1), indexing="ij")
    P = np.asarray(o, float) + s[..., None] * np.asarray(u, float) + t[..., None] * np.asarray(v, float)
    idx = np.arange((nu + 1) * (nv + 1)).reshape(nu + 1, nv + 1)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    return P.reshape(-1, 3), np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])


def _join(parts):
    P, I, n = [], [], 0
    for p, i in parts:
        P.append(p)
        I.append(i + n)
        n += len(p)
    P, I = np.concatenate(P), np.concatenate(I)
    _, first, inv = np.unique(np.round(P, 9), axis=0, return_index=True, return_inverse=True)  # weld the seams
    I = inv.reshape(-1)[I]
    keep = (I[:, 0] != I[:, 1]) & (I[:, 1] != I[:, 2]) & (I[:, 2] != I[:, 0])  # a face collapsed to a point at one end
    return P[first], I[keep]


def _box(size, n=(20, 20, 2)):
    """A closed box [0, size], outward triangles."""
    x, y, z = size
    nx, ny, nz = n
    return _join([
        _grid_face((0, 0, 0), (0, y, 0), (x, 0, 0), ny, nx), _grid_face((0, 0, z), (x, 0, 0), (0, y, 0), nx, ny),
        _grid_face((0, 0, 0), (x, 0, 0), (0, 0, z), nx, nz), _grid_face((0, y, 0), (0, 0, z), (x, 0, 0), nz, nx),
        _grid_face((0, 0, 0), (0, 0, z), (0, y, 0), nz, ny), _grid_face((x, 0, 0), (0, y, 0), (0, 0, z), ny, nz),
    ])


def _wedge(angle_deg: float, length: float = 20.0, run: float = 10.0, n: int = 40):
    """A prism whose cross-section is a triangle with the given angle at the edge x = 0, z = 0."""
    h = run * np.tan(np.radians(angle_deg))
    top = _grid_face((0, 0, 0), (run, 0, h), (0, length, 0), n, n)       # the sloping face
    bottom = _grid_face((0, 0, 0), (0, length, 0), (run, 0, 0), n, n)    # z = 0
    back = _grid_face((run, 0, 0), (0, length, 0), (0, 0, h), n, n)      # x = run
    # the two triangular ends: the unit square mapped onto the triangle (one side collapses onto the edge)
    ends = []
    for y, flip in ((0.0, False), (length, True)):
        a, b = np.meshgrid(np.linspace(0, 1, n + 1), np.linspace(0, 1, n + 1), indexing="ij")
        P = np.stack([run * a, np.full_like(a, y), h * a * b], axis=-1).reshape(-1, 3)
        _, I = _grid_face((0, 0, 0), (1, 0, 0), (0, 1, 0), n, n)
        ends.append((P, I[:, ::-1] if flip else I))
    return _join([top, bottom, back, *ends])


def test_the_test_shapes_are_closed_and_outward():
    for P, I in (_box((20, 20, 0.5)), _wedge(20), _wedge(45)):
        t = mesh_topology(I, len(P))
        assert t["watertight"] and t["oriented"] and t["shells"] == 1
        assert mesh_signed_volume(P, I) > 0
    assert mesh_signed_volume(*_box((20, 20, 0.5))) == pytest.approx(200.0)
    assert mesh_signed_volume(*_wedge(20)) == pytest.approx(0.5 * 10 * 10 * np.tan(np.radians(20)) * 20)


# ----------------------------------------------------------------------------- thin_sheets
def test_a_plate_thinner_than_the_limit_is_measured_on_both_faces():
    P, I = _box((20, 20, 0.5))
    r = thin_sheets(P, I, 0.8)
    assert r["limit_mm"] == 0.8
    assert r["area_mm2"] == pytest.approx(2 * 20 * 20)      # the two large faces, all of them
    assert r["min_mm"] == pytest.approx(0.5, abs=1e-9)
    assert r["triangles"] == 2 * 20 * 20 * 2
    assert r["edge_area_mm2"] == 0.0 and r["own_area_mm2"] == 0.0
    # the engine's sampled ray cast reads the same wall
    assert wall_thickness(P.astype(np.float32), I)["min"] == pytest.approx(0.5, abs=1e-3)


def test_a_plate_at_or_above_the_limit_has_no_thin_wall():
    for t in (0.8001, 1.0, 3.0):
        r = thin_sheets(*_box((20, 20, t)), 0.8)
        assert r["area_mm2"] == 0.0 and r["min_mm"] is None and r["triangles"] == 0
    # just under it, it has
    assert thin_sheets(*_box((20, 20, 0.7999)), 0.8)["area_mm2"] == pytest.approx(800.0)


def _edge_strips(angle_deg: float, lim: float) -> float:
    """Width of surface that reads under `lim` next to an edge of the given angle α: s from the edge, on
    either face, the inward ray reaches the other face after s·tan α, so each face has a strip lim / tan α wide."""
    return 2 * lim / np.tan(np.radians(angle_deg))


def test_a_sharp_edge_is_not_a_thin_wall_but_a_feather_edge_is():
    """Next to an edge of angle α a solid measures as thin as you like. Up to 30° between the faces that
    is a wall tapering to nothing (a feather); above it, an edge."""
    lim, length = 0.8, 20.0
    P, I = _wedge(45)  # cross-section 45°, 90°, 45°: two sharp edges, no feather
    r = thin_sheets(P, I, lim)
    assert r["area_mm2"] == 0.0 and r["min_mm"] is None
    assert r["edge_area_mm2"] == pytest.approx(length * 2 * _edge_strips(45, lim), rel=0.15)  # triangles 0.25 mm wide

    P, I = _wedge(20)  # 20°, 90°, 70°: a feather at the 20° edge, an ordinary edge at the 70° one
    r = thin_sheets(P, I, lim)
    assert r["area_mm2"] == pytest.approx(length * _edge_strips(20, lim), rel=0.08)
    assert r["edge_area_mm2"] == pytest.approx(length * _edge_strips(70, lim), rel=0.3)
    assert 0 < r["min_mm"] < 0.1  # it tapers to nothing: the first row of triangles is 0.25 mm from the edge


def test_the_original_parts_own_thin_wall_is_counted_apart():
    """Where the original part, measured along the same line, is itself under the limit, the design could
    not be thicker: that wall is the part's, not the design's."""
    P, I = _box((20, 20, 0.5))
    r = thin_sheets(P, I, 0.8, part=(P, I))                     # the design is the whole part, a 0.5 mm plate
    assert r["area_mm2"] == 0.0 and r["min_mm"] is None and r["triangles"] == 0
    assert r["own_area_mm2"] == pytest.approx(800.0) and r["own_min_mm"] == pytest.approx(0.5, abs=1e-9)
    # the same plate left inside a part 3 mm thick, flush with its underside: the design's own thin wall
    r = thin_sheets(P, I, 0.8, part=_box((20, 20, 3.0)))
    assert r["area_mm2"] == pytest.approx(800.0) and r["min_mm"] == pytest.approx(0.5, abs=1e-9)
    assert r["own_area_mm2"] == 0.0 and r["own_min_mm"] is None
    # a part 0.7 mm thick: still the part's own (0.5 mm of it is left, and it was under the limit anyway)
    r = thin_sheets(P, I, 0.8, part=_box((20, 20, 0.7)))
    assert r["area_mm2"] == 0.0 and r["own_area_mm2"] == pytest.approx(800.0)


def test_the_thickness_of_the_original_part_along_a_line():
    from forge.topopt.reconstruct import _through

    box = _box((20, 20, 3.0))
    O = np.array([[10.0, 10.0, 1.0], [10.0, 10.0, 0.0], [5.0, 5.0, 2.9], [10.0, 10.0, 5.0], [10.2, 3.3, 1.5]])
    D = np.array([[0, 0, 1.0], [0, 0, 1.0], [0, 0, -1.0], [0, 0, 1.0], [1.0, 0, 0]])
    t = _through(box, O, D)
    assert t[:3] == pytest.approx([3.0, 3.0, 3.0])      # from inside, from a point on a face, and downwards
    assert np.isinf(t[3])                                # a line that starts outside and leaves: not through it
    assert t[4] == pytest.approx(20.0)


def test_the_mask_marks_both_sides_of_each_thin_wall():
    P, I = _box((20, 20, 0.5))
    r = thin_sheets(P, I, 0.8, mask=True)
    z = P[I].mean(axis=1)[:, 2]
    assert r["mask"].sum() == r["triangles"] and r["mask"][(z < 1e-9) | (z > 0.5 - 1e-9)].all()
    assert not r["mask"][(z > 1e-9) & (z < 0.5 - 1e-9)].any()  # the rim is no wall


def test_the_scan_does_not_depend_on_how_the_work_is_cut_up():
    P, I = _wedge(20)
    a, b = thin_sheets(P, I, 0.8), thin_sheets(P, I, 0.8, chunk=97)
    assert a == b


# ----------------------------------------------------------------------------- the field: measurement
def _line(values, ax: int, shape=(5, 5)) -> np.ndarray:
    """A field that is `values` along axis `ax` and constant across."""
    v = np.asarray(values, float)
    a = np.broadcast_to(v, (*shape, len(v))).copy()
    return np.moveaxis(a, -1, ax)


@pytest.mark.parametrize("ax", [0, 1, 2])
def test_a_run_is_as_long_as_marching_cubes_will_make_it(ax):
    level, c = 0.5, 0.7
    # one sample above the level: the surface crosses (0.9 − 0.5) / (0.9 − 0.1) of a cell before it and
    # (0.9 − 0.5) / (0.9 − 0.3) after it
    r = _run_thickness(_line([0.0, 0.1, 0.9, 0.3, 0.0], ax), level, c, ax)
    t = np.moveaxis(r["t"], ax, -1)[2, 2]
    assert t[2] == pytest.approx(c * (0.4 / 0.8 + 0.4 / 0.6))
    assert np.isinf(t[[0, 1, 3, 4]]).all()
    # three samples: two whole cells and the two ends; every sample of the run reads the same
    r = _run_thickness(_line([0.0, 0.2, 0.6, 1.0, 0.8, 0.4, 0.0], ax), level, c, ax)
    t = np.moveaxis(r["t"], ax, -1)[1, 3]
    assert t[2:5] == pytest.approx(c * (2 + 0.1 / 0.4 + 0.3 / 0.4))
    lo, hi = np.moveaxis(r["lo"], ax, -1)[1, 3], np.moveaxis(r["hi"], ax, -1)[1, 3]
    assert (lo[2:5] == 1).all() and (hi[2:5] == 5).all()
    # a run that reaches the border of the grid has no end to measure
    r = _run_thickness(_line([0.9, 0.9, 0.1, 0.0], ax), level, c, ax)
    assert np.isinf(r["t"]).all()


def _mesh_min_wall(fld: np.ndarray, level: float, c: float, limit: float) -> dict:
    from skimage.measure import marching_cubes

    v, t, _, _ = marching_cubes(fld, level=level, spacing=(c,) * 3, allow_degenerate=False)
    if mesh_signed_volume(v, t) < 0:
        t = t[:, ::-1]
    return thin_sheets(v.astype(np.float64), t.astype(np.int64), limit)


def _slab_field(n=24, k=12, peak=0.70, side=0.32, far=0.05):
    """A layer one sample thick at index k of the z axis, in the middle of an n³ grid (void border)."""
    f = np.zeros((n, n, n))
    f[4:-4, 4:-4, k] = peak
    f[4:-4, 4:-4, k - 1] = f[4:-4, 4:-4, k + 1] = side
    f[4:-4, 4:-4, k - 2] = f[4:-4, 4:-4, k + 2] = far
    return f


def test_a_layer_just_above_the_level_is_a_paper_thin_sheet_and_the_field_measure_says_so():
    """The enclosure of log #42 in numbers: a layer whose blurred value is 0.70, between samples at
    0.32, meshed at the level 0.686. Marching cubes makes it c·2·(0.70 − 0.686)/(0.70 − 0.32) thick."""
    level, c = 0.686, 0.756
    f = _slab_field()
    expect = c * 2 * (0.70 - level) / (0.70 - 0.32)
    assert expect == pytest.approx(0.0557, abs=1e-4)
    t = _run_thickness(f, level, c, 2)["t"]
    assert t[12, 12, 12] == pytest.approx(expect)
    m = _mesh_min_wall(f, level, c, MIN_SHEET_MM)
    assert m["min_mm"] == pytest.approx(expect, rel=1e-4)   # the mesh agrees with the field measure (32-bit vertices)
    assert m["area_mm2"] > 0.9 * 2 * (15 * c) ** 2          # both faces of the 16 × 16-sample layer


# ----------------------------------------------------------------------------- the field: repair
def test_a_field_without_a_thin_sheet_is_returned_as_it_is():
    f = np.zeros((16, 16, 16))
    f[3:-3, 3:-3, 6:10] = 0.95   # four samples across: 3 cells and the two ends, far above 0.8 mm
    f[3:-3, 3:-3, 5] = f[3:-3, 3:-3, 10] = 0.2
    out, n = _repair_sheets(f, None, 0.5, 0.5, f > 0.5, MIN_SHEET_MM)
    assert out is f and n == 0


def test_a_solid_layer_just_above_the_level_is_set_decidedly_solid():
    """The same layer as above, where the optimiser's voxel is solid: its sample goes to 1, so the level
    no longer decides how much is left of it: c·2·(1 − 0.686)/(1 − 0.32) instead of c·2·(0.70 − 0.686)/(0.70 − 0.32)."""
    level, c = 0.686, 0.756
    f = _slab_field()
    solid = f >= 0.70
    out, n = _repair_sheets(f, None, level, c, solid, MIN_SHEET_MM)
    assert n == 16 * 16 and (out[solid] == 1.0).all()
    assert np.array_equal(out[~solid], f[~solid]) and f.max() == 0.70   # nothing else changed, the input neither
    expect = c * 2 * (1 - level) / (1 - 0.32)
    assert expect == pytest.approx(0.698, abs=1e-3)
    assert _run_thickness(out, level, c, 2)["t"][12, 12, 12] == pytest.approx(expect)
    assert _mesh_min_wall(out, level, c, MIN_SHEET_MM)["min_mm"] == pytest.approx(expect, rel=1e-4)


def test_the_other_half_of_a_solid_voxel_joins_a_sheet_that_is_still_too_thin():
    """Two fine samples to a voxel: the blur had left the second one of a solid voxel under the level. The
    sheet is still under 0.8 mm with the first at 1, so the second is set to 1 too, and the wall is one cell
    plus its two ends."""
    level, c = 0.686, 0.756
    f = _slab_field()
    solid = np.zeros(f.shape, bool)
    solid[4:-4, 4:-4, 12:14] = True      # the voxel: samples 12 (0.70) and 13 (0.32)
    out, n = _repair_sheets(f, None, level, c, solid, MIN_SHEET_MM)
    assert n == 2 * 16 * 16 and (out[solid] == 1.0).all() and np.array_equal(out[~solid], f[~solid])
    expect = c * (1 + (1 - level) / (1 - 0.32) + (1 - level) / (1 - 0.05))
    assert expect == pytest.approx(1.355, abs=1e-3)
    assert _run_thickness(out, level, c, 2)["t"][12, 12, 12] == pytest.approx(expect)
    assert _mesh_min_wall(out, level, c, MIN_SHEET_MM)["triangles"] == 0   # no wall under 0.8 mm is left


def test_a_thin_sheet_where_the_design_is_not_solid_is_left_alone():
    f = _slab_field()
    out, n = _repair_sheets(f, None, 0.686, 0.756, np.zeros(f.shape, bool), MIN_SHEET_MM)
    assert out is f and n == 0


def test_the_repair_never_grows_past_an_exact_surface():
    """`cap` is the limit the exact surfaces put on the field (level + signed distance into the allowed
    side ÷ 2 cells). The face z = z0 lies 0.2 cell beyond the layer's sample: the repaired wall ends exactly
    there, and nowhere is the solid outside the allowed side."""
    level, c = 0.686, 0.756
    f = _slab_field()
    z = np.arange(f.shape[2]) * c
    z0 = (12 + 0.2) * c
    cap = np.broadcast_to(np.clip(level + (z0 - z) / (2 * c), 0.0, 1.0), f.shape)
    solid = f >= 0.70
    out, n = _repair_sheets(f, cap, level, c, solid, MIN_SHEET_MM)
    assert n == 16 * 16
    meshed = np.minimum(out, cap)
    assert not (meshed[:, :, 13:] > level).any()                      # nothing beyond the face
    assert ((meshed > level) <= (cap > level)).all()
    # from the face (0.2 cell beyond the sample: the ramp is linear, marching cubes puts the surface on it
    # exactly) to the crossing on the free side: the sample is at level + 0.1 there, its neighbour at 0.32
    r = _run_thickness(meshed, level, c, 2)
    assert r["e_hi"][12, 12, 12] == pytest.approx(0.2 * c)
    assert r["t"][12, 12, 12] == pytest.approx(0.2 * c + c * 0.1 / (level + 0.1 - 0.32))


def test_an_oblique_sheet_is_measured_across_not_along_the_grid():
    """A flat sheet of thickness T with unit normal n reads T / |n_a| along axis a, so T = (Σ t_a⁻²)^(−½).
    At 45° to two axes a sheet that reads 0.444 mm along each is 0.314 mm thick: under a 0.4 mm limit,
    although the same layer square to the grid (0.444 mm) is not."""
    level, c, n = 0.5, 0.5, 20
    run = 2 * c * (0.9 - level) / 0.9          # one sample at 0.9 between two at 0
    assert run == pytest.approx(0.4444, abs=1e-4) and run / np.sqrt(2) < 0.4 < run
    i, j, _ = np.meshgrid(np.arange(n), np.arange(n), np.arange(n), indexing="ij")
    inner = (i > 3) & (i < n - 4) & (j > 3) & (j < n - 4)
    f = np.where(inner & (i + j == n), 0.9, 0.0)
    for ax in (0, 1):
        assert _run_thickness(f, level, c, ax)["t"][10, 10, 10] == pytest.approx(run)
    assert _run_thickness(f, level, c, 2)["t"][10, 10, 10] == np.inf   # along the sheet, to the border of the grid
    out, changed = _repair_sheets(f, None, level, c, f > 0, 0.4)
    assert changed > 0 and out.max() == 1.0
    g = np.zeros((n, n, n))
    g[4:-4, 4:-4, 10] = 0.9
    assert _run_thickness(g, level, c, 2)["t"][10, 10, 10] == pytest.approx(run)
    out, changed = _repair_sheets(g, None, level, c, g > 0, 0.4)
    assert out is g and changed == 0


# ----------------------------------------------------------------------------- in the reconstruction
def _bar():
    """A solid bar from the clamped face to the load, in a 20 × 6 × 8 cantilever grid of 1 mm voxels."""
    from forge.topopt.benchmarks import cantilever

    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.zeros(p.shape)
    rho[:, 1:5, 0:4] = 1.0
    return p, rho


@pytest.mark.filterwarnings("ignore::DeprecationWarning")  # scikit-image internals on NumPy 2.5
def test_a_design_without_thin_sheets_is_meshed_exactly_as_before_and_says_so():
    from forge.topopt.reconstruct import reconstruct

    p, rho = _bar()
    m = reconstruct(p, rho)
    c = m["checks"]
    assert c["ok"] and c["sheet_samples"] == 0 and c["sheet_vertices_unsmoothed"] == 0 and c["level_guard"] == 0.0
    tw = c["thin_walls"]
    assert tw["limit_mm"] == MIN_SHEET_MM and tw["triangles"] == 0 and tw["area_mm2"] == 0.0 and tw["min_mm"] is None
    tri = m["P"][m["I"]]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum()
    assert tw["surface_mm2"] == pytest.approx(area, rel=1e-6)
    # with the repair and the measurement switched off: the same mesh, vertex for vertex
    off = reconstruct(p, rho, min_sheet_mm=None)
    assert off["checks"]["thin_walls"] is None
    assert np.array_equal(off["P"], m["P"]) and np.array_equal(off["I"], m["I"])


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_the_level_guard_keeps_every_check_and_the_volume():
    from forge.topopt.reconstruct import LEVEL_GUARD, reconstruct

    p, rho = _bar()
    m, g = reconstruct(p, rho), reconstruct(p, rho, level_guard=LEVEL_GUARD)
    assert g["checks"]["ok"] and g["checks"]["level_guard"] == LEVEL_GUARD == 0.02
    assert g["checks"]["volume_mm3"] == pytest.approx(m["checks"]["volume_mm3"], rel=0.005)
    assert g["checks"]["thin_walls"]["triangles"] == 0


# ----------------------------------------------------------------------------- what the result says
def test_the_result_says_how_much_wall_is_under_the_limit_and_how_thin():
    from forge.topopt.pipeline import wall_notes

    scan = {"limit_mm": 0.8, "surface_mm2": 5000.0, "area_mm2": 0.0, "min_mm": None, "triangles": 0,
            "own_area_mm2": 0.0, "own_min_mm": None, "edge_area_mm2": 12.0}
    assert wall_notes({"thin_walls": scan, "min_wall_mm": 0.05, "level_guard": 0.0}) == []   # an edge reading is no wall
    notes = wall_notes({"thin_walls": {**scan, "area_mm2": 6.25, "min_mm": 0.587, "triangles": 31}})
    assert len(notes) == 1
    assert "6.2 mm² of the surface (0.12 %)" in notes[0] and "thinner than 0.8 mm" in notes[0] and "0.59 mm" in notes[0]
    # a speck (a few triangles, under 1 mm² in all) is in the checks, not in a note
    assert wall_notes({"thin_walls": {**scan, "area_mm2": 0.2, "min_mm": 0.47, "triangles": 3}}) == []
    assert wall_notes({"thin_walls": {**scan, "own_area_mm2": 0.3, "own_min_mm": 0.6}}) == []
    notes = wall_notes({"thin_walls": {**scan, "surface_mm2": 50_000.0, "area_mm2": 1.2, "min_mm": 0.031, "triangles": 9}})
    assert "1.2 mm² of the surface (under 0.01 %)" in notes[0] and "the thinnest is 0.031 mm" in notes[0]
    notes = wall_notes({"thin_walls": {**scan, "area_mm2": 250.0, "min_mm": 0.31, "triangles": 900}})
    assert "250 mm² of the surface (5.0 %)" in notes[0]
    notes = wall_notes({"thin_walls": {**scan, "own_area_mm2": 40.0, "own_min_mm": 0.6}})
    assert len(notes) == 1 and "original part is itself thinner than 0.8 mm" in notes[0] and "40 mm²" in notes[0]
    notes = wall_notes({"thin_walls": scan, "level_guard": 0.02})
    assert len(notes) == 1 and "built again" in notes[0] and "0.02" in notes[0] and "no self-intersections" in notes[0]
    # a result made without the scan keeps the sampled reading
    assert "0.05 mm" in wall_notes({"thin_walls": None, "min_wall_mm": 0.05})[0]
