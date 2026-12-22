"""CAD engine: build → tessellate → analyse → export → verify.

All functions here are pure functions of a spec dict, so they can run inside a worker
process (see worker.py) with a hard timeout.
"""
from __future__ import annotations

import base64
import math
import os
import re
import struct
import tempfile
import time
import zipfile
from collections import OrderedDict
from typing import Any

import cadquery as cq
import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_ON, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location

from . import occ_speed
from .materials import FILAMENT_DIAMETER_MM, get_material
from .spec import resolve, spec_hash
from .templates.base import Component

occ_speed.faster()      # a shape's faces and edges are listed faster than cadquery does it; the same entries


class DesignError(Exception):
    """Raised for invalid specs or geometry failures; message is user-facing."""

    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or [message]


def _everyday_sizes(spec: dict) -> dict | None:
    from . import everyday

    return everyday.panel(spec) if spec.get("template") == "custom" else None


# ----------------------------------------------------------------------------- build
_CACHE: "OrderedDict[str, tuple[Any, list[Component]]]" = OrderedDict()


def build_components(spec: dict) -> tuple[Any, list[Component]]:
    rd = resolve(spec)
    if not rd.ok:
        raise DesignError("The design specification is invalid.", rd.errors)
    key = spec_hash(rd.canonical())
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    try:
        if getattr(rd.template, "supports_features", False):
            comps = rd.template.build_features(rd.params, rd.features)
        else:
            comps = rd.template.build(rd.params)
    except DesignError:
        raise
    except Exception as e:  # OCC failures surface as Standard_Failure etc.
        raise DesignError(f"Geometry kernel could not build this combination: {e}. "
                          "Try smaller fillets/chamfers or less aggressive dimensions.") from e
    for c in comps:
        if not c.shape.isValid():
            raise DesignError(f"Generated {c.name} is not a valid solid (kernel check failed).")
        if len(c.shape.Solids()) != 1:
            raise DesignError(f"{c.name} split into {len(c.shape.Solids())} disconnected bodies — "
                              "a cut removed too much material.")
    _CACHE[key] = (rd, comps)
    while len(_CACHE) > 24:
        _CACHE.popitem(last=False)
    return rd, comps


ANALYTIC = ("PLANE", "CYLINDER", "CONE", "SPHERE", "TORUS")


def fast_diag(shape: cq.Shape) -> float:
    """Bounding-box diagonal from control points (slightly conservative, but instant) — only
    used to pick mesh tolerances."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, b, False)
    return cq.BoundBox(b).DiagonalLength


def _surface_extremes(face_w, tri, loc, dirs=None) -> list[np.ndarray]:
    """Exact extreme points of a free-form face in ±X/±Y/±Z: start from the extreme mesh node
    and sample the true surface densely over the triangles around it (in UV, so the samples
    stay inside the trimmed face)."""
    ad = BRepAdaptor_Surface(face_w)
    trsf = loc.Transformation()
    n = tri.NbNodes()
    xyz = np.array([[q.X(), q.Y(), q.Z()] for q in (tri.Node(i).Transformed(trsf) for i in range(1, n + 1))])
    tris = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)]) - 1
    uv = np.array([[tri.UVNode(i).X(), tri.UVNode(i).Y()] for i in range(1, n + 1)])
    bary = [(a / 10, b / 10) for a in range(11) for b in range(11 - a)]
    out = []
    for ax in range(3):
        for sgn in (1, -1):
            if dirs is not None and (ax, sgn) not in dirs:
                continue
            i = int(np.argmax(sgn * xyz[:, ax]))
            best = xyz[i]
            for t in tris[(tris == i).any(axis=1)]:
                a, b, c = uv[t]
                for wa, wb in bary:
                    u, v = a * wa + b * wb + c * (1 - wa - wb)
                    q = ad.Value(float(u), float(v))
                    pt = np.array([q.X(), q.Y(), q.Z()])
                    if sgn * pt[ax] > sgn * best[ax]:
                        best = pt
            out.append(best)
    return out


def exact_bbox(shape: cq.Shape) -> cq.BoundBox:
    """Tight bounding box from the exact B-rep geometry (ignores mesh/shape tolerances).

    Analytic faces use OCC's optimal bounds. Free-form (B-spline/swept) faces of a shape that
    is already meshed are bounded by sampling the exact surface around their extreme mesh
    nodes — the same answer to ~1e-4 mm, but seconds faster on helical threads."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    free = []  # free-form faces: (face, triangulation, location, mesh-node min, max, margin)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)  # over points known to lie on the shape
    for f in shape.Faces():
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f.wrapped, loc)
        if f.geomType() in ANALYTIC or tri is None or not tri.HasUVNodes():
            BRepBndLib.AddOptimal_s(f.wrapped, b, False, False)
            continue
        trsf = loc.Transformation()
        xyz = np.array([[q.X(), q.Y(), q.Z()] for q in (tri.Node(i).Transformed(trsf) for i in range(1, tri.NbNodes() + 1))])
        mn, mx = xyz.min(axis=0), xyz.max(axis=0)
        lo, hi = np.minimum(lo, mn), np.maximum(hi, mx)  # mesh nodes lie on the exact surface
        # how far the exact surface can bulge past its mesh nodes: the triangulation's own
        # measured deflection, with a wide safety factor
        margin = 10.0 * max(float(tri.Deflection()), 1e-4) + 1e-6
        free.append((f, tri, loc, mn, mx, margin))
    if free:
        if not b.IsVoid():  # analytic faces' optimal bounds are exact
            xmin, ymin, zmin, xmax, ymax, zmax = b.Get()
            lo, hi = np.minimum(lo, [xmin, ymin, zmin]), np.maximum(hi, [xmax, ymax, zmax])
        # Only a face whose mesh comes within its margin of the box so far can extend the box,
        # so only those are refined on the exact surface (a 365-tooth helical gear: a handful of
        # its 2,000 tooth flanks instead of all of them).
        # Refined per direction: every flank of a gear touches its end planes (z), but only the
        # few teeth at the rim's x/y extremes can set those sides of the box.
        for f, tri, loc, mn, mx, margin in free:
            dirs = {(ax, -1) for ax in range(3) if mn[ax] - margin < lo[ax]} | \
                   {(ax, 1) for ax in range(3) if mx[ax] + margin > hi[ax]}
            if dirs:
                for pt in _surface_extremes(f.wrapped, tri, loc, dirs):
                    b.Add(cq.Vector(*pt).toPnt())
            b.Add(cq.Vector(*mn).toPnt())  # its nodes are on the shape
            b.Add(cq.Vector(*mx).toPnt())
    return cq.BoundBox(b)


# ----------------------------------------------------------------------------- mesh
def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


