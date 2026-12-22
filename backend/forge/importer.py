"""STEP import: read someone else's part, recognise its holes, and design a plate that bolts to it.

Deterministic geometry code (the OpenCascade kernel reads the file and answers every question);
no AI is involved. The pipeline:

1. `load_step`  — the file's solids; the largest one is the part.
2. `recognise`  — every round hole and round boss (cylindrical faces merged per axis), whether a
   hole is open at each end, and the bolt patterns the holes form (pair, rectangle, circle).
3. `adapter`    — a plate that sits on the face the chosen pattern opens onto, with a clearance
   hole over each of the part's holes and an opening for any boss around the pattern's centre.
   The result is an ordinary FORGE spec (a custom plate with hole features): it no longer
   depends on the imported file.
4. The plate is then built and checked against the imported solid with the assembly tools: the
   two must not overlap, must touch, and every plate hole must be coaxial with its hole in the
   part. Those are measurements on the two solids, not assumptions.
"""
from __future__ import annotations

import base64
import math
import os
import tempfile
from typing import Any

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT, TopAbs_REVERSED

from . import assembly, fasteners
from .engine import DesignError, build_components
from .parsing import METRIC_TAP
from .spec import default_spec
from .templates.base import Component, Mate
from .threads import ISO_COARSE

MAX_BYTES = 12_000_000
MAX_FACES = 6000
TOL = 0.02          # mm: two holes are "the same size" or "on the same axis" within this
SCREWS = ("M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12")


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


# ----------------------------------------------------------------------------- reading
def load_step(data: bytes) -> tuple[cq.Shape, dict]:
    """The part in a STEP file: its largest solid. Returns (solid, {solids, volumes_mm3})."""
    if len(data) > MAX_BYTES:
        raise DesignError(f"The file is larger than {MAX_BYTES // 1_000_000} MB.")
    head = data[:200].decode("latin-1", "replace")
    if "ISO-10303-21" not in head:
        raise DesignError("That doesn't look like a STEP file (it should start with ISO-10303-21).")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "import.step")
        with open(path, "wb") as fh:
            fh.write(data)
        try:
            solids = cq.importers.importStep(path).solids().vals()
        except Exception as e:  # noqa: BLE001 — the reader raises many kinds
            raise DesignError(f"The STEP file couldn't be read: {e}") from e
    solids = [s for s in solids if s.isValid() and s.Volume() > 1e-6]
    if not solids:
        raise DesignError("The STEP file contains no solid body (surfaces or wireframes can't be used).")
    solids.sort(key=lambda s: -s.Volume())
    part = solids[0]
    if len(part.Faces()) > MAX_FACES:
        raise DesignError(f"The part has more than {MAX_FACES} faces; that is too detailed to analyse here.")
    return part, {"solids": len(solids), "volumes_mm3": [float(s.Volume()) for s in solids[:8]]}


# ----------------------------------------------------------------------------- recognising
def _state(solid: cq.Shape, p: np.ndarray) -> Any:
    return BRepClass3d_SolidClassifier(solid.wrapped, gp_Pnt(float(p[0]), float(p[1]), float(p[2])), 1e-6).State()


def _canon(a: np.ndarray) -> np.ndarray:
    """An axis direction with a fixed sign, so +Z and −Z name the same axis."""
    k = int(np.argmax(np.abs(a)))
    return a if a[k] > 0 else -a


def _faces(solid: cq.Shape) -> tuple[list[dict], list[dict]]:
    """(cylindrical faces, planar faces) with what recognition needs."""
    cyls, planes = [], []
    for f in solid.Faces():
        ad = BRepAdaptor_Surface(f.wrapped)
        t = ad.GetType()
        if t not in (GeomAbs_Cylinder, GeomAbs_Plane):
            continue
        u = (ad.FirstUParameter() + ad.LastUParameter()) / 2
        v = (ad.FirstVParameter() + ad.LastVParameter()) / 2
        props = BRepLProp_SLProps(ad, u, v, 1, 1e-6)
        if not props.IsNormalDefined():
            continue
        n = props.Normal()
        nv = np.array([n.X(), n.Y(), n.Z()]) * (-1 if f.wrapped.Orientation() == TopAbs_REVERSED else 1)
        pv = np.array([props.Value().X(), props.Value().Y(), props.Value().Z()])
        if t == GeomAbs_Plane:
            planes.append({"normal": nv, "point": pv, "area": f.Area()})
            continue
        cy = ad.Cylinder()
        a, o = cy.Axis().Direction(), cy.Axis().Location()
        av, ov = np.array([a.X(), a.Y(), a.Z()]), np.array([o.X(), o.Y(), o.Z()])
        foot = ov + av * np.dot(pv - ov, av)
        ca = _canon(av)
        s0, s1 = sorted((float(np.dot(ov + av * ad.FirstVParameter(), ca)), float(np.dot(ov + av * ad.LastVParameter(), ca))))
        cyls.append({"radius": cy.Radius(), "axis": ca, "foot": ov - ca * np.dot(ov, ca),  # the axis line's point nearest the origin
                     "hole": float(np.dot(nv, foot - pv)) > 0, "span": abs(ad.LastUParameter() - ad.FirstUParameter()),
                     "s0": s0, "s1": s1, "face": f})
    return cyls, planes


