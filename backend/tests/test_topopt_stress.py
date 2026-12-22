"""The stress constraint of the topology optimiser (forge/topopt/solver.py, mma.py).

1. the element's centre stress against closed forms (uniaxial tension, pure shear, rigid motion),
   and a solid bar pulled through the solver: σ = F/A in every voxel;
2. the p-norm is a bound of the largest stress and tightens as its exponent grows;
3. the adjoint sensitivity of the aggregated stress against central finite differences, through
   the filter, the projection, passive voxels, left-out voxels and two load cases;
4. the multi-constraint MMA step against a problem with a closed-form optimum;
5. the L-bracket benchmark: without the limit the highest stress sits at the inside corner; with
   it the peak drops to the limit, for the same material and a small loss of stiffness;
6. FORGE's own bracket through the whole pipeline: with "Limit stress" the independently
   verified safety factor is higher than without, at the same mass.
"""
import numpy as np
import pytest

from forge.topopt import LoadCase, Problem, Simp, node_coords, optimize
from forge.topopt.benchmarks import cantilever, lbracket
from forge.topopt.mma import mma_step
from forge.topopt.solver import HEX, stress_matrix


# ----------------------------------------------------------------------------- 1: element stress
def _vm(M, E, ue):
    return E * np.sqrt(max(ue @ M @ ue, 0.0))  # the solver clips the same rounding noise


def test_centre_stress_matches_closed_forms():
    nu, h, E = 0.33, 1.7, 210.0
    M = stress_matrix(nu, h)
    assert np.allclose(M, M.T)
    X = HEX * h
    eps = 1e-3
    # uniaxial stress along x: strains (ε, −νε, −νε) → von Mises = E·ε
    u = np.stack([eps * X[:, 0], -nu * eps * X[:, 1], -nu * eps * X[:, 2]], axis=1).ravel()
    assert _vm(M, E, u) == pytest.approx(E * eps, rel=1e-12)
    # pure shear γ in the x-y plane → von Mises = √3·G·γ
    u = np.stack([eps * X[:, 1], np.zeros(8), np.zeros(8)], axis=1).ravel()
    assert _vm(M, E, u) == pytest.approx(np.sqrt(3) * E / (2 * (1 + nu)) * eps, rel=1e-12)
    # hydrostatic strain: stress but no von Mises stress; rigid motion: nothing at all
    assert _vm(M, E, (eps * X).ravel()) == pytest.approx(0.0, abs=1e-9 * E)
    rigid = (np.array([0.3, -0.2, 0.5]) + np.cross([0.01, 0.02, -0.03], X)).ravel()
    assert _vm(M, E, rigid) == pytest.approx(0.0, abs=1e-9 * E)


def test_a_pulled_bar_has_force_over_area_in_every_voxel():
    shape, h, E, nu, force = (8, 3, 2), 1.5, 3500.0, 0.36, 90.0
    X = node_coords(shape, h)
    ijk = np.rint(X / h).astype(np.int64)
    fixed = np.zeros((len(X), 3), bool)
    fixed[ijk[:, 0] == 0, 0] = True  # the end face can't move along the bar but is free to shrink sideways
    fixed[(ijk == [0, 0, 0]).all(axis=1), 1:] = True
    fixed[(ijk == [0, shape[1], 0]).all(axis=1), 2] = True
    end = np.flatnonzero(ijk[:, 0] == shape[0])
    w = (np.where((ijk[end, 1] == 0) | (ijk[end, 1] == shape[1]), 0.5, 1.0)
         * np.where((ijk[end, 2] == 0) | (ijk[end, 2] == shape[2]), 0.5, 1.0))
    f = np.zeros((len(end), 3))
    f[:, 0] = force * w / w.sum()
    p = Problem(shape=shape, h=h, E=E, nu=nu, fixed=fixed, loads=[LoadCase(end, f)], volfrac=0.5, rmin=1.5 * h,
                linear_solver="direct")
    s = Simp(p)
    rho = np.ones(s.n)
    sig = s.solid_stress(s.solve(rho))[:, 0]
    area = shape[1] * shape[2] * h * h
    assert sig == pytest.approx(np.full(s.n, force / area), rel=1e-8)
    # at full density the relaxed stress is the stress, and the aggregate bounds it from above
    pn, _, sig2 = s.stress(rho, s.U, grad=False)
    assert s.stress_eta(rho)[0] == pytest.approx(1.0)
    assert sig2[:, 0] == pytest.approx(sig)
    assert pn == pytest.approx(force / area * s.n ** (1 / p.stress_p), rel=1e-8)


