"""Can a part, a screw or a key get to its place? Measured on the solids where they sit, for guide.py.

A part on a straight way: `gap` looks along the way through a fine grid of lines. On each line it finds the part's
surface and the next surface of another solid in front of it; the shortest of those distances is how far the part can
move before it touches. No distance at all means the way is clear to the outside. Lines are at least PIXEL apart and a
hit counts only where its neighbours hit too, so parts that only slide past each other don't count, and neither does an
overlap narrower than about three lines.

A screw and its key: `rod` intersects a cylinder with every solid (an exact CAD boolean).

A part with no straight way: `around` looks for one that also turns the part, in one plane, on a grid of distances, and
then tests every position of the way it found with exact booleans.

Ordinary engineering code. Hands, the handle of a screwdriver and parts that bend are not looked at."""
from __future__ import annotations

import heapq
import math

import cadquery as cq
import numpy as np

from .. import assembly as asm
from .frames import location
from .joints import _rod

INF = float("inf")
PIXEL = 0.15        # mm between the lines of `gap`, or a 500th of the part when that is more
NEAR = 0.05         # mm: two surfaces this near are touching (more than both meshes' error)
KEEP_OFF = 0.35     # mm `around` keeps from everything on its grid; the booleans afterwards decide
ROUND = 4.0         # mm of grid round the solids: a point off the grid is farther than one step and `keep` from all of them
TURN_STEP = 1.5     # degrees, and mm below: the steps of `around`
MOVE_STEP = 0.5


class Body:
    """One solid where it sits, with its mesh (of a copy: meshing the solid itself would change what later code reads)."""

    def __init__(self, part: str, shape: cq.Shape):
        self.part, self.shape = part, shape
        pts, tri = shape.copy().tessellate(0.02, 0.2)
        self.P, self.T = np.array([p.toTuple() for p in pts]), np.array(tri)
        self.lo, self.hi = self.P.min(axis=0), self.P.max(axis=0)

    @property
    def box(self) -> tuple[np.ndarray, np.ndarray]:
        return self.lo, self.hi


def basis(d: np.ndarray) -> np.ndarray:
    """Rows u, v, d: a right-handed frame whose third direction is d."""
    d = d / np.linalg.norm(d)
    u = np.cross(np.eye(3)[int(np.argmin(np.abs(d)))], d)
    u /= np.linalg.norm(u)
    return np.array([u, np.cross(d, u), d])


