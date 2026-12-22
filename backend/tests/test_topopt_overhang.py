"""The overhang (additive-manufacturing) filter: forge/topopt/amfilter.py."""
import numpy as np
import pytest

from forge.topopt import amfilter


def test_supported_material_passes_and_floating_material_is_removed():
    x = np.zeros((7, 7, 8))
    x[3, 3, :] = 1.0  # a column standing on the build plate
    x[1, 1, 5] = 1.0  # a voxel floating in mid-air
    for k in range(4):  # a 45° arm growing out of the column: each voxel rests on a neighbour below
        x[3 + k, 3, 3 + k] = 1.0
    x[3, 6, 4] = 1.0  # a horizontal jump of three voxels: no supporter
    xi, _ = amfilter.forward(x)
    assert xi[3, 3, :].min() > 0.97  # the column prints as designed
    assert [round(float(xi[3 + k, 3, 3 + k]), 2) for k in range(4)] == pytest.approx([1.0] * 4, abs=0.05)
    assert xi[1, 1, 5] < 0.02 and xi[3, 6, 4] < 0.02  # nothing to print them on
    assert (xi <= x + 0.02).all() and xi.min() >= -1e-9  # the filter only ever removes material
    solid = x > 0.5
    bad = amfilter.unsupported(solid)
    assert bad[1, 1, 5] and bad[3, 6, 4] and bad.sum() == 2
    assert not amfilter.unsupported(xi > 0.5).any()  # what survives is printable


@pytest.mark.parametrize("direction", ["+z", "-z", "+x", "-y"])
def test_filter_gradient_matches_finite_differences(direction):
    rng = np.random.default_rng(4)
    shape = (5, 4, 6)
    x = rng.uniform(0.05, 0.95, shape)
    fixed = rng.uniform(size=shape) > 0.85
    x[fixed] = np.where(rng.uniform(size=fixed.sum()) > 0.5, 1.0, 0.0)
    w = rng.normal(size=shape)  # f(x) = Σ w·ξ(x)

    def f(v):
        xi, _ = amfilter.forward(amfilter.oriented(v, direction), amfilter.oriented(fixed, direction))
        return float((amfilter.oriented(w, direction) * xi).sum())

    xi, cache = amfilter.forward(amfilter.oriented(x, direction), amfilter.oriented(fixed, direction))
    g = amfilter.oriented(amfilter.adjoint(amfilter.oriented(w, direction), cache), direction, inverse=True)
    free = np.argwhere(~fixed)
    for i, j, k in free[rng.choice(len(free), 12, replace=False)]:
        d = 1e-6
        xp, xm = x.copy(), x.copy()
        xp[i, j, k] += d
        xm[i, j, k] -= d
        fd = (f(xp) - f(xm)) / (2 * d)
        assert g[i, j, k] == pytest.approx(fd, rel=1e-5, abs=1e-8)


def test_fixed_voxels_keep_their_value_and_hold_up_what_is_above():
    x = np.zeros((5, 5, 6))
    fixed = np.zeros(x.shape, bool)
    fixed[2, 2, 3] = True  # a kept (solid) voxel in mid-air, e.g. the ring around a bolt hole
    x[2, 2, 3] = 1.0
    x[2, 2, 4] = 1.0  # designed material sitting on it
    x[0, 0, 4] = 1.0  # and some with nothing below
    xi, _ = amfilter.forward(x, fixed)
    assert xi[2, 2, 3] == 1.0 and xi[2, 2, 4] > 0.97 and xi[0, 0, 4] < 0.02
    assert amfilter.unsupported(xi > 0.5, exempt=fixed).sum() == 0


def test_orientation_round_trip():
    a = np.arange(2 * 3 * 4).reshape(2, 3, 4)
    for d in amfilter.DIRECTIONS:
        assert (amfilter.oriented(amfilter.oriented(a, d), d, inverse=True) == a).all()
    # building along −z: the top layer is the build plate
    x = np.zeros((3, 3, 5))
    x[1, 1, 4] = x[1, 1, 3] = 1.0
    x[1, 1, 0] = 1.0
    xi = amfilter.oriented(amfilter.forward(amfilter.oriented(x, "-z"))[0], "-z", inverse=True)
    assert xi[1, 1, 4] > 0.97 and xi[1, 1, 3] > 0.97 and xi[1, 1, 0] < 0.02


# ----------------------------------------------------------------------------- in the optimiser
def _problem(**kw):
    from forge.topopt.benchmarks import cantilever

    return cantilever(10, 4, 6, h=1.5, E=70.0, nu=0.3, force=3.0, rmin=2.6, linear_solver="direct", **kw)


