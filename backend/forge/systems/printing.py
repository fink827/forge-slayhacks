"""How to print each printed part of a system: PRINTING.md and print/ in the build package.

Everything is worked out from the solid. `engine.print_orientations`, `engine.wall_thickness` and
`engine.fdm_estimate` are the single-part product's own measurements; this module chooses between
the orientations, finds the round holes, reads the fits from the joints and mates, and writes the STL
the way up it should be printed. Parts that are the same solid are one entry ("print 2").

Which way up, in this order; each rule only decides between what the one before it left:
  1. it fits the bed
  2. it stands safely: enough flat contact, its centre of mass over that contact, and not more than SLENDER
     times as tall as the contact is wide
  3. least area that needs support: faces leaning more than 45° past vertical, off the bed, without
     the tops of small round holes (AREA_TIE mm² either way is a tie)
  4. flat contact with the bed at least half of the best one's
  5. most round holes upright, first those a shaft, bearing or boss goes into, then all of them
  6. most contact with the bed, then lowest, then as modelled

Nothing here knows the printer. The bed is a parameter. There is no print time (NO_TIME says why).
"""
from __future__ import annotations

import math
import time
from typing import Any

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer

from .. import engine
from ..materials import MATERIALS
from . import paint
from .build import Assembled, Placed
from .export import _safe, stl_file
from .frames import location
from .view import PRINTED

# An assumption, not any particular printer: 180 mm each way is the build volume published for two
# common small desktop printers (Prusa MINI+, product page; Bambu Lab A1 mini, reseller's copy of the
# data sheet; looked up 2026-12-08). A school printer may be smaller or larger.
BED = (180.0, 180.0, 180.0)
NOZZLE = 0.4
LAYER = 0.2             # only used to say how many layers a thin floor is
SLACK_DEG = 0.1         # a face of exactly 45° is not "beyond 45°"
CROWN_MAX = 8.0         # the top of a round hole up to this diameter (lying on its side, or the closed end of an
                        # upright one) is taken to print without support: a rule of thumb for short bridges
AREA_TIE = 10.0         # mm² of overhang: closer than this is a tie
SUPPORT_MIN = 1.0       # mm² of overhang below which nothing is said to need support
SLENDER = 4.0           # taller than this many times the contact's width: rank behind, and suggest a brim
EDGE_ROOM = 5.0         # mm round the part for a brim or skirt
SAME_TOL = 1e-3         # two parts are the same when every face agrees to this (mm, and relative area)
NO_TIME = ("No print time is given. It depends on the printer's speeds, accelerations and cooling and on the slicer's "
           "settings, none of which FORGE knows, and the same file can take several times longer on one printer "
           "than on another. The slicer shows a time once the file is loaded with your printer's profile.")


# ------------------------------------------------------------------------------- measuring
def holes(shape: cq.Shape) -> list[dict]:
    """Round holes: inward-facing cylindrical faces that go more than 200° round one axis (so not a
    fillet, not the end of a slot). Faces on the same axis with the same radius are one hole when
    they meet along it. [{diameter, axis, depth, faces}]"""
    found: list[dict] = []
    for fi, f in enumerate(shape.Faces()):
        ad = BRepAdaptor_Surface(f.wrapped)
        if ad.GetType() != GeomAbs_Cylinder:
            continue
        cyl = ad.Cylinder()
        if (f.wrapped.Orientation() == TopAbs_REVERSED) != cyl.Position().Direct():
            continue   # faces outward: a boss or a rounded corner
        o, d = cyl.Axis().Location(), cyl.Axis().Direction()
        o, d = np.array([o.X(), o.Y(), o.Z()]), np.array([d.X(), d.Y(), d.Z()])
        ends = sorted(float((o + v * d) @ d) for v in (ad.FirstVParameter(), ad.LastVParameter()))
        if d[np.argmax(np.abs(d) > 1e-6)] < 0:   # one sign for each axis line
            d, ends = -d, [-ends[1], -ends[0]]
        found.append({"r": cyl.Radius(), "d": d, "foot": o - (o @ d) * d, "lo": ends[0], "hi": ends[1],
                      "turn": ad.LastUParameter() - ad.FirstUParameter(), "faces": [fi]})
    out: list[dict] = []
    for h in sorted(found, key=lambda h: h["lo"]):
        same = next((g for g in out if abs(g["r"] - h["r"]) < 1e-3 and g["d"] @ h["d"] > 1 - 1e-9
                     and np.linalg.norm(g["foot"] - h["foot"]) < 1e-3 and h["lo"] <= g["hi"] + 1e-3), None)
        if same is None:
            out.append(h)
        else:
            same["hi"] = max(same["hi"], h["hi"])
            same["turn"] += h["turn"]
            same["faces"] += h["faces"]
    return [{"diameter": 2 * h["r"], "axis": h["d"], "depth": h["hi"] - h["lo"], "faces": h["faces"]}
            for h in out if h["turn"] > math.radians(200)]


