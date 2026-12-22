"""Every support the user picked stays in a generative result, and the verification holds the result by
all of them (judge pass rc21, 2026-12-13, finding 2: the guided demo's bracket lost one of its two wall
bolt holes and was then verified held by the other one alone).

A fully held face can take force and moment on its own, so a stiffness optimiser has no reason to keep a
second support connected: on the default bracket (draft, 60 %) it carved away the material joining the
upper bolt hole's kept ring to the rest, and the clean-up then dropped the ring as an island."""
import numpy as np
import pytest

from forge import fea
from forge.engine import DesignError, build_components
from forge.spec import default_spec
from forge.topopt import pipeline
from forge.topopt.benchmarks import cantilever
from forge.topopt.problem import problem_from_part
from forge.topopt.reconstruct import clean_density, mounting_flange, reconstruct
from forge.topopt.verify import verify


def _two_supports():
    """A 20×6×8 cantilever held only at two separate patches of its x = 0 face: one low (the bar's) and
    one high. Bar from the low patch to the load; a stub on the high patch, joined to nothing."""
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    nx, ny, nz = p.shape
    fixed = p.fixed.reshape(nx + 1, ny + 1, nz + 1, 3)
    keep = np.zeros_like(fixed)
    keep[0, 1:6, 0:4] = True   # low patch, where the bar is
    keep[0, 1:6, 7:9] = True   # high patch
    p.fixed[:] = (fixed & keep).reshape(-1, 3)
    rho = np.zeros(p.shape)
    rho[:, 1:5, 0:4] = 1.0     # the bar: low patch → load
    rho[0:2, 1:5, 7:8] = 1.0   # the stub on the high patch, three empty layers above the bar
    return p, rho


def test_a_stranded_support_is_reconnected_not_dropped():
    p, rho = _two_supports()
    clean, rep = clean_density(p, rho)
    assert rep["islands"]["count"] == 0, rep["islands"]
    assert (clean[0:2, 1:5, 7:8] > 0.5).all()                       # the stub is still there
    r = rep["reconnected"]
    assert r["count"] == 1 and r["kind"] == ["support"]
    # the strut is solid voxels joining the stub to the bar: everything solid is now one piece
    from scipy import ndimage

    assert ndimage.label(clean > 0.5)[1] == 1
    assert 0 < r["volume_mm3"] <= 80                               # a short strut, not the 160 mm³ between them


def test_material_on_an_already_used_support_is_still_an_island():
    """Reconnection is for a support the kept body doesn't reach at all, not for every scrap on one it does."""
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.zeros(p.shape)
    rho[:, 1:5, 0:4] = 1.0
    rho[0:2, 1:5, 6:8] = 1.0  # on the same clamped face the bar uses
    _, rep = clean_density(p, rho)
    assert rep["islands"]["count"] == 1 and rep["reconnected"]["count"] == 0


def _beam_two_fixtures():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=12, height=24)
    s["features"] = []
    s["material"] = "pla"
    faces = build_components(s)[1][0].shape.Faces()
    end = [i for i, f in enumerate(faces) if abs(f.Center().x + 30) < 1e-6]
    side = [i for i, f in enumerate(faces) if abs(f.Center().y + 6) < 1e-6]
    tip = [i for i, f in enumerate(faces) if abs(f.Center().x - 30) < 1e-6]
    return s, {"fixtures": end + side, "loads": [{"faces": tip, "force_n": 30.0, "direction": [0, 0, -1]}]}


def test_the_verification_refuses_a_result_without_one_of_its_fixed_faces():
    s, setup = _beam_two_fixtures()
    pp = problem_from_part(s, setup, {"target": {"mass_fraction": 0.6}, "voxels": 6000})
    p = pp.problem
    rho = p.domain.astype(float)
    x = p.origin[0] + (np.arange(p.shape[0]) + 0.5) * p.h
    y = p.origin[1] + (np.arange(p.shape[1]) + 0.5) * p.h
    rho[np.ix_(x < 10, y < -3, np.ones(p.shape[2], bool))] = 0.0  # two thirds of the y = -6 support face gone; the tip intact
    m = reconstruct(p, rho, pp.holes, pp.boundary())
    with pytest.raises(DesignError, match="fixed face"):
        verify(pp, m, quality="coarse")