def _crossings(X: np.ndarray, u0: float, v0: float, nu: int, nv: int, h: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Where lines along the third axis, one through the middle of each cell of a grid, cross triangles X (n×3×3):
    (cell, height, whether the surface looks up there)."""
    e1, e2 = X[:, 1] - X[:, 0], X[:, 2] - X[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    lo, hi = X[:, :, :2].min(axis=1), X[:, :, :2].max(axis=1)
    i0 = np.clip(np.ceil((lo[:, 0] - u0) / h - 0.5), 0, nu).astype(int)
    i1 = np.clip(np.floor((hi[:, 0] - u0) / h - 0.5) + 1, 0, nu).astype(int)
    j0 = np.clip(np.ceil((lo[:, 1] - v0) / h - 0.5), 0, nv).astype(int)
    j1 = np.clip(np.floor((hi[:, 1] - v0) / h - 0.5) + 1, 0, nv).astype(int)
    n = np.maximum(i1 - i0, 0) * np.maximum(j1 - j0, 0) * (np.abs(det) > 1e-9)
    cells, heights, ups = [], [], []
    use = np.flatnonzero(n)
    if not len(use):
        return np.zeros(0, int), np.zeros(0), np.zeros(0, bool)
    for part in np.split(use, np.searchsorted(np.cumsum(n[use]), np.arange(4_000_000, n[use].sum(), 4_000_000))):
        if not len(part):
            continue
        m = n[part]
        t = np.repeat(part, m)
        k = np.arange(m.sum()) - np.repeat(np.cumsum(m) - m, m)
        w = (i1 - i0)[t]
        i, j = i0[t] + k % w, j0[t] + k // w
        x, y = u0 + (i + 0.5) * h - X[t, 0, 0], v0 + (j + 0.5) * h - X[t, 0, 1]
        a = (x * e2[t, 1] - y * e2[t, 0]) / det[t]
        b = (y * e1[t, 0] - x * e1[t, 1]) / det[t]
        ok = (a >= 0) & (b >= 0) & (a + b <= 1)
        t, a, b = t[ok], a[ok], b[ok]
        cells.append(j[ok] * nu + i[ok])
        heights.append(X[t, 0, 2] + a * e1[t, 2] + b * e2[t, 2])
        ups.append(det[t] > 0)
    return np.concatenate(cells), np.concatenate(heights), np.concatenate(ups)


def gap(a: Body, b: Body, d: np.ndarray, at: np.ndarray | None = None) -> float:
    """How far solid `a` can move along the unit vector `d` before it meets `b`, in mm: 0 when it rests on it, infinite
    when it never does. `at`: a 4×4 that puts `a` somewhere else first."""
    R = basis(d)
    P = a.P if at is None else a.P @ at[:3, :3].T + at[:3, 3]
    A, B = P @ R.T, b.P @ R.T
    if B[:, 2].max() <= A[:, 2].min() + NEAR:
        return INF
    lo, hi = np.maximum(A[:, :2].min(axis=0), B[:, :2].min(axis=0)), np.minimum(A[:, :2].max(axis=0), B[:, :2].max(axis=0))
    if (hi - lo <= 2 * PIXEL).any():
        return INF
    h = max(PIXEL, float((hi - lo).max()) / 500)
    nu, nv = (int(x) for x in np.ceil((hi - lo) / h))
    ca, za, ua = _crossings(A[a.T], lo[0], lo[1], nu, nv, h)
    cb, zb, ub = _crossings(B[b.T], lo[0], lo[1], nu, nv, h)
    ca, za, cb, zb = ca[ua], za[ua], cb[~ub], zb[~ub]        # the moving solid's front, and what faces it
    if not len(ca) or not len(cb):
        return INF
    cell, z = np.concatenate([ca, cb]), np.concatenate([za, zb + NEAR])
    mine = np.r_[np.ones(len(ca), bool), np.zeros(len(cb), bool)]
    order = np.lexsort((z, cell))
    cell, z, mine = cell[order], z[order], mine[order]
    hit = mine[:-1] & ~mine[1:] & (cell[:-1] == cell[1:])
    free = np.full(nu * nv, INF)
    np.minimum.at(free, cell[:-1][hit], (z[1:] - z[:-1] - NEAR)[hit])
    G = np.pad(free.reshape(nv, nu), 1, constant_values=INF)
    solid = np.isfinite(G)
    for axis in (0, 1):
        solid = solid & np.roll(solid, 1, axis) & np.roll(solid, -1, axis)
    return max(0.0, float(G[solid].min())) if solid.any() else INF


def room(moving: list[Body], still: list[Body], d: np.ndarray, at: np.ndarray | None = None) -> tuple[float, str | None]:
    """(how far the moving solids can go along d together, the part they meet first)."""
    best: tuple[float, str | None] = (INF, None)
    for a in moving:
        for b in still:
            g = gap(a, b, d, at)
            if g < best[0]:
                best = (g, b.part)
    return best


# ------------------------------------------------------------------------------------------------ screws and keys
def rod(radius: float, start: float, end: float, frame: np.ndarray, still: list[Body], skip: set[str] = frozenset()) -> tuple[float, list[str]]:
    """What a round rod along a frame's z, from `start` to `end`, runs into: (the height at which it first does, the parts
    in the order it meets them). Infinite and empty when the way is clear."""
    shape = _rod(radius, start, end).moved(location(frame))
    c = [frame[:3, 3] + z * frame[:3, 2] for z in (start, end)]
    side = radius * np.sqrt(np.maximum(0, 1 - frame[:3, 2] ** 2))
    lo, hi = np.minimum(*c) - side, np.maximum(*c) + side
    hits: dict[str, float] = {}
    for b in still:
        if b.part in skip or (b.lo > hi).any() or (b.hi < lo).any():
            continue
        common = shape.intersect(b.shape)
        if common.Solids() and common.Volume() > asm.VOLUME_TOL:
            z = min((np.array(v.toTuple()) - frame[:3, 3]) @ frame[:3, 2] for v in common.Vertices())
            hits[b.part] = min(hits.get(b.part, INF), float(z))
    by = sorted(hits, key=hits.get)
    return (hits[by[0]] if by else INF), by


def aside(moving: list[Body], still: list[Body], d: np.ndarray, sides: list[np.ndarray], free: float) -> dict | None:
    """A way out in two straight moves: back along d as far as there is room (but no further than the solids are long),
    then off to one of `sides`. The same answer as `around`, without a turn."""
    lo, hi = np.min([b.lo for b in moving], axis=0), np.max([b.hi for b in moving], axis=0)
    back = min(free - 0.5, float(np.abs(d) @ (hi - lo)) + 1)
    if back < 1:
        return None
    for side in sides:
        if room(moving, still, side, pose(np.zeros(3), back * d, side, 0))[0] == INF:
            return {"side": side, "axis": np.cross(d, side), "centre": (lo + hi) / 2, "leave": side, "tested": 0,
                    "way": [(0.0, 0.0, 0.0), (back, 0.0, 0.0)]}
    return None


# ------------------------------------------------------------------------------------------------ a way that turns
def _surface(bodies: list[Body], step: float) -> np.ndarray:
    """Points on the solids' surfaces, no more than about `step` apart."""
    out = []
    for b in bodies:
        X = b.P[b.T]
        long = np.sqrt(np.maximum.reduce([((X[:, i] - X[:, (i + 1) % 3]) ** 2).sum(axis=1) for i in range(3)]))
        for n in np.unique(np.ceil(long / step).astype(int)):
            tri = X[np.ceil(long / step).astype(int) == n]
            ij = [(i / n, j / n) for i in range(n + 1) for j in range(n + 1 - i)] if n else [(0, 0)]
            for s, t in ij:
                out.append(tri[:, 0] * (1 - s - t) + tri[:, 1] * s + tri[:, 2] * t)
    P = np.concatenate(out)
    return P[np.unique(np.round(P / (step / 2)).astype(int), axis=0, return_index=True)[1]]