def _within(face: cq.Face, kind) -> list[int]:
    """Hashes of a face's edges or wires. Face.Edges() takes 7 ms a call here, this 0.01 ms."""
    out, ex = [], TopExp_Explorer(face.wrapped, kind)
    while ex.More():
        out.append(hash(ex.Current()))
        ex.Next()
    return out


def _hole_ends(shape: cq.Shape, mesh: dict, hs: list[dict]) -> list[int]:
    """The flat closed ends of these holes: faces without a hole in them, bounded by a hole's wall all round."""
    fs = shape.Faces()
    rims = {e for h in hs for i in h["faces"] for e in _within(fs[i], TopAbs_EDGE)}
    most = math.pi / 4 * CROWN_MAX ** 2 * 1.001
    return [f["id"] for f in mesh["faces"] if f["type"] == "PLANE" and f["area"] <= most
            and len(_within(fs[f["id"]], TopAbs_WIRE)) == 1 and rims.issuperset(_within(fs[f["id"]], TopAbs_EDGE))]


def _ups(shape: cq.Shape) -> dict[str, np.ndarray]:
    """The directions to try as "up": the six axes, and each large flat face that is square to none of them."""
    ups = dict(engine.ORIENTATIONS)
    flat = [(f.Area(), f.normalAt()) for f in shape.Faces() if f.geomType() == "PLANE"]
    flat.sort(key=lambda x: -x[0])
    for area, n in flat:
        up = -np.array([n.x, n.y, n.z])
        if len(ups) >= 12 or area < 0.1 * flat[0][0]:
            break
        if all(up @ u < 1 - 1e-6 for u in ups.values()):
            ups[f"({up[0]:.2f}, {up[1]:.2f}, {up[2]:.2f}) up"] = up
    return ups


def _turn(up: np.ndarray, P: np.ndarray) -> np.ndarray:
    """3×3 rotation that brings `up` to +z. Off the axes, also turned about z so that the footprint's
    rectangle is the smallest."""
    z = up / np.linalg.norm(up)
    ref = np.eye(3)[int(np.argmin(np.abs(z)))]
    x = ref - (ref @ z) * z
    x /= np.linalg.norm(x)
    R = np.array([x, np.cross(z, x), z])
    if np.abs(z).max() > 1 - 1e-9:
        return np.round(R)
    from scipy.spatial import ConvexHull

    Q = P @ R[:2].T
    H = Q[ConvexHull(Q).vertices]
    best = None
    for e in np.roll(H, -1, axis=0) - H:
        a = math.atan2(e[1], e[0])
        c, s = math.cos(a), math.sin(a)
        T = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
        area = float(np.prod(np.ptp(H @ T[:2, :2].T, axis=0)))
        if best is None or area < best[0] - 1e-9:
            best = (area, T)
    return best[1] @ R


def fits(size, bed) -> bool:
    """Flat on the bed and square to it, either way round. Diagonal placement is not tried."""
    return (size[2] <= bed[2] + 1e-6 and min(size[:2]) <= min(bed[:2]) + 1e-6
            and max(size[:2]) <= max(bed[:2]) + 1e-6)


def _fits(shape: cq.Shape, R: np.ndarray, size: np.ndarray, bed) -> bool:
    """`fits` for the exact solid. A mesh is up to a few hundredths smaller than its round faces, so near the limit
    the solid itself is measured."""
    if not fits(size, bed) or fits(size + 0.5, bed):
        return fits(size, bed)
    b = engine.exact_bbox(shape.moved(location(_matrix(R))))
    return fits([b.xlen, b.ylen, b.zlen], bed)


