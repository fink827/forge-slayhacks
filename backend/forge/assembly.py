"""Assemblies: interference between parts and measured mates.

Nothing here is taken from the parameters. Every number is measured on the finished B-rep
solids with the CAD kernel:

- `interference` intersects every pair of parts (OpenCascade boolean common) and reports the
  overlapping volume, so a clash is found whatever caused it.
- `verify_mates` measures what each declared mate claims: the distance between two axes, the
  gap between two parts (exact minimum distance), the radial clearance of a shaft in a bore.

A template declares its mates as data (`Template.mates`); the engine verifies them after the
build and reports the measured values next to the expected ones.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GeomAbs import GeomAbs_Cylinder

from . import occ_speed
from .templates.base import Component, Mate

occ_speed.faster()      # a shape's faces and edges are listed faster than cadquery does it; the same entries

__all__ = ["Mate", "cylinders", "axis_offset", "min_distance", "interference", "verify_mates"]

# A common volume below this is two surfaces touching, not two parts overlapping (a belt
# wrapped on a pulley measures about 2e-4 mm³).
VOLUME_TOL = 1e-3
DIST_TOL = 1e-6


def cylinders(shape: cq.Shape) -> list[dict]:
    """Every cylindrical face of a solid: radius, a point on the axis and the axis direction."""
    out = []
    for f in shape.Faces():
        ad = BRepAdaptor_Surface(f.wrapped)
        if ad.GetType() != GeomAbs_Cylinder:
            continue
        cyl = ad.Cylinder()
        ax = cyl.Axis()
        loc, d = ax.Location(), ax.Direction()
        out.append({"radius": cyl.Radius(), "origin": np.array([loc.X(), loc.Y(), loc.Z()]),
                    "axis": np.array([d.X(), d.Y(), d.Z()])})
    return out


def _axis_pairs(a: cq.Shape, b: cq.Shape, ra: float, rb: float, tol: float = 1e-3) -> list[tuple[dict, dict]]:
    ca = [c for c in cylinders(a) if abs(c["radius"] - ra) <= tol]
    cb = [c for c in cylinders(b) if abs(c["radius"] - rb) <= tol]
    return [(x, y) for x in ca for y in cb]


def axis_offset(x: dict, y: dict) -> tuple[float, float]:
    """(distance of y's axis from x's axis line, angle between the two axes in degrees)."""
    cosang = min(1.0, abs(float(x["axis"] @ y["axis"])))
    v = y["origin"] - x["origin"]
    off = float(np.linalg.norm(v - (v @ x["axis"]) * x["axis"]))
    return off, math.degrees(math.acos(cosang))


def min_distance(a: cq.Shape, b: cq.Shape) -> float:
    """Exact smallest distance between two solids (0 when they touch or overlap)."""
    d = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    d.Perform()
    if not d.IsDone():
        raise RuntimeError("distance computation failed")
    return float(d.Value())


def _inside(solid: cq.Shape, pt: cq.Vector, tol: float = 1e-5) -> bool:
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    c = BRepClass3d_SolidClassifier(solid.wrapped, gp_Pnt(pt.x, pt.y, pt.z), tol)
    return c.State() in (TopAbs_IN, TopAbs_ON)


CLIP_MIN_FACES = 400  # below this a direct boolean is already fast


def _worth_clipping(a: cq.Shape, b: cq.Shape, na: int | None = None, nb: int | None = None) -> bool:
    """`na`, `nb`: the faces of a and b when the caller has counted them already."""
    return (len(a.Faces()) if na is None else na) + (len(b.Faces()) if nb is None else nb) >= CLIP_MIN_FACES


def _clipped(s: cq.Shape, other: cq.Shape, bs, bo) -> cq.Shape:
    """`s` cut down to the region where it can meet `other`: the overlap of the two bounding
    boxes, grown by 1 % of the smaller part's size. Whatever the two parts have in common lies
    inside both boxes, so (s ∩ region) ∩ (other ∩ region) = s ∩ other exactly. Two meshing gears
    of 150 and 365 teeth overlap in a sliver a few teeth wide; intersecting the whole gears made
    OpenCascade split all 2,000 flank faces against each other (40 s)."""
    pad = 0.01 * min(bs.DiagonalLength, bo.DiagonalLength) + 1e-3
    lo = cq.Vector(max(bs.xmin, bo.xmin) - pad, max(bs.ymin, bo.ymin) - pad, max(bs.zmin, bo.zmin) - pad)
    hi = cq.Vector(min(bs.xmax, bo.xmax) + pad, min(bs.ymax, bo.ymax) + pad, min(bs.zmax, bo.zmax) + pad)
    box = cq.Solid.makeBox(hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, pnt=lo)
    return s.intersect(box)


APART_MM = 1e-3  # clearer than this, two parts can't share volume (the boolean's own fuzz is far below it)


def _apart(ca: cq.Shape, cb: cq.Shape) -> bool:
    """True when the clipped pieces provably don't overlap: their exact minimum distance (OCC
    BRepExtrema, multithreaded) exceeds APART_MM, and no solid of one lies inside the other (a
    part swallowed whole by the other has its boundary far from the other's too). On two
    meshing helical gears that conclude "no overlap" this is a few seconds where the boolean
    took 25. When the pieces are closer, the caller runs the boolean."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.Extrema import Extrema_ExtFlag_MIN

    if not ca.Solids() or not cb.Solids():
        return True  # one part has nothing inside the shared region
    d = BRepExtrema_DistShapeShape()
    d.LoadS1(ca.wrapped)
    d.LoadS2(cb.wrapped)
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.SetMultiThread(True)
    d.Perform()
    if not d.IsDone() or d.Value() <= APART_MM:
        return False
    for s, other in ((ca, cb), (cb, ca)):  # containment: one vertex of each solid, tested in the other piece
        for sol in s.Solids():
            v = sol.Vertices()
            if v and _inside(other, cq.Vector(*v[0].toTuple())):
                return False
    return True


def _overlap(a: cq.Shape, b: cq.Shape, ba=None, bb=None, na: Callable[[], int] | None = None,
             nb: Callable[[], int] | None = None) -> "cq.Shape | None | str":
    """The solid common to a and b, None when they don't overlap, or "unverified" when the
    kernel's answer fails a sanity check. A boolean between surfaces that line up exactly (two
    helical threads in phase, say) can return one of its arguments whole; every vertex of a
    true common solid lies in or on both parts, so that is tested before the result is believed."""
    # `ba`, `bb`, `na`, `nb`: the boxes and (as functions) the face counts, when the caller measures one part against many
    ba, bb = ba or a.BoundingBox(), bb or b.BoundingBox()
    if (ba.xmin > bb.xmax or bb.xmin > ba.xmax or ba.ymin > bb.ymax or bb.ymin > ba.ymax
            or ba.zmin > bb.zmax or bb.zmin > ba.zmax):
        return None
    if _worth_clipping(a, b, na and na(), nb and nb()):
        ca, cb = _clipped(a, b, ba, bb), _clipped(b, a, bb, ba)
        if _apart(ca, cb):
            return None
        common = ca.intersect(cb)
    else:
        common = a.intersect(b)
    try:
        if common.Volume() <= VOLUME_TOL:
            return None
    except Exception:  # an empty compound has no volume
        return None
    verts = common.Vertices()
    step = max(1, len(verts) // 16)
    for v in verts[::step]:
        pt = cq.Vector(*v.toTuple())
        if not (_inside(a, pt) and _inside(b, pt)):
            return "unverified"
    return common


def interference(comps: list[Component], skip: tuple[tuple[str, str], ...] = ()) -> dict:
    """Overlap between every pair of parts. Returns {pairs_checked, clashes: [{a, b,
    volume_mm3, center, bbox, _shape}], unverified: [{a, b}]}: `_shape` is the overlapping
    solid, for display; `unverified` lists pairs whose boolean result failed its sanity check
    and is therefore not reported either way."""
    clashes = []
    unverified = []
    n = 0
    skipset = {frozenset(s) for s in skip}
    boxes: dict[int, Any] = {}
    faces: dict[int, int] = {}

    def box(k: int):
        if k not in boxes:
            boxes[k] = comps[k].shape.BoundingBox()
        return boxes[k]

    def nfaces(k: int) -> Callable[[], int]:
        def count() -> int:
            if k not in faces:
                faces[k] = len(comps[k].shape.Faces())
            return faces[k]
        return count

    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            if frozenset((comps[i].name, comps[j].name)) in skipset:
                continue
            n += 1
            common = _overlap(comps[i].shape, comps[j].shape, box(i), box(j), nfaces(i), nfaces(j))
            if common is None:
                continue
            if isinstance(common, str):
                unverified.append({"a": comps[i].name, "b": comps[j].name})
                continue
            bb = common.BoundingBox()
            c = cq.Shape.centerOfMass(common)
            clashes.append({"a": comps[i].name, "b": comps[j].name, "volume_mm3": float(common.Volume()),
                            "center": [c.x, c.y, c.z],
                            "bbox": {"min": [bb.xmin, bb.ymin, bb.zmin], "max": [bb.xmax, bb.ymax, bb.zmax]},
                            "_shape": common})
    return {"pairs_checked": n, "clashes": clashes, "unverified": unverified}


def verify_mates(comps: list[Component], mates: list[Mate]) -> list[dict]:
    """Measure each mate on the built solids. Returns per mate {kind, a, b, title, expected,
    measured, ok, detail}; `ok` is False when the measurement disagrees with the claim."""
    by = {c.name: c.shape for c in comps}
    out = []
    for m in mates:
        row = {"kind": m.kind, "a": m.a, "b": m.b, "title": m.title, "ok": False, "expected": None, "measured": None}
        if m.a not in by or m.b not in by:
            continue  # an optional part that isn't in this build
        A, B = by[m.a], by[m.b]
        if m.kind in ("coaxial", "fit"):
            pairs = _axis_pairs(A, B, m.ra, m.rb)
            if not pairs:
                row["detail"] = f"no Ø{2 * m.ra:g} / Ø{2 * m.rb:g} cylinders found to compare"
                out.append(row)
                continue
            (x, y), (off, ang) = min(((pr, axis_offset(*pr)) for pr in pairs), key=lambda t: t[1])
            row["measured"] = {"axis_offset_mm": off, "angle_deg": ang}
            row["expected"] = {"axis_offset_mm": 0.0, "angle_deg": 0.0}
            row["ok"] = off <= 1e-6 and ang <= 1e-6
            row["detail"] = f"axes {off:.4f} mm apart, {ang:.4f}° out of parallel"
            if m.kind == "fit":
                clr = 2 * (y["radius"] - x["radius"])
                row["measured"]["diametral_clearance_mm"] = clr
                row["expected"]["diametral_clearance_mm"] = m.expect
                row["ok"] = row["ok"] and abs(clr - m.expect) <= 1e-6
                row["detail"] = (f"Ø{2 * x['radius']:.3f} in Ø{2 * y['radius']:.3f}: {clr:.3f} mm diametral "
                                 f"clearance, {row['detail']}")
        else:
            d = min_distance(A, B)
            want = 0.0 if m.kind == "contact" else m.expect
            row["measured"] = {"distance_mm": d}
            row["expected"] = {"distance_mm": want}
            row["ok"] = abs(d - want) <= DIST_TOL
            row["detail"] = ("touching (0 mm gap)" if m.kind == "contact" and row["ok"]
                             else f"smallest gap {d:.4f} mm" + ("" if row["ok"] else f", expected {want:g} mm"))
        out.append(row)
    return out
