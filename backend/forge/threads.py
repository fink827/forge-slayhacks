"""ISO metric (coarse and fine) and Unified inch screw threads as exact B-rep solids.

A single-start thread is invariant under a screw motion, so the threaded body is the twisted
extrusion of its transverse cross-section: the section at z = 0 turns 360° per pitch. CadQuery's
`extrudeLinearWithRotation` builds exactly that (a pipe shell guided by an auxiliary helix), which
avoids the fragile boolean union of a swept tooth with a core cylinder.

Profile: ISO 68-1 basic profile (60° flanks, crest flat P/8, root flat P/4, depth 5H/8 with
H = √3/2·P). External threads are offset radially inward by the print clearance and internal
threads (tapped holes, nuts) outward, so a printed pair never interferes. Real bolts have a
rounded root (d3 = d − 1.2269·P); the flat basic root used here is the conservative choice for
a printed part's tooth strength and is labelled as such.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

import cadquery as cq

# ISO 261 coarse pitch; ISO 4017/4032 hex across flats, bolt head height k, nut height m
ISO_COARSE: dict[str, dict[str, float]] = {
    "M2":   {"d": 2.0,  "P": 0.4,  "s": 4.0,  "k": 1.4,  "m": 1.6},
    "M2.5": {"d": 2.5,  "P": 0.45, "s": 5.0,  "k": 1.7,  "m": 2.0},
    "M3":   {"d": 3.0,  "P": 0.5,  "s": 5.5,  "k": 2.0,  "m": 2.4},
    "M4":   {"d": 4.0,  "P": 0.7,  "s": 7.0,  "k": 2.8,  "m": 3.2},
    "M5":   {"d": 5.0,  "P": 0.8,  "s": 8.0,  "k": 3.5,  "m": 4.7},
    "M6":   {"d": 6.0,  "P": 1.0,  "s": 10.0, "k": 4.0,  "m": 5.2},
    "M8":   {"d": 8.0,  "P": 1.25, "s": 13.0, "k": 5.3,  "m": 6.8},
    "M10":  {"d": 10.0, "P": 1.5,  "s": 16.0, "k": 6.4,  "m": 8.4},
    "M12":  {"d": 12.0, "P": 1.75, "s": 18.0, "k": 7.5,  "m": 10.8},
    "M16":  {"d": 16.0, "P": 2.0,  "s": 24.0, "k": 10.0, "m": 14.8},
    "M20":  {"d": 20.0, "P": 2.5,  "s": 30.0, "k": 12.5, "m": 18.0},
    "M24":  {"d": 24.0, "P": 3.0,  "s": 36.0, "k": 15.0, "m": 21.5},
}
# ISO 261 fine-pitch series: the first-choice fine pitch for each diameter, plus the second
# choices M10×1 and M12×1.25 that are common on adjusters and vehicle fasteners. Head and nut
# sizes are those of the same diameter's coarse bolt (ISO 8765 bolts with a shank, ISO 8676 threaded to the head, ISO 8673 nuts).
ISO_FINE: dict[str, float] = {"M8x1": 1.0, "M10x1.25": 1.25, "M10x1": 1.0, "M12x1.5": 1.5, "M12x1.25": 1.25,
                              "M16x1.5": 1.5, "M20x1.5": 1.5, "M24x2": 2.0}

# Unified inch threads, ASME B1.1: nominal diameter (in), threads per inch, then the hex across
# flats and head height of a hex cap screw (ASME B18.2.1) and the thickness of a hex nut
# (ASME B18.2.2), all in inches. The basic profile is the same 60° form as ISO 68-1
# (H = √3/2·P, crest flat P/8, root flat P/4), so the same thread geometry applies.
UNIFIED: dict[str, tuple[float, int, float, float, float]] = {
    "1/4-20 UNC":  (1 / 4,  20, 7 / 16, 5 / 32,  7 / 32),
    "5/16-18 UNC": (5 / 16, 18, 1 / 2,  13 / 64, 17 / 64),
    "3/8-16 UNC":  (3 / 8,  16, 9 / 16, 15 / 64, 21 / 64),
    "1/2-13 UNC":  (1 / 2,  13, 3 / 4,  5 / 16,  7 / 16),
    "1/4-28 UNF":  (1 / 4,  28, 7 / 16, 5 / 32,  7 / 32),
    "5/16-24 UNF": (5 / 16, 24, 1 / 2,  13 / 64, 17 / 64),
    "3/8-24 UNF":  (3 / 8,  24, 9 / 16, 15 / 64, 21 / 64),
    "1/2-20 UNF":  (1 / 2,  20, 3 / 4,  5 / 16,  7 / 16),
}
INCH = 25.4


def _enum_id(label: str) -> str:
    """'M8x1' → 'm8x1', '1/4-20 UNC' → '1/4_20_unc' (what Param.coerce turns typed text into)."""
    return label.lower().replace(" ", "_").replace("-", "_")


def _table() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for label, t in ISO_COARSE.items():
        out[_enum_id(label)] = {**t, "label": f"{label}×{t['P']:g}", "series": "ISO coarse", "inch": False,
                                "standard": "ISO 261 / ISO 4017 / ISO 4032", "standard_shank": "ISO 261 / ISO 4014 / ISO 4032"}
    for label, pitch in ISO_FINE.items():
        base = ISO_COARSE[label.split("x")[0]]
        out[_enum_id(label)] = {**base, "P": pitch, "label": label.replace("x", "×"), "series": "ISO fine", "inch": False,
                                "standard": "ISO 261 / ISO 8676 / ISO 8673", "standard_shank": "ISO 261 / ISO 8765 / ISO 8673"}
    for label, (d, tpi, s, k, m) in UNIFIED.items():
        out[_enum_id(label)] = {"d": d * INCH, "P": INCH / tpi, "s": s * INCH, "k": k * INCH, "m": m * INCH, "tpi": tpi,
                                "label": label, "series": label.split()[-1], "inch": True,
                                "standard": "ASME B1.1 / ASME B18.2.1 / ASME B18.2.2"}
    return out


THREADS: dict[str, dict] = _table()
SIZES = tuple(THREADS)  # enum options: "m8", "m8x1", "1/4_20_unc", …
COARSE_SIZES = tuple(k.lower() for k in ISO_COARSE)


def iso(size: str) -> dict:
    """Thread and hex dimensions (mm) for a size id or label: d, P, s (across flats), k (bolt
    head height), m (nut height), label, series, standard."""
    key = _enum_id(size)
    if key not in THREADS:
        raise KeyError(f"Unknown thread size '{size}'")
    return THREADS[key]


def find_size(text: str) -> tuple[str, re.Match] | None:
    """The fine-pitch or inch thread named in lower-case text ('m8x1', 'm10 x 1.25', '1/4-20',
    '3/8-24 unf'), with its match — or None. Coarse metric sizes ('m8') are not matched here."""
    for m in re.finditer(r"\bm(\d+)\s*x\s*(\d+(?:\.\d+)?)(?![\d.])", text):
        key = f"m{m.group(1)}x{float(m.group(2)):g}"
        if key in THREADS:
            return key, m
    m = re.search(r"(?<![\d/])(1/4|5/16|3/8|1/2)\s*(?:\"|in(?:ch)?\b)?\s*-\s*(\d{2})\b(?:\s*(unc|unf))?", text)
    if m:
        for series in ((m.group(3),) if m.group(3) else ("unc", "unf")):
            key = f"{m.group(1)}_{m.group(2)}_{series}"
            if key in THREADS:
                return key, m
    return None


# Real helical threads are capped at 52 turns per part. Two limits, both measured on an Apple M1
# with scripts/sweep_templates.py and timing runs (brief B1, 2026-11-10):
# - OpenCascade's helical sweep (extrudeLinearWithRotation) fails somewhere between 64 and 80
#   turns on OCP 7.9, whatever the size (M2, M6, M16, M24, 1/4-28 tried; M24 fails at 70);
# - meshing a helical face grows steeply with its turns: a whole build takes up to 22.5 s at 52
#   turns, up to 37 s at 55 and 47 to 62 s at 60, against the app's 45 s CAD timeout. 52 leaves
#   room for a slower machine and still takes a 1/2-13 rod 100 mm long (51.2 turns).
#   (Measured with each helical face meshed whole; since 2026-11-30 long threads are meshed in
#   strips, `mesh_splits`, which makes them several times faster, so the sweep failure is now the
#   limit that matters. The cap stays: it was never re-measured past 52 turns with strips.)
MAX_TURNS = 52


def mesh_splits(turns: float) -> int:
    """Into how many strips each face of a part whose longest real thread has `turns` turns is cut
    before meshing (`Component.mesh_splits`; 0 = mesh it whole). OpenCascade's mesher slows
    steeply on one long helical face: an M8 × 50 bolt (40 turns) took 22.5–23.5 s to mesh into 711,000
    triangles; cut into 20 strips it meshed in 0.7 s plus 1.3 s for the cut, into 241,000
    triangles, with the same mesh volume error (−0.49 % against −0.58 %). Measured 2026-11-30 on
    M8 × 30 to × 60, M10 × 30, 1/4-20 × 1", an M3 rod at 52 turns. Threads
    under 12 turns (nuts, most standoffs) mesh in 0.1–0.3 s whole, so they stay whole."""
    return 0 if turns < 12 else math.ceil(turns / 2)


def max_thread_mm(P: float, turns: float = MAX_TURNS) -> float:
    """The longest real thread of pitch P within `turns`, rounded down to 0.1 mm."""
    return math.floor(turns * P * 10 + 1e-9) / 10


def turns_error(length: float, P: float, turns: float | None = None) -> str | None:
    """The reason `length` mm of real helical thread (or `turns` in all) can't be built, or None."""
    n = length / P if turns is None else turns
    if n <= MAX_TURNS + 1e-9:
        return None
    return (f"that is {n:.0f} turns of real helical thread, and FORGE builds at most {MAX_TURNS} per part "
            f"({max_thread_mm(P):g} mm at this {P:.4g} mm pitch): longer helices take the CAD kernel too long "
            "to mesh, and past about 64 turns it can't sweep them at all")