def _face_samples(face_w, tri, k: int = 3) -> list:
    """Exact points strictly inside a face: UV centroids of its k largest mesh triangles,
    evaluated on the underlying surface (so they carry no chordal error)."""
    if not tri.HasUVNodes():
        return []
    ad = BRepAdaptor_Surface(face_w)
    cand = []
    n = tri.NbTriangles()
    step = max(1, n // 1500)  # huge faces (threads): a strided subset finds large triangles just as well
    for i in range(1, n + 1, step):
        a, b, c = tri.Triangle(i).Get()
        ua, ub, uc = tri.UVNode(a), tri.UVNode(b), tri.UVNode(c)
        area = abs((ub.X() - ua.X()) * (uc.Y() - ua.Y()) - (uc.X() - ua.X()) * (ub.Y() - ua.Y()))
        cand.append((area, (ua.X() + ub.X() + uc.X()) / 3, (ua.Y() + ub.Y() + uc.Y()) / 3))
    cand.sort(key=lambda t: -t[0])
    return [ad.Value(u, v) for _, u, v in cand[:k]]


def attribute_face(face_w, tri, history: list[tuple[str, cq.Shape]], face_sets: list[set],
                   tol: float, key: int | None = None) -> str | None:
    """Which recorded feature step created this face?

    Walk the build history backwards: a face belongs to step i if it is on the final solid
    but NOT on the boundary of the solid *before* step i. Fast path: OCC booleans keep untouched
    faces as the very same TopoDS face, so identity with a face of the earlier snapshot proves
    it existed then. Otherwise exact sample points inside the face are classified against the
    earlier solid (majority vote). Faces surviving from the first snapshot are the base feature.
    """
    if not history:
        return None
    key = hash(face_w) if key is None else key  # `key`: the face's own identity when `face_w` is a piece of it
    samples = None
    for i in range(len(history) - 1, 0, -1):
        if key in face_sets[i - 1]:
            continue
        if samples is None:
            samples = _face_samples(face_w, tri)
            if not samples:
                return None
        prev = history[i - 1][1].wrapped
        need = len(samples) // 2 + 1
        off = on = 0
        for p in samples:
            if BRepClass3d_SolidClassifier(prev, p, tol).State() == TopAbs_ON:
                on += 1
            else:
                off += 1
            if off >= need or on >= need:
                break
        if off >= need:
            return history[i][0]
    return history[0][0]


def _mesh(shape: cq.Shape, tol: float, control_first: bool = False) -> None:
    """BRepMesh without surface-deflection control first (spline-extrusion faces such as GT2
    grooves otherwise get ~8k triangles each); if the mesh volume then differs from the exact
    volume by > 0.25 %, re-mesh with the control on (lofts, sweeps and threads may need it)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.GProp import GProp_GProps
    from OCP.IMeshTools import IMeshTools_Parameters

    def run(control: bool) -> None:
        if control:  # OCC's default parameter set (measured faster than the explicit struct)
            BRepMesh_IncrementalMesh(shape.wrapped, tol, False, 0.12, True)
            return
        prm = IMeshTools_Parameters()
        prm.Deflection, prm.Angle, prm.Relative, prm.InParallel = tol, 0.12, False, True
        prm.ControlSurfaceDeflection = control
        BRepMesh_IncrementalMesh(shape.wrapped, prm)

    if control_first:  # helical threads always need it; skip the cheap attempt
        run(True)
        return
    run(False)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, props, False, False, True)

    def off(exact: float) -> bool:
        return exact > 0 and abs(props.Mass() - exact) / exact > 0.0025

    # Volume() integrates linear-extrusion faces (GT2 pulley grooves) poorly: up to 0.38 % high on a
    # 138-tooth pulley, which alone failed this check and sent it to a 4.3-million-triangle re-mesh.
    # Before re-meshing a part with such faces, compare against its adaptively integrated volume
    # instead (the mesher sees shapes, not components, so it can't use Component.adaptive_volume).
    if off(shape.Volume()) and (not any(f.geomType() == "EXTRUSION" for f in shape.Faces())
                                or off(_gk_volume(shape))):
        BRepTools.Clean_s(shape.wrapped)
        run(True)


VOLUME_GK_TOL = 1e-5


def volume(shape: cq.Shape, adaptive: bool = False) -> float:
    """The volume FORGE reports (and turns into mass).

    OpenCascade's `Volume()` uses a fixed Gauss rule per face. That is exact enough for planes,
    cylinders and cones, and for the spline flanks of gears (within 3e-5 of the NURBS volume over
    the 2026-11-11 sweep), but not for the tightly curved spline grooves of GT2 pulleys, where it
    reads up to 0.4 % high. With `adaptive` (set from `Component.adaptive_volume` by the templates
    that build such shapes) the solid is integrated with OpenCascade's adaptive Gauss–Kronrod
    rule instead (`VolumePropertiesGK`, relative tolerance 1e-5). That agrees with the
    NURBS-converted volume (`nurbs_volume`: a different integrator on a different
    representation) to about 1e-6 and costs 20–30 ms more than `Volume()` on a 20–60 tooth pulley.
    Everything else gets `Volume()`, unchanged."""
    if not adaptive:
        return shape.Volume()
    return _gk_volume(shape)


def _gk_volume(shape: cq.Shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumePropertiesGK_s(shape.wrapped, props, VOLUME_GK_TOL, False, False, False, False, False)
    return props.Mass()


def nurbs_volume(shape: cq.Shape) -> float:
    """Volume of the shape converted to NURBS, integrated adaptively (1e-6 relative). It agrees with
    a converged fine mesh where Volume() does not (linear-extrusion faces), but costs 0.3–3 s on a
    gear or pulley. The app uses `volume()`; this stays as the independent reference in the tests."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(BRepBuilderAPI_NurbsConvert(shape.wrapped, True).Shape(), props, 1e-6, False)
    return props.Mass()


def _split_faces(shape: cq.Shape, n: int) -> tuple[cq.Shape, list[list]] | None:
    """A copy of `shape` with every face cut into `n` strips along v (ShapeUpgrade_ShapeDivideArea),
    and for each face of `shape` (in `shape.Faces()` order) the faces of the copy it became. The
    geometry is the same surfaces, only cut; None if the cut fails or a piece can't be traced back
    to its face (the caller then meshes the shape whole, as before)."""
    from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideArea

    try:
        div = ShapeUpgrade_ShapeDivideArea(shape.wrapped)
        div.SetSplittingByNumber(True)
        div.SetNumbersUVSplits(1, n)
        if not div.Perform():
            return None
        cut = cq.Shape.cast(div.Result())
        # the context's history, not its direct replacements: rebuilding the solid replaces the
        # pieces again (their edges were cut too), and only the history follows that
        hist = div.GetContext().History()
        faces = shape.Faces()
        owner: dict[int, int] = {}
        for i, f in enumerate(faces):
            if hist.IsRemoved(f.wrapped):
                return None
            new = list(hist.Modified(f.wrapped)) or [f.wrapped]
            for g in new:
                if owner.setdefault(hash(g), i) != i:  # a piece claimed by two faces
                    return None
        parts: list[list] = [[] for _ in faces]
        for g in cut.Faces():
            i = owner.get(hash(g.wrapped))
            if i is None:
                return None
            parts[i].append(g.wrapped)
        if not all(parts) or len(cut.Solids()) != len(shape.Solids()):
            return None
        return cut, parts
    except Exception:  # OCC failures: fall back to meshing the shape whole
        return None


def split_for_mesh(c: Component) -> tuple[cq.Shape, list[list]] | None:
    """The cut copy `tessellate` and the STL/3MF export mesh for a component with `mesh_splits`
    (long helical threads), made once per component; None to mesh `c.shape` itself."""
    if not c.mesh_splits:
        return None
    if c.mesh_split is None:
        c.mesh_split = _split_faces(c.shape, c.mesh_splits) or False
    return c.mesh_split or None


def tessellate(shape: cq.Shape, diag: float, history: list | None = None,
               feature: str | None = None, scale: float = 1.0,
               split: tuple[cq.Shape, list[list]] | None = None) -> dict:
    """Mesh the whole solid once with BRepMesh, then read each face's triangulation.

    With a build `history`, every face is tagged with the feature-tree node that created it
    (see `attribute_face`); otherwise all faces carry the component-level `feature`.
    With `split` (`split_for_mesh`), the cut copy is meshed instead and each face's pieces are
    read back as that one face, so faces, ids and features are the same as without it."""
    tol = max(diag * 0.0006, 0.005) * scale
    _mesh(split[0] if split else shape, tol, control_first=scale > 1)
    pos: list[np.ndarray] = []
    idx: list[np.ndarray] = []
    face_ranges = []
    faces_info = []
    face_sets = [{hash(f.wrapped) for f in snap.Faces()} for _, snap in history] if history else []
    off = 0
    tri_off = 0
    all_faces = shape.Faces()
    n_faces, meshed, area_sum = len(all_faces), 0, 0.0
    for fi, face in enumerate(all_faces):
        vs, ts, n_v, tri, sample_face = [], [], 0, None, face.wrapped
        for part in (split[1][fi] if split else [face.wrapped]):
            loc = TopLoc_Location()
            ptri = BRep_Tool.Triangulation_s(part, loc)
            if ptri is None or ptri.NbTriangles() == 0:
                continue
            trsf = loc.Transformation()
            pv = np.empty((ptri.NbNodes(), 3), dtype=np.float32)
            for i in range(1, ptri.NbNodes() + 1):
                p = ptri.Node(i).Transformed(trsf)
                pv[i - 1] = (p.X(), p.Y(), p.Z())
            pt = np.array([ptri.Triangle(i).Get() for i in range(1, ptri.NbTriangles() + 1)],
                          dtype=np.int64) - 1
            if part.Orientation() == TopAbs_REVERSED:
                pt = pt[:, [0, 2, 1]]
            vs.append(pv)
            ts.append(pt + n_v)
            n_v += len(pv)
            if tri is None or ptri.NbTriangles() > tri.NbTriangles():  # feature samples from the largest piece
                tri, sample_face = ptri, part
        if tri is None:
            continue
        v = np.concatenate(vs)
        t = (np.concatenate(ts) + off).astype(np.uint32)
        pos.append(v)
        idx.append(t)
        face_ranges.append([tri_off, len(t)])
        # area and centre from one surface integration: Face.Area() and Face.Center() each run
        # the same BRepGProp.SurfaceProperties call (on a 365-tooth helical gear, 2,000 faces,
        # the second call cost about 10 s)
        sp = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face.wrapped, sp)
        area_sum += sp.Mass()
        meshed += 1
        c = sp.CentreOfMass()
        info = {"id": fi, "type": face.geomType(), "area": round(sp.Mass(), 4)}
        info["center"] = [round(c.X(), 4), round(c.Y(), 4), round(c.Z(), 4)]
        try:
            if info["type"] == "CYLINDER":
                cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
                info["radius"] = round(cyl.Radius(), 4)
                ax = cyl.Axis().Direction()
                info["axis"] = [round(ax.X(), 4), round(ax.Y(), 4), round(ax.Z(), 4)]
            elif info["type"] == "PLANE":
                n = face.normalAt()
                info["normal"] = [round(n.x, 4), round(n.y, 4), round(n.z, 4)]
        except Exception:
            pass
        if history:
            info["feature"] = attribute_face(sample_face, tri, history, face_sets,
                                             max(diag * 2e-6, 1e-4), key=hash(face.wrapped))
        elif feature:
            info["feature"] = feature
        faces_info.append(info)
        off += len(v)
        tri_off += len(t)
    P = np.concatenate(pos) if pos else np.zeros((0, 3), np.float32)
    I = np.concatenate(idx) if idx else np.zeros((0, 3), np.uint32)

    # feature edges as line segments
    segs: list[float] = []
    for e in shape.Edges():
        try:
            L = e.Length()
            if L < 1e-6:
                continue
            gt = e.geomType()
            n = 1 if gt == "LINE" else int(min(96, max(8, L / max(diag * 0.01, 0.2))))
            pts = e.positions([i / n for i in range(n + 1)])
            for a, b in zip(pts[:-1], pts[1:]):
                segs.extend((a.x, a.y, a.z, b.x, b.y, b.z))
        except Exception:
            continue
    E = np.array(segs, dtype=np.float32)
    return {
        "positions": _b64(P.astype(np.float32)),
        "indices": _b64(I.astype(np.uint32)),
        "edges": _b64(E),
        "vertex_count": int(len(P)),
        "triangle_count": int(len(I)),
        "face_ranges": face_ranges,
        "faces": faces_info,
        "_P": P,
        "_I": I,
        # the part's surface area, summed from the faces integrated above (None if a face had no
        # mesh): `analyse` uses it instead of integrating every face a second time
        "_area": area_sum if meshed == n_faces else None,
    }