def test_stress_relaxation_is_zero_when_empty_and_one_when_solid():
    s = Simp(cantilever(4, 2, 2, linear_solver="direct"))
    eta, deta = s.stress_eta(np.array([0.0, 0.25, 1.0]))
    assert eta[0] == 0.0 and eta[2] == pytest.approx(1.0)
    assert eta[1] == pytest.approx(0.5, abs=0.02)  # ≈ √ρ away from zero
    assert np.isfinite(deta).all() and (deta > 0).all()
    d = 1e-6
    lo, hi = s.stress_eta(np.array([0.25 - d])), s.stress_eta(np.array([0.25 + d]))
    assert deta[1] == pytest.approx((hi[0][0] - lo[0][0]) / (2 * d), rel=1e-6)


# ----------------------------------------------------------------------------- 2: the aggregate
def test_p_norm_bounds_the_largest_stress_and_tightens_with_p():
    rng = np.random.default_rng(5)
    gaps = []
    for P in (4.0, 8.0, 16.0, 32.0):
        p = cantilever(12, 4, 6, linear_solver="direct", stress_limit=1.0, stress_p=P)
        s = Simp(p)
        rho = rng.uniform(0.3, 1.0, s.n)
        U = s.solve(rho)
        pn, _, sig = s.stress(rho, U, grad=False)
        peak = float((s.stress_eta(rho)[0] * sig[:, 0]).max())
        assert peak <= pn <= peak * s.n ** (1 / P) * (1 + 1e-12)
        gaps.append(pn / peak)
    assert gaps == sorted(gaps, reverse=True) and gaps[-1] < 1.1


# ----------------------------------------------------------------------------- 3: sensitivities
@pytest.mark.parametrize("beta", [1.0, 4.0])
def test_stress_sensitivities_match_finite_differences(beta):
    rng = np.random.default_rng(17)
    shape = (12, 4, 6)
    solid = np.zeros(shape, bool)
    solid[-1] = True
    void = np.zeros(shape, bool)
    void[5, :, 5] = True
    left_out = np.zeros(shape, bool)
    left_out[0] = True  # the voxels at the clamp don't count
    # a void stiffness of 1e-3 keeps the matrix well conditioned, so the differences aren't noise
    p = cantilever(*shape, h=0.8, E=3500.0, nu=0.36, force=40.0, rmin=1.6, solid=solid, void=void,
                   stress_exclude=left_out, stress_limit=10.0, stress_p=8.0, e_min_ratio=1e-3, linear_solver="direct")
    n2 = p.loads[0].nodes
    p.loads.append(LoadCase(n2, np.tile([0.0, 25.0 / len(n2), 0.0], (len(n2), 1)), weight=0.5))
    s = Simp(p)
    x = np.clip(0.55 + 0.25 * rng.standard_normal(s.n), 0.05, 0.95)
    x[s.solid], x[s.void] = 1.0, 0.0
    r = s.responses(x, beta)
    assert r["pn"] > 0 and np.isfinite(r["dpn"]).all()
    picks = rng.choice(np.flatnonzero(s.design), 40, replace=False)
    d = 1e-4
    gmax = float(np.abs(r["dpn"]).max())
    rel = []
    for e in picks:
        xp, xm = x.copy(), x.copy()
        xp[e] += d
        xm[e] -= d
        fd = (s.responses(xp, beta)["pn"] - s.responses(xm, beta)["pn"]) / (2 * d)
        rel.append(abs(r["dpn"][e] - fd) / abs(fd))
        # Relative error below 1e-4. A voxel whose sensitivity is under 1e-4 of the largest one is
        # compared on that scale instead: its two function values differ in the 12th digit, so
        # the difference quotient itself is only good to a few digits there (measured: one such
        # voxel of the 40, gradient 3e-6 of the largest, where the quotient's error grows as the
        # step shrinks — rounding, not the gradient).
        assert abs(r["dpn"][e] - fd) < 1e-4 * max(abs(fd), 1e-4 * gmax), (e, r["dpn"][e], fd)
    rel = np.sort(rel)
    assert np.median(rel) < 1e-5  # measured 1.3e-7 (β = 1) and 2.0e-7 (β = 4)
    assert rel[-2] < 1e-4  # all but at most one of the sample pass the plain relative test
    # the compliance and volume gradients from the same call agree with the stiffness-only path
    c0, dc, dv, _ = s.compliance(x, beta)
    assert r["c"] == pytest.approx(c0, rel=1e-12)
    assert r["dc"] == pytest.approx(dc, rel=1e-9, abs=1e-12 * np.abs(dc).max())
    assert r["dv"] == pytest.approx(dv, rel=1e-12)


