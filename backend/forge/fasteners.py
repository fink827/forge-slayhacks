"""Purchased screws: standard dimensions, clearance holes and length selection.

Tables (all dimensions in mm):
- ISO 4762 hexagon socket head cap screws: head diameter dk (maximum, plain head), head height
  k = d, hexagon socket size s, and the range of nominal lengths the standard lists per size.
- ISO 888 preferred nominal lengths.
- ISO 273 clearance holes for bolts and screws: fine, medium and coarse series.
- ISO 4026 (DIN 913) hexagon socket set screws with flat point, and the short arm of the DIN 911
  L-key that turns them: read from suppliers' tables, named beside the numbers, not from the standards.
- ISO 965-1 fundamental deviation `es` of tolerance position g, by pitch: a 6g screw's largest
  major diameter is d − es, which is what the solid model uses for the threaded shank.

Threads are simplified to cylinders at their major diameter (the ISO 6410 drawing convention):
a screw in a tapped hole is modelled as a d − es cylinder in a hole of diameter d, so the two
never overlap. Thread engagement is checked as a length, not as modelled contact.
"""
from __future__ import annotations

import math

import cadquery as cq

from .threads import ISO_COARSE

# ISO 4762: size → (dk max, k max, s nominal, shortest length, longest length)
SOCKET_HEAD: dict[str, tuple[float, float, float, float, float]] = {
    "M2":   (3.8,  2.0,  1.5,  3,  20),
    "M2.5": (4.5,  2.5,  2.0,  4,  25),
    "M3":   (5.5,  3.0,  2.5,  5,  30),
    "M4":   (7.0,  4.0,  3.0,  6,  40),
    "M5":   (8.5,  5.0,  4.0,  8,  50),
    "M6":   (10.0, 6.0,  5.0,  10, 60),
    "M8":   (13.0, 8.0,  6.0,  12, 80),
    "M10":  (16.0, 10.0, 8.0,  16, 100),
    "M12":  (18.0, 12.0, 10.0, 20, 120),
}
# ISO 4762 / DIN 912: length of thread b from the tip, read 2026-12-08 on fasteners.eu/standards/ISO/4762 (M3 to
# M12 also in Aspen Fasteners' "DIN 912 Technical Specifications"). The standard threads some lengths a little over b
# up to the head as well; which ones was not read, so every screw longer than b counts as having L − b of plain shank.
THREAD_B: dict[str, float] = {"M2": 16, "M2.5": 17, "M3": 18, "M4": 20, "M5": 22, "M6": 24, "M8": 28, "M10": 32, "M12": 36}
# ISO 888 preferred lengths (the ones ISO 4762 uses up to 120 mm)
LENGTHS: tuple[float, ...] = (3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120)
# ISO 273: size → (fine, medium, coarse) clearance-hole diameter
CLEARANCE: dict[str, tuple[float, float, float]] = {
    "M2":   (2.2,  2.4,  2.6),
    "M2.5": (2.7,  2.9,  3.1),
    "M3":   (3.2,  3.4,  3.6),
    "M4":   (4.3,  4.5,  4.8),
    "M5":   (5.3,  5.5,  5.8),
    "M6":   (6.4,  6.6,  7.0),
    "M8":   (8.4,  9.0,  10.0),
    "M10":  (10.5, 11.0, 12.0),
    "M12":  (13.0, 13.5, 14.5),
}
# ISO 4026 / DIN 913 set screws, flat point: size → (dp max, s nominal, t min of short screws, shortest, longest).
# Read 2026-12-08 in Aspen Fasteners' "DIN 913 / ISO 4026 Technical Specifications"
# (aspenfasteners.com/content/pdf/Metric_DIN_913_spec.pdf); dp, s and t agree with fullerfasteners.com's
# ISO 4026 page. The lengths are those Aspen's weight table lists for the size, all of them ISO 888 lengths.
SET_SCREW: dict[str, tuple[float, float, float, float, float]] = {
    "M2":   (1.0, 0.9, 0.8, 3,  10),
    "M2.5": (1.5, 1.3, 1.2, 3,  10),
    "M3":   (2.0, 1.5, 1.2, 3,  20),
    "M4":   (2.5, 2.0, 1.5, 4,  20),
    "M5":   (3.5, 2.5, 2.0, 5,  25),
    "M6":   (4.0, 3.0, 2.0, 6,  35),
    "M8":   (5.5, 4.0, 3.0, 8,  40),
    "M10":  (7.0, 5.0, 4.0, 10, 40),
    "M12":  (8.5, 6.0, 4.8, 16, 40),
}
SET_SCREW_SOURCE = "ISO 4026 / DIN 913 (set screws, flat point), from Aspen Fasteners' data sheet, read 2026-12-08"
# DIN 911 hexagon L-keys: across flats → length of the short arm (L2 on fasteners.eu/standards/DIN/911, read 2026-12-08)
KEY_SHORT_ARM: dict[float, float] = {1.5: 14, 2.0: 16, 2.5: 18, 3.0: 20, 4.0: 25, 5.0: 28, 6.0: 32}
FIT_SERIES = ("fine", "medium", "coarse")
# ISO 965-1, tolerance position g: pitch → es in mm (upper deviation of the external thread)
ES_G: dict[float, float] = {0.4: 0.019, 0.45: 0.020, 0.5: 0.020, 0.7: 0.022, 0.8: 0.024, 1.0: 0.026,
                            1.25: 0.028, 1.5: 0.032, 1.75: 0.034}


