"""Turn a FORGE part plus an FEA-style setup into a topology-optimisation problem.

- **Design domain:** the part's own solid (default — the result can only remove material) or its
  bounding box ("let it grow"). The B-rep is voxelised on a regular grid whose cell size comes
  from a voxel budget; the cell size is nudged within ±10 % to the value whose voxel volume is
  closest to the exact B-rep volume (thin plates need their thickness to be a whole number of
  cells).
- **Inside test:** ray parity along x, y and z against the engine's tessellation, majority vote
  (vectorised; no per-voxel kernel calls).
- **Supports and loads:** the same `fixtures` / `loads` face ids as `fea.run_fea`. Each face is
  sampled densely on its tessellation; every sample hands its share of the traction to the
  nearest grid node, which gives a lumped but area-consistent load.
- **Keep regions (always solid):** a shell max(1.5 voxels, 2 mm) thick behind every fixed face,
  every loaded face and around every hole — a bolt hole must keep material around it. A hole
  is a concave cylindrical face spanning at least half a turn (bores, the round ends of slots).
- **Keep-out regions (always empty):** the holes (a column of twice the hole radius along each
  hole's axis when the domain is the bounding box, so a bolt head and a tool still fit), plus
  user boxes and cylinders. The straight middle of a slotted hole is not detected: add a
  keep-out box for it when growing into the bounding box.
- **Minimum member:** sets the density-filter radius (≥ 0.8 mm = two 0.4 mm nozzle lines, and
  ≥ 1.5 voxels so the filter can act). It is approximate; the measured minimum wall of the
  result is reported after reconstruction.
- **Print direction** (optional): adds the overhang filter (`amfilter.py`), so the design can be
  printed layer by layer along that axis without supports; the first layer of the grid in that
  direction is the build plate. Keep regions are exempt (they stay whatever the rule says).
- **Limit stress** (optional, `target_sf`): the optimiser also holds the 99th-percentile von Mises
  stress of its voxel model under strength ÷ safety factor (a p-norm approximation; solver.py).
  Whether the finished part reaches it is decided by the independent verification, not here.
- **Self-weight** is rejected: design-dependent body forces need a different interpolation
  (RAMP) to be trustworthy, which this version doesn't implement.

Units: mm, N, MPa, grams.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

from ..engine import DesignError, build_components, fast_diag, tessellate, volume, wall_thickness
from ..materials import get_material
from .solver import HEX, LoadCase, Problem, node_coords, node_id

BUDGETS = {"draft": 8_000, "fast": 30_000, "high": 120_000}  # voxels in the design domain
ORDER = ("draft", "fast", "high")


def coarse_walls_note(h: float, p05: float, finer: list[tuple[str, float, bool]] | None = None) -> str:
    """Why the voxels are too coarse for the part's walls. `finer` lists the presets that WOULD give smaller voxels
    for this run, each as (preset, its voxel size in mm, offered on this server): the builder computed them with
    the same grid fitting as the run itself, so nothing is promised that the fitting could reverse. A preset the
    host leaves out (the website has no High) is the desktop app's. No such preset: nothing is said about presets."""
    head = f"The voxels ({h:.2f} mm) are coarse for this part's walls (about {p05:.1f} mm): only {p05 / h:.1f} voxels fit across them."
    if not finer:
        return head
    parts = [f"{name.capitalize()} would give {hh:.2f} mm" + ("" if offered else " (desktop app)") for name, hh, offered in finer]
    return f"{head} For this run, " + "; ".join(parts) + "."


NOZZLE_MM = 0.4
MIN_MEMBER_MM = 2 * NOZZLE_MM
KEEP_MIN_MM = 2.0
KEEP_VOXELS = 1.5
BOLT_CLEARANCE = 2.0  # × hole radius, bounding-box domain only
MAX_FILTER_VOXELS = 4.0
MAX_TARGET_PCT = 95  # the highest mass target, % of the original: the API's limit and the app's slider
STRESS_QUANTILE = 0.99  # "Limit stress" works on the same percentile as the reported safety factor