def _merge(cyls: list[dict], least: float = 2 * math.pi - 0.05, solid: cq.Shape | None = None) -> list[dict]:
    """Faces of one cylinder (CAD kernels split a hole into two halves) as one feature. `least`: how
    much of a turn it must span, in radians; systems/part_sheets.py also wants D-shaped bores.
    `solid`: two bores end to end stay two when there is material between them, however thin."""
    def web(m: dict, c: dict) -> bool:
        lo, hi = min(m["s1"], c["s1"]), max(m["s0"], c["s0"])
        return solid is not None and hi - lo > 1e-5 and _state(solid, m["foot"] + m["axis"] * (lo + hi) / 2) == TopAbs_IN

    out: list[dict] = []
    for c in cyls:
        for m in out:
            if (m["hole"] == c["hole"] and abs(m["radius"] - c["radius"]) < TOL and abs(abs(float(m["axis"] @ c["axis"])) - 1) < 1e-6
                    and np.linalg.norm(m["foot"] - c["foot"]) < TOL and c["s0"] <= m["s1"] + TOL and c["s1"] >= m["s0"] - TOL and not web(m, c)):
                same_band = abs(c["s0"] - m["s0"]) < TOL and abs(c["s1"] - m["s1"]) < TOL
                m["span"] = m["span"] + c["span"] if same_band else max(m["span"], c["span"])
                m["s0"], m["s1"] = min(m["s0"], c["s0"]), max(m["s1"], c["s1"])
                break
        else:
            out.append(dict(c))
    return [m for m in out if m["span"] > least]  # full circles only, by default: a fillet is not a hole


def _ring(solid: cq.Shape, m: dict) -> bool:
    """True when material stands inside an inward-facing cylinder: points across its cross-section,
    half-way along it, that lie in the solid. A wheel's dished recess around its hub is such a ring,
    not a hole (judge-pass log #32: two were listed as Ø55 holes). A bore along the same axis
    doesn't hide the hub: the points are spread over 20-70 % of the radius."""
    a = m["axis"]
    u, v = _basis(a)
    c = m["foot"] + a * (m["s0"] + m["s1"]) / 2
    for f in (0.2, 0.45, 0.7):
        for k in range(6):
            t = 2 * math.pi * k / 6 + f
            if _state(solid, c + m["radius"] * f * (math.cos(t) * u + math.sin(t) * v)) == TopAbs_IN:
                return True
    return False


def _rim(pts: np.ndarray, m: dict, volume: float) -> bool:
    """True when an outward cylinder is the part's own body or rim, not a boss standing on the part
    (judge pass of 2026-12-13: a plain flange read "1 round boss"). All three must hold; `pts` are the
    corners of the solid's mesh, `volume` its volume:

    (a) nothing on the part reaches farther from the cylinder's axis than its radius;
    (b) it starts at one end of the part along its axis, directly or through an edge break: at that
        end plane the part is still as wide as the cylinder less the gap, which a chamfer or a fillet
        is and a narrower body standing there is not;
    (c) it is the larger part of the solid: a full cylinder of its radius and length has at least
        half of the solid's volume.

    (a) alone took a Ø30 × 3 boss raised from a 20 × 20 × 6 block for a rim; asking for the whole
    height instead listed the Ø68 disc under a hub, or one with a chamfered edge, as a boss (Codex
    reviews r22g and r22h). (b) does not tell the disc under a hub from the boss on the block: each is
    the widest cylinder, with something narrower on one end, and ends on an end plane of the part.
    What differs is which of the two is the part's body, and (c) says the larger one."""
    along = pts @ m["axis"]                      # the frame of s0 and s1: `foot` is square to the axis
    radial = np.linalg.norm(pts - m["foot"] - np.outer(along, m["axis"]), axis=1)
    r = m["radius"]
    if float(radial.max()) > r + TOL:
        return False

    def starts_at(end: float, plane: float) -> bool:
        gap = abs(plane - end)
        on = radial[np.abs(along - plane) <= TOL]
        return gap <= TOL or (on.size > 0 and float(on.max()) >= r - gap - TOL)

    if not (starts_at(m["s0"], float(along.min())) or starts_at(m["s1"], float(along.max()))):
        return False
    return math.pi * r * r * (m["s1"] - m["s0"]) >= volume / 2


