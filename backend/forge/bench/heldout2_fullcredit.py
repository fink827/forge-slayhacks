"""Full-credit grading of held-out set 2's saved run (docs/evidence/systems/architect_runs/heldout2/).

The case-specific "Full-credit checks" of docs/evidence/systems/architect_runs/heldout2/ARCHITECT_HELDOUT_2.md, measured on the
saved final spec of each run. No model is called: the saved spec is built again with `assemble()` (deterministic CAD, the
same code as the run, [revision omitted]) and the checks are measured on the placed solids, the interfaces and the joint rows.

The file's tolerances: numbers within ±0.5 mm unless a case says otherwise, orientation within ±1°, a seating contact or a
flush face within 0.05 mm. A check that cannot be established from the result is "not graded", and a design with one is
not given full credit ("unverified"). A design that failed the machine score gets no full credit.

    python -m forge.bench.heldout2_fullcredit         (from backend/; writes heldout2/full_credit.json)
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable

import cadquery as cq
import numpy as np

from .. import engine
from ..systems.build import assemble
from ..systems.frames import inverse, location
from .architect_eval import RUNS

DIR = RUNS / "heldout2"
MM, ANG, TOUCH = 0.5, 1.0, 0.05
COS = math.cos(math.radians(ANG))


# ------------------------------------------------------------------ measurements on the built system
class G:
    def __init__(self, spec: dict):
        self.spec = spec
        self.b = assemble(spec)
        self.parts = self.b.parts

    def spec_part(self, pid: str) -> dict:
        return next(p for p in self.spec["parts"] if p["id"] == pid)

    def made(self) -> list[str]:
        return [p for p in self.parts if not p.startswith("screw_")]

    def shape(self, pid: str) -> cq.Shape:
        w = [c.shape for c in self.parts[pid].world]
        return w[0] if len(w) == 1 else cq.Compound.makeCompound(w)

    def frame(self, ref: str) -> np.ndarray:
        pid, name = ref.split(".", 1)
        p = self.parts[pid]
        return p.transform @ p.interfaces[name].matrix()

    def local(self, pid: str, frame: np.ndarray | None = None) -> cq.BoundBox:
        """Exact box of a part in a frame (default: the part's own frame)."""
        f = self.parts[pid].transform if frame is None else frame
        return engine.exact_bbox(self.shape(pid).moved(location(inverse(f))))

    def bolts(self) -> list[dict]:
        return [r for r in self.b.joints if r["kind"] == "bolt" and r.get("screw_id") and not r.get("press_on")]

    def passes(self) -> list[dict]:
        return [r for r in self.b.joints if r["kind"] == "pass"]


def axis(m: np.ndarray, k: int = 2) -> np.ndarray:
    return np.asarray(m)[:3, k]


def origin(m: np.ndarray) -> np.ndarray:
    return np.asarray(m)[:3, 3]


def parallel(a, b) -> bool:
    return abs(float(np.dot(a, b))) >= COS


def same_dir(a, b) -> bool:
    return float(np.dot(a, b)) >= COS


def angle_deg(a, b) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b))))))


def contact(g: G, a: str, b: str) -> float:
    """mm² of a flat face of `a` lying on a flat face of `b` (normals opposed within 1°, at most 0.05 mm apart)."""
    best = 0.0
    fb_all = [(f, np.array(f.normalAt().toTuple()), np.array(f.Center().toTuple())) for f in g.shape(b).Faces() if f.geomType() == "PLANE"]
    for fa in g.shape(a).Faces():
        if fa.geomType() != "PLANE":
            continue
        na, ca = np.array(fa.normalAt().toTuple()), np.array(fa.Center().toTuple())
        for fb, nb, cb in fb_all:
            if float(np.dot(na, nb)) > -COS:
                continue
            gap = float(np.dot(cb - ca, na))
            if abs(gap) > TOUCH:
                continue
            common = fa.translate(cq.Vector(*(gap * na))).intersect(fb)
            best = max(best, float(sum(f.Area() for f in common.Faces())))
    return best


def solid_in_rod(g: G, pid: str, p0, d, r: float, length: float) -> float:
    """Volume of part `pid` inside a rod of radius r from p0 along d."""
    rod = cq.Solid.makeCylinder(r, length, cq.Vector(*map(float, p0)), cq.Vector(*map(float, d)))
    common = g.shape(pid).intersect(rod)
    return float(common.Volume()) if common.Solids() else 0.0


