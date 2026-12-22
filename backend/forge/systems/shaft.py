"""Shaft and bearings of a system's output shaft: two calculated checks, run after the build (they need the build's
measured geometry and the forces `strength` derives).

- **Shaft.** The shaft is a beam on its two bearings (`strength._shaft_bearings`, the lever rule `strength.beam_shares`).
  The tooth force (tangential F_t = T / r and radial F_r = F_t tan α, `strength.tooth_force`) and, on a gripper, the
  finger's force sit where the build puts them. Every stretch of the measured shaft (a groove or shoulder is one) is
  checked: bending on the section's own centroid and inertia, torsion where the torque goes, σ = √(σ_b² + 3 τ²), safety
  factor = yield / σ for the worst. Torsion is solved only for the shapes that have a solution here (a round, a hollow
  round, a round with one flat); a stretch of any other shape that carries torque leaves the check "unknown".
- **Bearing.** Each bearing's radial load against its own basic static load rating C0 (the library's, with its source):
  the lowest known C0 / P0 decides; a bearing with no rating leaves the check "unknown", a known failure is kept.

Loads are the motor's holding torque, times a load factor (default `strength.LOAD_FACTOR`, an assumption, shown as such).
Nothing is checked when a number can't be had: the check says "unknown" and why."""
from __future__ import annotations

import logging
import math
from typing import Any

import cadquery as cq
import numpy as np

from ..materials import MATERIALS, UNSOURCED
from . import plain, strength as st

log = logging.getLogger(__name__)


def _fault(what: str) -> str:
    """An unexpected fault: the detail goes to the server's log, the row says only that the check did not run."""
    log.exception("%s", what)
    return f"{what} (an unexpected fault; it is logged on the server, and nothing is judged)"

SHAFT_SF = 2.0     # safety factor asked of the shaft against yield, with the load factor already in the loads
BEARING_SF = 2.0   # static safety factor asked of the bearing: C0 / (load factor × radial load)
KT_FLAT = 2.0      # stress-concentration factor on a stretch with a flat. ASSUMED, not from a chart: where a ground flat
                   # runs out the corner's radius is not known, and no chart FORGE has read covers a D-cut
SHAFT_FORMULA = ("at each stretch: σ_b = max |κ_u v − κ_v u| with κ = I^-1 M (the section's own inertia; = 32 M / (π d³) for a "
                 "round one);  τ = 2 T / (π r³) round, 2 T r_o / (π (r_o⁴ − r_i⁴)) hollow round, solved for a round with one flat "
                 "(Prandtl: ∇²φ = −2, τ / T = max |∇φ| / 2∫φ dA);  σ = K_t √(σ_b² + 3 (τ_torsion + τ_V)²), K_t = 2 on a stretch with a flat (assumed) and 1 elsewhere, with τ_V = (3/2) V/A round, (2 + (1−k²)/(1+k²)) V/A hollow with k = r_i/r_o, 2V/A flat (both shear maxima added: conservative);  safety factor = yield / σ, the worst "
                 "stretch. M from the lever rule on the two bearings, at the load factor; T = F_t r (gearbox) or 0 (gripper)")
BEARING_ASSUMES = ("The verdict assumes the bearing is an SKF 625-2Z, or one with an equal or higher basic static load "
                   "rating: the library's 625 is a size, and the rating is that model's")
BEARING_FORMULA = ("s0_i = C0_i / P0_i for each bearing i, P0_i = load factor × its radial load (lever rule); the "
                   "lowest known s0_i decides; a bearing with no C0 on record leaves the check not checked, unless a "
                   "known s0_i is already under 1 (then fail)")


def von_mises(moment_nmm: float, torque_nmm: float, d_mm: float) -> tuple[float, float, float]:
    """(σ_b, τ, σ) in MPa of a round section of diameter d under bending moment and torque, N·mm."""
    sb = 32.0 * moment_nmm / (math.pi * d_mm ** 3)
    tau = 16.0 * torque_nmm / (math.pi * d_mm ** 3)
    return sb, tau, math.sqrt(sb * sb + 3.0 * tau * tau)


def _unknown(cid: str, title: str, why: str, **more: Any) -> dict:
    return {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False,
            "detail": "Not checked: " + why, **more}


def static_rating_n(hardware_id: str) -> tuple[float | None, str]:
    """(C0 in N, its source) of a library bearing, None when no maker's page was read for it."""
    from .library import LIBRARY
    item = LIBRARY[hardware_id]
    c0 = item.props.get("static_load_rating_n")
    return (float(c0) if c0 else None), item.source


def _cuts(built, shaft_id: str, extra: list[float]) -> list[float]:
    """The stations along the shaft (mm from its origin): its two ends, every position a face starts or ends at, and
    every load, bearing and torque-entry station. Only exactly equal coordinates are one station: nothing is merged
    or snapped. Two stations a picometre apart (or float noise apart, on a placed shaft) make a stretch of their own;
    a stretch too narrow to slice is evaluated from its neighbours' sections, conservatively (`worst_section`)."""
    fr = st._frame(built, f"{shaft_id}.axis")
    o, z = fr[:3, 3], fr[:3, 2]
    length = float(built.parts[shaft_id].interfaces["axis"].length or 0)
    shape = built.parts[shaft_id].world[0].shape
    return sorted(c for c in {0.0, length, *extra, *face_cuts(shape, o, z)} if 0.0 <= c <= length)


def _intervals(built, shaft_id: str, extra: list[float]) -> list[tuple[float, float]]:
    """The stretches of the shaft: the intervals between consecutive stations (`_cuts`). A groove, shoulder, collar or
    flat is a stretch of its own, however thin."""
    cuts = _cuts(built, shaft_id, extra)
    return list(zip(cuts, cuts[1:]))


def face_cuts(shape, o: np.ndarray, z: np.ndarray) -> set[float]:
    """Where, along the axis (origin `o`, direction `z`), each face of `shape` starts and ends: the lowest and highest
    position of the points of its edges, measured along that axis (not along the world's: a tilted shaft's faces
    are not aligned with the world's boxes)."""
    out: set[float] = set()
    for f in shape.Faces():
        ss = [float((np.array(p.toTuple()) - o) @ z) for e in f.Edges() for p in e.positions(np.linspace(0, 1, 25))]
        if ss:
            out |= {min(ss), max(ss)}
    return out