def recognise(solid: cq.Shape) -> dict:
    """Round holes and bosses of a solid, the ring-shaped recesses around a hub, and the bolt
    patterns its holes form."""
    cyls, planes = _faces(solid)
    feats = _merge(cyls, solid=solid)
    holes, bosses, recesses = [], [], []
    pts = None  # the solid's mesh corners: made once, and only for a part with an outward cylinder
    volume = float(solid.Volume())
    for m in feats:
        a = m["axis"]
        ends = []
        eps = max(0.05, 0.02 * (m["s1"] - m["s0"]))
        for s, step in ((m["s0"], -eps), (m["s1"], eps)):
            # close to the end as well as at eps: one point alone steps over a thin web
            ends.append([m["foot"] + a * (s + math.copysign(e, step)) for e in (*(0.005 * k for k in range(1, 11)), eps)])
        d = {"diameter": 2 * m["radius"], "axis": a.tolist(), "depth": m["s1"] - m["s0"],
             "center": (m["foot"] + a * (m["s0"] + m["s1"]) / 2).tolist(), "_foot": m["foot"], "_s": (m["s0"], m["s1"]), "_axis": a}
        if m["hole"] and _ring(solid, m):
            recesses.append(d)
        elif m["hole"]:
            # past each end of the hole, on its axis: empty space means the hole is open there
            d["open"] = [all(_state(solid, p) == TopAbs_OUT for p in pts) for pts in ends]
            d["through"] = all(d["open"])
            holes.append(d)
        else:
            if pts is None:
                pts = np.array([[p.x, p.y, p.z] for p in solid.tessellate(0.05, 0.3)[0]])
            if not _rim(pts, m, volume):
                bosses.append(d)
    patterns = _patterns(holes, planes, solid)
    bb = solid.BoundingBox()
    return {"bbox": {"min": [bb.xmin, bb.ymin, bb.zmin], "max": [bb.xmax, bb.ymax, bb.zmax],
                     "size": [bb.xlen, bb.ylen, bb.zlen]},
            "volume_mm3": float(solid.Volume()), "faces": len(solid.Faces()),
            "holes": holes, "bosses": bosses, "recesses": recesses, "patterns": patterns, "_planes": planes}