def stress_area_k(inch: bool) -> float:
    """k in the tensile stress area A_s = π/4·(d − k·P)², the circle on the mean of the pitch diameter
    d − 3H/4 and a root diameter: ISO 898-1 takes d₃ = d − 17H/12 (k = 0.9382), the Unified inch
    series d − 3H/2 (k = 0.9743; 1/4-20: 0.0318 in²)."""
    return 0.9743 if inch else 0.9382


def thread_dims(d: float, P: float, inch: bool = False) -> dict[str, float]:
    H = math.sqrt(3) / 2 * P
    return {"H": H, "depth": 5 * H / 8, "d1": d - 2 * 5 * H / 8,      # basic minor diameter
            "d2": d - 2 * 3 * H / 8,                                     # pitch diameter
            "As": math.pi / 4 * (d - stress_area_k(inch) * P) ** 2}                   # tensile stress area


def section_wire(d: float, P: float, offset: float = 0.0, seg: int = 8) -> cq.Wire:
    """Transverse section (z = 0) of a right-hand ISO basic-profile thread.

    The axial profile r(u) has its crest centred on u = 0; a point at polar angle θ sees the
    profile at u = −P·θ/2π. `offset` shifts every radius (−c: printed bolt, +c: tap cutter)."""
    R = d / 2 + offset
    r = R - 5 * math.sqrt(3) / 2 * P / 8
    knots = [(-P / 2, r), (-6 * P / 16, r), (-P / 16, R), (P / 16, R), (6 * P / 16, r), (P / 2, r)]

    def pt(u: float, rad: float) -> cq.Vector:
        th = -2 * math.pi * u / P
        return cq.Vector(rad * math.cos(th), rad * math.sin(th), 0)

    edges = []
    for (u0, r0), (u1, r1) in zip(knots[:-1], knots[1:]):
        if abs(r0 - r1) < 1e-12:  # crest / root flats are true arcs
            edges.append(cq.Edge.makeThreePointArc(pt(u0, r0), pt((u0 + u1) / 2, r0), pt(u1, r1)))
        else:  # flanks: Archimedean spiral segments, interpolated
            edges.append(cq.Edge.makeSpline([pt(u0 + (u1 - u0) * i / seg, r0 + (r1 - r0) * i / seg)
                                             for i in range(seg + 1)]))
    return cq.Wire.assembleEdges(edges)