def _over(p: np.ndarray, Q: np.ndarray) -> bool:
    """Is p inside the outline (convex hull) of the points Q? Both in the plane of the bed."""
    from scipy.spatial import ConvexHull, QhullError

    try:
        eq = ConvexHull(Q).equations
    except (QhullError, ValueError):
        return False      # a point or a line
    return bool((eq[:, :2] @ p + eq[:, 2] < 0).all())


def orientations(shape: cq.Shape, bed=BED, fit_diameters=(), mesh: dict | None = None) -> list[dict]:
    """Every way up that was tried, with its measurements; the recommended one first. Each other one
    has `lost`: the rule that put it behind."""
    mesh = mesh or engine.tessellate(shape, engine.fast_diag(shape))
    P, I = mesh["_P"].astype(float), mesh["_I"]
    area = engine._tri_geometry(P, I)[4]
    cg = np.array(cq.Shape.centerOfMass(shape).toTuple())
    hs = holes(shape)
    small = [h for h in hs if h["diameter"] <= CROWN_MAX + 1e-6]
    ends = _hole_ends(shape, mesh, small)
    face_of = np.full(len(I), -1)
    for (start, count), f in zip(mesh["face_ranges"], mesh["faces"]):
        face_of[start:start + count] = f["id"]
    out = []
    for r in engine.print_orientations(P, I, _ups(shape), SLACK_DEG, masks=True):
        up = np.array(r["up"])
        R = _turn(up, P)
        Q = P @ R.T
        size = np.ptp(Q, axis=0)
        over, on = r.pop("_overhang"), r.pop("_on_plate")
        crown = over & np.isin(face_of, ends + [f for h in small for f in h["faces"]])
        need = over & ~crown
        width = float(np.ptp(Q[I[on]].reshape(-1, 3)[:, :2], axis=0).min()) if on.any() else 0.0
        balanced = _over((R @ cg)[:2], Q[I[on]].reshape(-1, 3)[:, :2])
        upright = [h for h in hs if abs(h["axis"] @ up) > 0.9999]
        floor = Q[:, 2].min()
        spots = []
        for f in np.unique(face_of[need]):
            t = need & (face_of == f)
            z = Q[I[t]][:, :, 2] - floor
            spots.append({"area": float(area[t].sum()), "from": float(z.min()), "to": float(z.max())})
        out.append({"label": r["orientation"], "up": up, "R": R, "size": size, "fits": _fits(shape, R, size, bed),
                    "steady": bool(r["stable"]) and size[2] <= SLENDER * width and balanced, "balanced": balanced, "flat": bool(r["stable"]),
                    "contact": r["contact_area"], "contact_width": width, "overhang": r["overhang_area"],
                    "crowns": float(area[crown].sum()), "support": float(area[need].sum()),
                    "spots": sorted(spots, key=lambda s: -s["area"]),
                    "upright_fits": sum(any(abs(h["diameter"] - d) < 0.01 for d in fit_diameters) for h in upright),
                    "upright": len(upright), "holes": len(hs), "modelled": r["orientation"] == next(iter(engine.ORIENTATIONS))})
    return _rank(out)


RULES: list[tuple[str, Any]] = [   # (what it is called, which of those left stay)
    ("it fits the bed", lambda c: [x for x in c if x["fits"]]),
    ("it stands safely", lambda c: [x for x in c if x["steady"]] or [x for x in c if x["flat"]]),
    ("least area to support", lambda c: [x for x in c if x["support"] <= min(y["support"] for y in c) + AREA_TIE]),
    ("a large flat face on the bed", lambda c: [x for x in c if x["contact"] >= 0.5 * max(y["contact"] for y in c)]),
    ("holes for shafts and bearings upright", lambda c: [x for x in c if x["upright_fits"] == max(y["upright_fits"] for y in c)]),
    ("round holes upright", lambda c: [x for x in c if x["upright"] == max(y["upright"] for y in c)]),
    ("largest flat face on the bed", lambda c: [x for x in c if x["contact"] >= max(y["contact"] for y in c) - 1.0]),
    ("lowest", lambda c: [x for x in c if x["size"][2] <= min(y["size"][2] for y in c) + 0.01]),
]
CLEAR_CUT = {RULES[0][0], RULES[1][0]}   # what loses by one of these is never "close"