def test_stress_sensitivity_with_the_iterative_solver_matches_the_direct_one():
    out = {}
    for solver in ("direct", "mg"):
        p = cantilever(12, 4, 6, h=0.8, E=3500.0, nu=0.36, force=40.0, rmin=1.6, stress_limit=10.0,
                       e_min_ratio=1e-3, linear_solver=solver, cg_rtol=1e-11)
        s = Simp(p)
        x = np.clip(0.55 + 0.25 * np.random.default_rng(2).standard_normal(s.n), 0.05, 0.95)
        out[solver] = s.responses(x, 2.0)
    assert out["mg"]["pn"] == pytest.approx(out["direct"]["pn"], rel=1e-8)
    scale = np.abs(out["direct"]["dpn"]).max()
    assert out["mg"]["dpn"] == pytest.approx(out["direct"]["dpn"], rel=1e-5, abs=1e-7 * scale)


# ----------------------------------------------------------------------------- 4: MMA
def test_mma_step_converges_to_a_closed_form_optimum():
    """min Σ (x − a)²  subject to  mean(x) ≤ 0.4  and  x₀ + x₁ ≥ 1.2. With multipliers λ, μ the
    optimum is x_i = a_i − λ (+ μ for i < 2), clipped to [0, 1] — solved here by nested bisection."""
    rng = np.random.default_rng(1)
    n = 40
    a = rng.uniform(0.1, 0.9, n)

    def exact():
        def given(lam):  # best μ ≥ 0 for this λ, then the point
            lo, hi = 0.0, 5.0
            for _ in range(200):
                mu = 0.5 * (lo + hi)
                x = np.clip(a - lam + np.where(np.arange(n) < 2, mu, 0.0), 0, 1)
                lo, hi = (mu, hi) if x[0] + x[1] < 1.2 else (lo, mu)
            return np.clip(a - lam + np.where(np.arange(n) < 2, hi, 0.0), 0, 1)

        lo, hi = 0.0, 5.0
        for _ in range(200):
            lam = 0.5 * (lo + hi)
            lo, hi = (lam, hi) if given(lam).mean() > 0.4 else (lo, lam)
        return given(hi)

    want = exact()
    assert want.mean() == pytest.approx(0.4, abs=1e-9) and want[0] + want[1] == pytest.approx(1.2, abs=1e-9)
    x = np.full(n, 0.5)
    state: dict = {}
    for _ in range(80):
        g = np.array([x.mean() - 0.4, 1.2 - x[0] - x[1]])
        dg = np.stack([np.full(n, 1.0 / n), np.where(np.arange(n) < 2, -1.0, 0.0)])
        x, info = mma_step(x, 2 * (x - a), g, dg, state, move=0.2)
    assert (info["y"] == 0).all()  # both constraints met without the elastic variables
    assert x == pytest.approx(want, abs=2e-4)


def test_mma_step_reports_a_constraint_it_cannot_meet_and_favours_the_dearer_one():
    """Two constraints that contradict each other inside the bounds: x ≤ 0.2 on average and
    x ≥ 0.6 on average. The step can't meet both; the one with the higher price is met."""
    n = 10
    x = np.full(n, 0.4)
    state: dict = {}
    for _ in range(40):
        g = np.array([x.mean() - 0.2, 0.6 - x.mean()])
        dg = np.stack([np.full(n, 1.0 / n), np.full(n, -1.0 / n)])
        x, info = mma_step(x, np.zeros(n), g, dg, state, move=0.2, cost=(1e5, 1e3))
    assert x.mean() == pytest.approx(0.2, abs=1e-3)
    assert info["y"][0] == pytest.approx(0.0, abs=1e-6) and info["y"][1] > 0.3


# ----------------------------------------------------------------------------- 5: the L-bracket
def _peak(p: Problem, opt: dict):
    """Largest solid-material von Mises stress over the voxels of the finished design (ρ > 0.5,
    each counted as full material; the clamp rows left out), and the voxel it sits in."""
    s = Simp(p)
    rho = opt["density"].ravel()[s.act].astype(float)
    sig = s.solid_stress(s.solve(rho, rtol=1e-10))[:, 0]
    sel = np.flatnonzero((rho > 0.5) & (s.swt > 0))
    k = sel[np.argmax(sig[sel])]
    return float(sig[k]), np.array(np.unravel_index(s.act[k], p.shape)), float(np.quantile(sig[sel], 0.99))


@pytest.fixture(scope="module")
def lbracket_runs():
    n, kw = 50, {"rmin": 2.0, "stage_iters": (25, 20, 20, 40), "max_iter": 105}
    free = lbracket(n, **kw)
    o_free = optimize(free)
    peak_free, where_free, p99_free = _peak(free, o_free)
    limited = lbracket(n, stress_limit=0.75 * peak_free, stress_stage=-2, **kw)
    o_lim = optimize(limited)
    return {"n": n, "free": (free, o_free, peak_free, where_free, p99_free),
            "limited": (limited, o_lim, *_peak(limited, o_lim))}