# ----------------------------------------------------------------------------- analysis
def _tri_geometry(P: np.ndarray, I: np.ndarray):
    v0, v1, v2 = P[I[:, 0]].astype(np.float64), P[I[:, 1]].astype(np.float64), P[I[:, 2]].astype(np.float64)
    cr = np.cross(v1 - v0, v2 - v0)
    area2 = np.linalg.norm(cr, axis=1)
    n = cr / np.maximum(area2[:, None], 1e-12)
    return v0, v1, v2, n, area2 / 2


def mesh_signed_volume(P: np.ndarray, I: np.ndarray) -> float:
    v0, v1, v2, *_ = _tri_geometry(P, I)
    return float(np.einsum("ij,ij->i", v0, np.cross(v1, v2)).sum() / 6.0)


def wall_thickness(P: np.ndarray, I: np.ndarray, samples: int = 400, seed: int = 7,
                   origin_mask: np.ndarray | None = None, faces: list | None = None) -> dict | None:
    """Sampled ray-cast wall thickness: from points on the surface, cast a ray along the inward
    normal and measure distance to the opposite surface (Möller–Trumbore, vectorised).

    The samples are spread by area, so a small thin tab on a large part gets none. `faces`, the
    (first triangle, count) of flat and round faces, adds one ray from each of them that got none
    (at most `samples`); it counts only where it leaves through a surface facing the opposite way
    (within 30°), because a ray through the edge of a chamfer is no wall."""
    if len(I) == 0:
        return None
    v0, v1, v2, n, area = _tri_geometry(P, I)
    keep = area > 1e-9
    if origin_mask is not None:
        keep &= origin_mask
    if keep.sum() == 0:
        return None
    rng = np.random.default_rng(seed)
    prob = np.where(keep, area, 0.0) / np.where(keep, area, 0.0).sum()
    # cost is samples × triangles; thread meshes run to ~200k triangles, so sample fewer there
    samples = samples if len(I) <= 60_000 else max(150, int(samples * 60_000 / len(I)))
    k = min(samples, int(keep.sum()))
    pick = rng.choice(len(I), size=k, replace=False if k < len(I) else True, p=prob)
    extra = []
    if faces:
        got = np.zeros(len(I) + 1, np.int64)
        got[1:] = np.cumsum(np.bincount(pick, minlength=len(I)))
        for s, c in faces:
            if c and got[s + c] == got[s] and keep[s:s + c].any():
                extra.append(s + int(np.argmax(np.where(keep[s:s + c], area[s:s + c], 0))))
        extra = extra[:samples]
    # random barycentric points inside picked triangles (away from edges)
    r1 = rng.uniform(0.15, 0.7, k)
    r2 = rng.uniform(0.15, 0.7, k) * (1 - r1)
    O = v0[pick] * (1 - r1 - r2)[:, None] + v1[pick] * r1[:, None] + v2[pick] * r2[:, None]
    if extra:  # from the middle of each missed face's largest triangle
        pick = np.concatenate([pick, extra])
        O = np.concatenate([O, (v0[extra] + v1[extra] + v2[extra]) / 3])
    D = -n[pick]
    O = O + D * 1e-4
    sampled, k = k, len(pick)
    e1, e2 = v1 - v0, v2 - v0
    dists = np.full(k, np.inf)
    chunk = max(1, int(1_500_000 / max(len(I), 1)))
    for s in range(0, k, chunk):
        o = O[s:s + chunk][:, None, :]
        d = D[s:s + chunk][:, None, :]
        h = np.cross(d, e2[None])
        a = np.einsum("rtk,tk->rt", h, e1)
        ok = np.abs(a) > 1e-12
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        sv = o - v0[None]
        u = f * np.einsum("rtk,rtk->rt", sv, h)
        q = np.cross(sv, e1[None])
        v = f * np.einsum("rtk,rtk->rt", np.broadcast_to(d, q.shape), q)
        t = f * np.einsum("tk,rtk->rt", e2, q)
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-3)
        t = np.where(hit, t, np.inf)
        dists[s:s + chunk] = t.min(axis=1)
        if s + chunk > sampled:
            out = np.einsum("ij,ij->i", n[t.argmin(axis=1)], D[s:s + chunk])  # 1: leaves square through the far side
            skew = (np.arange(s, s + len(out)) >= sampled) & (out < math.cos(math.radians(30)))
            dists[s:s + chunk][skew] = np.inf
    finite = np.isfinite(dists)
    if finite.sum() < 5:
        return None
    dv = dists[finite]
    order = np.argsort(dv)
    lo = dv[order[0]]
    spread = dists[:sampled][finite[:sampled]]  # by area: without the extra rays
    spread = spread if len(spread) else dv
    # thin spots: points within 15 % of the minimum, for viewport markers
    pts = O[finite][order[: min(12, len(order))]]
    return {
        "min": float(lo),
        "p05": float(np.percentile(spread, 5)),
        "median": float(np.median(spread)),
        "samples": int(finite.sum()),
        "thin_points": [[round(float(x), 3) for x in p] for p in pts if True][:12],
    }