@dataclass
class PartProblem:
    problem: Problem
    spec: dict
    setup: dict
    component: str
    material: dict
    inside: np.ndarray  # (nx, ny, nz) bool: voxels of the original part
    part_volume_mm3: float  # exact B-rep volume
    voxel_volume_mm3: float  # volume of the voxelised original part
    domain_volume_mm3: float  # volume of the voxelised design domain
    target_mass_g: float
    original_mass_g: float
    keep_fraction: float  # share of the design domain locked solid
    filter_radius_mm: float
    # surface samples of the original faces, for mapping supports and loads onto the generated
    # mesh: {"fixtures": {points, areas, normals}, "loads": [per case: [per load: {…}]]}
    samples: dict = field(default_factory=dict)
    tess: tuple | None = None  # (P, I, face_ranges): the original part's tessellation
    holes: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    bbox_max: tuple = (0.0, 0.0, 0.0)  # the part's bounding box (the grid may start slightly outside it)
    _all_faces: tuple | None = None  # (points, face id per point) over the whole original surface, built on demand
    bbox_min: tuple = (0.0, 0.0, 0.0)
    # mirror symmetry: the half of `problem` on the low side of the plane, with the plane's nodes
    # held in its normal direction — what the optimiser actually solves — and the plane's axis
    half: Problem | None = None
    symmetry: str | None = None

    @property
    def h(self) -> float:
        return self.problem.h

    def boundary(self, upsample: int = 2) -> dict:
        """The limit of the design domain for `reconstruct`: the original part's surface (its
        tessellation, plus dense samples with outward normals, half a fine cell apart, each with
        its triangle) or, for a bounding-box domain, the box."""
        p = self.problem
        if p.meta.get("domain") == "bbox":
            lo = np.asarray(self.bbox_min, float)
            hi = np.asarray(self.bbox_max, float)
            return {"kind": "box", "min": lo.tolist(), "max": hi.tolist()}
        P, I, ranges = self.tess
        pts, _, nrm, tri = sample_faces(P, I, ranges, list(ranges), p.h / upsample / 2, max_div=800, tri_ids=True)
        return {"kind": "part", "points": pts, "normals": nrm, "triangles": tri, "tess": (P, I), "inside": self.inside}

    def face_samples(self, faces) -> tuple[dict, np.ndarray]:
        """For mapping supports and loads onto a generated mesh: fine sample points (with
        normals) on the original faces `faces`, and the sample points of every *other* face —
        what a boundary triangle must not be nearer to if it is to count as lying on `faces`.
        The spacing (≤ 0.25 mm) is independent of the voxel size, so a face's outline is
        resolved equally well on a coarse grid."""
        if self._all_faces is None:
            P, I, ranges = self.tess
            area = float(sum(f for f in (0.5 * np.linalg.norm(np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]]), axis=1)).tolist()))
            spacing = max(min(self.problem.h / 2, 0.25), math.sqrt(area / 600_000))  # at most ~1.2M points
            pts, nrm, ids = [], [], []
            for fid in ranges:
                q, _, n = sample_faces(P, I, ranges, [fid], spacing, max_div=2000)
                pts.append(q)
                nrm.append(n)
                ids.append(np.full(len(q), fid))
            self._all_faces = (np.concatenate(pts), np.concatenate(nrm), np.concatenate(ids))
        pts, nrm, ids = self._all_faces
        own = np.isin(ids, [int(f) for f in faces])
        return {"points": pts[own], "normals": nrm[own]}, pts[~own]

    def summary(self) -> dict:
        p = self.problem
        return {"shape": list(p.shape), "voxel_mm": round(p.h, 4), "origin": [float(v) for v in p.origin],
                "voxels": int(p.domain.sum()), "part_voxels": int(self.inside.sum()),
                "volume_error_pct": 100 * (self.voxel_volume_mm3 / self.part_volume_mm3 - 1),
                "volume_fraction": p.volfrac, "target_mass_g": self.target_mass_g,
                "original_mass_g": self.original_mass_g, "keep_fraction": self.keep_fraction,
                "filter_radius_mm": self.filter_radius_mm, "fixed_nodes": int(p.fixed.any(axis=1).sum()),
                "load_cases": len(p.loads), "holes": len(self.holes), "notes": list(self.notes),
                "domain": p.meta.get("domain", "part"), "symmetry": self.symmetry,
                "solved_voxels": int((self.half or p).domain.sum())}


# ----------------------------------------------------------------------------- voxelisation
def _axis_parity(P: np.ndarray, I: np.ndarray, origin: np.ndarray, h: float, shape, axis: int) -> np.ndarray:
    """Inside mask from the parity of surface crossings along one axis. Rays run through voxel
    centres (nudged by an irrational fraction of a cell so they never hit a mesh edge)."""
    a, b = [(1, 2), (2, 0), (0, 1)][axis]
    na, nb, nc = shape[a], shape[b], shape[axis]
    ja, jb = 1e-4 * math.sqrt(2.0), 1e-4 * math.sqrt(3.0)
    V = P[I].astype(np.float64)  # (T, 3, 3)
    A, B, C = (V[:, :, a] - origin[a]) / h - 0.5 - ja, (V[:, :, b] - origin[b]) / h - 0.5 - jb, V[:, :, axis]
    area2 = (A[:, 1] - A[:, 0]) * (B[:, 2] - B[:, 0]) - (A[:, 2] - A[:, 0]) * (B[:, 1] - B[:, 0])
    ok = np.abs(area2) > 1e-12
    A, B, C, area2 = A[ok], B[ok], C[ok], area2[ok]
    i0 = np.clip(np.ceil(A.min(axis=1)).astype(np.int64), 0, na)
    i1 = np.clip(np.floor(A.max(axis=1)).astype(np.int64), -1, na - 1)
    j0 = np.clip(np.ceil(B.min(axis=1)).astype(np.int64), 0, nb)
    j1 = np.clip(np.floor(B.max(axis=1)).astype(np.int64), -1, nb - 1)
    ni, nj = np.maximum(i1 - i0 + 1, 0), np.maximum(j1 - j0 + 1, 0)
    cnt = ni * nj
    toggles = np.zeros((na * nb, nc + 1), np.int32)
    total = int(cnt.sum())
    if total:
        t = np.repeat(np.arange(len(cnt)), cnt)
        local = np.arange(total) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        ii = i0[t] + local // nj[t]
        jj = j0[t] + local % nj[t]
        # barycentric coordinates of the column (ii, jj) in the projected triangle
        x, y = ii.astype(float), jj.astype(float)
        w0 = ((A[t, 1] - x) * (B[t, 2] - y) - (A[t, 2] - x) * (B[t, 1] - y)) / area2[t]
        w1 = ((A[t, 2] - x) * (B[t, 0] - y) - (A[t, 0] - x) * (B[t, 2] - y)) / area2[t]
        w2 = 1.0 - w0 - w1
        hit = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        c = (w0 * C[t, 0] + w1 * C[t, 1] + w2 * C[t, 2])[hit]
        # the crossing flips every voxel whose centre lies beyond it
        kc = np.clip(np.ceil((c - origin[axis]) / h - 0.5), 0, nc).astype(np.int64)
        np.add.at(toggles, (ii[hit] * nb + jj[hit], kc), 1)
    inside = (np.cumsum(toggles, axis=1)[:, :nc] % 2 == 1).reshape(na, nb, nc)
    return np.moveaxis(inside, (0, 1, 2), (a, b, axis))


