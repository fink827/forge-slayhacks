"""What a turning part runs into that it does not touch as built.

A wheel or gear that turns right round passes every angle, so it meets a fixed part exactly when both have a
point at the same distance from the axis and the same height along it. So nothing is turned and nothing is
intersected: each solid is reduced to its shadow in that half-plane (distance, height), read from a fine mesh,
and two shadows either overlap or not. Boxes rule out most parts first.

A gripper's gears swing through a limited angle and have their own check (gripper.py). Two turning parts are
compared only as built: gears in mesh by gears.py, the rest under Interference.
"""
from __future__ import annotations

import math

import numpy as np

from .frames import inverse, location, rot_z
from .retention import ROUND, bodies

MESH = 0.02       # mm a mesh may stand off the solid
DEEP = 0.05       # mm two shadows must overlap: more than both meshes' error, so parts that only touch are clear
THIN = 0.001      # mm along the axis: heights closer than this are one (faces that touch); a thicker layer is looked at
LEVELS = 300      # heights looked at, at most
VIEWS = 4         # see _ring
SKEW = 0.1234     # rad: the ray below is turned off the axes, where edges and corners like to be


def mesh(shape, to: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(points, triangles) of the solid, moved by the 4×4 `to`. Of a copy: meshing the solid itself would change
    what later code reads from it."""
    pts, tri = shape.copy().tessellate(MESH, 0.3)
    P = np.array([p.toTuple() for p in pts])
    return P @ to[:3, :3].T + to[:3, 3], np.array(tri)


def shadow(P: np.ndarray, T: np.ndarray, levels: np.ndarray) -> list[list[tuple[float, float]]]:
    """For each height: the distances from the z axis at which the solid has material at some angle, [(from, to)].
    A circle round the axis either crosses the solid's surface, or lies wholly inside or outside it."""
    X = P[T]
    lo, hi = X[:, :, 2].min(axis=1), X[:, :, 2].max(axis=1)
    out = []
    for z in levels:
        tri = X[(lo < z) & (z < hi)]
        if not len(tri):
            out.append([])
            continue
        above = tri[:, :, 2] > z
        alone = np.where(above.sum(axis=1) == 1, above.argmax(axis=1), (~above).argmax(axis=1))    # the corner on its own side
        k = np.arange(len(tri))
        a = tri[k, alone]
        ends = []
        for step in (1, 2):
            b = tri[k, (alone + step) % 3]
            ends.append((a + (b - a) * ((z - a[:, 2]) / (b[:, 2] - a[:, 2]))[:, None])[:, :2])
        p, q = ends
        d = q - p
        t = np.clip(-(p * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-18), 0, 1)
        near = np.hypot(*(p + t[:, None] * d).T)
        far = np.maximum(np.hypot(*p.T), np.hypot(*q.T))
        runs: list[list[float]] = []
        for u, v in sorted(zip(near.tolist(), far.tolist())):
            if runs and u <= runs[-1][1] + 1e-6:
                runs[-1][1] = max(runs[-1][1], v)
            else:
                runs.append([u, v])
        # where a ray from the axis crosses the surface, to tell a gap that is solid all round from an empty one
        c, s = np.cos(SKEW), np.sin(SKEW)
        py, qy = p @ [-s, c], q @ [-s, c]
        cross = (py > 0) != (qy > 0)
        px, qx = (p @ [c, s])[cross], (q @ [c, s])[cross]
        at = px + (qx - px) * (py[cross] / (py[cross] - qy[cross]))
        full, start = [], 0.0
        for u, v in runs:
            if u > start and np.count_nonzero(at > (start + u) / 2) % 2:
                full.append([start, u])
            full.append([u, v])
            start = v
        joined: list[list[float]] = []
        for u, v in full:
            if joined and u <= joined[-1][1] + 1e-6:
                joined[-1][1] = max(joined[-1][1], v)
            else:
                joined.append([u, v])
        out.append([(u, v) for u, v in joined])
    return out


def _ring(shape, to: np.ndarray) -> tuple[float, float, float, float]:
    """(least distance from the axis, most, lowest, highest): the solid is inside these. From its box seen at
    VIEWS angles round the axis, so a round part's "most" is 2 % too large, not the 41 % of a box's corner."""
    near = far = 0.0
    for k in range(VIEWS):
        b = shape.moved(location(rot_z(90.0 * k / VIEWS) @ to)).BoundingBox()
        near = max(near, b.xmin, -b.xmax, b.ymin, -b.ymax)
        far = max(far, -b.xmin, b.xmax, -b.ymin, b.ymax)
    return near, far / math.cos(math.pi / 4 / VIEWS), b.zmin, b.zmax


def _depth(a: tuple, b: tuple, lo: float, hi: float, beyond: float = 0.0) -> float:
    """How far two meshes' shadows overlap, in mm of distance from the axis, between these heights; only what lies
    further from the axis than `beyond` counts."""
    zs = np.concatenate([x[0][:, 2] for x in (a, b)])
    zs = np.unique(np.round(np.concatenate([zs[(zs > lo) & (zs < hi)], np.linspace(lo, hi, 25)]), 3))
    mid = ((zs[1:] + zs[:-1]) / 2)[np.diff(zs) >= THIN]
    if len(mid) > LEVELS:
        mid = mid[np.linspace(0, len(mid) - 1, LEVELS).astype(int)]
    return max((min(v, y) - max(u, x, beyond) for p, q in zip(shadow(*a, mid), shadow(*b, mid)) for u, v in p for x, y in q), default=0.0)


def _rotors(spec, parts: dict, body: dict[str, str]) -> list[tuple[str, np.ndarray, set[str], set[str]]]:
    """[(the part that turns, its axis as a frame, every part that turns with it, names of motor shafts that do)]."""
    duty, out = spec.duty, []
    if duty is None or duty.kind not in ("wheeled_base", "gear_drive"):
        return out
    if duty.kind == "wheeled_base":
        turning = list(dict.fromkeys((d.wheel, (d.wheel,), d.motor) for d in duty.drives))
    else:
        turning = [(duty.pinion, [duty.pinion], duty.motor), (duty.gear, [duty.gear, *([duty.output] if duty.output else [])], None)]
    still = body[spec.ground or spec.parts[0].id]
    for pid, seeds, motor in turning:
        host, name = (parts[motor], "shaft") if motor else (parts[pid], "bore")
        group = {p for p, b in body.items() if b in {body[s] for s in seeds}}
        if name not in host.interfaces or any(body[s] == still for s in seeds):
            continue
        shaft = {host.world_of(host.interfaces[name]).name} if motor else set()
        out.append((pid, host.transform @ host.interfaces[name].matrix(), group, shaft))
    return out


def hits(spec, parts: dict, joints: list[dict]) -> tuple[list[dict], list[str]]:
    """([{part (that turns), by (what it hits), deep_mm}], the parts that were looked at)."""
    rotors = _rotors(spec, parts, bodies(parts, joints))
    moving = {p for _, _, group, _ in rotors for p in group}
    # a part mated round to a turning one (a shaft in its bore, a D-shaft on its flat) may meet it inside the fit's
    # diameter; anywhere further out it is in the way like any other part
    fits: dict[frozenset, float] = {}
    for m in spec.mates:
        ends = [(x.split(".", 1)[0], parts[x.split(".", 1)[0]].interfaces[x.split(".", 1)[1]]) for x in (m.a, m.b)]
        if m.kind == "align" and all(i.kind in ROUND for _, i in ends):
            pair = frozenset(p for p, _ in ends)
            fits[pair] = max(fits.get(pair, 0.0), max((i.diameter or float("inf")) for _, i in ends) / 2)
    found = []
    for pid, frame, group, shaft in rotors:
        to = inverse(frame)
        meshes: dict[str, tuple] = {}

        def meshed(c) -> tuple:
            if c.name not in meshes:
                meshes[c.name] = mesh(c.shape, to)
            return meshes[c.name]

        mine = [(g, c, _ring(c.shape, to)) for g in sorted(group) for c in parts[g].world]
        for other in parts.values():
            if other.id in moving:
                continue
            deep, what = 0.0, pid
            for c in other.world:
                if c.name in shaft:
                    continue
                r = _ring(c.shape, to)
                for g, m, q in mine:
                    lo, hi = max(r[2], q[2]), min(r[3], q[3])
                    if hi - lo < THIN or min(r[1], q[1]) - max(r[0], q[0]) < DEEP:
                        continue
                    fit = fits.get(frozenset((g, other.id)), 0.0)
                    if fit == float("inf") or (fit and min(r[1], q[1]) <= fit + DEEP):
                        continue         # a fit with no diameter on record, or nothing of one of them beyond the fit
                    if (x := _depth(meshed(m), meshed(c), lo, hi, fit)) > max(DEEP, deep):
                        deep, what = x, g
            if deep:
                found.append({"part": what, "by": other.id, "deep_mm": deep})
    return found, [r[0] for r in rotors]