def threaded_cylinder(d: float, P: float, length: float, z0: float = 0.0, offset: float = 0.0,
                      center: tuple[float, float] = (0.0, 0.0)) -> cq.Solid:
    """Threaded body (core included) from z0 to z0 + length, right-hand."""
    w = section_wire(d, P, offset)
    s = cq.Solid.extrudeLinearWithRotation(w, [], cq.Vector(0, 0, 0), cq.Vector(0, 0, length),
                                           360.0 * length / P)
    # OCC returns some twisted extrusions inside out (negative volume; every size at 8.17 turns,
    # which is the M12 nut's tap tool): a boolean with an inside-out tool keeps its complement.
    if s.Volume() < 0:  # BRepLib.OrientClosedSolid doesn't flip these; reversing the solid does
        s = cq.Solid(s.Solids()[0].wrapped.Reversed())
    return s.translate(cq.Vector(center[0], center[1], z0))


def countersink_cones(d: float, P: float, clearance: float, z_top: float | None,
                      z_bottom: float | None, center: tuple[float, float] = (0.0, 0.0)) -> list[cq.Solid]:
    """90° countersinks reaching Ø(d + 2c + P) at the face — past the major diameter, so the
    thread doesn't run out into a feather edge where it breaks through the surface."""
    R = d / 2 + clearance
    k = R + P  # cone radius at the far end (inside the part)
    face_r = R + P / 2
    out = []
    if z_top is not None:  # apex below the face, opening upward
        out.append(cq.Solid.makeCone(0, k + face_r, k + face_r, cq.Vector(center[0], center[1], z_top - face_r),
                                     cq.Vector(0, 0, 1)))
    if z_bottom is not None:
        out.append(cq.Solid.makeCone(0, k + face_r, k + face_r, cq.Vector(center[0], center[1], z_bottom + face_r),
                                     cq.Vector(0, 0, -1)))
    return out


