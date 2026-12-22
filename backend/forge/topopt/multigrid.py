"""Geometric multigrid preconditioner for the voxel elasticity system.

The grid is coarsened 2:1 per level with trilinear interpolation. Coarse operators are exact
Galerkin products PᵀKP, but they are never formed by sparse matrix products: a fine voxel lies
inside exactly one coarse voxel, so each coarse *element* matrix is a sum over its eight
children, Σ E_child · Pcᵀ K₀ Pc, with the eight 24×24 child matrices computed once. Rebuilding
the whole hierarchy for a new density field therefore costs one small dense product and an
assembly an eighth the size of the fine one — which is what makes a fresh, exact hierarchy
affordable in every optimisation iteration (an algebraic-multigrid setup cost more than the
solve itself).

Smoother: one block (3×3 per node) Gauss–Seidel sweep, forward before and backward after the
coarse correction, so the V-cycle is a symmetric positive-definite preconditioner for CG.
Supports arbitrary active-voxel masks, fully fixed nodes and partially fixed components
(rollers, symmetry planes): rows of fixed fine dofs are zero in the interpolation.
"""
from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

HEX = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.int64)


def _node_id(shape, i, j, k):
    return (np.asarray(i) * (shape[1] + 1) + np.asarray(j)) * (shape[2] + 1) + np.asarray(k)


