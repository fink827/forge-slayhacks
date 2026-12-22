"""Validation gates for the SIMP topology optimiser (forge/topopt/solver.py).

1. element: symmetric, positive semi-definite, exactly six zero-energy (rigid-body) modes, and
   the patch test — a uniform-strain field leaves interior nodes in balance with the exact energy;
2. a solid voxel cantilever against Timoshenko beam theory, converging under refinement;
3. the voxel solver against FORGE's separate quadratic-tetrahedron FEA on the same box;
4. analytic sensitivities against central finite differences, through filter and projection;
5. the volume constraint, finite compliances and mirror symmetry on the MBB beam;
6. the optimised design is far stiffer than the same material spread uniformly.

(Gate 7, run time on the reference machine, is measured by scripts/topopt_bench.py and recorded
in docs/evidence/generative/benchmarks.json — timing asserts don't belong in a test suite.)"""
import numpy as np
import pytest

from forge.topopt import LoadCase, Problem, Simp, TopoptError, analyse, hex_stiffness, node_coords, node_id, optimize
from forge.topopt.benchmarks import cantilever, mbb
from forge.topopt.solver import HEX

E_PLA, NU_PLA = 3500.0, 0.36


# ----------------------------------------------------------------------------- gate 1: the element
def test_element_stiffness_is_symmetric_psd_with_six_rigid_modes():
    for nu in (0.0, 0.3, 0.45):
        K = hex_stiffness(nu, h=1.7, E=2.0)
        assert np.allclose(K, K.T, rtol=0, atol=1e-14)
        w = np.linalg.eigvalsh(K)
        assert (np.abs(w) < 1e-10 * w.max()).sum() == 6  # 3 translations + 3 rotations, nothing else
        assert w.min() > -1e-10 * w.max()
        # the rigid-body modes themselves produce no force
        X = HEX * 1.7
        modes = []
        for a in range(3):
            t = np.zeros((8, 3))
            t[:, a] = 1
            modes.append(t)
        for axis in np.eye(3):
            modes.append(np.cross(axis, X))
        for m in modes:
            assert np.abs(K @ m.ravel()).max() < 1e-12 * w.max()


def test_element_stiffness_scales_with_size_and_modulus():
    K1 = hex_stiffness(0.3, 1.0, 1.0)
    assert np.allclose(hex_stiffness(0.3, 2.5, 4.0), K1 * 2.5 * 4.0)  # K ∝ E·h for a cube


def test_patch_test_uniform_strain():
    """Any linear displacement field is reproduced exactly: interior nodes see zero net force and
    the strain energy equals ½ ε:D:ε · V."""
    rng = np.random.default_rng(3)
    shape, h, E, nu = (4, 3, 5), 0.8, 210.0, 0.29
    X = node_coords(shape, h)
    fixed = np.zeros((len(X), 3), bool)
    fixed[0] = True  # one corner held (u = 0 there in the field below)
    dummy = LoadCase(np.array([len(X) - 1]), np.array([[1.0, 0, 0]]))
    s = Simp(Problem(shape=shape, h=h, E=E, nu=nu, fixed=fixed, loads=[dummy], volfrac=0.5, rmin=h))
    K = s.assemble(np.full(s.n, E))
    G = rng.normal(size=(3, 3)) * 1e-3  # displacement gradient: strain + rotation
    u = (X - X[0]) @ G.T
    f = (K @ u[s.free_nodes].ravel()).reshape(-1, 3)
    ijk = np.rint(X[s.free_nodes] / h).astype(int)
    interior = ((ijk > 0) & (ijk < np.array(shape))).all(axis=1)
    assert interior.sum() == 3 * 2 * 4
    assert np.abs(f[interior]).max() < 1e-9 * np.abs(f).max()
    eps = 0.5 * (G + G.T)
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    energy = 0.5 * (lam * np.trace(eps) ** 2 + 2 * mu * np.sum(eps * eps)) * np.prod(shape) * h ** 3
    assert 0.5 * u[s.free_nodes].ravel() @ (K @ u[s.free_nodes].ravel()) == pytest.approx(energy, rel=1e-10)