class _Field:
    """The distance from any point to the nearest of some solids, on a grid over the box lo to hi. Past the solids'
    own box everything is clear."""

    def __init__(self, still: list[Body], lo: np.ndarray, hi: np.ndarray):
        from scipy.ndimage import distance_transform_edt

        lo = np.maximum(lo, np.min([b.lo for b in still], axis=0) - ROUND)
        hi = np.minimum(hi, np.max([b.hi for b in still], axis=0) + ROUND)
        self.s = max(0.4, float(np.prod(np.maximum(hi - lo, 1)) / 5e6) ** (1 / 3))
        n = np.maximum(np.ceil((hi - lo) / self.s).astype(int), 2)
        full = np.zeros(n[::-1], bool)
        for b in still:
            cell, z, up = _crossings(b.P[b.T], lo[0], lo[1], n[0], n[1], self.s)
            k = np.clip(np.ceil((z - lo[2]) / self.s - 0.5), 0, n[2]).astype(int)
            turn = np.zeros((n[2] + 1, n[1] * n[0]), np.int16)
            np.add.at(turn, (k, cell), np.where(up, -1, 1))
            full |= np.cumsum(turn, axis=0)[:-1].reshape(n[2], n[1], n[0]) > 0
        self.lo, self.n = lo, n
        self.dist = (distance_transform_edt(~full) * self.s).astype(np.float32).ravel()

    def far(self, P: np.ndarray) -> np.ndarray:
        """For points (..., 3): mm to the nearest solid, INF off the grid."""
        k = np.floor((P - self.lo) / self.s).astype(np.int32)
        inside = ((k >= 0) & (k < self.n)).all(axis=-1)
        cell = (k[..., 2] * self.n[1] + k[..., 1]) * self.n[0] + k[..., 0]
        return np.where(inside, self.dist[np.where(inside, cell, 0)], INF)

    def clear(self, P: np.ndarray, keep: float) -> np.ndarray:
        """For points (..., n, 3): whether all n are at least `keep` from every solid."""
        return (self.far(P) >= keep).all(axis=-1)


def pose(centre: np.ndarray, move: np.ndarray, axis: np.ndarray, deg: float) -> np.ndarray:
    """A turn about the line through `centre` along `axis`, then a move."""
    k, t = axis, math.radians(deg)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    R = np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = R, centre + move - R @ centre
    return m