def bolt_rows(g: G, size: str, through: str | None, into: str | None, at_part: str | None = None) -> list[dict]:
    """Rows of that size that hold (`ok`), with `through` under the head and the thread in `into` (made) or in the
    tapped hardware `at_part`."""
    out = []
    for r in g.bolts():
        if r["size"] != size or not r.get("ok", True):
            continue
        if through and through not in [s["part"] for s in r["stack"]]:
            continue
        if into is not None and r.get("into") != into:
            continue
        if at_part is not None and (r.get("into") or r["at"].split(".", 1)[0] != at_part):
            continue
        out.append(r)
    return out


def distinct(rows: list[dict]) -> int:
    pts: list[np.ndarray] = []
    for r in rows:
        o = origin(r["frame"])
        if all(np.linalg.norm(o - q) > MM for q in pts):
            pts.append(o)
    return len(pts)


def chk(out: list, name: str, ok: bool | None, measured: Any) -> None:
    out.append({"check": name, "status": "not graded" if ok is None else ("pass" if ok else "fail"), "measured": measured})


def r2(v):
    return [round(float(x), 3) for x in v] if hasattr(v, "__len__") else round(float(v), 3)


def by_template(spec: dict, tpl: str) -> list[str]:
    return [p["id"] for p in spec["parts"] if p.get("template") == tpl or p.get("hardware") == tpl]


def boxes(g: G) -> list[str]:
    return [p["id"] for p in g.spec["parts"] if p.get("template") == "mounting_plate"
            or (p.get("template") == "custom" and p["params"].get("base_shape") == "box")]


def thickness(g: G, pid: str) -> float:
    bb = g.local(pid)
    return bb.zlen


# ------------------------------------------------------------------ the cases, in the file's words
def lap_splice(g: G) -> list:
    out: list = []
    strips = sorted(boxes(g), key=lambda p: thickness(g, p))
    if len(strips) != 2:
        chk(out, "two strips", None, strips)
        return out
    thin, thick = strips
    T = g.parts[thick].transform
    xb = axis(g.parts[thin].transform, 0)
    la, lb = g.local(thick), g.local(thin)
    long_a = axis(T, 0) if la.xlen >= la.ylen else axis(T, 1)
    long_b = xb if lb.xlen >= lb.ylen else axis(g.parts[thin].transform, 1)
    chk(out, "strip long axes parallel", parallel(long_a, long_b), f"{angle_deg(long_a, long_b) if same_dir(long_a, long_b) else 180 - angle_deg(long_a, long_b):.2f}°")
    # both strips in the thick strip's frame, its long axis as x
    F = T.copy()
    if la.xlen < la.ylen:
        F[:3, :3] = np.column_stack([axis(T, 1), -axis(T, 0), axis(T, 2)])
    A, B = g.local(thick, F), g.local(thin, F)
    chk(out, "widths align", abs(A.ymin - B.ymin) <= MM and abs(A.ymax - B.ymax) <= MM,
        {"thick_y": r2([A.ymin, A.ymax]), "thin_y": r2([B.ymin, B.ymax])})
    ox, oy = min(A.xmax, B.xmax) - max(A.xmin, B.xmin), min(A.ymax, B.ymax) - max(A.ymin, B.ymin)
    chk(out, "projected overlap 24 × 34 mm", abs(ox - 24) <= MM and abs(oy - 34) <= MM, {"overlap_mm": r2([ox, oy])})
    area = contact(g, thin, thick)
    chk(out, "confronting faces touch", area > 0.5, {"contact_mm2": r2(area)})
    rows = bolt_rows(g, "M3", thin, thick)
    lo, hi = max(A.xmin, B.xmin), min(A.xmax, B.xmax)
    inside = [r for r in rows if lo - 1e-6 <= float((inverse(F) @ np.append(origin(r["frame"]), 1))[0]) <= hi + 1e-6]
    chk(out, "two distinct M3 bolt rows through the thin strip into the thick strip, within the overlap",
        distinct(inside) >= 2, {"rows": len(rows), "distinct_in_overlap": distinct(inside)})
    return out