# ----------------------------------------------------------------------------- gate 2: beam theory
def _timoshenko(F, L, b, d, E, nu):
    I, G = b * d ** 3 / 12, E / (2 * (1 + nu))
    return F * L ** 3 / (3 * E * I) + F * L / (5 / 6 * b * d * G)


def _tip(n, L=100.0, d=10.0, F=100.0):
    h = d / n
    p = cantilever(round(L / h), n, n, h=h, E=E_PLA, nu=NU_PLA, force=F, load="face")
    return float(np.abs(analyse(p)["displacement"][0][:, 2]).max())


def test_solid_cantilever_matches_timoshenko_and_converges():
    exact = _timoshenko(100.0, 100.0, 10.0, 10.0, E_PLA, NU_PLA)
    err = {n: _tip(n) / exact - 1 for n in (4, 6, 8)}
    # fully integrated trilinear hexahedra are slightly too stiff in bending; the error must
    # shrink monotonically with refinement and be inside 5 % with 8 voxels through the depth
    assert abs(err[8]) < abs(err[6]) < abs(err[4])
    assert abs(err[8]) < 0.05  # measured: −5.3 %, −3.1 %, −2.2 % (and −1.6 % with 12)
    assert all(e < 0 for e in err.values())  # a displacement formulation converges from the stiff side
    assert abs(err[4]) < 0.08


# ----------------------------------------------------------------------------- gate 3: two solvers
def test_voxel_solver_agrees_with_the_p2_tet_fea():
    from forge.engine import build_components
    from forge.fea import run_fea
    from forge.spec import default_spec

    s = default_spec("custom")
    s["params"].update(base_shape="box", length=100, width=10, height=10)
    s["features"] = []
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 50) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 50) < 1e-6]
    fea = run_fea(s, {"fixtures": fix, "loads": [{"faces": tip, "force_n": 100, "direction": [0, 0, -1]}]})
    tet = fea["results"]["max_displacement_mm"]
    vox = _tip(8)
    assert fea["material"]["e_mpa"] == E_PLA and fea["material"]["nu"] == NU_PLA
    assert vox == pytest.approx(tet, rel=0.05)  # measured: −1.4 % (11.267 vs 11.424 mm; hexahedra are the stiffer)


# ----------------------------------------------------------------------------- gate 4: sensitivities
@pytest.mark.parametrize("beta", [1.0, 4.0])
def test_sensitivities_match_finite_differences(beta):
    rng = np.random.default_rng(11)
    shape = (10, 4, 6)
    dom = np.ones(shape, bool)
    dom[6:8, :, 2:4] = False  # a hole in the design domain
    solid = np.zeros(shape, bool)
    solid[:2] = True
    void = np.zeros(shape, bool)
    void[4, :, 5] = True
    p = cantilever(*shape, h=1.5, E=70.0, nu=0.3, force=3.0, rmin=2.6, domain=dom, solid=solid, void=void,
                   linear_solver="direct")
    # a second, weighted load case exercises the multi-load sum
    X = node_coords(shape, 1.5)
    side = np.flatnonzero((np.abs(X[:, 0] - 15.0) < 1e-9) & (np.abs(X[:, 2] - 9.0) < 1e-9))
    p.loads.append(LoadCase(side, np.tile([0.0, 0.4, 0.0], (len(side), 1)), weight=0.7))
    s = Simp(p)
    x = rng.uniform(0.2, 0.9, s.n)
    x[s.solid], x[s.void] = 1.0, 0.0
    c0, dc, dv, rho = s.compliance(x, beta)
    assert c0 > 0 and (dc[s.design] < 0).all()  # more material never makes it more compliant
    picks = rng.choice(np.flatnonzero(s.design), 10, replace=False)
    d = 1e-5
    for e in picks:
        xp, xm = x.copy(), x.copy()
        xp[e] += d
        xm[e] -= d
        cp = s.compliance(xp, beta, grad=False)[0]
        cm = s.compliance(xm, beta, grad=False)[0]
        fd = (cp - cm) / (2 * d)
        assert dc[e] == pytest.approx(fd, rel=1e-4)
        fdv = (s.physical(xp, beta).mean() - s.physical(xm, beta).mean()) / (2 * d)
        assert dv[e] == pytest.approx(fdv, rel=1e-6)