def _rank(cands: list[dict]) -> list[dict]:
    left, behind = list(cands), []
    for name, keep in RULES:
        stay = keep(left) or left
        gone = [x for x in left if not any(x is y for y in stay)]
        for x in gone:
            x["lost"] = name
        gone.sort(key=lambda x: (round(x["support"]), -x["contact"]))
        behind = gone + behind    # what stayed in longest comes first
        left = stay
    # equal by every rule: as modelled if that is one of them
    left.sort(key=lambda x: (not x["modelled"], x["support"], x["label"]))
    for x in left[1:]:
        x["lost"] = "equal"
    return left + behind


def _close(best: dict, x: dict) -> bool:
    if x["lost"] in CLEAR_CUT:
        return False
    return x["lost"] != RULES[2][0] or x["support"] - best["support"] < 10 * AREA_TIE


# ------------------------------------------------------------------------------- same solid
def _faces(shape: cq.Shape) -> tuple[np.ndarray, np.ndarray, list[str]]:
    c = cq.Shape.centerOfMass(shape)
    fs = shape.Faces()
    cen = np.array([f.Center().toTuple() for f in fs]) - np.array(c.toTuple())
    return cen, np.array([f.Area() for f in fs]), [f.geomType() for f in fs]


def _alike(a: tuple[int, float], b: tuple[int, float]) -> bool:
    """(number of faces, volume) of two parts agree."""
    return a[0] == b[0] and abs(a[1] - b[1]) <= 1e-6 * a[1]


def _rotations() -> list[np.ndarray]:
    """The 24 turns by quarter circles, none first. No mirror images."""
    import itertools

    out = [np.eye(3)]
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            M = np.zeros((3, 3))
            for i, (p, s) in enumerate(zip(perm, signs)):
                M[i, p] = s
            if np.linalg.det(M) > 0 and not np.allclose(M, np.eye(3)):
                out.append(M)
    return out


def same_solid(a: cq.Shape, b: cq.Shape) -> bool:
    """Whether b is a, moved or turned by quarter circles (a mirror image is not): the same volume and
    inertia, and for every face of a one of b of the same kind, area and place."""
    if not _alike((len(a.Faces()), a.Volume()), (len(b.Faces()), b.Volume())):
        return False
    (ca, aa, ka), (cb, ab, kb) = _faces(a), _faces(b)
    if sorted(ka) != sorted(kb) or np.abs(np.sort(aa) - np.sort(ab)).max() > SAME_TOL * max(1.0, aa.max()):
        return False
    Ja, Jb = (np.array(cq.Shape.matrixOfInertia(s)) for s in (a, b))
    for R in _rotations():
        if np.abs(R @ Jb @ R.T - Ja).max() > 1e-5 * np.abs(Ja).max():
            continue
        turned, free = cb @ R.T, np.ones(len(cb), bool)
        for c, area, kind in zip(ca, aa, ka):
            hit = [i for i in np.flatnonzero(free & (np.abs(turned - c).max(axis=1) < SAME_TOL))
                   if kb[i] == kind and abs(ab[i] - area) <= SAME_TOL * max(1.0, area)]
            if not hit:
                break
            free[hit[0]] = False
        else:
            return True
    return False


def groups(built: Assembled) -> list[list[Placed]]:
    out: list[list[Placed]] = []
    size: dict[str, tuple[int, float]] = {}
    for p in (x for q in built.parts.values() for x in (q, *q.extras())):
        if p.kind != "made" or p.bought or p.material not in PRINTED:
            continue
        size[p.id] = (len(p.components[0].shape.Faces()), p.components[0].shape.Volume())
        for g in out:
            if g[0].material == p.material and paint.of(built, g[0]) == paint.of(built, p) and _alike(size[g[0].id], size[p.id]) and same_solid(g[0].components[0].shape, p.components[0].shape):
                g.append(p)
                break
        else:
            out.append([p])
    return out


# ------------------------------------------------------------------------------- after printing
def _name(label: str) -> str:
    return label.removeprefix("Left ").removeprefix("Right ").lower()