ORIENTATIONS = {
    "+Z up (as modelled)": np.array([0, 0, 1.0]),
    "−Z up (flipped)": np.array([0, 0, -1.0]),
    "+Y up": np.array([0, 1.0, 0]),
    "−Y up": np.array([0, -1.0, 0]),
    "+X up": np.array([1.0, 0, 0]),
    "−X up": np.array([-1.0, 0, 0]),
}


def fdm_estimate(volume_mm3: float, area_mm2: float, density: float) -> dict:
    """Filament for one printed part, estimated from its volume and surface (density in g/cm³)."""
    shell = min(volume_mm3, area_mm2 * 1.2)
    infill = max(volume_mm3 - shell, 0) * 0.20
    used = shell + infill
    fil_area = math.pi * (FILAMENT_DIAMETER_MM / 2) ** 2
    return {
        "assumptions": "3 perimeters ≈ 1.2 mm shell, 20 % infill, 1.75 mm filament",
        "formula": "V_used = min(V, A·1.2) + 0.2·(V − shell);  L = V_used / (π·0.875²)",
        "used_volume_mm3": used,
        "filament_length_m": used / fil_area / 1000.0,
        "filament_mass_g": used * density / 1000.0,
    }


def print_orientations(P: np.ndarray, I: np.ndarray, ups: dict[str, np.ndarray] | None = None,
                       slack_deg: float = 0.0, masks: bool = False) -> list[dict]:
    """Each way up, best first. `ups`: the directions to try (default: the six axes). `slack_deg`:
    how far past 45° a triangle must lean to count, so that a face of exactly 45° doesn't count by
    rounding. `masks`: also return which triangles overhang and which lie on the bed."""
    v0, v1, v2, n, area = _tri_geometry(P, I)
    cen = (v0 + v1 + v2) / 3
    total = float(area.sum())
    res = []
    for label, up in (ORIENTATIONS if ups is None else ups).items():
        h = cen @ up
        hmin = (P.astype(np.float64) @ up).min()
        hmax = (P.astype(np.float64) @ up).max()
        down = -(n @ up)  # 1 = facing straight down
        on_plate = (down > 0.999) & (h - hmin < 0.05)
        overhang = (down > math.cos(math.radians(45 - slack_deg))) & ~on_plate
        oh = float(area[overhang].sum())
        ct = float(area[on_plate].sum())
        # stability: a part balanced on a line/point contact (< 2 % of its surface or < 20 mm²)
        # is not printable without supports/brim, so it ranks behind every stable option.
        unstable = ct < max(0.02 * total, 20.0)
        penalty = total if unstable else 0.0
        res.append({
            "orientation": label,
            "up": up.tolist(),
            "overhang_area": oh,
            "contact_area": ct,
            "height": float(hmax - hmin),
            "score": oh + penalty,
            "stable": not unstable,
            **({"_overhang": overhang, "_on_plate": on_plate} if masks else {}),
        })
    res.sort(key=lambda r: (round(r["score"], 0), r["height"]))
    return res


