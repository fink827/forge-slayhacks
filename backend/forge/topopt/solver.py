"""Density-based 3D topology optimisation (SIMP) on a regular voxel grid.

Minimise compliance (maximise stiffness) subject to a material-volume fraction — the standard,
well-documented method (Bendsøe & Sigmund, *Topology Optimization*, 2003; the "top88" and
"top3d" educational codes). This is deterministic engineering code:

- element: 8-node trilinear hexahedron, stiffness from 2×2×2 Gauss quadrature;
- material: modified SIMP, E(ρ) = E_min + ρᵖ (E − E_min), p = 3, E_min = 1e-9·E;
- regularisation: density filter of radius r_min, then a smoothed Heaviside (tanh) projection
  with β-continuation so the final design is close to black-and-white;
- update: optimality criteria with bisection on the Lagrange multiplier (move limit 0.2), the
  volume constraint enforced on the projected (physical) densities;
- linear solve: conjugate gradients preconditioned by a geometric-multigrid V-cycle whose
  coarse operators are exact Galerkin products rebuilt for every density field (multigrid.py),
  warm-started from the previous iterate; a sparse direct solve for small grids; pyamg's
  smoothed-aggregation AMG is kept as an independent cross-check.

Optional stress constraint (`Problem.stress_limit`, off by default; the app's "Limit stress"):
the relaxed von Mises stress at each voxel centre, η(ρ)·σ(E, u) with η ≈ ρ^½, is aggregated with
a p-norm, rescaled every iteration to the stress figure the limit is meant for (the largest
value, or a density-weighted percentile), and constrained next to the volume with a
two-constraint MMA step (mma.py). The sensitivity is the adjoint one: one extra linear solve per
load case and iteration. The early β stages can stay stiffness-only (`stress_stage`), which keeps
the cost down and the run stable. A p-norm approximates the maximum; it does not guarantee it.

Units: mm, N, MPa (so compliance is N·mm). Element/voxel arrays have shape (nx, ny, nz) in
C order; node (i, j, k) has index (i·(ny+1) + j)·(nz+1) + k.

Known limits, stated wherever results are shown: linear elastic, isotropic, stiffness-driven
(no stress constraint unless the option above is on, and then an approximate one), and fully integrated trilinear hexahedra are too stiff in bending when a
member is only one or two voxels thick — which is why FORGE re-checks every result with its
separate quadratic-tetrahedron FEA (`forge.topopt.verify`).
"""
from __future__ import annotations

import base64
import math
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import LinearOperator, cg, splu

from . import amfilter
from .mma import mma_step
from .multigrid import BlockPattern, Multigrid

# local corner offsets of a hexahedron, in the order of its shape functions
HEX = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.int64)


# A p-norm only approximates the largest stress, and its rescaling factor lags the design by an
# iteration, so a run counts as meeting its stress limit within this relative tolerance.
STRESS_MET_TOL = 0.02


class TopoptError(ValueError):
    """An ill-posed optimisation problem; the message is user-facing."""


class Cancelled(Exception):
    """Raised when the caller's cancel flag is set between iterations."""


def hex_stiffness(nu: float, h: float = 1.0, E: float = 1.0) -> np.ndarray:
    """24×24 stiffness matrix of a cubic 8-node trilinear element of side h, by 2×2×2 Gauss
    quadrature (exact for this element). Dof order: (node 0: x, y, z), (node 1: x, y, z), …"""
    lam = E * nu / ((1 + nu) * (1 - 2 * nu))
    mu = E / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[np.arange(3), np.arange(3)] += 2 * mu
    D[np.arange(3, 6), np.arange(3, 6)] = mu
    s = 2.0 * HEX - 1.0  # natural coordinates of the corners, ±1
    g = 1.0 / math.sqrt(3.0)
    K = np.zeros((24, 24))
    for xi in (-g, g):
        for eta in (-g, g):
            for zeta in (-g, g):
                fx, fy, fz = 1 + xi * s[:, 0], 1 + eta * s[:, 1], 1 + zeta * s[:, 2]
                dN = np.stack([s[:, 0] * fy * fz, fx * s[:, 1] * fz, fx * fy * s[:, 2]], axis=1) / 8.0
                dN *= 2.0 / h  # Jacobian of a cube: x = h/2·ξ
                B = np.zeros((6, 24))
                B[0, 0::3] = dN[:, 0]
                B[1, 1::3] = dN[:, 1]
                B[2, 2::3] = dN[:, 2]
                B[3, 0::3], B[3, 1::3] = dN[:, 1], dN[:, 0]  # γxy
                B[4, 1::3], B[4, 2::3] = dN[:, 2], dN[:, 1]  # γyz
                B[5, 0::3], B[5, 2::3] = dN[:, 2], dN[:, 0]  # γzx
                K += B.T @ D @ B * (h / 2.0) ** 3
    return 0.5 * (K + K.T)


def stress_matrix(nu: float, h: float = 1.0) -> np.ndarray:
    """24×24 matrix M with σ_vm² = E²·uᵀMu: the von Mises stress at the centre of a cubic
    trilinear element of side h, for unit modulus (same dof order as `hex_stiffness`)."""
    lam = nu / ((1 + nu) * (1 - 2 * nu))
    mu = 1.0 / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[np.arange(3), np.arange(3)] += 2 * mu
    D[np.arange(3, 6), np.arange(3, 6)] = mu
    dN = (2.0 * HEX - 1.0) / (4.0 * h)  # shape-function gradients at the centre
    B = np.zeros((6, 24))
    B[0, 0::3] = dN[:, 0]
    B[1, 1::3] = dN[:, 1]
    B[2, 2::3] = dN[:, 2]
    B[3, 0::3], B[3, 1::3] = dN[:, 1], dN[:, 0]
    B[4, 1::3], B[4, 2::3] = dN[:, 2], dN[:, 1]
    B[5, 0::3], B[5, 2::3] = dN[:, 2], dN[:, 0]
    V = np.zeros((6, 6))  # σ_vm² = σᵀVσ for σ = (xx, yy, zz, xy, yz, zx)
    V[:3, :3] = -0.5
    V[np.arange(3), np.arange(3)] = 1.0
    V[np.arange(3, 6), np.arange(3, 6)] = 3.0
    M = B.T @ D @ V @ D @ B
    return 0.5 * (M + M.T)


def node_id(shape: tuple[int, int, int], i, j, k):
    """Global index of grid node (i, j, k) (arrays allowed)."""
    return (np.asarray(i) * (shape[1] + 1) + np.asarray(j)) * (shape[2] + 1) + np.asarray(k)