def _basis(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two unit vectors spanning the plane normal to w, with u as close to global X (or Y) as it can be."""
    ref = np.array([1.0, 0.0, 0.0]) if abs(w[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = ref - w * float(ref @ w)
    u /= np.linalg.norm(u)
    return u, np.cross(w, u)


def _describe(pts: np.ndarray, d: float) -> tuple[str, dict]:
    n = len(pts)
    c = pts.mean(axis=0)
    r = np.linalg.norm(pts - c, axis=1)
    if n == 2:
        return "pair", {"spacing": float(np.linalg.norm(pts[0] - pts[1]))}
    if n == 4 and np.ptp(r) < TOL:
        # equal diagonals and four corners at one radius: a rectangle; its sides are the two shortest distances
        dist = sorted(float(np.linalg.norm(pts[i] - pts[j])) for i in range(4) for j in range(i + 1, 4))
        a, b = dist[0], dist[2]
        if abs(math.hypot(a, b) - dist[5]) < 2 * TOL:
            return ("square" if abs(a - b) < TOL else "rectangle"), {"a": a, "b": b}
    if n >= 3 and np.ptp(r) < TOL:
        return "circle", {"pcd": float(2 * r.mean())}
    return "group", {}


def _patterns(holes: list[dict], planes: list[dict], solid: cq.Shape) -> list[dict]:
    """Holes of one diameter along one axis, grouped; each with the face they open onto."""
    groups: list[list[int]] = []
    for i, h in enumerate(holes):
        for g in groups:
            k = holes[g[0]]
            if abs(k["diameter"] - h["diameter"]) < TOL and abs(float(k["_axis"] @ h["_axis"])) > 1 - 1e-9:
                g.append(i)
                break
        else:
            groups.append([i])
    out = []
    for g in groups:
        if len(g) < 2:
            continue
        hs = [holes[i] for i in g]
        a = hs[0]["_axis"]
        # the face the holes open onto: the end (lowest or highest along the axis) where all are open
        side = None
        for end, sign in ((1, 1.0), (0, -1.0)):
            if all(h["open"][end] for h in hs):
                level = [h["_s"][end] for h in hs]
                if np.ptp(level) < TOL:
                    area = sum(p["area"] for p in planes if abs(float(p["normal"] @ a) - sign) < 1e-6
                               and abs(float(p["point"] @ a) - level[0]) < TOL)
                    if side is None or area > side[2]:
                        side = (sign, float(level[0]), area)
        if side is None:
            continue  # holes that open at different heights don't share a mounting face
        w = a * side[0]
        u, v = _basis(w)
        P2 = np.array([[float(h["_foot"] @ u), float(h["_foot"] @ v)] for h in hs])
        kind, dims = _describe(P2, hs[0]["diameter"])
        d = hs[0]["diameter"]
        text = {"pair": lambda: f"2 × Ø{d:.4g} holes {dims['spacing']:.4g} mm apart",
                "square": lambda: f"4 × Ø{d:.4g} holes on a {dims['a']:.4g} mm square",
                "rectangle": lambda: f"4 × Ø{d:.4g} holes on a {dims['a']:.4g} × {dims['b']:.4g} mm rectangle",
                "circle": lambda: f"{len(hs)} × Ø{d:.4g} holes on a Ø{dims['pcd']:.4g} mm circle",
                "group": lambda: f"{len(hs)} × Ø{d:.4g} holes"}[kind]()
        out.append({"holes": g, "count": len(g), "diameter": d, "kind": kind, **dims, "description": text,
                    "normal": w.tolist(), "level": side[1] * side[0], "through": all(h["through"] for h in hs),
                    "depth": min(h["depth"] for h in hs), "_w": w, "_u": u, "_v": v, "_P2": P2,
                    "_plane": side[1]})
    out.sort(key=lambda p: (-p["count"], -p["diameter"]))
    return out


# ----------------------------------------------------------------------------- the adapter
def screw_for(diameter: float) -> tuple[str | None, str]:
    """Which metric screw a hole of this diameter is for, and why: a tap-drill size, a thread
    modelled at its nominal diameter, or an ISO 273 clearance hole. (None, reason) when it
    matches none of them."""
    for m in SCREWS:
        if m.lower() in METRIC_TAP and abs(METRIC_TAP[m.lower()] - diameter) < 0.06:
            return m, f"Ø{diameter:.4g} is the tap-drill size for {m}, so the part's holes are taken as tapped {m}"
    for m in SCREWS:
        if abs(ISO_COARSE[m]["d"] - diameter) < 0.06:
            return m, f"Ø{diameter:.4g} is the nominal diameter of {m}, so the part's holes are taken as tapped {m}"
    for m in SCREWS:
        if min(abs(c - diameter) for c in fasteners.CLEARANCE[m]) < 0.06:
            return m, f"Ø{diameter:.4g} is an ISO 273 clearance hole for {m}, so the part is taken as bolted through with {m}"
    return None, f"Ø{diameter:.4g} matches no standard metric tap-drill or clearance size"


def adapter(solid: cq.Shape, rec: dict, pattern: int = 0, thickness: float = 5.0, margin: float | None = None,
            screw: str | None = None, material: str = "petg") -> dict:
    """A plate that bolts to pattern `pattern` of the recognised part. Returns {spec, placement,
    screw, notes, checks, ...}; `spec` is a FORGE custom-part spec in the plate's own frame."""
    if not rec["patterns"]:
        raise DesignError("No bolt pattern was found: the part needs at least two round holes of one size, "
                          "on one axis, that open onto the same flat face.")
    if not 0 <= pattern < len(rec["patterns"]):
        raise DesignError(f"The part has {len(rec['patterns'])} bolt pattern(s); there is no pattern {pattern + 1}.")
    if not 1.0 <= thickness <= 50.0:
        raise DesignError("Plate thickness must be between 1 and 50 mm.")
    pat = rec["patterns"][pattern]
    w, u, v, P2 = pat["_w"], pat["_u"], pat["_v"], pat["_P2"]
    notes = []
    size, why = screw_for(pat["diameter"])
    if screw:
        size = screw.upper()
        if size not in fasteners.CLEARANCE:
            raise DesignError(f"Unknown screw size '{screw}'.")
        why = f"{size} as requested"
    if size:
        hole_d = fasteners.clearance_hole(size, "medium")
        notes.append(f"{why[0].upper() + why[1:]}; the plate gets Ø{hole_d:g} clearance holes (ISO 273 medium).")
    else:
        hole_d = pat["diameter"]
        notes.append(f"{why[0].upper() + why[1:]}; the plate's holes are made the same diameter.")

    # a boss that sticks out of the mounting face around the pattern (a motor's pilot, a shaft) needs an opening
    plane = pat["_plane"] * float(np.sign(pat["_w"] @ rec["holes"][pat["holes"][0]]["_axis"]))  # level along w
    openings = []
    for b in rec["bosses"]:
        if abs(abs(float(b["_axis"] @ w)) - 1) > 1e-9:
            continue
        s = sorted(float(x) * float(np.sign(b["_axis"] @ w)) for x in b["_s"])  # extent along w
        if s[1] > plane + 1e-6:  # reaches beyond the mounting face
            c2 = np.array([float(b["_foot"] @ u), float(b["_foot"] @ v)])
            openings.append({"xy": c2, "diameter": b["diameter"], "height": s[1] - plane})
    # nested bosses on one axis (a shaft through a pilot): one opening for the widest
    keep: list[dict] = []
    for o in sorted(openings, key=lambda o: -o["diameter"]):
        if not any(np.linalg.norm(o["xy"] - k["xy"]) < k["diameter"] / 2 for k in keep):
            keep.append(o)
    opening_clear = 0.3
    lo = np.minimum(P2.min(axis=0) - hole_d / 2, np.array([np.inf, np.inf]))
    hi = P2.max(axis=0) + hole_d / 2
    for o in keep:
        r = o["diameter"] / 2 + opening_clear / 2
        lo, hi = np.minimum(lo, o["xy"] - r), np.maximum(hi, o["xy"] + r)
    m = margin if margin is not None else max(1.5 * hole_d, 5.0)
    lo, hi = lo - m, hi + m
    centre = (lo + hi) / 2
    # made in whole tenths of a millimetre, rounded up so that no margin shrinks: the size FORGE says is the
    # size it builds (a 67.969 mm plate beside a 68.0 mm part read as a mistake). The holes stay where they are.
    L, W = (math.ceil(round(float(x) * 10, 6)) / 10 for x in hi - lo)

    spec = default_spec("custom")
    spec["name"] = "Adapter plate"
    spec["material"] = material
    spec["params"].update(base_shape="box", length=round(L, 3), width=round(W, 3), height=float(thickness))
    # positions at full precision: rounding them to 0.1 µm showed up as 0.00005 mm of misalignment
    feats = [{"op": "hole", "x": round(float(p[0] - centre[0]), 9), "y": round(float(p[1] - centre[1]), 9),
              "diameter": hole_d, "depth": 0} for p in P2]
    for o in keep:
        feats.append({"op": "hole", "x": round(float(o["xy"][0] - centre[0]), 9), "y": round(float(o["xy"][1] - centre[1]), 9),
                      "diameter": round(o["diameter"] + opening_clear, 3), "depth": 0})
        notes.append(f"A Ø{o['diameter']:.4g} boss stands {o['height']:.4g} mm out of the mounting face; the plate has a "
                     f"Ø{o['diameter'] + opening_clear:.4g} opening for it"
                     + (", and is thinner than the boss is tall." if o["height"] > thickness + 1e-9 else "."))
    spec["features"] = feats

    # the plate's frame in the part's coordinates: origin on the mounting face, z out of it
    origin = u * centre[0] + v * centre[1] + w * plane
    placement = {"origin": origin.tolist(), "x": u.tolist(), "y": v.tolist(), "z": w.tolist()}
    checks = verify(solid, spec, placement, pat, rec, hole_d)
    return {"spec": spec, "placement": placement, "pattern": pattern, "screw": size, "hole_diameter": hole_d,
            "plate": {"length": round(L, 3), "width": round(W, 3), "thickness": thickness}, "openings": len(keep), "notes": notes,
            "checks": checks}


def _trsf(placement: dict, inverse: bool = False) -> gp_Trsf:
    o, x, z = placement["origin"], placement["x"], placement["z"]
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(gp_Pnt(*o), gp_Dir(*z), gp_Dir(*x)))  # part coordinates → plate coordinates
    return t if inverse else t.Inverted()


