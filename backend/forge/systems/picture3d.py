"""A still picture of a machine, drawn from the same triangles as its table file (table.py): numpy and Pillow, no renderer.

Every pixel keeps the nearest surface (a depth buffer), lit by the page's warm lamp from the front left and a little light
from everywhere; where neighbouring pixels belong to another solid or to a face that points elsewhere, a dark line is
drawn, as the page draws edges. The background is left clear."""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter

from .. import usdz

SIZE = 900
OVER = 2               # drawn this much larger, then scaled down: smooth edges
LOOK = np.array([1.0, -1.25, 0.8])      # SystemViewport.tsx FROM
LAMP = np.array([0.6, -0.85, 1.1])


def _posed(parts, film) -> list[tuple[np.ndarray, np.ndarray]]:
    from .gripper import moved

    out = []
    for s in parts:
        P = s.P
        if film is not None and s.group is not None:
            M = moved(film.groups[s.group], float(film.values[0]))
            P = P @ M[:3, :3].T + M[:3, 3]
        out.append((P, s.I))
    return out


def _from(parts, solids) -> np.ndarray:
    """SystemViewport.tsx viewFrom: from the side where what moves reaches the edge of the machine."""
    look = LOOK.copy()
    mine = [P for s, (P, _) in zip(parts, solids) if s.group is not None]
    if mine:
        lo, hi = np.min([P.min(axis=0) for P, _ in solids], axis=0), np.max([P.max(axis=0) for P, _ in solids], axis=0)
        a, b = np.min([P.min(axis=0) for P in mine], axis=0), np.max([P.max(axis=0) for P in mine], axis=0)
        for k in (0, 1):
            plus, minus = hi[k] - b[k], a[k] - lo[k]
            if abs(plus - minus) > 0.05 * (hi[k] - lo[k]):
                look[k] = abs(look[k]) * (1 if plus < minus else -1)
    return look / np.linalg.norm(look)


