"""Generative mesh → STEP: a verified *faceted* solid.

A generative result is a triangle mesh (marching cubes, 80k–150k triangles). This module turns it
into a STEP file that opens as one solid body in a CAD tool. The solid is **faceted**: planar faces
that approximate the generated surface, not smooth NURBS, and nothing here is AI — it is
deterministic geometry code. Three steps, each measured:

1. `decimate` — quadric-error edge collapse (Garland & Heckbert 1997) in numpy. Every vertex
   carries the sum of the squared-distance quadrics of the original triangles it stands for; an
   edge collapses to the point that minimises that sum. Collapses are done many at a time (cheap
   edges whose neighbourhoods don't touch), each one checked first: the link condition keeps the
   mesh a closed manifold, and no surviving triangle may flip or degenerate. The mesh's flat
   faces are found first (`find_planes`) and their vertices never leave their planes, so a flat
   face stays exactly flat, with its straight edges and corners.
2. `faceted_solid` — an OpenCascade solid built directly from the triangles: one vertex per mesh
   vertex, one straight edge per mesh edge, shared by its two faces. Because the topology is
   shared by construction there is no sewing and no sewing tolerance. Triangles that lie in one
   plane (`flat_faces`) become a single planar face with its outer boundary and holes, so a flat
   face of the original part is one face again.
3. `mesh_to_step` — write STEP, read the file back and refuse to deliver unless it holds exactly
   one valid, closed solid whose volume matches the simplified mesh (`STEP_VOLUME_TOL`: both are
   exact polyhedron volumes) and the generated result (`RESULT_VOLUME_TOL`), unless no facet
   passes through another (`self_intersections`), and unless the simplified surface stays
   within a stated distance of the generated one. That distance is measured both ways with exact
   point-to-triangle distances (`surface_distance`) and reported, so nothing is hidden.
"""
from __future__ import annotations

import os
import re
import tempfile
import time

import numpy as np

from ..engine import DesignError, mesh_signed_volume
from .reconstruct import mesh_topology

KIND = "faceted solid (planar faces approximating the generated surface, not smooth NURBS)"
TARGET_TRIANGLES = 6_000
MAX_ATTEMPTS = 3  # sizes tried before the export is refused (see `mesh_to_step`): 6k, 12k, at most 24k triangles
LOCAL_SHARE = 0.05  # "off in a few small places": at most this share of the vertices
# The re-imported solid and the simplified mesh are the same polyhedron, and both volumes are exact
# (divergence theorem over planar faces), so they differ only by floating-point round-off and the
# digits STEP writes: measured, parts in 1e11 to 1e14. 1e-5 leaves a wide margin and still
# catches a single missing or doubled facet of a 6,000-facet solid.
STEP_VOLUME_TOL = 1e-5
# Against the generated result's own volume the difference is the faceting. FORGE's STL export of
# a B-rep part accepts 0.5 % for the same reason (engine.verify_export).
RESULT_VOLUME_TOL = 0.005
# How far the faceted surface may be from the generated mesh, in units of that mesh's median edge
# length. FORGE's meshes come from marching cubes on cells half a voxel wide, so the median edge
# is half a voxel — which is also how well a new free-form surface is known at all
# (reconstruct.py). Half of that again keeps the faceting inside the result's own uncertainty.
DEVIATION_EDGES = 0.5
FLIP_COS = 0.2  # a collapse may not turn any surviving triangle's normal by more than ~78°
SLIVER = 1e-4  # nor leave a triangle flatter than this (height / longest edge), unless it was worse
SHARE = 8  # a round of collapses only considers the cheapest 1/SHARE of the edges ...
BANDS = 8  # ... in this many cost bands, cheapest band first (see `decimate`)
RANK_EPS = 1e-3  # singular values below this share of the largest don't move the new vertex
FLAT_REL = 1e-6  # triangles are "in one plane" within this share of the part's size (float32 noise)
FLAT_MIN_EDGES = 10  # a flat face is a real one if it is as large as a square this many median edges wide ...
FLAT_MIN_SHARE = 0.01  # ... or this share of the whole surface (a coarse box: two triangles a side)
PLANES_PER_VERTEX = 4  # flat faces remembered per vertex (a corner has three)