def verify(solid: cq.Shape, spec: dict, placement: dict, pat: dict, rec: dict, hole_d: float) -> dict:
    """Build the plate, put it on the part, and measure: no overlap, touching, every hole in line."""
    _, comps = build_components(spec)
    placed = comps[0].shape.moved(cq.Location(_trsf(placement)))
    pair = [Component("Imported part", solid), Component("Adapter plate", placed)]
    inter = assembly.interference(pair)
    mates = [Mate("contact", "Adapter plate", "Imported part", "Plate seated on the part's mounting face"),
             Mate("coaxial", "Adapter plate", "Imported part", f"Plate holes in line with the part's {pat['count']} holes",
                  hole_d / 2, pat["diameter"] / 2)]
    measured = assembly.verify_mates(pair, mates)
    # the coaxial mate above reports the best pair; check every hole pair explicitly
    plate_axes = [c for c in assembly.cylinders(placed) if abs(c["radius"] - hole_d / 2) < 1e-3]
    worst = 0.0
    for i in pat["holes"]:
        h = rec["holes"][i]
        part_axis = {"origin": np.array(h["center"]), "axis": h["_axis"]}
        worst = max(worst, min((assembly.axis_offset(part_axis, c)[0] for c in plate_axes), default=math.inf))
    return {"overlap_mm3": sum(c["volume_mm3"] for c in inter["clashes"]), "unverified": len(inter["unverified"]),
            "touching": bool(measured[0]["ok"]), "gap_mm": measured[0]["measured"]["distance_mm"],
            "holes_checked": len(pat["holes"]), "worst_axis_offset_mm": worst,
            "ok": not inter["clashes"] and not inter["unverified"] and measured[0]["ok"] and worst < 1e-6}