def _axial_extent(f, o: np.ndarray, z: np.ndarray) -> tuple[float, float]:
    """The lowest and highest position along the axis (origin `o`, direction `z`) of a face's whole surface, its
    interior included (not just its edges): the face moved into the axis's own frame and boxed there."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    t = np.cross(z, [1.0, 0, 0] if abs(z[0]) < 0.9 else [0, 1.0, 0])
    x = t / np.linalg.norm(t)
    r = np.stack([x, np.cross(z, x), z])
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, -r @ o
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    tr = gp_Trsf()
    tr.SetValues(*m[:3].ravel().tolist())
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(BRepBuilderAPI_Transform(f.wrapped, tr, True).Shape(), box, True, False)
    g = box.Get()
    return float(g[2]), float(g[5])


def lateral_spans(shape, o: np.ndarray, z: np.ndarray) -> tuple[list[tuple[float, float, float]], list[tuple[float, float]]]:
    """([(s_lo, s_hi, radius)] of the coaxial cylinder faces, [(s_lo, s_hi)] of the planar flats parallel to the axis),
    each span from the same edge samples `face_cuts` takes its stations from (so a span's ends are exactly stations)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    cyls, flats = [], []
    for f in shape.Faces():
        ss = [float((np.array(p.toTuple()) - o) @ z) for e in f.Edges() for p in e.positions(np.linspace(0, 1, 25))]
        if not ss:
            continue
        kind = f.geomType()
        if kind == "CYLINDER":
            cyl = BRepAdaptor_Surface(f.wrapped).Cylinder()
            ax = cyl.Axis()
            d = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
            p0 = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()]) - o
            if np.linalg.norm(np.cross(d, z)) <= 1e-8 and np.linalg.norm(p0 - (p0 @ z) * z) <= 1e-6:
                cyls.append((min(ss), max(ss), float(cyl.Radius())))
        elif kind == "PLANE" and abs(float(np.array(f.normalAt().toTuple()) @ z)) <= 1e-8:
            flats.append((min(ss), max(ss)))
    return cyls, flats


def face_section(spans, lo: float, hi: float) -> dict | None:
    """The section of a stretch known from the faces that cover it all (no slice needed): one coaxial cylinder is a
    round, two are a hollow round; {} when no face covers it at all (a step: its neighbours bound it); None when a face
    covers it but they do not give a section (a flat over it, or three cylinders): the section is then unknown and the
    neighbours may not stand in for it."""
    cyls, flats = spans
    if any(a <= lo and b >= hi for a, b in flats):
        return None
    radii: list[float] = []
    for r in sorted(r for a, b, r in cyls if a <= lo and b >= hi):
        if not radii or r - radii[-1] > 1e-9 * max(r, 1.0):          # two faces of one radius are one surface (a split cylinder)
            radii.append(r)
    if not radii:
        return {}                                          # no face covers it: a step between two sections, nothing of its own
    if len(radii) == 1:
        r, fam, geo, area = radii[0], "round", {"r": radii[0]}, math.pi * radii[0] ** 2
        ro, i0 = r, math.pi * r ** 4 / 4
    elif len(radii) == 2:
        ri, ro = radii
        fam, geo, area, i0 = "hollow", {"ro": ro, "ri": ri}, math.pi * (ro ** 2 - ri ** 2), math.pi * (ro ** 4 - ri ** 4) / 4
    else:
        return None
    if not area > 0 or not i0 > 0:
        return None
    t = np.linspace(0, 2 * np.pi, 360, endpoint=False)
    return {"area": area, "iten": np.diag([i0, i0]), "boundary": ro * np.stack([np.cos(t), np.sin(t)], axis=1),
            "equivalent_d": math.sqrt(4 * area / math.pi), "family": fam, "geo": geo}