def _upright_faces(g: G, b: str, toward: np.ndarray) -> tuple[np.ndarray, str]:
    """The upright face of bracket b whose normal points toward a point."""
    for name in ("upright_inner", "upright_outer"):
        f = g.frame(f"{b}.{name}")
        if float(np.dot(axis(f), toward - origin(f))) > 0:
            return f, name
    return None, None


def _feet_on(g: G, brackets: list[str], base: str, out: list) -> None:
    top = g.frame(f"{base}.top")
    ok, meas = True, {}
    for b in brackets:
        f = g.frame(f"{b}.base_bottom")
        d = float(np.dot(origin(f) - origin(top), axis(top)))
        on = abs(d) <= TOUCH and same_dir(axis(f), -axis(top)) and contact(g, b, base) > 0.5
        ok &= on
        meas[b] = {"height_above_base_top_mm": r2(d), "contact_mm2": r2(contact(g, b, base))}
    chk(out, "both feet touch the same base face", ok, meas)


def opposed_fences(g: G) -> list:
    out: list = []
    base, (b1, b2) = by_template(g.spec, "mounting_plate")[0], by_template(g.spec, "bracket")
    _feet_on(g, [b1, b2], base, out)
    c1, c2 = (origin(g.frame(f"{b}.upright_inner")) for b in (b1, b2))
    f1, n1 = _upright_faces(g, b1, c2)
    f2, n2 = _upright_faces(g, b2, c1)
    if f1 is None or f2 is None:
        chk(out, "uprights face inward across a 44 mm gap", False, "no upright face of one bracket looks toward the other")
    else:
        gap = float(np.dot(origin(f2) - origin(f1), axis(f1)))
        chk(out, "uprights face inward across a 44 mm gap", same_dir(axis(f1), -axis(f2)) and abs(gap - 44) <= MM,
            {"faces": [n1, n2], "gap_mm": r2(gap)})
        wdir = axis(f1, 0)
        w = [g.spec_part(b)["params"]["width"] for b in (b1, b2)]
        s1, s2 = float(np.dot(origin(f1), wdir)), float(np.dot(origin(f2), wdir))
        ov = min(s1 + w[0] / 2, s2 + w[1] / 2) - max(s1 - w[0] / 2, s2 - w[1] / 2)
        chk(out, "uprights overlap across their full widths", ov >= min(w) - MM, {"overlap_mm": r2(ov), "widths": w})
    for b in (b1, b2):
        rows = bolt_rows(g, "M3", b, base)
        chk(out, f"{b}: two distinct M3 bolt rows into the base", distinct(rows) >= 2, {"distinct": distinct(rows)})
    return out


def bench_feet(g: G) -> list:
    out: list = []
    plate = by_template(g.spec, "mounting_plate")[0]
    feet = [p["id"] for p in g.spec["parts"] if p.get("template") == "custom" and p["params"].get("base_shape") == "cylinder"]
    P = g.parts[plate].transform
    bottom = g.frame(f"{plate}.bottom")
    pos, meas, ok_c, ok_n = [], {}, True, True
    for f in feet:
        T = g.parts[f].transform
        a = contact(g, f, plate)
        under = float(np.dot(origin(T) - origin(bottom), axis(bottom)))
        ok_c &= a > 0.5 and under > 0
        ok_n &= parallel(axis(T), axis(P))
        c = (inverse(P) @ np.append(origin(T), 1))[:2]
        pos.append(c)
        meas[f] = {"contact_mm2": r2(a), "centre_in_plate_mm": r2(c), "axis_to_plate_normal_deg": r2(angle_deg(axis(T), axis(P)) if same_dir(axis(T), axis(P)) else 180 - angle_deg(axis(T), axis(P)))}
    chk(out, "four feet contact the underside", len(feet) == 4 and ok_c, meas)
    chk(out, "feet axes normal to the plate", len(feet) == 4 and ok_n, None)
    want = [{(sx * a, sy * b) for sx in (-1, 1) for sy in (-1, 1)} for a, b in ((48, 27), (27, 48))]
    hit = any(all(any(abs(p[0] - x) <= MM and abs(p[1] - y) <= MM for p in pos) for x, y in w) for w in want) and len(pos) == 4
    chk(out, "on the centred 96 × 54 mm pattern aligned with the plate edges", hit, None)
    own = True
    for f in feet:
        rows = [r for r in bolt_rows(g, "M3", plate, f) if same_dir(axis(r["frame"]), axis(g.frame(f"{plate}.top")))]
        own &= distinct(rows) == 1 and len(rows) == 1
    chk(out, "each foot has its own M3 bolt from the upper face through the plate into the foot", own, None)
    return out