# ----------------------------------------------------------------------------- flat faces
def find_planes(P: np.ndarray, I: np.ndarray, flat_tol: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The flat faces of a closed mesh: connected sets of triangles whose vertices all lie within
    `flat_tol` of one plane (default `FLAT_REL` × the part's size: the noise of 32-bit
    coordinates), and that are a real face rather than a few facets that happen to line up
    (at least a `FLAT_MIN_EDGES` × `FLAT_MIN_EDGES` square of typical triangles in area, or
    `FLAT_MIN_SHARE` of the surface). In a FORGE mesh these are the faces the result shares with
    the original part. Smaller exactly-flat patches exist too (hundreds, a few triangles each);
    keeping those as planes was tried and made the result slower and no closer.

    Returns (label, planes): the plane index of every triangle (−1: none) and one row
    (nx, ny, nz, d) per plane, with n·x = d and n pointing out of the part."""
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    P = np.asarray(P, dtype=np.float64)
    I = np.asarray(I, dtype=np.int64)
    n, T = len(P), len(I)
    if flat_tol is None:
        flat_tol = FLAT_REL * float((P.max(axis=0) - P.min(axis=0)).max())
    V = P[I]
    cr = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0])
    a2 = np.linalg.norm(cr, axis=1)
    nrm = cr / np.maximum(a2, 1e-300)[:, None]
    hu, hv = I.ravel(), I[:, [1, 2, 0]].ravel()
    ht, ho = np.repeat(np.arange(T), 3), I[:, [2, 0, 1]].ravel()  # half-edge's triangle and opposite vertex
    key = hu * n + hv
    srt = np.argsort(key)
    twin = srt[np.searchsorted(key[srt], hv * n + hu)]
    m = hu < hv
    ta, tb = ht[m], ht[twin[m]]
    a_big = a2[ta] >= a2[tb]  # judge by the larger triangle's plane: a thin one's normal is noise
    big, small = np.where(a_big, ta, tb), np.where(a_big, tb, ta)
    opp = np.where(a_big, ho[twin[m]], ho[m])
    link = (np.abs(np.einsum("ij,ij->i", nrm[big], P[opp] - V[big, 0])) <= 0.5 * flat_tol) \
        & (np.einsum("ij,ij->i", nrm[big], cr[small]) > 0)
    g = sparse.coo_matrix((np.ones(int(link.sum())), (ta[link], tb[link])), shape=(T, T))
    nc, lab = connected_components(g, directed=False)
    count = np.bincount(lab, minlength=nc)
    area = np.bincount(lab, a2, minlength=nc)
    Ns = np.stack([np.bincount(lab, cr[:, j], minlength=nc) for j in range(3)], axis=1)
    nn = Ns / np.maximum(np.linalg.norm(Ns, axis=1), 1e-300)[:, None]
    cen = V.mean(axis=1)
    C = np.stack([np.bincount(lab, a2 * cen[:, j], minlength=nc) for j in range(3)], axis=1) \
        / np.maximum(area, 1e-300)[:, None]
    dev = np.zeros(nc)
    np.maximum.at(dev, lab, np.abs(np.einsum("tkj,tj->tk", V - C[lab][:, None, :], nn[lab])).max(axis=1))
    folded = np.bincount(lab, np.einsum("ij,ij->i", nn[lab], cr) <= 0, minlength=nc) > 0
    edge = float(np.median(np.linalg.norm(V[:, 1] - V[:, 0], axis=1))) if T else 0.0
    real = (count >= 2) & (area >= 2 * min((FLAT_MIN_EDGES * edge) ** 2, FLAT_MIN_SHARE * a2.sum() / 2)) \
        & (dev <= flat_tol) & ~folded  # (`area` and `a2` are twice the areas)
    index = np.full(nc, -1)
    index[real] = np.arange(int(real.sum()))
    planes = np.concatenate([nn[real], np.einsum("ij,ij->i", nn[real], C[real])[:, None]], axis=1)
    return index[lab], planes


def _vertex_planes(I: np.ndarray, label: np.ndarray, n: int) -> np.ndarray:
    """(n, PLANES_PER_VERTEX) plane indices per vertex, −1 padded: the flat faces a vertex is on."""
    VP = np.full((n, PLANES_PER_VERTEX), -1, dtype=np.int64)
    on = label >= 0
    if not on.any():
        return VP
    G = int(label.max()) + 1
    pair = np.unique(I[on].ravel() * G + np.repeat(label[on], 3))
    v, g = pair // G, pair % G
    slot = np.arange(len(v)) - np.searchsorted(v, v)  # 0, 1, 2 … within each vertex
    keep = slot < PLANES_PER_VERTEX
    VP[v[keep], slot[keep]] = g[keep]
    return VP


def _union(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Row-wise union of two plane-index tables (−1 padded), largest first, duplicates removed."""
    S = -np.sort(-np.concatenate([A, B], axis=1), axis=1)
    S[:, 1:][S[:, 1:] == S[:, :-1]] = -1
    return -np.sort(-S, axis=1)


def _onto_planes(X: np.ndarray, S: np.ndarray, planes: np.ndarray, exact: float) -> tuple[np.ndarray, np.ndarray]:
    """Move each point the shortest way onto all of its planes (rows of S, −1 padded): onto one
    plane, onto the line two planes share, onto the corner of three. Returns (points, ok); `ok` is
    False where the planes have no common point within `exact`."""
    X = X.copy()
    ok = np.ones(len(X), bool)
    cnt = (S >= 0).sum(axis=1)
    one = cnt == 1
    if one.any():
        g = S[one].max(axis=1)
        X[one] -= (np.einsum("ij,ij->i", planes[g, :3], X[one]) - planes[g, 3])[:, None] * planes[g, :3]
    more = np.flatnonzero(cnt > 1)
    if len(more):
        s = S[more]
        N = np.where((s >= 0)[:, :, None], planes[np.maximum(s, 0), :3], 0.0)
        d = np.where(s >= 0, planes[np.maximum(s, 0), 3], 0.0)
        x = X[more] + np.einsum("eij,ej->ei", np.linalg.pinv(N, rcond=1e-6), d - np.einsum("eij,ej->ei", N, X[more]))
        ok[more] = np.abs(np.einsum("eij,ej->ei", N, x) - d).max(axis=1) <= exact
        X[more] = x
    return X, ok


def _labels(X: np.ndarray, I: np.ndarray, VP: np.ndarray, planes: np.ndarray) -> np.ndarray:
    """The plane each triangle lies in: one that all three of its vertices are on, facing the
    same way as the triangle (−1: none)."""
    label = np.full(len(I), -1, dtype=np.int64)
    if not len(planes):
        return label
    cr = np.cross(X[I[:, 1]] - X[I[:, 0]], X[I[:, 2]] - X[I[:, 0]])
    a, b, c = VP[I[:, 0]], VP[I[:, 1]], VP[I[:, 2]]
    for k in range(VP.shape[1]):
        g = a[:, k]
        ok = (label < 0) & (g >= 0) & (b == g[:, None]).any(axis=1) & (c == g[:, None]).any(axis=1)
        ok[ok] = np.einsum("ij,ij->i", planes[g[ok], :3], cr[ok]) > 0
        label[ok] = g[ok]
    return label


# ----------------------------------------------------------------------------- decimation
def _vertex_quadrics(X: np.ndarray, F: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Area-weighted plane quadrics summed onto the vertices: cost(p) = pᵀA p + 2 b·p + c, with A
    stored as (xx, xy, xz, yy, yz, zz)."""
    n = len(X)
    v0, v1, v2 = X[F[:, 0]], X[F[:, 1]], X[F[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    a2 = np.linalg.norm(cr, axis=1)
    nrm = cr / np.maximum(a2, 1e-300)[:, None]
    w = a2 / 2
    d = -np.einsum("ij,ij->i", nrm, v0)
    At = np.stack([nrm[:, 0] * nrm[:, 0], nrm[:, 0] * nrm[:, 1], nrm[:, 0] * nrm[:, 2],
                   nrm[:, 1] * nrm[:, 1], nrm[:, 1] * nrm[:, 2], nrm[:, 2] * nrm[:, 2]], axis=1) * w[:, None]
    bt = nrm * (w * d)[:, None]
    ct = w * d * d
    QA, Qb, Qc = np.zeros((n, 6)), np.zeros((n, 3)), np.zeros(n)
    for k in range(3):
        idx = F[:, k]
        for j in range(6):
            QA[:, j] += np.bincount(idx, At[:, j], minlength=n)
        for j in range(3):
            Qb[:, j] += np.bincount(idx, bt[:, j], minlength=n)
        Qc += np.bincount(idx, ct, minlength=n)
    return QA, Qb, Qc, float(w.mean()) if len(w) else 0.0


def _sym(A6: np.ndarray) -> np.ndarray:
    M = np.empty((len(A6), 3, 3))
    M[:, 0, 0], M[:, 0, 1], M[:, 0, 2] = A6[:, 0], A6[:, 1], A6[:, 2]
    M[:, 1, 0], M[:, 1, 1], M[:, 1, 2] = A6[:, 1], A6[:, 3], A6[:, 4]
    M[:, 2, 0], M[:, 2, 1], M[:, 2, 2] = A6[:, 2], A6[:, 4], A6[:, 5]
    return M


def _quadric_cost(M: np.ndarray, b: np.ndarray, c: np.ndarray, p: np.ndarray) -> np.ndarray:
    return np.einsum("ei,ei->e", p, np.einsum("eij,ej->ei", M, p)) + 2 * np.einsum("ei,ei->e", b, p) + c


def _collapse_targets(X, QA, Qb, Qc, eu, ev, VP, planes, exact) -> tuple[np.ndarray, np.ndarray]:
    """Where each edge would collapse to, and what that costs. The new point minimises the summed
    quadric; directions the quadric says nothing about (inside a flat face, along a straight
    crease) keep the edge's midpoint. A point that stands for vertices on flat faces is then put
    on all of those faces' planes, so a flat face stays exactly flat and keeps its straight edges
    and corners; if the planes have no point in common the edge can't collapse (infinite cost)."""
    M = _sym(QA[eu] + QA[ev])
    b = Qb[eu] + Qb[ev]
    c = Qc[eu] + Qc[ev]
    a, d = X[eu], X[ev]
    mid = 0.5 * (a + d)
    w, V = np.linalg.eigh(M)
    rhs = -(b + np.einsum("eij,ej->ei", M, mid))
    coef = np.einsum("eji,ej->ei", V, rhs)
    wmax = np.maximum(w[:, -1:], 1e-300)
    inv = np.where(w > RANK_EPS * wmax, 1.0 / np.where(w > 0, w, 1.0), 0.0)
    p = mid + np.einsum("eij,ej->ei", V, coef * inv)
    cost = _quadric_cost(M, b, c, p)
    # an optimum far outside the edge is ill-conditioned: take the best of the ends and the middle
    far = np.linalg.norm(p - mid, axis=1) > np.linalg.norm(d - a, axis=1)
    if far.any():
        alt = np.stack([_quadric_cost(M[far], b[far], c[far], q[far]) for q in (mid, a, d)], axis=1)
        k = np.argmin(alt, axis=1)
        p[far] = np.stack([mid[far], a[far], d[far]], axis=1)[np.arange(len(k)), k]
        cost[far] = alt[np.arange(len(k)), k]
    flat = np.flatnonzero((VP[eu, 0] >= 0) | (VP[ev, 0] >= 0))
    if len(flat):
        q, ok = _onto_planes(p[flat], _union(VP[eu[flat]], VP[ev[flat]]), planes, exact)
        p[flat] = q
        cost[flat] = np.where(ok, _quadric_cost(M[flat], b[flat], c[flat], q), np.inf)
    return p, np.maximum(cost, 0.0)


def _flips(X: np.ndarray, F: np.ndarray, order: np.ndarray, start: np.ndarray, deg: np.ndarray,
           move: np.ndarray, other: np.ndarray, p: np.ndarray) -> np.ndarray:
    """For each collapse (vertex `move` goes to `p`, its partner `other` too): True if a triangle
    around `move` that survives would flip, fold over or lose its area."""
    cnt = deg[move]
    tot = int(cnt.sum())
    owner = np.repeat(np.arange(len(move)), cnt)
    off = np.arange(tot) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    slot = order[np.repeat(start[move], cnt) + off]
    tri, corner = slot // 3, slot % 3
    T = F[tri]
    keep = ~(T == other[owner][:, None]).any(axis=1)  # the two triangles on the edge disappear
    tri, corner, owner, T = tri[keep], corner[keep], owner[keep], T[keep]
    V = X[T]

    def longest2(W: np.ndarray) -> np.ndarray:
        return np.maximum.reduce([np.einsum("ij,ij->i", W[:, i] - W[:, j], W[:, i] - W[:, j])
                                  for i, j in ((0, 1), (1, 2), (2, 0))])

    n0 = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0])
    q0 = np.linalg.norm(n0, axis=1) / np.maximum(longest2(V), 1e-300)  # height / longest edge
    V[np.arange(len(V)), corner] = p[owner]
    n1 = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0])
    l0, l1 = np.linalg.norm(n0, axis=1), np.linalg.norm(n1, axis=1)
    q1 = l1 / np.maximum(longest2(V), 1e-300)
    # (strict comparisons: a triangle that had no area to begin with has no normal to flip and
    # can't get flatter, so it never stands in the way of the collapse that removes it)
    bad = (np.einsum("ij,ij->i", n0, n1) < FLIP_COS * l0 * l1) | ((q1 < SLIVER) & (q1 < q0))
    return np.bincount(owner[bad], minlength=len(move)) > 0