# ----------------------------------------------------------------------------- gates 5 and 6
@pytest.fixture(scope="module")
def mbb_run():
    p = mbb(48, 4, 12, volfrac=0.4, rmin=1.5)
    events = []
    r = optimize(p, events.append)
    return p, r, events


def test_mbb_volume_constraint_history_and_events(mbb_run):
    p, r, events = mbb_run
    assert abs(r["volume_fraction"] - p.volfrac) < 1e-3
    assert abs(float(r["density"].mean()) - p.volfrac) < 1e-3
    hist = r["history"]
    assert len(hist) == r["iterations"] <= p.max_iter
    assert all(np.isfinite(h["compliance"]) and h["compliance"] > 0 for h in hist)
    # every update lands on the target; only the first evaluation after a β step is off, because
    # a steeper projection changes the volume of the same design variables
    assert all(abs(b["volume_fraction"] - p.volfrac) < 1e-3 for a, b in zip(hist, hist[1:]) if a["beta"] == b["beta"])
    assert sorted({h["beta"] for h in hist}) == [1.0, 2.0, 4.0, 8.0]
    assert 0 <= float(r["density"].min()) and float(r["density"].max()) <= 1
    assert r["gray_level"] < 0.1  # close to black-and-white after the β-continuation
    kinds = [e["type"] for e in events]
    assert kinds[0] == "start" and kinds.count("iter") == r["iterations"] and "density" in kinds
    it = next(e for e in events if e["type"] == "iter")
    assert set(it) >= {"i", "compliance", "volume_fraction", "change", "beta", "seconds"}
    snap = [e for e in events if e["type"] == "density"][-1]
    assert snap["final"] and snap["shape"] == [48, 4, 12]


def test_mbb_density_is_mirror_symmetric(mbb_run):
    _, r, _ = mbb_run
    rho = r["density"]
    assert np.abs(rho - rho[::-1]).max() < 1e-3  # about the mid-plane x = L/2
    assert np.abs(rho - rho[:, ::-1]).max() < 1e-3  # and across the width


def test_mbb_optimised_is_far_stiffer_than_uniform(mbb_run):
    p, r, _ = mbb_run
    uniform = analyse(p, np.full(p.shape, p.volfrac))["compliances"][0]
    solid = analyse(p)["compliances"][0]
    assert r["history"][0]["compliance"] == pytest.approx(uniform, rel=0.15)  # where the run started
    assert r["compliance"] < 0.2 * uniform  # measured: 0.130
    # and it keeps most of the solid beam's stiffness with 40 % of its material
    assert solid < r["compliance"] < 2.5 * solid  # measured: 2.02


def test_cantilever_optimised_is_far_stiffer_than_uniform():
    p = cantilever(32, 4, 16, volfrac=0.3, rmin=1.5)
    r = optimize(p)
    uniform = analyse(p, np.full(p.shape, p.volfrac))["compliances"][0]
    assert abs(r["volume_fraction"] - 0.3) < 1e-3
    assert r["compliance"] < 0.2 * uniform  # measured: 0.071
    rho = r["density"]
    # load and supports are symmetric across the width, so is the design
    assert np.abs(rho - rho[:, ::-1]).max() < 1e-3
    # the solver's own prediction for the final design: tip moves down under the load
    u = r["displacement"][0]
    tip = node_id(p.shape, 32, np.arange(5), 0)
    assert (u[tip, 2] < 0).all()
    assert r["compliance"] == pytest.approx(-u[tip, 2] @ (np.array([0.5, 1, 1, 1, 0.5]) / 4), rel=1e-6)  # c = fᵀu


# ----------------------------------------------------------------------------- other behaviour
def test_iterative_solvers_agree_with_the_direct_solver():
    kw = dict(h=1.0, volfrac=0.5, rmin=1.5)
    rho = np.random.default_rng(5).uniform(0.05, 1.0, (24, 6, 8))
    a = analyse(cantilever(24, 6, 8, linear_solver="direct", **kw), rho)
    assert a["solver"] == "direct"
    for name in ("mg", "amg"):  # geometric multigrid (the default above 9k unknowns) and pyamg
        b = analyse(cantilever(24, 6, 8, linear_solver=name, cg_rtol=1e-9, **kw), rho)
        assert b["solver"] == name + "-cg"
        assert b["compliances"][0] == pytest.approx(a["compliances"][0], rel=1e-6)
        assert np.abs(a["displacement"][0] - b["displacement"][0]).max() < 1e-5 * np.abs(a["displacement"][0]).max()