def voxelise(P: np.ndarray, I: np.ndarray, origin, h: float, shape) -> np.ndarray:
    """(nx, ny, nz) bool: voxel centres inside the closed triangle mesh (P, I)."""
    origin = np.asarray(origin, float)
    votes = sum(_axis_parity(P, I, origin, h, shape, ax).astype(np.int8) for ax in range(3))
    return votes >= 2


def _grid(bb_min: np.ndarray, bb_max: np.ndarray, h: float, sym_axis: int | None = None):
    """Grid shape and origin covering the bounding box. Along a symmetry axis the grid has an
    even number of cells and is centred on the box, so the mirror plane is a plane of nodes."""
    shape = [int(max(1, math.ceil((bb_max[i] - bb_min[i]) / h - 1e-6))) for i in range(3)]
    origin = np.array(bb_min, float)
    if sym_axis is not None:
        n = 2 * int(max(1, math.ceil((bb_max[sym_axis] - bb_min[sym_axis]) / (2 * h) - 1e-6)))
        shape[sym_axis] = n
        origin[sym_axis] = 0.5 * (bb_min[sym_axis] + bb_max[sym_axis]) - 0.5 * n * h
    return tuple(shape), origin


AXES = {"x": 0, "y": 1, "z": 2}


def half_problem(prob: Problem, axis: int) -> Problem:
    """The low half of a mirror-symmetric problem, with the mirror plane's nodes held along its
    normal. Refuses (with the reason) if the domain, the kept regions, the supports or the loads
    are not symmetric about the plane. Small differences from sampling are tolerated and removed
    by using the low half as the truth; the half loads are rescaled so the full load is exact."""
    from dataclasses import replace

    name = "xyz"[axis]
    n = prob.shape[axis]
    m = n // 2
    why = (f"Mirror symmetry about the {name} mid-plane was asked for, but {{}} not symmetric about it. "
           "Turn symmetry off or choose another plane.")

    def mismatch(a: np.ndarray) -> float:
        return float((a != np.flip(a, axis)).sum()) / max(int(a.sum()), 1)

    if mismatch(prob.domain) > 0.02:
        raise DesignError(why.format("the part is"))
    for mask in (prob.solid, prob.void):
        if mask is not None and mask.any() and mismatch(mask) > 0.10:
            raise DesignError(why.format("the kept or keep-out regions are"))
    nn = tuple(v + 1 for v in prob.shape)
    fixed = prob.fixed.reshape(*nn, 3)
    if mismatch(fixed.any(axis=-1)) > 0.15:
        raise DesignError(why.format("the fixed faces are"))
    el = [slice(None)] * 3
    el[axis] = slice(0, m)
    nd = [slice(None)] * 3
    nd[axis] = slice(0, m + 1)
    plane = [slice(None)] * 3
    plane[axis] = m
    fixed_h = fixed[tuple(nd)].copy()
    fixed_h[tuple(plane) + (axis,)] = True  # no displacement through the mirror plane
    sign = np.ones(3)
    sign[axis] = -1.0
    tang = [i for i in range(3) if i != axis]
    loads = []
    for lc in prob.loads:
        F = np.zeros((prob.n_nodes, 3))
        np.add.at(F, np.asarray(lc.nodes), np.asarray(lc.forces, float))
        F = F.reshape(*nn, 3)
        if np.abs(F - np.flip(F, axis) * sign).sum() > 0.25 * np.abs(F).sum():
            raise DesignError(why.format("the load is"))
        Fh = F[tuple(nd)].copy()
        Fh[tuple(plane)] *= 0.5  # a node on the plane belongs to both halves
        Fh[tuple(plane) + (axis,)] = 0.0
        full, half = F[..., tang].sum(axis=(0, 1, 2)), Fh[..., tang].sum(axis=(0, 1, 2))
        for k, t in enumerate(tang):  # the half must carry exactly half of the full resultant
            if abs(half[k]) > 1e-12 and abs(full[k]) > 1e-12:
                Fh[..., t] *= 0.5 * full[k] / half[k]
        Fh = Fh.reshape(-1, 3)
        nodes = np.flatnonzero(np.abs(Fh).sum(axis=1) > 0)
        loads.append(LoadCase(nodes, Fh[nodes], lc.weight))
    shape = list(prob.shape)
    shape[axis] = m
    return replace(prob, shape=tuple(shape), fixed=fixed_h.reshape(-1, 3), loads=loads,
                   domain=np.ascontiguousarray(prob.domain[tuple(el)]),
                   solid=None if prob.solid is None else np.ascontiguousarray(prob.solid[tuple(el)]),
                   void=None if prob.void is None else np.ascontiguousarray(prob.void[tuple(el)]),
                   keep_out=None if prob.keep_out is None else np.ascontiguousarray(prob.keep_out[tuple(el)]),
                   stress_exclude=(None if prob.stress_exclude is None
                                   else np.ascontiguousarray(prob.stress_exclude[tuple(el)])),
                   meta={**prob.meta, "symmetry": name})


