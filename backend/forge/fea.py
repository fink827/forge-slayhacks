"""Linear-static finite-element analysis of a FORGE part.

Pipeline: exact B-rep → gmsh tetrahedral mesh (curvature-refined) → scikit-fem quadratic
tetrahedra (P2, 10-node; linear tets lock in bending) → sparse direct solve → von Mises stress,
displacement, reaction forces.

Boundary conditions are applied to B-rep faces chosen in the viewer (same face ids as the
tessellation). gmsh surfaces are matched to FORGE faces by centre of mass and area (both come from
the same OpenCascade geometry, exchanged as native BREP), and where two surfaces share both, by
which of them the mesh lies on.

Units: mm, N, MPa. Validated against Euler–Bernoulli beam theory, uniform tension and the
Kirsch hole concentration in tests/test_fea.py. It is linear elastic and isotropic — FDM parts
are weaker across layers, which the report states instead of hiding.
"""
from __future__ import annotations

import base64
import ctypes
import contextlib
import contextvars
import copy
import json
import math
import os
import signal
import tempfile
import threading
import time
from typing import Any

import cadquery as cq
import numpy as np

from .engine import DesignError, build_components
from .engine import volume as engine_volume
from .materials import get_material

# per quality: (× target size, curvature refinement in elements per 2π, vertex budget)
QUALITY = {"coarse": (2.0, 12, 2000), "normal": (1.5, 18, 3500), "fine": (1.0, 24, 9000)}


def available() -> bool:
    import importlib

    try:  # importable on this platform? (gmsh has no Linux-arm64 wheel)
        importlib.import_module("gmsh")
        importlib.import_module("skfem")
        return True
    except Exception:
        return False


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


class _Surfaces(dict):
    """{gmsh surface: (centre of mass, area, triangles)}, the records `systems/strength.py` unpacks too.
    `points` holds a few points of each surface's mesh, for `_match_faces`."""

    points: dict[int, np.ndarray] = {}


class _TooManyNodes(Exception):
    """`_mesh` with `max_nodes`: the surface mesh alone already has more nodes than that, so the
    tetrahedral mesh (which keeps every one of them) would too. `nodes` is that lower bound."""

    def __init__(self, nodes: int):
        super().__init__(nodes)
        self.nodes = nodes


def _pipes_stay_quiet() -> None:
    """gmsh.initialize() sets SIGPIPE back to the operating system's default, under which a write to a closed connection ends
    the whole process: a server that ran a strength check would die the next time a visitor closed a page while it answered.
    Python ignores SIGPIPE (a closed connection is then an ordinary BrokenPipeError); this puts that back. Python's own table
    still says "ignored", so it is set at the operating system, from any thread. Nothing to do where there is no SIGPIPE."""
    pipe = getattr(signal, "SIGPIPE", None)
    if pipe is None:
        return
    if threading.current_thread() is threading.main_thread():
        signal.signal(pipe, signal.SIG_IGN)
        return
    try:
        libc = ctypes.CDLL(None)
        libc.signal.restype, libc.signal.argtypes = ctypes.c_void_p, [ctypes.c_int, ctypes.c_void_p]
        libc.signal(int(pipe), ctypes.c_void_p(int(signal.SIG_IGN)))
    except (AttributeError, OSError):
        pass


