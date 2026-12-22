"""How much of a shaft is inside a bore, measured on the two placed solids.

Two cylinders on one line have the right clearance whether or not one is inside the other, so a
fit is only a fit when this says so.
"""
from __future__ import annotations

import cadquery as cq
import numpy as np
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

from .. import assembly as asm
from .. import engine
from .frames import inverse, location

AXIS_TOL = 1e-3     # mm
FLAT_MATCH = 0.15   # mm: a bore's flat and a shaft's this close (validate.FLAT_PLAY) are one pair
FLAT_EPS = 1e-6     # mm: the round-off in a distance read off a placed solid
MIN_FLAT_D = 1.0    # rule of thumb: a D-bore wants at least this many shaft diameters of the flat inside it


def flats_meet(gap: float) -> bool:
    """Whether a bore's flat this far (mm) outside the shaft's sits on it: from touching to `FLAT_MATCH`."""
    return -FLAT_EPS <= gap <= FLAT_MATCH + FLAT_EPS


def _along(shape, radius: float, frame: np.ndarray) -> list[tuple[float, float]]:
    """Where the shape has a cylindrical face of this radius round the frame's z: [(from, to)] along z."""
    out = []
    for f in shape.moved(location(inverse(frame))).Faces():
        if f.geomType() != "CYLINDER":
            continue
        (c,) = asm.cylinders(f)
        if (abs(c["radius"] - radius) <= AXIS_TOL and abs(c["axis"][2]) >= 1 - 1e-9
                and np.hypot(*c["origin"][:2] - c["axis"][:2] / c["axis"][2] * c["origin"][2]) <= AXIS_TOL):
            bb = engine.exact_bbox(f)
            out.append((bb.zmin, bb.zmax))
    return out


def engaged(shaft, si, bore, bi) -> tuple[list[tuple[float, float]], float]:
    """The stretches of the shaft that are inside the bore, in mm along the shaft interface's z from its
    origin, and how far apart the two are when there is none. `shaft` and `bore` are placed parts,
    `si` and `bi` the interfaces (each with a diameter)."""
    frame = shaft.transform @ si.matrix()
    a = _along(shaft.world_of(si).shape, si.diameter / 2, frame)
    b = _along(bore.world_of(bi).shape, bi.diameter / 2, frame)
    both = sorted((max(p[0], q[0]), min(p[1], q[1])) for p in a for q in b)
    runs: list[tuple[float, float]] = []
    for lo, hi in both:
        if hi - lo <= 1e-6:
            continue
        if runs and lo <= runs[-1][1]:
            runs[-1] = (runs[-1][0], max(runs[-1][1], hi))
        else:
            runs.append((lo, hi))
    return runs, 0.0 if runs else max(0.0, min((lo - hi for lo, hi in both), default=0.0))


def _flats(shape, radius: float) -> list[tuple[float, np.ndarray, cq.Face]]:
    """The planar faces of `shape` parallel to the z axis and nearer to it than `radius`: [(distance, direction from
    the axis, the face)]. `shape` is already in the shaft's frame."""
    out = []
    for f in shape.Faces():
        if f.geomType() != "PLANE":
            continue
        n = np.array(f.normalAt().toTuple())
        if abs(float(n[2])) > 1e-8:
            continue
        away = float(np.array(f.Center().toTuple()) @ n)
        if 1e-9 < abs(away) < radius:
            out.append((abs(away), n * np.sign(away), f))
    return out


def flat_patch(shaft, si, bore, bi, radius: float) -> dict | None:
    """Where a flat of the bore lies on the shaft's flat, measured on the two solids after every cut:
    {from_axis, width_mm, length_mm, share, reach_mm, i_mm4, s_mm3}. None when the shaft has no flat; length 0 when no
    flat of the bore faces it within `FLAT_MATCH`.

    `length_mm`: how much of the shaft's length the patch covers; `share`: its area over width × length (1 for a plain
    rectangle). With x across the flat from its middle line, for the weaker of the two halves: `i_mm4` is ∫ x² dA,
    `s_mm3` is ∫ x dA and `reach_mm` the largest x."""
    to_shaft = location(inverse(shaft.transform @ si.matrix()))
    mine = _flats(shaft.world_of(si).shape.moved(to_shaft), radius)
    if not mine:
        return None
    theirs = _flats(bore.world_of(bi).shape.moved(to_shaft), radius + FLAT_MATCH + FLAT_EPS)
    best = None
    for ds, ws, fs in mine:
        width = 2.0 * float(np.sqrt(radius ** 2 - ds ** 2))
        row = {"from_axis": ds, "width_mm": width, "length_mm": 0.0, "share": 0.0, "reach_mm": 0.0, "i_mm4": 0.0, "s_mm3": 0.0}
        faces = []
        for db, wb, fb in theirs:
            if float(ws @ wb) > 0.9999 and flats_meet(db - ds):
                both = fb.translate(cq.Vector(*((ds - db) * ws))).intersect(fs)
                faces += [f for f in both.Faces() if f.Area() > 1e-6]
        if faces:
            across = np.cross([0.0, 0.0, 1.0], ws)
            spans: list[list[float]] = []
            for lo, hi in sorted((bb.zmin, bb.zmax) for bb in map(engine.exact_bbox, faces)):
                if spans and lo <= spans[-1][1] + 1e-6:
                    spans[-1][1] = max(spans[-1][1], hi)
                else:
                    spans.append([lo, hi])
            length = sum(hi - lo for lo, hi in spans)
            halves = [_half(faces, ws, side * across, ds) for side in (1.0, -1.0)]
            # the weaker half: whichever way the motor turns
            i, sm, reach = min(halves, key=lambda h: h[0] / h[2] if h[2] else 0.0)
            row |= {"length_mm": length, "share": sum(f.Area() for f in faces) / (length * width), "reach_mm": reach, "i_mm4": i, "s_mm3": sm}
        if best is None or row["length_mm"] > best["length_mm"]:
            best = row
    return best