def inspection_bridge(g: G) -> list:
    out: list = []
    cross = [p for p in boxes(g) if g.spec_part(p)["params"].get("length", 0) == 142 or g.spec_part(p).get("template") == "mounting_plate"][0]
    blocks = [p for p in boxes(g) if p != cross]
    C = g.parts[cross].transform
    cb = g.local(cross)
    bottom_z = cb.zmin
    meas, ok_t, ok_h, ok_s = {}, True, True, True
    ends = []
    for b in blocks:
        bb = g.local(b, C)
        a = contact(g, b, cross)
        ok_t &= a > 0.5 and abs(bb.zmax - bottom_z) <= TOUCH
        ok_h &= abs((bottom_z - bb.zmin) - 34) <= MM
        ok_s &= abs(bb.ymin - cb.ymin) <= MM and abs(bb.ymax - cb.ymax) <= MM
        ends.append((bb.xmin, bb.xmax))
        meas[b] = {"contact_mm2": r2(a), "x": r2([bb.xmin, bb.xmax]), "y": r2([bb.ymin, bb.ymax]), "z": r2([bb.zmin, bb.zmax])}
    meas["crosspiece"] = {"x": r2([cb.xmin, cb.xmax]), "y": r2([cb.ymin, cb.ymax]), "z": r2([cb.zmin, cb.zmax])}
    chk(out, "both blocks touch the crosspiece underside", len(blocks) == 2 and ok_t, meas)
    chk(out, "blocks extend 34 mm below it", ok_h, None)
    chk(out, "blocks align with its sides", ok_s, None)
    flush = len(ends) == 2 and sorted([abs(min(e[0] for e in ends) - cb.xmin), abs(max(e[1] for e in ends) - cb.xmax)])[1] <= TOUCH \
        and min(e[0] for e in ends) < 0 < max(e[1] for e in ends)
    chk(out, "blocks flush at the respective ends", flush, {"ends": r2([v for e in ends for v in e])})
    if len(ends) == 2:
        lo, hi = sorted(ends)[0][1], sorted(ends)[1][0]
        inside = [p for p in g.parts if p not in blocks and p != cross
                  and (lambda bb: bb.xmax > lo + 1e-3 and bb.xmin < hi - 1e-3 and bb.zmax > bottom_z - 34 + 1e-3 and bb.zmin < bottom_z - 1e-3)(g.local(p, C))]
        chk(out, "nothing occupies the passage", not inside, {"in_passage": inside})
    for b in blocks:
        rows = bolt_rows(g, "M4", cross, b)
        chk(out, f"{b}: two distinct M4 bolts through the crosspiece", distinct(rows) >= 2, {"distinct": distinct(rows)})
    return out