# ----------------------------------------------------------------------------- surface sampling
def sample_faces(P: np.ndarray, I: np.ndarray, face_ranges: dict[int, tuple[int, int]], ids, spacing: float,
                 max_div: int = 400, tri_ids: bool = False):
    """Points spread over the given B-rep faces, at most `spacing` apart. Every tessellation
    triangle is cut into rows parallel to one of its two shorter edges, and each row gets as many
    points as its own width needs — so the mesher's long, thin fan triangles are covered from
    base to tip by a strip of points (a square lattice would either waste thousands of points on
    them or leave their tips empty). Returns (points, areas, outward normals); the areas of a
    triangle's points sum to its area. With `tri_ids`, also the index into `I` of each point's
    triangle."""
    pts, areas, nrm, tid = [], [], [], []
    for fid in ids:
        if fid not in face_ranges:
            continue
        start, count = face_ranges[fid]
        for j, tri in enumerate(I[start:start + count]):
            v = P[tri].astype(np.float64)
            cr = np.cross(v[1] - v[0], v[2] - v[0])
            a2 = float(np.linalg.norm(cr))
            if a2 < 1e-12:
                continue
            # start from the corner opposite the longest edge, so e1 and e2 are the shorter two, and
            # run the rows along the shortest (e1), stacked along e2: a sliver's rows then reach
            # its tip (rows along a long e1, stacked along a tiny e2, stop half-way)
            k = int(np.argmax([np.linalg.norm(v[2] - v[1]), np.linalg.norm(v[0] - v[2]), np.linalg.norm(v[1] - v[0])]))
            v0, e1, e2 = v[k], v[(k + 1) % 3] - v[k], v[(k + 2) % 3] - v[k]
            if np.linalg.norm(e1) > np.linalg.norm(e2):
                e1, e2 = e2, e1
            l1 = float(np.linalg.norm(e1))
            nv = int(min(max_div, max(1, math.ceil(np.linalg.norm(e2) / spacing))))
            t = (np.arange(nv) + 0.5) / nv  # row positions along e2
            width = 1.0 - t  # the triangle's extent along e1 in that row
            n = np.minimum(max_div, np.maximum(1, np.ceil(width * l1 / spacing))).astype(np.int64)
            row = np.repeat(np.arange(nv), n)
            i = np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
            u = (i + 0.5) / n[row] * width[row]
            w = width[row] / n[row]  # each row's strip area is shared by its points
            pts.append(v0 + u[:, None] * e1 + t[row][:, None] * e2)
            areas.append(w * (a2 / 2 / w.sum()))
            nrm.append(np.tile(cr / a2, (len(u), 1)))
            tid.append(np.full(len(u), start + j, dtype=np.int64))
    if not pts:
        out = (np.zeros((0, 3)), np.zeros(0), np.zeros((0, 3)))
        return out + (np.zeros(0, np.int64),) if tri_ids else out
    out = (np.concatenate(pts), np.concatenate(areas), np.concatenate(nrm))
    return out + (np.concatenate(tid),) if tri_ids else out


def face_perimeter(P: np.ndarray, I: np.ndarray, face_ranges: dict, ids) -> float:
    """Total outline length of the given faces: tessellation edges used by exactly one triangle
    of their face."""
    total = 0.0
    for fid in ids:
        if fid not in face_ranges:
            continue
        start, count = face_ranges[fid]
        tri = I[start:start + count].astype(np.int64)
        e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
        uniq, counts = np.unique(e, axis=0, return_counts=True)
        b = uniq[counts == 1]
        total += float(np.linalg.norm(P[b[:, 0]].astype(float) - P[b[:, 1]].astype(float), axis=1).sum())
    return total