@pytest.fixture(scope="module")
def demo_run():
    """The demo's step 8, as the page sends it: default bracket, suggested supports, 5 kg, draft, 60 %."""
    s = default_spec("bracket")
    g = fea.suggest(s)
    setup = {"component": g.get("component"), "fixtures": g["fixtures"],
             "loads": [{"faces": g["load_faces"], "force_n": 49.05, "direction": g["direction"]}]}
    return pipeline.run(s, setup, {"target": {"mass_fraction": 0.6}, "min_member_mm": 2.0, "resolution": "draft",
                                   "domain": "part"})


def test_the_guided_demos_bracket_keeps_both_wall_bolt_holes(demo_run):
    r = demo_run
    assert r["report"]["holes"]["lost"] == [] and r["checks"]["exact_holes"] == 4
    # held by both bores, not one: before the fix this was 0.49 (one of the two holes' area)
    assert r["verification"]["mapping"]["fixed_area_ratio"] == pytest.approx(1.0, abs=0.10)
    assert len(r["verification"]["mapping"]["fixed_faces"]) == 2
    assert all(f["ratio"] >= 0.9 for f in r["verification"]["mapping"]["fixed_faces"])
    # the optimiser itself joined the upper hole: the flange between the bolts was kept and the run repeated,
    # so no strut had to be added afterwards (2026-12-13: the strut alone gave a ring on a stalk)
    assert r["optimisation"]["reoptimised"]["supports"] == 1 and r["report"]["reconnected"]["count"] == 0
    assert any("run again" in n for n in r["notes"]) and not any("strut" in n for n in r["notes"])
    assert r["mass"]["generated_g"] <= 1.05 * r["mass"]["target_g"]


def test_the_flange_between_a_stranded_support_and_a_used_one_is_kept():
    p, rho = _two_supports()
    f = mounting_flange(p, rho)
    assert f is not None and f[0, 1:5, 4:7].all()       # the face between the two patches
    assert not f[3:].any()                              # nothing far from the mounting face
    p2 = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho2 = np.zeros(p2.shape)
    rho2[:, 1:5, 0:4] = 1.0
    assert mounting_flange(p2, rho2) is None             # every support already used: nothing to keep


def test_the_original_parts_figure_says_which_mesh_it_is_from(demo_run):
    """Judge pass rc21 finding 5: the chat answers from the fine mesh (5.07), the generative panel's
    "original" was a normal-mesh run (5.36), and nothing on the panel said so."""
    o = demo_run["verification"]["original"]
    assert o["quality"] == "normal"
    ref = fea.run_fea(default_spec("bracket"), {**{k: v for k, v in fea.suggest(default_spec("bracket")).items()
                                                   if k == "fixtures"},
                                                "loads": [{"faces": fea.suggest(default_spec("bracket"))["load_faces"],
                                                           "force_n": 49.05, "direction": [0, 0, -1]}],
                                                "quality": "normal"})
    assert o["safety_factor_p99"] == pytest.approx(ref["results"]["safety_factor_p99"], rel=1e-9)


# ----------------------------------------------------------------------------- Codex review r22a ([revision omitted]), as tests
def test_a_missing_or_sliver_small_fixed_face_is_refused():
    """A 10 × 0.5 mm fixed face on 1 mm cells: the bevel allowance (perimeter × half a cell) is larger than the
    face, so the minimum ratio went negative and an empty footprint or a 0.005 mm sliver passed."""
    from types import SimpleNamespace

    from forge.topopt.verify import _fixed_faces, _tri_area_normal

    def rectangle(w, h):
        return np.array([[0., 0., 0.], [w, 0., 0.], [w, h, 0.], [0., h, 0.]])

    P, I = rectangle(10., 0.5), np.array([[0, 1, 2], [0, 2, 3]])
    pp = SimpleNamespace(tess=(P, I, {7: (0, 2)}),
                         face_samples=lambda ids: ({"points": P[I].mean(axis=1), "normals": np.array([[0, 0, 1.]] * 2)}, None))
    for width in (0.0, 0.005):
        X = rectangle(10., width)
        tri = I if width else I[:0]
        with pytest.raises(DesignError, match="fixed face"):
            _fixed_faces(pp, X, tri, _tri_area_normal(X, tri)[0], 1.0, [7], 1.0, False)
    # the whole face found is still fine when the cells can resolve it
    assert _fixed_faces(pp, P, I, _tri_area_normal(P, I)[0], 0.1, [7], 0.05, False)[0]["ratio"] == pytest.approx(1.0)