def guide_insert(g: G) -> list:
    out: list = []
    shoe = by_template(g.spec, "mounting_plate")[0]
    ins = [p["id"] for p in g.spec["parts"] if p.get("template") == "custom" and abs(p["params"].get("diameter", 0) - 32) <= MM
           and abs(p["params"].get("height", 0) - 16) <= MM]
    if len(ins) != 1:
        chk(out, "one insert", None, ins)
        return out
    ins = ins[0]
    T, S = g.parts[ins].transform, g.parts[shoe].transform
    c, d = origin(T), axis(T)
    through = solid_in_rod(g, ins, c - 50 * d, d, 13.5 / 2, 200) < 1e-3 and solid_in_rod(g, ins, c - 50 * d, d, 14.5 / 2, 200) > 1e-3
    chk(out, "the insert is an open tube (Ø14 ± 0.5 through bore)", through, {"solid_in_Ø13.5_rod_mm3": r2(solid_in_rod(g, ins, c - 50 * d, d, 13.5 / 2, 200))})
    a = contact(g, ins, shoe)
    chk(out, "the insert is in face contact with the shoe", a > 0.5, {"contact_mm2": r2(a)})
    sc = (inverse(S) @ np.append(c, 1))[:2]
    hole = solid_in_rod(g, shoe, c - 50 * d, d, 13.5 / 2, 200) < 1e-3 and solid_in_rod(g, shoe, c - 50 * d, d, 14.5 / 2, 200) > 1e-3
    chk(out, "both Ø14 openings share an axis centred on the shoe", through and hole and abs(sc[0]) <= MM and abs(sc[1]) <= MM
        and parallel(d, axis(S)), {"shoe_solid_in_Ø13.5_rod_mm3": r2(solid_in_rod(g, shoe, c - 50 * d, d, 13.5 / 2, 200)),
                                    "insert_axis_in_shoe_mm": r2(sc)})
    rows = bolt_rows(g, "M3", shoe, ins)
    pts = [(inverse(T) @ np.append(origin(r["frame"]), 1))[:2] for r in rows]
    rad = [float(np.hypot(*p)) for p in pts]
    ang = sorted(math.degrees(math.atan2(p[1], p[0])) % 360 for p in pts)
    steps = [(ang[(i + 1) % len(ang)] - ang[i]) % 360 for i in range(len(ang))] if ang else []
    ok = distinct(rows) == 3 and all(abs(x - 12) <= MM for x in rad) and all(abs(s - 120) <= ANG for s in steps)
    chk(out, "three M3 screws through the shoe into the insert, equally spaced on Ø24", ok, {"radii_mm": r2(rad), "angle_steps_deg": r2(steps)})
    return out


