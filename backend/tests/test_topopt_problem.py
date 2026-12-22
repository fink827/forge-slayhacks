"""A FORGE part becomes a topology-optimisation problem (forge/topopt/problem.py): voxelisation
against the exact B-rep, supports and loads on grid nodes, keep shells and keep-outs."""
import numpy as np
import pytest

from forge.engine import DesignError, build_components
from forge.fea import suggest
from forge.spec import default_spec
from forge.topopt.problem import BOLT_CLEARANCE, problem_from_part, sample_faces, voxelise


def bracket(material="pla"):
    s = default_spec("bracket")
    s["material"] = material
    return s


def setup_for(spec, force=49.0):
    g = suggest(spec)
    return {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": force, "direction": g["direction"]}]}


@pytest.fixture(scope="module")
def bracket_default():
    s = bracket()
    return s, problem_from_part(s, setup_for(s), {"target": {"mass_fraction": 0.6}})


def centres(pp):
    p = pp.problem
    g = np.stack(np.meshgrid(*[np.arange(n) for n in p.shape], indexing="ij"), axis=-1)
    return (g + 0.5) * p.h + np.array(p.origin)


def test_default_bracket_voxel_volume_matches_the_brep(bracket_default):
    s, pp = bracket_default
    _, (c, *_) = build_components(s)
    assert pp.part_volume_mm3 == pytest.approx(c.shape.Volume())
    assert abs(pp.voxel_volume_mm3 / pp.part_volume_mm3 - 1) < 0.03  # measured: +0.05 %
    assert 24_000 <= pp.problem.domain.sum() <= 39_000  # the "fast" budget of 30k, ±the size nudge
    assert (pp.problem.domain == pp.inside).all()  # default domain: the part itself
    sm = pp.summary()
    assert sm["domain"] == "part" and sm["voxels"] == pp.problem.domain.sum()


def test_voxelisation_agrees_with_the_kernel_classifier(bracket_default):
    """Voxel centres are classified by ray parity on the tessellation; compare a random sample
    with OpenCascade's exact solid classifier."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    s, pp = bracket_default
    _, (c, *_) = build_components(s)
    C = centres(pp).reshape(-1, 3)
    ins = pp.inside.ravel()
    rng = np.random.default_rng(1)
    pick = np.concatenate([rng.choice(np.flatnonzero(ins), 150, replace=False),
                           rng.choice(np.flatnonzero(~ins), 150, replace=False)])
    wrong = 0
    for i in pick:
        state = BRepClass3d_SolidClassifier(c.shape.wrapped, gp_Pnt(*C[i]), 1e-6).State()
        wrong += (state == TopAbs_IN) != bool(ins[i])
    assert wrong <= 1  # only a centre within the tessellation's chordal error of the surface may differ


def test_voxelise_a_sphere_volume():
    # an icosphere-free check: a UV sphere mesh, radius 10
    nu, nv = 48, 24
    th, ph = np.meshgrid(np.linspace(0, 2 * np.pi, nu, endpoint=False), np.linspace(0, np.pi, nv + 1), indexing="ij")
    P = 10 * np.stack([np.sin(ph) * np.cos(th), np.sin(ph) * np.sin(th), np.cos(ph)], axis=-1).reshape(-1, 3)
    idx = lambda i, j: (i % nu) * (nv + 1) + j  # noqa: E731
    I = np.array([t for i in range(nu) for j in range(nv)
                  for t in ((idx(i, j), idx(i, j + 1), idx(i + 1, j + 1)), (idx(i, j), idx(i + 1, j + 1), idx(i + 1, j)))])
    h = 0.5
    ins = voxelise(P, I, np.full(3, -10.0), h, (40, 40, 40))
    from forge.engine import mesh_signed_volume
    assert ins.sum() * h ** 3 == pytest.approx(abs(mesh_signed_volume(P, I)), rel=0.01)


def test_supports_and_loads_map_to_nodes(bracket_default):
    s, pp = bracket_default
    p = pp.problem
    fixed = p.fixed.all(axis=1)
    assert fixed.sum() > 50 and (p.fixed.any(axis=1) == fixed).all()  # whole nodes are held
    X = p.nodes_xyz()
    # the bracket is bolted through its two upright holes (axis along x, at x ≤ thickness)
    assert X[fixed, 0].max() <= 4.0 + p.h
    assert len(p.loads) == 1
    lc = p.loads[0]
    assert len(lc.nodes) > 100
    assert lc.forces.sum(axis=0) == pytest.approx([0, 0, -49.0], abs=1e-9)  # the whole load, nothing lost
    assert (lc.forces[:, 2] <= 0).all()
    assert not fixed[lc.nodes].any()
    # loaded nodes sit on the shelf's top face (z = thickness)
    assert np.abs(X[lc.nodes, 2] - 4.0).max() <= p.h
    # the face samples kept for verification carry the faces' true areas
    _, (c, *_) = build_components(s)
    shelf = sum(c.shape.Faces()[i].Area() for i in pp.setup["loads"][0]["faces"])
    assert pp.samples["loads"][0][0]["areas"].sum() == pytest.approx(shelf, rel=1e-3)  # 959 mm²
    assert len(pp.samples["fixtures"]["points"]) == len(pp.samples["fixtures"]["normals"]) > 100


def test_normal_pressure_load_pushes_into_the_face():
    s = bracket()
    st = setup_for(s)
    st["loads"][0]["direction"] = "normal"
    pp = problem_from_part(s, st, {"voxels": 6000})
    assert pp.problem.loads[0].forces.sum(axis=0) == pytest.approx([0, 0, -49.0], abs=1e-6)


def test_holes_are_ringed_by_keep_regions_and_empty(bracket_default):
    s, pp = bracket_default
    p = pp.problem
    assert len(pp.holes) == 4  # 2 base + 2 upright bores; the concave bend fillet is not a hole
    C = centres(pp)
    for hole in pp.holes:
        o, ax, r = np.array(hole["origin"]), np.array(hole["axis"]), hole["radius"]
        d = C - o
        sdist = d @ ax
        radial = np.linalg.norm(d - sdist[..., None] * ax, axis=-1)
        ring = p.domain & (radial > r) & (radial < r + 1.5)
        assert ring.sum() > 20 and p.solid[ring].all()  # material kept all around the bore
        assert not p.domain[radial < r - p.h].any()  # the bore is not part of the domain
    assert pp.keep_fraction == pytest.approx(p.solid.sum() / p.domain.sum())
    assert not (p.solid & ~pp.inside).any()


def test_bounding_box_domain_keeps_bolt_columns_clear():
    s = bracket()
    pp = problem_from_part(s, setup_for(s), {"target": {"mass_fraction": 0.6}, "domain": "bbox", "voxels": 12_000})
    p = pp.problem
    assert p.domain.all() and p.meta["domain"] == "bbox"
    C = centres(pp)
    for hole in pp.holes:
        o, ax, r = np.array(hole["origin"]), np.array(hole["axis"]), hole["radius"]
        d = C - o
        radial = np.linalg.norm(d - (d @ ax)[..., None] * ax, axis=-1)
        assert p.void[radial < r - 0.87 * p.h].all()  # the bore, along the whole axis
        clear = (radial < BOLT_CLEARANCE * r - 0.87 * p.h) & ~pp.inside
        assert p.void[clear].all()  # room for the bolt head outside the original material
    assert not (p.void & p.solid).any()
    # target mass is in grams of the original part, whatever the domain
    assert p.volfrac * p.domain.sum() * p.h ** 3 * pp.material["density"] / 1000 == pytest.approx(pp.target_mass_g)
    assert pp.target_mass_g == pytest.approx(0.6 * pp.original_mass_g)


def test_user_keep_outs_and_mass_target_in_grams():
    s = bracket()
    box = {"type": "box", "min": [20, 0, 0], "max": [30, 30, 4]}
    cyl = {"type": "cylinder", "p0": [2, 15, 25], "p1": [2, 15, 40], "radius": 3}
    pp = problem_from_part(s, setup_for(s), {"target": {"mass_g": 7.5}, "voxels": 8000, "keep_outs": [box, cyl]})
    p = pp.problem
    C = centres(pp)
    in_box = ((C >= [20, 0, 0]) & (C <= [30, 30, 4])).all(axis=-1) & p.domain
    assert in_box.sum() > 100 and p.void[in_box].all() and not p.solid[in_box].any()
    assert pp.target_mass_g == 7.5
    assert p.volfrac * p.domain.sum() * p.h ** 3 * 1.24 / 1000 == pytest.approx(7.5)


def test_min_member_sets_the_filter_radius():
    s = bracket()
    pp = problem_from_part(s, setup_for(s), {"voxels": 6000, "min_member_mm": 0.1})
    assert pp.filter_radius_mm == pytest.approx(1.5 * pp.h)  # ≥ 0.8 mm (two nozzle lines) and ≥ 1.5 voxels
    assert any("1.5 voxels" in n for n in pp.notes)
    pp = problem_from_part(s, setup_for(s), {"voxels": 6000, "min_member_mm": 3.0})
    assert pp.filter_radius_mm == 3.0 and pp.problem.rmin == 3.0


@pytest.mark.parametrize("change,options,needle", [
    (lambda st: st.update(fixtures=[]), {}, "fixed face"),
    (lambda st: st.update(loads=[]), {}, "Add a load"),
    (lambda st: st.update(fixtures=st["fixtures"] + st["loads"][0]["faces"]), {}, "both fixed and loaded"),
    (lambda st: st.update(fixtures=[999]), {}, "doesn't exist"),
    (lambda st: st.update(gravity={"g": 1.0}), {}, "Self-weight"),
    (lambda st: None, {"target": {"mass_fraction": 0.99}}, "between 5 % and 95 %"),
    (lambda st: None, {"target": {"mass_g": 1.0}}, "below what must stay"),
    (lambda st: None, {"domain": "sphere"}, "'part' or 'bbox'"),
    (lambda st: None, {"keep_outs": [{"type": "cone"}]}, "boxes or cylinders"),
])
def test_ill_posed_requests_are_refused_with_a_reason(change, options, needle):
    s = bracket()
    st = setup_for(s)
    change(st)
    with pytest.raises(DesignError) as e:
        problem_from_part(s, st, {"voxels": 5000, **options})
    assert needle in str(e.value)


def test_threaded_parts_are_refused():
    with pytest.raises(DesignError, match="threads"):
        problem_from_part(default_spec("threaded_fastener"), {"fixtures": [0], "loads": [{"faces": [1], "force_n": 5}]})


def test_surface_samples_cover_the_face_area():
    P = np.array([[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]], float)
    I = np.array([[0, 1, 2], [0, 2, 3]])
    pts, areas, nrm = sample_faces(P, I, {7: (0, 2)}, [7], 0.25)
    assert areas.sum() == pytest.approx(12.0) and 180 <= len(pts) <= 230  # about one point per 0.25 mm cell
    assert (nrm == [0, 0, 1]).all() and pts[:, 2].max() == 0
    assert pts.mean(axis=0) == pytest.approx([2, 1.5, 0], abs=0.05)
    assert (pts[:, 0] > 0).all() and (pts[:, 0] < 4).all() and (pts[:, 1] > 0).all() and (pts[:, 1] < 3).all()
    # A long, thin fan triangle (the mesher makes thousands around holes) gets a strip of points
    # that reaches its tip. A lattice that stopped half-way left a 9 mm corner of the bracket's
    # back face unsampled, and the reconstruction leaked through it.
    from scipy.spatial import cKDTree
    sliver = np.array([[0, 0, 0], [0.13, 0, 0], [0, 18, 0]], float)
    sp, sa, _ = sample_faces(sliver, np.array([[0, 1, 2]]), {0: (0, 1)}, [0], 0.25)
    assert sa.sum() == pytest.approx(0.5 * 0.13 * 18) and 70 <= len(sp) <= 80
    rng = np.random.default_rng(0)
    a, b = rng.uniform(size=(2, 4000))
    flip = a + b > 1
    a[flip], b[flip] = 1 - a[flip], 1 - b[flip]
    inside = sliver[0] + a[:, None] * (sliver[1] - sliver[0]) + b[:, None] * (sliver[2] - sliver[0])
    assert cKDTree(sp).query(inside)[0].max() < 0.25  # no point of the triangle is far from a sample
    # whatever order the mesher lists the corners in (one order left the tip half of the strip
    # empty: 9 mm from the nearest sample, so the generated design's limit missed that triangle)
    for order in ([0, 1, 2], [1, 2, 0], [2, 0, 1], [0, 2, 1], [2, 1, 0], [1, 0, 2]):
        sp, sa, _ = sample_faces(sliver[order], np.array([[0, 1, 2]]), {0: (0, 1)}, [0], 0.25)
        assert sa.sum() == pytest.approx(0.5 * 0.13 * 18) and 70 <= len(sp) <= 80, (order, len(sp))
        assert cKDTree(sp).query(inside)[0].max() < 0.25, order


def test_only_open_ended_bores_count_as_holes():
    """A blind recess has a concave cylindrical wall too, but it is not a bolt hole: treating it as
    one cut the hub out of the default wheel and put a 55 mm clearance column through it."""
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=40, height=12)
    s["features"] = [{"op": "hole", "diameter": 6, "x": -18, "y": 0},  # through
                     {"op": "hole", "diameter": 20, "x": 12, "y": 0, "depth": 5},  # a blind recess
                     {"op": "hole", "diameter": 6, "x": 12, "y": 0}]  # a through bore in the recess's floor
    s["material"] = "pla"
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 30) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 30) < 1e-6]
    setup = {"fixtures": fix, "loads": [{"faces": tip, "force_n": 20, "direction": [0, 0, -1]}]}
    pp = problem_from_part(s, setup, {"voxels": 8000, "domain": "bbox", "target": {"mass_fraction": 0.7}})
    assert sorted(round(h["radius"], 3) for h in pp.holes) == [3.0, 3.0]  # the Ø20 recess is not among them
    # so no bolt-clearance column (2 × 10 mm) is carved around the recess
    p = pp.problem
    g = np.stack(np.meshgrid(*[np.arange(n) for n in p.shape], indexing="ij"), axis=-1)
    C = (g + 0.5) * p.h + np.array(p.origin)
    ring = (np.hypot(C[..., 0] - 12, C[..., 1]) > 12) & (np.hypot(C[..., 0] - 12, C[..., 1]) < 18) & (C[..., 2] < 6)
    assert ring.sum() > 50 and not p.void[ring].any()
    # the default wheel: a D-bore through a dished hub
    w = default_spec("wheel")
    from forge.fea import suggest
    g2 = suggest(w)
    wp = problem_from_part(w, {"fixtures": g2["fixtures"], "loads": [{"faces": g2["load_faces"], "force_n": 50, "direction": g2["direction"]}]},
                           {"voxels": 6000})
    assert [round(h["radius"], 2) for h in wp.holes] == [2.05] and not wp.holes[0]["full"]


def test_refusals_say_what_target_would_work():
    s = default_spec("mounting_plate")
    from forge.fea import suggest
    g = suggest(s)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 50, "direction": g["direction"]}]}
    with pytest.raises(DesignError) as e:
        problem_from_part(s, setup, {"resolution": "draft", "target": {"mass_fraction": 0.6}})
    msg = str(e.value)
    assert "below what must stay" in msg and "Raise the target above" in msg and "finer resolution" in msg
    pct = int(msg.split("Raise the target above ")[1].split(" %")[0])
    assert 60 < pct < 95
    pp = problem_from_part(s, setup, {"resolution": "draft", "target": {"mass_fraction": min(0.95, (pct + 2) / 100)}})
    assert pp.problem.volfrac > 0  # the suggested target is accepted


def test_a_target_no_slider_position_can_reach_is_not_suggested():
    """Judge-pass log #43: a hinge in the Box domain was told to "raise the target above 104 %"
    (the slider stopped at 90 %; the API at 95 %). The shells alone weigh more than the part, at
    every resolution (measured: draft 104 %, fast and normal 103 %), so no target is suggested."""
    from forge.fea import suggest
    from forge.topopt.problem import MAX_TARGET_PCT
    s = default_spec("hinge")
    g = suggest(s)
    setup = {"component": g.get("component"), "fixtures": g["fixtures"],
             "loads": [{"faces": g["load_faces"], "force_n": 50, "direction": g["direction"]}]}
    with pytest.raises(DesignError) as e:
        problem_from_part(s, setup, {"resolution": "draft", "domain": "bbox", "target": {"mass_fraction": MAX_TARGET_PCT / 100}})
    msg = str(e.value)
    assert msg.startswith("No mass target can work") and "Raise the target" not in msg
    assert f"and the highest is {MAX_TARGET_PCT} %" in msg and "smaller supports" in msg
    pct = int(msg.split("would have to be above ")[1].split(" %")[0])
    assert pct > MAX_TARGET_PCT