def test_a_strut_never_fills_a_keep_out():
    """Codex probe: voxel (1, 1, 4) forbidden. The strut left it empty, enclosed it, and cavity filling made it solid."""
    p, rho = _two_supports()
    p.void = np.zeros(p.shape, bool)
    p.void[1, 1, 4] = True
    clean, rep = clean_density(p, rho)
    assert clean[1, 1, 4] == 0.0
    mesh = reconstruct(p, rho)
    point = np.asarray(p.origin) + np.array([1.5, 1.53, 4.57]) * p.h  # inside the keep-out voxel
    tri = mesh["P"][mesh["I"]] - point
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    u, v, w = np.cross(b, c)[:, 0], np.cross(c, a)[:, 0], np.cross(a, b)[:, 0]
    hits = ((u > 0) & (v > 0) & (w > 0)) | ((u < 0) & (v < 0) & (w < 0))
    x = (u[hits] * a[hits, 0] + v[hits] * b[hits, 0] + w[hits] * c[hits, 0]) / (u[hits] + v[hits] + w[hits])
    assert int((x > 0).sum()) % 2 == 0  # a ray from the keep-out crosses the surface an even number of times: outside


def test_a_design_that_encloses_a_keep_out_is_refused_not_filled():
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.zeros(p.shape)
    rho[:, 1:5, 0:4] = 1.0
    rho[9:12, 2:4, 1:3] = 0.0  # a sealed pocket inside the bar
    p.void = np.zeros(p.shape, bool)
    p.void[10, 2, 1] = True    # ... that the user said must stay empty
    with pytest.raises(DesignError, match="keep-out"):
        clean_density(p, rho)


def test_a_strut_needs_room_for_the_minimum_member():
    """Codex probe: only a one-voxel column joins the stub to the bar, at a 1.5 mm minimum member. No strut that
    thin is added (and none is said to be as thick as the minimum member): the support stays unjoined, and the
    verification then refuses the result."""
    p, rho = _two_supports()
    p.domain = rho.astype(bool)
    p.domain[0, 2, 4:7] = True
    out, rep = clean_density(p, rho)
    assert rep["reconnected"]["count"] == 0 and rep["reconnected"]["no_room"] == 1
    assert (out[:, :, 4:7] <= 0.5).all()


def test_the_voxel_fallback_refuses_a_missing_fixed_support():
    """When the surface can't be tet-meshed, the voxel check must not hold the part by supports it has lost."""
    from forge.topopt.verify import verify_voxels

    s, setup = _beam_two_fixtures()
    pp = problem_from_part(s, setup, {"target": {"mass_fraction": 0.6}, "voxels": 6000})
    p = pp.problem
    rho = p.domain.astype(float)
    y = p.origin[1] + (np.arange(p.shape[1]) + 0.5) * p.h
    assert verify_voxels(pp, rho)["method"] == "voxel"  # the whole part: every fixed face there
    rho[:, y < -6 + 3.0, :] = 0.0  # the y = -6 support face has no material at all
    with pytest.raises(DesignError, match="fixed face"):
        verify_voxels(pp, rho)