def analyse(rd, comps: list[Component], meshes: list[dict]) -> dict:
    mat = get_material(rd.spec.material)
    comp_out = []
    tot_v = tot_m = tot_a = 0.0
    all_bb = None
    for c, m in zip(comps, meshes):
        cm = get_material(c.material) if c.material else mat
        v = volume(c.shape, c.adaptive_volume)
        a = m.get("_area")
        if a is None:
            a = c.shape.Area()
        bb = exact_bbox(c.mesh_split[0] if c.mesh_split else c.shape)  # the meshed one: its mesh speeds this up
        com = cq.Shape.centerOfMass(c.shape)
        # a reference part is a mounting envelope (a motor, say): its volume says nothing about its mass
        mass = 0.0 if c.reference else v * cm["density"] / 1000.0
        mesh_v = mesh_signed_volume(m["_P"], m["_I"])
        all_bb = bb if all_bb is None else all_bb.add(bb)
        comp_out.append({
            "name": c.name,
            "material": cm["id"],
            "material_name": cm["name"],
            "density": cm["density"],
            "volume_mm3": v,
            "area_mm2": a,
            "mass_g": mass,
            "bbox": {"min": [bb.xmin, bb.ymin, bb.zmin], "max": [bb.xmax, bb.ymax, bb.zmax],
                     "size": [bb.xlen, bb.ylen, bb.zlen]},
            "center_of_mass": [com.x, com.y, com.z],
            "faces": len(c.shape.Faces()),
            "edges": len(c.shape.Edges()),
            "mesh_volume_mm3": mesh_v,
            "mesh_volume_error_pct": abs(mesh_v - v) / v * 100 if v else 0.0,
            "quantity": c.quantity,
            "purchased": c.purchased,
            "reference": c.reference,
            "bom_name": c.bom_name,
        })
        if not c.reference:
            tot_v += v * c.quantity
            tot_m += mass * c.quantity
            tot_a += a * c.quantity

    primary = comps[0]
    pm = meshes[0]
    origin_mask = None
    if primary.wall_exclude:
        origin_mask = np.ones(len(pm["_I"]), bool)
        for (start, count), f in zip(pm["face_ranges"], pm["faces"]):
            if f.get("feature") in primary.wall_exclude:
                origin_mask[start:start + count] = False
    wt = wall_thickness(pm["_P"], pm["_I"], origin_mask=origin_mask,
                        faces=[r for r, f in zip(pm["face_ranges"], pm["faces"]) if f.get("type") in ("PLANE", "CYLINDER")])
    orient = print_orientations(pm["_P"], pm["_I"])
    cyl_radii = [f["radius"] for f in pm["faces"] if f.get("radius")]
    min_hole = min(cyl_radii) * 2 if cyl_radii else None

    # Manufacturing estimates
    prim_mat = get_material(primary.material) if primary.material else mat
    v0 = comp_out[0]["volume_mm3"]
    a0 = comp_out[0]["area_mm2"]
    fdm = None
    cnc = None
    sheet = hasattr(rd.template, "flat_pattern")  # cut from sheet and bent: neither printed nor milled from a block
    if sheet:
        pass
    elif "FDM" in prim_mat["process"]:
        fdm = fdm_estimate(v0, a0, prim_mat["density"])
    else:
        bb = comp_out[0]["bbox"]["size"]
        stock = (bb[0] + 4) * (bb[1] + 4) * (bb[2] + 4)
        cnc = {
            "assumptions": "rectangular stock = bounding box + 2 mm per side",
            "formula": "removal = 1 − V / V_stock",
            "stock_volume_mm3": stock,
            "removal_pct": (1 - v0 / stock) * 100,
            "stock_mass_g": stock * prim_mat["density"] / 1000.0,
        }

    # Generic geometry-driven checks
    tpl = rd.template
    checks = [c.to_json() for c in (tpl.checks_for(rd.params, rd.spec.material) if hasattr(tpl, "checks_for")
                                    else tpl.checks(rd.params))]
    assembly = _assembly(rd, comps, checks)
    if getattr(rd.template, "supports_features", False):
        checks += [c.to_json() for c in rd.template.checks_features(rd.params, rd.features)]
    if wt:
        # judged to the micrometre: the ray starts 0.1 µm inside the surface and mesh coordinates are
        # 32-bit, so a wall of exactly 1.2 mm measures 1.1999 and would fail the limit it meets
        wmin = round(wt["min"], 3)
        status = "pass" if wmin >= 1.2 else "warn" if wmin >= 0.8 else "fail"
        checks.append({"id": "wall_raycast", "title": "Measured minimum wall (ray-cast)",
                       "status": status,
                       "plain": (f"The thinnest wall found is {wt['min']:.2f} mm; 1.2 mm or more is recommended for printing."
                                 if status == "pass" else
                                 f"The thinnest wall found is {wt['min']:.2f} mm: a 0.4 mm nozzle can print it, but 1.2 mm or more is recommended."
                                 if status == "warn" else
                                 f"The thinnest wall found is {wt['min']:.2f} mm, under the 0.8 mm that printing with a 0.4 mm nozzle needs."),
                       "detail": f"min {wt['min']:.2f} mm, 5th pct {wt['p05']:.2f} mm, median "
                                 f"{wt['median']:.2f} mm over {wt['samples']} surface samples. FDM "
                                 "with a 0.4 mm nozzle needs ≥ 0.8 mm (≥ 1.2 mm recommended). Sampled: a thin spot "
                                 "between the samples can be missed."
                                 + (" Thread teeth are not sampled (see the thread check)."
                                    if primary.wall_exclude else ""),
                       "formula": "inward-normal ray → first opposite-surface hit",
                       "kind": "geometric"})
    elif primary.wall_exclude:
        checks.append({"id": "wall_raycast", "title": "Measured minimum wall (ray-cast)", "status": "info",
                       "detail": "Not measured: every surface of this part belongs to the thread, whose "
                                 "teeth are judged by the thread check instead.",
                       "formula": "inward-normal ray → first opposite-surface hit", "kind": "geometric"})
    if min_hole is not None:
        checks.append({"id": "min_radius", "title": "Smallest cylindrical feature",
                       "status": "pass" if min_hole >= 2 else "warn",
                       "plain": (f"The smallest round feature is Ø{min_hole:.2f} mm; features under Ø2 mm print undersized."
                                 if min_hole >= 2 else
                                 f"The smallest round feature is Ø{min_hole:.2f} mm: under Ø2 mm it prints undersized. Drill or ream critical holes."),
                       "detail": f"Ø{min_hole:.2f} mm — features under Ø2 mm print undersized; "
                                 "drill or ream critical holes.",
                       "formula": "min(2·r) over cylindrical B-rep faces", "kind": "geometric"})
    best = orient[0]
    if not sheet:
        checks.append({"id": "orientation", "title": "Print orientation",
                       "status": "pass" if best["overhang_area"] < 0.05 * a0 and best["stable"] else "warn",
                       "plain": (f"Best way up to print: {best['orientation']}, but that is little to stand on. Print it with a brim or supports."
                                 if not best["stable"] else
                                 f"Best way up to print: {best['orientation']}, with {best['overhang_area']:.0f} mm² of overhang steeper than 45°."
                                 if best["overhang_area"] < 0.05 * a0 else
                                 f"Even the best way up to print, {best['orientation']}, leaves {best['overhang_area']:.0f} mm² of overhang steeper than 45°."),
                       "detail": f"Best: {best['orientation']} — {best['overhang_area']:.0f} mm² of >45° "
                                 f"overhang, {best['contact_area']:.0f} mm² bed contact."
                                 + ("" if best["stable"] else " That is little to stand on (under 20 mm² or 2 % of the "
                                    "surface): print it with a brim or supports."),
                       "formula": "score = Σ area(−n·up > cos45°, off-bed); unstable if A_contact < max(2%·A, 20 mm²)",
                       "kind": "geometric"})
    mev = comp_out[0]["mesh_volume_error_pct"]
    checks.append({"id": "mesh", "title": "Tessellation fidelity",
                   "status": "pass" if mev < 0.5 else "warn",
                   "plain": (f"The 3D view and the STL match the exact shape to {mev:.3f} % of its volume." if mev < 0.5 else
                             f"The 3D view and the STL differ from the exact shape by {mev:.3f} % of its volume."),
                   "detail": f"Viewer/STL mesh volume differs from exact B-rep volume by {mev:.3f} %.",
                   "formula": "|V_mesh − V_brep| / V_brep", "kind": "geometric"})

    size = [all_bb.xlen, all_bb.ylen, all_bb.zlen]
    return {
        "units": "mm",
        "material": mat,
        "components": comp_out,
        "totals": {"volume_mm3": tot_v, "mass_g": tot_m, "area_mm2": tot_a,
                   "bbox_size": size,
                   "bbox": {"min": [all_bb.xmin, all_bb.ymin, all_bb.zmin],
                            "max": [all_bb.xmax, all_bb.ymax, all_bb.zmax]}},
        "wall_thickness": wt,
        "min_cylinder_diameter": min_hole,
        "orientations": orient,
        "fdm": fdm,
        "cnc": cnc,
        "checks": checks,
        "derived": rd.template.derived(rd.params),
        "assembly": assembly,
    }