def clearance_hole(size: str, series: str = "medium") -> float:
    return CLEARANCE[size.upper()][FIT_SERIES.index(series)]


def major_max(size: str) -> float:
    """Largest major diameter of a 6g external thread of this size (d − es)."""
    t = ISO_COARSE[size.upper()]
    return t["d"] - ES_G[t["P"]]


def standard_lengths(size: str) -> list[float]:
    _, _, _, lo, hi = SOCKET_HEAD[size.upper()]
    return [L for L in LENGTHS if lo <= L <= hi]


def select_screw(size: str, clamp_mm: float, hole_depth_mm: float | None = None,
                 min_engagement_d: float = 1.0, tip_gap_mm: float = 0.0) -> dict:
    """The ISO 4762 screw length for a joint: `clamp_mm` of material under the head, then a
    tapped hole.

    Blind hole (`hole_depth_mm` given): the longest standard length that still fits in the
    hole, leaving `tip_gap_mm` at the bottom, because more engaged thread is stronger.
    Through hole: the shortest standard length that reaches the minimum engagement.

    A screw longer than its thread (`THREAD_B`) has a plain shank under the head, which does not go
    into a tapped hole: only lengths whose shank ends inside the clamped material are considered.

    The minimum is `min_engagement_d` screw diameters — a common rule of thumb is 1 × d in
    steel and 1.5 to 2 × d in aluminium or plastic (working figures: no standard or handbook page
    was read for them, and callers label them as a rule of thumb). Systems asks 1 × d of a tapped
    hole in purchased hardware and 1.5 × d of a tap-drill hole in plastic (systems/joints.py), and
    says in its Fasteners row when a tapped hole whose material is not on record gets under 1.5 × d. The standard lengths are 2 to 5 mm apart,
    so a blind hole can leave no length that reaches it; the best one is then returned with
    `meets_minimum` False.

    Returns {size, d, pitch, length_mm, engagement_mm, engagement_d, meets_minimum, clamp_mm,
    hole_depth_mm, designation}. Raises ValueError when no standard length reaches the thread
    at all."""
    size = size.upper()
    d = ISO_COARSE[size]["d"]
    need = min_engagement_d * d
    cands = [(L, L - clamp_mm) for L in standard_lengths(size)
             if L - clamp_mm > 1e-9 and L - THREAD_B[size] <= clamp_mm + 1e-9]
    if hole_depth_mm is not None:
        cands = [(L, e) for L, e in cands if e <= hole_depth_mm - tip_gap_mm + 1e-9]
        pick = cands[-1] if cands else None
    else:
        pick = next(((L, e) for L, e in cands if e >= need - 1e-9), None)
    if pick is None:
        raise ValueError(f"No standard {size} screw length fits {clamp_mm:g} mm of material under the head"
                         + (f" and a {hole_depth_mm:g} mm deep tapped hole." if hole_depth_mm is not None else "."))
    L, e = pick
    return {"size": size, "d": d, "pitch": ISO_COARSE[size]["P"], "length_mm": float(L), "engagement_mm": float(e),
            "engagement_d": e / d, "meets_minimum": e >= need - 1e-9, "clamp_mm": float(clamp_mm),
            "hole_depth_mm": hole_depth_mm, "designation": f"ISO 4762 {size}×{L:g}"}


def socket_head_screw(size: str, length: float) -> cq.Shape:
    """Solid of an ISO 4762 screw: head on z ∈ [0, k] with its hexagon socket, shank along −z
    to z = −length. The shank is a plain cylinder at the 6g maximum major diameter; the socket
    depth (d/2) is nominal, for looks only."""
    size = size.upper()
    dk, k, s, _, _ = SOCKET_HEAD[size]
    d = ISO_COARSE[size]["d"]
    head = cq.Workplane("XY").circle(dk / 2).extrude(k)
    head = head.cut(cq.Workplane("XY").workplane(offset=k - d / 2).polygon(6, s * 2 / math.sqrt(3)).extrude(d / 2 + 1))
    shank = cq.Workplane("XY").circle(major_max(size) / 2).extrude(-length)
    return head.union(shank).val().clean()


def set_screw_length(size: str, room_mm: float) -> float | None:
    """The longest ISO 4026 length that does not stand out of a hole `room_mm` deep; None when even
    the shortest does."""
    _, _, _, lo, hi = SET_SCREW[size.upper()]
    return max((float(L) for L in LENGTHS if lo <= L <= hi and L <= room_mm + 1e-6), default=None)


def set_screw(size: str, length: float) -> cq.Shape:
    """Solid of an ISO 4026 screw: its flat point on z = 0 (Ø dp, 45° chamfer), its socket at
    z = length. The thread is a plain cylinder at the 6g maximum major diameter, as in
    socket_head_screw; the chamfer at the socket end is left out."""
    dp, s, t, _, _ = SET_SCREW[size.upper()]
    r = major_max(size) / 2
    body = (cq.Workplane("XZ").polyline([(0, 0), (dp / 2, 0), (r, r - dp / 2), (r, length), (0, length)]).close()
            .revolve(360, (0, 0, 0), (0, 1, 0)))
    return body.cut(cq.Workplane("XY").workplane(offset=length - t).polygon(6, s * 2 / math.sqrt(3)).extrude(t + 1)).val().clean()