# ----------------------------------------------------------------------------- Codex review r22b ([revision omitted]), as tests
def test_the_voxel_fallback_refuses_a_fixed_face_held_across_a_gap():
    """Codex probe: a fixed face at x = 0.51 mm, solid voxels from x = 1 mm on a 1 mm grid. Snapping the face's
    sample points to grid nodes put them all on the solid, and a face with no material on it passed."""
    from types import SimpleNamespace

    from forge.topopt.verify import _fixed_faces_on_voxels

    solid = np.zeros((3, 3, 3), bool)
    solid[1:] = True
    pts = np.array([[0.51, y, z] for y in (0.2, 1.2, 2.2) for z in (0.2, 1.2, 2.2)])
    pp = SimpleNamespace(problem=SimpleNamespace(shape=solid.shape, origin=(0, 0, 0), h=1.0, domain=None),
                         setup={"fixtures": [7]}, face_samples=lambda ids: ({"points": pts}, None))
    with pytest.raises(DesignError, match="fixed face"):
        _fixed_faces_on_voxels(pp, solid)
    _fixed_faces_on_voxels(pp, np.ones((3, 3, 3), bool))  # material on the face: accepted
    # the original part's own voxel model with the same half-voxel offset (a face that is not on a grid
    # plane): the design keeps every voxel the part had there, so the face is as held as the part's was
    pp.problem.domain = solid.copy()
    _fixed_faces_on_voxels(pp, solid)


def _contains(mesh, point):
    """Whether `point` is inside the closed triangle mesh (generalised winding number)."""
    a, b, c = (mesh["P"][mesh["I"]] - point).transpose(1, 0, 2)
    la, lb, lc = (np.linalg.norm(x, axis=1) for x in (a, b, c))
    dot = lambda u, v: np.einsum("ij,ij->i", u, v)  # noqa: E731
    num = dot(a, np.cross(b, c))
    den = la * lb * lc + dot(a, b) * lc + dot(b, c) * la + dot(c, a) * lb
    return abs((2 * np.arctan2(num, den)).sum() / (4 * np.pi)) > 0.5


def test_an_open_keep_out_pocket_stays_open_in_the_delivered_mesh():
    """Codex probe: a one-voxel-wide pocket open to the surface. The voxels left it empty, but blurring the 2×
    upsampled field closed it, and the delivered mesh enclosed all three forbidden voxel centres."""
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    for up in (1, 2):
        rho = np.ones(p.shape)
        p.void = np.zeros(p.shape, bool)
        p.void[10, 3, :3] = True
        rho[p.void] = 0.0
        mesh = reconstruct(p, rho, upsample=up, wall_samples=0)
        assert mesh["checks"]["ok"]
        centres = [np.asarray(p.origin) + np.array([10.5, 3.5, z + 0.5]) * p.h for z in range(3)]
        assert not any(_contains(mesh, q) for q in centres), up
        assert _contains(mesh, np.asarray(p.origin) + np.array([5.5, 3.5, 1.5]) * p.h)  # the rest is solid


def test_the_flange_needs_room_for_the_minimum_member_too():
    """Codex probe: the one-voxel column that the strut refuses (`test_a_strut_needs_room_for_the_minimum_member`)
    was frozen solid as the flange for the second optimisation run."""
    p, rho = _two_supports()
    p.domain = rho.astype(bool)
    p.domain[0, 2, 4:7] = True
    assert mounting_flange(p, rho) is None