def node_coords(shape: tuple[int, int, int], h: float, origin=(0.0, 0.0, 0.0)) -> np.ndarray:
    """(n_nodes, 3) coordinates of every grid node, in node-index order."""
    nx, ny, nz = shape
    g = np.stack(np.meshgrid(np.arange(nx + 1), np.arange(ny + 1), np.arange(nz + 1), indexing="ij"), axis=-1)
    return g.reshape(-1, 3) * float(h) + np.asarray(origin, dtype=float)


@dataclass
class LoadCase:
    """Nodal forces (N) on grid nodes; `weight` scales this case's compliance in the objective."""
    nodes: np.ndarray  # (m,) global node ids
    forces: np.ndarray  # (m, 3)
    weight: float = 1.0


@dataclass
class Problem:
    shape: tuple[int, int, int]  # voxels along x, y, z
    h: float  # voxel edge, mm
    E: float  # Young's modulus, MPa
    nu: float
    fixed: np.ndarray  # (n_nodes, 3) bool — which displacement components are held at zero
    loads: list[LoadCase]
    volfrac: float  # target mean physical density over the design domain
    rmin: float  # filter radius, mm
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    domain: np.ndarray | None = None  # (nx, ny, nz) bool — voxels that may hold material (None = all)
    solid: np.ndarray | None = None  # always ρ = 1
    void: np.ndarray | None = None  # always ρ = 0
    # the keep-outs the user drew, among `void` (which also holds the bolt bores of a bounding-box domain):
    # the delivered mesh keeps these empty as well (`reconstruct`). None = all of `void`
    keep_out: np.ndarray | None = None
    penal: float = 3.0
    e_min_ratio: float = 1e-9
    move: float = 0.2
    move_min: float = 0.01  # floor of the adaptive per-voxel move limit
    eta: float = 0.5  # projection threshold
    betas: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0)
    stage_iters: tuple[int, ...] | int = 25  # iteration cap per β stage (one number = every stage)
    max_iter: int = 120
    tol: float = 0.01  # stop when max |Δρ| < tol at the final β
    min_stage_iters: int = 3
    # A run that reaches its iteration cap is reported as *settled* (not as converged) when, over
    # the last `settle_window` iterations of the final β stage, the compliance changed by less
    # than `settle_compliance` (relative) and fewer than `settle_moving` of the voxels changed
    # by more than `tol` in any one of them. Report only: it never stops a run.
    settle_window: int = 10
    settle_compliance: float = 5e-3
    settle_moving: float = 5e-3
    snapshot_every: int = 2
    linear_solver: str = "auto"  # auto (direct when small, else mg) | direct | mg | amg
    cg_rtol: float = 1e-6  # during the iterations; the final analysis always uses ≤ 1e-8
    amg_rebuild: int = 5  # linear_solver="amg" only: reuse the hierarchy for at most n solves
    # print direction ("+z", "-x", …) for the overhang filter: the design must be printable layer
    # by layer without supports, the grid's first layer in that direction on the build plate
    overhang: str | None = None
    update: str = "oc"  # "oc" (optimality criteria, the default) or "mma" (method of moving asymptotes)
    # Stress constraint (off when None): limit, in MPa, on the aggregated von Mises stress. The
    # aggregate is a p-norm over the counted elements of the relaxed centre stress η(ρ)·σ(E, u),
    # rescaled every iteration to the `stress_quantile` of the solid voxels' stress (1.0 = the
    # largest counted one). See `Simp.stress` and `optimize`.
    stress_limit: float | None = None
    stress_p: float = 8.0  # p-norm exponent
    stress_q: float = 0.5  # stress relaxation exponent: η(ρ) ≈ ρ^q
    stress_quantile: float = 1.0
    stress_exclude: np.ndarray | None = None  # (nx, ny, nz) bool — voxels left out of the p-norm
    stress_damping: float = 0.5  # weight of the newest measurement in the rescaling factor
    stress_move: float = 0.1  # move limit of the stress-constrained (MMA) update
    # index of the β stage at which the stress constraint switches on; the stages before it are
    # plain stiffness optimisation (negative = counted from the last stage)
    stress_stage: int = -2
    meta: dict = field(default_factory=dict)

    @property
    def n_nodes(self) -> int:
        return (self.shape[0] + 1) * (self.shape[1] + 1) * (self.shape[2] + 1)

    def nodes_xyz(self) -> np.ndarray:
        return node_coords(self.shape, self.h, self.origin)


def b64_u8(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype=np.uint8).tobytes()).decode()