def after_printing(built: Assembled, pid: str) -> tuple[list[str], list[float]]:
    """(what to do or try on this part once it is printed, the diameters of its holes that something
    has to fit into), read from the joints and the measured shaft-in-bore mates."""
    count: dict[str, int] = {}
    diameters: list[float] = []

    def add(text: str) -> None:
        count[text] = count.get(text, 0) + 1

    for j in built.joints:
        if j["kind"] == "bolt":
            if j.get("into") == pid and j.get("press_on") and j.get("tap_drill_mm"):
                add(f"Ø{j['tap_drill_mm']:g} mm hole through the hub for an {j['size']} set screw, whose flat end does not cut a thread well. Cut it first, with the shaft out: "
                    + (f"run an {j['size']}×{j['former_mm']:g} socket head screw slowly in and out again, or use a tap. The Ø{j['access_hole_mm']:g} mm hole "
                       "in the rim is the way in; it is " f"{j['access_to_mm'] - j['seat_mm']:.0f} mm from the tread to the shaft."
                       if j.get("access_hole_mm") and j.get("former_mm") else f"tap it {j['size']}."))
            elif j.get("into") == pid and j.get("tap_drill_mm"):
                add(f"Ø{j['tap_drill_mm']:g} mm hole, {j['pilot_depth_mm']:.1f} mm deep, for an {j['size']} screw that cuts its own "
                    "thread: clear the hole with a drill of that size if the screw won't start, and drive it in slowly and straight.")
            if any(s["part"] == pid for s in j.get("stack", [])):
                add(f"Ø{j['clearance_hole_mm']:g} mm clearance hole: an {j['size']} screw must drop through; drill it out if it doesn't.")
        elif j["kind"] == "pass":
            other, iname = j["at"].split(".", 1)
            d = built.parts[other].interfaces[iname].diameter
            for t in j["through"]:
                if t["part"] != pid:
                    continue
                diameters.append(j["opening_mm"])
                where = f"{t['to_mm'] - t['from_mm']:.1f} mm deep seat" if t.get("lip_mm") else "opening"
                add(f"Ø{j['opening_mm']:.2f} mm {where} for the {_name(built.parts[other].label)} (Ø{d:.2f} mm): "
                    + _clearance(j["opening_mm"] - d))
    for m in built.mates:
        if not m["solid"] or m["solid"]["kind"] != "fit" or not m["solid"].get("measured"):
            continue
        ends = [(r.split(".", 1)[0], built.parts[r.split(".", 1)[0]].interfaces[r.split(".", 1)[1]]) for r in (m["a"], m["b"])]
        for (me, mine), (other, its) in (ends, ends[::-1]):
            if me != pid:
                continue
            gap = m["solid"]["measured"]["diametral_clearance_mm"]
            who = _name(built.parts[other].label)
            if mine.kind == "shaft":
                add(f"Ø{mine.diameter:.2f} mm, goes into the Ø{its.diameter:.2f} mm hole of the {who}: " + _clearance(gap))
            else:
                diameters.append(mine.diameter)
                add(f"Ø{mine.diameter:.2f} mm bore for a Ø{its.diameter:.2f} mm shaft ({who}): " + _clearance(gap))
    return [(f"{n} × " if n > 1 else "") + t for t, n in count.items()], diameters


def _clearance(gap: float) -> str:
    if gap < 0.005:
        return ("modelled at the same size, with no clearance. Printed holes usually come out 0.1 to 0.2 mm small, so expect "
                "to open it up; try it on the real part before pressing.")
    return (f"modelled {gap:.2f} mm larger. Printed holes usually come out 0.1 to 0.2 mm small, so "
            + ("it may be tight: try it and open it up if needed." if gap < 0.25 else "try it before assembly."))


# ------------------------------------------------------------------------------- the section
def _wall_note(w: float, nozzle: float) -> str:
    lines = int((w + 1e-3) / nozzle)
    layers = int((w + 1e-3) / LAYER)
    if lines < 1:
        return f"thinner than one {nozzle:g} mm line: a slicer may leave it out"
    if lines < 3:
        return (f"as an upright wall that is {lines} line{'s' if lines > 1 else ''} of a {nozzle:g} mm nozzle, "
                f"{'fragile' if lines == 1 else 'printable but thin'}; as a floor, {layers} layers of {LAYER:g} mm")
    return f"at least 3 lines of a {nozzle:g} mm nozzle"