def test_the_mirror_plane_is_not_a_support():
    """Codex probes: two bars from their supports, mirrored about y, and a loose stub on the mirror plane. In the
    half model the plane is held along its normal (the symmetry condition), and the stub on it was taken for a
    stranded support, which started the second optimisation run."""
    from forge.topopt.problem import half_problem
    from forge.topopt.reconstruct import _regions, _stranded

    for shape, stub in (((20, 12, 8), (slice(1, 3), slice(5, 7), slice(2, 4))),
                        ((40, 24, 20), (slice(1, 3), slice(11, 13), slice(2, 4)))):
        d = np.ones(shape, bool)
        if shape[0] == 40:
            d[:] = False
            d[:, :4, :] = d[:, -4:, :] = True
            d[1:3, 4:20, 2:4] = True
        p = cantilever(*shape, domain=d, volfrac=0.85 if shape[0] == 20 else 0.6)
        held = p.fixed.reshape(*(n + 1 for n in shape), 3)
        held[:] = False
        held[0, :3, :4] = held[0, -3:, :4] = True
        rho = np.zeros(shape)
        rho[:, :3, :4] = rho[:, -3:, :4] = 1.0
        rho[stub] = 1.0
        half = half_problem(p, 1)
        hd = rho[:, :shape[1] // 2, :]
        assert _stranded(p, rho)[1] == [] and _stranded(half, hd)[1] == []
        assert mounting_flange(half, hd) is None
        assert sum(k == "support" for k, _ in _regions(half)) == 1  # the support the user picked is still one


def test_the_face_checks_use_the_cells_of_the_surface_that_was_meshed(monkeypatch):
    """When the delivered surface can't be tet-meshed and a coarse reconstruction is analysed instead, the face
    checks' bevel allowance is that surface's cell size, not the delivered mesh's (Codex review r22b)."""
    from forge.topopt import verify as V

    s, setup = _beam_two_fixtures()
    pp = problem_from_part(s, setup, {"target": {"mass_fraction": 0.6}, "voxels": 4000})
    p = pp.problem
    rho = p.domain.astype(float)
    m = reconstruct(p, rho, pp.holes, pp.boundary())
    real = V.tet_mesh

    def no_remesh(P, I, size, remesh=True, **kw):
        if remesh:
            raise RuntimeError("forced: the delivered surface could not be re-meshed")
        return real(P, I, size, remesh=False, **kw)

    monkeypatch.setattr(V, "tet_mesh", no_remesh)
    v = V.verify(pp, m, quality="coarse",
                 coarse_mesh=lambda k: reconstruct(p, rho, pp.holes, pp.boundary(1), upsample=1, coarsen=k, wall_samples=50))
    assert v["mesh"]["boundary"].startswith("marching-cubes surface")
    assert v["mapping"]["cell_mm"] == pytest.approx(p.h) and m["checks"]["cell_mm"] == pytest.approx(p.h / 2)


def test_the_voxel_fallback_is_labelled_a_plausibility_check_of_the_voxels():
    from forge.topopt.verify import verify_voxels

    s, setup = _beam_two_fixtures()
    pp = problem_from_part(s, setup, {"target": {"mass_fraction": 0.6}, "voxels": 4000})
    vv = verify_voxels(pp, pp.problem.domain.astype(float))
    assert "plausibility check" in vv["label"] and "weaker evidence" in vv["label"]
    assert "not the smoothed mesh that is delivered" in vv["notes"][0]


# ----------------------------------------------------------------------------- Codex review r22d ([revision omitted]), as tests
def _pocket():
    p = cantilever(20, 6, 8, h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.ones(p.shape)
    p.void = np.zeros(p.shape, bool)
    p.void[10, 3, :3] = True
    rho[p.void] = 0.0
    box = {"kind": "box", "min": p.origin, "max": np.asarray(p.origin) + np.asarray(p.shape) * p.h}
    import itertools

    d = 0.02  # points just inside the keep-out's faces, edges and corners, and its centre line
    pts = [np.asarray(p.origin) + np.array(q) for q in itertools.product((10 + d, 10.5, 11 - d), (3 + d, 3.5, 4 - d),
                                                                         (d, 1.5, 3 - d))]
    return p, rho, box, pts


def test_no_point_inside_a_keep_out_is_in_any_mesh_delivered_or_analysed():
    """Codex probes: at 2× the pocket's centres were empty but points 0.05 mm inside two of its walls were in the
    part (marching cubes cuts the corner), and on 2 mm cells (the verification's coarse surface) the cell centres
    missed the one-voxel column, so it was solid. Both meshes passed their checks."""
    p, rho, box, pts = _pocket()
    for up, coarsen, boundary in ((1, 1, None), (2, 1, None), (1, 2, None), (2, 1, box), (1, 2, box)):
        m = reconstruct(p, rho, boundary=boundary, upsample=up, coarsen=coarsen, wall_samples=0)
        assert not any(_contains(m, q) for q in pts), (up, coarsen, (boundary or {}).get("kind"))
        assert m["checks"]["keep_out_intrusions"] == 0, (up, coarsen)


def test_a_mesh_that_reaches_into_a_keep_out_fails_its_checks(monkeypatch):
    """The exact check on the finished mesh, with the margin that keeps marching cubes' corners out switched off."""
    from forge.topopt import reconstruct as R

    p, rho, _, _ = _pocket()
    monkeypatch.setattr(R, "KEEP_OUT_MARGIN", 0.0)
    m = R.reconstruct(p, rho, upsample=2, wall_samples=0)
    assert _contains(m, np.asarray(p.origin) + np.array([10.05, 3.05, 1.5]))  # the corner is cut into
    assert m["checks"]["keep_out_intrusions"] > 0 and not m["checks"]["ok"]


def test_a_box_domains_bolt_bores_are_not_mesh_keep_outs_but_the_users_are():
    """The keep-out rule for the mesh (`reconstruct`) is for the keep-outs the user drew. A bounding-box domain
    also puts its bolt bores in `void`, as the voxels whose centres are inside the cylinder; those voxels reach
    past the bore, which `reconstruct` already cuts exactly. Keeping them empty in the mesh cut the bore wall
    (a fixed face) back: the overhang pipeline test's upper bolt hole was found at 19.6 of its 54 mm²."""
    from forge.topopt.reconstruct import _mesh_keep_out

    s = default_spec("bracket")
    g = fea.suggest(s)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 49.0, "direction": g["direction"]}]}
    p = problem_from_part(s, setup, {"target": {"mass_fraction": 0.7}, "domain": "bbox", "voxels": 12000}).problem
    assert p.void.any() and not p.keep_out.any() and _mesh_keep_out(p) is None
    lo = np.asarray(p.origin) + 0.4 * np.asarray(p.shape) * p.h
    box = {"type": "box", "min": lo.tolist(), "max": (lo + 3 * p.h).tolist()}
    q = problem_from_part(s, setup, {"target": {"mass_fraction": 0.7}, "domain": "bbox", "voxels": 12000,
                                     "keep_outs": [box]}).problem
    assert q.keep_out.any() and (q.keep_out <= q.void).all() and (_mesh_keep_out(q) == q.keep_out).all()