@pytest.mark.parametrize("direction", ["+z", "-x"])
def test_sensitivities_through_the_overhang_filter_match_finite_differences(direction):
    from forge.topopt import Simp

    rng = np.random.default_rng(7)
    shape = (10, 4, 6)
    solid = np.zeros(shape, bool)
    solid[:2] = True
    void = np.zeros(shape, bool)
    void[5, :, 4] = True
    s = Simp(_problem(overhang=direction, solid=solid, void=void))
    x = rng.uniform(0.2, 0.9, s.n)
    x[s.solid], x[s.void] = 1.0, 0.0
    beta = 2.0
    c0, dc, dv, rho = s.compliance(x, beta)
    assert c0 > 0
    for e in rng.choice(np.flatnonzero(s.design), 10, replace=False):
        d = 1e-5
        xp, xm = x.copy(), x.copy()
        xp[e] += d
        xm[e] -= d
        fd = (s.compliance(xp, beta, grad=False)[0] - s.compliance(xm, beta, grad=False)[0]) / (2 * d)
        assert dc[e] == pytest.approx(fd, rel=2e-4, abs=1e-9 * abs(dc).max())
        fdv = (s.physical(xp, beta).mean() - s.physical(xm, beta).mean()) / (2 * d)
        assert dv[e] == pytest.approx(fdv, rel=1e-5, abs=1e-12)


def test_optimised_design_is_printable_without_supports_and_costs_some_stiffness():
    """The same cantilever with and without the print rule, built upwards (+z)."""
    from forge.topopt import optimize
    from forge.topopt.benchmarks import cantilever

    kw = dict(volfrac=0.4, rmin=1.5, load="mid_edge")
    free = optimize(cantilever(32, 4, 16, **kw))
    printable = optimize(cantilever(32, 4, 16, overhang="+z", **kw))
    assert abs(printable["volume_fraction"] - 0.4) < 1e-3
    bad_free = amfilter.unsupported(free["density"] > 0.5).sum()
    bad_print = amfilter.unsupported(printable["density"] > 0.5).sum()
    assert bad_free > 20  # the unconstrained design has overhanging members (measured: 102 of 824 solid voxels)
    assert bad_print == 0  # every solid voxel of the constrained one has something below it
    # The print rule costs little stiffness here. (It could only cost stiffness if both runs found
    # their global optimum; they find local ones — measured 19.11 vs 19.26 N·mm.)
    assert 0.8 * free["compliance"] < printable["compliance"] < 1.5 * free["compliance"]
    with pytest.raises(Exception, match="print direction"):
        optimize(cantilever(8, 2, 4, overhang="up"))


@pytest.mark.usefixtures("shared_original_fea")
def test_print_direction_through_the_part_pipeline():
    """A box-domain bracket designed to print upwards from its base, end to end."""
    from forge.engine import DesignError
    from forge.fea import suggest
    from forge.spec import default_spec
    from forge.topopt import pipeline
    from forge.topopt.problem import problem_from_part

    s = default_spec("bracket")
    s["material"] = "pla"
    g = suggest(s)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 49.0, "direction": g["direction"]}]}
    opts = {"target": {"mass_fraction": 0.7}, "domain": "bbox", "voxels": 12000, "max_iter": 60, "verify_quality": "coarse"}
    assert problem_from_part(s, setup, {**opts, "overhang": "+z"}).problem.overhang == "+z"
    with pytest.raises(DesignError, match="print direction"):
        problem_from_part(s, setup, {**opts, "overhang": "sideways"})
    r = pipeline.run(s, setup, {**opts, "overhang": "+z"})
    o = r["overhang"]
    assert o["direction"] == "+z" and o["solid_voxels"] > 300
    assert o["unsupported_voxels"] == 0  # the optimised voxels obey the rule (kept regions are exempt)
    assert o["plate_contact_mm2"] > 0 and 0 <= o["overhang_area_mm2"] < o["surface_area_mm2"]
    # the shell kept under the loaded shelf is exempt from the rule, and the result says what that costs
    assert o["unsupported_kept_voxels"] > 0 and any("exempt from the print rule" in n for n in r["notes"])
    assert any("without supports" in n for n in r["notes"])
    assert r["checks"]["ok"] and r["verification"]["results"]["safety_factor_p99"] > 0
    # without a print direction the field is absent and the same request leaves overhangs
    free = pipeline.run(s, setup, opts)
    assert free["overhang"] is None