def _half(faces: list, way: np.ndarray, across: np.ndarray, ds: float) -> tuple[float, float, float]:
    """(∫ x² dA, ∫ x dA, the largest x) over the part of the faces with x > 0; x runs along `across` from the middle line."""
    big = 1000.0
    plane = cq.Plane(origin=tuple(ds * way), xDir=tuple(across), normal=tuple(way))
    side = cq.Workplane(plane).center(big / 2, 0).box(big, 4 * big, 2.0).val()
    line = gp_Ax1(gp_Pnt(*(ds * way)), gp_Dir(0, 0, 1))
    i = sm = reach = 0.0
    for f in faces:
        for piece in f.intersect(side).Faces():
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(piece.wrapped, props)
            i += props.MomentOfInertia(line)
            sm += piece.Area() * float(np.array(piece.Center().toTuple()) @ across)
            reach = max(reach, *(float(np.array(p.toTuple()) @ across) for e in piece.Edges() for p in e.positions(np.linspace(0, 1, 9))))
    return i, sm, reach


def whole_length(patch: dict) -> float:
    """How long a flat of full width would be whose halves each did what the weaker half of this patch does:
    ∫ x dA over half of a whole flat is length × width² / 8. 0 when nothing touches on one side of the middle."""
    return 8.0 * patch["s_mm3"] / patch["width_mm"] ** 2


def on_flat(motor, values: dict, wheel) -> dict | None:
    """How much of the flat on a motor's shaft lies on a flat of the bore of `wheel`, measured on the solids after
    every cut (an opening made through the bore later can take its flat away): {length_mm, whole_mm}, the second what
    is left for the weaker way of turning (`whole_length`). None when the parts do not say where their shaft and bore
    are, or the motor's solid has no flat."""
    si, bi = motor.interfaces.get("shaft"), wheel.interfaces.get("bore")
    if si is None or bi is None or not si.diameter or not bi.diameter or not values.get("shaft_flat_length"):
        return None
    end = values["shaft_length"]
    start = end - values["shaft_flat_length"]
    inside = sum(max(0.0, min(hi, end) - max(lo, start)) for lo, hi in engaged(motor, si, wheel, bi)[0])
    patch = flat_patch(motor, si, wheel, bi, si.diameter / 2)
    return None if patch is None else {"length_mm": min(inside, patch["length_mm"]), "whole_mm": min(inside, whole_length(patch))}


def judge_flat(wheel: str, motor: str, on: dict | None, shaft_d: float) -> tuple[str, str]:
    """("ok" | "off" | "short" | "unknown", the sentence) for what `on_flat` measured."""
    if on is None:
        return "unknown", f"how much of {motor}'s flat is inside {wheel} is not measured"
    length, whole = on["length_mm"], on["whole_mm"]
    if length <= 1e-6:
        return "off", f"none of the flat on {motor}'s shaft is inside the bore of {wheel}"
    if length < MIN_FLAT_D * shaft_d - 1e-6:
        return "short", (f"only {length:.1f} mm of the flat on {motor}'s shaft is inside {wheel}; the rule of thumb here is "
                         f"one shaft diameter ({shaft_d:g} mm)")
    if whole <= 1e-6:
        return "unknown", (f"the flat on {motor}'s shaft touches {wheel} on one side of its middle only, so nothing is known to "
                           "carry the torque the other way round")
    if whole < MIN_FLAT_D * shaft_d - 1e-6:
        return "short", (f"openings leave the flat on {motor}'s shaft as little to press on in {wheel}, one way round, as "
                         f"{whole:.1f} mm of a whole flat; the rule of thumb here is one shaft diameter ({shaft_d:g} mm)")
    return "ok", f"{length:.1f} mm of the flat inside"