def unsupported_faces(shape, o: np.ndarray, z: np.ndarray) -> list[dict]:
    """What lies outside the family the check has a number for: a stepped shaft whose lateral faces are all cylinders
    coaxial with the shaft's axis (outside and bore) or planar flats parallel to it, steps and ends square to it, in
    one solid with one shell. Each such thing is listed with its type and the axial stretch [s_lo, s_hi] mm it covers,
    taken from the whole surface of the face (interior included). Anything else is listed: a cone, torus, sphere,
    B-spline, a cylinder off the axis, a plane tilted to the axis (a chamfer or fillet is a cone or a torus). More
    than one solid or shell (an enclosed void) is listed for the whole shaft."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    out: list[dict] = []
    if len(shape.Solids()) != 1 or len(shape.Shells()) != 1:
        out.append({"type": "solid", "why": f"the shaft is {len(shape.Solids())} solid(s) with {len(shape.Shells())} shell(s), "
                    "not one solid with one shell (an enclosed void or a separate piece)", "s_lo": -1e9, "s_hi": 1e9})
    for f in shape.Faces():
        kind = f.geomType()
        why = None
        if kind == "PLANE":
            n = np.array(f.normalAt().toTuple())
            along = abs(float(n @ z))
            if 1e-8 < along < 1 - 1e-8:
                why = "a plane tilted to the axis"
        elif kind == "CYLINDER":
            ax = BRepAdaptor_Surface(f.wrapped).Cylinder().Axis()
            d = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
            p0 = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()]) - o
            off = float(np.linalg.norm(p0 - (p0 @ z) * z))
            if np.linalg.norm(np.cross(d, z)) > 1e-8 or off > 1e-6:
                why = "a cylinder that is not coaxial with the shaft"
        else:
            why = f"a {kind.lower()} face (not a plain cylinder or plane)"
        if why:
            lo, hi = _axial_extent(f, o, z)
            out.append({"type": kind.lower(), "why": why, "s_lo": lo, "s_hi": hi})
    return out


def _classify(face) -> tuple[str, dict] | tuple[None, str]:
    """What the section's outline is, read from the solid's own edges: ("round", {r}), ("hollow", {ro, ri}) or
    ("flat", {r, flat}) for a round with one flat (flat: the distance from its axis to the flat); else (None, why)."""
    def arcs(wire):
        edges = wire.Edges()
        circ = [e for e in edges if e.geomType() == "CIRCLE"]
        line = [e for e in edges if e.geomType() == "LINE"]
        if len(circ) + len(line) != len(edges) or not circ:
            return None
        cs = [(np.array(e.arcCenter().toTuple()), e.radius()) for e in circ]
        if any(np.linalg.norm(c - cs[0][0]) > 1e-4 or abs(r - cs[0][1]) > 1e-4 for c, r in cs):
            return None
        return cs[0][0], cs[0][1], line

    outer = arcs(face.outerWire())
    if outer is None:
        return None, "its outline is not a circle or a circle with one flat"
    c, r, lines = outer
    inner = face.innerWires()
    if not lines and not inner:
        return "round", {"r": r}
    if not lines and len(inner) == 1:
        ia = arcs(inner[0])
        if ia and not ia[2] and np.linalg.norm(ia[0] - c) < 1e-4:
            return "hollow", {"ro": r, "ri": ia[1]}
        return None, "its bore is not a circle on the shaft's axis"
    if len(lines) == 1 and not inner:
        a, b = (np.array(p.toTuple()) for p in (lines[0].startPoint(), lines[0].endPoint()))
        t = (b - a) / np.linalg.norm(b - a)
        away = (a - c) - ((a - c) @ t) * t                    # from the axis to the chord, square to it
        d = float(np.linalg.norm(away))
        kept = np.array(face.Center().toTuple()) - a          # which side of the chord the material is on
        if d > 1e-9 and float(kept @ away) > 0:
            return None, "a small cap of a round, on the far side of a flat from the axis"
        return "flat", {"r": r, "flat": d}
    return None, "its outline is not a circle, a hollow circle or a circle with one flat"


def section(built, shaft_id: str, s_mm: float, half_mm: float) -> dict | None:
    """The shaft's cross-section at `s_mm` along its axis, measured on the built solid by a slab of thickness
    `half_mm` that lies wholly inside one stretch of it (so that it cannot see the stock beside a groove): area, the
    inertia tensor about the centroid in the shaft frame's x, y (Iten = [[∫v², −∫uv], [−∫uv, ∫u²]]), the boundary's
    points from the centroid, and what shape the outline is (`_classify`)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    fr = st._frame(built, f"{shaft_id}.axis")
    o, z, x = fr[:3, 3], fr[:3, 2], fr[:3, 0]
    y = np.cross(z, x)
    plane = cq.Plane(origin=tuple(o + (s_mm - half_mm / 2) * z), xDir=tuple(x), normal=tuple(z))
    cut = built.parts[shaft_id].world[0].shape.intersect(cq.Workplane(plane).rect(400, 400).extrude(half_mm).val())
    faces = [f for f in cut.Faces()
             if abs(abs(f.normalAt().x * z[0] + f.normalAt().y * z[1] + f.normalAt().z * z[2]) - 1) < 1e-6]
    if not faces:
        return None
    low = min(float((np.array(f.Center().toTuple()) - o) @ z) for f in faces)
    faces = [f for f in faces if float((np.array(f.Center().toTuple()) - o) @ z) < low + half_mm / 4]    # one end of the slab
    if len(faces) > 1:                                    # a core and a ring, say: not one supported region
        return {"family": None, "geo": f"its slice splits into {len(faces)} separate regions (an enclosed void in the stretch)"}
    face = faces[0]
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face.wrapped, props)
    area = props.Mass()
    if area <= 0:
        return None
    c = props.CentreOfMass()
    cen = np.array([c.X(), c.Y(), c.Z()])
    mi = props.MatrixOfInertia()
    M = np.array([[mi.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    S = np.trace(M) / 2 * np.eye(3) - M                      # ∫ r rᵀ dA about the centroid
    E = np.stack([x, y], axis=1)
    Sm = E.T @ S @ E
    pts = []
    for w in face.Wires():
        for e in w.Edges():
            pts += [p.toTuple() for p in e.positions(np.linspace(0, 1, 60))]
    arcs = []                                              # the circular edges, exactly: (centre u, centre v, radius, start angle, signed sweep)
    for w in face.Wires():
        for e in w.Edges():
            if e.geomType() != "CIRCLE":
                continue
            ce = ((np.array(e.arcCenter().toTuple()) - cen) @ E)
            q = [(np.array(pp.toTuple()) - np.array(e.arcCenter().toTuple())) @ E for pp in e.positions([0.0, 0.5, 1.0])]
            a0, am, a1 = (math.atan2(v[1], v[0]) for v in q)
            if np.linalg.norm(q[0] - q[2]) < 1e-9:
                sweep = 2 * math.pi                        # a whole circle
            else:
                ccw = (am - a0) % (2 * math.pi) < (a1 - a0) % (2 * math.pi)
                sweep = (a1 - a0) % (2 * math.pi) if ccw else -((a0 - a1) % (2 * math.pi))
            arcs.append((float(ce[0]), float(ce[1]), float(e.radius()), a0, sweep))
    family, geo = _classify(face)
    return {"arcs": arcs, "area": area, "iten": np.array([[Sm[1, 1], -Sm[0, 1]], [-Sm[0, 1], Sm[0, 0]]]),
            "boundary": (np.array(pts) - cen) @ E, "equivalent_d": math.sqrt(4 * area / math.pi),
            "family": family, "geo": geo}


def bending_stress(sec: dict, m_uv: np.ndarray) -> float:
    """The largest |σ| in MPa on the section's boundary under a moment (components about u, v; N·mm):
    κ = Iten⁻¹ m;  σ(u, v) = κ_u v − κ_v u. The true section: its centroid, principal axes and the loaded direction."""
    if not np.any(m_uv):
        return 0.0
    k = np.linalg.solve(sec["iten"], m_uv)
    u, v = sec["boundary"][:, 0], sec["boundary"][:, 1]
    best = float(np.abs(k[0] * v - k[1] * u).max())
    h = math.hypot(k[0], k[1])
    if h > 0:                                          # the exact extremes on each circular edge, where they fall inside its arc
        phi = math.atan2(k[1], k[0])
        for cu, cv, r, a0, sweep in sec.get("arcs", ()):
            for th in (phi + math.pi / 2, phi - math.pi / 2):
                inside = ((th - a0) % (2 * math.pi) <= sweep) if sweep > 0 else ((a0 - th) % (2 * math.pi) <= -sweep)
                if inside or abs(sweep) >= 2 * math.pi - 1e-12:
                    best = max(best, abs(k[0] * (cv + r * math.sin(th)) - k[1] * (cu + r * math.cos(th))))
    return best


def _moment_uv(built, shaft_id: str, items: list[tuple[float, np.ndarray]], at: float) -> np.ndarray:
    """Moment at `at` of the radial forces (s_i, world vector on the shaft) on its low-s side, in the shaft frame's
    (x, y): Σ (at − s_i) ẑ × F_i. Its sign does not matter: the stress is taken at both extremes."""
    fr = st._frame(built, f"{shaft_id}.axis")
    z, x = fr[:3, 2], fr[:3, 0]
    y = np.cross(z, x)
    arms = [(at - s) * np.cross(z, f) for s, f in items if s <= at]
    m = np.array([math.fsum(a[k] for a in arms) for k in range(3)])      # summed exactly, then rounded once
    return np.array([m @ x, m @ y])


# ------------------------------------------------------------------------------------ torsion
SUPPORTED = ("A number is given only for a stepped shaft whose lateral faces are coaxial cylinders (outside and bore) and "
             "planar flats parallel to the axis, with steps and ends square to the axis, and, where torque goes, a "
             "round, a hollow round or a round with one flat; a chamfer, fillet, cone, groove with a rounded bottom, "
             "sphere, cross hole or any other face in a stretch that carries bending or torque leaves the check not checked.")
MIN_STRETCH_MM = 5e-4        # a stretch narrower than this (0.5 µm) is not sectioned: the kernel's slice is not reliable there
def shear_factor(sec: dict) -> float:
    """Peak transverse shear traction in units of V / A (V the shear force, A the section's area), an upper bound for
    elastic Saint-Venant (Poisson's ratio taken at its least, 0, which gives the largest): a solid round 3/2 (the exact
    centre value is (3 − q) / 2 with q = ν / (1 + ν), at most 3/2; Jourawski's 4/3 is the average over the neutral
    axis, not the peak); a hollow round 2 + (1 − k²) / (1 + k²) with k = r_i / r_o (the value at the bore on the
    neutral axis, from the same solution). Both circular formulas are Saint-Venant's solution for the shear of a circular
    section in bending (Timoshenko & Goodier, Theory of Elasticity). A round with one flat: 2, numerically supported
    (another script's Saint-Venant finite-element solutions at flat depths sampled from 0.5 to 0.98 radius gave peaks of
    1.56 to 1.76), not proven."""
    fam, geo = sec["family"], sec["geo"]
    if fam == "round":
        return 1.5
    if fam == "hollow":
        k2 = (geo["ri"] / geo["ro"]) ** 2
        return 2.0 + (1.0 - k2) / (1.0 + k2)
    return 2.0


FLAT_RANGE = (0.5, 0.98)     # the solved section: a round of radius 1 cut by a flat this far (in radii) from its axis


def flat_torsion_k(f: float, cells: int = 320) -> float:
    """τ_max / T for a round of radius 1 with one flat at distance f from its axis (0.5 ≤ f < 0.98; f ≥ 1 is the full
    round), by Saint-Venant torsion solved on the section's own boundary. Prandtl's stress function φ: ∇²φ = −2 in
    the section, φ = 0 on its edge; T = 2 ∫ φ dA and τ_max = max |∇φ| at the same twist, so τ_max / T = max |∇φ| / (2 ∫ φ dA).
    Five-point finite differences with the grid's distance to the true circle and flat entering each equation next to
    the edge (Shortley–Weller), so the edge is not a staircase; |∇φ| at the edge from φ at 2h and 4h in from it
    (φ ≈ a s + b s²). The peak is on the flat or on the arc, whichever is larger. `cells` is the grid across the
    diameter. The answer's convergence with `cells` and its value for the round (f ≥ 1: 2 / π) are in the tests."""
    from scipy import sparse
    from scipy.interpolate import RegularGridInterpolator
    from scipy.sparse.linalg import spsolve

    n, h = cells, 2.0 / cells
    xx, yy = -1 + (np.arange(n) + 0.412) * h, -1 + (np.arange(n) + 0.312) * h     # off the axes, so no node sits on the edge
    x, y = np.meshgrid(xx, yy, indexing="ij")
    top = min(f, 1.0)
    mask = (x * x + y * y < 1) & (y < top)
    ids = -np.ones(mask.shape, int)
    ids[mask] = np.arange(int(mask.sum()))
    i, j = np.nonzero(mask)
    x0, y0 = x[mask], y[mask]
    diag = np.zeros(len(i))
    rows, cols, vals = [], [], []
    for di, dj, c0, lim_plus, lim_minus in (
            (1, 0, x0, np.sqrt(1 - y0 * y0), -np.sqrt(1 - y0 * y0)),
            (0, 1, y0, np.minimum(top, np.sqrt(np.maximum(1 - x0 * x0, 0))), -np.sqrt(np.maximum(1 - x0 * x0, 0)))):
        plus, minus = np.minimum(h, lim_plus - c0), np.minimum(h, c0 - lim_minus)
        diag -= 2 / (plus * minus)
        for sign, step in ((1, plus), (-1, minus)):
            nei = ids[np.clip(i + sign * di, 0, n - 1), np.clip(j + sign * dj, 0, n - 1)]
            keep = (step >= h) & (nei >= 0)
            rows.extend(ids[mask][keep])
            cols.extend(nei[keep])
            vals.extend((2 / (step * (plus + minus)))[keep])
    a = sparse.coo_matrix((vals, (rows, cols)), shape=(len(i), len(i))).tocsc() + sparse.diags(diag, format="csc")
    phi = np.zeros(mask.shape)
    phi[mask] = spsolve(a, -2 * np.ones(len(i)))
    interp = RegularGridInterpolator((xx, yy), phi)

    def edge(p: np.ndarray, d: np.ndarray) -> float:
        g = (4 * interp(p + 2 * h * d) - interp(p + 4 * h * d)) / (4 * h)
        keep = np.ones(len(g), bool)
        keep[: int(6 * h / np.linalg.norm(p[1] - p[0]))] = False       # the corners, where the two edges meet
        keep[len(g) - int(6 * h / np.linalg.norm(p[1] - p[0])):] = False
        return float(g[keep].max())

    if f >= 1:
        t = np.linspace(0, 2 * np.pi, 4000, endpoint=False)
        p = np.stack([np.cos(t), np.sin(t)], axis=1)
        g = float(((4 * interp(p - 2 * h * p) - interp(p - 4 * h * p)) / (4 * h)).max())
    else:
        a0 = np.arcsin(f)
        t = np.linspace(np.pi - a0, 2 * np.pi + a0, 4000)
        arc = np.stack([np.cos(t), np.sin(t)], axis=1)
        half = np.sqrt(1 - f * f)
        chord = np.stack([np.linspace(-half, half, 2000), np.full(2000, f)], axis=1)
        g = max(edge(arc, -arc), edge(chord, np.array([0.0, -1.0])))
    return g / (2 * phi.sum() * h * h)


_K_MEMO: dict = {}


def torsion_tau(sec: dict, torque_nmm: float) -> tuple[float | None, str]:
    """(largest shear stress in MPa under `torque_nmm`, how it was got) for a section of a shape that has a solution
    here, else (None, why). Round: τ = 2 T / (π r³); hollow round: τ = 2 T r_o / (π (r_o⁴ − r_i⁴)) (both exact);
    a round with one flat (0.5 to 1 radius from the axis): solved, `flat_torsion_k`."""
    fam, geo = sec["family"], sec["geo"]
    if fam == "round":
        return 2 * torque_nmm / (math.pi * geo["r"] ** 3), "round (closed form)"
    if fam == "hollow":
        return 2 * torque_nmm * geo["ro"] / (math.pi * (geo["ro"] ** 4 - geo["ri"] ** 4)), "hollow round (closed form)"
    if fam == "flat":
        f = geo["flat"] / geo["r"]
        if not FLAT_RANGE[0] <= f < FLAT_RANGE[1]:
            return None, f"a round with a flat {f:.2f} radii from its axis (the solved range is {FLAT_RANGE[0]} to {FLAT_RANGE[1]})"
        key = round(f, 4)
        if key not in _K_MEMO:
            _K_MEMO[key] = flat_torsion_k(key)
        return torque_nmm * _K_MEMO[key] / geo["r"] ** 3, "round with one flat (solved)"
    return None, geo


def outline_supported(sec: dict) -> tuple[bool, str]:
    """Whether a section's outline is one the check has a number for, for bending as well as torsion: a round, a hollow
    round, or a round with one flat 0.5 to 0.98 radii from its axis."""
    fam, geo = sec["family"], sec["geo"]
    if fam is None:
        return False, str(geo)
    if fam == "flat" and not FLAT_RANGE[0] <= geo["flat"] / geo["r"] < FLAT_RANGE[1]:
        return False, f"a round with a flat {geo['flat'] / geo['r']:.3f} radii from its axis (the supported range is {FLAT_RANGE[0]} to {FLAT_RANGE[1]})"
    return True, ""


def worst_section(built, d: dict) -> dict | None:
    """Walk the shaft's stretches (the intervals between every station: each change of section, every load, bearing
    and torque entry) for each load case and take the largest von Mises stress. A stretch is measured by a slab wholly
    inside it, at both ends (the bending moment is linear between loads; the shear force and the torque are constant).
    A case: {items: [(s, force on the shaft)], torque: N·mm, from: s the torque enters at, toward: +1 / −1 along s,
    0 for both sides}. A stretch is loaded by its position: it overlaps the span of the case's loads and supports, or
    the directed path of its torque. A loaded stretch the check has no number for goes in "unsolved" (not in the worst).
    A loaded stretch too narrow to slice (any width, down to a picometre) is taken from its nearest measurable
    neighbours on each side, conservatively: the worst bending, the worst torsion shear and the worst transverse shear
    each over those sections, with the largest moment, torque and shear force at either end of the stretch."""
    shaft_id = d["shaft"]
    worst, unsolved = None, []
    fr = st._frame(built, f"{shaft_id}.axis")
    odd = unsupported_faces(built.parts[shaft_id].world[0].shape, fr[:3, 3], fr[:3, 2])
    cases = d["cases"]
    stations = sorted(set(d["extra_s"]) | {c["from"] for c in cases if c["torque"] > 0})
    cuts = _cuts(built, shaft_id, stations)
    ivs = [(lo, hi) for lo, hi in zip(cuts, cuts[1:]) if hi > lo]
    span = {id(c): (min(s_ for s_, _ in c["items"]), max(s_ for s_, _ in c["items"])) for c in cases if c["items"]}
    z_axis = fr[:3, 2]
    spans = lateral_spans(built.parts[shaft_id].world[0].shape, fr[:3, 3], z_axis)

    def shear_n(c, at):                                   # the transverse force on a section just above `at`
        tot = np.zeros(3)
        for s_, f in c["items"]:
            if s_ <= at:
                tot += f - (f @ z_axis) * z_axis
        return float(np.linalg.norm(tot))

    def rng(lo, hi):
        return "the whole shaft" if lo < -1e8 else f"{lo:.6f} to {hi:.6f} mm along the shaft"

    def touching(lo, hi):
        return [f for f in odd if (f["s_lo"] < hi and f["s_hi"] > lo) or (f["s_hi"] == f["s_lo"] and lo <= f["s_lo"] <= hi)]

    def torque_path(c, lo, hi):                           # the stretch overlaps the directed path from the entry station
        return c["torque"] > 0 and (c["toward"] == 0 or (hi > c["from"] if c["toward"] > 0 else lo < c["from"]))

    def is_loaded(lo, hi):
        return any(id(c) in span and hi > span[id(c)][0] and lo < span[id(c)][1] for c in cases) or any(
            torque_path(c, lo, hi) for c in cases)

    def measure(lo, hi, near_hi):                         # a supported section near one end of a stretch, or None
        e = min(0.01, (hi - lo) / 4)
        try:
            sec = section(built, shaft_id, hi - e if near_hi else lo + e, e / 2)
        except Exception:
            return None
        return sec if sec is not None and outline_supported(sec)[0] else None

    for k, (lo, hi) in enumerate(ivs):
        loaded = is_loaded(lo, hi)
        if not loaded:
            continue
        mid = (lo + hi) / 2
        hit = touching(lo, hi)
        if hit:
            f = hit[0]
            unsolved.append({"s_mm": mid, "sigma_b_mpa": 0.0, "kind": "face",
                             "why": f"{f['why']}" + ("" if f["s_lo"] < -1e8 else f", {rng(f['s_lo'], f['s_hi'])}")})
            continue
        if hi - lo < MIN_STRETCH_MM:                      # too narrow to slice: from its neighbours, conservatively
            sides, bad = [], None
            for step in (-1, 1):
                j = k + step
                while 0 <= j < len(ivs) and ivs[j][1] - ivs[j][0] < MIN_STRETCH_MM and not touching(*ivs[j]):
                    j += step                              # past other narrow stretches
                if not 0 <= j < len(ivs):
                    continue                               # the shaft's end: nothing on that side
                if touching(*ivs[j]):
                    bad = f"its neighbour is outside what this check has a number for ({touching(*ivs[j])[0]['why']})"
                    break
                sec = measure(*ivs[j], near_hi=step < 0)
                if sec is None:
                    bad = f"its neighbour at {ivs[j][0]:.12g} to {ivs[j][1]:.12g} mm could not be measured or is outside the supported shapes"
                    break
                sides.append(sec)
            own = face_section(spans, lo, hi)              # what the faces over the stretch itself say it is
            if own is None:
                bad = bad or "faces cover it that do not give its section (a flat over it, say), and a neighbour's section may not stand in for it"
            elif own:
                sides.append(own)                          # its own section, with the neighbours' only lowering the bound
            if bad or not sides:
                unsolved.append({"s_mm": mid, "sigma_b_mpa": 0.0, "kind": "narrow",
                                 "why": f"a stretch {hi - lo:.4g} mm wide ({lo:.12g} to {hi:.12g} mm), under the {MIN_STRETCH_MM * 1000:g} µm "
                                        f"that can be sectioned: {bad or 'no measurable neighbour'}"})
                continue
            sb = tau_t = tau_v = 0.0
            m_max = v_max = t_max = 0.0
            for case in cases:
                ms = [_moment_uv(built, shaft_id, case["items"], x) for x in (lo, hi)]
                v_n = max(shear_n(case, lo), shear_n(case, hi))
                carries = torque_path(case, lo, hi)
                for sec in sides:
                    sb = max(sb, *(bending_stress(sec, m) for m in ms))
                    tau_v = max(tau_v, shear_factor(sec) * v_n / sec["area"])
                    if carries:
                        tq, how = torsion_tau(sec, case["torque"])
                        if tq is None:
                            unsolved.append({"s_mm": mid, "why": how, "sigma_b_mpa": sb})
                        else:
                            tau_t = max(tau_t, tq)
                m_max = max(m_max, *(float(np.linalg.norm(m)) for m in ms))
                v_max = max(v_max, v_n)
                t_max = max(t_max, case["torque"] if carries else 0.0)
            kt = KT_FLAT if any(q["family"] == "flat" for q in sides) else 1.0
            vm = kt * math.sqrt(sb * sb + 3 * (tau_t + tau_v) ** 2)
            if worst is None or vm > worst["von_mises_mpa"]:
                small = min(sides, key=lambda q: q["area"])
                worst = {"kt": kt, "s_mm": mid, "sigma_b_mpa": sb, "tau_mpa": tau_t, "tau_transverse_mpa": tau_v, "shear_n": v_max,
                         "von_mises_mpa": vm, "section": small, "moment_nmm": m_max, "torque_nmm": t_max,
                         "case": f"a stretch {hi - lo:.3g} mm wide, from its neighbours' sections (conservative)",
                         "torsion": "the neighbours' worst"}
            continue
        for near_hi, s_moment in ((False, lo), (True, hi)):
            e = min(0.01, (hi - lo) / 4)
            try:
                sec = section(built, shaft_id, hi - e if near_hi else lo + e, e / 2)
            except Exception:                                  # the kernel failed on the slice: unmeasurable, not fine
                sec = None
            s_probe = hi - e if near_hi else lo + e
            if sec is None:
                unsolved.append({"s_mm": s_probe, "why": f"its section could not be measured (the stretch {lo:.12g} to {hi:.12g} mm)",
                                 "sigma_b_mpa": 0.0, "kind": "section"})
                continue
            ok, why = outline_supported(sec)
            if not ok:                                         # bending as well as torque: the same family for both
                unsolved.append({"s_mm": s_probe, "why": f"{why} (the stretch {lo:.12g} to {hi:.12g} mm)", "sigma_b_mpa": 0.0, "kind": "outline"})
                continue
            for case in cases:
                m = _moment_uv(built, shaft_id, case["items"], s_moment)
                sb = bending_stress(sec, m)
                carries = torque_path(case, lo, hi)
                tau, how = (0.0, "") if not carries else torsion_tau(sec, case["torque"])
                if tau is None:
                    unsolved.append({"s_mm": s_probe, "why": how, "sigma_b_mpa": sb})
                    continue
                v_n = shear_n(case, lo)                        # the transverse force on this stretch (constant along it)
                tau_v = shear_factor(sec) * v_n / sec["area"]
                tau_tot = tau + tau_v                          # both maxima added, whether or not they fall at one point
                kt = KT_FLAT if sec["family"] == "flat" else 1.0     # the flat's run-out and its corners: an assumed factor
                vm = kt * math.sqrt(sb * sb + 3 * tau_tot * tau_tot)
                if worst is None or vm > worst["von_mises_mpa"]:
                    worst = {"kt": kt, "s_mm": s_probe, "sigma_b_mpa": sb, "tau_mpa": tau, "tau_transverse_mpa": tau_v, "shear_n": v_n,
                             "von_mises_mpa": vm, "section": sec,
                             "moment_nmm": float(np.linalg.norm(m)), "torque_nmm": case["torque"] if carries else 0.0,
                             "case": case["name"], "torsion": how}
    if worst is not None:
        worst["unsolved"] = unsolved
    return worst if worst is not None or not unsolved else {"unsolved": unsolved}


def _gearbox(built, lf: float) -> dict:
    ms = st.mesh_statics(built)
    shaft_id, bs = ms["shaft"], ms["bearings"]
    fr = st._frame(built, f"{shaft_id}.axis")
    s_load = float((ms["point_mm"] - fr[:3, 3]) @ fr[:3, 2])
    sa, sb = bs[0]["s_mm"], bs[1]["s_mm"]
    if not sa < s_load < sb:
        raise st.NotDerivable("The gear's tooth force acts outside the two bearings, so the shaft is not a beam between "
                              "them and the check is not derived.")
    values = built.resolved.values
    z_p, z_g = float(values[built.resolved.spec.duty.pinion]["teeth"]), float(values[built.resolved.spec.duty.gear]["teeth"])
    r_gear = ms["pitch_radius_mm"] * z_g / z_p
    t_nmm = lf * ms["f_t"] * r_gear
    # the duty does not say which end of the shaft the output is on: the torque is taken to each end in turn and the worse
    # one decides
    cases = []
    for sense, f in ms["on_gear"].items():
        f = f * lf
        for toward, end in ((1, "front end"), (-1, "back end")):
            cases.append({"items": [(s_load, f)] + [(b["s_mm"], -b["share"] * f) for b in bs], "torque": t_nmm,
                          "from": s_load, "toward": toward,
                          "name": f"motor turning {'one way' if sense > 0 else 'the other way'}, torque to the {end}"})
    return {"shaft": shaft_id, "extra_s": [s_load, sa, sb], "cases": cases,
            "bearings": [{"id": b["id"], "radial_n": abs(b["share"]) * lf * ms["force"]} for b in bs],
            "load": f"tooth force {ms['f_t']:.1f} N tangential + {ms['f_r']:.1f} N radial at {ms['pressure_angle_deg']:g}° "
                    f"(holding torque {ms['torque_nmm'] / 10:.1f} N·cm on the pinion), times {lf:g}, both senses of turning",
            "torque_words": f"T = F_t × r_gear = {ms['f_t']:.1f} × {r_gear:.2f} × {lf:g} N·mm, from the gear to "
                            "either end of the shaft in turn (the duty does not say which is the output), the worse one taken"}


def _gripper(built, lf: float) -> dict:
    gs = st.gripper_statics(built)
    shaft_id, bs = gs["shaft"], gs["bearings"]
    fb = built.resolved.spec.duty.finger_b
    cases = []
    for state in gs["states"]:
        items = [(state["s_gear_mm"], state["on_gear_b"] * lf), (state["s_finger_mm"], state["finger_force"][fb] * lf)]
        items += [(b["s_mm"], -row["force_n"] * lf) for b, row in zip(bs, state["bearings"])]
        cases.append({"items": items, "torque": 0.0, "from": 0.0, "toward": 0,
                      "name": f"{state['kind']}, friction {'toward' if state['s'] > 0 else 'away from'} the fingertips"})
    worst = {b["id"]: max(float(np.linalg.norm(row["force_n"])) * lf for state in gs["states"]
                          for bb, row in zip(bs, state["bearings"]) if bb["id"] == b["id"]) for b in bs}
    extra = [b["s_mm"] for b in bs] + [gs["states"][0]["s_gear_mm"], gs["states"][0]["s_finger_mm"]]
    return {"shaft": shaft_id, "extra_s": extra, "cases": cases,
            "bearings": [{"id": i, "radial_n": n} for i, n in worst.items()],
            "load": f"driven gear's tooth force and the finger's force, worst of {len(gs['states'])} states "
                    f"(holding torque {gs['torque_nmm'] / 10:.1f} N·cm), times {lf:g}",
            "torque_words": "T = 0: the finger is screwed to the gear, so no torque passes through the shaft"}


def checks(built, load_factor: float = st.LOAD_FACTOR) -> list[dict]:
    """The two checks for the system's output shaft: [shaft, bearings]. [] when the duty has no such shaft. Nothing
    here may break building a system: a failure to derive the loads leaves both rows "not checked", a failure in the
    shaft evaluation or in the bearing evaluation leaves that row "not checked" and keeps the other."""
    spec = built.resolved.spec
    duty = spec.duty
    if duty is None or duty.kind not in ("gear_drive", "gripper"):
        return []
    sid, bid = "shaft_stress", "bearing_load"
    t_shaft, t_bear = "Shaft stress", "Bearing load"
    try:
        d = _gearbox(built, load_factor) if duty.kind == "gear_drive" else _gripper(built, load_factor)
    except st.NotDerivable as e:
        return [_unknown(sid, t_shaft, str(e)), _unknown(bid, t_bear, str(e))]
    except Exception:
        why = _fault("the loads could not be derived")
        return [_unknown(sid, t_shaft, why), _unknown(bid, t_bear, why)]
    try:
        shaft_row = _shaft_row(built, d, load_factor)
    except Exception:
        shaft_row = _unknown(sid, t_shaft, _fault("the shaft check failed on this shaft"))
    try:
        bearing_row = _bearing(built, d, load_factor, bid, t_bear)
    except Exception:
        bearing_row = _unknown(bid, t_bear, _fault("the bearing check failed"))
    return [shaft_row, bearing_row]


def _shaft_row(built, d: dict, load_factor: float) -> dict:
    """The shaft-stress row for the loads `d` derived from the build."""
    spec = built.resolved.spec
    sid, t_shaft = "shaft_stress", "Shaft stress"
    out: list[dict] = []
    label = built.parts[d["shaft"]].label
    mat = MATERIALS.get(getattr(spec.part(d["shaft"]), "made_of", None) or "")
    yld = mat.get("yield_mpa") if mat else None
    try:
        w = worst_section(built, d) if yld else None
    except Exception:                                # an unexpected failure is "not checked", never a crash of the build
        return _unknown(sid, t_shaft, _fault("the check failed on this shaft's geometry"))
    src = (mat or {}).get("yield_source") or UNSOURCED
    if not yld:
        out.append(_unknown(sid, t_shaft, f"no yield strength is on record for the material of {label}."))
    elif w is None:
        out.append(_unknown(sid, t_shaft, f"no loaded cross-section of {label} was found."))
    else:
        unsolved = w.get("unsolved", [])
        vm = w.get("von_mises_mpa")
        sf = None if vm is None else (yld / vm if vm > 0 else float("inf"))
        sec = w.get("section")
        if unsolved and (sf is None or sf >= 1):
            whys = list(dict.fromkeys(u["why"] + ("" if "kind" in u else f" at {u['s_mm']:.1f} mm") for u in unsolved))
            at = "; ".join(whys[:3]) + (f"; and {len(whys) - 3} more" if len(whys) > 3 else "")
            known = (f" The worst of what was solved is a safety factor of {sf:.2f} at {w['s_mm']:.1f} mm." if sf is not None else "")
            out.append(_unknown(sid, t_shaft, f"{label} has loaded stretches outside what this check has a number for "
                                f"({at}){' (a shape with no torsion solution here carries torque)' if any('kind' not in u for u in unsolved) else ''}, "
                                f"so the shaft is not judged. {SUPPORTED}{known}"))
        else:
            more = (f" Not solved (outside what this check has a number for): {unsolved[0]['why']}." if unsolved else "")
            out.append({
                "id": sid, "title": t_shaft, "basis": "calculated", "gate": False,
                "status": "fail" if sf < 1 else "pass" if sf >= SHAFT_SF else "warn",
                **(plain.field(plain.factor(f"At its worst section {label} has", sf, SHAFT_SF) + (" Part of it was not solved." if unsolved else ""))
                   if math.isfinite(sf) else {}),
                "detail": (f"Elastic yield screening along {label}, every stretch measured (each change of section, load "
                           f"and bearing), worst case ({w['case']}) at {w['s_mm']:.1f} mm along it: the section there is "
                           f"{sec['area']:.2f} mm² ({sec['equivalent_d']:.2f} mm as a circle). Bending moment "
                           f"{w['moment_nmm']:.0f} N·mm gives {w['sigma_b_mpa']:.1f} MPa at the section's outermost point (its own "
                           f"centroid and loaded direction), torque {w['torque_nmm']:.0f} N·mm gives {w['tau_mpa']:.1f} MPa shear "
                           f"({w['torsion'] or 'none carried here'}), and the transverse force {w['shear_n']:.1f} N through the section gives "
                           f"{w['tau_transverse_mpa']:.1f} MPa shear (peak elastic shear: 3V/2A round, 2V/A·(1 + …) hollow, 2V/A flat); the two shear maxima are added, a "
                           f"conservative combination; von Mises {vm:.1f} MPa"
                           + (f" with the stress-concentration factor of {w['kt']:g} assumed at a flat" if w.get("kt", 1.0) != 1.0 else "")
                           + f" against a yield of {yld:g} MPa "
                           f"({mat['name']}; {src}): safety factor {sf:.2f}. {SHAFT_SF:g} or more is asked.{more}"),
                "formula": SHAFT_FORMULA,
                "assumptions": [d["load"], d["torque_words"], f"load factor {load_factor:g} is an assumption, not a measurement",
                                f"the verdict is conditional on the yield strength used: {yld:g} MPa from {src}",
                                "elastic stress compared with yield: a screening, with no claim about what happens past yield",
                                "bending: the measured section's own centroid and inertia, at its outermost point; torsion: "
                                "closed forms for a round and a hollow round, a solution on the section's own boundary for a "
                                "round with one flat (numerical, converged on its grid; no margin added); bending and shear are "
                                "added at the worst point of each, which is conservative",
                                f"stress concentration: the stress of a stretch with a flat is multiplied by {KT_FLAT:g}, an assumed "
                                "factor (the radius where a ground flat runs out is not known, and it is not from a chart); at "
                                "grooves, shoulders and fillets none is included",
                                "a steady load, no fatigue", "the shaft on two simple supports at the bearings' middles; the "
                                "gear's force at the middle of its face in mesh; weights are not included"],
                "numbers": {"s_mm": w["s_mm"], "d_equivalent_mm": sec["equivalent_d"],
                            "area_mm2": sec["area"], "moment_nmm": w["moment_nmm"], "torque_nmm": w["torque_nmm"],
                            "sigma_b_mpa": w["sigma_b_mpa"], "tau_mpa": w["tau_mpa"], "tau_transverse_mpa": w["tau_transverse_mpa"],
                            "transverse_force_n": w["shear_n"], "von_mises_mpa": vm, "yield_mpa": yld,
                            "safety_factor": sf, "load_factor": load_factor, "unsolved_stretches": len(unsolved),
                            "stress_concentration": w.get("kt", 1.0)}})
    return out[0]




def _bearing(built, d: dict, lf: float, cid: str, title: str) -> dict:
    """Each bearing's radial load against its own rating; the lowest known safety factor decides, and a bearing
    with no rating on record leaves the check unknown (a known failure is still reported as a fail)."""
    spec = built.resolved.spec
    rows = []
    for b in d["bearings"]:
        hw = getattr(spec.part(b["id"]), "hardware", None)
        c0, source = static_rating_n(hw) if hw else (None, "")
        rows.append({**b, "hw": hw, "c0": c0, "source": source, "s0": c0 / b["radial_n"] if c0 and b["radial_n"] > 0 else None})   # None: unrated, or no load
    known = [r for r in rows if r["c0"]]
    missing = [r for r in rows if not r["c0"]]
    loads = "; ".join(f"{built.parts[r['id']].label} {r['radial_n']:.1f} N against "
                      + ((f"C0 {r['c0']:g} N (safety factor {r['s0']:.2f})" if r["s0"] is not None else f"C0 {r['c0']:g} N (no load)")
                         if r["c0"] else "no rating on record") for r in rows)
    common = {"id": cid, "title": title, "gate": False, "formula": BEARING_FORMULA,
              "assumptions": [d["load"], f"load factor {lf:g} is an assumption, not a measurement",
                              "radial load only: no axial load is derived; dynamic life and speed are not checked",
                              BEARING_ASSUMES, *sorted({f"C0 from {r['source']}" for r in known})]}
    loaded = [r for r in known if r["s0"] is not None]            # a bearing with no radial load has no finite ratio
    worst = min(loaded, key=lambda r: r["s0"]) if loaded else (known[0] if known else None)
    nums = ({"static_safety_factor": worst["s0"], "radial_n": worst["radial_n"], "c0_n": worst["c0"], "load_factor": lf}
            if worst else {})
    if worst and worst["s0"] is not None and worst["s0"] < 1:
        return {**common, "status": "fail", "basis": "calculated", "numbers": nums,
                "plain": f"{built.parts[worst['id']].label} is past its basic static load rating.",
                "detail": f"Radial loads at the load factor: {loads}. {built.parts[worst['id']].label} is past its basic static "
                          f"load rating." + (" The rating of the other bearing is not on record." if missing else "")}
    if missing:
        names = ", ".join(f"{built.parts[r['id']].label} ({r['hw'] or r['id']})" for r in missing)
        return {**common, "status": "unknown", "basis": "not checked", "numbers": nums,
                "detail": f"Not checked: no basic static load rating C0 from a maker's page is recorded for {names}, so its load "
                          f"is not compared with one and nothing is assumed. What is known: {loads}."}
    if worst["s0"] is None:
        return {**common, "status": "pass", "basis": "calculated", "numbers": nums,
                "plain": "No bearing carries a radial load, so none is near its rating.",
                "detail": f"Radial loads at the load factor: {loads}. No bearing carries a radial load, so none is near its rating. "
                          f"{BEARING_ASSUMES}."}
    return {**common, "status": "pass" if worst["s0"] >= BEARING_SF else "warn", "basis": "calculated", "numbers": nums,
            "plain": plain.factor(f"The most loaded bearing, {built.parts[worst['id']].label}, has", worst["s0"], BEARING_SF),
            "detail": f"Radial loads at the load factor: {loads}. The lowest safety factor is {worst['s0']:.2f} on "
                      f"{built.parts[worst['id']].label}. {BEARING_SF:g} or more is asked. {BEARING_ASSUMES}."}