def _assembly(rd, comps: list[Component], checks: list[dict]) -> dict | None:
    """Measure an assembly: overlap between every pair of parts and each declared mate
    (forge/assembly.py). Appends the two summary checks; returns the details for the viewer."""
    tpl = rd.template
    mates = tpl.mates(rd.params) if len(comps) > 1 else []
    if len(comps) < 2 or not (tpl.check_interference or mates):
        return None
    from . import assembly as asm

    out: dict[str, Any] = {"pairs_checked": 0, "clashes": [], "mates": [], "unverified": []}
    if tpl.check_interference:
        res = asm.interference(comps, tpl.interference_skip)
        out["pairs_checked"] = res["pairs_checked"]
        for cl in res["clashes"]:
            shape = cl.pop("_shape")
            verts, tris = shape.tessellate(0.05, 0.3)
            cl["mesh"] = {"positions": _b64(np.array([[v.x, v.y, v.z] for v in verts], dtype=np.float32)),
                          "indices": _b64(np.array(tris, dtype=np.uint32)), "count": len(verts)}
            out["clashes"].append(cl)
        n = len(out["clashes"])
        out["unverified"] = res["unverified"]
        doubt = (" " + "; ".join(f"{u['a']} and {u['b']}" for u in res["unverified"][:3])
                 + " could not be checked: the kernel's result for that pair failed its sanity test."
                 if res["unverified"] else "")
        # largest first; overlaps equal to the printed 0.01 mm³ in name order, so the message is the same on
        # every machine (four identical screw clashes came out in a different order on Linux CI)
        worst = sorted(out["clashes"], key=lambda c: (-round(c["volume_mm3"], 2), c["a"], c["b"]))[:3]
        checks.append({
            "id": "interference", "title": "Interference between parts",
            "status": "fail" if n else "warn" if res["unverified"] else "pass",
            "plain": (f"{n} pair{'s' if n != 1 else ''} of parts overlap; the overlaps are drawn in red." if n else
                      f"No overlap was found, but {len(res['unverified'])} pair{'s' if len(res['unverified']) != 1 else ''} could not be checked."
                      if res["unverified"] else "No two parts overlap."),
            "detail": (f"{n} pair{'s' if n != 1 else ''} of parts overlap: "
                       + "; ".join(f"{c['a']} and {c['b']} by {c['volume_mm3']:.2f} mm³" for c in worst)
                       + ("; …" if n > 3 else "") + ". The overlaps are drawn in red."
                       if n else f"No two parts overlap ({res['pairs_checked']} pair{'s' if res['pairs_checked'] != 1 else ''} checked).")
                      + doubt,
            "formula": "V(A ∩ B) for every pair of solids (exact B-rep boolean)", "kind": "geometric"})
    if mates:
        out["mates"] = asm.verify_mates(comps, mates)
        bad = [m for m in out["mates"] if not m["ok"]]
        checks.append({
            "id": "mates", "title": "Assembly mates", "status": "fail" if bad else "pass",
            "plain": f"{len(bad)} of {len(out['mates'])} mates don't hold." if bad else f"All {len(out['mates'])} mates hold.",
            "detail": (f"{len(bad)} of {len(out['mates'])} mates don't hold: "
                       + "; ".join(f"{m['title']} ({m.get('detail', 'not measurable')})" for m in bad[:3])
                       if bad else f"All {len(out['mates'])} mates hold, measured on the built solids "
                                   "(axes in line, parts touching where they should, clearances as designed)."),
            "formula": "axis offset and angle; exact minimum distance between solids; bore Ø − shaft Ø",
            "kind": "geometric"})
    return out


# ----------------------------------------------------------------------------- top level
def build_design(spec: dict) -> dict:
    t0 = time.perf_counter()
    rd, comps = build_components(spec)
    t_build = time.perf_counter() - t0
    diag = 0.0
    for c in comps:
        diag = max(diag, fast_diag(c.shape))
    meshes = [tessellate(c.shape, diag, c.history, c.feature or (None if c.history else c.name),
                         c.mesh_scale, split_for_mesh(c))
              for c in comps]
    t_mesh = time.perf_counter() - t0 - t_build
    analysis = analyse(rd, comps, meshes)
    assembly = analysis.pop("assembly", None)
    t_an = time.perf_counter() - t0 - t_build - t_mesh
    if getattr(rd.template, "supports_features", False):
        tree = rd.template.feature_tree_features(rd.params, rd.features)
    else:
        tree = rd.template.feature_tree(rd.params)
    mats = {c.name: (c.material or rd.spec.material) for c in comps}
    for m in meshes:
        m.pop("_P"), m.pop("_I")
    from .report import bom_rows  # local import: report pulls in reportlab

    bom = bom_rows({"spec": rd.canonical(), "analysis": analysis})
    try:  # what can be done about the warnings and failures (forge/review.py); never fails a build
        from .review import measured_of, review

        rev = review(rd.canonical(), analysis["checks"], measured_of({"analysis": analysis}))
    except Exception:  # noqa: BLE001
        rev = None
    return {
        "bom": bom,
        "review": rev,
        "spec": rd.canonical(),
        "spec_hash": spec_hash(rd.canonical()),
        "components": [{"name": c.name, "material": mats[c.name],
                        "color": get_material(mats[c.name])["color"], "mesh": m}
                       for c, m in zip(comps, meshes)],
        "analysis": analysis,
        "feature_tree": [n.to_json() for n in tree],
        "recipe": _everyday_sizes(rd.canonical()),  # an everyday object's own sizes (forge/everyday.py), else None
        "kinematics": [k for k in rd.template.kinematics(rd.params) if k["component"] in {c.name for c in comps}],
        "explode": [e for e in rd.template.explode(rd.params) if e["component"] in {c.name for c in comps}],
        "assembly": assembly,
        "flat_pattern": ({k: v for k, v in rd.template.flat_pattern(rd.params).items() if k != "entities"}
                         if hasattr(rd.template, "flat_pattern") else None),
        "timing_ms": {"build": round(t_build * 1000), "tessellate": round(t_mesh * 1000),
                      "analysis": round(t_an * 1000)},
    }