# ----------------------------------------------------------------------------- the problem
def _open_bore(shape, f: dict, face_ranges: dict, P: np.ndarray, I: np.ndarray) -> bool:
    """True if the space just inside the cylinder face's wall is empty beyond both of its ends —
    a through bore, not the wall of a blind recess. The test points sit next to the wall (not on
    the axis: a recess around a through bore has an empty axis too), a tenth of the radius in
    from the face's own rim vertices and a little past each end."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    if f["id"] not in face_ranges:
        return False
    start, count = face_ranges[f["id"]]
    V = P[np.unique(I[start:start + count])].astype(float)
    d = V - f["origin"]
    s_ax = d @ f["axis"]
    radial = d - s_ax[:, None] * f["axis"]
    lo, hi = float(s_ax.min()), float(s_ax.max())
    eps = max(0.05, 0.02 * (hi - lo))
    for end, step in ((lo, -eps), (hi, eps)):
        rim = np.flatnonzero(np.abs(s_ax - end) < 1e-3 * max(1.0, hi - lo))
        if not len(rim):
            return False
        for k in rim[np.linspace(0, len(rim) - 1, min(8, len(rim))).astype(int)]:
            q = V[k] - 0.1 * radial[k] + f["axis"] * step
            if BRepClass3d_SolidClassifier(shape.wrapped, gp_Pnt(float(q[0]), float(q[1]), float(q[2])), 1e-6).State() != TopAbs_OUT:
                return False
    return True


def _target_volume(options: dict, original_mass_g: float, density: float) -> tuple[float, float]:
    """(target volume mm³, target mass g) from options['target']."""
    tgt = options.get("target") or {"mass_fraction": 0.5}
    if "mass_g" in tgt and tgt["mass_g"] is not None:
        mass = float(tgt["mass_g"])
    else:
        f = float(tgt.get("mass_fraction", tgt.get("volume_fraction", 0.5)))
        if not 0.05 <= f <= 0.95:
            raise DesignError("The mass target must be between 5 % and 95 % of the original part.")
        mass = f * original_mass_g
    if mass <= 0:
        raise DesignError("The mass target must be positive.")
    return mass / density * 1000.0, mass


def _keep_out_mask(keep_outs, centres: np.ndarray) -> np.ndarray:
    m = np.zeros(len(centres), bool)
    for ko in keep_outs or []:
        kind = ko.get("type")
        if kind == "box":
            lo, hi = np.asarray(ko["min"], float), np.asarray(ko["max"], float)
            if lo.shape != (3,) or hi.shape != (3,) or (hi <= lo).any():
                raise DesignError("A keep-out box needs min < max in x, y and z.")
            m |= ((centres >= lo) & (centres <= hi)).all(axis=1)
        elif kind == "cylinder":
            p0, p1, r = np.asarray(ko["p0"], float), np.asarray(ko["p1"], float), float(ko["radius"])
            ax = p1 - p0
            L = float(np.linalg.norm(ax))
            if p0.shape != (3,) or p1.shape != (3,) or L < 1e-9 or r <= 0:
                raise DesignError("A keep-out cylinder needs two different end points and a positive radius.")
            ax /= L
            d = centres - p0
            s = d @ ax
            m |= (s >= 0) & (s <= L) & (np.linalg.norm(d - s[:, None] * ax, axis=1) <= r)
        else:
            raise DesignError("Keep-outs must be boxes or cylinders.")
    return m


def _cases(setup: dict) -> list[dict]:
    """Load cases from the setup: `loads` (one case, all loads acting together) or
    `load_cases` ([{loads: [...], weight}], each solved separately)."""
    if setup.get("load_cases"):
        return [{"loads": c.get("loads") or [], "weight": float(c.get("weight", 1.0))} for c in setup["load_cases"]]
    return [{"loads": setup.get("loads") or [], "weight": 1.0}]


def problem_from_part(spec: dict, setup: dict, options: dict | None = None) -> PartProblem:
    """Build the optimisation problem. `setup` is the FEA setup ({component?, fixtures, loads});
    `options`: {target: {mass_fraction} | {mass_g}, min_member_mm, resolution: draft|fast|high,
    voxels?: explicit budget, domain: part|bbox, keep_outs: [box | cylinder], max_iter?,
    overhang?: print direction ("+z", "-x", …) for a design that prints without supports,
    symmetry?: "x" | "y" | "z" — solve half the part, mirrored about that mid-plane,
    target_sf?: limit stress — aim for this safety factor on the 99th-percentile von Mises stress}."""
    from scipy.spatial import cKDTree

    from ..fea import _faces_info

    options = options or {}
    rd, comps = build_components(spec)
    name = setup.get("component")
    comp = next((c for c in comps if c.name == name), None) if name else comps[0]
    if comp is None:
        raise DesignError(f"No component named '{name}'.")
    if comp.mesh_scale > 1:
        raise DesignError("Generative design isn't available for parts with real threads: the thread teeth "
                          "are far below the voxel size. Use an unthreaded variant.")
    grav = setup.get("gravity")
    if grav and float(grav.get("g", 0)) > 0:
        raise DesignError("Self-weight isn't supported in generative runs: a load that depends on the design "
                          "needs a different material interpolation. Turn self-weight off (it is still "
                          "included when you verify a part in the Strength tab).")
    shape = comp.shape
    nfaces = len(shape.Faces())
    fixtures = sorted({int(i) for i in setup.get("fixtures") or []})
    cases = _cases(setup)
    if not fixtures:
        raise DesignError("Pick at least one fixed face — without supports the part would just fly away.")
    load_faces: set[int] = set()
    for c in cases:
        live = [ld for ld in c["loads"] if abs(float(ld.get("force_n", 0))) > 0 and ld.get("faces")]
        if not live:
            raise DesignError("Add a load: pick the faces it acts on and a force in newtons.")
        c["loads"] = live
        for ld in live:
            load_faces |= {int(i) for i in ld["faces"]}
    for fid in set(fixtures) | load_faces:
        if not 0 <= fid < nfaces:
            raise DesignError(f"Face {fid} doesn't exist on this part.")
    if load_faces & set(fixtures):
        raise DesignError("A face can't be both fixed and loaded.")
    domain_kind = options.get("domain", "part")
    if domain_kind not in ("part", "bbox"):
        raise DesignError("The design domain must be 'part' or 'bbox'.")

    mat = get_material(comp.material or rd.spec.material)
    density = float(mat["density"])
    part_vol = float(volume(shape, comp.adaptive_volume))
    original_mass = part_vol * density / 1000.0
    target_vol, target_mass = _target_volume(options, original_mass, density)

    # ---- tessellation (the same face ids as the viewer and the FEA)
    tess = tessellate(shape, fast_diag(shape))
    P, I = tess["_P"], tess["_I"]
    face_ranges = {f["id"]: tuple(r) for f, r in zip(tess["faces"], tess["face_ranges"])}
    bb_min, bb_max = P.min(axis=0).astype(float), P.max(axis=0).astype(float)
    size = bb_max - bb_min

    # ---- voxel size: from the budget, nudged to the best volume match
    budget = int(options.get("voxels") or BUDGETS.get(options.get("resolution", "fast"), BUDGETS["fast"]))
    if not 200 <= budget <= 400_000:
        raise DesignError("The voxel budget must be between 200 and 400 000.")
    dom_vol = part_vol if domain_kind == "part" else float(np.prod(size))
    min_member = max(float(options.get("min_member_mm", 2.0)), MIN_MEMBER_MM)
    if min_member > 0.5 * float(size.max()):
        raise DesignError("The minimum member size is more than half the part.")
    h0_floor = min_member / MAX_FILTER_VOXELS   # no point resolving far below the member size
    symmetry = options.get("symmetry") or None
    if symmetry is not None and symmetry not in AXES:
        raise DesignError("Symmetry must be about the x, y or z mid-plane.")
    sym_axis = AXES[symmetry] if symmetry else None

    def fit_grid(bud: int):
        """The grid the builder selects for a voxel budget: (error, h, shape, inside, origin)."""
        start = max((dom_vol / bud) ** (1 / 3), h0_floor)
        got = None
        for d in (0.0, -0.02, 0.02, -0.04, 0.04, -0.06, 0.06, -0.08, 0.08, -0.1, 0.1):
            hh = start * (1 + d)
            gs, org_ = _grid(bb_min, bb_max, hh, sym_axis)
            ins = voxelise(P, I, org_, hh, gs)
            err = abs(ins.sum() * hh ** 3 / part_vol - 1)
            count = int(ins.sum()) if domain_kind == "part" else int(np.prod(gs))
            if count > 1.2 * bud and got is not None:
                continue  # a finer grid than the budget allows
            if got is None or err < got[0] - 1e-4:
                got = (err, hh, gs, ins, org_)
            if err < 0.004:
                break
        return got

    best = fit_grid(budget)
    _, h, gshape, inside, org = best
    if not inside.any():
        raise DesignError("The part is too thin to voxelise at this resolution — use the high resolution.")
    domain = inside.copy() if domain_kind == "part" else np.ones(gshape, bool)
    origin = tuple(float(v) for v in org)
    nx, ny, nz = gshape

    # ---- geometry helpers on the grid
    ci, cj, ck = np.nonzero(domain)
    centres = (np.stack([ci, cj, ck], axis=1) + 0.5) * h + org
    act_flat = np.ravel_multi_index((ci, cj, ck), gshape)
    off = node_id(gshape, HEX[:, 0], HEX[:, 1], HEX[:, 2])
    used = np.zeros((nx + 1) * (ny + 1) * (nz + 1), bool)
    used[(node_id(gshape, ci, cj, ck)[:, None] + off[None, :]).ravel()] = True
    act_nodes = np.flatnonzero(used)
    X = node_coords(gshape, h, origin)
    node_tree = cKDTree(X[act_nodes])

    def nearest_nodes(pts: np.ndarray) -> np.ndarray:
        return act_nodes[node_tree.query(pts)[1]]

    spacing = h / 2
    notes: list[str] = []

    # ---- supports
    fpts, fareas, fnrm = sample_faces(P, I, face_ranges, fixtures, spacing)
    if not len(fpts):
        raise DesignError("The fixed faces have no surface to hold on to.")
    fixed = np.zeros((len(X), 3), bool)
    fixed[np.unique(nearest_nodes(fpts))] = True

    # ---- loads
    load_cases: list[LoadCase] = []
    lpts_all = []
    load_samples: list[list[dict]] = []  # per case, per load: the face samples (for verification)
    for c in cases:
        F = np.zeros((len(X), 3))
        load_samples.append([])
        for ld in c["loads"]:
            ids = [int(i) for i in ld["faces"]]
            pts, areas, nrm = sample_faces(P, I, face_ranges, ids, spacing)
            if not len(pts):
                raise DesignError("A loaded face has no surface.")
            lpts_all.append(pts)
            load_samples[-1].append({"points": pts, "areas": areas, "normals": nrm,
                                     "perimeter": face_perimeter(P, I, face_ranges, ids)})
            force = float(ld["force_n"])
            direction = ld.get("direction", [0, 0, -1])
            if isinstance(direction, str):
                if direction != "normal":
                    raise DesignError("Load direction must be a non-zero 3-vector or 'normal'.")
                vec = -nrm * (force * areas / areas.sum())[:, None]  # pressure pushing into the face
            else:
                dv = np.asarray(direction, float)
                if dv.shape != (3,) or np.linalg.norm(dv) < 1e-12:
                    raise DesignError("Load direction must be a non-zero 3-vector or 'normal'.")
                vec = (dv / np.linalg.norm(dv))[None, :] * (force * areas / areas.sum())[:, None]
            np.add.at(F, nearest_nodes(pts), vec)
        F[fixed.any(axis=1)] = 0.0  # force on a held node goes straight into the support
        nodes = np.flatnonzero(np.abs(F).sum(axis=1) > 0)
        if not len(nodes):
            raise DesignError("The load acts entirely on fixed faces.")
        load_cases.append(LoadCase(nodes, F[nodes], c["weight"]))
    lpts = np.concatenate(lpts_all)

    # ---- holes: keep a ring of material, keep the bore (and bolt clearance) empty
    info = _faces_info(shape)
    # Holes: concave cylinders spanning at least half a turn (bores, the round ends of slots; a
    # 90° inside fillet is concave too, but nothing passes through it) that are *open at both
    # ends*. The wall of a recess or a pocket is a concave cylinder as well, but its axis runs
    # into material at the floor: treating it as a bore put a 55 mm bolt-clearance column through
    # a wheel and cut its hub away.
    holes = [f for f in info if f.get("hole") and f.get("span", 2 * math.pi) >= math.pi - 1e-6
             and _open_bore(shape, f, face_ranges, P, I)]
    hpts, _, _ = sample_faces(P, I, face_ranges, [f["id"] for f in holes], spacing)
    hole_list = []
    for f in holes:  # each bore with its extent along the axis, for the exact re-cut after meshing
        if f["id"] not in face_ranges:
            continue
        start, count = face_ranges[f["id"]]
        sax = (P[np.unique(I[start:start + count])].astype(float) - f["origin"]) @ f["axis"]
        hole_list.append({"id": f["id"], "origin": f["origin"].tolist(), "axis": f["axis"].tolist(),
                          "radius": float(f["radius"]), "extent": [float(sax.min()), float(sax.max())],
                          "full": bool(f.get("span", 0) >= 2 * math.pi - 1e-6)})

    # ---- keep regions: a shell behind supports, loads and holes
    keep_mm = max(KEEP_VOXELS * h, float(options.get("keep_mm", KEEP_MIN_MM)))
    kp = np.concatenate([fpts, lpts, hpts]) if len(hpts) else np.concatenate([fpts, lpts])
    dist, _ = cKDTree(kp).query(centres, distance_upper_bound=keep_mm)
    in_part = inside[ci, cj, ck]
    keep = np.isfinite(dist) & in_part  # only where the original part has material

    # ---- keep-outs
    void = _keep_out_mask(options.get("keep_outs"), centres)
    if domain_kind == "bbox":
        for f in holes:  # the bore itself and room for the bolt head, along the whole axis
            d = centres - f["origin"]
            s = d @ f["axis"]
            radial = np.linalg.norm(d - s[:, None] * f["axis"], axis=1)
            void |= (radial <= f["radius"]) | ((radial <= BOLT_CLEARANCE * f["radius"]) & ~in_part)
    keep &= ~_keep_out_mask(options.get("keep_outs"), centres)  # a user keep-out beats a keep shell
    void &= ~keep

    solid_g = np.zeros(gshape, bool)
    solid_g.ravel()[act_flat[keep]] = True
    void_g = np.zeros(gshape, bool)
    void_g.ravel()[act_flat[void]] = True
    keep_out_g = np.zeros(gshape, bool)  # the user's own keep-outs (the bores above are kept exactly by `reconstruct`)
    keep_out_g.ravel()[act_flat[_keep_out_mask(options.get("keep_outs"), centres) & void]] = True

    n_dom = int(domain.sum())
    volfrac = target_vol / (n_dom * h ** 3)
    keep_frac = float(keep.sum()) / n_dom
    free = n_dom - int(keep.sum()) - int(void.sum())
    if free <= 0:
        raise DesignError("Nothing is left to optimise: the keep and keep-out regions cover the whole part.")
    lo = (keep.sum() + 0.03 * free) / n_dom
    hi = (keep.sum() + 0.97 * free) / n_dom
    if volfrac <= lo:
        need = lo * n_dom * h ** 3 * density / 1000 / original_mass
        kept_g = keep.sum() * h ** 3 * density / 1000
        if math.ceil(100 * need + 1) > MAX_TARGET_PCT:
            # judge-pass log #43: "raise the target above 104 %" on a hinge in the Box domain, where the
            # slider stopped at 90 % (and a finer resolution measured 103 %): no target can work
            raise DesignError(
                f"No mass target can work with these supports and loads: the shells kept around the supports, "
                f"loaded faces and holes already weigh {kept_g:.1f} g at this resolution (the part weighs "
                f"{original_mass:.1f} g), so the target would have to be above {math.ceil(100 * need + 1):.0f} % of the "
                f"original, and the highest is {MAX_TARGET_PCT} %. Pick fewer or smaller supports and load faces.")
        raise DesignError(
            f"The mass target ({target_mass:.1f} g) is below what must stay: the shells around the supports, "
            f"loaded faces and holes already weigh {kept_g:.1f} g at this resolution. "
            f"Raise the target above {math.ceil(100 * need + 1):.0f} % of the original, pick smaller load faces, "
            "or use a finer resolution (the shells are at least 1.5 voxels thick).")
    if volfrac >= hi:
        most = hi * n_dom * h ** 3 * density / 1000 / original_mass
        raise DesignError(f"The mass target is as heavy as everything the design space can hold "
                          f"(about {100 * most:.0f} % of the original) — lower it.")
    if keep_frac > 0.6 * volfrac:
        notes.append(f"{100 * keep_frac / volfrac:.0f} % of the target mass is locked in the shells around supports, "
                     "loaded faces and holes, which leaves the optimiser little freedom. Smaller load faces help.")

    # voxels close to the part's own wall thickness can't describe a design inside those walls
    wt = wall_thickness(P, I, samples=200)
    if wt is not None and h > 0.4 * wt["p05"]:
        offered = tuple(r for r in os.environ.get("FORGE_GENERATIVE_RESOLUTIONS", "draft,fast,high").replace(" ", "").split(",")
                        if r in ORDER) or ORDER
        finer = []
        for name in ORDER:     # presets with a bigger budget than this run's, fitted exactly as the run's own grid was
            if BUDGETS[name] > budget:
                alt = fit_grid(BUDGETS[name])
                if alt is not None and alt[1] < 0.98 * h:
                    finer.append((name, alt[1], name in offered))
        notes.append(coarse_walls_note(h, wt["p05"], finer))
    rmin = max(min_member, 1.5 * h)
    if rmin > min_member + 1e-9:
        notes.append(f"Minimum member raised to {rmin:.2f} mm (1.5 voxels) — the grid can't resolve less.")
    E, nu = float(mat["e_mpa"]), float(mat["nu"])
    prob = Problem(shape=gshape, h=float(h), E=E, nu=nu, fixed=fixed, loads=load_cases, volfrac=float(volfrac),
                   rmin=float(rmin), origin=origin, domain=domain, solid=solid_g, void=void_g, keep_out=keep_out_g,
                   meta={"domain": domain_kind})
    if options.get("overhang"):  # print direction: the design must be printable without supports
        from . import amfilter

        if options["overhang"] not in amfilter.DIRECTIONS:
            raise DesignError("The print direction must be one of " + ", ".join(amfilter.DIRECTIONS) + ".")
        prob.overhang = options["overhang"]
    if options.get("target_sf") is not None:
        # Limit stress: the material's strength over the wanted safety factor, on the figure the
        # app reports — the 99th percentile of the von Mises stress. Active in the last two β
        # stages (Problem.stress_stage); the first two stay stiffness-only.
        sf = float(options["target_sf"])
        if not 1.0 <= sf <= 50.0:
            raise DesignError("The safety factor to aim for must be between 1 and 50.")
        strength = float(mat.get("yield_mpa") or mat["tensile_mpa"])
        prob.stress_limit = strength / sf
        prob.stress_quantile = STRESS_QUANTILE
        prob.meta["target_sf"] = sf
        prob.meta["strength_mpa"] = strength
    # a longer last stage than the solver's default: most runs then settle (max change < 0.01)
    # instead of stopping at the cap
    prob.stage_iters = (25, 20, 20, 40)
    prob.max_iter = 105
    if options.get("max_iter"):
        prob.max_iter = int(options["max_iter"])
    if options.get("stage_iters"):  # scripts only: a different cap per β stage (convergence studies)
        prob.stage_iters = tuple(int(v) for v in options["stage_iters"])
        prob.max_iter = sum(prob.stage_iters)
    if mat["id"] == "tpu":
        notes.append("TPU is far from linear-elastic; treat the result as qualitative.")
    half = None
    if sym_axis is not None:
        if prob.overhang and AXES[prob.overhang[1]] == sym_axis:
            raise DesignError("The print direction can't be along the symmetry plane's normal: layers stacked "
                              "that way are not mirror images of each other.")
        half = half_problem(prob, sym_axis)
    return PartProblem(
        problem=prob, spec=rd.canonical(), setup=setup, component=comp.name, material=mat, inside=inside,
        part_volume_mm3=part_vol, voxel_volume_mm3=float(inside.sum() * h ** 3),
        domain_volume_mm3=float(n_dom * h ** 3), target_mass_g=float(target_mass), original_mass_g=float(original_mass),
        keep_fraction=keep_frac, filter_radius_mm=float(rmin),
        samples={"fixtures": {"points": fpts, "areas": fareas, "normals": fnrm}, "loads": load_samples},
        holes=hole_list,
        notes=notes, tess=(P, I, face_ranges), bbox_max=tuple(float(v) for v in bb_max),
        bbox_min=tuple(float(v) for v in bb_min), half=half, symmetry=symmetry)
