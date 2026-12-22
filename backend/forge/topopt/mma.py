"""Method of moving asymptotes for several constraints (Svanberg, Int. J. Numer. Meth. Engng 24,
1987; the elastic variables follow Svanberg, SIAM J. Optim. 12, 2002).

    minimise f0(x)   subject to   g_i(x) ≤ 0  (i = 1…m),   0 ≤ x ≤ 1

Each function is replaced by a convex, separable approximation with poles at moving asymptotes
L < x < U, built from its value and gradient at the current point. Every constraint gets an
elastic variable y_i ≥ 0 (cost c·y_i + ½·y_i²), so the sub-problem always has a solution: if the
constraints cannot all be met inside the move limits, the step is the one that violates them
least. The sub-problem is solved through its dual: for multipliers λ ≥ 0 the minimiser x(λ),
y(λ) is closed-form, the dual function is concave with gradient = the constraint residuals, and
it is maximised over λ ≥ 0 with L-BFGS-B (m is 1 or 2 here, so this costs a few dozen O(n)
evaluations).

Deterministic numerical code; `solver.Simp.mma_update` is the older single-constraint version
(bisection on one multiplier) and is kept for the stiffness-only runs.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import minimize

ELASTIC_COST = 1000.0


def mma_step(x: np.ndarray, df0: np.ndarray, g: np.ndarray, dg: np.ndarray, state: dict, move: float | np.ndarray = 0.2,
             s_init: float = 0.5, s_min: float = 0.01, s_max: float = 10.0,
             cost: float | tuple = ELASTIC_COST) -> tuple[np.ndarray, dict]:
    """One MMA step. `x` (n,) in [0, 1]; `df0` (n,) the objective's gradient (scale the objective
    to O(1) first); `g` (m,) constraint values and `dg` (m, n) their gradients (scale each
    constraint to O(1) too). `state` carries the asymptote widths and the last two iterates
    between calls. Returns (new x, info) with info = {lam, y, residual}: the multipliers, the
    elastic variables (non-zero = that constraint could not be met in this step) and the
    sub-problem's constraint residuals at the solution. `cost` (one number or one per constraint)
    prices the elastic variables: when a step can't meet every constraint, the dearer one wins."""
    x = np.asarray(x, float)
    n = len(x)
    g = np.atleast_1d(np.asarray(g, float))
    dg = np.asarray(dg, float).reshape(len(g), n)
    m = len(g)
    s = state.get("s")
    if s is None or len(s) != n:
        s = np.full(n, float(s_init))
    elif "x1" in state and "x2" in state:  # oscillating variables pull their asymptotes in
        osc = (x - state["x1"]) * (state["x1"] - state["x2"])
        s = np.clip(np.where(osc < 0, 0.7 * s, np.where(osc > 0, 1.2 * s, s)), s_min, s_max)
    state["s"] = s
    L, U = x - s, x + s
    lo = np.maximum.reduce([np.zeros(n), L + 0.1 * (x - L), x - move])
    hi = np.minimum.reduce([np.ones(n), U - 0.1 * (U - x), x + move])
    ux2, xl2 = (U - x) ** 2, (x - L) ** 2
    eps = 1e-5

    def pq(df):
        pos, neg = np.maximum(df, 0.0), np.maximum(-df, 0.0)
        reg = 1e-3 * (pos + neg) + eps / (U - L)
        return ux2 * (1.001 * pos + reg), xl2 * (1.001 * neg + reg)

    p0, q0 = pq(df0)
    P = np.empty((m, n))
    Q = np.empty((m, n))
    for i in range(m):
        P[i], Q[i] = pq(dg[i])
    # approximation(x_k) − g(x_k): the constant that makes each approximation exact at x_k
    b = (P / (U - x) + Q / (x - L)).sum(axis=1) - g
    c = np.broadcast_to(np.asarray(cost, float), (m,)).copy()

    def primal(lam: np.ndarray):
        sp, sq = np.sqrt(p0 + lam @ P), np.sqrt(q0 + lam @ Q)
        xn = np.clip((L * sp + U * sq) / (sp + sq), lo, hi)
        return xn, np.maximum(0.0, lam - c)

    def neg_dual(lam: np.ndarray):
        xn, y = primal(lam)
        iu, il = 1.0 / (U - xn), 1.0 / (xn - L)
        gi = P @ iu + Q @ il - b  # approximated constraints at x(λ)
        w = float(p0 @ iu + q0 @ il) + float(lam @ (gi - y)) + float((c * y).sum() + 0.5 * (y * y).sum())
        return -w, -(gi - y)

    best = None
    for lam0 in (state.get("lam"), np.ones(m)):
        if lam0 is None or len(lam0) != m:
            continue
        r = minimize(neg_dual, np.maximum(lam0, 0.0), jac=True, method="L-BFGS-B", bounds=[(0.0, None)] * m,
                     options={"maxiter": 300, "ftol": 1e-15, "gtol": 1e-10, "maxcor": 10})
        if best is None or r.fun < best.fun:
            best = r
    lam = np.maximum(best.x, 0.0)
    xn, y = primal(lam)
    resid = P @ (1.0 / (U - xn)) + Q @ (1.0 / (xn - L)) - b
    state["lam"] = lam
    if "x1" in state:
        state["x2"] = state["x1"]
    state["x1"] = x.copy()
    return xn, {"lam": lam, "y": y, "residual": resid}