def _independent(n: int, hu: np.ndarray, hv: np.ndarray, u: np.ndarray, v: np.ndarray, passes: int = 6) -> np.ndarray:
    """Pick edges (given in order of preference) so that no two picked edges have ends that are
    equal or neighbours: then no triangle is touched by two collapses, and they can be done
    together. An edge is picked when it comes first among all remaining edges with an end on, or
    next to, one of its ends; the picked edges' neighbourhoods are then closed and the rest gets
    another go."""
    rank = np.arange(len(u))
    active = np.ones(len(u), bool)
    chosen = np.zeros(len(u), bool)
    for _ in range(passes):
        if not active.any():
            break
        m1 = np.full(n, len(u))
        np.minimum.at(m1, u[active], rank[active])
        np.minimum.at(m1, v[active], rank[active])
        m2 = m1.copy()
        np.minimum.at(m2, hu, m1[hv])
        pick = active & (m2[u] == rank) & (m2[v] == rank)
        if not pick.any():
            break
        chosen |= pick
        zone = np.zeros(n, bool)
        zone[u[pick]] = True
        zone[v[pick]] = True
        zone[hv[zone[hu]]] = True
        active &= ~(zone[u] | zone[v])
    return chosen


def decimate(P: np.ndarray, I: np.ndarray, target_triangles: int = TARGET_TRIANGLES,
             flat: tuple[np.ndarray, np.ndarray] | None = None, keep: np.ndarray | None = None,
             max_rounds: int = 2000) -> tuple[np.ndarray, np.ndarray, dict]:
    """Simplify a closed, consistently oriented triangle mesh to about `target_triangles` by
    quadric-error edge collapse. The result is again closed, oriented and one shell per input
    shell (the link condition is checked for every collapse).

    `flat` — (label, planes) from `find_planes`, found here if not given — are the mesh's flat
    faces: their vertices are first put exactly on their planes and never leave them, so flat
    faces stay flat, straight edges straight and corners where they are. `keep` marks vertices
    that must stay as they are (no edge at them collapses). Returns (P, I, info); `info["label"]`
    is the plane of each output triangle (−1: none), `info["planes"]` the planes."""
    from scipy import sparse

    P = np.asarray(P, dtype=np.float64)
    F = np.asarray(I, dtype=np.int64).copy()
    topo = mesh_topology(F, len(P))
    if not (topo["watertight"] and topo["oriented"]):
        raise DesignError("The mesh is not a closed, consistently oriented surface, so it can't be simplified "
                          "into a solid.")
    t0 = time.perf_counter()
    n = len(P)
    size = float((P.max(axis=0) - P.min(axis=0)).max())
    exact = 1e-9 * size
    centre = 0.5 * (P.min(axis=0) + P.max(axis=0))
    label, planes0 = flat if flat is not None else find_planes(P, F)
    planes = np.asarray(planes0, dtype=np.float64).reshape(-1, 4).copy()
    planes[:, 3] -= planes[:, :3] @ centre  # the planes in the centred coordinates used below
    X, VP, moved = _settle(P - centre, F, _vertex_planes(F, np.asarray(label), n), planes, exact, FLAT_REL * size)
    QA, Qb, Qc, mean_area = _vertex_quadrics(X, F)
    target = max(int(target_triangles), 4)
    pinned = np.zeros(n, bool) if keep is None else np.asarray(keep, dtype=bool)
    rounds, collapses, stalled = 0, 0, False
    rng = np.random.default_rng(20261128)  # fixed seed: the same mesh always gives the same result
    prev_key = prev_p = prev_cost = None
    dirty = np.zeros(n, bool)  # vertices whose quadric or position changed in the last round
    blocked = np.zeros(0, np.int64)  # edges that failed a check and whose surroundings haven't changed since
    while len(F) > target and rounds < max_rounds:
        rounds += 1
        need = (len(F) - target + 1) // 2  # every collapse removes two triangles
        hu, hv = F.ravel(), F[:, [1, 2, 0]].ravel()
        m = hu < hv  # each undirected edge once (the mesh is closed and oriented)
        ekey = hu[m] * n + hv[m]
        ekey.sort()
        eu, ev = ekey // n, ekey % n
        # an edge's target and cost only change when one of its ends did
        p, cost = np.empty((len(eu), 3)), np.empty(len(eu))
        fresh = np.ones(len(eu), bool)
        if prev_key is not None:
            pos = np.minimum(np.searchsorted(prev_key, ekey), len(prev_key) - 1)
            same = (prev_key[pos] == ekey) & ~dirty[eu] & ~dirty[ev]
            p[same], cost[same] = prev_p[pos[same]], prev_cost[pos[same]]
            fresh = ~same
        if fresh.any():
            p[fresh], cost[fresh] = _collapse_targets(X, QA, Qb, Qc, eu[fresh], ev[fresh], VP, planes, exact)
        prev_key, prev_p, prev_cost = ekey, p, cost
        length2 = np.einsum("ij,ij->i", X[eu] - X[ev], X[eu] - X[ev])
        key = cost + 1e-8 * mean_area * length2  # among equal costs (flat faces) the short edge first
        free = np.isfinite(cost) & ~(pinned[eu] | pinned[ev])
        if len(blocked):
            free &= ~np.isin(ekey, blocked)
        nfree = int(free.sum())
        if not nfree:
            stalled = True
            break
        # only the cheapest edges are eligible in a round (a share of all edges, and near the end no
        # more than twice what is still needed): an expensive edge never goes before a cheap one
        # elsewhere just because nothing cheap happens to be next to it
        k = int(min(nfree, max(min(2 * need, len(eu) // SHARE), 32)))
        cand = np.flatnonzero(free)
        if k < nfree:
            cand = cand[np.argpartition(key[cand], k - 1)[:k]]
        # cheapest first, in BANDS bands of equal size; inside a band the order is a fixed shuffle.
        # (In strict cost order neighbouring edges of a flat face would be picked one ring at a
        # time; shuffled, a round takes several times as many.)
        cand = cand[np.argsort(key[cand], kind="stable")]
        cand = cand[np.lexsort((rng.permutation(len(cand)), np.arange(len(cand)) * BANDS // len(cand)))]
        sel = cand[_independent(n, hu, hv, eu[cand], ev[cand])]
        u, v, q = eu[sel], ev[sel], p[sel]
        # checks, on the picked edges only. Link condition: the two ends share exactly the edge's
        # two opposite vertices, so the collapse leaves a closed manifold. Then: no flipped triangle.
        adj = sparse.csr_matrix((np.ones(len(hu), np.int32), (hu, hv)), shape=(n, n))
        ok = np.asarray(adj[u].multiply(adj[v]).sum(axis=1)).ravel() == 2
        order = np.argsort(F.ravel(), kind="stable")
        deg = np.bincount(F.ravel(), minlength=n)
        start = np.cumsum(deg) - deg
        ok[ok] = ~(_flips(X, F, order, start, deg, u[ok], v[ok], q[ok])
                   | _flips(X, F, order, start, deg, v[ok], u[ok], q[ok]))
        blocked = np.concatenate([blocked, ekey[sel[~ok]]])
        u, v, q = u[ok][:need], v[ok][:need], q[ok][:need]
        dirty[:] = False
        if not len(u):
            continue  # nothing passed: those edges are set aside, the next round tries others
        collapses += len(u)
        X[u] = q
        QA[u] += QA[v]
        Qb[u] += Qb[v]
        Qc[u] += Qc[v]
        VP[u] = _union(VP[u], VP[v])[:, :PLANES_PER_VERTEX]
        dirty[u] = True
        remap = np.arange(n)
        remap[v] = u
        F = remap[F]
        F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
        if len(blocked):  # a set-aside edge gets another chance once something next to it changed
            near = dirty.copy()
            near[v] = True
            near[hv[near[hu]]] = True
            blocked = blocked[~(near[blocked // n] | near[blocked % n])]
    used, inv = np.unique(F.ravel(), return_inverse=True)
    X2, I2, VP2 = X[used], inv.reshape(-1, 3), VP[used]
    info = {"triangles_in": int(len(I)), "triangles_out": int(len(I2)), "vertices_out": int(len(X2)),
            "target_triangles": target, "rounds": rounds, "collapses": collapses, "stalled": stalled,
            "planes": np.asarray(planes0, dtype=np.float64).reshape(-1, 4), "label": _labels(X2, I2, VP2, planes),
            "flattening_moved_max_mm": moved, "seconds": round(time.perf_counter() - t0, 3)}
    return X2 + centre, I2, info


def _settle(X: np.ndarray, F: np.ndarray, VP: np.ndarray, planes: np.ndarray, exact: float,
            flat_tol: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Put every vertex of a flat face exactly on its plane(s). A vertex that can't get there
    (planes without a common point), or would have to move further than the flatness tolerance
    allows, is left where it is and no longer counts as part of a flat face; and if a triangle
    would turn over, nothing is moved at all. Returns (X, VP, largest move)."""
    Y, ok = _onto_planes(X, VP, planes, exact)
    ok &= np.linalg.norm(Y - X, axis=1) <= 4 * flat_tol
    Y[~ok] = X[~ok]
    VP = VP.copy()
    VP[~ok] = -1
    c0 = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    c1 = np.cross(Y[F[:, 1]] - Y[F[:, 0]], Y[F[:, 2]] - Y[F[:, 0]])
    if (np.einsum("ij,ij->i", c0, c1) < 0).any():
        return X, np.full_like(VP, -1), 0.0
    return Y, VP, float(np.linalg.norm(Y - X, axis=1).max()) if len(X) else 0.0


# ----------------------------------------------------------------------------- distance
def _samples(P: np.ndarray, I: np.ndarray, spacing: float, max_split: int = 96) -> tuple[np.ndarray, np.ndarray, float]:
    """Points covering a mesh: every triangle is split into n² similar triangles and their
    centroids are returned with the index of the triangle they came from, plus a radius r such
    that every point of every triangle is within r of one of *its own* samples."""
    A, B, C = P[I[:, 0]], P[I[:, 1]], P[I[:, 2]]
    longest = np.sqrt(np.maximum.reduce([((A - B) ** 2).sum(1), ((B - C) ** 2).sum(1), ((C - A) ** 2).sum(1)]))
    split = np.clip(np.ceil(longest / spacing).astype(int), 1, max_split)
    pts, owner = [], []
    for s in np.unique(split):
        t = np.flatnonzero(split == s)
        i, j = np.meshgrid(np.arange(s), np.arange(s), indexing="ij")
        up = (i + j) <= s - 1
        dn = (i + j) <= s - 2
        u = np.concatenate([(i[up] + 1 / 3) / s, (i[dn] + 2 / 3) / s])
        v = np.concatenate([(j[up] + 1 / 3) / s, (j[dn] + 2 / 3) / s])
        w = 1 - u - v
        pts.append((A[t, None] * w[None, :, None] + B[t, None] * u[None, :, None]
                    + C[t, None] * v[None, :, None]).reshape(-1, 3))
        owner.append(np.repeat(t, len(u)))
    # a point of a sub-triangle is within 2/3 of its longest median, itself shorter than its longest side
    radius = float((2 / 3 * longest / split).max()) if len(I) else 0.0
    return np.concatenate(pts), np.concatenate(owner), radius


def _point_triangle(Q: np.ndarray, A: np.ndarray, B: np.ndarray, C: np.ndarray) -> np.ndarray:
    """Exact distance from each point to its triangle (rows pair up)."""
    def segment(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        ab = b - a
        t = np.einsum("ij,ij->i", Q - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300)
        d = Q - (a + np.clip(t, 0.0, 1.0)[:, None] * ab)
        return np.einsum("ij,ij->i", d, d)

    d2 = np.minimum(np.minimum(segment(A, B), segment(B, C)), segment(C, A))
    n = np.cross(B - A, C - A)
    nn = np.einsum("ij,ij->i", n, n)
    ok = nn > 1e-300
    h = np.einsum("ij,ij->i", Q - A, n) / np.where(ok, nn, 1.0)
    foot = Q - h[:, None] * n
    inside = ok
    for a, b in ((A, B), (B, C), (C, A)):
        inside = inside & (np.einsum("ij,ij->i", np.cross(b - a, foot - a), n) >= 0)
    return np.sqrt(np.where(inside, np.minimum(d2, h * h * nn), d2))


def surface_distance(Q: np.ndarray, P: np.ndarray, I: np.ndarray, spacing: float | None = None) -> np.ndarray:
    """Exact distance from each point of Q to the triangle mesh (P, I).

    A k-d tree over sample points of the mesh gives a first triangle and with it an upper bound
    d; the closest triangle must then have one of its samples within d + r of the point (r: how
    far a triangle's points can be from its own samples), so every triangle with a sample in that
    ball is measured exactly and the smallest distance wins. No triangle is skipped."""
    from scipy.spatial import cKDTree

    Q = np.asarray(Q, dtype=np.float64)
    P = np.asarray(P, dtype=np.float64)
    if spacing is None:
        A, B = P[I[:, 0]], P[I[:, 1]]
        spacing = 1.5 * float(np.median(np.linalg.norm(A - B, axis=1)))
    S, owner, r = _samples(P, I, max(spacing, 1e-9))
    tree = cKDTree(S)
    out = np.empty(len(Q))
    for lo in range(0, len(Q), 20_000):
        q = Q[lo:lo + 20_000]
        _, j = tree.query(q)
        t = I[owner[j]]
        ub = _point_triangle(q, P[t[:, 0]], P[t[:, 1]], P[t[:, 2]])
        hits = tree.query_ball_point(q, ub + r + 1e-12)
        cnt = np.fromiter((len(h) for h in hits), dtype=np.int64, count=len(q))
        qi = np.repeat(np.arange(len(q)), cnt)
        ti = owner[np.fromiter((s for h in hits for s in h), dtype=np.int64, count=int(cnt.sum()))]
        pair = np.unique(qi * len(I) + ti)
        qi, ti = pair // len(I), pair % len(I)
        t = I[ti]
        d = _point_triangle(q[qi], P[t[:, 0]], P[t[:, 1]], P[t[:, 2]])
        best = ub.copy()
        np.minimum.at(best, qi, d)
        out[lo:lo + 20_000] = best
    return out


def deviation(P0: np.ndarray, I0: np.ndarray, P1: np.ndarray, I1: np.ndarray, details: bool = False) -> dict:
    """How far the simplified surface (P1, I1) is from the original (P0, I0), both ways: every
    original vertex to the simplified surface, and sample points of the simplified surface (its
    vertices and a grid over its triangles) back to the original surface. With `details` the
    distances themselves come along (`fwd` per original vertex; `back` at `back_at`)."""
    fwd = surface_distance(P0, P1, I1)
    A, B = P0[I0[:, 0]], P0[I0[:, 1]]
    S, _, _ = _samples(P1, I1, 2.0 * float(np.median(np.linalg.norm(A - B, axis=1))), max_split=24)
    at = np.concatenate([P1, S])
    back = surface_distance(at, P0, I0)
    out = {"max_mm": float(fwd.max()), "mean_mm": float(fwd.mean()), "p99_mm": float(np.quantile(fwd, 0.99)),
           "points": int(len(fwd)),
           "back_max_mm": float(back.max()), "back_mean_mm": float(back.mean()), "back_points": int(len(back))}
    if details:
        out.update(fwd=fwd, back=back, back_at=at)
    return out


def _crossings(P: np.ndarray, I: np.ndarray):
    """Yields (u, v, t) arrays: edges (u, v) that pass through the inside of a triangle t they
    share no vertex with, in batches.

    Every pair that could meet is tested (segment against triangle, Möller–Trumbore): an edge is
    cut into pieces no longer than a spacing s, and a triangle a piece crosses must have one of
    its sample points within half the piece plus the sampling radius of the piece's middle."""
    from scipy.spatial import cKDTree

    P = np.asarray(P, dtype=np.float64)
    I = np.asarray(I, dtype=np.int64)
    hu, hv = I.ravel(), I[:, [1, 2, 0]].ravel()
    m = hu < hv
    eu, ev = hu[m], hv[m]
    A, B = P[eu], P[ev]
    L = np.linalg.norm(B - A, axis=1)
    s = 2.0 * float(np.median(L))
    S, owner, r = _samples(P, I, s)
    tree = cKDTree(S)
    k = np.maximum(np.ceil(L / s).astype(np.int64), 1)
    eid = np.repeat(np.arange(len(eu)), k)
    j = np.arange(len(eid)) - np.repeat(np.cumsum(k) - k, k)
    mid = A[eid] + (B[eid] - A[eid]) * ((j + 0.5) / k[eid])[:, None]
    rad = 0.5 * L[eid] / k[eid] + r + 1e-12
    for lo in range(0, len(eid), 20_000):
        hits = tree.query_ball_point(mid[lo:lo + 20_000], rad[lo:lo + 20_000])
        cnt = np.fromiter((len(h) for h in hits), dtype=np.int64, count=len(hits))
        if not cnt.sum():
            continue
        e = np.repeat(eid[lo:lo + 20_000], cnt)
        t = owner[np.fromiter((x for h in hits for x in h), dtype=np.int64, count=int(cnt.sum()))]
        pair = np.unique(e * len(I) + t)
        e, t = pair // len(I), pair % len(I)
        T = I[t]
        apart = ~((T == eu[e][:, None]) | (T == ev[e][:, None])).any(axis=1)
        e, t, T = e[apart], t[apart], T[apart]
        o, d = P[eu[e]], P[ev[e]] - P[eu[e]]
        v0 = P[T[:, 0]]
        e1, e2 = P[T[:, 1]] - v0, P[T[:, 2]] - v0
        h = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, h)
        scale = np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) * np.linalg.norm(d, axis=1)
        ok = np.abs(det) > 1e-12 * np.maximum(scale, 1e-300)  # not parallel
        f = 1.0 / np.where(ok, det, 1.0)
        sv = o - v0
        u = f * np.einsum("ij,ij->i", sv, h)
        q = np.cross(sv, e1)
        v = f * np.einsum("ij,ij->i", d, q)
        w = f * np.einsum("ij,ij->i", e2, q)
        eps = 1e-9
        cut = ok & (w > eps) & (w < 1 - eps) & (u > eps) & (v > eps) & (u + v < 1 - eps)
        if cut.any():
            yield eu[e[cut]], ev[e[cut]], t[cut]


def self_intersections(P: np.ndarray, I: np.ndarray) -> int:
    """How many times the surface cuts through itself: (edge, triangle) pairs where the edge
    passes through the inside of a triangle it shares no vertex with. 0 for a sound surface."""
    return int(sum(len(t) for _, _, t in _crossings(P, I)))


def crossing_vertices(P: np.ndarray, I: np.ndarray) -> np.ndarray:
    """The vertices of every edge and triangle that cut through each other (sorted, unique);
    empty for a sound surface."""
    I = np.asarray(I, dtype=np.int64)
    found = [np.concatenate([u, v, I[t].ravel()]) for u, v, t in _crossings(P, I)]
    return np.unique(np.concatenate(found)) if found else np.zeros(0, dtype=np.int64)


# ----------------------------------------------------------------------------- B-rep
def flat_faces(P: np.ndarray, I: np.ndarray, label: np.ndarray, planes: np.ndarray) -> tuple[np.ndarray, list[dict]]:
    """Group the triangles that lie in a common plane (`label`, as `decimate` returns it) into
    faces. Returns (alone, faces): `alone[t]` is True for a triangle that stays a face of its
    own; each of `faces` is {normal, point, loops, triangles}, `loops` being the boundary as
    closed loops of vertex indices, the outer loop first (counter-clockwise seen from outside,
    holes clockwise — the direction the triangles already have).

    A group is only kept if its boundary is clean: where it would pass twice through one vertex,
    the triangles at that vertex stay on their own, so every loop is a simple polygon."""
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    P = np.asarray(P, dtype=np.float64)
    I = np.asarray(I, dtype=np.int64)
    label = np.asarray(label, dtype=np.int64)
    n, T = len(P), len(I)
    if not (label >= 0).any():
        return np.ones(T, bool), []
    hu, hv = I.ravel(), I[:, [1, 2, 0]].ravel()
    ht = np.repeat(np.arange(T), 3)
    key = hu * n + hv
    srt = np.argsort(key)
    twin = srt[np.searchsorted(key[srt], hv * n + hu)]
    m = hu < hv
    ta, tb = ht[m], ht[twin[m]]
    link = (label[ta] >= 0) & (label[ta] == label[tb])

    def groups(alone: np.ndarray):
        use = link & ~alone[ta] & ~alone[tb]
        g = sparse.coo_matrix((np.ones(int(use.sum())), (ta[use], tb[use])), shape=(T, T))
        nc, lab = connected_components(g, directed=False)
        multi = np.bincount(lab, minlength=nc)[lab] > 1
        bnd = multi[ht] & (lab[ht] != lab[ht[twin]])  # half-edges on a group's boundary
        gv, cnt = np.unique(lab[ht[bnd]] * n + hu[bnd], return_counts=True)
        pinch = gv[cnt > 1]  # the boundary passes twice through a vertex: its triangles there stay alone
        prob = multi & np.isin(lab[ht] * n + hu, pinch).reshape(T, 3).any(axis=1) if len(pinch) else np.zeros(T, bool)
        return lab, multi, prob, bnd

    alone = label < 0
    for _ in range(8):
        lab, multi, prob, bnd = groups(alone)
        if not prob.any():
            break
        alone = alone | prob
    else:  # still not settled: take the remaining problem groups apart entirely
        lab, multi, prob, bnd = groups(alone)
        if prob.any():
            alone = alone | (multi & np.isin(lab, np.unique(lab[prob])))
            lab, multi, prob, bnd = groups(alone)

    # boundary loops: after a boundary half-edge u→v comes the group's boundary half-edge leaving v
    bu, bv, bl = hu[bnd], hv[bnd], lab[ht[bnd]]
    k1 = bl * n + bu
    o1 = np.argsort(k1)
    nxt = o1[np.searchsorted(k1[o1], bl * n + bv)].tolist() if len(k1) else []
    bu_l, bl_l = bu.tolist(), bl.tolist()
    seen = [False] * len(bu_l)
    loops: dict[int, list[list[int]]] = {}
    for i in range(len(bu_l)):
        if seen[i]:
            continue
        loop, j = [], i
        while not seen[j]:
            seen[j] = True
            loop.append(bu_l[j])
            j = nxt[j]
        loops.setdefault(bl_l[i], []).append(loop)
    faces = []
    count = np.bincount(lab)
    first = np.full(len(count), -1)
    first[lab[::-1]] = np.arange(T)[::-1]  # a triangle of each group
    alone = alone | ~multi
    for g, ls in loops.items():
        pl = planes[label[first[g]]]
        nv = pl[:3]
        area = [0.5 * float(np.dot(nv, np.cross(P[lp], np.roll(P[lp], -1, axis=0)).sum(axis=0))) for lp in ls]
        order = np.argsort(area)[::-1]
        if min(len(lp) for lp in ls) < 3 or area[order[0]] <= 0 or any(area[i] >= 0 for i in order[1:]):
            alone[lab == g] = True  # not an outer loop with holes: leave it as triangles
            continue
        faces.append({"normal": nv.tolist(), "point": (nv * pl[3]).tolist(), "loops": [ls[i] for i in order],
                      "triangles": int(count[g])})
    return alone, faces


def faceted_solid(P: np.ndarray, I: np.ndarray, alone: np.ndarray | None = None, flats: list[dict] | None = None):
    """An OpenCascade solid from a closed triangle mesh: one planar face per triangle, or per flat
    face (`alone` and `flats` as `flat_faces` returns them), built on shared vertices and straight
    edges, so the shell is closed by construction — no sewing. Returns (TopoDS_Solid, info)."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
    from OCP.Geom import Geom_Plane
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopoDS import TopoDS_Face, TopoDS_Shell, TopoDS_Solid, TopoDS_Wire

    t0 = time.perf_counter()
    P = np.asarray(P, dtype=np.float64)
    I = np.asarray(I, dtype=np.int64)
    topo = mesh_topology(I, len(P))
    if not (topo["watertight"] and topo["oriented"]):
        raise DesignError("The mesh is not a closed, consistently oriented surface, so it can't become a solid.")
    cr = np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]])
    ln = np.linalg.norm(cr, axis=1)
    if not (ln > 0).all():
        raise DesignError("The mesh has a triangle without area, so it can't become a solid.")
    if alone is None:
        alone, flats = np.ones(len(I), bool), []
    flats = flats or []
    pts = P.tolist()
    bb = BRep_Builder()
    verts: dict[int, object] = {}
    edges: dict[tuple[int, int], object] = {}

    def vertex(i: int):
        v = verts.get(i)
        if v is None:
            v = verts[i] = BRepBuilderAPI_MakeVertex(gp_Pnt(*pts[i])).Vertex()
        return v

    def wire(loop: list[int]):
        w = TopoDS_Wire()
        bb.MakeWire(w)
        for u, v in zip(loop, loop[1:] + loop[:1]):
            k = (u, v) if u < v else (v, u)
            e = edges.get(k)
            if e is None:
                e = edges[k] = BRepBuilderAPI_MakeEdge(vertex(k[0]), vertex(k[1])).Edge()
            bb.Add(w, e if u < v else e.Reversed())
        w.Closed(True)
        return w

    def face(point, normal, loops: list[list[int]]):
        f = TopoDS_Face()
        bb.MakeFace(f, Geom_Plane(gp_Pln(gp_Pnt(*point), gp_Dir(*normal))), 1e-7)
        for lp in loops:  # outer loop counter-clockwise about the normal, holes clockwise
            bb.Add(f, wire(lp))
        return f

    shell = TopoDS_Shell()
    bb.MakeShell(shell)
    N = (cr / ln[:, None]).tolist()
    for t in np.flatnonzero(alone).tolist():
        a, b, c = I[t].tolist()
        bb.Add(shell, face(pts[a], N[t], [[a, b, c]]))
    for fl in flats:
        bb.Add(shell, face(fl["point"], fl["normal"], fl["loops"]))
    shell.Closed(True)
    solid = TopoDS_Solid()
    bb.MakeSolid(solid)
    bb.Add(solid, shell)
    info = {"triangles": int(len(I)), "faces": int(np.count_nonzero(alone)) + len(flats), "flat_faces": len(flats),
            "vertices": len(verts), "edges": len(edges), "seconds": round(time.perf_counter() - t0, 3)}
    return solid, info


def solid_checks(shape) -> dict:
    """What the CAD kernel says about a shape: its solids, whether they are valid and closed, their
    volume and face count."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    solids, valid, closed, vol, faces, shells = 0, True, True, 0.0, 0, 0
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        s = ex.Current()
        solids += 1
        valid = valid and bool(BRepCheck_Analyzer(s).IsValid())
        sx = TopExp_Explorer(s, TopAbs_SHELL)
        while sx.More():
            shells += 1
            closed = closed and bool(BRep_Tool.IsClosed_s(TopoDS.Shell_s(sx.Current())))
            sx.Next()
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, g)
        vol += g.Mass()
        fx = TopExp_Explorer(s, TopAbs_FACE)
        while fx.More():
            faces += 1
            fx.Next()
        ex.Next()
    return {"solids": solids, "shells": shells, "all_valid": bool(solids and valid), "closed": bool(solids and closed),
            "volume_mm3": float(vol), "faces": faces}


def _ascii(text: str, limit: int = 80) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 and ch not in "'\\" else "_" for ch in text)[:limit]


def step_bytes(solid, name: str = "part") -> bytes:
    """The solid as an AP214 STEP file in millimetres, named, and described in its header as a
    faceted solid. Edges are written as 3-D lines only: on a plane the 2-D copy of a straight edge
    (a "pcurve") adds nothing and more than doubles the file."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TCollection import TCollection_HAsciiString

    label = _ascii(name).strip() or "part"
    w = STEPControl_Writer()  # creating it registers the writer's settings
    before = Interface_Static.IVal_s("write.surfacecurve.mode")
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)
    try:
        if w.Transfer(solid, STEPControl_AsIs) != IFSelect_RetDone:
            raise DesignError("The solid could not be translated to STEP.")
    finally:
        Interface_Static.SetIVal_s("write.surfacecurve.mode", before)
    try:  # a header problem must not lose the file: the description is repeated in the product name
        from OCP.APIHeaderSection import APIHeaderSection_MakeHeader

        hdr = APIHeaderSection_MakeHeader(w.Model())
        hdr.SetName(TCollection_HAsciiString(label))
        hdr.SetOriginatingSystem(TCollection_HAsciiString("FORGE"))
        hdr.SetAuthorisation(TCollection_HAsciiString(_ascii("FORGE generative design: " + KIND, 200)))
    except Exception:  # noqa: BLE001
        pass
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "g.step")
        if w.Write(path) != IFSelect_RetDone:
            raise DesignError("The STEP file could not be written.")
        with open(path, "rb") as fh:
            data = fh.read()
    # the kernel names the product itself; give it the part's name (the file is re-read afterwards)
    product = (label + " (faceted solid)").encode("ascii")
    return re.sub(rb"(=\s*PRODUCT\s*\(\s*)'[^']*'(\s*,\s*)'[^']*'", lambda mm: mm.group(1) + b"'" + product + b"'"
                  + mm.group(2) + b"'" + product + b"'", data, count=1)


def read_step(data: bytes):
    """Read a STEP file back with the kernel's reader. Returns the shape it holds."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "g.step")
        with open(path, "wb") as fh:
            fh.write(data)
        r = STEPControl_Reader()
        if r.ReadFile(path) != IFSelect_RetDone:
            raise DesignError("The STEP file could not be read back.")
        r.TransferRoots()
        return r.OneShape()


# ----------------------------------------------------------------------------- the export
def _off_places(P: np.ndarray, I: np.ndarray, fwd: np.ndarray, back: np.ndarray, back_at: np.ndarray,
                tol: float) -> np.ndarray:
    """The original vertices where a simplification strayed further than `tol` (either way), with
    two rings of neighbours around them."""
    from scipy.spatial import cKDTree

    off = fwd > tol
    if (back > tol).any():
        off[cKDTree(P).query(back_at[back > tol])[1]] = True
    for _ in range(2):
        off[I[off[I].any(axis=1)].ravel()] = True
    return off


def _crossing_places(P: np.ndarray, I: np.ndarray, P1: np.ndarray, I1: np.ndarray, reach: float) -> np.ndarray:
    """The original vertices within `reach` of a place where the simplified surface (P1, I1) cuts through
    itself, with two rings of neighbours around them: thin walls, where collapsing an edge on one side can
    push it through the other."""
    from scipy.spatial import cKDTree

    off = np.zeros(len(P), bool)
    bad = crossing_vertices(P1, I1)
    if len(bad):
        for near in cKDTree(P).query_ball_point(P1[bad], reach):
            off[near] = True
        for _ in range(2):
            off[I[off[I].any(axis=1)].ravel()] = True
    return off


def mesh_to_step(P: np.ndarray, I: np.ndarray, name: str = "part", expected_volume_mm3: float | None = None,
                 target_triangles: int = TARGET_TRIANGLES, max_deviation_mm: float | None = None) -> tuple[bytes, dict]:
    """Triangle mesh → (STEP bytes, verification report). `report["ok"]` is False when a check
    failed; the caller must then refuse to deliver, and the bytes may be empty.

    `max_deviation_mm`: how far the faceted surface may be from the mesh, either way (default:
    `DEVIATION_EDGES` × the mesh's median edge length). A simplification that is further off, or
    cuts through itself, is redone with twice the triangles, `MAX_ATTEMPTS` sizes in all. If it
    is only off in a few small places (a thin fin or a spike that quadrics can't see: collapsing
    it along its own faces costs nothing), or cuts through itself in a few places (thin walls,
    where a collapse on one side can push it through the other), it is first redone once with
    the same number of triangles and those places left untouched, and they stay untouched at
    the larger sizes. That extra try does not use up a size (it used to, so a result that
    needed it could never reach the largest size)."""
    t0 = time.perf_counter()
    P = np.asarray(P, dtype=np.float64)
    I = np.asarray(I, dtype=np.int64)
    topo = mesh_topology(I, len(P)) if len(I) else {"watertight": False, "oriented": False}
    if not (topo["watertight"] and topo["oriented"]):
        raise DesignError("The mesh is not a closed, consistently oriented surface, so it can't become a solid.")
    edge = float(np.median(np.linalg.norm(P[I[:, 0]] - P[I[:, 1]], axis=1)))
    limit = float(max_deviation_mm) if max_deviation_mm is not None else DEVIATION_EDGES * edge
    vol_mesh = mesh_signed_volume(P, I)
    exp = float(expected_volume_mm3) if expected_volume_mm3 else vol_mesh
    target, tried = int(target_triangles), []
    secs = {"flat_faces": 0.0, "simplify": 0.0, "measure": 0.0, "self_intersection": 0.0}
    t = time.perf_counter()
    found = find_planes(P, I)
    secs["flat_faces"] = time.perf_counter() - t
    keep = np.zeros(len(P), bool)  # vertices left untouched: where an earlier try lost a small feature
    spared = False
    sizes = 1
    while True:
        full = target >= len(I)
        fwd = back = back_at = None
        if full:  # nothing to simplify: only put the flat faces' vertices exactly on their planes
            size = float((P.max(axis=0) - P.min(axis=0)).max())
            P1, VP, moved = _settle(P, I, _vertex_planes(I, found[0], len(P)), found[1], 1e-9 * size, FLAT_REL * size)
            I1, label = I, _labels(P1, I, VP, found[1])
        else:
            P1, I1, dec = decimate(P, I, target, flat=found, keep=keep if keep.any() else None)
            secs["simplify"] += dec["seconds"]
            label, moved = dec["label"], dec["flattening_moved_max_mm"]
        t = time.perf_counter()
        if full and moved == 0.0:
            dev = {"max_mm": 0.0, "mean_mm": 0.0, "p99_mm": 0.0, "points": int(len(P)),
                   "back_max_mm": 0.0, "back_mean_mm": 0.0, "back_points": 0}
        else:
            dev = deviation(P, I, P1, I1, details=True)
            fwd, back, back_at = dev.pop("fwd"), dev.pop("back"), dev.pop("back_at")
        secs["measure"] += time.perf_counter() - t
        t = time.perf_counter()
        cuts = self_intersections(P1, I1)
        secs["self_intersection"] += time.perf_counter() - t
        far = max(dev["max_mm"], dev["back_max_mm"])
        tried.append({"target_triangles": int(min(target, len(I))), "triangles": int(len(I1)),
                      "deviation_max_mm": far, "self_intersections": cuts, "vertices_kept": int(keep.sum())})
        if (far <= limit and cuts == 0) or full:
            break
        off = _off_places(P, I, fwd, back, back_at, 0.5 * limit) if fwd is not None else keep
        if cuts:  # the places where it cuts through itself are left alone as well
            off = off | _crossing_places(P, I, P1, I1, 2.0 * edge)
        local = (far > limit or cuts) and 0 < off.sum() <= LOCAL_SHARE * len(P)
        keep = keep | off if off.sum() <= LOCAL_SHARE * len(P) else keep
        if local and not spared:
            spared = True  # same size again, with those places left alone
        elif sizes == MAX_ATTEMPTS:
            break
        else:
            target *= 2
            sizes += 1
    vol_simple = mesh_signed_volume(P1, I1)
    rep = {
        "format": "step", "kind": KIND, "bytes": 0,
        "triangles_in": int(len(I)), "triangles": int(len(I1)), "attempts": tried,
        "mesh_volume_mm3": vol_mesh, "simplified_mesh_volume_mm3": vol_simple, "expected_volume_mm3": exp,
        "deviation_max_mm": dev["max_mm"], "deviation_mean_mm": dev["mean_mm"], "deviation_p99_mm": dev["p99_mm"],
        "deviation_points": dev["points"],
        "deviation_back_max_mm": dev["back_max_mm"], "deviation_back_mean_mm": dev["back_mean_mm"],
        "deviation_back_points": dev["back_points"],
        "deviation_limit_mm": limit, "mesh_median_edge_mm": edge, "self_intersections": cuts,
        "tolerances": {"step_vs_simplified_pct": STEP_VOLUME_TOL * 100, "volume_error_pct": RESULT_VOLUME_TOL * 100,
                       "deviation_limit": f"{DEVIATION_EDGES:g} x the mesh's median edge length"
                       if max_deviation_mm is None else "given"},
    }
    failed = []
    if far > limit:
        failed.append("deviation")
    if cuts:
        failed.append("self_intersections")
    data = b""
    if not failed:
        alone, flats = flat_faces(P1, I1, label, found[1])
        solid, built = faceted_solid(P1, I1, alone, flats)
        t = time.perf_counter()
        data = step_bytes(solid, name)
        secs["write"] = time.perf_counter() - t
        t = time.perf_counter()
        back = solid_checks(read_step(data))
        secs["read_back"] = time.perf_counter() - t
        secs["solid"] = built["seconds"]
        rep.update({
            "bytes": len(data), "faces": back["faces"], "flat_faces": len(flats),
            "triangles_in_flat_faces": int(sum(f["triangles"] for f in flats)), "flattening_moved_max_mm": moved,
            "reimported_solids": back["solids"], "reimported_shells": back["shells"], "all_valid": back["all_valid"],
            "closed": back["closed"], "reimported_volume_mm3": back["volume_mm3"],
            "step_vs_simplified_pct": abs(back["volume_mm3"] - vol_simple) / abs(vol_simple) * 100 if vol_simple else None,
            "volume_error_pct": abs(back["volume_mm3"] - exp) / abs(exp) * 100 if exp else None,
        })
        if back["solids"] != 1 or back["shells"] != 1:
            failed.append("one_solid")
        if not (back["all_valid"] and back["closed"] and back["volume_mm3"] > 0):
            failed.append("valid_closed_solid")
        if rep["step_vs_simplified_pct"] is None or not rep["step_vs_simplified_pct"] < STEP_VOLUME_TOL * 100:
            failed.append("step_volume")
        if rep["volume_error_pct"] is None or not rep["volume_error_pct"] < RESULT_VOLUME_TOL * 100:
            failed.append("result_volume")
    secs["total"] = time.perf_counter() - t0
    rep["seconds"] = {k: round(v, 3) for k, v in secs.items()}
    rep["failed"] = failed
    rep["ok"] = not failed
    return data, rep


__all__ = ["decimate", "surface_distance", "deviation", "self_intersections", "crossing_vertices", "find_planes", "flat_faces", "faceted_solid",
           "solid_checks", "step_bytes", "read_step", "mesh_to_step", "KIND", "TARGET_TRIANGLES", "STEP_VOLUME_TOL",
           "RESULT_VOLUME_TOL", "DEVIATION_EDGES"]