@lru_cache(maxsize=32)
def _tap_at_origin(d: float, P: float, length: float, clearance: float, countersink: bool,
                   through: bool) -> cq.Shape:
    tool: cq.Shape = threaded_cylinder(d, P, length + P, -length, clearance)
    if countersink:
        cones = countersink_cones(d, P, clearance, 0.0, -length + P if through else None)
        tool = tool.fuse(*cones).clean()  # one fuse, then one cheap cut per hole
    return tool


def tap_cutter(d: float, P: float, z_bottom: float, z_top: float, clearance: float,
               center: tuple[float, float] = (0.0, 0.0), countersink: bool = True,
               through: bool = False) -> cq.Shape:
    """Tool that cuts an internal thread from z_bottom to z_top, with entry countersinks (both
    ends for a through hole, whose `z_bottom` is then one pitch below the part). Identical
    holes reuse one cached tool (helix-cone fusion is the slow step)."""
    tool = _tap_at_origin(d, P, round(z_top - z_bottom, 9), clearance, countersink, through)
    return tool.translate(cq.Vector(center[0], center[1], z_top))


def _envelope(R: float, r: float, z0: float, zt: float, chamfer_start: bool, chamfer_end: bool,
              pad: float) -> cq.Solid:
    """Solid of revolution of radius R + pad with 45° chamfers (down to radius r) at either end."""
    run = R + pad - r
    pts = ([(0, z0), (r, z0), (R + pad, z0 + run)] if chamfer_start else [(0, z0 - pad), (R + pad, z0 - pad)])
    pts += ([(R + pad, zt - run), (r, zt), (0, zt)] if chamfer_end else [(R + pad, zt + pad), (0, zt + pad)])
    return cq.Workplane("XZ").polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()


def chamfered_rod(d: float, P: float, length: float, z0: float, clearance: float,
                  chamfer_start: bool = False, chamfer_end: bool = True) -> cq.Shape:
    """External thread from z0 to z0 + length with optional 45° lead-in chamfers (down to the
    thread root) at either end."""
    rod = threaded_cylinder(d, P, length, z0, -clearance)
    if not (chamfer_start or chamfer_end):
        return rod
    R = d / 2 - clearance
    r = R - 5 * math.sqrt(3) / 2 * P / 8
    return rod.intersect(_envelope(R, r, z0, z0 + length, chamfer_start, chamfer_end, 1.0)).clean()


def simplified_rod(d: float, P: float, length: float, z0: float, clearance: float,
                   chamfer_start: bool = False, chamfer_end: bool = True) -> cq.Solid:
    """Drawing stand-in for an external thread (ISO 6410 simplified representation): the
    major-diameter envelope with the same chamfers. Hidden-line removal on true helices takes
    minutes; drawings never show them anyway."""
    R = d / 2 - clearance
    r = R - 5 * math.sqrt(3) / 2 * P / 8
    return _envelope(R, r, z0, z0 + length, chamfer_start, chamfer_end, 0.0)


SIMPLIFIED_NOTE = "Threads drawn simplified to their major diameter (ISO 6410 convention)."