def _hole_note(d: float, nozzle: float) -> str:
    if d < 2 * nozzle:
        return f"under two widths of a {nozzle:g} mm nozzle: it may close up, drill it"
    if d < 2:
        return "under 2 mm: expect it undersized, drill it"
    return "prints as a hole; expect it 0.1 to 0.2 mm small"


def plan(built: Assembled, bed=BED, nozzle: float = NOZZLE) -> list[dict]:
    """One entry per different printed part: how many, which way up, and everything measured."""
    out = []
    for g in groups(built):
        p = g[0]
        comp = p.components[0]
        shape = comp.shape
        todo, dias = [], []
        for q in g:
            notes, d = after_printing(built, q.id)
            todo += [n for n in notes if n not in todo]
            dias += d
        mesh = engine.tessellate(shape, engine.fast_diag(shape))   # before stl_file, which meshes finer
        tried = orientations(shape, bed, dias, mesh)
        best = tried[0]
        laid = shape.moved(location(_matrix(best["R"])))
        bb = engine.exact_bbox(laid)
        laid = laid.moved(cq.Location(cq.Vector(-bb.center.x, -bb.center.y, -bb.zmin)))
        data, report, Q = stl_file(laid)
        size = [bb.xlen, bb.ylen, bb.zlen]
        report["ok"] = bool(report["ok"] and abs(Q[:, 2].min()) < 0.01 and np.abs(np.ptp(Q, axis=0) - size).max() < 0.1)
        hs = holes(shape)
        out.append({
            "ids": [q.id for q in g], "labels": [q.label for q in g], "qty": len(g), "material": p.material,
            **({"color": paint.of(built, p)} if paint.of(built, p) else {}),
            "file": f"print/PRINT_{len(g)}x_{_safe(p.id)}.stl", "data": data, "report": report,
            "size": size, "fits": fits(size, bed), "best": best, "tried": tried,
            "down": next((i.name for i in p.interfaces.values() if i.kind == "face"
                          and np.dot(i.matrix()[:3, 2], best["up"]) < -1 + 1e-6), None),
            "wall": engine.wall_thickness(mesh["_P"], mesh["_I"]), "threads": bool(comp.wall_exclude),
            "hole": min((h["diameter"] for h in hs), default=None),
            "filament": engine.fdm_estimate(engine.volume(shape, comp.adaptive_volume), shape.Area(), MATERIALS[p.material]["density"]),
            "after": todo})
    return out


def _matrix(R: np.ndarray) -> np.ndarray:
    M = np.eye(4)
    M[:3, :3] = R
    return M


def _supports(b: dict) -> str:
    return "yes" if b["support"] >= SUPPORT_MIN else "no"


def _mm(v) -> str:
    return " × ".join(f"{x:.1f}" for x in v)


def _why(e: dict) -> list[str]:
    b, rest = e["best"], e["tried"][1:]
    equal = [x for x in rest if x["lost"] == "equal"]
    other = next((x for x in rest if x["lost"] != "equal"), None)
    L = []
    if other is not None:
        facts = {
            RULES[0][0]: f"the next choice would be {_mm(other['size'])} mm",
            RULES[1][0]: "the next choice stands on an edge, a curve or a footprint that is too narrow for its height or not under its weight",
            RULES[2][0]: f"{b['support']:.0f} mm² against {other['support']:.0f} mm² for the next choice",
            RULES[3][0]: f"{b['contact']:.0f} mm² against {other['contact']:.0f} mm² for the next choice",
            RULES[4][0]: f"{b['upright_fits']} against {other['upright_fits']} for the next choice",
            RULES[5][0]: f"{b['upright']} of {b['holes']} against {other['upright']} for the next choice",
            RULES[6][0]: f"{b['contact']:.0f} mm² against {other['contact']:.0f} mm² for the next choice",
            RULES[7][0]: f"{b['size'][2]:.1f} mm against {other['size'][2]:.1f} mm for the next choice"}
        L.append(f"- Decided by: {other['lost']} ({facts[other['lost']]}).")
    if equal:
        L.append(f"- Equally good by every rule: {', '.join(x['label'] for x in equal)}.")
    if other is not None and _close(b, other):
        L.append(f"- Close runner-up: {other['label']}, {_mm(other['size'])} mm, {other['support']:.0f} mm² to support, "
                 f"{other['contact']:.0f} mm² on the bed, {other['upright']} of {other['holes']} round holes upright.")
    return L