# ----------------------------------------------------------------------------- Codex review r22f ([revision omitted]), as tests
def _bore_box():
    """A 16 × 16 × 8 box on 1 mm voxels with a concentric Ø4.2 through bore along z (box domain, no user keep-out)."""
    p = cantilever(16, 16, 8, h=1.0, volfrac=0.85, rmin=1.5)
    org = np.asarray(p.origin)
    bore = {"origin": (org + [8, 8, 0]).tolist(), "axis": [0, 0, 1], "radius": 2.1, "extent": [0, 8], "id": 0}
    c = np.indices(p.shape).transpose(1, 2, 3, 0) + 0.5
    p.void = np.linalg.norm(c[..., :2] - [8, 8], axis=-1) < 2.1
    p.keep_out = np.zeros(p.shape, bool)
    box = {"kind": "box", "min": org, "max": org + np.asarray(p.shape)}
    return p, bore, box


def test_no_facet_of_a_kept_bore_is_inside_its_cylinder():
    """Codex probe: the wall vertices were on the cylinder, but the flat facets between them cut inside it by the
    chord's sag, so points at r = 2.09 and 2.099 of the 2.1 mm bore were in the part, and the mesh passed."""
    p, bore, box = _bore_box()
    m = reconstruct(p, (~p.void).astype(float), [bore], box, wall_samples=0)
    m["P"] = m["P"].astype(np.float32).astype(np.float64)  # as delivered
    o = np.asarray(bore["origin"])
    inside = [(a, d) for a in np.linspace(0, 2 * np.pi, 13)[:-1] for d in (2.07, 2.09, 2.099)
              if _contains(m, o + [d * np.cos(a), d * np.sin(a), 4.25])]
    assert inside == []
    from forge.topopt.reconstruct import BORE_TOL_MM

    c = m["checks"]
    assert c["ok"] and m["report"]["holes"]["kept"] == 1 and c["bore_intrusion_mm"] <= BORE_TOL_MM
    assert 0 < c["bore_oversize_mm"] < 0.25 * c["cell_mm"]  # the bore is the facets' sag larger, no more