def test_passive_regions_and_domain_are_respected():
    shape = (24, 4, 12)
    dom = np.ones(shape, bool)
    dom[10:14, :, 4:8] = False  # a window that isn't part of the domain at all
    solid = np.zeros(shape, bool)
    solid[:, :, 0] = True  # a kept skin
    void = np.zeros(shape, bool)
    void[18:21, :, 8:11] = True
    r = optimize(cantilever(*shape, volfrac=0.45, rmin=1.5, domain=dom, solid=solid, void=void, max_iter=40))
    rho = r["density"]
    assert (rho[~dom] == 0).all() and (rho[solid & dom] == 1).all() and (rho[void] == 0).all()
    assert abs(rho[dom].mean() - 0.45) < 1e-3


def test_partial_supports_roller_carries_no_horizontal_reaction():
    """A roller holds z only: with a vertical load the two MBB variants differ, and the roller
    end really moves in x."""
    p = mbb(24, 2, 8, roller=True)
    u = analyse(p)["displacement"][0]
    right = node_id(p.shape, 24, np.arange(3), 0)
    assert np.abs(u[right, 2]).max() == 0 and np.abs(u[right, 0]).min() > 0
    pinned = analyse(mbb(24, 2, 8, roller=False))
    assert pinned["compliances"][0] < analyse(p)["compliances"][0]  # an arch is stiffer than a beam


def test_cancel_and_ill_posed_problems():
    from forge.topopt import Cancelled

    p = cantilever(12, 2, 6)
    calls = []
    with pytest.raises(Cancelled):
        optimize(p, cancel=lambda: len(calls) >= 3 or calls.append(1))
    free = Problem(shape=(4, 2, 2), h=1.0, E=1.0, nu=0.3, fixed=np.zeros((5 * 3 * 3, 3), bool),
                   loads=p.loads, volfrac=0.3, rmin=1.5)
    with pytest.raises(TopoptError, match="free to move"):
        Simp(free)
    solid = np.ones((12, 2, 6), bool)
    solid[6:] = False
    with pytest.raises(TopoptError, match="mass target"):
        optimize(cantilever(12, 2, 6, volfrac=0.3, solid=solid))


@pytest.mark.parametrize("make", [lambda **k: cantilever(10, 5, 7, **k), lambda **k: mbb(12, 3, 6, **k)])
def test_multigrid_coarse_operators_are_exact_galerkin_products(make):
    """The preconditioner builds each coarse matrix element by element (a coarse voxel = the sum of
    its eight children). That must equal the sparse triple product PᵀKP on every level — here on
    odd grid sizes, a random domain with holes, random densities and (MBB) roller supports."""
    from scipy.sparse.linalg import LinearOperator, cg, spsolve

    from forge.topopt.multigrid import Multigrid

    rng = np.random.default_rng(0)
    p = make(linear_solver="mg")
    p.domain = rng.uniform(size=p.shape) > 0.15
    s = Simp(p)
    Ee = s.moduli(rng.uniform(0.01, 1, s.n))
    K = s.assemble(Ee)
    mg = Multigrid(p.shape, s.act, s.ern, s.free_nodes, s.pfix, s.KE, coarse_dofs=50)
    mg.setup(Ee, K, s.pat.diag)
    assert len(mg.levels) >= 3
    A = K
    for lv in mg.levels:
        galerkin = (lv.P.T @ A @ lv.P).toarray()
        built = lv.A.toarray()
        if lv.zero is not None:  # dofs with no stiffness under them get a unit diagonal instead
            z = lv.zero.ravel()
            built[z, z] = 0.0
        assert np.abs(galerkin - built).max() < 1e-12 * np.abs(galerkin).max()
        A = lv.A
    # and the V-cycle is a working preconditioner: CG reaches the direct solution
    its = []
    x, info = cg(K, s.F[:, 0], rtol=1e-9, maxiter=200, M=LinearOperator(K.shape, matvec=mg.apply),
                 callback=lambda _x: its.append(1))
    assert info == 0 and len(its) < 60
    exact = spsolve(K.tocsc(), s.F[:, 0])
    assert np.abs(x - exact).max() < 1e-6 * np.abs(exact).max()