def markdown(built: Assembled, entries: list[dict], bed=BED, nozzle: float = NOZZLE) -> str:
    L = [f"# {built.resolved.spec.name}: printing", "",
         "Generated by FORGE from the solids. Print the files in `print/`: each is already turned the way up it should be "
         "printed, resting on z = 0, and its name says how many to print. The files in `parts/` are the same parts, each "
         "in its own coordinate frame (the one it was designed in, not where it sits in the system), for CAD: don't print "
         "those. `assembly.step` has every part where it sits in the system.", "",
         "Every length in these files is in millimetres. An STL file does not record its unit: import the STL files in "
         "`print/` and `parts/` as millimetres. The STEP files state millimetres themselves.", "",
         f"FORGE does not know your printer. It compared each part with a bed of {_mm(bed)} mm (an assumed small desktop "
         f"printer) and a {nozzle:g} mm nozzle. Compare the sizes below with your own.", ""]
    other = [p for p in built.parts.values() if p.kind == "made" and not p.bought and p.material not in PRINTED]
    if entries:
        big = max(entries, key=lambda e: e["size"][0] * e["size"][1])
        tall = max(entries, key=lambda e: e["size"][2])
        L += [f"Largest footprint: {big['labels'][0]}, {_mm(big['size'][:2])} mm. "
              f"Tallest: {tall['labels'][0]}, {tall['size'][2]:.1f} mm.", "",
              "| File | Print | Material | On the bed (mm) | Height (mm) | Fits the assumed bed | Supports | Filament each (estimate; bom.csv has the solid mass) |",
              "|---|---|---|---|---|---|---|---|"]
        for e in entries:
            f = e["filament"]
            L.append(f"| {e['file']} | {e['qty']} | {paint.text(MATERIALS[e['material']]['name'], e.get('color'))} | {_mm(e['size'][:2])} | {e['size'][2]:.1f} | "
                     f"{'yes' if e['fits'] else 'NO'} | {_supports(e['best'])} | {f['filament_mass_g']:.0f} g, {f['filament_length_m']:.1f} m |")
        for mat in dict.fromkeys(e["material"] for e in entries):
            es = [e for e in entries if e["material"] == mat]
            L += ["", f"{MATERIALS[mat]['name']} for everything: about {sum(e['qty'] * e['filament']['filament_mass_g'] for e in es):.0f} g, "
                  f"{sum(e['qty'] * e['filament']['filament_length_m'] for e in es):.0f} m (estimate), without supports, brims or failed prints."]
    else:
        L += ["This system has no printed parts."]
    if other:
        L += ["", "Not printed: " + ", ".join(f"{p.label} ({MATERIALS[p.material]['name']})" for p in other)
              + ". Use the STEP file in `parts/`."]
    for e in entries:
        b = e["best"]
        L += ["", f"## {' / '.join(e['labels'])}: print {e['qty']}", "",
              f"- File: `{e['file']}`" + (f" (the same solid for {', '.join(e['ids'])})" if e["qty"] > 1 else ""),
              f"- Way up: {b['label']} in the part's design coordinates" + (f", its `{e['down']}` face on the bed" if e["down"] else "")
              + f"; {b['contact']:.0f} mm² touches the bed."] + _why(e)
        if not e["fits"]:
            L.append(f"- DOES NOT FIT a {_mm(bed)} mm bed, in any of the {len(e['tried'])} ways up tried (square to the bed; "
                     "diagonal not tried). It needs a larger printer, or the part has to be changed or split.")
        elif min(max(bed[:2]) - max(e["size"][:2]), min(bed[:2]) - min(e["size"][:2])) < 2 * EDGE_ROOM:
            L.append(f"- Close to the edge of the assumed bed: less than {EDGE_ROOM:g} mm is left on each side for a brim or skirt.")
        if not b["flat"]:
            L.append("- Very little of it touches the bed: use a brim or a raft.")
        elif not b["balanced"]:
            L.append("- Its weight is not over the face it stands on: without supports it would tip over.")
        elif not b["steady"]:
            L.append(f"- Tall and narrow ({e['size'][2]:.0f} mm on a {b['contact_width']:.0f} mm wide base): use a brim.")
        if b["support"] >= SUPPORT_MIN:
            s = b["spots"]
            L.append(f"- Supports: yes. {b['support']:.0f} mm² leans more than 45° past vertical with nothing under it: "
                     + "; ".join(f"{x['area']:.0f} mm² at {x['from']:.1f}" + (f" to {x['to']:.1f}" if x["to"] - x["from"] > 0.05 else "")
                                 + " mm above the bed" for x in s[:3])
                     + (f"; and {len(s) - 3} smaller" if len(s) > 3 else "") + ". The slicer's preview shows where.")
        else:
            L.append("- Supports: no. Nothing leans more than 45° past vertical"
                     + (f" except the tops of round holes of Ø{CROWN_MAX:g} mm or less." if b["crowns"] >= SUPPORT_MIN else "."))
        if b["crowns"] >= SUPPORT_MIN:
            L.append(f"- {b['crowns']:.0f} mm² is the top of small round holes. They are taken to print without support, a little "
                     "rough on top; keep the slicer from putting support inside them, and clear them with a drill.")
        if e["wall"]:
            w = e["wall"]["min"]
            L.append(f"- Thinnest wall found: {w:.2f} mm ({_wall_note(w, nozzle)}). Measured through the solid at "
                     f"{e['wall']['samples']} random points, so a smaller thin spot can be missed."
                     + (" Modelled thread teeth are included." if e["threads"] else ""))
        else:
            L.append("- Thinnest wall: not measured.")
        L.append(f"- Smallest round hole: Ø{e['hole']:.2f} mm ({_hole_note(e['hole'], nozzle)})." if e["hole"] else "- No round holes.")
        if e["after"]:
            L += ["- After printing:"] + [f"  - {t}" for t in e["after"]]
    L += ["", "## What these results rest on", "",
          "- Size: the exact solid. Overhang and bed contact: the triangles of its mesh, exact on flat faces, a few per cent off on curved ones.",
          "- Way up, in this order: " + "; ".join(n for n, _ in RULES) + f". Under {AREA_TIE:g} mm² of difference in area to support is a tie; "
          f"\"safely\" means enough flat contact and not over {SLENDER:g} times as tall as the contact is wide. The six axes and the large flat faces were tried.",
          "- The way up was not chosen for strength. Layers pull apart more easily than they tear along their length, and FORGE's "
          "strength check takes the plastic as solid and equally strong in every direction. An L-shaped part is strongest lying on its side, where every layer "
          "holds the whole L, though that can need supports. If a part breaks between layers, print it another way up.",
          f"- Supports: 45° is the usual rule, and so is leaving the tops of round holes up to Ø{CROWN_MAX:g} mm unsupported. Your printer may do better or worse.",
          f"- Filament is an estimate: {engine.fdm_estimate(1, 1, 1)['assumptions']}; typical density ("
          + ", ".join(f"{MATERIALS[m]['name']} {MATERIALS[m]['density']:g} g/cm³" for m in dict.fromkeys(e["material"] for e in entries))
          + f"). `{engine.fdm_estimate(1, 1, 1)['formula']}`",
          "- \"0.1 to 0.2 mm small\" for printed holes is a rule of thumb. Print one small part first and measure it. "
          "The first layer often spreads a little: scrape the bottom edge of bores and gear teeth.",
          f"- {NO_TIME}", "", "None of these parts has been printed by FORGE."]
    return "\n".join(L) + "\n"


def section(built: Assembled, bed=None, nozzle: float = NOZZLE) -> tuple[list[tuple[str, bytes, dict | None]], dict]:
    """(files for the package, summary for its report)."""
    bed = tuple(float(v) for v in (bed or BED))
    t0 = time.monotonic()
    entries = plan(built, bed, nozzle)
    files = [(e["file"], e["data"], e["report"]) for e in entries]
    files.append(("PRINTING.md", markdown(built, entries, bed, nozzle).encode(), None))
    return files, {
        "bed_mm": list(bed), "nozzle_mm": nozzle, "seconds": round(time.monotonic() - t0, 1),
        "all_fit": all(e["fits"] for e in entries),
        "filament_g_estimate": round(sum(e["qty"] * e["filament"]["filament_mass_g"] for e in entries), 1),
        "parts": [{"file": e["file"], "ids": e["ids"], "size_mm": [round(v, 1) for v in e["size"]], "fits": e["fits"],
                   "supports": _supports(e["best"]) == "yes"} for e in entries]}