def draw(parts, film, size: int = SIZE, skip: frozenset[str] = frozenset()) -> bytes:
    """The machine as a WebP with a clear background. A solid named in `skip` is left out; the picture is framed as with it."""
    n = size * OVER
    solids = _posed(parts, film)
    to = _from(parts, solids)
    right = np.cross([0, 0, 1.0], to)
    right /= np.linalg.norm(right)
    up = np.cross(to, right)
    view = np.stack([right, -up, to], axis=1)                              # x right, y down, z towards the eye
    Q = [P @ view for P, _ in solids]
    lo, hi = np.min([q.min(axis=0) for q in Q], axis=0), np.max([q.max(axis=0) for q in Q], axis=0)
    k = 0.92 * n / max(hi[0] - lo[0], hi[1] - lo[1])
    shift = np.array([n / 2, n / 2]) - k * (lo[:2] + hi[:2]) / 2
    depth, which = np.full(n * n, -np.inf), np.full(n * n, -1, np.int32)
    normal = np.zeros((n * n, 3), np.float32)

    def put(at: np.ndarray, z: np.ndarray, nn: np.ndarray, s: int) -> None:
        order = np.argsort(z, kind="stable")                                # the nearest is written last
        at, z, nn = at[order], z[order], nn[order]
        near = z > depth[at]
        at, z, nn = at[near], z[near], nn[near]
        depth[at] = z
        near = depth[at] == z
        which[at[near]], normal[at[near]] = s, nn[near]

    for s, ((P, I), q) in enumerate(zip(solids, Q)):
        if skip and parts[s].name in skip:
            continue
        N = usdz.vertex_normals(P, I)
        T, TN = np.concatenate([q[:, :2] * k + shift, q[:, 2:]], axis=1)[I], N[I]
        flat = (T[:, 1, 0] - T[:, 0, 0]) * (T[:, 2, 1] - T[:, 0, 1]) - (T[:, 1, 1] - T[:, 0, 1]) * (T[:, 2, 0] - T[:, 0, 0])
        seen = flat < -1e-9                                                # y points down: faces towards the eye run the other way round
        T, TN, flat = T[seen], TN[seen], flat[seen]
        if not len(T):
            continue
        x0, y0 = np.floor(T[:, :, 0].min(axis=1)).astype(int), np.floor(T[:, :, 1].min(axis=1)).astype(int)
        w, h = np.ceil(T[:, :, 0].max(axis=1)).astype(int) - x0 + 1, np.ceil(T[:, :, 1].max(axis=1)).astype(int) - y0 + 1
        # triangles of about the same size go through together: each tests every pixel of its own box
        for a in range(0, 12):
            for b in range(0, 12):
                one = np.nonzero((np.ceil(np.log2(w)) == a) & (np.ceil(np.log2(h)) == b))[0]
                gx, gy = np.meshgrid(np.arange(2 ** a), np.arange(2 ** b))
                gx, gy = gx.ravel(), gy.ravel()
                for part in np.array_split(one, max(1, int(len(one) * len(gx) / 4e6) + 1)) if len(one) else []:
                    t = T[part]
                    px, py = x0[part, None] + gx[None, :] + 0.5, y0[part, None] + gy[None, :] + 0.5
                    f = flat[part, None]
                    u = ((px - t[:, 0, 0, None]) * (t[:, 2, 1] - t[:, 0, 1])[:, None] - (py - t[:, 0, 1, None]) * (t[:, 2, 0] - t[:, 0, 0])[:, None]) / f
                    v = ((t[:, 1, 0] - t[:, 0, 0])[:, None] * (py - t[:, 0, 1, None]) - (t[:, 1, 1] - t[:, 0, 1])[:, None] * (px - t[:, 0, 0, None])) / f
                    i, j = np.nonzero((u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (px >= 0) & (px < n) & (py >= 0) & (py < n))
                    if not len(i):
                        continue
                    uu, vv = u[i, j], v[i, j]
                    z = t[i, 0, 2] * (1 - uu - vv) + t[i, 1, 2] * uu + t[i, 2, 2] * vv
                    tn = TN[part]
                    nn = tn[i, 0] * (1 - uu - vv)[:, None] + tn[i, 1] * uu[:, None] + tn[i, 2] * vv[:, None]
                    put(py[i, j].astype(int) * n + px[i, j].astype(int), z, nn, s)
    full = which >= 0
    colors = np.array([[int(s.color[i:i + 2], 16) / 255 for i in (1, 3, 5)] for s in parts]) ** 2.2
    nn = normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
    lit = 0.26 + 0.16 * np.clip(nn[:, 2], 0, 1) + 0.78 * np.clip(nn @ (LAMP / np.linalg.norm(LAMP)), 0, 1) + 0.10 * np.clip(nn @ to, 0, 1)
    rgb = np.zeros((n * n, 3))
    rgb[full] = np.clip(colors[which[full]] * lit[full, None], 0, 1) ** (1 / 2.2)
    # edges: another solid beside it, or a face that points elsewhere
    W, NN, F = which.reshape(n, n), nn.reshape(n, n, 3), full.reshape(n, n)
    line = np.zeros((n, n), bool)
    for ax in (0, 1):
        a, b = [slice(None)] * 2, [slice(None)] * 2
        a[ax], b[ax] = slice(None, -1), slice(1, None)
        a, b = tuple(a), tuple(b)
        cut = (W[a] != W[b]) | ((NN[a] * NN[b]).sum(axis=2) < 0.75) & F[a] & F[b]
        line[a] |= cut & F[a]
        line[b] |= cut & F[b]
    pic = rgb.reshape(n, n, 3)
    pic[line] *= 0.28
    out = np.concatenate([pic, F[:, :, None]], axis=2)
    im = Image.fromarray((out * 255).round().astype(np.uint8), "RGBA")
    # a soft shadow on the table under it
    ground = np.zeros((n, n), bool)
    low = min(P[:, 2].min() for P, _ in solids)
    for P, I in solids:
        S = P - (P[:, 2:] - low) * (LAMP / LAMP[2])[None, :]
        c = np.concatenate([S, S[I].mean(axis=1)]) @ view
        xy = (c[:, :2] * k + shift).astype(int)
        ok = ((xy >= 0) & (xy < n)).all(axis=1)
        ground[xy[ok, 1], xy[ok, 0]] = True
    shade = Image.fromarray(ground.astype(np.uint8) * 255, "L").resize((size, size)).filter(ImageFilter.MaxFilter(21)).filter(ImageFilter.GaussianBlur(14))
    im = im.resize((size, size), Image.LANCZOS)
    under = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    under.putalpha(shade.point(lambda x: int(x * 0.45)))
    under.alpha_composite(im)
    buf = io.BytesIO()
    under.save(buf, "WEBP", quality=86, method=4)
    return buf.getvalue()
