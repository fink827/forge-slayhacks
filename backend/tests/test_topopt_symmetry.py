"""Mirror-symmetry planes: only half of a symmetric part is optimised (forge/topopt/problem.py,
pipeline.py). The half model must be the same physics as the full one."""
import numpy as np
import pytest

from forge.engine import DesignError, build_components
from forge.spec import default_spec
from forge.topopt import analyse, pipeline
from forge.topopt.problem import problem_from_part


def beam():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=12, height=24)
    s["features"] = []
    s["material"] = "pla"
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 30) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 30) < 1e-6]
    return s, {"fixtures": fix, "loads": [{"faces": tip, "force_n": 30, "direction": [0, 0, -1]}]}


def test_half_problem_is_the_same_physics_as_the_full_one():
    s, setup = beam()
    pp = problem_from_part(s, setup, {"voxels": 5000, "symmetry": "y"})
    full, half = pp.problem, pp.half
    assert pp.symmetry == "y" and full.shape[1] % 2 == 0 and half.shape == (full.shape[0], full.shape[1] // 2, full.shape[2])
    # the grid is centred on the part, so the mirror plane (y = 0) is a plane of nodes
    assert full.origin[1] + full.shape[1] * full.h / 2 == pytest.approx(0.0, abs=1e-9)
    X = half.nodes_xyz()
    plane = np.abs(X[:, 1]) < 1e-9
    assert plane.sum() > 100 and half.fixed[plane, 1].all()  # no displacement through the plane
    assert not half.fixed[~plane & (X[:, 0] > -29), 1].any()
    # the half carries exactly half of the load
    assert half.loads[0].forces.sum(axis=0) == pytest.approx([0, 0, -15.0], abs=1e-9)
    assert pp.summary()["solved_voxels"] == full.domain.sum() // 2
    # solid beam: the half model's compliance is half the full model's, and it deflects the same
    a, b = analyse(full), analyse(half)
    assert 2 * b["compliances"][0] == pytest.approx(a["compliances"][0], rel=2e-3)
    assert np.abs(b["displacement"][0][:, 2]).max() == pytest.approx(np.abs(a["displacement"][0][:, 2]).max(), rel=2e-3)


def test_asymmetric_requests_are_refused_with_the_reason():
    s, setup = beam()
    with pytest.raises(DesignError, match="fixed faces are not symmetric"):
        problem_from_part(s, setup, {"voxels": 4000, "symmetry": "x"})  # clamped at one end only
    side = {**setup, "loads": [{**setup["loads"][0], "direction": [0, 1, 0]}]}
    with pytest.raises(DesignError, match="load is not symmetric"):
        problem_from_part(s, side, {"voxels": 4000, "symmetry": "y"})  # a sideways load crosses the plane
    with pytest.raises(DesignError, match="x, y or z"):
        problem_from_part(s, setup, {"voxels": 4000, "symmetry": "diagonal"})
    with pytest.raises(DesignError, match="print direction"):
        problem_from_part(s, setup, {"voxels": 4000, "symmetry": "y", "overhang": "+y"})
    pp = problem_from_part(s, setup, {"voxels": 4000})
    assert pp.half is None and pp.symmetry is None


@pytest.mark.usefixtures("shared_original_fea")
def test_symmetric_run_matches_the_full_run_and_is_exactly_mirrored():
    s, setup = beam()
    opts = {"target": {"mass_fraction": 0.5}, "voxels": 6000, "max_iter": 50, "verify_quality": "coarse"}
    events = []
    sym = pipeline.run(s, setup, {**opts, "symmetry": "y"}, events.append)
    full = pipeline.run(s, setup, opts)
    assert sym["problem"]["symmetry"] == "y" and sym["problem"]["solved_voxels"] * 2 == sym["problem"]["voxels"]
    assert sym["mass"]["generated_g"] == pytest.approx(full["mass"]["generated_g"], rel=0.02)
    vs, vf = sym["verification"]["results"], full["verification"]["results"]
    assert vs["max_displacement_mm"] == pytest.approx(vf["max_displacement_mm"], rel=0.10)  # measured: within 1 %
    assert sym["optimisation"]["compliance"] == pytest.approx(full["optimisation"]["compliance"], rel=0.05)
    # the generated mesh is mirror-symmetric: its bounding box is centred on the plane
    assert sym["bbox"]["min"][1] == pytest.approx(-sym["bbox"]["max"][1], abs=1e-6)
    assert sym["checks"]["ok"] and vs["equilibrium_error"] < 1e-8
    # the live previews show both halves
    shapes = [e for e in events if e["type"] == "shape"]
    import base64
    P = np.frombuffer(base64.b64decode(shapes[-1]["positions"]), np.float32).reshape(-1, 3)
    assert P[:, 1].min() == pytest.approx(-P[:, 1].max(), abs=1e-3) and P[:, 1].max() > 4