def test_mma_update_reaches_designs_as_good_as_oc():
    """Stretch 5: the method of moving asymptotes as an alternative update. Same problems, same
    continuation; measured: MBB 11.514 (MMA) vs 11.609 (OC), cantilever with a kept skin 19.252
    vs 19.366 — MMA slightly better, and it meets the volume without OC's exact bisection."""
    skin = np.zeros((24, 4, 12), bool)
    skin[:, :, 0] = True
    for make, vf in ((lambda **k: mbb(40, 4, 10, volfrac=0.4, rmin=1.5, **k), 0.4),
                     (lambda **k: cantilever(24, 4, 12, volfrac=0.45, rmin=1.5, solid=skin, **k), 0.45)):
        oc, mma = optimize(make()), optimize(make(update="mma"))
        assert abs(mma["volume_fraction"] - vf) < 1e-3
        assert 0.9 * oc["compliance"] < mma["compliance"] < 1.03 * oc["compliance"]
        assert np.abs(mma["density"] - mma["density"][:, ::-1]).max() < 1e-3  # symmetric across the width
        assert mma["gray_level"] < 0.1
    assert (optimize(make(update="mma"))["density"][skin] == 1).all()  # passive regions are respected
    with pytest.raises(TopoptError, match="oc.*mma"):
        optimize(mbb(8, 2, 4, update="newton"))


# ----------------------------------------------------------------------------- how a run ended
def test_settle_report_is_computed_from_the_last_iterations(mbb_run):
    """Every iteration records how many voxels moved by more than the tolerance; the result says
    how still the last ten iterations of the final β stage were."""
    p, r, _ = mbb_run
    H = r["history"]
    assert all(isinstance(h["moving"], int) and 0 <= h["moving"] <= r["elements"] for h in H)
    assert all((h["moving"] == 0) == (h["change"] <= p.tol) for h in H)  # nothing moving ⇔ largest change within tol
    st = r["settle"]
    assert st["window"] == 10 and st["voxels"] == r["elements"] and st["tol"] == p.tol
    last = [h for h in H if h["beta"] == p.betas[-1]]
    assert len(last) > 10
    assert st["moving"] == max(h["moving"] for h in last[-10:])
    assert st["moving_share"] == pytest.approx(st["moving"] / r["elements"])
    assert st["compliance_change"] == pytest.approx(abs(r["compliance"] - last[-11]["compliance"]) / r["compliance"])
    want = r["converged"] or (st["compliance_change"] < p.settle_compliance and st["moving_share"] < p.settle_moving)
    assert st["settled"] == want
    if r["converged"]:
        assert H[-1]["moving"] == 0


def test_a_run_cut_short_is_neither_converged_nor_settled():
    r = optimize(mbb(24, 2, 8, volfrac=0.4, rmin=1.5, max_iter=12))
    assert r["iterations"] == 12 and not r["converged"]
    st = r["settle"]
    assert not st["settled"] and st["compliance_change"] is None and st["moving"] is None


def test_settle_thresholds_decide_the_label_not_the_design():
    """The settle report never stops a run: with impossible or trivial thresholds the design and
    the iteration count are identical, only the label differs."""
    kw = dict(volfrac=0.4, rmin=1.5, stage_iters=(8, 8, 8, 14), max_iter=38, tol=1e-9)
    strict = optimize(mbb(24, 2, 8, settle_compliance=0.0, settle_moving=0.0, **kw))
    loose = optimize(mbb(24, 2, 8, settle_compliance=1.0, settle_moving=1.1, **kw))
    assert strict["iterations"] == loose["iterations"] == 38 and not strict["converged"] and not loose["converged"]
    assert np.array_equal(strict["density"], loose["density"])
    assert not strict["settle"]["settled"] and loose["settle"]["settled"]
    assert strict["settle"]["moving"] == loose["settle"]["moving"] > 0