# ----------------------------------------------------------------------------- entry point
def _public(d: Any) -> Any:
    """Drop the private (underscore) working fields and numpy types before returning JSON."""
    if isinstance(d, dict):
        return {k: _public(v) for k, v in d.items() if not k.startswith("_")}
    if isinstance(d, (list, tuple)):
        return [_public(v) for v in d]
    if isinstance(d, (np.floating, np.integer)):
        return d.item()
    if isinstance(d, np.ndarray):
        return d.tolist()
    return d


def import_step(data: bytes, options: dict | None = None) -> dict:
    """Read a STEP file, recognise the part, and (when it has a bolt pattern) design the plate.

    options: {pattern?: index, thickness?: mm, margin?: mm, screw?: "m3", material?: id}.
    Returns {file, part: {bbox, volume, faces, holes, bosses, recesses, patterns}, adapter | None,
    reference: the part as a mesh in the plate's frame (or its own, without a plate), notes}."""
    o = options or {}
    solid, info = load_step(data)
    rec = recognise(solid)
    notes = []
    if info["solids"] > 1:
        notes.append(f"The file has {info['solids']} solid bodies; the largest ({info['volumes_mm3'][0] / 1000:.1f} cm³) "
                     "is used as the part.")
    ad = None
    reason = None
    try:
        ad = adapter(solid, rec, int(o.get("pattern", 0)), float(o.get("thickness", 5.0)), o.get("margin"),
                     o.get("screw"), o.get("material", "petg"))
    except DesignError as e:
        if rec["patterns"] and ("pattern" in o or "thickness" in o or "screw" in o):
            raise
        reason = str(e)
    ref = solid.moved(cq.Location(_trsf(ad["placement"], inverse=True))) if ad else solid
    verts, tris = ref.tessellate(0.05, 0.3)
    return {"file": info,
            "part": _public({k: v for k, v in rec.items()}),
            "adapter": _public(ad), "no_adapter_reason": reason,
            "reference": {"positions": _b64(np.array([[p.x, p.y, p.z] for p in verts], dtype=np.float32)),
                          "indices": _b64(np.array(tris, dtype=np.uint32)), "count": len(verts)},
            "notes": notes + (ad["notes"] if ad else [])}