class BlockPattern:
    """Sparsity pattern of a stiffness matrix with one 3×3 block per coupled node pair, for
    hexahedra with connectivity `conn` (n, 8) in reduced node numbering (−1 = node not in the
    system). Every (element, local node pair) entry is sorted by the block it adds to once, so
    assembly is a single sparse-times-dense product — no per-iteration sorting."""

    def __init__(self, conn: np.ndarray, n_nodes: int):
        self.n_nodes = n_nodes
        self.n_el = len(conn)
        R = np.repeat(conn, 8, axis=1)  # (n, 64): row node of local pair a·8 + b
        C = np.tile(conn, (1, 8))
        valid = (R >= 0) & (C >= 0)
        key = (R * n_nodes + C)[valid]
        flat = np.arange(valid.size, dtype=np.int64) if valid.all() else np.flatnonzero(valid.ravel())
        del R, C, valid
        uniq, inv = np.unique(key, return_inverse=True)
        del key
        self.nblk = len(uniq)
        order = np.argsort(inv, kind="stable")
        self._entry = flat[order]  # element·64 + pair, grouped by block
        self._e = (self._entry // 64).astype(np.int32)
        self._p = (self._entry % 64).astype(np.int32)
        self._ptr = np.concatenate([[0], np.cumsum(np.bincount(inv, minlength=self.nblk))]).astype(np.int32)
        del inv, order, flat
        rows = uniq // n_nodes
        self.indices = (uniq % n_nodes).astype(np.int32)
        self.indptr = np.concatenate([[0], np.cumsum(np.bincount(rows, minlength=n_nodes))]).astype(np.int32)
        self.rows = rows.astype(np.int32)
        d = np.flatnonzero(rows == self.indices)
        self.diag = np.full(n_nodes, -1, np.int64)
        self.diag[rows[d]] = d  # block index of each node's diagonal block

    def scaled(self, Ee: np.ndarray, KE: np.ndarray) -> np.ndarray:
        """Blocks of Σ_e Ee[e]·KE: (blocks × 64 pairs, weights Ee) times the 64 pair blocks of KE."""
        W = sparse.csr_matrix((Ee[self._e], self._p, self._ptr), shape=(self.nblk, 64))
        pairs = KE.reshape(8, 3, 8, 3).transpose(0, 2, 1, 3).reshape(64, 9)
        return np.asarray(W @ pairs).reshape(self.nblk, 3, 3)

    def general(self, Ke: np.ndarray) -> np.ndarray:
        """Blocks of Σ_e Ke[e] for per-element 24×24 matrices."""
        vals = Ke.reshape(self.n_el, 8, 3, 8, 3).transpose(0, 1, 3, 2, 4).reshape(self.n_el * 64, 9)[self._entry]
        return np.add.reduceat(vals, self._ptr[:-1], axis=0).reshape(self.nblk, 3, 3)

    def matrix(self, data: np.ndarray) -> sparse.bsr_matrix:
        n = 3 * self.n_nodes
        return sparse.bsr_matrix((data, self.indices, self.indptr), shape=(n, n))


_POOL = None


class ThreadedMatvec:
    """y = A·x for a BSR matrix with the block rows split across threads (scipy's sparse kernels
    release the GIL). Worth it above a few tens of thousands of unknowns."""

    THREADS = 4

    def __init__(self, A: sparse.bsr_matrix):
        global _POOL
        if _POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _POOL = ThreadPoolExecutor(self.THREADS)
        self.shape = A.shape
        nb = A.shape[0] // 3
        self.cuts = [nb * i // self.THREADS for i in range(self.THREADS + 1)]
        self.parts = []
        for r0, r1 in zip(self.cuts[:-1], self.cuts[1:]):
            lo, hi = A.indptr[r0], A.indptr[r1]
            self.parts.append(sparse.bsr_matrix((A.data[lo:hi], A.indices[lo:hi], A.indptr[r0:r1 + 1] - lo),
                                                shape=(3 * (r1 - r0), A.shape[1])))

    def __call__(self, x: np.ndarray) -> np.ndarray:
        out = np.empty(self.shape[0])

        def job(i: int) -> None:
            out[3 * self.cuts[i]:3 * self.cuts[i + 1]] = self.parts[i] @ x

        list(_POOL.map(job, range(self.THREADS)))
        return out


def child_prolongation() -> np.ndarray:
    """(8, 24, 24): for each child position inside a coarse voxel, the trilinear interpolation
    from the coarse voxel's 24 dofs to the child's 24 dofs. Child code = 4·ox + 2·oy + oz."""
    out = np.zeros((8, 24, 24))
    for o in range(8):
        off = np.array([(o >> 2) & 1, (o >> 1) & 1, o & 1])
        P = np.zeros((8, 8))
        for a in range(8):
            q = (off + HEX[a]) / 2.0  # the fine node's position in the parent's unit cube
            P[a] = np.prod(1.0 - np.abs(q[None, :] - HEX), axis=1)
        out[o] = np.kron(P, np.eye(3))
    return out


def _coarsen(shape, act):
    """Parents of the active elements `act` of a grid: (coarse shape, sorted active coarse
    element ids, parent index of each element, child code of each element)."""
    cs = tuple((s + 1) // 2 for s in shape)
    i, j, k = np.unravel_index(act, shape)
    pid = np.ravel_multi_index((i // 2, j // 2, k // 2), cs)
    cact, par = np.unique(pid, return_inverse=True)
    code = (i % 2) * 4 + (j % 2) * 2 + (k % 2)
    return cs, cact, par, code


def _connectivity(shape, act):
    """Reduced node numbering for the active elements of a grid: (conn (n, 8), grid node ids)."""
    i, j, k = np.unravel_index(act, shape)
    off = _node_id(shape, HEX[:, 0], HEX[:, 1], HEX[:, 2])
    en = _node_id(shape, i, j, k)[:, None] + off[None, :]
    nodes, conn = np.unique(en, return_inverse=True)
    return conn.reshape(en.shape), nodes


def _interp(fine_shape, fine_nodes, coarse_shape, coarse_nodes, row_mask=None) -> sparse.csr_matrix:
    """Trilinear interpolation (dofs) from the coarse nodes to the fine nodes; both are given as
    sorted grid node ids of their own grids. `row_mask` (n_fine, 3) zeroes fixed fine dofs."""
    nyz = (fine_shape[1] + 1) * (fine_shape[2] + 1)
    i = fine_nodes // nyz
    j = (fine_nodes % nyz) // (fine_shape[2] + 1)
    k = fine_nodes % (fine_shape[2] + 1)
    rows, cols, vals = [], [], []
    r = np.arange(len(fine_nodes))
    for dx in (0, 1):
        wx = np.where(i % 2 == 1, 0.5, 1.0 - dx)
        for dy in (0, 1):
            wy = np.where(j % 2 == 1, 0.5, 1.0 - dy)
            for dz in (0, 1):
                wz = np.where(k % 2 == 1, 0.5, 1.0 - dz)
                w = wx * wy * wz
                ok = w > 0
                cid = _node_id(coarse_shape, i[ok] // 2 + dx * (i[ok] % 2), j[ok] // 2 + dy * (j[ok] % 2),
                               k[ok] // 2 + dz * (k[ok] % 2))
                c = np.searchsorted(coarse_nodes, cid)
                if not (c < len(coarse_nodes)).all() or not (coarse_nodes[c] == cid).all():
                    raise RuntimeError("multigrid: a fine node has no coarse parent")
                rows.append(r[ok])
                cols.append(c)
                vals.append(w[ok])
    rows, cols, vals = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)
    R, C, V = [], [], []
    for a in range(3):
        v = vals if row_mask is None else vals * row_mask[rows, a]
        R.append(3 * rows + a)
        C.append(3 * cols + a)
        V.append(v)
    P = sparse.coo_matrix((np.concatenate(V), (np.concatenate(R), np.concatenate(C))),
                          shape=(3 * len(fine_nodes), 3 * len(coarse_nodes))).tocsr()
    P.eliminate_zeros()
    return P


class _Level:
    __slots__ = ("shape", "act", "pat", "nodes", "P", "R", "child", "zero", "A", "Dinv", "tmp")


class Multigrid:
    """V-cycle hierarchy over a `Simp` problem's fine system. Call `setup(Ee, K)` whenever the
    moduli change, then use `apply` as the preconditioner."""

    THREAD_MIN_DOFS = 20_000

    def __init__(self, shape, act, ern, free_nodes, pfix, KE, max_levels: int = 6, coarse_dofs: int = 1500):
        self.KE = KE
        Pc = child_prolongation()
        self.Pc = Pc
        self.levels: list[_Level] = []
        n = len(act)

        # ---- level 1: children are fine voxels, K_child = E·KE (except next to supports)
        cs, cact, par, code = _coarsen(shape, act)
        self.par, self.code = par, code
        self.G = np.stack([(Pc[o].T @ KE @ Pc[o]).ravel() for o in range(8)])  # (8, 576)
        free = np.ones((n, 8, 3), bool)  # which of each element's dofs are in play
        free[ern < 0] = False
        if pfix.any():
            m = np.concatenate([~pfix, np.zeros((1, 3), bool)])  # index −1 → fully fixed
            free &= m[ern]
        bnd = ~free.reshape(n, 24).all(axis=1)
        self.bnd = np.flatnonzero(bnd)
        self.interior = np.flatnonzero(~bnd)
        fm = free.reshape(n, 24)[self.bnd].astype(float)
        Pz = Pc[code[self.bnd]] * fm[:, :, None]  # zero the fixed rows of the interpolation
        self.GB = np.einsum("eai,ab,ebj->eij", Pz, KE, Pz, optimize=True).reshape(len(self.bnd), 576)
        self.n1 = len(cact)

        lv = _Level()
        lv.shape, lv.act = cs, cact
        conn, lv.nodes = _connectivity(cs, cact)
        lv.pat = BlockPattern(conn, len(lv.nodes))
        row_mask = (~pfix).astype(float) if pfix.any() else None
        lv.P = _interp(shape, free_nodes, cs, lv.nodes, row_mask)
        lv.child = None
        self.levels.append(lv)

        # ---- further levels: children are general element matrices
        while len(self.levels) < max_levels - 1 and 3 * len(self.levels[-1].nodes) > coarse_dofs \
                and max(self.levels[-1].shape) > 1:
            prev = self.levels[-1]
            cs, cact, par, code = _coarsen(prev.shape, prev.act)
            lv = _Level()
            lv.shape, lv.act = cs, cact
            lv.child = -np.ones((len(cact), 8), np.int64)
            lv.child[par, code] = np.arange(len(prev.act))
            conn, lv.nodes = _connectivity(cs, cact)
            lv.pat = BlockPattern(conn, len(lv.nodes))
            lv.P = None  # needs prev.zero, found by the dry run below
            self.levels.append(lv)

        # ---- dry run with unit moduli: which coarse dofs carry no stiffness at all (every fine
        # dof under them is fixed)? They get a unit diagonal so each level stays non-singular.
        for lv in self.levels:
            lv.zero = None
        Ke = self._level1(np.ones(n))
        for li, lv in enumerate(self.levels):
            if li > 0:
                prev = self.levels[li - 1]
                mask = None if prev.zero is None else (~prev.zero).astype(float)
                lv.P = _interp(prev.shape, prev.nodes, lv.shape, lv.nodes, mask)
                Ke = self._coarser(Ke, lv)
            d = lv.pat.general(Ke)[lv.pat.diag]
            dd = np.einsum("kii->ki", d)
            z = dd <= 1e-12 * dd.max()
            lv.zero = z if z.any() else None
        for lv in self.levels:
            lv.R = lv.P.T.tocsr()
        self.lu = None
        self.A0 = None

    # ------------------------------------------------------------------ element matrices
    def _level1(self, Ee: np.ndarray) -> np.ndarray:
        Ech = np.zeros((self.n1, 8))
        Ech[self.par[self.interior], self.code[self.interior]] = Ee[self.interior]
        Ke = Ech @ self.G
        if len(self.bnd):
            np.add.at(Ke, self.par[self.bnd], Ee[self.bnd, None] * self.GB)
        return Ke.reshape(self.n1, 24, 24)

    def _coarser(self, Kprev: np.ndarray, lv: _Level) -> np.ndarray:
        ext = np.concatenate([Kprev, np.zeros((1, 24, 24))])  # index −1 → no child
        out = np.zeros((len(lv.act), 24, 24))
        for o in range(8):
            P = self.Pc[o]
            out += P.T @ ext[lv.child[:, o]] @ P
        return out

    @staticmethod
    def _finish(lv: _Level, data: np.ndarray):
        d = lv.pat.diag
        if lv.zero is not None:
            ii, aa = np.nonzero(lv.zero)
            scale = float(np.abs(np.einsum("kii->ki", data[d])).mean()) or 1.0
            data[d[ii], aa, aa] = scale
        lv.A = lv.pat.matrix(data)
        lv.Dinv = np.linalg.inv(data[d])

    # ------------------------------------------------------------------ per-iteration setup
    def setup(self, Ee: np.ndarray, K0: sparse.bsr_matrix, diag0: np.ndarray) -> None:
        """Rebuild every coarse operator for element moduli Ee. `K0` is the assembled fine
        matrix and `diag0` the block indices of its diagonal blocks."""
        self.A0 = K0
        self.mv0 = ThreadedMatvec(K0) if K0.shape[0] >= self.THREAD_MIN_DOFS else K0.__matmul__
        self.Dinv0 = np.linalg.inv(K0.data[diag0])
        Ke = self._level1(Ee)
        for li, lv in enumerate(self.levels):
            if li > 0:
                Ke = self._coarser(Ke, lv)
            self._finish(lv, lv.pat.general(Ke))
        self.lu = splu(self.levels[-1].A.tocsc())

    # ------------------------------------------------------------------ V-cycle
    def apply(self, r: np.ndarray) -> np.ndarray:
        from pyamg.relaxation.relaxation import block_gauss_seidel as gs

        As = [self.A0] + [lv.A for lv in self.levels]
        Ds = [self.Dinv0] + [lv.Dinv for lv in self.levels]
        nl = len(self.levels)
        xs, rs = [None] * (nl + 1), [None] * (nl + 1)
        rs[0] = np.ascontiguousarray(r, dtype=float)
        for l in range(nl):  # down
            x = np.zeros_like(rs[l])
            gs(As[l], x, rs[l], iterations=1, sweep="forward", blocksize=3, Dinv=Ds[l])
            xs[l] = x
            rs[l + 1] = self.levels[l].R @ (rs[l] - (self.mv0(x) if l == 0 else As[l] @ x))
        xs[nl] = self.lu.solve(rs[nl])
        for l in range(nl - 1, -1, -1):  # up
            x = xs[l]
            x += self.levels[l].P @ xs[l + 1]
            gs(As[l], x, rs[l], iterations=1, sweep="backward", blocksize=3, Dinv=Ds[l])
        return xs[0]

    def describe(self) -> list[dict]:
        return [{"shape": list(lv.shape), "dofs": 3 * len(lv.nodes)} for lv in self.levels]