def around(moving: list[Body], still: list[Body], d: np.ndarray, sides: list[np.ndarray], free: float, looks: int = 1600) -> dict | None:
    """A way out for solids that can only go `free` mm straight along d: back along d, to one of `sides`, and turned in the
    plane of the two, until they can leave straight. {side, axis, centre, way: [(mm along d, mm to the side, degrees)] from
    the seat outward, leave: the direction they leave in, tested: how many positions were tested with exact booleans}.
    None when none was found in `looks` positions to each side: that is not a proof that there is none."""
    lo, hi = np.min([b.lo for b in moving], axis=0), np.max([b.hi for b in moving], axis=0)
    centre, size = (lo + hi) / 2, float((hi - lo).max())
    for side in sides:
        axis = np.cross(d, side)
        flat = np.abs(axis) > 0.99                  # the solids stay between these two heights along the axis they turn about
        a, b = np.where(flat, lo - 2, centre - 2 * size), np.where(flat, hi + 2, centre + 2 * size)
        near = [x for x in still if (x.lo <= b).all() and (x.hi >= a).all()]
        if not near:
            continue
        field = _Field(near, a, b)
        keep = field.s * 0.5 + KEEP_OFF
        pts = _surface(moving, max(4 * field.s, size / 30))

        def at(s) -> np.ndarray:
            return pose(centre, s[0] * MOVE_STEP * d + s[1] * MOVE_STEP * side, axis, s[2] * TURN_STEP)

        few = np.linspace(0, len(pts) - 1, 200).astype(int)      # looked at first: most positions fail on these

        def ok(states) -> np.ndarray:
            M = np.array([at(s) for s in states])
            good = field.clear(np.einsum("sij,nj->sni", M[:, :3, :3], pts[few]) + M[:, None, :3, 3], keep)
            for k in np.array_split(np.flatnonzero(good), max(1, good.sum() // 32)):
                good[k] = field.clear(np.einsum("sij,nj->sni", M[k, :3, :3], pts) + M[k][:, None, :3, 3], keep)
            return good

        # how far any point of the solids can get in one step: only points nearer than that to something can touch after it
        reach = np.linalg.norm((pts - centre) - ((pts - centre) @ axis)[:, None] * axis, axis=1).max()
        step = MOVE_STEP * math.sqrt(2) + math.radians(TURN_STEP) * float(reach) + field.s

        starts = [(k, 0, 0) for k in range(int(free / MOVE_STEP) + 1)]
        came = {s: None for s, g in zip(starts, ok(starts)) if g}
        queue, long = [(0.0, s) for s in came], dict.fromkeys(came, 0)
        steps = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if x or y or z]
        run = np.arange(0, 2.5 * size, 2 * field.s)[:, None, None]
        far = 1.5 * size / MOVE_STEP
        for _ in range(looks // 16):                # a count, not a time: a busy machine finds the same way
            some = [heapq.heappop(queue) for _ in range(min(16, len(queue)))]
            if not some:
                break
            tight = {}
            for cost, s in some:
                M = at(s)
                here = pts @ M[:3, :3].T + M[:3, 3]
                tight[s] = pts[field.far(here) < keep + step]
                # can it leave straight from here? Asked of one of the sixteen, of a few points first: it is the slowest question
                leave = next((w for w in (side, d) if field.clear(here[None, few[::5]] + run[::6] * w, keep).all()
                              and field.clear(here[None, few] + run[::2] * w, keep).all()
                              and field.clear(here[None] + run * w, keep).all()), None) if s == some[0][1] and (s[1] or s[2]) else None
                if leave is None:
                    continue
                way = [s]
                while came[way[-1]] is not None:
                    way.append(came[way[-1]])
                way = _shorter(way[::-1], ok)
                tested = _tested(moving, near, at, way)
                if tested is None:
                    return None                             # the grid was wrong about it: not offered
                return {"side": side, "axis": axis, "centre": centre, "leave": leave, "tested": tested,
                        "way": [(s[0] * MOVE_STEP, s[1] * MOVE_STEP, s[2] * TURN_STEP) for s in way]}
            for cost, s in some:
                new = {}
                for x in steps:
                    t = (s[0] + x[0], s[1] + x[1], s[2] + x[2])
                    if t not in came and 0 <= t[0] <= far and abs(t[1]) <= far and abs(t[2]) * TURN_STEP <= 75:
                        new[t] = (long[s] + sum(map(abs, x)), s)
                if not new:
                    continue
                M = np.array([at(t) for t in new])
                good = field.clear(np.einsum("sij,nj->sni", M[:, :3, :3], tight[s]) + M[:, None, :3, 3], keep)
                for (t, (cost, _s)), g in zip(new.items(), good):
                    if g:
                        came[t], long[t] = s, cost
                        heapq.heappush(queue, (cost - 1.5 * (abs(t[1]) + abs(t[2])), t))
    return None


def _between(a, b, n: int) -> list:
    return [tuple(p + (q - p) * k / n for p, q in zip(a, b)) for k in range(1, n + 1)]


def _far(a, b) -> int:
    return max(1, math.ceil(max(abs(p - q) for p, q in zip(a, b))))


def _shorter(way: list, ok) -> list:
    """The same way with the corners cut that can be."""
    out, i = [way[0]], 0
    while i < len(way) - 1:
        j = len(way) - 1
        while j > i + 1 and not ok(_between(way[i], way[j], 2 * _far(way[i], way[j]))).all():
            j -= 1
        out.append(way[j])
        i = j
    return out


def _tested(moving: list[Body], still: list[Body], at, way: list) -> int | None:
    """How many positions along the way (every mm or three degrees) were tested with exact booleans, or None when one overlaps."""
    n = 0
    for a, b in zip(way, way[1:]):
        for s in ([a] if not n else []) + _between(a, b, math.ceil(_far(a, b) / 2)):
            n += 1
            for m in moving:
                moved = m.shape.moved(location(at(s)))
                if any(asm._overlap(moved, b_.shape) is not None for b_ in still):
                    return None
    return n or 1