def _mesh(shape: cq.Shape, h: float, curvature: int = 24,
          max_nodes: float | None = None) -> tuple[np.ndarray, np.ndarray, dict[int, tuple]]:
    """Tet mesh of `shape` with target size h. Returns nodes, tets and, per gmsh surface,
    (centre of mass, area, triangles).

    `max_nodes`: mesh the surfaces first, and when the nodes on the surfaces that bound the
    volumes already number more than this, raise _TooManyNodes without meshing the volume. The
    volume mesh is built on that same surface mesh and keeps all of its nodes, so it would have
    had more; the surface mesh is a fraction of the time. Otherwise the mesh is cleared and made
    in one call, exactly as without `max_nodes`."""
    import gmsh

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "part.brep")
        shape.exportBrep(path)
        gmsh.initialize(interruptible=False)
        _pipes_stay_quiet()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("forge")
            gmsh.model.occ.importShapes(path)
            gmsh.model.occ.synchronize()
            gmsh.option.setNumber("Mesh.MeshSizeMax", h)
            gmsh.option.setNumber("Mesh.MeshSizeMin", h / 8)
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature)  # elements per 2π
            gmsh.option.setNumber("Mesh.Algorithm3D", 1)  # Delaunay
            gmsh.option.setNumber("Mesh.Optimize", 1)
            if max_nodes is not None:
                gmsh.model.mesh.generate(2)
                bounding = gmsh.model.getBoundary(gmsh.model.getEntities(3), combined=False, oriented=False)
                on = set()
                for _, s in {(d, abs(t)) for d, t in bounding}:
                    on.update(gmsh.model.mesh.getNodes(2, s, includeBoundary=True)[0].tolist())
                if len(on) > max_nodes:
                    raise _TooManyNodes(len(on))
                # under the bound: the volume is meshed from scratch, in one call as always (meshing it on top
                # of this surface mesh differs in the last digits and in the order of the tetrahedra)
                gmsh.model.mesh.clear()
            gmsh.model.mesh.generate(3)
            tags, coords, _ = gmsh.model.mesh.getNodes()
            X = coords.reshape(-1, 3)
            idx = np.full(int(tags.max()) + 1, -1, dtype=np.int64)
            idx[tags.astype(np.int64)] = np.arange(len(tags))
            types, _, enodes = gmsh.model.mesh.getElements(3)
            if 4 not in list(types):
                raise DesignError("The mesher produced no tetrahedra for this part.")
            tets = idx[np.asarray(enodes[list(types).index(4)], dtype=np.int64)].reshape(-1, 4)
            surf: dict[int, tuple] = {}
            points: dict[int, np.ndarray] = {}
            for _, s in gmsh.model.getEntities(2):
                com = np.array(gmsh.model.occ.getCenterOfMass(2, s))
                area = gmsh.model.occ.getMass(2, s)
                st, _, sn = gmsh.model.mesh.getElements(2, s)
                tri = (idx[np.asarray(sn[list(st).index(2)], dtype=np.int64)].reshape(-1, 3)
                       if 2 in list(st) else np.zeros((0, 3), np.int64))
                # a few points of its mesh tell apart surfaces with the same centre and area
                points[s] = X[tri[:: max(1, len(tri) // 12)]].mean(axis=1) if len(tri) else np.zeros((0, 3))
                surf[s] = (com, area, tri)
        finally:
            gmsh.finalize()
    used = np.unique(tets)
    remap = -np.ones(len(X), dtype=np.int64)
    remap[used] = np.arange(len(used))
    out = _Surfaces({k: (c, a, remap[t]) for k, (c, a, t) in surf.items()})
    out.points = points
    return X[used], remap[tets], out


def _match_faces(shape: cq.Shape, surf: dict[int, tuple], ids: list[int]) -> dict[int, int]:
    faces = shape.Faces()
    out = {}
    for fid in ids:
        if not 0 <= fid < len(faces):
            raise DesignError(f"Face {fid} doesn't exist on this part.")
        f = faces[fid]
        c, a = f.Center(), f.Area()
        tol = 1e-3 * max(1.0, math.sqrt(a))
        found = []
        for s, (com, area, _) in surf.items():
            if abs(area - a) > 1e-3 * max(a, 1e-9) + 1e-9:
                continue
            d = float(np.linalg.norm(com - np.array([c.x, c.y, c.z])))
            if d <= tol:
                found.append((d, s))
        if not found:
            raise DesignError(f"Couldn't locate face {fid} in the analysis mesh.")
        best = min(found)[1]
        if len(found) > 1:  # a disc and a ring around it can share centre and area: look at the mesh
            off = []
            for _, s in found:
                pts = getattr(surf, "points", {}).get(s, ())
                off.append((max(f.distance(cq.Vertex.makeVertex(*map(float, q))) for q in pts) if len(pts) else math.inf, s))
            off.sort()
            if not math.isfinite(off[0][0]) or off[1][0] - off[0][0] < 1e-6:
                raise DesignError(f"Face {fid} has the same centre and area as another face, and the analysis mesh "
                                  "can't tell them apart.")
            best = off[0][1]
        out[fid] = best
    return out


_RANDOM = threading.Lock()


@contextlib.contextmanager
def _seeded():
    """numpy's global random numbers, from a fixed seed, for the code inside; then as they were.
    pyamg estimates spectral radii (for the energy-minimising prolongation and the evolution strength)
    by Lanczos from a random start vector drawn from numpy's global generator. The estimate, and so the
    whole hierarchy, then differs in its last digits from one build to the next now and again, and the
    answers by about 1e-10: two analyses of one part would not agree bit for bit."""
    with _RANDOM:
        state = np.random.get_state()
        np.random.seed(20261211)
        try:
            yield
        finally:
            np.random.set_state(state)


# A sizing search (`optimize`) and the requirements solver run many analyses of one part in a row. Inside
# `search_scope()` (opened by forge/solve.py) every analysis of the same design, supports, load and mesh
# quality is run once: within one preconditioner the analysis is deterministic (`_seeded`), so a repeat only
# costs the minutes it takes. The strong preconditioner (`many`, see `_solver`) is also used for a single
# load case. It passes the same residual tests, but it is a different iteration: measured on a 2.5 mm bracket
# the stresses differ by about 1e-9 MPa and a displacement by 4e-9 mm from the plain solver's, and the
# development set's solver summaries are unchanged. It does not guarantee the same side of a limit that
# a figure sits on to nine digits.
_SCOPE: contextvars.ContextVar[dict | None] = contextvars.ContextVar("fea_search_scope", default=None)


def _key_value(v: Any) -> Any:
    """What `json.dumps` makes of a value it can't write itself, for a case's key: arrays and numpy numbers by
    their values (never their printed form, which rounds), anything else not at all."""
    if isinstance(v, np.ndarray):
        return {"ndarray": v.tolist()}
    if isinstance(v, np.generic):
        return v.item()
    raise TypeError(f"{type(v).__name__} has no faithful key")


@contextlib.contextmanager
def search_scope():
    """Reuse repeated analyses of the same case, and build the strong preconditioner, while this block runs."""
    token = _SCOPE.set({"runs": {}, "hits": 0}) if _SCOPE.get() is None else None
    try:
        yield _SCOPE.get()
    finally:
        if token is not None:
            _SCOPE.reset(token)


def _solver(A_full, fixed: np.ndarray, locs: np.ndarray, maxiter: int = 800, direct_limit: int | None = None,
            many: bool = False):
    """A function f ↦ u solving K u = f with u = 0 on `fixed` dofs, reusable for several load
    vectors. Smoothed-aggregation AMG (the six rigid-body modes as near-nullspace) preconditions
    conjugate gradients — seconds where a sparse direct solve takes tens of seconds. Falls back to
    the direct solver if CG doesn't converge — unless the system has more than `direct_limit`
    unknowns, where a direct solve would take minutes and gigabytes: then it raises instead
    (None, the default, always falls back). The AMG hierarchy (or the factorisation) is built
    once, on the first call.
    `many`: several load vectors will be solved. The hierarchy is then built with evolution
    strength of connection and four energy-minimisation steps: about 2.5 times the setup, and on
    the robot base's deck (a thin plate, three load cases) 41 CG iterations a case instead of 134,
    half the time in all. It only preconditions: every answer still has to meet the same residual
    tests below, so it agrees with the other hierarchy's to about 1e-10.
    Either hierarchy is built from a fixed random seed (`_seeded`): the same matrix always gets the
    same hierarchy, so the same answers bit for bit, however many solves run at once.
    Dof numbering is interleaved: dof 3·k + i is component i at location locs[:, k]."""
    from scipy.sparse.linalg import cg, splu

    n = A_full.shape[0]
    free = np.setdiff1d(np.arange(n), fixed)
    A = A_full[free][:, free].tocsr()
    comp = free % 3
    x, y, z = locs[:, free // 3]
    B = np.zeros((len(free), 6))
    for k in range(3):
        B[comp == k, k] = 1.0
    B[comp == 0, 3], B[comp == 1, 3] = -y[comp == 0], x[comp == 1]
    B[comp == 1, 4], B[comp == 2, 4] = -z[comp == 1], y[comp == 2]
    B[comp == 0, 5], B[comp == 2, 5] = z[comp == 0], -x[comp == 2]
    cache: dict[str, Any] = {}
    lock = threading.Lock()   # several load vectors may be solved at once (`_solve_all`): one hierarchy, one factorisation

    def hierarchy() -> None:
        with lock:
            if "ml" not in cache:
                import pyamg
                # 3×3 nodal blocks (fixing a face removes whole nodes, so free dofs come in
                # triples) and energy-minimising prolongation: ~40 % fewer CG iterations
                # than the defaults
                cache["Ab"] = A.tobsr(blocksize=(3, 3))
                more = {"strength": "evolution", "smooth": ("energy", {"maxiter": 4})} if many else {}
                with _seeded():
                    cache["ml"] = pyamg.smoothed_aggregation_solver(cache["Ab"], B=B, max_coarse=300,
                                                                    **({"smooth": ("energy", {"maxiter": 2})} | more))

    def solve(f: np.ndarray) -> np.ndarray:
        b = f[free]
        u = np.zeros(n)
        if "amg_failed" not in cache:
            try:
                hierarchy()
                sol, info = cg(cache["Ab"], b, rtol=1e-10, maxiter=maxiter, M=cache["ml"].aspreconditioner())
                if info == 0 and np.linalg.norm(A @ sol - b) <= 1e-8 * max(np.linalg.norm(b), 1e-30):
                    u[free] = sol
                    return u
            except Exception:
                cache["amg_failed"] = True
        if direct_limit is not None and len(free) > direct_limit:
            raise DesignError("The iterative solver did not converge on this mesh.")
        with lock:
            if "lu" not in cache:
                cache["lu"] = splu(A.tocsc())
        u[free] = cache["lu"].solve(b)
        return u

    def prepare() -> None:
        """Build the preconditioner now (it is otherwise built by the first solve)."""
        try:
            hierarchy()
            # one cycle fills what pyamg keeps from its first use (the coarsest level's inverse), so that
            # solves running at the same time only read the hierarchy
            cache["ml"].aspreconditioner() @ np.ones(len(free))
        except Exception:
            pass   # the first solve meets the same error and falls back to the direct solver

    solve.prepare = prepare
    return solve


def _threads() -> int:
    """How many solves may run at once: the processors this process may use."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:   # not on macOS
        return os.cpu_count() or 1


def _solve_all(solve, fs: list[np.ndarray]) -> list[tuple[np.ndarray, float]]:
    """[(u, seconds)] for each load vector, in order. Several load cases on one mesh share the
    stiffness matrix and its preconditioner, and each solve is independent of the others, so they
    run at once on as many processors as there are (the solvers' compiled loops release Python's
    lock). Each u is computed exactly as one at a time would compute it."""
    def timed(f: np.ndarray) -> tuple[np.ndarray, float]:
        t = time.perf_counter()
        u = solve(f)
        return u, time.perf_counter() - t

    workers = min(len(fs), _threads())
    if workers < 2:
        return [timed(f) for f in fs]
    getattr(solve, "prepare", lambda: None)()
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(timed, fs))


def _solve(A_full, f: np.ndarray, fixed: np.ndarray, locs: np.ndarray, maxiter: int = 800,
           direct_limit: int | None = None) -> np.ndarray:
    """Solve K u = f with u = 0 on `fixed` dofs (one load vector; see `_solver`)."""
    return _solver(A_full, fixed, locs, maxiter, direct_limit)(f)


class _Model:
    """A tetrahedral mesh as quadratic (P2) elements with its elastic stiffness matrix, and the
    pieces every analysis on it needs: facet lookup, held dofs, the mass matrix, the outward
    boundary surface. Vector dof 3·d + i is component i of scalar dof d (interleaved)."""

    def __init__(self, X: np.ndarray, tets: np.ndarray, E: float, nu: float):
        from scipy.sparse import coo_matrix
        from skfem import Basis, ElementTetP2, MeshTet

        self.m = m = MeshTet(X.T.copy(), tets.T.copy())
        self.sb = sb = Basis(m, ElementTetP2())
        self.lam = lam = E * nu / ((1 + nu) * (1 - 2 * nu))
        self.mu = mu = E / (2 * (1 + nu))
        # element stiffness, vectorised: K[(a,i),(b,j)] = Σ_q dx·(λ g_ai g_bj + μ g_aj g_bi + μ δ_ij g_a·g_b)
        self.G = G = np.stack([sb.basis[a][0].grad for a in range(10)])  # (10, 3, nel, nq)
        self.dx = dx = sb.dx  # (nel, nq)
        Gw = G * dx[None, None]
        Ke = (lam * np.einsum("aiEq,bjEq->Eaibj", Gw, G, optimize=True)
              + mu * np.einsum("ajEq,biEq->Eaibj", Gw, G, optimize=True))
        gg = mu * np.einsum("akEq,bkEq->Eab", Gw, G, optimize=True)
        for i in range(3):
            Ke[:, :, i, :, i] += gg
        nel = m.nelements
        self.edofs = edofs = sb.element_dofs.T  # (nel, 10) scalar dofs
        vd = (3 * edofs[:, :, None] + np.arange(3)[None, None, :]).reshape(nel, 30)
        rows = np.repeat(vd, 30, axis=1).ravel()
        cols = np.tile(vd, (1, 30)).ravel()
        self.ndof = ndof = 3 * sb.N
        self.K = coo_matrix((Ke.reshape(nel, 900).ravel(), (rows, cols)), shape=(ndof, ndof)).tocsr()
        self._fkey = {tuple(f): i for i, f in enumerate(np.sort(m.facets.T, axis=1))}

    def facets(self, tri: np.ndarray) -> np.ndarray:
        return np.array([self._fkey[tuple(t)] for t in np.sort(tri, axis=1)], dtype=np.int64)

    def fixed_dofs(self, fix_tris: np.ndarray) -> np.ndarray:
        if not len(fix_tris):
            return np.zeros(0, dtype=np.int64)
        fixed_scalar = self.sb.get_dofs(self.facets(fix_tris)).all()
        return (3 * fixed_scalar[:, None] + np.arange(3)[None, :]).ravel()

    def sliding(self, tris: np.ndarray, alpha: float, axis: tuple | None = None):
        """Stiffness of a sliding support on boundary triangles: a spring of stiffness `alpha`
        (N/mm³) against movement along the surface normal, K += α ∫ (u·n)(v·n) dS. The face can
        slide in its own plane. For a bore pass its `axis` (a point on it, its direction): the
        normal is then the exact radial direction, not the flat mesh facets' — a part turning
        about the axis or sliding along it moves exactly at right angles to that, so the pin
        resists neither. (With facet normals a meshed bore would resist turning by about 1e-4
        of its radial stiffness, which at this spring stiffness is as stiff as the part.)"""
        from scipy.sparse import coo_matrix
        from skfem import BilinearForm, ElementTetP2, FacetBasis, asm

        fb = FacetBasis(self.m, ElementTetP2(), facets=self.facets(tris))

        def normal(w):
            if axis is None:
                return w.n
            o, a = axis
            r = [w.x[k] - o[k] for k in range(3)]
            t = r[0] * a[0] + r[1] * a[1] + r[2] * a[2]
            rad = [r[k] - t * a[k] for k in range(3)]
            length = np.sqrt(rad[0] ** 2 + rad[1] ** 2 + rad[2] ** 2)
            return [rad[k] / length for k in range(3)]

        rows, cols, vals = [], [], []
        for i in range(3):
            for j in range(3):
                S = asm(BilinearForm(lambda u, v, w, i=i, j=j: alpha * normal(w)[i] * normal(w)[j] * u * v), fb).tocoo()
                rows.append(3 * S.row + i)
                cols.append(3 * S.col + j)
                vals.append(S.data)
        return coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                          shape=(self.ndof, self.ndof)).tocsr()

    def free_motion(self, Kp) -> str | None:
        """With sliding supports only: the rigid motion they leave free, in words, or None when
        the part is held. A rigid motion stores no elastic energy, so it is free exactly when
        the supports' springs don't resist it: the smallest eigenvalue of Rᵀ·Kp·R over the six
        rigid-body modes R (rotations scaled by the part's size) is then zero."""
        P = self.sb.doflocs
        c = P.mean(axis=1, keepdims=True)
        x, y, z = (P - c) / max(float(np.ptp(P, axis=1).max()), 1e-12)
        n = self.sb.N
        R = np.zeros((3 * n, 6))
        R[0::3, 0] = R[1::3, 1] = R[2::3, 2] = 1.0
        R[1::3, 3], R[2::3, 3] = -z, y      # turning about x
        R[0::3, 4], R[2::3, 4] = z, -x      # about y
        R[0::3, 5], R[1::3, 5] = -y, x      # about z
        w, V = np.linalg.eigh(R.T @ (Kp @ R))
        if w[0] > 1e-8 * max(w[-1], 1e-300):
            return None
        v = V[:, 0]
        k = int(np.argmax(np.abs(v)))
        mixed = np.sort(np.abs(v))[-2] > 0.5 * abs(v[k])
        what = (f"slide along {'XYZ'[k]}" if k < 3 else f"turn about an axis along {'XYZ'[k - 3]}")
        return what + (" (combined with another motion)" if mixed else "")

    def mass(self, rho: float):
        """Consistent mass matrix for a density `rho` (in t/mm³, so that K φ = ω² M φ gives ω in rad/s)."""
        from scipy.sparse import identity, kron
        from skfem import BilinearForm, asm

        Ms = asm(BilinearForm(lambda u, v, w: u * v), self.sb)
        return (kron(Ms, identity(3)) * rho).tocsr()

    def surface(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The boundary for the viewer, oriented outward: (all vertex positions, the ids of the
        vertices on the boundary, triangles indexing into those ids)."""
        m = self.m
        bf = m.facets[:, m.boundary_facets()].T.copy()
        el = m.f2t[0, m.boundary_facets()]
        opp = m.t[:, el].sum(axis=0) - bf.sum(axis=1)  # the tet's fourth vertex
        P = m.p.T
        nrm = np.cross(P[bf[:, 1]] - P[bf[:, 0]], P[bf[:, 2]] - P[bf[:, 0]])
        inward = np.einsum("ij,ij->i", nrm, P[opp] - P[bf[:, 0]]) > 0
        bf[inward] = bf[inward][:, [0, 2, 1]]
        verts, inv = np.unique(bf.ravel(), return_inverse=True)
        return P, verts, inv.reshape(-1, 3)


def _von_mises(S: np.ndarray) -> np.ndarray:
    """Von Mises stress of stress tensors (..., 3, 3)."""
    return np.sqrt(0.5 * ((S[..., 0, 0] - S[..., 1, 1]) ** 2 + (S[..., 1, 1] - S[..., 2, 2]) ** 2
                          + (S[..., 2, 2] - S[..., 0, 0]) ** 2)
                   + 3 * (S[..., 0, 1] ** 2 + S[..., 1, 2] ** 2 + S[..., 0, 2] ** 2))


_EDGES = np.array(((0, 1), (1, 2), (0, 2), (0, 3), (1, 3), (2, 3)))  # P2 mid-edge nodes, in skfem's order


def _split_tet() -> np.ndarray:
    """(8, 10, 10): the nodal values of a P2 tetrahedron's eight halves from its own ten."""
    c = np.eye(4)
    m = {tuple(e): (c[e[0]] + c[e[1]]) / 2 for e in _EDGES.tolist()}
    a, b, d, e, f, g = m[0, 1], m[0, 2], m[0, 3], m[1, 2], m[1, 3], m[2, 3]
    kids = np.array([(c[0], a, b, d), (a, c[1], e, f), (b, e, c[2], g), (d, f, g, c[3]),
                     (a, b, d, f), (a, b, e, f), (b, d, f, g), (b, e, f, g)])
    L = np.concatenate([kids, (kids[:, _EDGES[:, 0]] + kids[:, _EDGES[:, 1]]) / 2], axis=1)
    return np.concatenate([L * (2 * L - 1), 4 * L[..., _EDGES[:, 0]] * L[..., _EDGES[:, 1]]], axis=2)


def _max_displacement(ue: np.ndarray) -> float:
    """The largest displacement anywhere in the elements, from their P2 nodal values (nel, 10, 3). The
    quadratic's Bernstein points bound it. Elements whose bound is above the largest nodal value are
    halved until the two agree to one part in a million. If that takes too many pieces, the answer is
    the bound: never less than the solution reaches."""
    i, j = _EDGES.T

    def bound(u):
        return np.linalg.norm(2 * u[:, 4:] - (u[:, i] + u[:, j]) / 2, axis=2).max(axis=1)

    top = float(np.linalg.norm(ue, axis=2).max())
    cap, S = bound(ue), _split_tet()
    for _ in range(12):
        k = cap > top * (1 + 1e-6)
        ue, cap = ue[k], cap[k]
        if not len(ue) or len(ue) > 20_000:
            break
        ue = np.einsum("cab,Ebi->Ecai", S, ue, optimize=True).reshape(-1, 10, 3)
        top, cap = max(top, float(np.linalg.norm(ue, axis=2).max())), bound(ue)
    return max([top, *cap[cap > top * (1 + 1e-6)].tolist()])


SHARP_DEG = 40.0   # an inside corner turning more than this between two mesh facets is sharp (a bore's facets turn ≤ 36°)
ARTEFACT_LAYERS = 3


class _LocalStress:
    """Where the high stress of a solution is, beyond its 99th percentile by volume: a small neck can
    carry the whole load inside the last 1 %.

    `section_von_mises_mpa`: on the easiest way through the material from a loaded area to a support,
    the highest element-mean stress. Every way out of that area reaches at least this. Loaded areas are
    the connected patches of all loaded triangles together, so it does not matter how the same load is
    divided into load entries; the worst patch counts. A patch with under 1 % of both the loaded area and
    the force is left out (stray triangles where a load is mapped onto a generated surface).

    `smooth_von_mises_mpa`: the highest vertex stress more than three elements from a support face and
    from any sharp inside corner, the places where a linear analysis has no finite answer or the rigid
    support is an idealisation. A neck in bending shows here (its middle fibre is unstressed, so the
    section figure misses it). None when the mesh has no such place."""

    def __init__(self, m, supports: list[np.ndarray]):
        from scipy.sparse import coo_matrix

        self.m, self.t = m, m.t.T
        P = m.p.T
        bf = m.boundary_facets()
        F, el = m.facets[:, bf].T, m.f2t[0, bf]
        self.owner = {tuple(f): int(e) for f, e in zip(np.sort(F, axis=1).tolist(), el)}
        n = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
        opp = m.t[:, el].sum(axis=0) - F.sum(axis=1)
        n[np.einsum("ij,ij->i", n, P[opp] - P[F[:, 0]]) > 0] *= -1  # outward
        E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
        tri = np.tile(np.arange(len(F)), 3)
        third = np.concatenate([F[:, 2], F[:, 0], F[:, 1]])
        o = np.lexsort((E[:, 1], E[:, 0]))
        E, tri, third = E[o], tri[o], third[o]
        k = np.flatnonzero((E[1:] == E[:-1]).all(axis=1))  # neighbouring rows: the two triangles at an edge
        inside = np.einsum("ij,ij->i", n[tri[k]], P[third[k + 1]] - P[E[k, 0]]) > 0
        sharp = inside & (np.einsum("ij,ij->i", n[tri[k]], n[tri[k + 1]]) < math.cos(math.radians(SHARP_DEG)))
        held = np.concatenate([np.zeros((0, 3), np.int64), *[t for t in supports if len(t)]])
        self.sinks = {self.owner[tuple(t)] for t in np.sort(held, axis=1).tolist()}
        self.support, self.corner = np.zeros(m.nvertices, bool), np.zeros(m.nvertices, bool)
        self.support[held.ravel()] = True
        self.corner[E[k[sharp]].ravel()] = True
        for _ in range(ARTEFACT_LAYERS):
            self.support, self.corner = self._grow(self.support), self._grow(self.corner)
        self.near = self.support | self.corner
        inner = m.f2t[:, m.f2t[1] >= 0]
        a, b = inner[:, inner[0] != inner[1]]
        ne = m.nelements
        g = coo_matrix((np.ones(2 * len(a)), (np.concatenate([a, b]), np.concatenate([b, a]))), shape=(ne, ne)).tocsr()
        self.ptr, self.nbr = g.indptr.tolist(), g.indices.tolist()

    def _grow(self, v: np.ndarray) -> np.ndarray:
        out = v.copy()
        out[self.t[v[self.t].any(axis=1)].ravel()] = True
        return out

    def _section(self, tris: np.ndarray, vm: list[float]) -> float | None:
        import heapq

        best = {e: vm[e] for e in {self.owner[tuple(t)] for t in np.sort(tris, axis=1).tolist()}}
        heap = [(v, e) for e, v in best.items()]
        heapq.heapify(heap)
        while heap:
            v, e = heapq.heappop(heap)
            if v > best[e]:
                continue
            if e in self.sinks:
                return v
            for q in self.nbr[self.ptr[e]:self.ptr[e + 1]]:
                w = max(v, vm[q])
                if w < best.get(q, math.inf):
                    best[q] = w
                    heapq.heappush(heap, (w, q))
        return None

    def _patches(self, loads: list[tuple[np.ndarray, float]]) -> list[np.ndarray]:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        if not loads:
            return []
        P = self.m.p.T
        areas = [0.5 * np.linalg.norm(np.cross(P[t[:, 1]] - P[t[:, 0]], P[t[:, 2]] - P[t[:, 0]]), axis=1) for t, _ in loads]
        T, at = np.unique(np.sort(np.concatenate([t for t, _ in loads]), axis=1), axis=0, return_inverse=True)
        area = np.zeros(len(T))
        area[at.ravel()] = np.concatenate(areas)
        force = np.bincount(at.ravel(), np.concatenate([abs(f) * a / a.sum() for (_, f), a in zip(loads, areas)]))
        n = self.m.nvertices
        g = coo_matrix((np.ones(2 * len(T)), (np.r_[T[:, 0], T[:, 0]], np.r_[T[:, 1], T[:, 2]])), shape=(n, n))
        which = connected_components(g, directed=False)[1][T[:, 0]]
        a, f = np.bincount(which, area), np.bincount(which, force)
        return [T[which == k] for k in np.flatnonzero((a > 0.01 * a.sum()) | (f > 0.01 * f.sum()))]

    def read(self, loads: list[tuple[np.ndarray, float]], vm_el: np.ndarray, vm_v: np.ndarray, vm_q: np.ndarray) -> dict:
        vm = vm_el.tolist()
        sec = [s for s in (self._section(t, vm) for t in self._patches(loads)) if s is not None]
        at = [int(np.argmax(vm_v))] if vm_v.max() >= vm_q.max() else self.t[int(np.argmax(vm_q.max(axis=1)))]
        smooth = (~self.near[at]).any()  # the same region the smooth figure is taken from
        return {"section_von_mises_mpa": max(sec) if sec else None,
                "smooth_von_mises_mpa": float(vm_v[~self.near].max()) if (~self.near).any() else None,
                "peak_at": "smooth" if smooth else "support" if self.support[at].any() else "corner"}


def _peak_note(loc: dict, peak: float, sf: float) -> str:
    if loc["peak_at"] == "smooth":
        return (f"The peak stress ({peak:.3g} MPa, safety factor {sf:.2g}) is away from sharp inside corners and supports, so "
                "it is probably a real concentration. The 99th percentile leaves it out: look at it in the stress view.")
    where = ("at a support, which the analysis holds perfectly rigid, or within three elements of one" if loc["peak_at"] == "support"
             else "on a sharp inside corner or within three elements of one")
    return (f"The peak stress sits {where}; linear elasticity has no reliable finite value there, so the safety factor "
            f"uses the 99th percentile. The peak reads {peak:.3g} MPa (safety factor {sf:.2g}) on this mesh.")


def governing(r: dict) -> dict:
    """What a verdict may rest on: {safety_factor, reason}. The 99th-percentile safety factor, unless
    every way from a loaded area to the supports is more stressed than that, or the part is over its
    strength at a place that is neither a support nor a sharp corner (`_LocalStress`). `reason` says
    which, None for the percentile. Between first yield there and the target asked, the percentile
    still decides: local stress below the strength does not fail a part here."""
    sf, reason = float(r["safety_factor_p99"]), None
    sec, smooth = r.get("safety_factor_section"), r.get("safety_factor_smooth")
    if sec is not None and sec < sf:
        sf = float(sec)
        reason = (f"every way through the part from a loaded area to the supports reaches {r['section_von_mises_mpa']:.3g} MPa or "
                  f"more (safety factor {sf:.2f}); it is too small a part of the volume for the 99th percentile to show")
    if smooth is not None and smooth < min(1.0, sf):
        sf = float(smooth)
        reason = (f"the stress reaches {r['smooth_von_mises_mpa']:.3g} MPa, over the material's strength (safety factor "
                  f"{sf:.2f}), away from the supports and sharp corners; the 99th percentile leaves that spot out")
    return {"safety_factor": sf, "reason": reason}


def verdict(runs: list[tuple[str, dict]], envelope_sf: float | None = None) -> dict:
    """The one verdict on an analysis, for every reader (page, PDF, MCP, generative). `runs`: (name,
    results) of each load case; `envelope_sf`: the envelope's 99th-percentile factor, when there is one.

    `safety_factor`, `reason`, `case`: the lowest `governing` factor of any case. `text`: what that
    means. `load_factor`: how many times the load the stress first reaches the strength by any of the
    three measures; `load_basis` says which one (a key of `LOAD_IS`), `load_is` in words. It does not
    depend on the load tried (the analysis is linear), so it can be lower than `safety_factor`, which
    counts a smooth spot only once it is over the strength."""
    g, case = min(((governing(r), n) for n, r in runs), key=lambda x: x[0]["safety_factor"])
    if envelope_sf is not None and envelope_sf < g["safety_factor"]:
        g, case = {"safety_factor": float(envelope_sf), "reason": None}, None
    sf = g["safety_factor"]
    hot = min((float(r["safety_factor_smooth"]) for _, r in runs if r.get("safety_factor_smooth") is not None), default=None)
    # on a tie the smooth region's, the most specific claim that is true
    lf, basis = min(((float(r[f"safety_factor_{k}"]), i, k) for _, r in runs for i, k in enumerate(LOAD_IS)
                     if r.get(f"safety_factor_{k}") is not None))[::2]
    return {**g, "case": case or None, "text": verdict_text(sf, hot), "load_factor": lf, "load_basis": basis, "load_is": LOAD_IS[basis]}


# Where the stress first reaches the strength, by the measure that gives the lowest load: these finish
# "…at ≈ N newtons". The percentile is of the whole part, supports and sharp corners included.
LOAD_IS = {"smooth": "the stress first reaches the strength away from the supports and sharp corners",
           "section": "the stress reaches the strength on every way from a loaded area to the supports",
           "p99": "the stress reaches the strength in 1 % of the part's volume (its 99th percentile, supports and sharp "
                  "corners included)"}


def verdict_text(sf: float, hot: float | None = None) -> str:
    """The words for a governing factor. `hot`: the factor at the highest stress away from the supports and sharp corners:
    with a hot spot under 1.2 the words never say there is margin (the factor itself is not changed by it)."""
    if sf >= 2 and hot is not None and hot < 1.2:
        return "holds, but a hot spot is close to the material's strength"
    return "holds with margin" if sf >= 2 else "holds, but the margin is thin" if sf >= 1.2 else "likely to fail"


def holds(sf: float, target: float) -> bool:
    """Whether a governing factor meets a target. Under 1 the material yields or breaks: no target makes that a pass."""
    return sf >= max(target, 1.0)


def _analyse_mesh(X: np.ndarray, tets: np.ndarray, fix_tris: np.ndarray, loads: list[dict], mat: dict,
                  gravity: dict | None = None, size: tuple[float, float, float] | None = None,
                  cg_maxiter: int = 800, direct_limit: int | None = None,
                  cases: list[dict] | None = None, slides: list[tuple] | None = None) -> dict:
    """Linear-static P2 analysis of any tetrahedral mesh (the core of `run_fea`).

    X (n, 3) vertices, tets (m, 4); `fix_tris` (k, 3): boundary triangles (vertex ids) held
    fixed; `loads`: [{tri: (j, 3) boundary triangles, force_n, direction: [x, y, z] | "normal"}];
    `mat`: a materials-table entry; `gravity`: {g, direction}; `size`: the part's bounding-box
    extents (for the deformation scale and the large-deflection note).

    Returns the solver-level fields of the `run_fea` result (material, mesh counts, results,
    surface, deform_scale, notes, solve time) plus `volume_mm3`, the meshed volume.

    `cases`: [{name, loads, gravity}] analyses several load cases on the same mesh and supports
    (the stiffness matrix and its preconditioner are built once). The fields above are then those
    of the governing case (the lowest `governing` safety factor), and the result gains `cases` (per case:
    name, results, surface fields, deform_scale, notes) and `envelope` (the worst value of every
    case at each point).

    `slides`: sliding supports as [(boundary triangles, bore axis or None)] (see
    `_Model.sliding`), enforced by a stiff spring along the surface normal; their reaction is
    part of `reaction_n`."""
    from skfem import Basis, ElementTetP2, FacetBasis, LinearForm, asm

    E, nu = float(mat["e_mpa"]), float(mat["nu"])
    strength = float(mat.get("yield_mpa") or mat["tensile_mpa"])
    mdl = _Model(X, tets, E, nu)
    m, sb, K, G, dx, edofs, ndof, lam, mu = mdl.m, mdl.sb, mdl.K, mdl.G, mdl.dx, mdl.edofs, mdl.ndof, mdl.lam, mdl.mu
    facets = mdl.facets
    fixed = mdl.fixed_dofs(fix_tris)
    Kp = None
    if slides:
        # stiff against the part: 1e4 × its own stiffness per unit area over one element size
        # (measured: the confined-bar closed form is met to 0.004 % at this value)
        h_el = float(np.cbrt(dx.sum() / m.nelements * 6 * math.sqrt(2)))
        Kp = sum(mdl.sliding(t, SLIDE_STIFFNESS * E / h_el, ax) for t, ax in slides)
        if not len(fixed):
            loose = mdl.free_motion(Kp)
            if loose:
                raise DesignError(f"The supports don't hold the part: it is free to {loose}. "
                                  "Add a fixed face, or a sliding support that stops that motion.")
        K = (K + Kp).tocsr()
    # `many` for several cases, and for every case inside `search_scope()` (the requirements solver); a single case
    # outside it calls the solver exactly as before
    solve = (_solver(K, fixed, sb.doflocs, cg_maxiter, direct_limit, many=True)
             if (cases and len(cases) > 1) or _SCOPE.get() is not None
             else _solver(K, fixed, sb.doflocs, cg_maxiter, direct_limit))
    local = _LocalStress(m, [fix_tris, *(t for t, _ in slides or [])])
    P, verts, btri = mdl.surface()
    vol_el = dx.sum(axis=1)
    corners = np.array([[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
    cb = Basis(m, ElementTetP2(), quadrature=(corners, np.full(4, 1 / 24)))
    Gc = np.stack([cb.basis[a][0].grad for a in range(10)])  # (10, 3, nel, 4 corners)
    fdm = "FDM" in mat["process"]
    sx, sy, sz = size if size is not None else tuple(float(v) for v in (X.max(axis=0) - X.min(axis=0)))
    bbd = math.sqrt(sx ** 2 + sy ** 2 + sz ** 2)

    def p99(vm_el: np.ndarray) -> float:
        # 99th percentile over element volume, robust to the singular hot spots at sharp corners
        order = np.argsort(vm_el)
        cdf = np.cumsum(vol_el[order]) / vol_el.sum()
        return float(vm_el[order][np.searchsorted(cdf, 0.99)])

    def rhs(loads: list[dict], grav: dict | None) -> tuple[np.ndarray, float, float]:
        """(load vector, the part's weight in N, the multiple of g) of one case."""
        g_mult = float(grav.get("g", 0)) if grav else 0.0
        f = np.zeros(ndof)
        for ld in loads:
            F = float(ld.get("force_n", 0))
            if not F or not len(ld["tri"]):
                continue
            fac = facets(ld["tri"])
            fb = FacetBasis(m, ElementTetP2(), facets=fac)
            tri = m.p[:, m.facets[:, fac]]  # (3 coords, 3 vertices, n)
            area = float(0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0], axis=0), axis=0).sum())
            d = ld.get("direction", [0, 0, -1])
            if d == "normal":  # pressure pushing into the faces
                for i in range(3):
                    f[i::3] += asm(LinearForm(lambda v, w, i=i: -F / area * w.n[i] * v), fb)
            else:
                dv = np.asarray(d, dtype=float)
                if dv.shape != (3,) or np.linalg.norm(dv) < 1e-12:
                    raise DesignError("Load direction must be a non-zero 3-vector or 'normal'.")
                phi = asm(LinearForm(lambda v, w: v), fb)
                for i in range(3):
                    f[i::3] += dv[i] / np.linalg.norm(dv) * F / area * phi
        weight_n = 0.0
        if g_mult:
            gd = np.asarray(grav.get("direction", [0, 0, -1]), dtype=float)
            if gd.shape != (3,) or np.linalg.norm(gd) < 1e-12:
                raise DesignError("Gravity direction must be a non-zero 3-vector.")
            gd /= np.linalg.norm(gd)
            # density g/cm³ → kg/mm³ (×1e-6); × 9.80665 m/s² → N/mm³
            b = float(mat["density"]) * 1e-6 * 9.80665 * g_mult
            phi = asm(LinearForm(lambda v, w: v), sb)  # ∫ v dV per scalar dof
            for i in range(3):
                f[i::3] += b * gd[i] * phi
            weight_n = b * float(phi.sum())
        return f, weight_n, g_mult

    def one(loads: list[dict], f: np.ndarray, weight_n: float, g_mult: float, u: np.ndarray, t_solve: float) -> dict:
        # equilibrium check: reactions at the supports must balance the applied loads
        r = K @ u - f
        react = np.array([r[fixed[fixed % 3 == k]].sum() for k in range(3)])
        if Kp is not None:  # what the sliding supports push back with
            rs = -(Kp @ u)
            react = react + np.array([rs[k::3].sum() for k in range(3)])
        app = np.array([f[k::3].sum() for k in range(3)])
        eq_err = float(np.linalg.norm(react + app) / max(np.linalg.norm(app), 1e-12))

        # strains/stresses at quadrature points → element von Mises (mean over points) + vertex average
        ue = u.reshape(-1, 3)[edofs]  # (nel, 10, 3)
        grad = np.einsum("Eai,ajEq->Eqij", ue, G, optimize=True)  # du_i/dx_j
        eps = 0.5 * (grad + grad.transpose(0, 1, 3, 2))
        tr = np.trace(eps, axis1=2, axis2=3)
        S = 2 * mu * eps + lam * tr[..., None, None] * np.eye(3)
        vm_q = _von_mises(S)  # (nel, nq)
        vm_el = vm_q.mean(axis=1)

        # surface stresses: evaluate each element's (linear) P2 stress field at its own corners and
        # average the tensors per vertex — exact for bending, where centroid averaging smears the
        # surface peak inward by ~20 %
        gc = np.einsum("Eai,ajEc->Ecij", ue, Gc, optimize=True)
        ec = 0.5 * (gc + gc.transpose(0, 1, 3, 2))
        Sc = 2 * mu * ec + lam * np.trace(ec, axis1=2, axis2=3)[..., None, None] * np.eye(3)  # (nel, 4, 3, 3)
        Sv = np.zeros((m.nvertices, 3, 3))
        cnt = np.zeros(m.nvertices)
        for k in range(4):
            np.add.at(Sv, m.t[k], Sc[:, k])
            np.add.at(cnt, m.t[k], 1)
        Sv /= np.maximum(cnt, 1)[:, None, None]
        vm_v = _von_mises(Sv)
        # Not the highest unaveraged corner value, though the solution does reach it: on a plate with a hole
        # (converged Kt about 3.09) that read 3.21 on a normal mesh and the averaged tensors 3.02
        vm_peak = float(max(vm_q.max(), vm_v.max()))
        disp = u.reshape(-1, 3)[sb.nodal_dofs[0]]  # vertex displacements (nvertices, 3)
        dmag = np.linalg.norm(disp, axis=1)

        vm_p99 = p99(vm_el)
        sf_peak = strength / vm_peak if vm_peak > 0 else math.inf
        sf_p99 = strength / vm_p99 if vm_p99 > 0 else math.inf
        max_d = _max_displacement(ue)
        loc = local.read([(ld["tri"], float(ld["force_n"])) for ld in loads if float(ld.get("force_n", 0)) and len(ld["tri"])], vm_el, vm_v, vm_q)
        sec, smooth = loc["section_von_mises_mpa"], loc["smooth_von_mises_mpa"]
        res = {
            "max_von_mises_mpa": vm_peak,
            "p99_von_mises_mpa": vm_p99,
            "max_displacement_mm": max_d,
            "safety_factor": sf_peak,
            "safety_factor_p99": sf_p99,
            **loc,
            "safety_factor_section": strength / sec if sec else None,
            "safety_factor_smooth": strength / smooth if smooth else None,
            "reaction_n": react.tolist(),
            "applied_n": app.tolist(),
            "equilibrium_error": eq_err,
            "body_force_n": weight_n,
            "gravity_g": g_mult,
        }
        gov = governing(res)
        return {
            "results": res,
            "von_mises": _b64(vm_v[verts].astype(np.float32)),
            "displacement": _b64(disp[verts].astype(np.float32)),
            "deform_scale": (0.08 * bbd / max_d) if max_d > 0 else 1.0,
            "notes": [n for n in (
                "Linear-static, small-displacement, isotropic material.",
                ("Sliding supports hold their faces only against moving in or out, without friction: a flat face "
                 "can slide, and a bore on one is a pin that can turn and slide along its axis. They also hold a "
                 "face that would lift off, which a real support would not.") if Kp is not None else "",
                (f"Includes the part's own weight ({weight_n:.3g} N" + (f" at {g_mult:g} g" if g_mult != 1 else "")
                 + ") as a body force.") if g_mult else "",
                ("Worked out for solid plastic: a print with few walls and a light infill is weaker. "
                 "FDM parts are anisotropic: strength across layers is often 50–70 % of the in-plane "
                 "value — orient the print so the highest stress runs along the layers.") if fdm else "",
                ("TPU is far from linear-elastic; treat these numbers as qualitative.") if mat["id"] == "tpu" else "",
                (f"The 99th-percentile safety factor is {sf_p99:.2f}, but {gov['reason']}. The verdict uses the lower figure.")
                if gov["reason"] and gov["safety_factor"] < 2 else "",
                _peak_note(loc, vm_peak, sf_peak) if vm_peak > 1.5 * vm_p99 else "",
                (f"Large deflection: {max_d:.3g} mm is {100 * max_d / max(sx, sy, sz):.0f} % of the part's "
                 "size — beyond small-displacement theory, so treat these numbers as approximate; the part is "
                 "likely too flexible for its job even if it doesn't break.")
                if max_d > 0.05 * max(sx, sy, sz) else "",
            ) if n],
            "solve_s": t_solve,
            "_vm_el": vm_el, "_vm_v": vm_v, "_dmag": dmag,
        }

    defs = ([(str(c.get("name") or f"Case {i + 1}"), c.get("loads") or [], c.get("gravity") or None)
             for i, c in enumerate(cases)] if cases else [("", loads, gravity or None)])
    prepared = [rhs(ld, g) for _, ld, g in defs]
    # the solve stage's wall time, measured once: the shared preconditioner and every case. With several
    # cases running at once their own durations overlap, so their sum is not the time the stage took.
    t_stage = time.perf_counter()
    solved = _solve_all(solve, [p[0] for p in prepared])
    t_stage = time.perf_counter() - t_stage
    runs = [(name, one(ld, *p, *s)) for (name, ld, _), p, s in zip(defs, prepared, solved)]
    gi = min(range(len(runs)), key=lambda i: governing(runs[i][1]["results"])["safety_factor"])
    name, a = runs[gi]
    out = {
        "material": {"id": mat["id"], "name": mat["name"], "e_mpa": E, "nu": nu, "strength_mpa": strength,
                     "strength_kind": "yield" if mat.get("yield_mpa") else "tensile"},
        "mesh": {"vertices": int(m.nvertices), "elements": int(m.nelements), "dofs": int(ndof),
                 "element": "10-node quadratic tetrahedron"},
        "volume_mm3": float(vol_el.sum()),
        "results": a["results"],
        "surface": {
            "positions": _b64(P[verts].astype(np.float32)),
            "indices": _b64(btri.astype(np.uint32)),
            "von_mises": a["von_mises"],
            "displacement": a["displacement"],
            "count": int(len(verts)),
        },
        "deform_scale": a["deform_scale"],
        "notes": a["notes"],
        "solve_s": t_stage,
        "verdict": verdict([(n, r["results"]) for n, r in runs]),
    }
    if cases:
        env_el = np.max([r["_vm_el"] for _, r in runs], axis=0)
        env_v = np.max([r["_vm_v"] for _, r in runs], axis=0)
        env_p99 = p99(env_el)
        env_peak = max(r["results"]["max_von_mises_mpa"] for _, r in runs)
        di = max(range(len(runs)), key=lambda i: runs[i][1]["results"]["max_displacement_mm"])
        out["results"] = {**a["results"], "case": name}
        # each case's own verdict too: the page shows one case at a time, and the run's verdict is the
        # lowest of all of them, which belongs to whichever case supplied it
        out["cases"] = [{"name": n, "results": r["results"], "von_mises": r["von_mises"],
                         "displacement": r["displacement"], "deform_scale": r["deform_scale"], "notes": r["notes"],
                         "verdict": verdict([(n, r["results"])])}
                        for n, r in runs]
        out["envelope"] = {
            "von_mises": _b64(env_v[verts].astype(np.float32)),
            "displacement_magnitude": _b64(np.max([r["_dmag"] for _, r in runs], axis=0)[verts].astype(np.float32)),
            "max_von_mises_mpa": env_peak,
            "p99_von_mises_mpa": env_p99,
            "safety_factor": strength / env_peak if env_peak > 0 else math.inf,
            "safety_factor_p99": strength / env_p99 if env_p99 > 0 else math.inf,
            "max_displacement_mm": runs[di][1]["results"]["max_displacement_mm"],
            "governing": name, "governing_index": gi,
            "governing_displacement": runs[di][0], "governing_displacement_index": di,
        }
        out["verdict"] = verdict([(n, r["results"]) for n, r in runs], out["envelope"]["safety_factor_p99"])
    return out


MAX_CASES = 8
SLIDE_STIFFNESS = 1e4  # sliding supports: spring stiffness in units of E / element size


def _slide_specs(shape: cq.Shape, sliders: list[int], tris) -> list[tuple]:
    """Sliding supports as (boundary triangles, bore axis or None), one per face. Flat faces use
    their own normal; round faces the exact radial direction. Other surfaces are refused: a
    spring along a cone's or a blend's normal isn't a support anyone builds."""
    if not sliders:
        return []
    info = {f["id"]: f for f in _faces_info(shape)}
    out = []
    for i in sliders:
        f = info.get(i)
        if f is None:
            raise DesignError(f"Face {i} doesn't exist on this part.")
        if f["type"] == "PLANE":
            out.append((tris([i]), None))
        elif f["type"] == "CYLINDER":
            out.append((tris([i]), (f["origin"], f["axis"])))
        else:
            raise DesignError("Sliding supports work on flat faces and on round bores or pins; "
                              f"face {i} is neither ({f['type'].lower()}).")
    return out


def _component(spec: dict, setup: dict):
    """The component an analysis runs on, with the render data: (rd, comp)."""
    if not available():
        raise DesignError("FEA isn't available on this server (the gmsh mesher isn't installed "
                          "for this platform).")
    rd, comps = build_components(spec)
    name = setup.get("component")
    comp = next((c for c in comps if c.name == name), None) if name else comps[0]
    if comp is None:
        raise DesignError(f"No component named '{name}'.")
    if comp.mesh_scale > 1:
        raise DesignError(NO_FEA_ON_THREADS)
    return rd, comp


NO_FEA_ON_THREADS = ("FEA isn't available for parts with real threads: resolving the thread "
                     "teeth would need around a million elements. Analyse an unthreaded variant.")


def _target_size(shape: cq.Shape, scale: float) -> float:
    """The element size a quality level starts from."""
    bb = shape.BoundingBox()
    return min((shape.Volume() * 6 * math.sqrt(2) / (5.5 * 4000)) ** (1 / 3) * scale, max(bb.xlen, bb.ylen, bb.zlen) / 6)


def _mesh_for(shape: cq.Shape, quality: str, table: dict | None = None, min_curvature: int = 10,
              tries: int = 6, strict: bool = True) -> tuple:
    """Mesh `shape` at the size its quality level asks for, coarsening until it fits the vertex
    budget. Returns (X, tets, surf, h). `strict` refuses a mesh more than three times over
    budget; without it the caller checks the size itself."""
    table = table or QUALITY
    # mesh size from the target vertex count, refined on curvature; coarsen if too large
    scale, curvature, budget = table.get(quality, table["normal"])
    h = _target_size(shape, scale)
    best = None   # (X, tets, surf, h) of the fewest nodes so far; best_i: its place in the search
    best_i = -1
    # in order: (h, curvature, nodes, skipped). Only the best mesh is kept: a rejected one is dropped as
    # soon as a better one is found, and a skipped size keeps only its lower bound on the nodes.
    tried: list[tuple] = []
    broke = 0   # sizes the mesher itself failed on, as against sizes that were too big
    for i in range(tries):
        X = tets = surf = None   # the previous candidate is either `best` or dropped
        try:
            X, tets, surf = _mesh(shape, h, curvature, max_nodes=budget * 1.25)
            tried.append((h, curvature, len(X), False))
        except _TooManyNodes as e:
            # Over budget on its surface alone: the next size, as below. Deliberate: gmsh never meshes
            # this volume, so if it would have failed there the search no longer stops with "couldn't
            # mesh" (as it did when every size was meshed whole) and a later size that fits is used.
            tried.append((h, curvature, e.nodes, True))
        except Exception:  # gmsh can fail when elements get coarse relative to small features
            broke += 1
            break
        if X is not None and (best is None or len(X) < len(best[0])):
            best, best_i = (X, tets, surf, h), i
        if X is not None and len(X) <= budget * 1.25:
            break
        h *= 1.3
        curvature = max(min_curvature, int(curvature * 0.8))
    X = tets = surf = None
    if best is None or len(best[0]) > budget * 1.25:
        # no size met the budget: the smallest mesh of all the sizes tried (the first of equals), as when each
        # was meshed whole. A skipped size is meshed now, fewest surface nodes first, until the surface alone
        # rules out the rest.
        for i in sorted((i for i, t in enumerate(tried) if t[3]), key=lambda i: tried[i][2]):
            if best is not None and tried[i][2] > len(best[0]):
                break
            if strict and tried[i][2] > budget * 3:
                break   # its surface alone is over the limit below: the volume is never meshed (nothing it would give is used)
            try:
                cand = (*_mesh(shape, tried[i][0], tried[i][1], max_nodes=budget * 3 if strict else None), tried[i][0])
            except _TooManyNodes:
                continue
            except Exception:
                broke += 1
                continue
            if best is None or (len(cand[0]), i) < (len(best[0]), best_i):
                best, best_i = cand, i
            cand = None
    if best is None:
        skipped = [t[2] for t in tried if t[3]]
        if skipped and broke:   # neither reason holds for every size, so neither is given as the reason
            raise DesignError(f"The mesher couldn't mesh this part for analysis: some element sizes would need too many nodes (the "
                              f"aim at this quality is about {int(budget * 1.25):,}), and meshing failed at others. Try the coarse mesh, or "
                              "analyse a simpler variant (fewer small holes, fillets and fine features).")
        if skipped:   # no size got a mesh because every size was over the budget on its surface alone: say so (not "couldn't mesh")
            raise DesignError(_too_many_elements(min(skipped), budget, "at least "))
        raise DesignError("The mesher couldn't mesh this part for analysis.")
    if strict and len(best[0]) > budget * 3:
        raise DesignError(_too_many_elements(len(best[0]), budget))
    return best


def _too_many_elements(nodes: int, budget: float, floor: str = "") -> str:
    """What was too big and what to change, for a mesh that no size could bring within the budget."""
    return (f"This part needs too many elements for an interactive analysis ({floor}{int(nodes):,} mesh nodes against about "
            f"{int(budget * 1.25):,} allowed at this quality, {int(budget * 3):,} at the very most): try the coarse mesh, or analyse a simpler variant "
            "(fewer small holes, fillets and fine features).")


def _check_case(loads: list, grav: dict | None, fixtures: list[int], label: str = "") -> tuple[float, set[int]]:
    """Validate one load case. Returns (gravity multiple, loaded face ids)."""
    pre = f"{label}: " if label else ""
    g_mult = float(grav.get("g", 0)) if grav else 0.0
    if grav and not 0 <= g_mult <= 1000:
        raise DesignError(pre + "Acceleration must be between 0 and 1000 g.")
    has_force = any(abs(float(ld.get("force_n", 0))) > 0 and ld.get("faces") for ld in loads)
    if not has_force and not g_mult:
        raise DesignError(pre + "Add a load: pick the faces it acts on and a force in newtons.")
    load_faces = {int(i) for ld in loads for i in ld.get("faces") or []}
    if load_faces & set(fixtures):
        raise DesignError(pre + "A face can't be both fixed and loaded.")
    return g_mult, load_faces


def run_fea(spec: dict, setup: dict) -> dict:
    """Run a linear-static analysis. `setup`:
    {component?: name, fixtures: [face ids], sliders?: [face ids], loads: [{faces: [ids], force_n: N,
     direction: [x, y, z] | "normal"}], quality?: coarse|normal|fine,
     gravity?: {g: multiple of standard gravity, direction: [x, y, z]},
     cases?: [{name?, loads: [...], gravity?}]}

    `gravity` adds the part's own weight as a body force ρ·g·a on every element (a = 1 for
    self-weight; larger values model steady acceleration, e.g. 3 g in a vehicle).

    `sliders` are faces on sliding supports: held against moving in or out, free to slide in
    their own plane, without friction. A flat face rests on a surface; a bore sits on a pin.
    At least one fixed or sliding face is needed, and together they must hold the part.

    `cases` (up to 8) replaces `loads`/`gravity` with several load cases on the same supports
    and mesh. The result is then the governing case's (lowest p99 safety factor; its name is in
    results.case), plus `cases` (one entry per case with its own results and surface fields)
    and `envelope` (the worst value of any case at each point, and which case governs)."""
    t0 = time.perf_counter()
    rd, comp = _component(spec, setup)
    fixtures = [int(i) for i in setup.get("fixtures") or []]
    sliders = [int(i) for i in setup.get("sliders") or []]
    scope = _SCOPE.get()
    memo_key = None
    if scope is not None:
        try:
            memo_key = json.dumps([rd.canonical(), comp.name, fixtures, sliders, setup.get("quality", "normal"), setup.get("loads"),
                                   setup.get("gravity"), setup.get("cases"),
                                   [str(c.get("name") or "")[:60] for c in setup.get("cases") or []]],  # the labels as printed
                                  sort_keys=True, default=_key_value)
        except (TypeError, ValueError):
            memo_key = None   # a value the key can not encode faithfully: this analysis is run, never replayed or kept
        if memo_key is not None and memo_key in scope["runs"]:
            scope["hits"] += 1
            return copy.deepcopy(scope["runs"][memo_key])
    if not fixtures and not sliders:
        raise DesignError("Pick at least one fixed face — without supports the part would just fly away.")
    if set(fixtures) & set(sliders):
        raise DesignError("A face can't be both fixed and on a sliding support.")
    cases = setup.get("cases") or None
    if cases:
        if len(cases) > MAX_CASES:
            raise DesignError(f"At most {MAX_CASES} load cases per analysis.")
        defs = [(str(c.get("name") or f"Case {i + 1}")[:60], c.get("loads") or [], c.get("gravity") or None)
                for i, c in enumerate(cases)]
        if len({n for n, _, _ in defs}) != len(defs):
            raise DesignError("Load cases need different names.")
    else:
        defs = [("", setup.get("loads") or [], setup.get("gravity") or None)]
    load_faces: set[int] = set()
    g_of = []
    for n, loads, grav in defs:
        g_mult, lf = _check_case(loads, grav, fixtures, n)
        load_faces |= lf
        g_of.append(g_mult)
    if load_faces & set(sliders):
        raise DesignError("A face can't be both on a sliding support and loaded.")

    mat = get_material(comp.material or rd.spec.material)
    shape = comp.shape
    bb = shape.BoundingBox()
    X, tets, surf, h = _mesh_for(shape, setup.get("quality", "normal"))
    t_mesh = time.perf_counter() - t0

    fmap = _match_faces(shape, surf, sorted(set(fixtures) | set(sliders) | load_faces))

    def tris(ids) -> np.ndarray:
        return np.concatenate([surf[fmap[i]][2] for i in ids]) if ids else np.zeros((0, 3), np.int64)

    slides = _slide_specs(shape, sliders, tris)

    def mesh_loads(loads: list) -> list[dict]:
        out = []
        for ld in loads:
            ids = [int(i) for i in ld.get("faces") or []]
            if not float(ld.get("force_n", 0)) or not ids:
                continue
            out.append({"tri": tris(ids), "force_n": float(ld["force_n"]),
                        "direction": ld.get("direction", [0, 0, -1])})
        return out

    size = (bb.xlen, bb.ylen, bb.zlen)
    if cases:
        a = _analyse_mesh(X, tets, tris(fixtures), [], mat, None, size,
                          cases=[{"name": n, "loads": mesh_loads(loads), "gravity": grav if g else None}
                                 for (n, loads, grav), g in zip(defs, g_of)], slides=slides)
    else:
        a = _analyse_mesh(X, tets, tris(fixtures), mesh_loads(defs[0][1]), mat, defs[0][2] if g_of[0] else None, size,
                          slides=slides)
    vol_exact = float(engine_volume(shape, comp.adaptive_volume))
    geo = {"volume_mm3": vol_exact, "mass_g": float(vol_exact * mat["density"] / 1000)}
    out = {
        "component": comp.name,
        "material": a["material"],
        "mesh": {**a["mesh"], "size_mm": round(h, 3)},
        "results": {**geo, **a["results"]},
        "verdict": a["verdict"],
        "surface": a["surface"],
        "deform_scale": a["deform_scale"],
        "notes": a["notes"],
        "timing_ms": {"mesh": round(t_mesh * 1000), "solve": round(a["solve_s"] * 1000),
                      "total": round((time.perf_counter() - t0) * 1000)},
    }
    if cases:
        env = a["envelope"]
        out["cases"] = [{**c, "results": {**geo, **c["results"]}} for c in a["cases"]]
        out["envelope"] = env
        out["notes"] = [*a["notes"],
                        f"{len(defs)} load cases on the same supports. " + (
                            f"The verdict rests on '{env['governing']}', the case with the lowest safety factor, and it is the "
                            "case shown first. " if a["verdict"]["case"] else
                            "The verdict rests on the envelope, which is worse than any one case; the case shown first is "
                            f"'{env['governing']}', the one with the lowest safety factor. ") +
                        f"The envelope takes the highest stress of any "
                        f"case at each point: safety factor {env['safety_factor_p99']:.3g}. The cases are analysed "
                        "separately, not added together."]
    if memo_key is not None:
        scope["runs"][memo_key] = copy.deepcopy(out)
    return out


# ----------------------------------------------------------------------------- modal
# Frequencies are a property of the whole part and settle on a coarser mesh than surface
# stresses do, and the eigen-solve needs a sparse factorisation whose cost grows roughly with
# the square of the mesh size (an AMG-preconditioned iterative eigen-solve was measured at
# 40–120 s where this takes 1–13 s). So the frequency analysis meshes more coarsely than the
# static one. Measured on the default bracket: the normal level is 2 % above the fine one and
# 3 % above the static analysis's fine mesh (a coarser mesh is stiffer, so frequencies come
# out slightly high); on a slender beam all three levels are within 0.4 % of beam theory.
# (× target size, curvature refinement, vertex budget)
MODAL_QUALITY = {"coarse": (3.5, 10, 800), "normal": (2.8, 10, 1200), "fine": (2.0, 12, 2000)}
MODAL_DOF_LIMIT = 75_000


def modal(spec: dict, setup: dict) -> dict:
    """Natural frequencies and mode shapes of a part. `setup`:
    {component?: name, fixtures?: [face ids], sliders?: [face ids], quality?: coarse|normal|fine, modes?: 1–12}

    Solves K φ = ω² M φ on the same quadratic-tetrahedron mesh as the static analysis, with the
    consistent mass matrix, by shift-invert Lanczos on a sparse factorisation. With no fixed
    faces the part is free in space: its six rigid-body modes (0 Hz) are left out.

    Per mode: frequency, the share of its motion along x/y/z, and the effective modal mass per
    direction as a fraction of the part's mass (how strongly a base vibration in that direction
    excites the mode; the fractions of all modes add up to 1 per direction). Mode shapes are
    returned on the surface, scaled to a largest displacement of 1 — a mode has a shape but no
    amplitude of its own."""
    t0 = time.perf_counter()
    rd, comp = _component(spec, setup)
    fixtures = [int(i) for i in setup.get("fixtures") or []]
    sliders = [int(i) for i in setup.get("sliders") or []]
    if set(fixtures) & set(sliders):
        raise DesignError("A face can't be both fixed and on a sliding support.")
    n_modes = int(setup.get("modes") or 6)
    if not 1 <= n_modes <= 12:
        raise DesignError("Ask for between 1 and 12 modes.")
    mat = get_material(comp.material or rd.spec.material)
    shape = comp.shape
    bb = shape.BoundingBox()
    X, tets, surf, h = _mesh_for(shape, setup.get("quality", "normal"), MODAL_QUALITY, min_curvature=6, tries=9,
                                 strict=False)
    h0 = _target_size(shape, MODAL_QUALITY.get(setup.get("quality", "normal"), MODAL_QUALITY["normal"])[0])
    t_mesh = time.perf_counter() - t0
    fmap = _match_faces(shape, surf, sorted(set(fixtures) | set(sliders)))

    def tris(ids) -> np.ndarray:
        return np.concatenate([surf[fmap[i]][2] for i in ids]) if ids else np.zeros((0, 3), np.int64)

    out = _modal_mesh(X, tets, tris(fixtures), mat, n_modes, (bb.xlen, bb.ylen, bb.zlen),
                      _slide_specs(shape, sliders, tris))
    return {
        "component": comp.name,
        "material": out["material"],
        "mesh": {**out["mesh"], "size_mm": round(h, 3)},
        "mass_g": float(engine_volume(shape, comp.adaptive_volume) * mat["density"] / 1000),
        "free": not fixtures and not sliders,
        "rigid_body_modes": out["rigid_body_modes"],
        "modes": out["modes"],
        "surface": out["surface"],
        "deform_scale": out["deform_scale"],
        "notes": out["notes"] + ([f"The mesh was coarsened to {h:.3g} mm from the {h0:.3g} mm this level asks for, to keep the "
                                  "analysis quick."] if h > 1.01 * h0 else []),
        "timing_ms": {"mesh": round(t_mesh * 1000), "solve": round(out["solve_s"] * 1000),
                      "total": round((time.perf_counter() - t0) * 1000)},
    }


def _modal_mesh(X: np.ndarray, tets: np.ndarray, fix_tris: np.ndarray, mat: dict, n_modes: int = 6,
                size: tuple[float, float, float] | None = None, slides: list[tuple] | None = None) -> dict:
    """Natural frequencies of any tetrahedral mesh (the core of `modal`); arguments as in
    `_analyse_mesh`."""
    from scipy.sparse.linalg import LinearOperator, eigsh, splu

    E, nu = float(mat["e_mpa"]), float(mat["nu"])
    rho = float(mat["density"]) * 1e-9  # g/cm³ → t/mm³: with N and mm, ω comes out in rad/s
    mdl = _Model(X, tets, E, nu)
    if mdl.ndof > MODAL_DOF_LIMIT:
        raise DesignError("This part needs too many elements for an interactive frequency analysis "
                          f"({mdl.ndof:,} unknowns even on the coarsest mesh that resolves its details).")
    M = mdl.mass(rho)
    fixed = mdl.fixed_dofs(fix_tris)
    free = np.setdiff1d(np.arange(mdl.ndof), fixed)
    Kt = mdl.K
    sliding = bool(slides)
    if sliding:
        h_el = float(np.cbrt(mdl.dx.sum() / mdl.m.nelements * 6 * math.sqrt(2)))
        Kt = (mdl.K + sum(mdl.sliding(t, SLIDE_STIFFNESS * E / h_el, ax) for t, ax in slides)).tocsr()
    A = Kt[free][:, free].tocsc()
    B = M[free][:, free].tocsc()
    is_free = not len(fixed)
    t1 = time.perf_counter()
    # shift-invert about σ ≤ 0: (K − σM)⁻¹ M has the lowest modes as its largest eigenvalues.
    # A small negative shift keeps the matrix positive definite when nothing is held (K alone
    # is singular then: six rigid-body modes).
    sigma = -1e-6 * A.diagonal().sum() / B.diagonal().sum() if is_free else 0.0
    lu = splu((A - sigma * B).tocsc() if sigma else A)
    k = min(n_modes + (6 if is_free else 0), len(free) - 2)
    w, V = eigsh(A, k=k, M=B, sigma=sigma, which="LM",
                 OPinv=LinearOperator(A.shape, matvec=lu.solve, dtype=float))
    order = np.argsort(w)
    w, V = w[order], V[:, order]
    rigid = int((np.abs(w) < 1e-6 * max(float(w.max()), 1e-300)).sum()) if is_free else 0
    w, V = w[rigid:rigid + n_modes], V[:, rigid:rigid + n_modes]
    t_solve = time.perf_counter() - t1

    total_mass = float(M[0::3][:, 0::3].sum())  # tonnes
    P, verts, btri = mdl.surface()
    sx, sy, sz = size if size is not None else tuple(float(v) for v in (X.max(axis=0) - X.min(axis=0)))
    modes = []
    for i in range(len(w)):
        phi = np.zeros(mdl.ndof)
        phi[free] = V[:, i]
        Mphi = M @ phi
        gen = float(phi @ Mphi)  # eigsh returns M-normalised vectors; don't rely on it
        gamma = np.array([Mphi[d::3].sum() for d in range(3)])
        motion = np.array([float(phi[d::3] @ Mphi[d::3]) for d in range(3)]) / gen
        res = float(np.linalg.norm(A @ V[:, i] - w[i] * (B @ V[:, i])) / max(np.linalg.norm(A @ V[:, i]), 1e-300))
        d = phi.reshape(-1, 3)[mdl.sb.nodal_dofs[0]]
        peak = float(np.linalg.norm(d, axis=1).max())
        d = d / peak if peak > 0 else d
        # a mode's sign is arbitrary: make the largest displacement point along a positive axis
        j = int(np.argmax(np.linalg.norm(d, axis=1)))
        if d[j][int(np.argmax(np.abs(d[j])))] < 0:
            d = -d
        f = math.sqrt(max(float(w[i]), 0.0)) / (2 * math.pi)
        modes.append({"index": i + 1, "frequency_hz": f, "period_ms": 1000 / f if f > 0 else math.inf,
                      "motion": motion.tolist(),
                      "effective_mass_fraction": (gamma ** 2 / gen / total_mass).tolist(),
                      "residual": res,
                      "displacement": _b64(d[verts].astype(np.float32))})
    fdm = "FDM" in mat["process"]
    return {
        "material": {"id": mat["id"], "name": mat["name"], "e_mpa": E, "nu": nu, "density": float(mat["density"])},
        "mesh": {"vertices": int(mdl.m.nvertices), "elements": int(mdl.m.nelements), "dofs": int(mdl.ndof),
                 "element": "10-node quadratic tetrahedron"},
        "rigid_body_modes": rigid,
        "modes": modes,
        "surface": {"positions": _b64(P[verts].astype(np.float32)), "indices": _b64(btri.astype(np.uint32)),
                    "count": int(len(verts))},
        "deform_scale": 0.08 * math.sqrt(sx ** 2 + sy ** 2 + sz ** 2),
        "notes": [n for n in (
            "Undamped linear vibration: stiffness and consistent mass of the solid part, isotropic material.",
            (f"Nothing is held, so the part is free in space: its {rigid} rigid-body modes at 0 Hz are left out."
             if is_free and not sliding else
             f"The sliding supports leave {rigid} rigid motion{'s' if rigid != 1 else ''} free (0 Hz), left out here."
             if is_free and rigid else
             "Supports are ideal: fixed faces are held rigidly and sliding ones have no friction; a real joint is "
             "softer, so real frequencies are a little lower." if sliding else
             "Fixed faces are held rigidly; a real joint is softer, so real frequencies are a little lower."),
            "A mode shape has no amplitude of its own: the animation shows the shape, not how far it moves.",
            "One mesh was used: these frequencies were not checked on a finer mesh. A coarser mesh reads high, the higher "
            "modes most; run the fine level to see how much they move.",
            ("Printed parts are less stiff than solid plastic (infill, layer bonding), so expect lower frequencies "
             "than these.") if fdm else "",
            ("TPU's stiffness depends strongly on strain rate; treat these numbers as qualitative.") if mat["id"] == "tpu" else "",
        ) if n],
        "solve_s": t_solve,
    }


# ----------------------------------------------------------------------------- convergence
def convergence(spec: dict, setup: dict, on_event=None) -> dict:
    """The same analysis on the coarse, normal and fine meshes. Quadratic tets converge fast on
    smooth stress fields, so p99 stress and deflection should settle; the *peak* stress at a sharp
    re-entrant corner is a singularity and keeps rising with refinement — reported, not hidden."""
    rows = []
    peak_at = None
    for q in ("coarse", "normal", "fine"):
        r = run_fea(spec, {**setup, "quality": q})
        row = {"quality": q, "elements": r["mesh"]["elements"], "dofs": r["mesh"]["dofs"],
               "size_mm": r["mesh"]["size_mm"], "p99_von_mises_mpa": r["results"]["p99_von_mises_mpa"],
               "max_von_mises_mpa": r["results"]["max_von_mises_mpa"],
               "max_displacement_mm": r["results"]["max_displacement_mm"],
               "safety_factor_p99": r["results"]["safety_factor_p99"], "ms": r["timing_ms"]["total"]}
        rows.append(row)
        peak_at = r["results"].get("peak_at")
        if on_event is not None:
            try:
                on_event({"type": "row", **row})
            except Exception:  # noqa: BLE001
                pass

    def change(k):
        a, b = rows[1][k], rows[2][k]
        return abs(b - a) / max(abs(b), 1e-30)

    d_stress, d_disp, d_peak = change("p99_von_mises_mpa"), change("max_displacement_mm"), change("max_von_mises_mpa")
    worst = max(d_stress, d_disp)
    verdict = ("converged" if worst < 0.05 else "nearly converged" if worst < 0.15 else "not converged")
    text = (f"Normal → fine mesh: p99 stress changes {100 * d_stress:.1f} %, max deflection "
            f"{100 * d_disp:.1f} %. ")
    text += {"converged": "The normal mesh is good enough for these two numbers.",
             "nearly converged": "Use the fine mesh for decisions close to the limit.",
             "not converged": "The mesh is still too coarse for this geometry — trust the fine-mesh "
                              "result only as a lower bound on stress."}[verdict]
    if d_peak > 0.15 and d_peak > 2 * worst:
        text += f" The peak stress keeps changing ({100 * d_peak:.0f} %): " + (
            "it is not at a sharp corner or a support, so this mesh does not resolve it yet." if peak_at == "smooth" else
            f"it sits {'at a rigid support' if peak_at == 'support' else 'on a sharp corner'}, where linear elasticity has "
            "no finite answer — that is why the safety factor uses the p99.")
    return {"rows": rows, "change_stress": d_stress, "change_disp": d_disp, "change_peak": d_peak,
            "verdict": verdict, "text": text}


# What a first estimate carries: the figures and the verdict, never the surface fields a result is drawn from.
ESTIMATE_KEYS = ("component", "material", "mesh", "results", "verdict", "timing_ms")


def estimate(spec: dict, setup: dict) -> dict:
    """A first estimate of the analysis `setup` describes: its figures and verdict on the coarse mesh
    (`ESTIMATE_KEYS` of that `run_fea`, without the fields a result is drawn or stored from), whatever
    mesh `setup` names. One solve and nothing after it: the caller that wants a finer answer runs that
    itself, as a job of its own that it can leave or be refused (a second solve inside this job could
    not be stopped once its listener had gone)."""
    first = run_fea(spec, {**setup, "quality": "coarse"})
    return {k: first[k] for k in ESTIMATE_KEYS}


# ----------------------------------------------------------------------------- presets
def _faces_info(shape: cq.Shape) -> list[dict]:
    """Per B-rep face: type, area, centre, plane normal, and for cylinders radius/axis and
    whether it is a hole (outward normal points toward the axis) or a convex round."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED

    out = []
    for i, f in enumerate(shape.Faces()):
        d = {"id": i, "type": f.geomType(), "area": f.Area(), "center": np.array(f.Center().toTuple())}
        ad = BRepAdaptor_Surface(f.wrapped)
        u = (ad.FirstUParameter() + ad.LastUParameter()) / 2
        v = (ad.FirstVParameter() + ad.LastVParameter()) / 2
        props = BRepLProp_SLProps(ad, u, v, 1, 1e-6)
        if props.IsNormalDefined():
            n = props.Normal()
            nv = np.array([n.X(), n.Y(), n.Z()]) * (-1 if f.wrapped.Orientation() == TopAbs_REVERSED else 1)
            p = props.Value()
            pv = np.array([p.X(), p.Y(), p.Z()])
            d["normal"] = nv
            if d["type"] == "CYLINDER":
                cy = ad.Cylinder()
                a, o = cy.Axis().Direction(), cy.Axis().Location()
                av, ov = np.array([a.X(), a.Y(), a.Z()]), np.array([o.X(), o.Y(), o.Z()])
                foot = ov + av * np.dot(pv - ov, av)
                d.update(radius=cy.Radius(), axis=av, origin=ov, hole=float(np.dot(nv, foot - pv)) > 0,
                         span=abs(ad.LastUParameter() - ad.FirstUParameter()))  # angular extent, rad
        out.append(d)
    return out


def suggest(spec: dict) -> dict:
    """A physically sensible starting setup for the part type (the user can change it):
    which faces are fixed, which carry the load, the direction, and a sentence saying so."""
    rd, comps = build_components(spec)
    c = comps[0]
    if c.mesh_scale > 1:  # say so now, not after proposing faces that Run then refuses (judge-pass log #51)
        raise DesignError(NO_FEA_ON_THREADS)
    fs = _faces_info(c.shape)
    t = rd.spec.template
    p = rd.params
    planes = [f for f in fs if f["type"] == "PLANE" and "normal" in f]
    holes = [f for f in fs if f.get("hole")]

    def facing(axis: int, sign: int, extreme: str):
        cand = [f for f in planes if f["normal"][axis] * sign > 0.99]
        if not cand:
            return []
        ext = (min if extreme == "min" else max)(f["center"][axis] for f in cand)
        return [f for f in cand if abs(f["center"][axis] - ext) < 1e-6]

    def largest(fl):
        return max(fl, key=lambda f: f["area"]) if fl else None

    fix: list[dict] = []
    load: list[dict] = []
    direction: list[float] | str = [0.0, 0.0, -1.0]
    text = ""
    if t == "bracket":
        wall_holes = [f for f in holes if abs(f["axis"][0]) > 0.99]
        fix = wall_holes or facing(0, -1, "min")
        shelf = largest([f for f in planes if f["normal"][2] > 0.99 and f["center"][2] < p["upright_height"] / 2])
        load = [shelf] if shelf else []
        text = (f"bolted to a wall through its {len(wall_holes)} upright holes" if wall_holes
                else "clamped at its back face") + "; the load pushes down on the shelf"
    elif t == "mounting_plate":
        zholes = [f for f in holes if abs(f["axis"][2]) > 0.99]
        if zholes:  # the holes farthest from the centre are the mounting bolts
            rmax = max(np.hypot(*f["center"][:2]) for f in zholes)
            fix = [f for f in zholes if np.hypot(*f["center"][:2]) > rmax - 1e-3]
        else:
            fix = facing(2, -1, "min")
        top = largest(facing(2, 1, "max"))
        load = [top] if top else []
        text = f"bolted at its {len(fix)} outermost holes; the load presses on the top face"
    elif t == "bearing_housing":
        bores = sorted([f for f in holes if f["radius"] > 4], key=lambda f: -f["area"])
        pocket = bores[0] if bores else None
        bolts = [f for f in holes if f["radius"] <= 4 and f is not pocket]
        fix = bolts or facing(2, -1, "min")
        load = [pocket] if pocket is not None else []
        direction = [0.0, 0.0, -1.0] if p["style"] == "pillow_block" else [1.0, 0.0, 0.0]
        text = (f"bolted through its {len(bolts)} mounting holes; a radial shaft load acts on the "
                "bearing pocket") + (" (downwards)" if p["style"] == "pillow_block" else " (sideways)")
    elif t == "motor_mount":
        fix = [f for f in holes if abs(f["axis"][2]) > 0.99]                           # the foot holes
        load = [f for f in holes if abs(f["axis"][0]) > 0.99 and f["radius"] < 5]      # the four motor screws
        text = (f"bolted down through its {len(fix)} foot holes; the motor's weight hangs on the "
                f"{len(load)} screw holes of the face plate")
    elif t == "snap_fit":
        fix = facing(2, -1, "min")                                                      # the base's underside
        x_land = p["thickness"] + p["undercut"]
        load = [f for f in planes if abs(f["normal"][0]) > 0.99 and abs(f["center"][0] - x_land) < 1e-6 and f["center"][2] > 0]
        direction = [-1.0, 0.0, 0.0]
        text = "held by its base; the hook is pushed sideways, as it is while the parts are pushed together"
    elif t == "sheet_metal_bracket":
        # holes in the base flange (it lies flat, from z = 0 to T); the load hangs on every other full
        # hole: the upright of an L, the middle and end flanges of a U or Z (not the inside of a bend)
        fix = [f for f in holes if abs(f["axis"][2]) > 0.99 and f["center"][2] < p["thickness"] + 1e-6]
        load = [f for f in holes if f not in fix and f.get("span", 0) > 6.2]
        text = (f"bolted down through the {len(fix)} holes of its base flange; the load hangs on the "
                f"{len(load)} holes of the " + ("upright" if p.get("form", "l_bracket") == "l_bracket" else "other flanges"))
    if t == "custom":  # a part made by an everyday-object recipe is held and loaded as it is used (forge/everyday.py)
        from . import everyday

        fix, load, direction, text = everyday.supports(spec, fs) or (fix, load, direction, text)
    if not fix or not load:
        fix = facing(2, -1, "min")
        top = largest(facing(2, 1, "max"))
        load = [top] if top else []
        direction = [0.0, 0.0, -1.0]
        text = "standing on its bottom face; the load pushes down on its top face"
    if not fix or not load:
        raise DesignError("No obvious supports for this shape — pick the fixed and loaded faces yourself.")
    return {"component": c.name, "fixtures": [f["id"] for f in fix], "load_faces": [f["id"] for f in load],
            "direction": direction, "description": text[0].upper() + text[1:] + "."}


# ----------------------------------------------------------------------------- sizing
SIZING = {"bracket": "thickness", "mounting_plate": "thickness", "bearing_housing": "wall",
          "enclosure": "wall", "custom": "height"}


def _size(spec: dict) -> float:
    bb = build_components(spec)[1][0].shape.BoundingBox()
    return max(bb.xlen, bb.ylen, bb.zlen)


def optimize(spec: dict, load_n: float, target_sf: float = 2.0, param: str | None = None,
             direction: list[float] | str | None = None, max_deflection_mm: float | None = None,
             on_event=None) -> dict:
    """Lightest value of one sizing parameter that reaches `target_sf` under `load_n` with the suggested
    supports, by every strength figure: the 99th-percentile stress, the section from the loaded areas to
    the supports, and the hot spot away from the supports and sharp corners (`verdict`'s `load_factor`;
    without a hot-spot figure, the first two). The analysis verdict is laxer: a hot spot there counts only
    once it is over the strength (`governing`).

    Stress falls monotonically as the section grows, so: evaluate the current value, expand
    up (×1.5) or down until the target is bracketed, then bisect to 0.1 mm with coarse-mesh
    FEA; then confirm the winner on the fine mesh, which reads lower than the coarse one (a hot
    spot much lower: on the default bracket at 147 N and 4.4 mm, 1.31 on the normal mesh and 1.10
    on the fine). Short on the fine mesh, it jumps by the shortfall (stress ∝ 1/t²) until a size
    holds, then bisects on the fine mesh to 0.1 mm; the last run is always the fine-mesh confirmation of the
    answer (run once more if the bisection ended below it). The answer is the fine mesh's."""
    from .spec import resolve

    rd = resolve(spec)
    if not rd.ok:
        raise DesignError("The design is invalid.", rd.errors)
    t = rd.spec.template
    name = param or SIZING.get(t)
    if not name or name not in rd.params:
        from .templates import TEMPLATES

        raise DesignError(f"Sizing isn't available for a {rd.template.name}: it has no single thickness to size. "
                          "It works on: " + ", ".join(TEMPLATES[k].name for k in sorted(SIZING)) + ".")
    if t == "custom" and rd.params["base_shape"] not in ("box", "cylinder", "tube"):
        raise DesignError("Sizing works on box, cylinder and tube custom parts.")
    if not 0 < load_n <= 1e6 or not 1 <= target_sf <= 20:
        raise DesignError("Load must be positive and the safety factor between 1 and 20.")
    prm = rd.template.param(name)
    x0 = float(rd.params[name])
    lo_bound, hi_bound = float(prm.min or 0.5), float(prm.max or 1000)
    log: list[dict] = []
    cache: dict[float, dict | None] = {}
    phase = "bracket"

    def emit(ev: dict) -> None:
        if on_event is not None:
            try:
                on_event(ev)
            except Exception:  # noqa: BLE001 — a lost progress message must never fail the sizing
                pass

    emit({"type": "start", "param": name, "label": prm.label, "unit": prm.unit, "from": x0,
          "target_sf": target_sf, "max_deflection_mm": max_deflection_mm, "load_n": load_n,
          "min": lo_bound, "max": hi_bound})

    def variant(x: float) -> dict:
        v = json.loads(json.dumps(rd.canonical()))
        v["params"][name] = round(x, 2)
        return v

    def evaluate(x: float, quality: str = "coarse", again: bool = False) -> dict | None:
        x = round(x, 2)
        key = (x, quality)
        if key in cache and not again:
            return cache[key]
        v = variant(x)
        if not resolve(v).ok:
            cache[key] = None
            log.append({"value": x, "valid": False})
            emit({"type": "eval", "phase": phase, "value": x, "valid": False, "quality": quality})
            return None
        g = suggest(v)
        r = run_fea(v, {"fixtures": g["fixtures"], "quality": quality,
                        "loads": [{"faces": g["load_faces"], "force_n": load_n,
                                   "direction": direction or g["direction"]}]})
        # `sf` is the factor that decides, so what is shown is what was sized for
        # (`load_factor`: how many times the load the stress first reaches the strength, see `verdict`)
        # `sf`: the lowest of the three figures, the one sized for; `basis` says which (`LOAD_IS`)
        v, rr = verdict([("", r["results"])]), r["results"]
        res = {"value": x, "valid": True, "sf": v["load_factor"], "basis": v["load_basis"],
               "load_factor": v["load_factor"], "load_is": v["load_is"],
               **{f"sf_{k}": None if rr.get(f"safety_factor_{k}") is None else float(rr[f"safety_factor_{k}"]) for k in LOAD_IS},
               "mass_g": r["results"]["mass_g"], "max_disp_mm": r["results"]["max_displacement_mm"],
               "quality": quality, "setup": g["description"]}
        res["ok"] = ok(res)
        cache[key] = res
        log.append(res)
        emit({"type": "eval", "phase": phase, **{k: v for k, v in res.items() if k != "setup"}, "n": len(log)})
        return res

    def ok(r):  # strength and (optionally) stiffness both improve monotonically with size
        return (r is not None and holds(r["sf"], target_sf)
                and (not max_deflection_mm or r["max_disp_mm"] <= max_deflection_mm))

    start = evaluate(x0)
    if start is None:
        raise DesignError("The current design can't be analysed.")
    lo, hi = (None, x0) if ok(start) else (x0, None)
    x = x0
    for _ in range(8):  # bracket the target
        x = x / 1.5 if hi is not None and lo is None else x * 1.5
        x = min(max(x, lo_bound), hi_bound)
        r = evaluate(x)
        if ok(r):
            hi = x if hi is None or x < hi else hi
        else:
            lo = x if lo is None or x > lo else lo
        if lo is not None and hi is not None:
            break
        if x in (lo_bound, hi_bound):
            break
    if hi is None:
        raise DesignError(f"Even at {name.replace('_', ' ')} = {x:g} {prm.unit} the part doesn't reach safety factor "
                          f"{target_sf:g}" + (f" with ≤ {max_deflection_mm:g} mm deflection" if max_deflection_mm else "")
                          + " — the safety factor stays below target; the load needs a different design (or another material).")
    if lo is None:
        lo = lo_bound
    phase = "bisect"
    while hi - lo > 0.1:  # bisection to 0.1 mm
        mid = (lo + hi) / 2
        if ok(evaluate(mid)):
            hi = mid
        else:
            lo = mid
    best = round(hi + 0.049, 1)  # round up to a printable 0.1 mm, unless the 0.1 mm below it also holds
    if best - 0.1 > lo + 1e-9 and best - 0.1 >= lo_bound and ok(evaluate(round(best - 0.1, 1))):
        best = round(best - 0.1, 1)
    # the search mesh's reading of the size it chose (already run, unless rounding moved it), to set beside the fine mesh's
    searched = evaluate(best)
    phase = "confirm"
    first = final = evaluate(best, "fine")
    if final is not None and not ok(final):
        # the fine mesh decides: jump by the shortfall (SF ∝ t²) until a size holds, then bisect to 0.1 mm
        short_at = best
        for _ in range(6):
            short = max(target_sf / final["sf"],
                        (final["max_disp_mm"] / max_deflection_mm) ** 0.5 if max_deflection_mm else 1.0)
            best = min(max(round(best * short ** 0.5 + 0.049, 1), round(best + 0.1, 1)), hi_bound)
            final = evaluate(best, "fine")
            if final is None or ok(final) or best >= hi_bound:
                break
            short_at = best
        while final is not None and ok(final) and best - short_at > 0.1 + 1e-9:
            mid = round((best + short_at) / 2, 1)
            r = evaluate(mid, "fine")
            if r is not None and ok(r):
                best, final = mid, r
            else:
                short_at = mid
        if final is not None and ok(final) and log[-1] is not final:
            # the bisection ended on a size that fell short: the answer is run once more, so the last run is its confirmation
            final = evaluate(best, "fine", again=True)
    if final is None or not ok(final):
        raise DesignError("The optimiser couldn't confirm a size on the fine mesh.")
    # what decided: the largest size below the answer that fell short, fine mesh first; short only on deflection = stiffness;
    # none (at the dimension's minimum, or only sizes that can't be built below it): the limit decided
    below = max((r for r in log if r.get("valid") and r["value"] < best and not r["ok"]),
                key=lambda r: (r["quality"] == "fine", r["value"]), default=None)
    stiff = bool(max_deflection_mm and below is not None and holds(below["sf"], target_sf))
    decided = "limit" if below is None else "stiffness" if stiff else final["basis"]
    start_mass = start["mass_g"]
    return {"param": name, "label": prm.label, "unit": prm.unit, "from": x0, "to": best,
            "target_sf": target_sf, "max_deflection_mm": max_deflection_mm, "load_n": load_n,
            "final": final, "start": start, "size_mm": _size(variant(best)),
            "mass_change_pct": (final["mass_g"] - start_mass) / start_mass * 100,
            "evaluations": [r for r in log if r.get("valid") is not None], "spec": variant(best),
            "setup": final["setup"], "decided_by": SIZED_BY[decided], "note": _sizing_note(final, searched, first, best, prm.unit, decided) + _printed_note(final["sf"], variant(best))}


SIZED_BY = {"smooth": "the hot spot away from the supports and sharp corners",
            "section": "the section from the loaded area to the supports", "p99": "the 99th-percentile stress",
            "stiffness": "the deflection limit", "limit": "the dimension's lower limit: it holds at the thinnest size that can be built"}


def _printed_note(sf: float | None, spec: dict) -> str:
    """What a safety factor for solid plastic can come to in a print, by the 50-70 % the strength notes give for loads across the layers."""
    if sf is None or "FDM" not in get_material(spec["material"])["process"]:
        return ""
    return (f" This is for solid plastic. In a print, a load that pulls the layers apart can leave 50–70 % of it, a factor of about "
            f"{0.5 * sf:.1f} to {0.7 * sf:.1f}: print it so the layers run along the load, or ask for a higher factor.")


def _sizing_note(final: dict, searched: dict | None, first: dict | None, x: float, unit: str, decided: str) -> str:
    """Which figure decided a size, and how far the mesh moves the hot spot's: `searched` and `first` are the search
    mesh's and the fine mesh's readings of the size the search chose, `final` the fine mesh's of the answer `x`."""
    figs = "; ".join(f"{w} {final[f'sf_{k}']:.2f}" for k, w in (("p99", "99th percentile"), ("section", "section"),
                                                                  ("smooth", "hot spot")) if final[f"sf_{k}"] is not None)
    text = f"Sized by {SIZED_BY[decided]} (safety factors on the fine mesh: {figs})."
    if final["sf_smooth"] is None:
        return text + (" No stress could be read away from the supports and sharp corners on this part, so the size "
                       "rests on the 99th-percentile and section figures only.")
    if not searched or not first or searched["sf_smooth"] is None or first["sf_smooth"] is None:
        return text
    at = first["value"]
    text += (f" The hot spot's figure depends on the mesh: at {at:g} {unit}, the size the search chose, it reads "
             f"{searched['sf_smooth']:.2f} on the search mesh and {first['sf_smooth']:.2f} on the fine mesh"
             + (", which decides" if decided == "smooth" else ""))
    return text + ("." if at == x else f"; the fine mesh's answer is {x:g} {unit}.")