def pin_gauge(g: G) -> list:
    out: list = []
    block = boxes(g)[0]
    pin = [p["id"] for p in g.spec["parts"] if p.get("template") == "custom" and p["params"].get("base_shape") == "cylinder"][0]
    T, B = g.parts[pin].transform, g.parts[block].transform
    c, d = origin(T), axis(T)
    lo = solid_in_rod(g, block, c - 100 * d, d, 10.25 / 2, 300)
    hi = solid_in_rod(g, block, c - 100 * d, d, 10.35 / 2, 300)
    bc = (inverse(B) @ np.append(c, 1))[:2]
    bb = g.local(block)
    centre = ((bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2)
    chk(out, "centred Ø10.30 through opening, diametral clearance 0.30 ± 0.05 mm", lo < 1e-3 and hi > 1e-3
        and abs(bc[0] - centre[0]) <= MM and abs(bc[1] - centre[1]) <= MM,
        {"solid_in_Ø10.25_mm3": r2(lo), "solid_in_Ø10.35_mm3": r2(hi), "axis_from_block_centre_mm": r2(np.subtract(bc, centre))})
    chk(out, "pin axis normal to the block face and coaxial with the opening", parallel(d, axis(B)) and lo < 1e-3,
        {"angle_deg": r2(angle_deg(d, axis(B)))})
    pb = g.local(pin, B)
    stick = (bb.zmin - pb.zmin, pb.zmax - bb.zmax)
    chk(out, "the two protrusions match within 0.5 mm", abs(stick[0] - stick[1]) <= MM and min(stick) > 0, {"protrusions_mm": r2(stick)})
    return out


def _seat(g: G, coupon: str, brg: str, out: list, through_d: float | None) -> None:
    """One bearing in a pocket of the coupon, entered from the coupon's top."""
    T, C = g.parts[brg].transform, g.parts[coupon].transform
    a_ax = axis(T)
    bb_c, bb_b = g.local(coupon), g.local(brg, C)
    chk(out, f"{brg}: axis normal to the face", parallel(a_ax, axis(C)), {"deg": r2(min(angle_deg(a_ax, axis(C)), 180 - angle_deg(a_ax, axis(C))))})
    chk(out, f"{brg}: top flush with the coupon", abs(bb_b.zmax - bb_c.zmax) <= TOUCH, {"top_minus_coupon_top_mm": r2(bb_b.zmax - bb_c.zmax)})
    # the floor: coupon material right under the bearing's outer ring, touching its underside
    floor = contact(g, brg, coupon)
    chk(out, f"{brg}: pocket floor touches the bearing's underside", floor > 0.5 and bb_b.zmin > bb_c.zmin + 1e-3,
        {"contact_mm2": r2(floor), "bearing_bottom_mm": r2(bb_b.zmin), "coupon_bottom_mm": r2(bb_c.zmin)})
    c = origin(T) - 50 * axis(C)
    if through_d is None:
        solid = solid_in_rod(g, coupon, c, axis(C), 0.5, 100)
        chk(out, f"{brg}: the floor has no through opening", solid > 1e-3 and solid_in_rod(g, coupon, c, axis(C), 0.05, 100) > 0,
            {"coupon_solid_in_Ø1_rod_on_axis_mm3": r2(solid)})
    else:
        lo = solid_in_rod(g, coupon, c, axis(C), (through_d - MM) / 2, 100)
        hi = solid_in_rod(g, coupon, c, axis(C), (through_d + MM) / 2, 100)
        chk(out, f"{brg}: its own coaxial Ø{through_d:g} through opening", lo < 1e-3 and hi > 1e-3,
            {f"solid_in_Ø{through_d - MM:g}_mm3": r2(lo), f"solid_in_Ø{through_d + MM:g}_mm3": r2(hi)})


def _no_shaft(g: G, keep: list[str], out: list) -> None:
    extra = [p["id"] for p in g.spec["parts"] if p.get("template") and p["id"] not in keep]      # made parts: purchased ones are no shaft
    chk(out, "no shaft", not extra, {"other_made_parts": extra})


def blind_seat(g: G) -> list:
    out: list = []
    coupon = boxes(g)[0]
    brgs = by_template(g.spec, "bearing_626")
    chk(out, "exactly one purchased 626", len(brgs) == 1 and len([p for p in g.spec["parts"] if p.get("hardware")]) == 1, brgs)
    if not brgs:
        return out
    T, C = g.parts[brgs[0]].transform, g.parts[coupon].transform
    bc = (inverse(C) @ np.append(origin(T), 1))[:2]
    cb = g.local(coupon)
    off = np.subtract(bc, ((cb.xmin + cb.xmax) / 2, (cb.ymin + cb.ymax) / 2))
    pocket = [r for r in g.passes() if r["at"] == f"{brgs[0]}.outer"]
    chk(out, "centred and coaxial with the pocket", abs(off[0]) <= MM and abs(off[1]) <= MM and len(pocket) == 1, {"offset_mm": r2(off)})
    _seat(g, coupon, brgs[0], out, None)
    _no_shaft(g, [coupon], out)
    return out


def mixed_seats(g: G) -> list:
    out: list = []
    coupon = boxes(g)[0]
    b1, b2 = by_template(g.spec, "bearing_6000"), by_template(g.spec, "bearing_6200")
    chk(out, "exactly one 6000 and one 6200", len(b1) == 1 and len(b2) == 1, b1 + b2)
    if not (b1 and b2):
        return out
    C = g.parts[coupon].transform
    cb = g.local(coupon)
    long_x = cb.xlen >= cb.ylen
    cen = np.array(((cb.xmin + cb.xmax) / 2, (cb.ymin + cb.ymax) / 2))
    pos = [(inverse(C) @ np.append(origin(g.parts[b].transform), 1))[:2] - cen for b in (b1[0], b2[0])]
    along = [p[0] if long_x else p[1] for p in pos]
    across = [p[1] if long_x else p[0] for p in pos]
    chk(out, "centres 46 mm apart on the long centreline, symmetric", abs(abs(along[0] - along[1]) - 46) <= MM
        and abs(along[0] + along[1]) <= MM and all(abs(x) <= MM for x in across), {"along_mm": r2(along), "across_mm": r2(across)})
    for b in (b1[0], b2[0]):
        _seat(g, coupon, b, out, 12)
    _no_shaft(g, [coupon], out)
    return out


def _motor(g: G, plate: str, m: str, out: list) -> int:
    """Face touches a plate face, shaft normal and out of the opposite face, four M3 rows. Returns which side (+1 top)."""
    Fm = g.frame(f"{m}.face")
    P = g.parts[plate].transform
    pb = g.local(plate)
    fz = float((inverse(P) @ np.append(origin(Fm), 1))[2])
    side = 1 if abs(fz - pb.zmin) <= TOUCH else (-1 if abs(fz - pb.zmax) <= TOUCH else 0)
    a = contact(g, m, plate)
    chk(out, f"{m}: mounting face touches a plate face", side != 0 and a > 0.5, {"face_z_in_plate_mm": r2(fz), "contact_mm2": r2(a)})
    sh = g.frame(f"{m}.shaft")
    L = g.parts[m].interfaces["shaft"].length
    tip = float((inverse(P) @ np.append(origin(sh) + L * axis(sh), 1))[2])
    emerges = (side == 1 and tip > pb.zmax + 1e-3) or (side == -1 and tip < pb.zmin - 1e-3)
    chk(out, f"{m}: shaft normal to the plate and emerging from the opposite face", parallel(axis(sh), axis(P)) and emerges,
        {"shaft_tip_z_in_plate_mm": r2(tip), "plate_z": r2([pb.zmin, pb.zmax])})
    rows = bolt_rows(g, "M3", plate, None, at_part=m)
    chk(out, f"{m}: four M3 bolt rows through the plate into its tapped holes", distinct(rows) == 4, {"distinct": distinct(rows)})
    return side


def motor_coupon(g: G) -> list:
    out: list = []
    plate = boxes(g)[0]
    (m,) = by_template(g.spec, "nema17")
    side = _motor(g, plate, m, out)
    P = g.parts[plate].transform
    pb = g.local(plate)
    c = (inverse(P) @ np.append(origin(g.frame(f"{m}.shaft")), 1))[:2] - np.array(((pb.xmin + pb.xmax) / 2, (pb.ymin + pb.ymax) / 2))
    long_x = pb.xlen >= pb.ylen
    along, across = (c[0], c[1]) if long_x else (c[1], c[0])
    chk(out, "shaft offset 17 mm along the long centreline", abs(abs(along) - 17) <= MM and abs(across) <= MM, {"offset_mm": r2(c)})
    chk(out, "the face touches the back of the coupon", side == 1, {"side": side})
    extra = [p["id"] for p in g.spec["parts"] if p.get("template") and p["id"] != plate]
    chk(out, "no shaft attachment", not extra, {"other_made_parts": extra})
    return out


def dual_face(g: G) -> list:
    out: list = []
    plate = boxes(g)[0]
    ms = by_template(g.spec, "stepperonline_17hs19_2004s1")
    sides = [_motor(g, plate, m, out) for m in ms]
    chk(out, "the two mounting faces touch opposite plate faces", sorted(sides) == [-1, 1], {"sides": sides})
    P = g.parts[plate].transform
    pb = g.local(plate)
    cen = np.array(((pb.xmin + pb.xmax) / 2, (pb.ymin + pb.ymax) / 2))
    pos = [(inverse(P) @ np.append(origin(g.frame(f"{m}.shaft")), 1))[:2] - cen for m in ms]
    long_x = pb.xlen >= pb.ylen
    along = [p[0] if long_x else p[1] for p in pos]
    across = [p[1] if long_x else p[0] for p in pos]
    chk(out, "axes on the long centreline, 39 mm on opposite sides of centre", len(ms) == 2 and sorted(np.sign(along)) == [-1, 1]
        and all(abs(abs(a) - 39) <= MM for a in along) and all(abs(x) <= MM for x in across), {"along_mm": r2(along), "across_mm": r2(across)})
    return out


def corner_fixture(g: G) -> list:
    out: list = []
    base, (b1, b2) = by_template(g.spec, "mounting_plate")[0], by_template(g.spec, "bracket")
    _feet_on(g, [b1, b2], base, out)
    top = g.frame(f"{base}.top")
    c = origin(top)
    faces, meas = [], {}
    for b in (b1, b2):
        f, name = _upright_faces(g, b, c)
        foot = origin(g.frame(f"{b}.base_bottom"))
        if f is None:
            meas[b] = "no upright face looks toward the base centre"
            faces.append(None)
            continue
        dist = float(np.dot(c - origin(f), axis(f)))
        out_ok = float(np.dot(foot - origin(f), axis(f))) < 0      # the foot lies behind the face that looks at the pocket
        faces.append((f, dist, out_ok))
        meas[b] = {"face": name, "distance_from_centre_mm": r2(dist), "foot_outside": out_ok}
    ok = all(faces)
    chk(out, "feet point out of the locating area", ok and all(x[2] for x in faces), meas)
    chk(out, "pocket faces perpendicular and each 25 mm from base centre", ok and abs(float(np.dot(axis(faces[0][0]), axis(faces[1][0])))) <= math.sin(math.radians(ANG))
        and all(abs(x[1] - 25) <= MM for x in faces), None)
    if ok:
        # the corner: where the two face planes meet, in the base's top plane
        n1, n2 = axis(faces[0][0]), axis(faces[1][0])
        o1, o2 = origin(faces[0][0]), origin(faces[1][0])
        up = axis(top)
        A = np.array([n1, n2, up])
        corner = np.linalg.solve(A, [np.dot(n1, o1), np.dot(n2, o2), np.dot(up, c)])
        ends = []
        for (f, _, _), b in zip(faces, (b1, b2)):
            w = next(p["params"]["width"] for p in g.spec["parts"] if p["id"] == b)
            x = axis(f, 0)
            e = [origin(f) + s * w / 2 * x for s in (-1, 1)]
            ends.append(min(float(np.linalg.norm((p - corner) - np.dot(p - corner, up) * up)) for p in e))
        chk(out, "the two spans end at the shared corner", all(e <= MM for e in ends), {"end_to_corner_mm": r2(ends)})
    for b in (b1, b2):
        rows = bolt_rows(g, "M3", b, base)
        chk(out, f"{b}: two distinct M3 bolts through the foot into the base", distinct(rows) >= 2, {"distinct": distinct(rows)})
    return out


CASES: dict[str, Callable[[G], list]] = {
    "h2_lap_splice": lap_splice, "h2_opposed_fences": opposed_fences, "h2_bench_feet": bench_feet,
    "h2_inspection_bridge": inspection_bridge, "h2_guide_insert": guide_insert, "h2_pin_gauge": pin_gauge,
    "h2_blind_seat": blind_seat, "h2_mixed_seats": mixed_seats, "h2_motor_coupon": motor_coupon,
    "h2_dual_face": dual_face, "h2_corner_fixture": corner_fixture,
}


def main() -> None:
    entries = json.loads((DIR / "requests_heldout2.json").read_text())["requests"]
    rows = []
    for e in entries:
        rec = json.loads((DIR / f"{e['id']}.json").read_text())
        row: dict[str, Any] = {"id": e["id"], "kind": e["kind"], "machine_pass": rec["pass"]}
        if e.get("cannot"):
            row.update(full_credit=bool(rec.get("decline_full_credit")), decline=rec.get("declined"),
                       proposals=len(rec["attempts"]))
        elif not rec["pass"]:
            row.update(full_credit=False, why="failed the machine score: " + "; ".join(rec["missed"]))
        else:
            try:
                g = G(rec["spec"])
                checks = CASES[e["id"]](g)
                fails = [c["check"] for c in checks if c["status"] == "fail"]
                ungraded = [c["check"] for c in checks if c["status"] == "not graded"]
                rebuilt_ok = not [c for c in g.b.checks if c["status"] == "fail"]
                row.update(rebuilt_passes_checks=rebuilt_ok, checks=checks,
                           full_credit=False if fails else ("unverified" if ungraded or not rebuilt_ok else True))
            except Exception as x:      # noqa: BLE001 - a case that cannot be measured is not graded
                row.update(full_credit="unverified", why=f"not graded: {type(x).__name__}: {x}")
        rows.append(row)
        print(e["id"], row["machine_pass"], row["full_credit"],
              [c["check"] for c in row.get("checks", []) if c["status"] != "pass"], row.get("why", ""), flush=True)
    designs = [r for r in rows if r["kind"] != "cannot"]
    declines = [r for r in rows if r["kind"] == "cannot"]
    summary = {"designs": len(designs), "designs_machine_pass": sum(r["machine_pass"] for r in designs),
               "designs_full_credit": sum(r["full_credit"] is True for r in designs),
               "designs_unverified": sum(r["full_credit"] == "unverified" for r in designs),
               "declines": len(declines), "declines_machine_pass": sum(r["machine_pass"] for r in declines),
               "declines_full_credit": sum(r["full_credit"] is True for r in declines)}
    (DIR / "full_credit.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=1, ensure_ascii=False, default=str) + "\n")
    print(summary)


if __name__ == "__main__":
    main()