# ----------------------------------------------------------------------------- export
def _compound(comps: list[Component], component: str | None, for_mesh: bool = False) -> cq.Shape:
    """The selected components as one shape; `for_mesh`: long threads' cut copies (`split_for_mesh`,
    the same solid, meshed in seconds instead of a minute), for the STL and 3MF writers."""
    sel = [c for c in comps if component in (None, "", c.name)]
    if not sel:
        raise DesignError(f"No component named '{component}'.")
    shapes = [((split_for_mesh(c) or (c.shape,))[0] if for_mesh else c.shape) for c in sel]
    return shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)


def _number_3mf_from_one(path: str) -> None:
    """CadQuery numbers a 3MF's objects from 0, and the 3MF core specification allows only 1 and up
    (ST_ResourceID). Adds one to every object id and to every reference to one; nothing else changes."""
    with zipfile.ZipFile(path) as z:
        parts = [(i, z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w") as z:
        for info, data in parts:
            if info.filename.endswith(".model"):
                # only inside these three tags: a mesh has no such attribute, and a name is left alone
                data = re.sub(rb'(<(?:object|component|item)\b[^>]*?\s(?:object)?id=")(\d+)(")',
                              lambda m: m[1] + str(int(m[2]) + 1).encode() + m[3], data)
            z.writestr(info, data)


def export_bytes(spec: dict, fmt: str, component: str | None = None) -> tuple[bytes, dict]:
    """Export CAD geometry. Returns (bytes, verification report)."""
    rd, comps = build_components(spec)
    fmt = fmt.lower()
    if fmt == "dxf":
        return _export_dxf(rd)
    if fmt == "usdz":
        return _export_usdz(rd, comps, component)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, f"out.{fmt}")
        if fmt == "step":
            sel = [c for c in comps if component in (None, "", c.name)]
            assy = cq.Assembly(name=re.sub(r"[^A-Za-z0-9_]+", "_", rd.spec.name) or "part")
            for c in sel:
                mat = get_material(c.material or rd.spec.material)
                rgb = tuple(int(mat["color"][i:i + 2], 16) / 255 for i in (1, 3, 5))
                assy.add(c.shape, name=c.name, color=cq.Color(*rgb, 1.0))
            assy.export(path, "STEP")
        elif fmt == "stl":
            shp = _compound(comps, component, for_mesh=True)
            scale = max(c.mesh_scale for c in comps if component in (None, "", c.name))
            tol = max(fast_diag(shp) * 0.0003, 0.002) * scale
            mesh_tol = tol
            cq.exporters.export(shp, path, cq.exporters.ExportTypes.STL, tolerance=tol,
                                angularTolerance=0.1)
        elif fmt == "3mf":
            shp = _compound(comps, component, for_mesh=True)
            scale = max(c.mesh_scale for c in comps if component in (None, "", c.name))
            cq.exporters.export(shp, path, "3MF", tolerance=max(fast_diag(shp) * 0.0003, 0.002) * scale,
                                angularTolerance=0.1)
            _number_3mf_from_one(path)
        else:
            raise DesignError(f"Unsupported export format '{fmt}'.")
        with open(path, "rb") as fh:
            data = fh.read()
        report = verify_export(fmt, path, comps, component, locals().get("mesh_tol"))
    return data, report


def _export_usdz(rd, comps: list[Component], component: str | None) -> tuple[bytes, dict]:
    """The design's display mesh (the triangles the viewer shows, one mesh per component with its
    material's colour) as a USDZ file at true size: metres, Y up, standing on the ground plane
    (`usdz.py`). The file is read back and compared with the solid before it is returned: the
    volume inside its triangles against the exact B-rep volume, its bounding box against the
    B-rep's, and the archive's layout against the USDZ rules. The report's `entries` has the
    figures per component; the top level has the worst of them."""
    from . import usdz

    sel = [c for c in comps if component in (None, "", c.name)]
    if not sel:
        raise DesignError(f"No component named '{component}'.")
    diag = max(fast_diag(c.shape) for c in comps)  # as `build_design`: the same mesh as on screen
    parts, expected, tol = [], [], 0.0
    for c in sel:
        m = tessellate(c.shape, diag, None, None, c.mesh_scale, split_for_mesh(c))
        tol = max(tol, max(diag * 0.0006, 0.005) * c.mesh_scale)
        bb = exact_bbox(c.mesh_split[0] if c.mesh_split else c.shape)
        parts.append({"name": c.name, "color": get_material(c.material or rd.spec.material)["color"],
                      "P": m["_P"], "I": m["_I"]})
        expected.append({"name": c.name, "volume_mm3": volume(c.shape, c.adaptive_volume),
                         "area_mm2": m["_area"] if m["_area"] is not None else c.shape.Area(),
                         "bbox_min": [bb.xmin, bb.ymin, bb.zmin], "bbox_max": [bb.xmax, bb.ymax, bb.zmax],
                         "triangles": int(len(m["_I"]))})
    data = usdz.write(rd.spec.name, parts)
    rep = usdz.verify(data, expected, tol)
    entries = rep.pop("components")
    rep.update(entries=entries, components=len(entries), mesh_tolerance_mm=tol,
               expected_volume_mm3=sum(e["expected_volume_mm3"] for e in entries),
               mesh_volume_mm3=sum(e["mesh_volume_mm3"] for e in entries),
               volume_error_pct=max(e["volume_error_pct"] for e in entries),
               bbox_error_mm=max(e["bbox_error_mm"] for e in entries),
               watertight=all(e["watertight"] for e in entries))
    return data, rep


def _export_dxf(rd) -> tuple[bytes, dict]:
    """The flat pattern of a sheet-metal part as an R12 DXF, verified by reading the file back
    with the independent parser: the blank's size, the number of holes and the bend lines must
    be what the template computed."""
    from . import dxf

    if not hasattr(rd.template, "flat_pattern"):
        raise DesignError(f"{rd.template.name} has no flat pattern: DXF export is for sheet-metal parts.")
    flat = rd.template.flat_pattern(rd.params)
    text = dxf.write(flat["entities"])
    back = dxf.summary(dxf.read(text))
    checks = {"flat_length_mm": back["width"], "flat_width_mm": back["height"], "holes": back["holes"],
              "bend_lines": back["bend_lines"], "cut_length_mm": back["cut_length"]}
    ok = (abs(back["width"] - flat["length"]) < 1e-4 and abs(back["height"] - flat["width"]) < 1e-4
          and back["holes"] == len(flat["holes"]) and back["bend_lines"] == len(flat.get("bend_xs", [flat["bend_x"]]))
          and abs(back["cut_length"] - flat["cut_length"]) < 1e-3)
    data = text.encode("ascii")
    return data, {"format": "dxf", "bytes": len(data), "ok": ok, "checks": checks, "units": "mm",
                  "layers": ["CUT", "BEND"], "note": flat["note"]}


def verify_export(fmt: str, path: str, comps: list[Component], component: str | None,
                  mesh_tol: float | None = None) -> dict:
    sel = [c for c in comps if component in (None, "", c.name)]
    expected = sum(volume(c.shape, c.adaptive_volume) for c in sel)
    adaptive = any(c.adaptive_volume for c in sel)  # read the file back with the same integrator
    rep: dict[str, Any] = {"format": fmt, "bytes": os.path.getsize(path), "expected_volume_mm3": expected}
    if fmt == "step":
        imp = cq.importers.importStep(path)
        solids = imp.solids().vals()
        vol = sum(volume(s, adaptive) for s in solids)
        rep.update(reimported_solids=len(solids), reimported_volume_mm3=vol,
                   volume_error_pct=abs(vol - expected) / expected * 100,
                   all_valid=all(s.isValid() for s in solids))
        rep["ok"] = rep["volume_error_pct"] < 0.01 and len(solids) == len(sel) and rep["all_valid"]
    elif fmt == "stl":
        P, I = read_stl(path)
        vol = mesh_signed_volume(P, I)
        wt = is_watertight(I)
        rep.update(triangles=int(len(I)), mesh_volume_mm3=vol,
                   volume_error_pct=abs(vol - expected) / expected * 100, watertight=wt)
        # Every facet lies within mesh_tol of the exact surface, so |ΔV| ≤ tol·A rigorously.
        # Threads (huge area per volume) can exceed 0.5 % yet sit well inside that bound.
        area = sum(c.shape.Area() for c in sel)
        bound = (mesh_tol or 0) * area / expected * 100
        rep["chordal_bound_pct"] = bound
        rep["ok"] = len(I) > 0 and wt and rep["volume_error_pct"] < max(0.5, bound)
    elif fmt == "3mf":
        import zipfile
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            model = next((n for n in names if n.endswith(".model")), None)
            body = z.read(model).decode() if model else ""
        rep.update(entries=names, triangles=body.count("<triangle "))
        rep["ok"] = bool(model) and rep["triangles"] > 0
    return rep


def read_stl(path: str) -> tuple[np.ndarray, np.ndarray]:
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:5].lower() == b"solid" and b"facet" in data[:400]:
        nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        V = np.array(nums, dtype=np.float64).reshape(-1, 3)
    else:
        n = struct.unpack("<I", data[80:84])[0]
        rec = np.frombuffer(data[84:84 + n * 50], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", 9),
                                                                   ("a", "<u2")]))
        V = rec["v"].reshape(-1, 3).astype(np.float64)
    # weld vertices
    key = np.round(V, 5)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return uniq, inv.reshape(-1, 3)


