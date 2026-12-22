"""Bought parts that FORGE models with a solid, by catalogue key.

A system names one of these in `bought_from`; the words, the source and the cited size are FORGE's own record, never text a
user wrote. The part is classified as bought only while the solid built for it is the cited one: when an edit takes it away
(another length, diameter, flat or material) the claim is dropped, the part is a made part again, and the build says why."""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

TOL = 0.01      # mm

BOUGHT: dict[str, dict[str, Any]] = {
    "kb3d_d_shaft_5x45": {
        "source": ("KB-3D, \"Linear Shaft - 5mm - Bearing Steel - D Cut\", 45 mm with a 1 mm D-cut, "
                   "https://kb-3d.com/store/hardware/270-linear-shaft-5mm-bearing-steel-d-cut-multiple-lengths.html (read 2026-12-12). "
                   "The page gives the cut's depth, not where the flat starts or how far it runs: FORGE ASSUMES a single flat 34 mm long "
                   "reaching the end that carries the gear's D-bore (the extent the example models), which is FORGE's assumption and not the seller's"),
        "material": "steel100cr6", "length_mm": 45.0, "diameter_mm": 5.0, "end_flat_depth_mm": 1.0,
        # ASSUMED, not the seller's: the flat the example models runs from the gear's back face to the shaft's front end (the z-max end of
        # the part's own frame), 45 - 11 = 34 mm. The page states none; the check holds the part to this one extent
        "flat_length_mm": 34.0,
    },
}


def _faces(shape: cq.Shape):
    """The solid's faces by what they are: cylinders (radius, offset of the axis from the z axis, tilt from z), planes square to
    z (their z), planes parallel to z (their distance from the axis), and what is neither."""
    cyl, ends, flats, other = [], [], [], []
    for f in shape.Faces():
        a = BRepAdaptor_Surface(f.wrapped)
        t = a.GetType()
        if t == GeomAbs_Cylinder:
            c = a.Cylinder()
            d, loc = c.Axis().Direction(), c.Location()
            tilt = math.degrees(math.acos(min(1.0, abs(d.Z()))))
            off = math.hypot(loc.X() - d.X() * (loc.X() * d.X() + loc.Y() * d.Y() + loc.Z() * d.Z()),
                             loc.Y() - d.Y() * (loc.X() * d.X() + loc.Y() * d.Y() + loc.Z() * d.Z()))
            cyl.append((c.Radius(), off, tilt))
        elif t == GeomAbs_Plane:
            pl = a.Plane()
            n, loc = pl.Axis().Direction(), pl.Location()
            if abs(abs(n.Z()) - 1) < 1e-6:
                ends.append((loc.Z(), f))
            elif abs(n.Z()) < 1e-6:
                fb = f.BoundingBox()
                flats.append((abs(n.X() * loc.X() + n.Y() * loc.Y()), fb.zmin, fb.zmax, f))
            else:
                other.append("a plane tilted to the axis")
        else:
            other.append(f"a {f.geomType().lower()} face")
    return cyl, ends, flats, other


def mismatches(key: str, shape: cq.Shape, material: str | None) -> list[str]:
    """What of the finished solid differs from the cited part (empty: it is the cited part). The shape is in the part's own
    frame, its axis along z from the underside, after every joint cut. The part is identified by its faces, not by its
    bounding box: a cylindrical face of the cited diameter along the long axis, one planar flat of the cited depth, planes square to the
    axis for the ends, and nothing else. Every number is compared with the catalogue's NOMINAL value within ±0.01 mm; the
    seller's own tolerances (the page prints -0.003 to -0.01 mm on the diameter, 0 to 0.3 mm on the length) are not applied."""
    e = BOUGHT[key]
    out: list[str] = []
    if material != e["material"]:
        out.append(f"its material is {material}, the cited part is {e['material']}")
    bb = shape.BoundingBox()
    length = bb.zmax - bb.zmin
    if abs(length - e["length_mm"]) > TOL:
        out.append(f"its length is {length:.4f} mm, the cited part is {e['length_mm']:g} mm (nominal, within ±{TOL:g} mm)")
    cyl, ends, flats, other = _faces(shape)
    r = e["diameter_mm"] / 2
    good = [c for c in cyl if abs(c[0] - r) <= TOL / 2 and c[1] <= TOL and c[2] < 0.01]
    if not good:
        out.append(f"it has no cylindrical face of Ø{e['diameter_mm']:g} mm along its long axis "
                   f"(nominal, within ±{TOL:g} mm); its round faces are {sorted({round(2 * c[0], 4) for c in cyl}) or 'none'}")
    if len(good) != len(cyl):
        out.append("it has another round face (a groove, hole or step) that the cited part does not have")
    want = r - e["end_flat_depth_mm"]
    if len(flats) != 1 or abs(flats[0][0] - want) > TOL:
        out.append(f"it has {len(flats)} flat face{'' if len(flats) == 1 else 's'} along its axis"
                   + (f" at {flats[0][0]:.4f} mm from the axis" if len(flats) == 1 else "")
                   + f"; the cited part has one, {e['end_flat_depth_mm']:g} mm deep, {want:g} mm from the axis (nominal, within ±{TOL:g} mm)")
    if len(flats) == 1:       # where it runs: from the recorded length below the z-max end face up to that end (FORGE's assumption)
        lo, hi = flats[0][1], flats[0][2]
        if abs(hi - bb.zmax) > TOL or abs((hi - lo) - e["flat_length_mm"]) > TOL:
            out.append(f"its flat runs {lo - bb.zmin:.4f} to {hi - bb.zmin:.4f} mm along it ({hi - lo:.4f} mm long); the model of the cited part "
                       f"has it {e['flat_length_mm']:g} mm long ending at the end face at {length:g} mm, an assumption because the "
                       f"seller states no extent (nominal, within ±{TOL:g} mm)")
    if len(flats) == 1 and ends:     # topologically: the flat meets the end face itself, so a round lip (a step a few microns short of
        top = max(ends, key=lambda t: t[0])[1]          # the end, inside the nominal tolerance) cannot stand in front of a D-bore
        if not any(a.isSame(b) for a in flats[0][3].Edges() for b in top.Edges()):
            out.append("its flat does not reach the end face: a round step stands between them, which a D-bore could not pass")
    if not any(abs(z - bb.zmin) <= TOL for z, _ in ends) or not any(abs(z - bb.zmax) <= TOL for z, _ in ends):
        out.append("it has no flat end face square to its axis at each end")
    if other:
        out.append("it has " + ", ".join(sorted(set(other))) + ", which the cited part does not")
    return out