def test_a_facet_inside_a_bore_fails_the_mesh(monkeypatch):
    """The exact check on the finished mesh, with the wall left on the bore's own radius (facets inside by their sag)."""
    from forge.topopt import reconstruct as R

    real, calls = R._axis_clearance, []

    def no_oversize(P, I, b):
        calls.append(1)
        return np.full(len(I), np.inf) if len(calls) == 1 else real(P, I, b)  # the first call sizes the wall

    monkeypatch.setattr(R, "_axis_clearance", no_oversize)
    p, bore, box = _bore_box()
    m = R.reconstruct(p, (~p.void).astype(float), [bore], box, wall_samples=0)
    assert m["checks"]["bore_oversize_mm"] == 0 and m["checks"]["bore_intrusion_mm"] > R.BORE_TOL_MM
    assert not m["checks"]["ok"]


# ----------------------------------------------------------------------------- Codex review r22i ([revision omitted]), as tests
def test_the_bore_check_measures_the_part_of_a_facet_within_the_bore():
    """Codex probe: a facet across the whole bore with every vertex beyond its ends was skipped (clearance inf), and
    a facet's closest point past an end of the bore was counted. Each facet is clipped to the bore's length first."""
    from forge.topopt.reconstruct import _axis_clearance

    b = {"origin": [8.0, 8.0, 0.0], "axis": [0, 0, 1], "radius": 2.1, "extent": [0.0, 8.0]}
    P = np.array([[8, 8, -1], [8, 8, 9], [9, 8, 9],        # through the axis, from below the bore to above it
                  [8, 5, 2], [8, 5, 6], [8, 4, 4],         # within the bore's length, 3 mm from the axis
                  [8, 8, 9], [8, 8, 10], [9, 8, 10],       # on the axis, but past the bore's end
                  [8, 8, -1], [8, 12, -1], [8, 12, 5]], float)  # on the axis only below the bore's start
    I = np.arange(12).reshape(4, 3)
    got = _axis_clearance(P, I, b)
    assert got[0] == 0.0 and got[1] == pytest.approx(3.0) and got[2] == np.inf
    # the last one enters the bore at z = 0, (2/3) mm from the axis (y = 8 + 4/6), and moves away from it after;
    # "within" is strictly inside the length, less 1e-6 of it (8 nm here) at each end, so it is measured 5 nm further on
    assert got[3] == pytest.approx(2 / 3, abs=1e-5) and got[3] >= 2 / 3


# ----------------------------------------------------------------------------- Codex review r22k ([revision omitted]), as a test
def test_the_bore_note_says_only_the_full_bores_were_checked():
    """With a partial round face and a full bore, the note said "Every bore was then checked", but a partial one is not
    checked against an exact cylinder. It says full bores, and the partial face's own note says what limits it."""
    from forge.topopt.pipeline import bore_notes

    checks = {"bore_oversize_mm": 0.029, "bore_intrusion_mm": 0.0, "bore_intrusion_unsnapped_mm": 0.0, "cell_mm": 0.5}
    notes = bore_notes(checks, {"partial_holes": [7]}, "bbox")
    assert len(notes) == 2
    assert "1 of the part's round faces" not in notes[0] and "face is less than a full circle" in notes[0]
    assert "voxels" in notes[0] and "not checked against one" in notes[0]
    assert "Every full bore was then checked" in notes[1] and "Every bore" not in notes[1]
    assert "29 µm" in notes[1] and "0.0 µm inside (limit 2 µm)" in notes[1]
    # with vertices put back, their own limit and depth are stated
    put_back = bore_notes({**checks, "bore_intrusion_unsnapped_mm": 0.04, "unsnapped_hole_vertices": 41}, {}, "part")
    assert len(put_back) == 1 and "41 bore-wall vertices" in put_back[0] and "40 µm inside" in put_back[0]
    assert "half a cell, 0.25 mm" in put_back[0]
    assert bore_notes({"bore_oversize_mm": 0.0}, {}) == []