def is_watertight(I: np.ndarray) -> bool:
    e = np.concatenate([I[:, [0, 1]], I[:, [1, 2]], I[:, [2, 0]]])
    e.sort(axis=1)
    _, counts = np.unique(e, axis=0, return_counts=True)
    return bool(len(counts)) and bool((counts == 2).all())


# ----------------------------------------------------------------------------- drawings
_PATH_RE = re.compile(r'<path d="([^"]+)"')


def _svg_polylines(svg: str) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]]]:
    hidden_part, _, visible_part = svg.partition("<!-- solid lines -->")
    out = []
    for part in (visible_part, hidden_part):
        lines = []
        for d in _PATH_RE.findall(part):
            pts = [(float(x), float(y)) for x, y in re.findall(r"[ML]\s*(-?[\d.e+-]+),(-?[\d.e+-]+)", d)]
            if len(pts) >= 2:
                lines.append(pts)
        out.append(lines)
    return out[0], out[1]


VIEWS = {
    "front": ((0, -1, 0), "Front"),
    "top": ((0, 0, 1), "Top"),
    "right": ((1, 0, 0), "Right"),
    "iso": ((1, -1, 1), "Isometric"),
}


VIEW_AXES = {"front": (0, 2), "right": (1, 2), "top": (0, 1)}  # model axes across and up the page

VIEW_FIX = {
    "front": lambda u, v: (v, -u),  # exporter: u = −Z, v = X
    "right": lambda u, v: (-v, u),  # exporter: u = Z, v = −Y
    "iso": lambda u, v: (u * 0.5 + v * 0.8660254037844386, v * 0.5 - u * 0.8660254037844386),  # exporter: Y straight up; Z is meant to be
}


def _rdp(pts: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Ramer–Douglas–Peucker polyline simplification (iterative)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1e-12
        best, idx = -1.0, -1
        for i in range(a + 1, b):
            d = abs(dy * (pts[i][0] - x1) - dx * (pts[i][1] - y1)) / n
            if d > best:
                best, idx = d, i
        if best > eps:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def _display_compound(comps: list[Component]) -> cq.Shape:
    shapes = [c.display_shape or c.shape for c in comps]
    return shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)


def thumbnail_svg(spec: dict, size: int = 96) -> str:
    """Isometric hidden-line thumbnail (OCC HLR, visible edges only) as a compact SVG string."""
    rd, comps = build_components(spec)
    shp = _display_compound(comps)
    svg = cq.exporters.getSVG(shp, {"projectionDir": (1, -1, 1), "showHidden": False,
                                    "width": 400, "height": 400, "showAxes": False})
    vis, _ = _svg_polylines(svg)
    vis = [[VIEW_FIX["iso"](*q) for q in pl] for pl in vis]
    xs = [p[0] for pl in vis for p in pl] or [0.0]
    ys = [p[1] for pl in vis for p in pl] or [0.0]
    x0, y0 = min(xs), min(ys)
    span = max(max(xs) - x0, max(ys) - y0, 1e-9)
    pad = 0.06 * size
    k = (size - 2 * pad) / span
    ox = pad + ((size - 2 * pad) - (max(xs) - x0) * k) / 2
    oy = pad + ((size - 2 * pad) - (max(ys) - y0) * k) / 2
    parts = []
    for pl in vis:
        pts = _rdp([(ox + (x - x0) * k, oy + (max(ys) - y) * k) for x, y in pl], 0.12)      # an SVG's y goes down
        parts.append("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" fill="none" '
            f'stroke="#cbd5e1" stroke-width="0.7" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{"".join(parts)}"/></svg>')


def drawing_views(spec: dict) -> dict:
    """Orthographic hidden-line views from OCC's HLR algorithm (via CadQuery's SVG exporter)."""
    rd, comps = build_components(spec)
    shp = _display_compound(comps)
    bb = exact_bbox(shp)
    box = (bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax)
    note = " ".join(dict.fromkeys(c.drawing_note for c in comps if c.drawing_note))
    out = {}
    for key, (d, label) in VIEWS.items():
        svg = cq.exporters.getSVG(shp, {"projectionDir": d, "showHidden": key != "iso",
                                        "width": 400, "height": 400, "showAxes": False})
        vis, hid = _svg_polylines(svg)
        # Orient to drafting convention (Z up; front: +X right; right side: +Y right). The
        # exporter's projector leaves the front view mirrored and the right view on its side.
        fix = VIEW_FIX.get(key)
        if fix:
            vis = [[fix(*q) for q in pl] for pl in vis]
            hid = [[fix(*q) for q in pl] for pl in hid]
        xs = [p[0] for pl in vis + hid for p in pl] or [0]
        ys = [p[1] for pl in vis + hid for p in pl] or [0]
        out[key] = {"label": label, "visible": vis, "hidden": hid,
                    "bounds": [min(xs), min(ys), max(xs), max(ys)]}
        if key in VIEW_AXES:  # the printed dimensions come from these: the solid's size, not the drawn lines
            i, j = VIEW_AXES[key]
            out[key]["bounds"] = [box[0][i], box[0][j], box[1][i], box[1][j]]
        if note:
            out[key]["note"] = note
    return out