class Simp:
    """Precomputes everything that doesn't change between iterations (sparsity pattern, filter,
    near-nullspace) and exposes the pieces the optimiser and the tests need."""

    DIRECT_MAX_DOFS = 3000
    AMG: dict = {"strength": "symmetric", "smooth": ("jacobi", {"omega": 4.0 / 3.0})}

    def __init__(self, prob: Problem):
        self.p = prob
        nx, ny, nz = prob.shape
        if min(nx, ny, nz) < 1:
            raise TopoptError("The voxel grid needs at least one element in every direction.")
        dom = np.ones(prob.shape, bool) if prob.domain is None else np.asarray(prob.domain, bool)
        if dom.shape != tuple(prob.shape):
            raise TopoptError("The design-domain mask doesn't match the grid.")
        self.act = np.flatnonzero(dom.ravel())  # active (in-domain) element ids
        n = self.n = len(self.act)
        if n == 0:
            raise TopoptError("The design domain is empty.")
        ei, ej, ek = np.unravel_index(self.act, prob.shape)
        off = node_id(prob.shape, HEX[:, 0], HEX[:, 1], HEX[:, 2])
        self.en = node_id(prob.shape, ei, ej, ek)[:, None] + off[None, :]  # (n, 8) global node ids

        fixed = np.asarray(prob.fixed, bool)
        if fixed.shape != (prob.n_nodes, 3):
            raise TopoptError("`fixed` must have one row of three flags per grid node.")
        used = np.zeros(prob.n_nodes, bool)
        used[self.en.ravel()] = True
        keep = used & ~fixed.all(axis=1)  # nodes that stay in the linear system
        if not (used & fixed.any(axis=1)).any():
            raise TopoptError("No support touches the design domain — the part would be free to move.")
        self.free_nodes = np.flatnonzero(keep)
        nf = self.nf = len(self.free_nodes)
        if nf == 0:
            raise TopoptError("Every node of the design domain is fixed.")
        rn = -np.ones(prob.n_nodes, np.int64)
        rn[self.free_nodes] = np.arange(nf)
        self.ern = rn[self.en]  # (n, 8) reduced node ids, −1 = fully fixed
        self.ndof = 3 * nf
        self.pfix = fixed[self.free_nodes]  # (nf, 3) partially fixed components of kept nodes
        self.has_pfix = bool(self.pfix.any())

        self.KE = hex_stiffness(prob.nu, prob.h, 1.0)  # for E = 1; scaled per element
        self.SM = stress_matrix(prob.nu, prob.h)  # von Mises² at the element centre, for E = 1
        self.swt = np.ones(n)  # 1 = counted in the stress aggregate
        if prob.stress_exclude is not None:
            self.swt[np.asarray(prob.stress_exclude, bool).ravel()[self.act]] = 0.0
        self._pattern()
        self._filter()

        # passive regions
        self.solid = (np.zeros(n, bool) if prob.solid is None else np.asarray(prob.solid, bool).ravel()[self.act])
        self.void = (np.zeros(n, bool) if prob.void is None else np.asarray(prob.void, bool).ravel()[self.act])
        self.void &= ~self.solid  # a kept region wins over a keep-out
        self.passive = self.solid | self.void
        self.design = ~self.passive
        if not self.design.any():
            raise TopoptError("Nothing is left to optimise: every voxel is a keep or keep-out region.")
        self.am = prob.overhang
        if self.am is not None:
            if self.am not in amfilter.DIRECTIONS:
                raise TopoptError("The print direction must be one of " + ", ".join(amfilter.DIRECTIONS) + ".")
            fixed = np.ones(int(np.prod(prob.shape)), bool)  # outside the domain, kept or kept out
            fixed[self.act] = self.passive
            self._am_fixed = np.ascontiguousarray(amfilter.oriented(fixed.reshape(prob.shape), self.am))

        # loads → reduced right-hand sides
        if not prob.loads:
            raise TopoptError("Add at least one load case.")
        self.F = np.zeros((self.ndof, len(prob.loads)))
        self.weights = np.array([float(lc.weight) for lc in prob.loads])
        for c, lc in enumerate(prob.loads):
            nodes = np.asarray(lc.nodes, np.int64).ravel()
            forces = np.asarray(lc.forces, float).reshape(-1, 3)
            r = rn[nodes]
            ok = r >= 0
            for a in range(3):
                np.add.at(self.F[:, c], 3 * r[ok] + a, forces[ok, a])
            if self.has_pfix:
                self.F[self.pfix.ravel(), c] = 0.0
            if not np.any(self.F[:, c]):
                raise TopoptError("A load case puts no force on the free part of the design domain.")

        # rigid-body modes of the free nodes: the AMG near-nullspace
        X = prob.nodes_xyz()[self.free_nodes]
        self.X = X
        Xc = X - X.mean(axis=0)
        B = np.zeros((self.ndof, 6))
        for a in range(3):
            B[a::3, a] = 1.0
        B[0::3, 3], B[1::3, 3] = -Xc[:, 1], Xc[:, 0]
        B[1::3, 4], B[2::3, 4] = -Xc[:, 2], Xc[:, 1]
        B[0::3, 5], B[2::3, 5] = Xc[:, 2], -Xc[:, 0]
        if self.has_pfix:
            B[self.pfix.ravel()] = 0.0
        self.B = B

        if prob.linear_solver not in ("auto", "direct", "mg", "amg"):
            raise TopoptError("linear_solver must be auto, direct, mg or amg.")
        self.method = (prob.linear_solver if prob.linear_solver != "auto"
                       else "direct" if self.ndof <= self.DIRECT_MAX_DOFS else "mg")
        self.direct = self.method == "direct"
        self.solver_name = {"direct": "direct", "mg": "mg-cg", "amg": "amg-cg"}[self.method]
        self._mg = None
        self._ml = None
        self._ml_age = 0
        self._fresh_its = 50
        self.U = np.zeros_like(self.F)  # warm start
        self.timing = {"assemble": 0.0, "amg_setup": 0.0, "solve": 0.0, "update": 0.0, "cg_iters": 0, "solves": 0}

    # ------------------------------------------------------------------ assembly
    def _pattern(self) -> None:
        """Node-level (3×3 block) sparsity pattern of the reduced stiffness matrix, built once."""
        self.pat = BlockPattern(self.ern, self.nf)
        self.nblk = self.pat.nblk
        if self.has_pfix:  # entries on a held component's row or column are removed
            self._pmask = ~(self.pfix[self.pat.rows][:, :, None] | self.pfix[self.pat.indices][:, None, :])

    def assemble(self, Ee: np.ndarray) -> sparse.bsr_matrix:
        """Reduced stiffness matrix for element moduli Ee (n,), as BSR with 3×3 blocks."""
        t = time.perf_counter()
        data = self.pat.scaled(Ee, self.KE)
        if self.has_pfix:
            data *= self._pmask
            diag = self.pat.diag
            scale = float(np.abs(np.einsum("kii->ki", data[diag])).mean()) or 1.0
            ii, aa = np.nonzero(self.pfix)
            data[diag[ii], aa, aa] = scale
        K = self.pat.matrix(data)
        self.timing["assemble"] += time.perf_counter() - t
        return K

    # ------------------------------------------------------------------ filter / projection
    def _filter(self) -> None:
        """Density filter x̃ = H x / Σ H: linear hat weights max(0, r − dist) between the centres
        of in-domain voxels."""
        p = self.p
        r = max(float(p.rmin) / p.h, 1.0)  # in voxels; r ≤ 1 leaves only the voxel itself
        self.rmin_vox = r
        nx, ny, nz = p.shape
        aid = -np.ones(p.shape, np.int64)
        aid.ravel()[self.act] = np.arange(self.n)
        m = int(math.floor(r))
        rows, cols, vals = [], [], []
        for di in range(-m, m + 1):
            for dj in range(-m, m + 1):
                for dk in range(-m, m + 1):
                    w = r - math.sqrt(di * di + dj * dj + dk * dk)
                    if w <= 0:
                        continue
                    a = aid[max(0, -di):nx - max(0, di), max(0, -dj):ny - max(0, dj), max(0, -dk):nz - max(0, dk)]
                    b = aid[max(0, di):nx - max(0, -di), max(0, dj):ny - max(0, -dj), max(0, dk):nz - max(0, -dk)]
                    ok = (a >= 0) & (b >= 0)
                    rows.append(a[ok])
                    cols.append(b[ok])
                    vals.append(np.full(int(ok.sum()), w))
        H = sparse.coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                              shape=(self.n, self.n)).tocsr()
        self.Hs = np.asarray(H.sum(axis=1)).ravel()
        self.H = H
        self.HT = H.T.tocsr()

    def filtered(self, x: np.ndarray) -> np.ndarray:
        return (self.H @ x) / self.Hs

    def project(self, xt: np.ndarray, beta: float) -> np.ndarray:
        eta = self.p.eta
        return (math.tanh(beta * eta) + np.tanh(beta * (xt - eta))) / (math.tanh(beta * eta) + math.tanh(beta * (1 - eta)))

    def dproject(self, xt: np.ndarray, beta: float) -> np.ndarray:
        eta = self.p.eta
        return beta * (1 - np.tanh(beta * (xt - eta)) ** 2) / (math.tanh(beta * eta) + math.tanh(beta * (1 - eta)))

    def _printed(self, xb: np.ndarray):
        """Overhang filter on projected densities xb (active voxels): (printed densities, cache)."""
        g = np.zeros(int(np.prod(self.p.shape)))
        g[self.act] = xb
        xi, cache = amfilter.forward(np.ascontiguousarray(amfilter.oriented(g.reshape(self.p.shape), self.am)),
                                     self._am_fixed)
        return amfilter.oriented(xi, self.am, inverse=True).ravel()[self.act], cache

    def _printed_adjoint(self, d_rho: np.ndarray, cache: dict) -> np.ndarray:
        """∂/∂xb from ∂/∂(printed density), on the active voxels."""
        g = np.zeros(int(np.prod(self.p.shape)))
        g[self.act] = d_rho
        d = amfilter.adjoint(np.ascontiguousarray(amfilter.oriented(g.reshape(self.p.shape), self.am)), cache)
        return amfilter.oriented(d, self.am, inverse=True).ravel()[self.act]

    def physical(self, x: np.ndarray, beta: float) -> np.ndarray:
        """Design variables → physical densities (filter, projection, passive regions, and the
        overhang filter when a print direction is set)."""
        rho = self.project(self.filtered(x), beta)
        rho[self.solid] = 1.0
        rho[self.void] = 0.0
        if self.am is not None:
            rho = self._printed(rho)[0]
        return rho

    # ------------------------------------------------------------------ linear solve
    def moduli(self, rho: np.ndarray) -> np.ndarray:
        p = self.p
        emin = p.e_min_ratio * p.E
        return emin + rho ** p.penal * (p.E - emin)

    def solve(self, rho: np.ndarray, rebuild: bool | None = None, rtol: float | None = None) -> np.ndarray:
        """Displacements (ndof, n_cases) for physical densities rho."""
        Ee = self.moduli(rho)
        K = self.assemble(Ee)
        self.timing["solves"] += 1
        rtol = self.p.cg_rtol if rtol is None else rtol
        if self.method == "direct":
            t = time.perf_counter()
            lu = splu(K.tocsc())
            self._ops = ("direct", lu, None)
            self.U = lu.solve(self.F)
            self.timing["solve"] += time.perf_counter() - t
            return self.U
        if self.method == "mg":
            return self._solve_mg(Ee, K, rtol)
        return self._solve_amg(K, rebuild, rtol)

    def _cg(self, K, M, U: np.ndarray, cases, rtol: float, maxiter: int) -> tuple[list[int], int]:
        """Warm-started preconditioned CG for the given load cases; U is updated in place.
        Returns (cases that did not converge, most iterations used)."""
        left, worst = [], 0
        for c in cases:
            its = [0]

            def count(_x, its=its):
                its[0] += 1

            sol, info = cg(K, self.F[:, c], x0=U[:, c], rtol=rtol, maxiter=maxiter, M=M, callback=count)
            self.timing["cg_iters"] += its[0]
            worst = max(worst, its[0])
            U[:, c] = sol
            if info != 0:
                left.append(c)
        return left, worst

    def _solve_mg(self, Ee: np.ndarray, K, rtol: float) -> np.ndarray:
        """CG preconditioned by a geometric-multigrid V-cycle whose coarse operators are rebuilt
        exactly for the current densities (cheap: see multigrid.py)."""
        t = time.perf_counter()
        if self._mg is None:
            self._mg = Multigrid(self.p.shape, self.act, self.ern, self.free_nodes, self.pfix, self.KE)
        self._mg.setup(Ee, K, self.pat.diag)
        self.timing["mg_setup"] = self.timing.get("mg_setup", 0.0) + time.perf_counter() - t
        t = time.perf_counter()
        U = self.U.copy()
        M = LinearOperator(K.shape, matvec=self._mg.apply, dtype=float)
        A = LinearOperator(K.shape, matvec=self._mg.mv0, dtype=float)  # threaded above ~20k unknowns
        left, _ = self._cg(A, M, U, range(self.F.shape[1]), rtol, 1500)
        self._ops = ("cg", A, M)
        self.timing["solve"] += time.perf_counter() - t
        if left:
            raise TopoptError("The linear solver did not converge on this problem — try a coarser "
                              "resolution or a larger minimum member size.")
        self.U = U
        return U

    def _solve_amg(self, K, rebuild: bool | None, rtol: float) -> np.ndarray:
        """CG preconditioned by smoothed-aggregation AMG (pyamg). The hierarchy of an earlier
        density field is still a symmetric positive-definite preconditioner, just a weaker one:
        reuse it while CG stays within a budget tied to what a fresh hierarchy needed, rebuild
        when it doesn't (or after `amg_rebuild` uses). Kept as a cross-check of the multigrid."""
        fresh = bool(rebuild) or self._ml is None or self._ml_age >= self.p.amg_rebuild
        U = self.U.copy()
        todo = list(range(self.F.shape[1]))
        for _attempt in range(2):
            if fresh:
                self._build_amg(K)
            budget = 800 if fresh else max(12, int(1.6 * self._fresh_its) + 4)
            t = time.perf_counter()
            left, worst = self._cg(K, self._M, U, todo, rtol, budget)
            self.timing["solve"] += time.perf_counter() - t
            if fresh:
                self._fresh_its = worst
            if not left:
                break
            if fresh:  # a fresh hierarchy still didn't converge
                raise TopoptError("The linear solver did not converge on this problem — try a coarser "
                                  "resolution or a larger minimum member size.")
            todo, fresh = left, True
        self._ml_age += 1
        self._ops = ("cg", K, self._M)
        self.U = U
        return U

    def solve_rhs(self, R: np.ndarray, x0: np.ndarray | None = None, rtol: float | None = None) -> np.ndarray:
        """K⁻¹R for further right-hand sides R (ndof, k), with the stiffness matrix of the last
        `solve` (its factorisation or its preconditioner is reused)."""
        kind, A, M = self._ops
        t = time.perf_counter()
        if kind == "direct":
            out = A.solve(R)
        else:
            rtol = self.p.cg_rtol if rtol is None else rtol
            out = np.zeros_like(R) if x0 is None else x0.copy()
            for c in range(R.shape[1]):
                if not np.any(R[:, c]):
                    out[:, c] = 0.0
                    continue
                sol, info = cg(A, R[:, c], x0=out[:, c], rtol=rtol, maxiter=1500, M=M)
                self.timing["cg_iters_adjoint"] = self.timing.get("cg_iters_adjoint", 0) + 1
                if info != 0:
                    raise TopoptError("The linear solver did not converge on the stress sensitivity — try a "
                                      "coarser resolution or a larger minimum member size.")
                out[:, c] = sol
        self.timing["solve_adjoint"] = self.timing.get("solve_adjoint", 0.0) + time.perf_counter() - t
        return out

    def _build_amg(self, K) -> None:
        import pyamg

        t = time.perf_counter()
        self._ml = pyamg.smoothed_aggregation_solver(K, B=self.B, max_coarse=400, **self.AMG)
        self._M = self._ml.aspreconditioner(cycle="V")
        self._ml_age = 0
        self.timing["amg_setup"] += time.perf_counter() - t
        self.timing["amg_builds"] = self.timing.get("amg_builds", 0) + 1

    # ------------------------------------------------------------------ objective
    def element_energy(self, U: np.ndarray) -> np.ndarray:
        """Σ_cases w·uᵉᵀ K₀ uᵉ per element (strain energy density for E = 1, ×2)."""
        Uf = np.zeros((self.nf + 1, 3))
        ce = np.zeros(self.n)
        for c in range(U.shape[1]):
            Uf[:-1] = U[:, c].reshape(-1, 3)  # index −1 → the appended zero row (fixed nodes)
            ue = Uf[self.ern].reshape(self.n, 24)
            ce += self.weights[c] * np.einsum("ei,ei->e", ue @ self.KE, ue)
        return ce

    def compliance(self, x: np.ndarray, beta: float, grad: bool = True):
        """Weighted compliance c = Σ w fᵀu and, if asked, dc/dx and d(mean ρ)/dx through the
        projection and the filter. Returns (c, dc, dv, rho)."""
        p = self.p
        xt = self.filtered(x)
        rho = self.project(xt, beta)
        rho[self.solid] = 1.0
        rho[self.void] = 0.0
        cache = None
        if self.am is not None:
            rho, cache = self._printed(rho)
        U = self.solve(rho)
        c = float(np.sum(self.weights * np.einsum("ic,ic->c", self.F, U)))
        if not grad:
            return c, None, None, rho
        ce = self.element_energy(U)
        emin = p.e_min_ratio * p.E
        dc_rho = -p.penal * rho ** (p.penal - 1) * (p.E - emin) * ce
        dv_rho = np.full(self.n, 1.0 / self.n)
        if cache is not None:  # back through the overhang filter
            dc_rho = self._printed_adjoint(dc_rho, cache)
            dv_rho = self._printed_adjoint(dv_rho, cache)
        dpr = self.dproject(xt, beta)
        dpr[self.passive] = 0.0  # passive densities don't depend on x
        dc = self.HT @ (dc_rho * dpr / self.Hs)
        dv = self.HT @ (dv_rho * dpr / self.Hs)
        return c, dc, dv, rho

    # ------------------------------------------------------------------ stress
    STRESS_EPS = 1e-3

    def stress_eta(self, rho: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Stress relaxation η(ρ) = ((ρ+ε)^q − ε^q) / ((1+ε)^q − ε^q) and dη/dρ. It is ρ^q
        (Le, Norato, Bruns, Ha & Tortorelli, Struct. Multidisc. Optim. 41, 2010) made smooth at
        ρ = 0: η(0) = 0, η(1) = 1 and the slope at 0 is finite. With q < 1 a grey voxel reports
        more stress than its SIMP stiffness carries, so the optimiser can't hide stress in
        low-density material, and an empty voxel (whose strain can be enormous) reports none."""
        q, e = self.p.stress_q, self.STRESS_EPS
        k = (1 + e) ** q - e ** q
        return ((rho + e) ** q - e ** q) / k, q * (rho + e) ** (q - 1) / k

    def _ue(self, u: np.ndarray) -> np.ndarray:
        Uf = np.zeros((self.nf + 1, 3))
        Uf[:-1] = u.reshape(-1, 3)
        return Uf[self.ern].reshape(self.n, 24)

    def solid_stress(self, U: np.ndarray) -> np.ndarray:
        """(n, n_cases): von Mises stress at each element's centre for the solid material's
        modulus E and the displacements U (MPa)."""
        out = np.empty((self.n, U.shape[1]))
        for c in range(U.shape[1]):
            ue = self._ue(U[:, c])
            out[:, c] = self.p.E * np.sqrt(np.maximum(np.einsum("ei,ei->e", ue @ self.SM, ue), 0.0))
        return out

    def stress(self, rho: np.ndarray, U: np.ndarray, grad: bool = True):
        """The aggregated stress and its sensitivity to the physical densities.

        s_ec = η(ρ_e)·σ_vm(E, u_ec) is the relaxed stress of element e in load case c, and
        pn = (Σ_c Σ_e w_e s_ec^P)^(1/P) its p-norm over the counted elements (w_e = 1), a smooth
        upper bound of the largest one. Returns (pn, dpn/dρ, σ) with σ = σ_vm(E, u), the
        solid-material stress, of shape (n, n_cases).

        The sensitivity has an explicit part, ∂pn/∂s·dη/dρ·σ, and an implicit one through the
        displacements: with the adjoint K λ_c = ∂pn/∂u_c, dpn/dρ_e = −Σ_c λ_ecᵀ (dK_e/dρ_e) u_ec.
        One extra linear solve per load case, with the stiffness matrix of the last `solve`."""
        p = self.p
        P = float(p.stress_p)
        eta, deta = self.stress_eta(rho)
        sig = self.solid_stress(U)
        s = eta[:, None] * sig
        w = self.swt
        smax = float((s * w[:, None]).max())
        if smax <= 0:
            return 0.0, np.zeros(self.n), sig
        r = (s / smax) ** P * w[:, None]
        tot = float(r.sum())
        pn = smax * tot ** (1.0 / P)
        if not grad:
            return pn, None, sig
        # ∂pn/∂s_ec = w (s/pn)^(P−1)
        dpn_ds = w[:, None] * (s / pn) ** (P - 1)
        d_rho = (dpn_ds * sig).sum(axis=1) * deta
        R = np.zeros((self.ndof, U.shape[1]))
        ues = []
        for c in range(U.shape[1]):
            ue = self._ue(U[:, c])
            ues.append(ue)
            # ∂s/∂u_e = η E² (M u_e) / σ
            coef = np.where(sig[:, c] > 0, dpn_ds[:, c] * eta * p.E ** 2 / np.maximum(sig[:, c], 1e-300), 0.0)
            fe = (ue @ self.SM) * coef[:, None]  # (n, 24)
            node = self.ern.ravel()
            ok = node >= 0
            fe3 = fe.reshape(-1, 3)
            for a in range(3):
                np.add.at(R[:, c], 3 * node[ok] + a, fe3[ok, a])
        if self.has_pfix:
            R[self.pfix.ravel()] = 0.0
        lam = self.solve_rhs(R, x0=getattr(self, "_adj", None))
        self._adj = lam
        emin = p.e_min_ratio * p.E
        dE = p.penal * rho ** (p.penal - 1) * (p.E - emin)
        for c in range(U.shape[1]):
            le = self._ue(lam[:, c])
            d_rho -= dE * np.einsum("ei,ei->e", le @ self.KE, ues[c])
        return pn, d_rho, sig

    def stress_stat(self, rho: np.ndarray, s: np.ndarray, solid_only: bool = False) -> float:
        """The stress figure the limit applies to, from the per-voxel stress `s` (n, n_cases),
        each voxel with its worst load case.

        During the optimisation (`solid_only=False`, `s` the relaxed stress): the largest value
        over the counted voxels when `stress_quantile` is 1 — the quantity the p-norm bounds — or
        else the `stress_quantile` of all voxels weighted by their density, which changes
        continuously with the design. For the finished design (`solid_only=True`, `s` the
        solid-material stress): the same figure over the voxels above the threshold ρ > 0.5,
        each counted as full material — how the meshed result is judged."""
        worst = s.max(axis=1)
        q = float(self.p.stress_quantile)
        if solid_only:
            solid = rho > 0.5
            if not solid.any():
                solid = np.ones(self.n, bool)
            if q >= 1.0:
                sel = solid & (self.swt > 0)
                return float(worst[sel].max()) if sel.any() else float((worst * self.swt).max())
            return float(np.quantile(worst[solid], q))
        if q >= 1.0:
            return float((worst * self.swt).max())
        order = np.argsort(worst, kind="stable")
        cum = np.cumsum(rho[order])
        if cum[-1] <= 0:
            return float(worst.max())
        return float(worst[order[min(int(np.searchsorted(cum, q * cum[-1])), self.n - 1)]])

    def responses(self, x: np.ndarray, beta: float):
        """Compliance, mean density and aggregated stress of the design x, with their gradients
        with respect to x (through the overhang filter, the projection and the density filter).
        Returns {c, dc, v, dv, pn, dpn, rho, sig}."""
        p = self.p
        xt = self.filtered(x)
        rho = self.project(xt, beta)
        rho[self.solid] = 1.0
        rho[self.void] = 0.0
        cache = None
        if self.am is not None:
            rho, cache = self._printed(rho)
        U = self.solve(rho)
        c = float(np.sum(self.weights * np.einsum("ic,ic->c", self.F, U)))
        emin = p.e_min_ratio * p.E
        dc_rho = -p.penal * rho ** (p.penal - 1) * (p.E - emin) * self.element_energy(U)
        dv_rho = np.full(self.n, 1.0 / self.n)
        pn, dpn_rho, sig = self.stress(rho, U)
        dpr = self.dproject(xt, beta)
        dpr[self.passive] = 0.0

        def to_x(d_rho: np.ndarray) -> np.ndarray:
            if cache is not None:
                d_rho = self._printed_adjoint(d_rho, cache)
            return self.HT @ (d_rho * dpr / self.Hs)

        return {"c": c, "dc": to_x(dc_rho), "v": float(rho.mean()), "dv": to_x(dv_rho), "pn": pn,
                "dpn": to_x(dpn_rho), "rho": rho, "sig": sig}

    def oc_update(self, x: np.ndarray, dc: np.ndarray, dv: np.ndarray, beta: float, target: float,
                  move: np.ndarray | float | None = None):
        """Optimality-criteria step: x·√(−dc / (λ dv)) within the move limit, with λ bisected
        (in log space) until the *physical* volume fraction meets the target."""
        d = self.design
        ratio = np.zeros(self.n)
        ok = d & (dv > 1e-30)
        ratio[ok] = np.maximum(-dc[ok], 0.0) / dv[ok]
        rmax = float(ratio.max())
        move = self.p.move if move is None else move
        lo_x, hi_x = np.maximum(x - move, 0.0), np.minimum(x + move, 1.0)

        def step(lam: float):
            xn = np.clip(x * np.sqrt(ratio / lam), lo_x, hi_x)
            xn[~d] = x[~d]
            rho = self.physical(xn, beta)
            return xn, rho

        if rmax <= 0:  # no sensitivity anywhere (unloaded): nothing to do
            return x.copy(), self.physical(x, beta)
        lo, hi = rmax * 1e-12, rmax * 1e6
        xn, rho = step(math.sqrt(lo * hi))
        for _ in range(80):
            lam = math.sqrt(lo * hi)
            xn, rho = step(lam)
            v = rho.mean()
            if abs(v - target) < 1e-7:
                break
            if v > target:
                lo = lam
            else:
                hi = lam
            if hi / lo < 1 + 1e-12:
                break
        return xn, rho

    def mma_update(self, x: np.ndarray, c: float, dc: np.ndarray, dv: np.ndarray, vol: float, target: float,
                   state: dict) -> np.ndarray:
        """One step of the method of moving asymptotes (Svanberg, Int. J. Numer. Meth. Engng 24,
        1987) for min c(x) subject to mean ρ(x) ≤ target: the compliance and the volume are
        replaced by convex, separable approximations with poles at moving asymptotes L < x < U,
        and that sub-problem is solved exactly through its dual — with a single constraint, a
        bisection on one multiplier. Unlike the OC step, the *linearised* volume is enforced, so
        the true volume approaches the target over the iterations instead of matching it each time."""
        d = self.design
        n = self.n
        move = self.p.move
        if "scale" not in state:  # objective scaled to O(1), once
            state["scale"] = max(abs(c), 1e-30)
            state["s"] = np.full(n, 0.5)  # asymptote distance, as a fraction of the variable's range
        f0 = dc / state["scale"]
        f1 = dv.copy()
        g = vol - target
        s_ = state["s"]
        if "x1" in state and "x2" in state:  # oscillating variables pull their asymptotes in
            osc = (x - state["x1"]) * (state["x1"] - state["x2"])
            s_ = np.clip(np.where(osc < 0, 0.7 * s_, np.where(osc > 0, 1.2 * s_, s_)), 0.01, 10.0)
            state["s"] = s_
        L, U = x - s_, x + s_
        lo = np.maximum.reduce([np.zeros(n), L + 0.1 * (x - L), x - move])
        hi = np.minimum.reduce([np.ones(n), U - 0.1 * (U - x), x + move])
        eps = 1e-5
        ux2, xl2 = (U - x) ** 2, (x - L) ** 2

        def pq(df):
            pos, neg = np.maximum(df, 0.0), np.maximum(-df, 0.0)
            reg = 1e-3 * (pos + neg) + eps / (U - L)
            return ux2 * (1.001 * pos + reg), xl2 * (1.001 * neg + reg)

        p0, q0 = pq(f0)
        p1, q1 = pq(f1)
        b = float((p1[d] / (U - x)[d] + q1[d] / (x - L)[d]).sum()) - g  # approx(x_k) − g(x_k)

        def sub(lam: float) -> np.ndarray:
            sp, sq = np.sqrt(p0 + lam * p1), np.sqrt(q0 + lam * q1)
            return np.clip((L * sp + U * sq) / (sp + sq), lo, hi)

        def con(xn: np.ndarray) -> float:
            return float((p1[d] / (U - xn)[d] + q1[d] / (xn - L)[d]).sum()) - b

        xn = sub(0.0)
        if con(xn) > 0:  # the constraint is active: bisect its multiplier (the approximation is monotone in λ)
            a, z = 0.0, 1.0
            while con(sub(z)) > 0 and z < 1e12:
                a, z = z, 10 * z
            for _ in range(60):
                mid = 0.5 * (a + z)
                if con(sub(mid)) > 0:
                    a = mid
                else:
                    z = mid
            xn = sub(z)
        xn[~d] = x[~d]
        state["x2"], state["x1"] = state.get("x1"), x.copy()
        if state["x2"] is None:
            del state["x2"]
        return xn

    def initial(self) -> np.ndarray:
        """Uniform start that puts the target volume in the design voxels."""
        p = self.p
        nd = int(self.design.sum())
        x0 = (p.volfrac * self.n - self.solid.sum()) / nd
        if x0 <= 0.02:
            raise TopoptError("The mass target is at or below what the kept regions (supports, load faces, holes) "
                              "already weigh — raise the target.")
        if x0 > 1:
            raise TopoptError("The mass target is more than the design domain can hold.")
        x = np.full(self.n, x0)
        x[self.solid] = 1.0
        x[self.void] = 0.0
        return x

    # ------------------------------------------------------------------ helpers for callers
    def grid(self, values: np.ndarray, fill: float = 0.0) -> np.ndarray:
        """Per-active-element values → full (nx, ny, nz) array."""
        g = np.full(int(np.prod(self.p.shape)), fill, dtype=float)
        g[self.act] = values
        return g.reshape(self.p.shape)

    def nodal(self, U: np.ndarray) -> np.ndarray:
        """Reduced displacement vector → (n_nodes, 3) on the full grid (zero where not solved)."""
        out = np.zeros((self.p.n_nodes, 3))
        out[self.free_nodes] = U.reshape(-1, 3)
        return out


def _snapshot(simp: Simp, rho: np.ndarray, max_voxels: int = 70_000) -> dict:
    g = simp.grid(rho)
    step = 1
    while g.size / step ** 3 > max_voxels:
        step += 1
    if step > 1:  # block-average (crop to a multiple of the step)
        s = [d - d % step for d in g.shape]
        g = g[:s[0], :s[1], :s[2]].reshape(s[0] // step, step, s[1] // step, step, s[2] // step, step).mean(axis=(1, 3, 5))
    return {"shape": list(g.shape), "step": step, "data": b64_u8(np.round(g * 255))}


def _stage_caps(p: Problem) -> list[int]:
    if isinstance(p.stage_iters, int):
        return [p.stage_iters] * len(p.betas)
    caps = list(p.stage_iters)
    return (caps + [caps[-1]] * len(p.betas))[:len(p.betas)]


def optimize(problem: Problem, on_event: Callable[[dict], None] | None = None,
             cancel: Callable[[], bool] | None = None, simp: Simp | None = None) -> dict:
    """Run the optimisation. Emits `start`, one `iter` per iteration
    ({i, compliance, volume_fraction, change, beta, seconds}) and a `density` snapshot every
    `snapshot_every` iterations. Returns the final design and its history."""
    p = problem
    t0 = time.perf_counter()

    def emit(ev: dict) -> None:
        if on_event is not None:
            try:
                on_event(ev)
            except Exception:  # noqa: BLE001 — a lost progress message must never fail the run
                pass

    s = simp or Simp(p)
    x = s.initial()
    emit({"type": "start", "shape": list(p.shape), "voxel_mm": p.h, "elements": s.n, "dofs": s.ndof,
          "volume_fraction": p.volfrac, "rmin_mm": p.rmin, "betas": list(p.betas), "max_iter": p.max_iter,
          "solver": s.solver_name, "load_cases": len(p.loads)})
    history: list[dict] = []
    caps = _stage_caps(p)
    it = 0
    change = 1.0
    # Per-voxel move limits, starting at `move`: a design variable that reverses direction is
    # oscillating, so its limit shrinks (×0.7); one that keeps going gets it back (×1.2). The
    # same idea as MMA's asymptote rule — it stops the two-step flip-flop that plain OC shows
    # once the projection is steep.
    mv = np.full(s.n, float(p.move))
    dx_prev = np.zeros(s.n)
    if p.update not in ("oc", "mma"):
        raise TopoptError("update must be 'oc' or 'mma'.")
    mma: dict = {}
    converged = False
    # Stress-constrained runs: minimise compliance subject to the volume target and to
    # cn·pn ≤ stress_limit, where pn is the p-norm of the relaxed element stresses and cn rescales
    # it to the stress figure the limit is meant for (`Simp.stress_stat`), measured on the current
    # design and damped between iterations (the adaptive correction of Le et al. 2010). Both
    # constraints go to the MMA step; the design variables of passive voxels stay out of it.
    stress_on = p.stress_limit is not None
    if stress_on and not p.stress_limit > 0:
        raise TopoptError("The stress limit must be positive.")
    cn = None
    c_ref = None
    stress_first = None
    stress_stage = p.stress_stage if p.stress_stage >= 0 else max(0, len(p.betas) + p.stress_stage)
    rho = s.physical(x, p.betas[0])
    for si, beta in enumerate(p.betas):
        last = si == len(p.betas) - 1
        for k in range(caps[si]):
            if cancel is not None and cancel():
                raise Cancelled()
            it += 1
            extra = {}
            active = stress_on and si >= stress_stage
            if active:
                stress_first = stress_first or it
                r = s.responses(x, beta)
                c, dc, dv, rho_now = r["c"], r["dc"], r["dv"], r["rho"]
                stat = s.stress_stat(rho_now, s.stress_eta(rho_now)[0][:, None] * r["sig"])
                ratio = stat / r["pn"] if r["pn"] > 0 else 1.0
                cn = ratio if cn is None else p.stress_damping * ratio + (1 - p.stress_damping) * cn
                extra = {"stress": stat, "stress_aggregate": cn * r["pn"]}
            else:
                c, dc, dv, rho_now = s.compliance(x, beta)
            if not math.isfinite(c):
                raise TopoptError("The optimisation diverged (non-finite compliance).")
            tu = time.perf_counter()
            if active:
                c_ref = c_ref or max(abs(c), 1e-30)
                d = s.design
                g = np.array([rho_now.mean() / p.volfrac - 1.0, cn * r["pn"] / p.stress_limit - 1.0])
                dg = np.stack([dv[d] / p.volfrac, cn * r["dpn"][d] / p.stress_limit])
                # the mass target outranks the stress limit when a step can't meet both
                xd, info = mma_step(x[d], dc[d] / c_ref, g, dg, mma, move=p.stress_move, cost=(1e5, 1e3))
                x_new = x.copy()
                x_new[d] = xd
                rho_new = s.physical(x_new, beta)
                dx = x_new - x
            elif p.update == "mma":
                x_new = s.mma_update(x, c, dc, dv, float(rho_now.mean()), p.volfrac, mma)
                rho_new = s.physical(x_new, beta)
                dx = x_new - x
            else:
                x_new, rho_new = s.oc_update(x, dc, dv, beta, p.volfrac, mv)
                dx = x_new - x
                flip = dx * dx_prev
                mv = np.where(flip < 0, np.maximum(mv * 0.7, p.move_min), np.where(flip > 0, np.minimum(mv * 1.2, p.move), mv))
            x, dx_prev = x_new, dx
            s.timing["update"] += time.perf_counter() - tu
            change = float(np.abs(rho_new - rho_now).max())
            rho = rho_new
            moving = int((np.abs(rho_new - rho_now) > p.tol).sum())
            row = {"i": it, "compliance": c, "volume_fraction": float(rho_now.mean()), "change": change, "moving": moving,
                   "beta": float(beta), "seconds": round(time.perf_counter() - t0, 3), **extra}
            history.append(row)
            emit({"type": "iter", **row})
            if p.snapshot_every and (it % p.snapshot_every == 0):
                emit({"type": "density", "i": it, **_snapshot(s, rho)})
            if change < p.tol and k + 1 >= p.min_stage_iters:
                converged = last
                break
            if it >= p.max_iter:
                break
        if it >= p.max_iter:
            break
    # the history's compliances belong to the design *before* each update: analyse the final one
    beta = p.betas[min(si, len(p.betas) - 1)]
    U = s.solve(rho, rebuild=True, rtol=min(p.cg_rtol, 1e-8))
    c_final = float(np.sum(s.weights * np.einsum("ic,ic->c", s.F, U)))
    emit({"type": "density", "i": it, "final": True, **_snapshot(s, rho)})
    gray = float(np.mean(4 * rho[s.design] * (1 - rho[s.design])))
    # How still the design was at the end: the last `settle_window` iterations of the final stage.
    tail = [h for h in history if h["beta"] == float(p.betas[-1])][-(p.settle_window + 1):]
    settle = {"window": p.settle_window, "voxels": s.n, "tol": p.tol, "compliance_change": None, "moving": None,
              "moving_share": None, "settled": bool(converged)}
    if len(tail) == p.settle_window + 1:
        dc_rel = abs(c_final - tail[0]["compliance"]) / abs(c_final)  # tail[0] is the design before the window
        mv = max(h["moving"] for h in tail[1:])
        settle.update(compliance_change=float(dc_rel), moving=int(mv), moving_share=mv / s.n,
                      settled=bool(converged or (dc_rel < p.settle_compliance and mv / s.n < p.settle_moving)))
    stress = None
    if stress_on:  # measured on the final design, not taken from the last iteration
        s_solid = s.solid_stress(U)
        stat = s.stress_stat(rho, s.stress_eta(rho)[0][:, None] * s_solid)
        stress = {"limit_mpa": float(p.stress_limit),
                  # the figure the optimiser constrained: relaxed stress, density-weighted
                  "measured_mpa": stat, "met": bool(stat <= p.stress_limit * (1 + STRESS_MET_TOL)),
                  # the same figure with every voxel above the threshold counted as full material
                  "solid_mpa": s.stress_stat(rho, s_solid, solid_only=True),
                  "quantile": float(p.stress_quantile), "p": float(p.stress_p), "q": float(p.stress_q),
                  "from_iteration": stress_first}
    return {
        "stress": stress,
        "density": s.grid(rho).astype(np.float32),
        "filtered": s.grid(s.filtered(x)).astype(np.float32),
        "displacement": [s.nodal(U[:, c]) for c in range(U.shape[1])],
        "compliance": c_final,
        "compliances": [float(s.F[:, c] @ U[:, c]) for c in range(U.shape[1])],
        "volume_fraction": float(rho.mean()),
        "iterations": it,
        "converged": converged,
        "settle": settle,
        "change": change,
        "beta": float(beta),
        "gray_level": gray,  # 0 = black-and-white, 1 = all ρ = 0.5
        "history": history,
        "elements": s.n,
        "dofs": s.ndof,
        "solver": s.solver_name,
        "timing": {**{k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.timing.items()},
                   "total": round(time.perf_counter() - t0, 3)},
    }


def analyse(problem: Problem, density: np.ndarray | None = None, penalised: bool = True) -> dict:
    """One linear solve for a given density field (default: fully solid). Returns the compliance
    per load case and the nodal displacements — used for validation and for the solver's own
    prediction of a finished design's deflection."""
    s = Simp(problem)
    rho = np.ones(s.n) if density is None else np.asarray(density, float).ravel()[s.act].copy()
    if not penalised:  # treat ρ as a plain stiffness scale (ρ¹)
        rho = rho ** (1.0 / problem.penal)
    U = s.solve(rho)
    return {"compliances": [float(s.F[:, c] @ U[:, c]) for c in range(U.shape[1])],
            "displacement": [s.nodal(U[:, c]) for c in range(U.shape[1])],
            "dofs": s.ndof, "solver": s.solver_name, "timing": dict(s.timing)}