def test_lbracket_without_a_limit_peaks_at_the_inside_corner(lbracket_runs):
    n = lbracket_runs["n"]
    _, opt, peak, where, p99 = lbracket_runs["free"]
    a = int(round(0.4 * n))
    assert opt["stress"] is None
    # the hottest voxel touches the re-entrant corner node (a, a) (measured: voxel (19, 0, 20))
    assert abs(where[0] + 0.5 - a) <= 0.5 and abs(where[2] + 0.5 - a) <= 0.5
    assert peak > 1.3 * p99  # a concentration, well above the rest of the design (measured 1.42×)


def test_lbracket_stress_limit_lowers_the_peak_to_the_limit(lbracket_runs):
    free, o_free, peak_free, _, _ = lbracket_runs["free"]
    lim, o_lim, peak_lim, _, p99_lim = lbracket_runs["limited"]
    st = o_lim["stress"]
    assert st["limit_mpa"] == pytest.approx(0.75 * peak_free)
    # measured: the peak falls by 25 % (1.487 → 1.115) and meets the limit
    assert peak_lim < 0.80 * peak_free
    assert peak_lim <= 1.03 * st["limit_mpa"]
    assert st["measured_mpa"] <= 1.03 * st["limit_mpa"]
    # the optimiser's own figure is the one measured here independently of its bookkeeping
    assert st["solid_mpa"] == pytest.approx(peak_lim, rel=1e-6)
    # the concentration is gone: the peak is no longer far above the bulk (measured 1.30× vs 1.42×)
    assert peak_lim / p99_lim < 1.36
    # same material, and the stiffness it costs is small (measured: compliance +1.8 %)
    assert o_lim["volume_fraction"] == pytest.approx(o_free["volume_fraction"], abs=2e-3)
    assert o_lim["volume_fraction"] == pytest.approx(lim.volfrac, abs=2e-3)
    assert 1.0 <= o_lim["compliance"] / o_free["compliance"] < 1.08
    assert st["from_iteration"] == 46  # the limit switched on with the third of the four β stages
    assert all("stress" in row for row in o_lim["history"][45:]) and "stress" not in o_lim["history"][0]


def test_stress_limit_must_be_positive():
    from forge.topopt import TopoptError

    with pytest.raises(TopoptError, match="stress limit"):
        optimize(lbracket(20, stress_limit=0.0))


# ----------------------------------------------------------------------------- 6: FORGE's bracket
@pytest.mark.usefixtures("shared_original_fea")
def test_default_bracket_limit_stress_raises_the_verified_safety_factor_at_the_same_mass():
    """The default L-bracket, PLA, 5 kg on the shelf, material removed from the part only, 60 %
    mass, draft resolution — with and without a safety-factor target of 5. Measured on the Mac:
    verified p99 safety factor 3.96 without, 4.36 with;
    5.0 itself is out of reach at this mass, and the result must say so."""
    from forge.fea import suggest
    from forge.spec import default_spec
    from forge.topopt import pipeline

    spec = default_spec("bracket")
    spec["material"] = "pla"
    g = suggest(spec)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 49.05, "direction": [0, 0, -1]}]}
    opts = {"target": {"mass_fraction": 0.6}, "domain": "part", "min_member_mm": 2.0, "resolution": "draft"}
    free = pipeline.run(spec, setup, opts)
    lim = pipeline.run(spec, setup, {**opts, "target_sf": 5.0})
    sf_free = free["verification"]["results"]["safety_factor_p99"]
    sf_lim = lim["verification"]["results"]["safety_factor_p99"]
    assert free["verification"]["method"] == lim["verification"]["method"] == "p2-tet"
    assert sf_lim > 1.04 * sf_free  # measured +10 %
    sl = lim["stress_limit"]
    assert sl["verified_sf"] == sf_lim and sl["limit_mpa"] == pytest.approx(10.0)
    assert sl["reached"] == (sf_lim >= 5.0)
    if not sl["reached"]:
        assert any("below the target you set of 5" in n for n in lim["notes"])
    # the optimiser's own figure is close to what the independent check finds (measured 4.34 vs 4.36)
    assert sl["optimiser_sf"] == pytest.approx(sf_lim, rel=0.12)
    # same mass target, met as closely as without the limit
    for r in (free, lim):
        assert r["mass"]["generated_g"] == pytest.approx(r["mass"]["target_g"], rel=0.05)
        assert r["checks"]["ok"]
    assert lim["optimisation"]["volume_fraction"] == pytest.approx(free["optimisation"]["volume_fraction"], abs=2e-3)
    # how each run ended is said in words that match what was measured
    for r in (free, lim):
        o = r["optimisation"]
        st = o["settle"]
        if o["converged"]:
            assert not any("iteration" in n and ("cap" in n or "settled" in n) for n in r["notes"])
        elif st["settled"]:
            assert any("had settled" in n and f"{st['moving']:,} of {st['voxels']:,} voxels" in n for n in r["notes"])
        else:
            assert any("stopped at its iteration cap" in n for n in r["notes"])
