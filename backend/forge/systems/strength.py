"""Strength of one made part as it sits in a system, under the loads the system puts on it.

Run on request (`check`), never inside a build: a finite-element run takes tens of seconds.

What is derived, and from what:

- **What the part carries.** The parts are a graph: a mate or a bolt joint is an edge. Take the
  part out; whatever is then cut off from the grounded part hangs on it. Each cut-off group is a
  free body.
- **The forces on each group.** The weight of every part in it (mass from the build: measured
  volume × density, or the datasheet's for a purchased part) at its centre, the payload where
  the duty puts it, and for a wheeled base the ground's push under its wheels and the support it rests on
  (statics, `standing_reactions`). All times a load factor, which is an assumption and is shown as one.
- **How the group's resultant reaches the part.** Through the screws that join them, as a rigid
  bolt group: each screw takes an equal share of the force plus what the moment about the group's
  centre asks of it (`bolt_group`). The shares are exactly equivalent to the resultant; when point
  forces at the screws cannot be (one screw, or all on one line), nothing is applied and the
  result is "unknown".
- **Where the part is held.** The walls of the holes of the screws that join it to the rest, and
  the face it sits on there. Faces are found on the solid from the joints' axes and the mates'
  frames, never from typed selectors.

- **A gear pair's tooth force** (`mesh_statics`, `mesh_case`). At the motor's holding torque the
  teeth push on each other with F_t = T / r tangentially and F_r = F_t tan α radially. The output
  shaft is a beam on its two bearings, so each bearing's share follows from where the gear sits
  (the lever rule), and a plate that holds one of those bearings and is screwed to the rest is
  analysed by itself: held at its screw holes, pushed at the bearing's seat, in both directions
  of the torque. The grounded plate and the parts between the plates stay "unknown".

- **The grounded part of a wheeled base** (`standing_reactions`, `base_case`). Standing still on two
  driven wheels it is a free body: its weight, the payload and what each attached group passes on
  through its screws sum to zero. The centre of gravity decides whether a support touches and what
  it carries; when that is not determinate the result is "unknown". Nothing holds the part: one
  mesh triangle fixes its place and carries only the mesh's rounding, which is measured.

The analysis is `forge.fea` (linear static, quadratic tetrahedra) on the solid as built, with the
holes the joints cut. A load that cannot be derived gives "unknown" with the reason, never a pass.
"""
from __future__ import annotations

import base64
import itertools
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from .. import engine, fea
from ..materials import get_material
from . import fea_basis, words
from .build import Assembled
from .validate import BELOW_TOL, G, TILT_MAX, _lowest, accurate, tilt_to_touch, touch_deg

MIN_LOAD_FACTOR = 0.1   # below this the stresses are too small to tell from numerical noise, and the routes refuse it
LOAD_FACTOR = 2.0     # default multiple of the static loads (handling, bumps): an assumption
TARGET_SF = 2.0       # default safety factor asked of the 99th-percentile stress
AXIS_TOL = 1e-3       # mm / rad-ish: a hole face belongs to a joint when its axis is the joint's
EQUILIBRIUM_TOL = 1e-2
QUALITIES = ("coarse", "normal", "fine")


@dataclass
class Force:
    part: str
    vec: np.ndarray        # N, world, before the load factor
    at: np.ndarray         # mm, world
    what: str
    source: str
    kind: str = "weight"   # weight | payload | reaction

    def to_json(self, factor: float = 1.0) -> dict:
        return {"part": self.part, "what": self.what, "source": self.source, "kind": self.kind,
                "force_n": (self.vec * factor).tolist(), "at_mm": self.at.tolist()}


# said on the page, in the package and to a caller: no argument's name in it (the MCP tool adds how to give `up`)
NO_UP = ("Nothing says which way is down for this system: its duty gives no up direction, so which way the parts' "
         "weight pulls is not known and the loads on this part are not derived.")


class NotDerivable(Exception):
    """The reason a strength result can't be given; becomes an "unknown" check."""


# ----------------------------------------------------------------------------- geometry helpers
def _pid(ref: str) -> str:
    return ref.split(".", 1)[0]


def _frame(built: Assembled, ref: str) -> np.ndarray:
    pid, name = ref.split(".", 1)
    p = built.parts.get(pid)
    if p is None or name not in p.interfaces:
        raise NotDerivable(f"{ref} is not an interface of this system.")
    return p.transform @ p.interfaces[name].matrix()


def _centre(p) -> np.ndarray:
    got = [accurate(c.shape) for c in p.world]
    return sum(v * at for v, at in got) / sum(v for v, _ in got)


def _stands_at(built: Assembled, pid: str) -> np.ndarray:
    """The point straight above where the ground pushes on a wheel or support: for a wheel the middle of
    its tread on its axis (its bore's origin), not its centre of volume, which a set screw's hole, an
    extended hub or a web to one side moves along the axle. For any other part its centre of volume."""
    if getattr(built.resolved.spec.part(pid), "template", None) == "wheel":
        return _frame(built, f"{pid}.bore")[:3, 3]
    return _centre(built.parts[pid])


def _rot_up(u: np.ndarray) -> np.ndarray:
    """A rotation whose third row is `u`, so `R @ p` has height as its z."""
    x = np.cross([0.0, 1.0, 0.0], u)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross([1.0, 0.0, 0.0], u)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(u, x), u])


def up_direction(built: Assembled, up: str | None = None) -> np.ndarray | None:
    """Unit vector away from the ground: the interface given, else the duty's, else (wheeled base
    only, as validate.py does) the grounded part's +z. None when nothing says which way is up."""
    spec = built.resolved.spec
    ref = up or getattr(spec.duty, "up", None)
    if ref:
        z = _frame(built, ref)[:3, 2]
    elif spec.duty is not None and spec.duty.kind == "wheeled_base":
        z = built.parts[spec.ground or spec.parts[0].id].transform[:3, 2]
    else:
        return None
    return z / np.linalg.norm(z)


# ----------------------------------------------------------------------------- the load path
def _bolts(built: Assembled) -> list[dict]:
    """Bolt joints that put a screw in: {row, parts (everything the screw holds together)}. Raises
    NotDerivable when one of them does not hold: the load's way through the system is then not known."""
    out = []
    for r in built.joints:
        if r["kind"] == "bolt" and not r["ok"] and not r.get("press_on"):
            raise NotDerivable(f"The screw joint '{r['title']}' does not hold (see Fasteners), so how the loads go through "
                               "the system is not known.")
        if r["kind"] != "bolt" or not r.get("screw_id"):
            continue
        held = {_pid(r["at"]), *(s["part"] for s in r["stack"])} | ({r["into"]} if r.get("into") else set())
        out.append({"row": r, "parts": held})
    return out


def _holding(built: Assembled, pid: str) -> list[dict]:
    """The bolt joints that join `pid` to another part; its own set screw does not."""
    return [b for b in _bolts(built) if pid in b["parts"] and len(b["parts"]) > 1]


def graph(built: Assembled) -> dict[str, set[str]]:
    """Which parts hold which: an edge per mate and per bolt joint (the screw is joined to every
    part it holds together). A pass joint is an opening, not a connection."""
    adj: dict[str, set[str]] = {pid: set() for pid in built.parts}

    def link(a: str, b: str) -> None:
        if a != b:
            adj[a].add(b)
            adj[b].add(a)

    for m in built.mates:
        link(_pid(m["a"]), _pid(m["b"]))
    for b in _bolts(built):
        held = sorted(b["parts"] | {b["row"]["screw_id"]})
        for i, a in enumerate(held):
            for c in held[i + 1:]:
                link(a, c)
    return adj


def carried_groups(built: Assembled, pid: str) -> list[set[str]]:
    """The groups of parts that are joined to the grounded part only through `pid`."""
    spec = built.resolved.spec
    root = spec.ground or spec.parts[0].id
    adj = graph(built)
    seen: set[str] = {pid}
    groups: list[set[str]] = []
    for start in sorted(adj):
        if start in seen:
            continue
        comp, todo = set(), [start]
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            comp.add(n)
            todo += sorted(adj[n] - seen)
        if root not in comp:
            groups.append(comp)
    return groups


def ground_contacts(built: Assembled, up: np.ndarray) -> tuple[list[np.ndarray], list[dict]]:
    """Where a wheeled base meets the ground: ([the point under each driven wheel], [{id, at, gap}] for
    each support, `gap` its clearance to the ground the wheels stand on)."""
    duty, R = built.resolved.spec.duty, _rot_up(up)

    def lowest(i: str) -> float:
        return min(_lowest(s.shape, R) for s in built.parts[i].world)

    ground = min(lowest(d.wheel) for d in duty.drives)

    def on_ground(i: str) -> np.ndarray:
        c = _stands_at(built, i)
        return c - up * (float(c @ up) - ground)

    centres = [R @ _stands_at(built, d.wheel) for d in duty.drives]
    return ([on_ground(d.wheel) for d in duty.drives],
            [{"id": i, "at": on_ground(i), "gap": lowest(i) - ground, "tilt": touch_deg(built.parts[i], R, ground, centres)}
             for i in duty.supports])


def undeclared_contacts(built: Assembled, up: np.ndarray) -> str | None:
    """Why the ground's push is not known: parts that reach the ground but are neither a driven wheel nor one of the
    duty's supports, so nothing says they carry weight and statics alone cannot rule it out. None without any."""
    duty, R = built.resolved.spec.duty, _rot_up(up)
    if why := duty.twice():
        return why
    known = {*(d.wheel for d in duty.drives), *duty.supports}
    low = {i: min(_lowest(s.shape, R) for s in p.world) for i, p in built.parts.items()}
    ground = min(low[d.wheel] for d in duty.drives)
    extra = [i for i, z in low.items() if i not in known and z - ground <= BELOW_TOL]
    return (f"{', '.join(extra)} touch{'es' if len(extra) == 1 else ''} the ground too but "
            f"{'is' if len(extra) == 1 else 'are'} not among the duty's supports, so how the weight is shared is not known") if extra else None


def external_forces(built: Assembled, up: np.ndarray) -> tuple[list[Force], list[str]]:
    """Every force from outside the system, unfactored: weights, payload, the ground's push.
    Second value: what could not be derived, in sentences."""
    spec, duty = built.resolved.spec, built.resolved.spec.duty
    down = -up
    forces: list[Force] = []
    notes: list[str] = []
    for row in built.mass["parts"]:
        if not row["mass_g"]:
            continue
        p = built.parts[row["id"]]
        how = ("datasheet mass, at the centre of its envelope" if row["basis"] == "datasheet"
               else "measured volume × density, at its centre of volume")
        forces.append(Force(p.id, row["mass_g"] / 1000 * G * down, _centre(p),
                            f"weight of {p.label} ({row['mass_g']:.1f} g)", how))
    if duty is None or duty.kind != "wheeled_base":
        return forces, notes
    root = spec.ground or spec.parts[0].id
    m_kg = built.mass["made_g"] / 1000 + duty.payload_kg
    own_cg = np.array(built.mass["center_of_gravity"]) if built.mass["center_of_gravity"] is not None else None
    cg = own_cg
    if duty.payload_kg:
        if duty.payload_on:
            f = _frame(built, duty.payload_on)
            on, at = _pid(duty.payload_on), f[:3, 3] + up * duty.payload_height
        else:
            on, at = root, own_cg
        if at is not None:
            forces.append(Force(on, duty.payload_kg * G * down, at, f"payload ({duty.payload_kg:g} kg)",
                                "the duty: a point mass where the duty puts it", "payload"))
            cg = (own_cg * built.mass["made_g"] / 1000 + at * duty.payload_kg) / m_kg
    if built.mass["without_mass"]:
        notes.append("the wheels' ground reactions are not derived: the mass of "
                     + ", ".join(built.mass["without_mass"]) + " is not on record")
        return forces, notes
    if any(c["id"] == "ground" and c["status"] == "fail" for c in built.checks):
        notes.append("the wheels' ground reactions are not derived: the system does not stand on the ground "
                     "(see Ground contact)")
        return forces, notes
    if cg is None:
        return forces, notes
    if extra := undeclared_contacts(built, up):
        notes.append(f"the wheels' ground reactions are not derived: {extra}")
        return forces, notes
    wheels, supports = ground_contacts(built, up)
    try:
        rw, rs, how = standing_reactions(m_kg * G, cg, wheels, supports, up)
    except NotDerivable as e:
        notes.append(f"the wheels' ground reactions are not derived: {e}")
        return forces, notes
    said = f"statics: {m_kg:.3f} kg × g; {how}"
    forces += [Force(i, r * up, at, f"ground reaction under {built.parts[i].label}", said, "reaction")
               for i, r, at in [*((d.wheel, r, at) for d, r, at in zip(duty.drives, rw, wheels)),
                                *((s["id"], rs[s["id"]], s["at"]) for s in supports if rs[s["id"]])]]
    return forces, notes


def bolt_group(points: np.ndarray, force: np.ndarray, moment_about_centroid: np.ndarray) -> np.ndarray | None:
    """Forces at `points` (n, 3) equivalent to `force` and a moment about their centroid, as a
    rigid bolt group: f_i = F / n + ω × r_i with J ω = M, J = Σ (|r_i|² I − r_i r_iᵀ).
    None when no such forces exist (the moment has a part about the line the points lie on)."""
    n = len(points)
    r = points - points.mean(axis=0)
    J = sum(float(v @ v) * np.eye(3) - np.outer(v, v) for v in r)
    w = np.linalg.pinv(J, rcond=1e-9) @ moment_about_centroid
    f = force / n + np.cross(w, r)
    left = moment_about_centroid - np.cross(r, f).sum(axis=0)
    scale = max(float(np.linalg.norm(moment_about_centroid)), 1e-9)
    if np.linalg.norm(left) > 1e-6 * scale:
        return None
    return f


# ----------------------------------------------------------------------------- faces on the solid
def _hole_faces(info: list[dict], frame: np.ndarray, radius: float) -> list[dict]:
    o, z = frame[:3, 3], frame[:3, 2]
    out = []
    for f in info:
        if f["type"] != "CYLINDER" or not f.get("hole") or abs(f["radius"] - radius) > AXIS_TOL:
            continue
        if abs(abs(float(f["axis"] @ z)) - 1) > 1e-6:
            continue
        d = f["origin"] - o
        if np.linalg.norm(d - (d @ z) * z) <= AXIS_TOL:
            out.append(f)
    return out


def _bolt_faces(built: Assembled, info: list[dict], pid: str, row: dict) -> list[dict]:
    """The wall of the hole this bolt joint cut in `pid`: clearance where it passes through,
    tap drill where it threads in."""
    frame = np.array(row["frame"])       # where the joint drilled: its interface, moved by its dx, dy
    faces = []
    if any(s["part"] == pid for s in row["stack"]):
        faces += _hole_faces(info, frame, row["clearance_hole_mm"] / 2)
    if row.get("into") == pid and row.get("tap_drill_mm"):
        faces += _hole_faces(info, frame, row["tap_drill_mm"] / 2)
    return faces


def _mate_faces(built: Assembled, info: list[dict], pid: str, others: set[str]) -> list[dict]:
    """Flat faces of `pid` that sit against a part in `others` (a face-on-face mate, no gap)."""
    out: dict[int, dict] = {}
    for m in built.mates:
        a, b = _pid(m["a"]), _pid(m["b"])
        if m["kind"] != "against" or abs(m["offset"]) > 1e-6 or pid not in (a, b) or ({a, b} - {pid}) - others:
            continue
        mine = m["a"] if a == pid else m["b"]
        other = m["b"] if a == pid else m["a"]
        p, q = built.parts[pid], built.parts[_pid(other)]
        if p.interfaces[mine.split(".", 1)[1]].kind != "face" or q.interfaces[other.split(".", 1)[1]].kind != "face":
            continue
        fr = _frame(built, mine)
        o, z = fr[:3, 3], fr[:3, 2]
        for f in info:
            if f["type"] == "PLANE" and "normal" in f and float(f["normal"] @ z) > 1 - 1e-6 \
                    and abs(float((f["center"] - o) @ z)) <= AXIS_TOL:
                out[f["id"]] = f
    return list(out.values())


def _centroid(faces: list[dict]) -> np.ndarray:
    a = np.array([f["area"] for f in faces])
    return (np.array([f["center"] for f in faces]) * a[:, None]).sum(axis=0) / a.sum()


# ----------------------------------------------------------------------------- derivation
def derive(built: Assembled, pid: str, load_factor: float = LOAD_FACTOR, up: str | None = None) -> dict:
    """The supports and loads of part `pid`, from the build alone (no analysis; fast).
    Raises NotDerivable with the reason when they can't be had.

    Returns {part, up, load_factor, fixed_faces: [face ids], fixed: [words], groups: [{parts, forces,
    resultant_n, at_mm, screws: [{title, at_mm, force_n, faces}]}], loads: [{faces, force_n (vector)}],
    notes}. Forces are in the world frame, in newtons, with the load factor applied."""
    spec = built.resolved.spec
    part = built.parts.get(pid)
    if part is None:
        raise NotDerivable(f"There is no part '{pid}' in this system.")
    if part.kind != "made":
        raise NotDerivable(f"{part.label} is purchased: its strength is its maker's figure, not something FORGE analyses.")
    if len(part.world) != 1:
        raise NotDerivable(f"{part.label} is {len(part.world)} solids; the analysis takes one.")
    if not load_factor > 0:
        raise NotDerivable("The load factor must be above zero.")
    root = spec.ground or spec.parts[0].id
    if pid == root:
        raise NotDerivable(
            f"{part.label} is the part everything else is placed from, so nothing in the model holds it: its loads "
            "are the reactions of every part on it at once, which are statically indeterminate here and not derived.")
    if spec.duty is not None and spec.duty.kind == "gripper":
        # the gripper's loads need no direction (_gripper_cases); a part left over here has no load case of its own. The
        # roles come from the duty's references.
        gear = pid in (spec.duty.drive_gear, spec.duty.driven_gear)
        raise NotDerivable(
            f"{part.label} is "
            + ("a gear of the gripper's drive: how the drive's loads reach the rest of it (its bore, the shaft, the finger "
               "screwed to it) is not derived, and the strength of its teeth is the Tooth strength check."
               if gear else "in the load path of the gripper, but no load case covers it: how the drive's and the grip's "
               "loads reach it is not derived.")
            + " Its weight alone is not what it has to carry, so a result from the weights would overstate its strength "
            "and none is given. Which way is down does not change this.")
    u = up_direction(built, up)
    if u is None:
        raise NotDerivable(NO_UP)
    forces, notes = external_forces(built, u)
    direct = [f for f in forces if f.part == pid and f.kind != "weight"]
    if direct:
        raise NotDerivable(f"A load acts directly on {part.label} ({direct[0].what}); applying it needs the patch it "
                           "acts on, which is not modelled.")
    groups = carried_groups(built, pid)
    if not groups:
        raise NotDerivable(f"No part hangs on {part.label} alone: either it carries nothing (its own weight is not a "
                           "strength case), or it shares its load with other parts in a closed loop, and how the "
                           "load divides between them is not derived.")
    carried = set().union(*groups)
    missing = sorted(carried & set(built.mass["without_mass"]))
    if missing:
        raise NotDerivable(f"{part.label} carries {', '.join(missing)}, whose mass is not on record. Enter it from "
                           "the datasheet and this can be calculated.")
    drives = getattr(spec.duty, "drives", None) or []
    if carried & {*(d.wheel for d in drives), *(getattr(spec.duty, "supports", None) or [])} and not any(f.kind == "reaction" for f in forces):
        raise NotDerivable(f"{part.label} carries something the system stands on, and " + (notes[0] if notes else
                           "the wheels' ground reactions are not derived") + ".")

    info = fea._faces_info(part.world[0].shape)
    bolts = _holding(built, pid)
    # ---- held: by the screws that join it to what is not hanging on it
    holders = [b for b in bolts if not (b["parts"] - {pid}) & carried]
    hold_parts = set().union(*[b["parts"] for b in holders]) - {pid} if holders else set()
    fixed: dict[int, dict] = {}
    for b in holders:
        for f in _bolt_faces(built, info, pid, b["row"]):
            fixed[f["id"]] = f
    seat = _mate_faces(built, info, pid, hold_parts)
    for f in seat:
        fixed[f["id"]] = f
    if not fixed:
        raise NotDerivable(f"No screw joins {part.label} to the part that holds it (it is held by a fit or by "
                           "contact), so there is no face to hold it by in the analysis.")
    # ---- loaded: each group's resultant, through the screws that join the group to this part
    out_groups, loads = [], []
    screw_ids = {b["row"]["screw_id"] for b in _bolts(built)}
    for g in groups:
        fs = [f for f in forces if f.part in g]
        mine = [b for b in bolts if (b["parts"] - {pid}) & g]
        names = ", ".join(sorted(built.parts[i].label for i in g if i not in screw_ids)) or ", ".join(sorted(g))
        if not mine:
            raise NotDerivable(f"{part.label} carries {names} through a fit or contact, not through screws; "
                               "how that load enters the part is not modelled.")
        sites = []
        for b in mine:
            faces = _bolt_faces(built, info, pid, b["row"])
            if not faces:
                raise NotDerivable(f"The hole of '{b['row']['title']}' was not found on {part.label}.")
            sites.append((b["row"], faces, _centroid(faces)))
        pts = np.array([s[2] for s in sites])
        F = sum((f.vec for f in fs), np.zeros(3)) * load_factor
        c = pts.mean(axis=0)
        M = sum((np.cross(f.at - c, f.vec) for f in fs), np.zeros(3)) * load_factor
        share = bolt_group(pts, F, M)
        if share is None:
            raise NotDerivable(
                f"{names} hang{'s' if len(g) == 1 else ''} on {part.label} by {len(sites)} screw"
                f"{'s' if len(sites) != 1 else ''} on one line, and the load has a moment of "
                f"{np.linalg.norm(M):.0f} N·mm about them that forces at the screws cannot carry "
                "(contact between the faces does, and that is not modelled).")
        screws = []
        for (row, faces, at), f in zip(sites, share):
            ids = sorted(x["id"] for x in faces)
            if set(ids) & set(fixed):
                raise NotDerivable(f"The hole of '{row['title']}' on {part.label} would be both held and loaded.")
            screws.append({"title": row["title"], "at_mm": at.tolist(), "force_n": f.tolist(), "faces": ids})
            loads.append({"faces": ids, "force_n": f.tolist()})
        out_groups.append({"parts": sorted(g), "names": names, "forces": [f.to_json(load_factor) for f in fs],
                           "resultant_n": F.tolist(), "moment_nmm": M.tolist(), "about_mm": c.tolist(),
                           "screws": screws})
    return {"part": pid, "up": u.tolist(), "load_factor": load_factor,
            "fixed_faces": sorted(fixed), "seat_faces": sorted(f["id"] for f in seat),
            "fixed": [f"the walls of {len(holders)} screw hole{'s' if len(holders) != 1 else ''} "
                      f"({', '.join(sorted(built.parts[i].label for i in hold_parts))})"]
                     + ([f"the face it sits on ({sum(f['area'] for f in seat):.0f} mm²)"] if seat else []),
            "groups": out_groups, "loads": loads, "notes": notes}


# ----------------------------------------------------------------------------- a gear pair's tooth force
WEIGHT_SMALL = 0.05    # weights are left out of the tooth-force case only when under this share of the bearing's load


def tooth_force(torque_nmm: float, pitch_radius_mm: float, pressure_angle_deg: float) -> tuple[float, float]:
    """(F_t, F_r) in N between two spur gears carrying `torque_nmm` on the gear whose pitch radius
    is given: F_t = T / r along the pitch circle, F_r = F_t tan α pushing the gears apart."""
    f_t = torque_nmm / pitch_radius_mm
    return f_t, f_t * math.tan(math.radians(pressure_angle_deg))


def beam_shares(s_load: float, s_a: float, s_b: float) -> tuple[float, float]:
    """A shaft on two simple supports at `s_a` and `s_b` along its axis, a side force at `s_load`:
    the share of the force each support takes, R_a = F (s_b − s_load) / (s_b − s_a) and
    R_b = F (s_load − s_a) / (s_b − s_a). Moments about either support balance. A load outside
    the supports gives one share above 1 and one below 0 (the far support pulls the other way)."""
    span = s_b - s_a
    return (s_b - s_load) / span, (s_load - s_a) / span


def _mass_upper_g(built: Assembled, pid: str) -> float:
    """The part's mass, or for a part with none on record an upper bound: its solids as drawn,
    full of their material (a ball bearing is drawn as a solid steel ring)."""
    row = next((r for r in built.mass["parts"] if r["id"] == pid), None)
    if row and row["mass_g"]:
        return float(row["mass_g"])
    total = 0.0
    for c in built.parts[pid].world:
        if not c.material:
            raise NotDerivable(f"The mass of {built.parts[pid].label} is not on record, so whether its weight is small "
                               "against the tooth force cannot be shown.")
        total += c.shape.Volume() / 1000 * float(get_material(c.material)["density"])
    return total


def _shaft_bearings(built: Assembled, output: str, gear: str, a1: np.ndarray,
                    also: tuple[str, ...] = ()) -> tuple[list[dict], set[str]]:
    """The two ball bearings an output shaft runs in, measured, and the parts that ride on it ({shaft, gear, *also},
    and the screws that only join those). Raises NotDerivable when the shaft is not simply a beam on two bearings.
    Each bearing: {id, at_mm, s_mm (along the shaft from its origin), plate, seat}."""
    from .library import LIBRARY

    spec = built.resolved.spec
    shaft = built.parts[output]
    if "axis" not in shaft.interfaces:
        raise NotDerivable(f"{shaft.label} has no axis to carry the gear's force along (it is not a plain shaft).")
    fr = _frame(built, f"{output}.axis")
    so, sz, length = fr[:3, 3], fr[:3, 2], float(shaft.interfaces["axis"].length or 0)
    if abs(abs(float(sz @ a1)) - 1) > 1e-6:
        raise NotDerivable(f"{shaft.label} is not parallel to the gears' axes.")
    values = built.resolved.values
    bearings = []
    for p in built.parts.values():
        hw = getattr(spec.part(p.id), "hardware", None)
        if not hw or LIBRARY[hw].category != "Bearings" or "bore" not in p.interfaces:
            continue
        bf = _frame(built, f"{p.id}.bore")
        c = _centre(p)
        off = c - so
        s = float(off @ sz)
        if abs(abs(float(bf[:3, 2] @ sz)) - 1) > 1e-6 or np.linalg.norm(off - s * sz) > AXIS_TOL or not 0 <= s <= length:
            continue
        seat = next((r for r in built.joints if r["kind"] == "pass" and _pid(r["at"]) == p.id
                     and abs(r["opening_mm"] - float(values[p.id]["outer_diameter"])) <= AXIS_TOL
                     and len(r["through"]) == 1), None)
        bearings.append({"id": p.id, "at_mm": so + s * sz, "s_mm": s, "plate": seat["through"][0]["part"] if seat else None,
                         "seat": seat})
    bearings.sort(key=lambda b: b["s_mm"])
    adj = graph(built)
    on_shaft = {output, gear, *also}
    near = set().union(*(adj[i] for i in on_shaft)) - on_shaft - {b["id"] for b in bearings}
    # a screw (a bolt joint's own screw) that joins only parts riding on the shaft rides with them
    screw_ids = {b["row"]["screw_id"] for b in _bolts(built)}
    bear = {b["id"] for b in bearings}
    riding_screws = {i for i in near if i in screw_ids and adj[i] <= on_shaft | bear | {i}}
    near -= riding_screws
    on_shaft |= riding_screws
    if near:
        raise NotDerivable(f"{shaft.label} or its gear also touches {', '.join(built.parts[i].label for i in sorted(near))}, "
                           "so the shaft is not simply a beam on its bearings and its reactions are not derived.")
    if len(bearings) != 2:
        raise NotDerivable(f"{shaft.label} runs in {len(bearings)} ball bearing{'s' if len(bearings) != 1 else ''}; the "
                           "reactions are derived for a shaft on exactly two (one cannot hold it, three or more are "
                           "statically indeterminate).")
    return bearings, on_shaft


def mesh_statics(built: Assembled) -> dict | None:
    """The tooth force of a "gear_drive" duty at the motor's holding torque and where it goes, with
    no load factor: None when the system has no such duty. Raises NotDerivable when it has one but
    the force or the shaft's supports can't be had.

    Returns {torque_nmm, pitch_radius_mm, f_t, f_r, force (N, the resultant), axis, apart (unit
    vector from the pinion's axis to the gear's), point_mm (the pitch point at the middle of the
    face in mesh), on_gear: {+1: vector, −1: vector} (the force on the gear for each direction of
    the motor's torque; the pinion feels the opposite), shaft, on_shaft: [part ids],
    bearings: [{id, at_mm, s_mm, share, plate, seat}], motor: {id, overhang_mm, moment_nmm, held_by}}."""
    from . import gears

    spec = built.resolved.spec
    duty, values = spec.duty, built.resolved.values
    if duty is None or duty.kind != "gear_drive":
        return None
    check, numbers, state = gears.mesh(spec, built.parts, values, duty.pinion, duty.gear)
    if check is None:
        raise NotDerivable(f"{state['not_a_gear']} is not a spur gear, so the force between the teeth is not derived.")
    if state["bad"]:
        raise NotDerivable("The gears do not mesh (see Gear mesh), so the force between the teeth is not derived.")
    if state["helical"]:
        raise NotDerivable("Helical teeth also push along the shaft, and how much push what holds it there can take is not "
                           "calculated: the tooth force's path is not derived.")
    hold = float(values[duty.motor].get("holding_torque_ncm") or 0)
    if not hold:
        raise NotDerivable(f"No holding torque is on record for {duty.motor}, so the force between the teeth is not known.")
    if not duty.output:
        raise NotDerivable("The duty names no output shaft, so where the gear's force goes is not derived.")
    P = values[duty.pinion]
    r1 = numbers["module"] * numbers["teeth"][0] / 2
    f_t, f_r = tooth_force(hold * 10.0, r1, float(P["pressure_angle"]))   # N·cm → N·mm
    o1, a1 = gears._axis(built.parts[duty.pinion])
    o2, _ = gears._axis(built.parts[duty.gear])
    d = o2 - o1
    apart = d - (d @ a1) * a1
    apart /= np.linalg.norm(apart)
    point = o1 + a1 * state["mid"] + apart * r1
    tang = np.cross(a1, apart)
    on_gear = {+1: f_r * apart + f_t * tang, -1: f_r * apart - f_t * tang}

    bearings, on_shaft = _shaft_bearings(built, duty.output, duty.gear, a1)
    sf_ = _frame(built, f"{duty.output}.axis")
    s_load = float((point - sf_[:3, 3]) @ sf_[:3, 2])
    for b, share in zip(bearings, beam_shares(s_load, bearings[0]["s_mm"], bearings[1]["s_mm"])):
        b["share"] = share

    # ---- the motor: the pinion's force on the end of its shaft, a lever's length from its face
    mf = _frame(built, f"{duty.motor}.face") if "face" in built.parts[duty.motor].interfaces else None
    overhang = abs(float((point - mf[:3, 3]) @ mf[:3, 2])) if mf is not None else None
    held_by = sorted({i for b in _bolts(built) if duty.motor in b["parts"] for i in b["parts"]
                      if i != duty.motor and built.parts[i].kind == "made"})
    force = math.hypot(f_t, f_r)
    return {"torque_nmm": hold * 10.0, "pitch_radius_mm": r1, "pressure_angle_deg": float(P["pressure_angle"]),
            "f_t": f_t, "f_r": f_r, "force": force, "axis": a1, "apart": apart, "point_mm": point, "on_gear": on_gear,
            "shaft": duty.output, "on_shaft": sorted(on_shaft), "bearings": bearings,
            "motor": {"id": duty.motor, "overhang_mm": overhang,
                      "moment_nmm": None if overhang is None else force * overhang, "held_by": held_by}}


def mesh_case(built: Assembled, pid: str, load_factor: float = LOAD_FACTOR) -> dict | None:
    """The tooth-force load case of part `pid`: None when the part has no share in a gear pair's
    force (the usual derivation then applies). Raises NotDerivable when it has one that can't be
    analysed. Otherwise {part, load_factor, statics, fixed_faces, fixed, seats: [{bearing, share,
    faces, force_n: {+1: vector, −1: vector}}], left_out_n}: the part is held at the walls of its
    screw holes and pushed at each bearing seat, once for each direction of the motor's torque."""
    spec = built.resolved.spec
    part = built.parts.get(pid)
    if part is None or part.kind != "made" or spec.duty is None or spec.duty.kind != "gear_drive":
        return None
    try:
        ms = mesh_statics(built)
    except NotDerivable:
        # only a part with an opening for a bearing or the motor is told so; any other keeps its usual derivation
        if any(r["kind"] == "pass" and any(t["part"] == pid for t in r["through"]) for r in built.joints):
            raise
        return None
    mine = [b for b in ms["bearings"] if b["plate"] == pid]
    holds_motor = pid in ms["motor"]["held_by"]
    if not mine and not holds_motor:
        # a part screwed to a plate that holds a bearing (a spacer) carries part of that bearing's push
        root = spec.ground or spec.parts[0].id
        for b in ms["bearings"]:
            plate = b["plate"]
            if plate is None or plate == root:
                continue
            sharing = sorted({i for j in _bolts(built) if plate in j["parts"] for i in j["parts"] - {plate}
                              if built.parts[i].kind == "made"})
            if pid in sharing:
                raise NotDerivable(
                    f"{part.label} is one of {len(sharing)} parts that together carry the push of "
                    f"{built.parts[b['id']].label} on {built.parts[plate].label} ({abs(b['share']) * ms['force']:.1f} N at "
                    "the motor's holding torque, before any load factor) on to the rest. Together they carry all of "
                    "it; how much each takes depends on how each one bends (statically indeterminate), and that is "
                    "not derived.")
        return None
    root = spec.ground or spec.parts[0].id
    m = ms["motor"]
    motor_words = (f"the pinion's force on the motor's shaft ({ms['force']:.1f} N, {m['overhang_mm']:.1f} mm out from the "
                   f"motor's face: {m['moment_nmm']:.0f} N·mm at its face) and the motor's own turning reaction "
                   f"({ms['torque_nmm']:.0f} N·mm)") if m["overhang_mm"] is not None else "the motor's reactions"
    if pid == root:
        seats = "; ".join(f"{built.parts[b['id']].label}: {abs(b['share']) * ms['force']:.1f} N" for b in mine)
        raise NotDerivable(
            f"{part.label} is the part the model takes as fixed, and how the system is mounted is not in the model. "
            f"At the motor's holding torque, before any load factor, it takes "
            + (f"the bearing's push ({seats}), " if mine else "")
            + (motor_words + ", " if holds_motor else "")
            + "and what the parts screwed to it pass on. These balance each other except for the torque at the "
            "output, which the mounting has to carry; with no mounting there is no place to hold the part in an "
            "analysis, so it is not analysed.")
    if holds_motor:
        raise NotDerivable(f"{part.label} holds the motor, so it takes {motor_words}; that load case is not derived "
                           "yet for a part that is not the fixed one.")
    if len(part.world) != 1:
        raise NotDerivable(f"{part.label} is {len(part.world)} solids; the analysis takes one.")
    if not load_factor > 0:
        raise NotDerivable("The load factor must be above zero.")
    extra = set().union(*carried_groups(built, pid), set()) - {b["id"] for b in mine}
    if extra:
        raise NotDerivable(f"{part.label} holds a bearing of the output shaft and also carries "
                           f"{', '.join(sorted(built.parts[i].label for i in extra))}; the two loads together are not derived.")
    info = fea._faces_info(part.world[0].shape)
    holders = _holding(built, pid)
    fixed: dict[int, dict] = {}
    for b in holders:
        for f in _bolt_faces(built, info, pid, b["row"]):
            fixed[f["id"]] = f
    if len(holders) < 2 or not fixed:
        raise NotDerivable(f"{part.label} is joined to the rest by {len(holders)} screw{'s' if len(holders) != 1 else ''}; "
                           "at least two are needed to hold it against a side force in the analysis.")
    seats = []
    for b in mine:
        faces = _hole_faces(info, np.array(b["seat"]["frame"]), b["seat"]["opening_mm"] / 2)
        ids = sorted(f["id"] for f in faces)
        if not ids:
            raise NotDerivable(f"The seat of {built.parts[b['id']].label} was not found on {part.label}.")
        if set(ids) & set(fixed):
            raise NotDerivable(f"The seat of {built.parts[b['id']].label} on {part.label} would be both held and loaded.")
        seats.append({"bearing": b["id"], "share": b["share"], "faces": ids, "at_mm": b["at_mm"].tolist(),
                      "force_n": {k: (v * b["share"] * load_factor).tolist() for k, v in ms["on_gear"].items()}})
    # weights are not in this case (a gear duty does not say which way is down): only acceptable when small
    riding = [*ms["on_shaft"], *(b["id"] for b in mine), pid]
    left_out = sum(_mass_upper_g(built, i) for i in riding) / 1000 * G
    least = min(abs(b["share"]) for b in mine) * ms["force"]
    if left_out > WEIGHT_SMALL * least:
        raise NotDerivable(f"The weights of {part.label} and what rides on the shaft ({left_out:.2f} N) are not small "
                           f"against the bearing's share of the tooth force ({least:.2f} N), and a gear duty does not "
                           "say which way is down: the two together are not derived.")
    names = sorted({built.parts[i].label for b in holders for i in b["parts"] - {pid}
                    if i in built.parts and built.parts[i].kind == "made"})
    return {"part": pid, "load_factor": load_factor, "statics": ms, "fixed_faces": sorted(fixed),
            "fixed": [f"the walls of {len(holders)} screw holes ({', '.join(names)})"], "seats": seats,
            "left_out_n": left_out}


# ----------------------------------------------------------------------------- the gripper's drive and grip loads
def _gripper_shaft(built: Assembled) -> str:
    duty = built.resolved.spec.duty
    adj = graph(built)
    cand = [i for i in sorted(adj[duty.driven_gear]) if built.parts[i].kind == "made" and "axis" in built.parts[i].interfaces]
    if len(cand) != 1:
        raise NotDerivable(f"The shaft {duty.driven_gear} turns on is not one made part with an axis ({len(cand)} found), "
                           "so where the gear's force goes is not derived.")
    return cand[0]


def gripper_statics(built: Assembled) -> dict | None:
    """The forces of a "gripper" duty at the motor's holding torque, from numbers the build already has: the
    grip force and the contact of each finger (gripper.run, the build's Grip force check), the gears' tooth
    force from the same torque balance, and where the driven shaft's two bearings take them. None when the
    system has no gripper duty; NotDerivable when it has one and a force can't be had.

    Four states, each for friction at its limit pulling toward the fingertips (s = 1) and away (s = -1):
    "grip" (both fingers on the object, the torque shared as Grip force has it but with no mesh loss: at standstill
    nothing is dissipated, so the efficiency is 1 and the free body of each gear closes), "blocked_b" (finger A free, finger B
    stopped: the whole torque through the mesh, as Tooth strength has it) and "blocked_a" (finger B free). Per state:
    f_t, f_r, finger_force {id: world vector on the finger}, finger_at {id: point}, on_gear_b, bearings
    [{id, force_n}] (the force the shaft puts on each bearing), s_gear_mm, s_finger_mm."""
    from . import gears, gripper as grp

    spec = built.resolved.spec
    duty, values = spec.duty, built.resolved.values
    if duty is None or duty.kind != "gripper":
        return None
    g = (getattr(built, "duty", None) or {}).get("grip") or {}
    if "contacts" not in g or not g.get("force_n") or math.isnan(g["force_n"]):
        raise NotDerivable("The grip of the fingers on the object is not established (see Grip force), so the force on the "
                           "fingers is not derived.")
    check, numbers, state = gears.mesh(spec, built.parts, values, duty.drive_gear, duty.driven_gear)
    if check is None or state["bad"] or state["helical"]:
        raise NotDerivable("The gears are not a meshing pair of spur gears (see Gear mesh), so the force between the teeth "
                           "is not derived.")
    hold_ncm = float(values[duty.motor].get("holding_torque_ncm") or 0)
    if not hold_ncm:
        raise NotDerivable(f"No holding torque is on record for {duty.motor}, so the forces are not known.")
    T, eta, mu = hold_ncm * 10.0, float(duty.efficiency), float(duty.friction)
    z1, z2 = numbers["teeth"]
    r1, r2 = numbers["module"] * z1 / 2, numbers["module"] * z2 / 2
    alpha = float(values[duty.drive_gear]["pressure_angle"])
    fr = g["frame"]
    u, v, ax = (np.array(fr[k], float) for k in ("across", "along", "axis"))
    oa, ob = (np.array(o, float) for o in fr["origins"])
    o1, a1 = gears._axis(built.parts[duty.drive_gear])
    o2, _ = gears._axis(built.parts[duty.driven_gear])
    apart = (o2 - o1) - ((o2 - o1) @ a1) * a1
    apart /= np.linalg.norm(apart)
    point = o1 + a1 * state["mid"] + apart * r1          # the pitch point, at the middle of the face in mesh
    tang0 = np.cross(a1, apart)
    shaft_id = _gripper_shaft(built)
    bearings, on_shaft = _shaft_bearings(built, shaft_id, duty.driven_gear, a1, also=(duty.finger_b,))
    sf_ = _frame(built, f"{shaft_id}.axis")
    s_of = lambda p: float((p - sf_[:3, 3]) @ sf_[:3, 2])  # noqa: E731
    sides = [tuple(c) for c in g["contacts"]]
    ids = (duty.finger_a, duty.finger_b)
    plane = [oa, ob]
    axial = [float((_centre(built.parts[i]) - oa) @ a1) for i in ids]
    cx = [plane[0] + sides[0][0] * u + sides[0][1] * v, plane[1] - sides[1][0] * u + sides[1][1] * v]
    at = [cx[k] + a1 * axial[k] for k in (0, 1)]
    push = [-u, u]                                         # the object pushes finger A toward −u, finger B toward +u
    states = []
    for s in (1, -1):
        got = grp.arms(sides, s, mu)
        if got is None:
            raise NotDerivable("The object is squeezed out of the fingers one way (see Grip force), so the force on the "
                               "fingers is not derived.")
        share, (A_a, A_b) = got
        if A_b <= 0 or A_a <= 0:
            raise NotDerivable("A finger's contact arm is not positive (see Grip force), so the force on it is not derived.")
        # At standstill the mesh dissipates nothing, so each gear's torque balance is closed with no loss: the tooth force
        # is the same on both gears and F_b A_b = F_t r_2 (efficiency 1). The build's Grip force keeps the duty's efficiency
        # (a lower grip force, the conservative figure for what the object holds); the loads here are the larger ones.
        both = grp.grip_force(T, A_a, A_b, z1, z2, 1.0)
        for kind, (Fa, Fb) in (("grip", (both, both)), ("blocked_b", (0.0, T * r2 / (r1 * A_b))),
                               ("blocked_a", (T / A_a, 0.0))):
            vec = [F * push[k] + F * share[k] * s * v for k, F in enumerate((Fa, Fb))]
            f_t = Fb * A_b / r2
            f_r = f_t * math.tan(math.radians(alpha))
            on_b = np.zeros(3)
            if f_t:
                m_c = float(np.cross(at[1] - (ob + a1 * axial[1]), vec[1]) @ a1)
                m_0 = float(np.cross(point - o2, tang0) @ a1)
                sign = -math.copysign(1.0, m_c) * math.copysign(1.0, m_0)
                on_b = f_r * apart + sign * f_t * tang0
            sg, sfin = s_of(point), s_of(at[1])
            rows = []
            for j, b in enumerate(bearings):
                rows.append({"id": b["id"], "force_n": on_b * beam_shares(sg, bearings[0]["s_mm"], bearings[1]["s_mm"])[j]
                             + vec[1] * beam_shares(sfin, bearings[0]["s_mm"], bearings[1]["s_mm"])[j]})
            states.append({"kind": kind, "s": s, "f_t": f_t, "f_r": f_r, "finger_force": dict(zip(ids, vec)),
                           "finger_at": dict(zip(ids, at)), "arms_mm": [A_a, A_b], "grip_n": [Fa, Fb], "on_gear_b": on_b,
                           "build_grip_n": grp.grip_force(T, A_a, A_b, z1, z2, eta),
                           "bearings": rows, "s_gear_mm": sg, "s_finger_mm": sfin})
    return {"torque_nmm": T, "efficiency": eta, "friction": mu, "pitch_radius_mm": r1, "pitch_radius_driven_mm": r2,
            "pressure_angle_deg": alpha, "across": u, "along": v, "axis": ax, "origins": [oa, ob],
            "grip_force_n": float(g["force_n"]), "turn_deg": float(g["turn_deg"]), "teeth": (z1, z2),
            "shaft": shaft_id, "on_shaft": sorted(on_shaft), "bearings": bearings, "states": states,
            "ratio": z1 / z2, "payload_kg": float(duty.payload_kg), "contacts_world": dict(zip(ids, at))}


def _pad_face(info: list[dict], rot: np.ndarray, toward: np.ndarray) -> dict:
    """The flat face of a finger that, with the finger turned by `rot` (3×3), is most nearly square to the object's side
    (its outward normal along `toward`): the pad the object presses on. The largest of those within a degree."""
    flat = [f for f in info if f["type"] == "PLANE" and "normal" in f]
    best = max(float((rot @ f["normal"]) @ toward) for f in flat)
    if best < math.cos(math.radians(3.0)):
        raise NotDerivable("No flat face of the finger lies against the object's side at the grip, so where the grip force "
                           "acts on it is not derived.")
    return max((f for f in flat if float((rot @ f["normal"]) @ toward) > best - 1e-4), key=lambda f: f["area"])


def _imprint_pad_patch(shape, pad: dict, along: np.ndarray, contact: np.ndarray):
    """The pad's patch that ends at the contact: a square as wide as the pad (the finger's thickness), at most half the pad's
    length, from the contact toward the finger's base. Returns a dict {shape (marked off), face (its id), length_mm,
    width_mm, centre_mm, along_pad (unit vector, toward the tip), normal}. The Grip force check finds the contact (at the
    fingertip, or further back for a wider object); the push is applied there and not over the whole pad. NotDerivable when
    the contact is not on the pad or the patch can't be marked off."""
    import cadquery as cq

    face = shape.Faces()[pad["id"]]
    pts = np.array([v.toTuple() for v in face.Vertices()])
    n = np.array(pad["normal"], float)
    n /= np.linalg.norm(n)
    t = along - (along @ n) * n
    t /= np.linalg.norm(t)
    z = np.cross(n, t)
    s_, w_ = pts @ t, pts @ z
    width, length = float(w_.max() - w_.min()), float(s_.max() - s_.min())
    c = np.array(pad["center"], float)
    off = float((contact - c) @ n)
    s_c, z_c = float(contact @ t), float(contact @ z)
    patch = min(width, length / 2)
    if abs(off) > 0.1 or s_c > s_.max() + 0.05 or s_c - patch < s_.min() - 1e-6 or not w_.min() - 0.05 <= z_c <= w_.max() + 0.05:
        raise NotDerivable(f"The contact the Grip force check found ({off:+.2f} mm from the plane of the finger's pad, "
                           f"{float(s_.max()) - s_c:.1f} mm from its outer end) does not lie on the pad with room for the patch "
                           "inboard of it, so where the grip force acts on the finger is not derived.")
    s1 = min(s_c, float(s_.max()))
    s0, zc, mid = s1 - patch, float((w_.max() + w_.min()) / 2), s1 - patch / 2
    big = 500.0
    corner = lambda a, b: cq.Vector(*(c + t * (a - c @ t) + z * (b - c @ z)))  # noqa: E731

    def cut(shape_, lo, hi):
        tool = cq.Face.makeFromWires(cq.Wire.makePolygon(
            [corner(lo, zc - big), corner(hi, zc - big), corner(hi, zc + big), corner(lo, zc + big)], close=True))
        out_ = shape_.split(tool)
        if len(out_.Solids()) != 1 or abs(out_.Volume() - shape_.Volume()) > 1e-6 * shape_.Volume():
            raise NotDerivable("The pad's patch could not be marked off, so where the grip force acts on the finger is not derived.")
        return out_

    hi = s1 if s1 < s_.max() - 1e-6 else s1 + big
    out = cut(cut(shape, s0, hi), mid, hi)
    half = patch / 2 * width
    found = {}
    for i, f in enumerate(out.Faces()):
        if f.geomType() == "PLANE" and abs(f.Area() - half) < 1e-6 * half + 1e-9 \
                and float(np.array(f.normalAt().toTuple()) @ n) > 1 - 1e-9 and abs(float((np.array(f.Center().toTuple()) - c) @ n)) < 1e-6:
            centre = np.array(f.Center().toTuple())
            found["outer" if float(centre @ t) > mid else "inner"] = (i, centre)
    if set(found) != {"outer", "inner"}:
        raise NotDerivable("The pad's patch could not be marked off, so where the grip force acts on the finger is not derived.")
    centre = (found["outer"][1] + found["inner"][1]) / 2
    return {"shape": out, "faces": {k: v[0] for k, v in found.items()}, "centres": {k: v[1] for k, v in found.items()},
            "length_mm": patch, "width_mm": width, "centre_mm": centre, "along_pad": t, "normal": n}


def _gripper_cases(built: Assembled, pid: str, load_factor: float) -> dict | None:
    """The load cases of a made part of a gripper: the front plate (the shaft's push on its bearing seat, held at
    its screw holes) and each finger (the object's push on its pad, held at its screws). None when the part is not
    one of those (the caller says why not). Raises NotDerivable, with the reason, when it is and can't be analysed."""
    from . import gripper as grp

    spec = built.resolved.spec
    duty, part = spec.duty, built.parts.get(pid)
    if duty is None or duty.kind != "gripper" or part is None or part.kind != "made":
        return None
    root = spec.ground or spec.parts[0].id
    fingers = (duty.finger_a, duty.finger_b)
    try:
        shaft_id = _gripper_shaft(built)
    except NotDerivable:
        shaft_id = None
    # the roles that are not in the load path of a solved part are named by the duty, before anything is derived
    if pid == root or pid in (duty.drive_gear, duty.driven_gear, duty.motor) or pid == shaft_id:
        return None
    ms = gripper_statics(built)
    info = fea._faces_info(part.world[0].shape) if len(part.world) == 1 else []
    holders = _holding(built, pid)
    fixed: dict[int, dict] = {}
    for b in holders:
        for f in _bolt_faces(built, info, pid, b["row"]):
            fixed[f["id"]] = f
    names = sorted({built.parts[i].label for b in holders for i in b["parts"] - {pid}
                    if i in built.parts and built.parts[i].kind == "made"})
    held = [f"the walls of {len(holders)} screw hole{'s' if len(holders) != 1 else ''} ({', '.join(names)})"]
    if pid in fingers:
        # Only the screws hold it. The face it sits on is not held: the whole flat face is longer than the gear it sits on,
        # and the load is in the plane of that face, which the screws carry.
        k = fingers.index(pid)
        if not fixed:
            raise NotDerivable(f"No screw joins {part.label} to its gear, so there is no face to hold it by in the analysis.")
        origin = ms["origins"][k]
        theta = ms["turn_deg"] * (1.0 if k == 0 else -ms["ratio"])
        R = grp.turn(origin, ms["axis"], theta)[:3, :3]
        pad = _pad_face(info, R, ms["across"] if k == 0 else -ms["across"])
        contact = origin + R.T @ (ms["contacts_world"][pid] - origin)            # the contact, in the finger as built
        pt = _imprint_pad_patch(part.world[0].shape, pad, ms["along"], contact)
        info = fea._faces_info(pt["shape"])               # the faces' numbering has changed
        fixed = {}
        for b in holders:
            for f in _bolt_faces(built, info, pid, b["row"]):
                fixed[f["id"]] = f
        shift = float((contact - pt["centre_mm"]) @ pt["along_pad"])      # from the patch's centre out to the contact
        L, t_ = pt["length_mm"], pt["along_pad"]
        cases, smallest = [], math.inf
        for st in ms["states"]:
            if st["kind"] == ("blocked_b" if k == 0 else "blocked_a"):
                continue
            f_world = st["finger_force"][pid]
            if not np.linalg.norm(f_world):
                continue
            smallest = min(smallest, float(np.linalg.norm(f_world)))
            # The contact's force F moved to the patch's centre is F and the couple (shift × F). Two halves of the patch carry
            # it exactly: F/2 on each, and ± (2 shift / L) of F's part across the pad on the outer and inner half (their
            # centres are L/4 either side), so the resultant and the moment about any point are the contact's.
            fc = R.T @ f_world * load_factor
            perp = fc - float(fc @ t_) * t_
            f_out, f_in = fc / 2 + (2 * shift / L) * perp, fc / 2 - (2 * shift / L) * perp
            cases.append({"name": _state_name(st, pid), "state": st, "contact_force_n": fc.tolist(),
                          "loads": [{"faces": [pt["faces"]["outer"]], "force_n": f_out.tolist()},
                                    {"faces": [pt["faces"]["inner"]], "force_n": f_in.tolist()}]})
        w_own = _mass_upper_g(built, pid) / 1000 * G
        if w_own > WEIGHT_SMALL * smallest:
            raise NotDerivable(f"The weight of {part.label} ({w_own:.2f} N) is not small against its smallest load "
                               f"({smallest:.2f} N), and a gripper duty does not say which way is down: the two together "
                               "are not derived.")
        return {"part": pid, "kind": "finger", "load_factor": load_factor, "statics": ms, "fixed_faces": sorted(fixed),
                "fixed": held, "cases": cases, "pad": pad, "shape": pt["shape"],
                "patch": {"length_mm": pt["length_mm"], "width_mm": pt["width_mm"], "centre_mm": pt["centre_mm"].tolist(),
                          "along_pad": pt["along_pad"].tolist(), "normal": pt["normal"].tolist(),
                          "contact_mm": contact.tolist(), "shift_mm": shift},
                "weights": {"own_n": w_own, "smallest_load_n": smallest, "share_of_smallest_load": w_own / smallest,
                            "left_out": True}}
    # ---- a plate that holds a bearing of the driven shaft
    mine = [b for b in ms["bearings"] if b["plate"] == pid]
    if not mine:
        # a part screwed to a plate that holds a bearing (a spacer) carries part of that bearing's push
        for b in ms["bearings"]:
            plate = b["plate"]
            if plate is None or plate == root:
                continue
            sharing = sorted({i for j in _bolts(built) if plate in j["parts"] for i in j["parts"] - {plate}
                              if built.parts[i].kind == "made"})
            if pid in sharing:
                raise NotDerivable(
                    f"{part.label} is one of {len(sharing)} parts that together carry the push of "
                    f"{built.parts[b['id']].label} on {built.parts[plate].label} on to the rest. Together they carry all of "
                    "it; how much each takes depends on how each one bends (statically indeterminate), and that is "
                    "not derived.")
        return None
    if len(holders) < 2 or not fixed:
        raise NotDerivable(f"{part.label} is joined to the rest by {len(holders)} screw{'s' if len(holders) != 1 else ''}; "
                           "at least two are needed to hold it against a side force in the analysis.")
    extra = set().union(*carried_groups(built, pid), set()) - {b["id"] for b in mine}
    if extra:
        raise NotDerivable(f"{part.label} holds a bearing of the shaft and also carries "
                           f"{', '.join(sorted(built.parts[i].label for i in extra))}; the loads together are not derived.")
    seats = []
    for b in mine:
        faces = _hole_faces(info, np.array(b["seat"]["frame"]), b["seat"]["opening_mm"] / 2)
        ids = sorted(f["id"] for f in faces)
        if not ids:
            raise NotDerivable(f"The seat of {built.parts[b['id']].label} was not found on {part.label}.")
        if set(ids) & set(fixed):
            raise NotDerivable(f"The seat of {built.parts[b['id']].label} on {part.label} would be both held and loaded.")
        seats.append((b, ids))
    cases = []
    for st in ms["states"]:
        if st["kind"] == "blocked_a":
            continue
        cases.append({"name": _state_name(st, pid), "state": st,
                      "loads": [{"faces": ids, "bearing": b["id"],
                                 "force_n": (next(r for r in st["bearings"] if r["id"] == b["id"])["force_n"] * load_factor).tolist()}
                                for b, ids in seats]})
    # Weights. A gripper duty does not say which way is down, and they are not small against the bearing's load, so every
    # direction is covered. The stress of the weights is linear in the direction d they pull, and von Mises is a norm of the
    # stress, so at each point it is a convex function of d: its largest value over the unit ball is at most its largest
    # over the cube that holds the ball, whose 8 corners are (±1, ±1, ±1) in axes along the shaft (two across, one along).
    # Each load case is therefore analysed with the weights pulling toward each corner (a pointwise bound: the 99th
    # percentile is taken of the worst corner at every point, in the solver's envelope, not of each case alone).
    #   Across the shaft: each mass at its own centre along it, its share of the seat from the shaft as a beam on its two
    #   bearings; the seat's own bearing counts on the seat directly (its mass is not on record: a solid steel ring, an upper
    #   bound). The plate's own weight is a body force.
    #   Along the shaft: the thrust of everything the shaft carries is a load on the bearing's stop, not a bending share.
    #   Which stops engage is not known, and the lip's load can relieve other stress as well as add to it, so both ends are
    #   taken, each in its own case: the whole thrust (both bearings and the shaft assembly) on this seat's lip, and none on
    #   it (the opposite stop carries it). Every share between is a mix of the two, and the stress is linear in it, so the
    #   envelope of the two ends covers them all.
    so = _frame(built, f"{ms['shaft']}.axis")
    axis = so[:3, 2] / np.linalg.norm(so[:3, 2])
    s_of = lambda p: float((p - so[:3, 3]) @ axis)  # noqa: E731
    sa, sb = ms["bearings"][0]["s_mm"], ms["bearings"][1]["s_mm"]
    riding = []
    for i in [*ms["on_shaft"], *(b["id"] for b in ms["bearings"])]:
        st_ = s_of(_centre(built.parts[i]))
        wgt = _mass_upper_g(built, i) / 1000 * G
        shares = {b["id"]: (1.0 if b["id"] == i else 0.0 if i in {x["id"] for x in ms["bearings"]}
                            else beam_shares(st_, sa, sb)[j]) for j, b in enumerate(ms["bearings"])}
        riding.append({"part": i, "weight_n": wgt, "station_mm": st_, "share_on_seat": shares[mine[0]["id"]],
                       "share_by_bearing": shares})
    w_own = _mass_upper_g(built, pid) / 1000 * G
    w_thrust = sum(r["weight_n"] for r in riding)
    seat_row = mine[0]["seat"]["through"][0]
    if not seat_row.get("lip_mm"):
        raise NotDerivable(f"The seat of {built.parts[mine[0]['id']].label} on {part.label} has no lip to take a thrust along "
                           "the shaft, so what stops the shaft there is not derived.")
    lip_area = math.pi * ((mine[0]["seat"]["opening_mm"] / 2) ** 2 - (seat_row["lip_opening_mm"] / 2) ** 2)
    seat_axis_pt = np.array(mine[0]["at_mm"], float)
    lips = [f for f in info if f["type"] == "PLANE" and "normal" in f and abs(float(f["normal"] @ axis)) > 1 - 1e-6
            and abs(f["area"] - lip_area) < 1e-3 * lip_area
            and np.linalg.norm((np.array(f["center"]) - seat_axis_pt) - ((np.array(f["center"]) - seat_axis_pt) @ axis) * axis) < 1e-3]
    if len(lips) != 1:
        raise NotDerivable(f"The lip of the seat of {built.parts[mine[0]['id']].label} was not found on {part.label}, so where "
                           "the thrust along the shaft enters it is not derived.")
    lip = lips[0]
    into = -np.array(lip["normal"], float)                 # a thrust that loads the lip pushes into the material
    p_ = np.array(ms["across"], float)
    p_ -= (p_ @ axis) * axis
    p_ /= np.linalg.norm(p_)
    q_ = np.cross(axis, p_)
    w_tr = sum(r["weight_n"] * r["share_by_bearing"][mine[0]["id"]] for r in riding)
    # every corner case is a combination of these basis loads, which `fea_basis` solves once each (superposition)
    seat_unit = lambda v: [{"faces": ids, "bearing": b["id"], "force_n": v.tolist()} for b, ids in seats]  # noqa: E731
    basis = {f"state{i}": {"loads": lc["loads"]} for i, lc in enumerate(cases)}
    basis |= {"p": {"loads": seat_unit(p_)}, "q": {"loads": seat_unit(q_)},
              "lip": {"loads": [{"faces": [lip["id"]], "bearing": mine[0]["id"], "force_n": into.tolist()}]},
              "gp": {"loads": [], "gravity": {"g": 1.0, "direction": p_.tolist()}},
              "gq": {"loads": [], "gravity": {"g": 1.0, "direction": q_.tolist()}},
              "ga": {"loads": [], "gravity": {"g": 1.0, "direction": axis.tolist()}}}
    groups = []
    for li, lc in enumerate(cases):
        group = []
        for sp, sq, sx, engaged in itertools.product((1, -1), (1, -1), (1, -1), (1, 0)):
            d = sp * p_ + sq * q_ + sx * axis
            seat_loads = [{"faces": ids, "bearing": b["id"],
                           "force_n": (next(r for r in lc["loads"] if r["bearing"] == b["id"])["force_n"]
                                       + (sp * p_ + sq * q_) * w_tr * load_factor).tolist()} for b, ids in seats]
            combo = [(f"state{li}", 1.0), ("p", sp * w_tr * load_factor), ("q", sq * w_tr * load_factor),
                     ("gp", load_factor * sp), ("gq", load_factor * sq), ("ga", load_factor * sx)]
            if engaged:
                combo.append(("lip", w_thrust * load_factor))
            group.append({"combo": combo, "name": f"{lc['name']}; weights toward ({sp:+d}, {sq:+d}, {sx:+d}), "
                                  f"{'thrust on the lip' if engaged else 'thrust on the other stop'}", "state": lc["state"],
                          "gravity": {"g": load_factor * math.sqrt(3), "direction": d.tolist()},
                          "loads": seat_loads + ([{"faces": [lip["id"]], "bearing": mine[0]["id"],
                                                   "force_n": (into * w_thrust * load_factor).tolist()}] if engaged else [])})
        groups.append({"name": lc["name"], "cases": group})
    return {"part": pid, "kind": "plate", "load_factor": load_factor, "statics": ms, "fixed_faces": sorted(fixed),
            "fixed": held, "cases": cases, "groups": groups, "seats": seats, "basis": basis,
            "weights": {"own_n": w_own, "riding": riding, "ride_total_n": w_thrust, "transverse_n": w_tr, "thrust_n": w_thrust,
                        "lip_face": lip["id"], "thrust_direction": into.tolist(), "corners": 8, "thrust_paths": 2}}


def _state_name(st: dict, pid: str) -> str:
    what = {"grip": "both fingers on the object", "blocked_a": "finger A stopped, finger B free",
            "blocked_b": "finger B stopped, finger A free"}[st["kind"]]
    return f"{what}, friction at its limit {'toward' if st['s'] > 0 else 'away from'} the tips"


# ----------------------------------------------------------------------------- the grounded part of a wheeled base
PAYLOAD_PATCH_D = 20.0   # mm: the disc a payload presses on (an assumption: the duty gives no footprint)
ON_LINE_TOL = 1e-3       # mm: a centre of gravity this close to the wheels' line stands on the wheels alone


def standing_reactions(weight_n: float, cg: np.ndarray, wheels: list[np.ndarray], supports: list[dict],
                       up: np.ndarray) -> tuple[list[float], dict[str, float], str]:
    """The ground's push on a base with two driven wheels and `supports` [{id, at, gap}], standing
    still on level ground: ([per wheel], {support: N}, how it stands). Raises NotDerivable when
    statics alone does not give them.

    With the centre of gravity on the line between the wheels, the wheels carry everything. Off
    that line by e, the base rocks to that side until the support there touches, at a distance s
    from the line: R_s = W e / s, and the wheels share W − R_s so that moments balance along the
    line. A support on the other side lifts, or would only touch. Two supports on the loaded side,
    or supports touching on both sides, make four contacts: statically indeterminate."""
    if len(wheels) != 2:
        raise NotDerivable(f"the base has {len(wheels)} driven wheel{'s' if len(wheels) != 1 else ''}, and how it stands is "
                           "derived for two")
    d = wheels[1] - wheels[0]
    d = d - (d @ up) * up
    span = float(np.linalg.norm(d))
    if span < 1e-6:
        raise NotDerivable("the two driven wheels touch the ground at one place")
    d = d / span
    n = np.cross(up, d)
    along, e = float((cg - wheels[0]) @ d), float((cg - wheels[0]) @ n)
    rows = [{**s, "s": float((s["at"] - wheels[0]) @ n), "t": float((s["at"] - wheels[0]) @ d)} for s in supports]
    near = [r for r in rows if (t := r.get("tilt", tilt_to_touch(r["gap"], abs(r["s"])))) is not None and t <= TILT_MAX]   # the others carry nothing
    touch = [r for r in rows if r["gap"] <= BELOW_TOL]
    push = {r["id"]: 0.0 for r in rows}
    if any(r["s"] > 0 for r in touch) and any(r["s"] < 0 for r in touch):
        raise NotDerivable("both wheels and supports on both sides of them touch the ground, so how they share the "
                           "weight is statically indeterminate (it depends on how each one gives)")
    rs = t = 0.0
    if abs(e) <= ON_LINE_TOL:
        how = "the centre of gravity is on the line between the wheels, so they carry everything and the supports nothing"
    else:
        side = [r for r in near if r["s"] * e > 0]
        if not side:
            raise NotDerivable(f"the centre of gravity is {abs(e):.1f} mm to one side of the wheels and no support is there")
        if len(side) > 1:
            raise NotDerivable(f"the centre of gravity is {abs(e):.1f} mm to one side of the wheels, where {len(side)} "
                               "supports share the load: statically indeterminate")
        r = side[0]
        if abs(e) > abs(r["s"]):
            raise NotDerivable("the centre of gravity is outside the wheels and supports: the base falls over")
        rs, t = weight_n * e / r["s"], r["t"]
        push[r["id"]] = rs
        how = (f"the centre of gravity is {abs(e):.2f} mm to one side of the wheels, so the base rests on {r['id']} too "
               f"({rs:.2f} N by moments about the wheels' line)")
    two = (weight_n * along - rs * t) / span          # moments about wheel 1, along the line
    one = weight_n - rs - two
    if min(one, two) < -1e-9 * weight_n:              # the ground does not pull
        raise NotDerivable("the centre of gravity is outside the wheels and supports: the base falls over")
    return [max(one, 0.0), max(two, 0.0)], push, how


def _disc_face(shape, at: np.ndarray, diameter: float) -> int | None:
    """The flat face of `shape` that is a whole disc centred at `at`."""
    area = math.pi * diameter ** 2 / 4
    for i, f in enumerate(shape.Faces()):
        if f.geomType() == "PLANE" and abs(f.Area() - area) < 1e-6 * area \
                and np.linalg.norm(np.array(f.Center().toTuple()) - at) < AXIS_TOL:
            return i
    return None


def _imprint(shape, at: np.ndarray, normal: np.ndarray, diameter: float):
    """`shape` with a disc marked on its flat face at `at` (a new edge, no change of form), or None
    when the disc does not lie wholly on material there."""
    import cadquery as cq

    out = shape.split(cq.Face.makeFromWires(cq.Wire.assembleEdges(
        [cq.Edge.makeCircle(diameter / 2, cq.Vector(*at), cq.Vector(*normal))])))
    if len(out.Solids()) != 1 or abs(out.Volume() - shape.Volume()) > 1e-6 * shape.Volume():
        return None
    return out if _disc_face(out, at, diameter) is not None else None


def _imprint_ends(shape, at: np.ndarray, normal: np.ndarray, along: np.ndarray, diameter: float):
    """(`shape` with two more discs, `at` ± d · `along`, d): d is the largest, in 1 mm steps from the
    part's end, at which both lie on material clear of holes and of the disc at `at`. None if there is none."""
    pts = np.array([v.toTuple() for v in shape.Vertices()])
    reach = np.abs((pts - at) @ along)
    d = math.floor(float(reach.max()) - diameter / 2)
    while d > diameter:
        one = _imprint(shape, at + d * along, normal, diameter)
        two = _imprint(one, at - d * along, normal, diameter) if one is not None else None
        if two is not None and all(_disc_face(two, p, diameter) is not None for p in (at, at + d * along)):
            return two, float(d)
        d -= 1
    return None


def base_case(built: Assembled, pid: str, load_factor: float = LOAD_FACTOR, up: str | None = None) -> dict | None:
    """The load cases of the grounded part of a wheeled base, standing still on level ground. None
    when `pid` is not that part. Raises NotDerivable when the part's free body is not determinate.

    The part is a free body in equilibrium: its own weight, the payload, and what each attached
    group (a bracket with its motor and wheel, a skid) passes on through its screws: weights down,
    the ground's push up. So nothing holds it, and the forces must sum to zero by themselves.

    Returns {part, up, load_factor, shape (with the payload's patch marked), cases: [{name, own,
    pay (factors), footprint, how, groups, loads: [{faces, at_mm, force_n}], own_weight}], points, notes}."""
    spec = built.resolved.spec
    part, duty = built.parts.get(pid), spec.duty
    root = spec.ground or spec.parts[0].id
    if part is None or pid != root or part.kind != "made" or duty is None or duty.kind != "wheeled_base":
        return None
    name = part.label
    if len(part.world) != 1:
        raise NotDerivable(f"{name} is {len(part.world)} solids; the analysis takes one.")
    if not load_factor > 0:
        raise NotDerivable("The load factor must be above zero.")
    u = up_direction(built, up)
    if float(u @ up_direction(built)) < 1 - 1e-9:
        raise NotDerivable(f"{name} is analysed standing on its wheels, and `up` is not the duty's up direction.")
    if built.mass["without_mass"]:
        raise NotDerivable(f"{name} carries the whole system, and the mass of {', '.join(built.mass['without_mass'])} is "
                           "not on record. Enter it from the datasheet and this can be calculated.")
    if any(c["id"] == "ground" and c["status"] == "fail" for c in built.checks):
        raise NotDerivable("The system does not stand on the ground (see Ground contact), so the forces on "
                           f"{name} are not derived.")
    if extra := undeclared_contacts(built, u):
        raise NotDerivable(f"The ground's push on the base is not determined: {extra}.")
    forces = [f for f in external_forces(built, u)[0] if f.kind != "reaction"]

    # ---- where the ground can push
    wheels, supports = ground_contacts(built, u)

    # ---- what is attached: each group through the screws of one part, or the split is not determinate
    adj, bolts = graph(built), _holding(built, pid)
    screw_ids = {b["row"]["screw_id"] for b in _bolts(built)}
    shape = part.world[0].shape
    payload = next((f for f in forces if f.kind == "payload" and f.part == pid), None)
    prints: list[tuple[str, list[tuple[np.ndarray, float]]]] = [("", [])]     # (words, [(disc centre, share of the payload)])
    ends = None
    if payload is not None:
        if not duty.payload_on:
            raise NotDerivable(f"The duty does not say where on {name} the payload rests (payload_on), so how it loads "
                               "the part is not derived.")
        fr = _frame(built, duty.payload_on)
        o, z = fr[:3, 3], fr[:3, 2]
        if built.parts[pid].interfaces[duty.payload_on.split(".", 1)[1]].kind != "face" or float(z @ u) < 1 - 1e-9:
            raise NotDerivable(f"The payload is on {duty.payload_on}, which is not a level face it can rest on.")
        shape = _imprint(shape, o, z, PAYLOAD_PATCH_D)
        if shape is None:
            raise NotDerivable(f"The payload's centre is over a hole or an edge of {name} (no flat {PAYLOAD_PATCH_D:g} mm "
                               "disc there), so where it presses on the part is not known.")
        prints = [(f"the payload on one {PAYLOAD_PATCH_D:g} mm disc at its centre", [(o, 1.0)])]
        across = np.cross(u, wheels[-1] - wheels[0])
        if np.linalg.norm(across) > 1e-6:
            across /= np.linalg.norm(across)
            found = _imprint_ends(shape, o, z, across, PAYLOAD_PATCH_D)
            if found is not None:
                shape, ends = found
                prints.append((f"half the payload on a disc {ends:g} mm to the front and half {ends:g} mm to the rear of its centre",
                               [(o + ends * across, 0.5), (o - ends * across, 0.5)]))
    info = fea._faces_info(shape)
    attached = []
    for g in carried_groups(built, pid):
        names = ", ".join(sorted(built.parts[i].label for i in g if i not in screw_ids)) or ", ".join(sorted(g))
        by = sorted((adj[pid] & g) - screw_ids)
        if len(by) > 1:
            raise NotDerivable(f"{names} are joined to {name} through {len(by)} parts ({', '.join(by)}) and to each other: "
                               "a closed loop, and how the load divides between them is not derived.")
        mine = [b for b in bolts if (b["parts"] - {pid}) & g]
        if not mine:
            raise NotDerivable(f"{name} carries {names} through a fit or contact, not through screws; how that load "
                               "enters the part is not modelled.")
        sites = []
        for b in mine:
            faces = _bolt_faces(built, info, pid, b["row"])
            if not faces:
                raise NotDerivable(f"The hole of '{b['row']['title']}' was not found on {name}.")
            sites.append((b["row"], faces, _centroid(faces)))
        attached.append((g, names, sites))

    # ---- the cases: the factor on every load, for each footprint; then on the payload alone, at its centre
    factors = [(load_factor, load_factor)]
    if payload is not None or any(f.kind == "payload" for f in forces):
        if load_factor != 1:
            factors.append((1.0, load_factor))
    cases = []
    for own, pay in factors:
        acting = [Force(f.part, f.vec * (pay if f.kind == "payload" else own), f.at, f.what, f.source, f.kind) for f in forces]
        w = np.array([-float(f.vec @ u) for f in acting])
        cg = (np.array([f.at for f in acting]) * w[:, None]).sum(axis=0) / w.sum()
        try:
            rw, rs, how = standing_reactions(float(w.sum()), cg, wheels, supports, u)
        except NotDerivable as e:
            raise NotDerivable(f"The ground's push on the base is not determined: {e}.") from None
        total = f"statics: the {w.sum():.2f} N this case puts on the ground, {{}}"
        react = [Force(d.wheel, r * u, at, f"ground reaction under {built.parts[d.wheel].label}",
                       total.format("shared by the wheels by the lever rule"), "reaction")
                 for d, at, r in zip(duty.drives, wheels, rw)]
        react += [Force(s["id"], rs[s["id"]] * u, s["at"], f"ground reaction under {built.parts[s['id']].label}",
                        total.format("moments about the line between the wheels"), "reaction")
                  for s in supports if rs[s["id"]]]
        if any(f.part == pid for f in react):
            raise NotDerivable(f"{name} itself rests on the ground, and the patch it rests on is not modelled.")
        groups, loads = [], []
        for g, names, sites in attached:
            fs = [f for f in acting + react if f.part in g]
            pts = np.array([s[2] for s in sites])
            c = pts.mean(axis=0)
            F = sum((f.vec for f in fs), np.zeros(3))
            M = sum((np.cross(f.at - c, f.vec) for f in fs), np.zeros(3))
            if np.linalg.norm(M) <= 1e-6 * sum(np.linalg.norm(f.vec) for f in fs):     # under a millionth of a mm of lever
                M = np.zeros(3)
            share = bolt_group(pts, F, M)
            if share is None:
                raise NotDerivable(
                    f"{names}: held on {name} by {len(sites)} screw{'s' if len(sites) != 1 else ''} on one line, and the "
                    f"load has a moment of {np.linalg.norm(M):.0f} N·mm that forces at the screws cannot carry (contact "
                    "between the faces does, and that is not modelled).")
            screws = [{"title": row["title"], "at_mm": at.tolist(), "force_n": f.tolist(), "faces": sorted(x["id"] for x in faces)}
                      for (row, faces, at), f in zip(sites, share)]
            loads += [{"faces": s["faces"], "at_mm": s["at_mm"], "force_n": s["force_n"]} for s in screws]
            groups.append({"parts": sorted(g), "names": names, "forces": [f.to_json() for f in fs], "resultant_n": F.tolist(),
                           "moment_nmm": M.tolist(), "about_mm": c.tolist(), "screws": screws})
        weight = next(f for f in acting if f.part == pid and f.kind == "weight")
        which = (f"{own:g} × every load" if own == pay else f"{pay:g} × the payload, {own:g} × the weights")
        for where, discs in (prints if own == pay else prints[:1]):
            extra = [{"faces": [_disc_face(shape, p, PAYLOAD_PATCH_D)], "at_mm": p.tolist(),
                      "force_n": (payload.vec * pay * share).tolist()} for p, share in discs]
            cases.append({"name": which + (f", {where}" if where else ""), "own": own, "pay": pay, "footprint": where,
                          "how": how, "groups": groups, "loads": loads + extra, "reactions": [f.to_json() for f in react],
                          "direct": [f.to_json() for f in acting if f.part == pid],
                          "own_weight": {"at_mm": weight.at.tolist(), "force_n": weight.vec.tolist()}})
    points = [s[2] for _, _, sites in attached for s in sites] + [p for _, discs in prints for p, _ in discs]
    return {"part": pid, "up": u.tolist(), "load_factor": load_factor, "shape": shape, "cases": cases,
            "points": np.array(points), "ends_mm": ends, "has_payload": payload is not None,
            "gaps": {s["id"]: s["gap"] for s in supports}}


# ----------------------------------------------------------------------------- the check
def _strength_source(mat: dict) -> list[str]:
    """Where the strength a safety factor rests on comes from, as an assumption line: a plastic's is a typical bulk
    figure with no source on record, and the row says so."""
    from ..materials import strength_basis
    value, kind, source = strength_basis(mat)
    return [f"the {kind} strength used, {value:g} MPa for {mat['name']}: {source}"] if value else []


def _unknown(pid: str, title: str, why: str, **more: Any) -> dict:
    return {"id": f"strength:{pid}", "title": title, "part": pid, "status": "unknown", "basis": "not checked",
            "gate": False, "detail": "Not checked: " + why, **more}


def governing(r: dict, status: str) -> tuple[float | None, str | None]:
    """(the safety factor the verdict rests on, which measure it is) from a check's `results` and `status`: the
    grounded part is judged on the lower of its peak and 99th-percentile factors, every other part on the 99th
    percentile. (None, None) when no verdict was reached (`unknown`): the figures then are diagnostics, not a basis."""
    if status == "unknown":
        return None, None
    p99 = r["safety_factor_p99"]
    g = r.get("safety_factor_governing", p99)
    return g, ("peak (the single highest point)" if g < p99 and g == r["safety_factor"] else "99th percentile")


def judge(sf: float, target_sf: float) -> str:
    """A safety factor under 1 fails whatever was asked."""
    return "fail" if sf < 1 else "pass" if sf >= target_sf else "warn"


def check(built: Assembled, pid: str, load_factor: float = LOAD_FACTOR, target_sf: float = TARGET_SF,
          quality: str = "normal", up: str | None = None, with_field: bool = False) -> dict:
    """The strength check of one made part: a check dict like the build's, plus `loads` (every
    force with its source), `supports` and `results`. `with_field` adds the stress field on the
    part's surface (world coordinates) for a viewer."""
    part = built.parts.get(pid)
    title = f"Strength of {part.label}" if part is not None else f"Strength of {pid}"
    if not load_factor >= MIN_LOAD_FACTOR:     # also false for NaN
        return _unknown(pid, title, f"the load factor must be at least {MIN_LOAD_FACTOR:g}.")
    try:
        mc = mesh_case(built, pid, load_factor)
        if mc is not None:
            return _check_tooth_force(built, part, title, mc, target_sf, quality, with_field)
        gc = _gripper_cases(built, pid, load_factor)
        if gc is not None:
            return _check_gripper(built, part, title, gc, target_sf, quality, with_field)
        bc = base_case(built, pid, load_factor, up)
        if bc is not None:
            return _check_base(built, part, title, bc, target_sf, quality, with_field)
        d = derive(built, pid, load_factor, up)
    except NotDerivable as e:
        return _unknown(pid, title, str(e))
    comp = part.world[0]
    if not fea.available():
        return _unknown(pid, title, "the finite-element mesher is not installed on this server.")
    if comp.mesh_scale > 1:
        return _unknown(pid, title, fea.NO_FEA_ON_THREADS)
    if quality not in QUALITIES:
        quality = "normal"
    shape, mat = comp.shape, get_material(part.material)
    bb = engine.exact_bbox(shape)
    try:
        X, tets, surf, h = fea._mesh_for(shape, quality)
        ids = sorted(set(d["fixed_faces"]) | {i for ld in d["loads"] for i in ld["faces"]})
        fmap = fea._match_faces(shape, surf, ids)

        def tris(face_ids) -> np.ndarray:
            return np.concatenate([surf[fmap[i]][2] for i in face_ids])

        loads = [{"tri": tris(ld["faces"]), "force_n": float(np.linalg.norm(ld["force_n"])), "direction": ld["force_n"]}
                 for ld in d["loads"] if np.linalg.norm(ld["force_n"]) > 1e-9]
        a = fea._analyse_mesh(X, tets, tris(d["fixed_faces"]), loads, mat,
                              {"g": load_factor, "direction": (-np.array(d["up"])).tolist()},
                              (bb.xlen, bb.ylen, bb.zlen))
    except engine.DesignError as e:
        return _unknown(pid, title, f"the analysis did not run: {e}", loads=d["groups"], supports=d["fixed"])
    r = a["results"]
    applied = np.sum([ld["force_n"] for ld in d["loads"]], axis=0) - np.array(d["up"]) * r["body_force_n"]
    off = float(np.linalg.norm(np.array(r["applied_n"]) - applied) / max(np.linalg.norm(applied), 1e-9))
    extra = {"loads": d["groups"], "supports": d["fixed"], "results": {
        "max_von_mises_mpa": r["max_von_mises_mpa"], "p99_von_mises_mpa": r["p99_von_mises_mpa"],
        "safety_factor": r["safety_factor"], "safety_factor_p99": r["safety_factor_p99"],
        "max_displacement_mm": r["max_displacement_mm"], "strength_mpa": a["material"]["strength_mpa"],
        "strength_kind": a["material"]["strength_kind"], "material": a["material"]["name"],
        "applied_n": r["applied_n"], "reaction_n": r["reaction_n"], "equilibrium_error": r["equilibrium_error"],
        "own_weight_n": r["body_force_n"], "load_factor": load_factor, "target_sf": target_sf,
        "mesh": {**a["mesh"], "size_mm": round(h, 3), "quality": quality}}}
    if r["equilibrium_error"] > EQUILIBRIUM_TOL or off > EQUILIBRIUM_TOL:
        return _unknown(pid, title, "the analysis ran but did not balance (the supports' reactions differ from the "
                        f"applied loads by {100 * r['equilibrium_error']:.1f} %, and the loads on the mesh from the "
                        f"derived ones by {100 * off:.1f} %), so its stresses are not reported.", **extra)
    sf, sf_peak = r["safety_factor_p99"], r["safety_factor"]
    status = judge(sf, target_sf)
    n_screws = sum(len(g["screws"]) for g in d["groups"])
    total = np.sum([g["resultant_n"] for g in d["groups"]], axis=0)
    moment = max(float(np.linalg.norm(g["moment_nmm"])) for g in d["groups"])
    lines: dict[str, int] = {}
    for g in d["groups"]:
        for f in g["forces"]:
            line = f"{f['what']}: {np.linalg.norm(f['force_n']):.2f} N with the factor ({f['source']})"
            lines[line] = lines.get(line, 0) + 1
    detail = (
        f"Carrying {'; '.join(g['names'] for g in d['groups'])} at {load_factor:g} × the static loads "
        f"(a net {np.linalg.norm(total):.1f} N and {moment:.0f} N·mm about the screws, through {n_screws} screws), "
        f"{part.label} reaches "
        f"{r['p99_von_mises_mpa']:.2f} MPa (99th percentile von Mises; {r['max_von_mises_mpa']:.2f} MPa at the single "
        f"highest point) against a {a['material']['strength_kind']} strength of {a['material']['strength_mpa']:g} MPa "
        f"for {a['material']['name']}: safety factor {words.factor(sf, 1.0, target_sf)} ({sf_peak:.1f} at the highest point); "
        f"{target_sf:g} is asked. It moves {r['max_displacement_mm']:.3f} mm at most.")
    out = {
        "id": f"strength:{pid}", "title": title, "part": pid, "status": status, "basis": "calculated", "gate": False,
        "detail": detail,
        "formula": "finite elements (linear static, 10-node tetrahedra): K u = f; safety factor = strength / von Mises "
                   "stress (99th percentile by volume). Screw loads: f_i = F / n + ω × r_i with J ω = M (rigid bolt group)",
        "assumptions": [
            f"load factor {load_factor:g} on every static load (handling and bumps): an assumption, not a measurement",
            *[(f"{n} × " if n > 1 else "") + line for line, n in lines.items()],
            f"the part's own weight ({r['body_force_n']:.2f} N with the factor) as a body force",
            "standing still on level ground; driving, braking, impact and fatigue are not included",
            "linear static, small displacements, one isotropic bulk material",
            "held rigidly at " + " and ".join(d["fixed"]) + ": a real bolted face can lift and slip",
            "each carried group is rigid and passes its load to the walls of its screw holes, spread evenly over "
            "each wall; contact pressure between the faces and screw preload are not modelled",
            "the status rests on the 99th-percentile stress, because the highest point sits on an edge of a held or "
            "loaded hole where linear elasticity overstates it; both figures are given",
            *_strength_source(mat),
            *(["a printed part is weaker across its layers (often 50 to 70 % of this strength): not included in the "
               "safety factor"] if "FDM" in mat["process"] else []),
            *d["notes"],
        ],
        "notes": a["notes"], **extra,
    }
    if with_field:
        out["field"] = {"surface": a["surface"], "deform_scale": a["deform_scale"]}
    return out


def _check_tooth_force(built: Assembled, part, title: str, mc: dict, target_sf: float, quality: str,
                       with_field: bool) -> dict:
    """The analysis of `mesh_case`: two load cases on one mesh (the motor's torque one way, then
    the other); the result is the worse of the two."""
    pid, comp, ms, lf = part.id, part.world[0], mc["statics"], mc["load_factor"]
    if not fea.available():
        return _unknown(pid, title, "the finite-element mesher is not installed on this server.")
    if comp.mesh_scale > 1:
        return _unknown(pid, title, fea.NO_FEA_ON_THREADS)
    if quality not in QUALITIES:
        quality = "normal"
    shape, mat = comp.shape, get_material(part.material)
    bb = engine.exact_bbox(shape)
    senses = {+1: "torque one way", -1: "torque the other way"}
    loads_json = [{"bearing": s["bearing"], "share": s["share"], "at_mm": s["at_mm"],
                   "force_n": {senses[k]: v for k, v in s["force_n"].items()}} for s in mc["seats"]]
    try:
        X, tets, surf, h = fea._mesh_for(shape, quality)
        ids = sorted(set(mc["fixed_faces"]) | {i for s in mc["seats"] for i in s["faces"]})
        fmap = fea._match_faces(shape, surf, ids)

        def tris(face_ids) -> np.ndarray:
            return np.concatenate([surf[fmap[i]][2] for i in face_ids])

        cases = [{"name": name, "loads": [{"tri": tris(s["faces"]), "force_n": float(np.linalg.norm(s["force_n"][k])),
                                           "direction": s["force_n"][k]} for s in mc["seats"]]}
                 for k, name in senses.items()]
        a = fea._analyse_mesh(X, tets, tris(mc["fixed_faces"]), [], mat, None, (bb.xlen, bb.ylen, bb.zlen), cases=cases)
    except engine.DesignError as e:
        return _unknown(pid, title, f"the analysis did not run: {e}", loads=loads_json, supports=mc["fixed"])
    r = a["results"]
    worst_eq = worst_off = 0.0
    for (k, _), c in zip(senses.items(), a["cases"]):
        applied = np.sum([s["force_n"][k] for s in mc["seats"]], axis=0)
        worst_eq = max(worst_eq, c["results"]["equilibrium_error"])
        worst_off = max(worst_off, float(np.linalg.norm(np.array(c["results"]["applied_n"]) - applied)
                                         / max(np.linalg.norm(applied), 1e-9)))
    extra = {"loads": loads_json, "supports": mc["fixed"], "results": {
        "max_von_mises_mpa": r["max_von_mises_mpa"], "p99_von_mises_mpa": r["p99_von_mises_mpa"],
        "safety_factor": r["safety_factor"], "safety_factor_p99": r["safety_factor_p99"],
        "max_displacement_mm": r["max_displacement_mm"], "strength_mpa": a["material"]["strength_mpa"],
        "strength_kind": a["material"]["strength_kind"], "material": a["material"]["name"],
        "applied_n": r["applied_n"], "reaction_n": r["reaction_n"], "equilibrium_error": worst_eq,
        "own_weight_n": 0.0, "load_factor": lf, "target_sf": target_sf, "governing_case": r["case"],
        "cases": [{"name": c["name"], "p99_von_mises_mpa": c["results"]["p99_von_mises_mpa"],
                   "max_von_mises_mpa": c["results"]["max_von_mises_mpa"],
                   "safety_factor_p99": c["results"]["safety_factor_p99"]} for c in a["cases"]],
        "tooth_force": {"torque_nmm": ms["torque_nmm"], "pitch_radius_mm": ms["pitch_radius_mm"],
                        "tangential_n": ms["f_t"], "radial_n": ms["f_r"], "resultant_n": ms["force"]},
        "mesh": {**a["mesh"], "size_mm": round(h, 3), "quality": quality}}}
    if worst_eq > EQUILIBRIUM_TOL or worst_off > EQUILIBRIUM_TOL:
        return _unknown(pid, title, "the analysis ran but did not balance (the supports' reactions differ from the "
                        f"applied loads by {100 * worst_eq:.1f} %, and the loads on the mesh from the derived ones by "
                        f"{100 * worst_off:.1f} %), so its stresses are not reported.", **extra)
    sf, sf_peak = r["safety_factor_p99"], r["safety_factor"]
    status = judge(sf, target_sf)
    label = lambda i: built.parts[i].label  # noqa: E731
    seat_words = "; ".join(f"{100 * abs(s['share']):.0f} % of it reaches {label(s['bearing'])}, {lf:g} × that is "
                           f"{np.linalg.norm(s['force_n'][1]):.1f} N on its seat" for s in mc["seats"])
    detail = (
        f"At the motor's holding torque ({ms['torque_nmm']:.0f} N·mm on a pinion of {ms['pitch_radius_mm']:g} mm pitch "
        f"radius) the teeth push on each other with {ms['f_t']:.1f} N along the pitch circle and {ms['f_r']:.1f} N apart, "
        f"{ms['force']:.1f} N together. {label(ms['shaft'])} is a beam on its two bearings: {seat_words}. Held at its "
        f"screw holes, {part.label} reaches {r['p99_von_mises_mpa']:.2f} MPa (99th percentile von Mises; "
        f"{r['max_von_mises_mpa']:.2f} MPa at the single highest point) against a {a['material']['strength_kind']} "
        f"strength of {a['material']['strength_mpa']:g} MPa for {a['material']['name']}: safety factor {words.factor(sf, 1.0, target_sf)} "
        f"({sf_peak:.1f} at the highest point); {target_sf:g} is asked. It moves {r['max_displacement_mm']:.3f} mm at "
        f"most. Both directions of the torque were analysed; these figures are the worse one ({r['case']}).")
    out = {
        "id": f"strength:{pid}", "title": title, "part": pid, "status": status, "basis": "calculated", "gate": False,
        "detail": detail,
        "formula": "F_t = T / r;  F_r = F_t tan α;  bearing shares R_a = F (s_b − s) / (s_b − s_a), R_b = F (s − s_a) / "
                   "(s_b − s_a) (shaft as a beam on two supports);  finite elements (linear static, 10-node tetrahedra): "
                   "K u = f;  safety factor = strength / von Mises stress (99th percentile by volume)",
        "assumptions": [
            f"load factor {lf:g} on the tooth force (shock, a jammed output): an assumption, not a measurement",
            "the motor's whole holding torque on the pinion, as in Tooth strength: the most it holds at standstill",
            f"spur teeth at {ms['pressure_angle_deg']:g}°: no force along the shafts; friction between the teeth left out",
            "the output shaft is a beam on two simple supports at the middle of each bearing (a ball bearing takes no "
            "moment), the force acting at the middle of the face in mesh; positions measured on the placed parts",
            "the load at the output is a pure torque: a side load on the shaft's end (a belt, a wheel, a lever) is not included",
            f"{part.label} is analysed by itself, held rigidly at " + " and ".join(mc["fixed"]) + ". The plates and "
            "spacers are a closed frame, but the bearing's push follows from the shaft alone, and the screws together "
            "must carry all of it; how they share it depends on how the spacers bend, which is not modelled (rigid "
            "holes put more of it on the nearest ones)",
            "the bearing's push is spread evenly over the wall of its seat; a real bearing presses on the half it is "
            "pushed toward, so the pressure right at the seat is higher than shown",
            f"weights are left out of this case: {part.label} and what rides on the shaft weigh {mc['left_out_n']:.2f} N "
            f"at most, under {100 * WEIGHT_SMALL:g} % of the bearing's share of the tooth force (a gear duty does not "
            "say which way is down)",
            "linear static, small displacements, one isotropic bulk material; no fatigue, though this load reverses",
            "the status rests on the 99th-percentile stress, because the highest point sits on an edge of a held or "
            "loaded hole where linear elasticity overstates it; both figures are given",
            *_strength_source(mat),
            *(["a printed part is weaker across its layers (often 50 to 70 % of this strength): not included in the "
               "safety factor"] if "FDM" in mat["process"] else []),
        ],
        "notes": a["notes"], **extra,
    }
    if with_field:
        out["field"] = {"surface": a["surface"], "deform_scale": a["deform_scale"]}
    return out


def _check_gripper(built: Assembled, part, title: str, gc: dict, target_sf: float, quality: str, with_field: bool) -> dict:
    """The analysis of `_gripper_cases`, all on one mesh. A finger's result is its worst load case. A plate's load cases each
    come with the weights pulling toward the 8 corners of a cube around every direction (`groups`): the solver's envelope is
    the worst corner (and thrust path) at every point, and the plate's stress is the 99th percentile of that, per load case, then the worst."""
    pid, comp, ms, lf = part.id, part.world[0], gc["statics"], gc["load_factor"]
    if not fea.available():
        return _unknown(pid, title, "the finite-element mesher is not installed on this server.")
    if comp.mesh_scale > 1:
        return _unknown(pid, title, fea.NO_FEA_ON_THREADS)
    if quality not in QUALITIES:
        quality = "normal"
    shape, mat = gc.get("shape") or comp.shape, get_material(part.material)
    bb = engine.exact_bbox(shape)
    plate = gc["kind"] == "plate"
    groups = gc["groups"] if plate else [{"name": "load cases", "cases": gc["cases"]}]
    every = [c for g in groups for c in g["cases"]]
    for c in every:
        c["patches"] = c.get("loads") or [{"faces": c["faces"], "force_n": c["force_n"]}]
    loads_json = [{"case": c["name"], "loads": [{"faces": p["faces"], "force_n": list(map(float, p["force_n"])),
                                                  **({"bearing": p["bearing"]} if "bearing" in p else {})}
                                                 for p in c["patches"]]} for c in every]
    try:
        X, tets, surf, h = fea._mesh_for(shape, quality)
        ids = sorted(set(gc["fixed_faces"]) | {i for c in every for p in c["patches"] for i in p["faces"]})
        fmap = fea._match_faces(shape, surf, ids)

        def tris(face_ids) -> np.ndarray:
            return np.concatenate([surf[fmap[i]][2] for i in face_ids])

        runs = []
        if plate:
            # superposition: each basis load solved once, each corner case combined from them (see `fea_basis`)
            over = fea_basis.admit(tets, len(gc["basis"]))
            if over:
                return _unknown(pid, title, f"mesh too large for this server: {over}. Try the coarse mesh, or check it on a larger one.")
            bas = fea_basis.Basis(X, tets, tris(gc["fixed_faces"]), mat, {
                k: {"loads": [{"tri": tris(p["faces"]), "force_n": float(np.linalg.norm(p["force_n"])),
                               "direction": list(map(float, p["force_n"]))} for p in v["loads"]], "gravity": v.get("gravity")}
                for k, v in gc["basis"].items()}, surface=with_field)
            w_body = bas.weight["ga"]
            for g in groups:
                grp = fea_basis.Group(bas)      # only the running worst at each point and the governing case are kept
                for c in g["cases"]:
                    grp.add(c["name"], bas.case(c["combo"], body_force_n=lf * math.sqrt(3) * w_body))
                gname, grun = grp.gov
                gcase = next(c for c in g["cases"] if c["name"] == gname)
                notes = bas.notes(grun, [(tris(p["faces"]), float(np.linalg.norm(p["force_n"]))) for p in gcase["loads"]],
                                  gcase["gravity"]["g"], (bb.xlen, bb.ylen, bb.zlen))
                runs.append({"cases": grp.rows, "envelope": grp.envelope(), "results": grun["results"], "corner": gname,
                             "material": {"strength_mpa": bas.strength, "strength_kind": "yield" if mat.get("yield_mpa") else "tensile",
                                          "name": mat["name"]},
                             "mesh": {"vertices": int(bas.mdl.m.nvertices), "elements": int(bas.mdl.m.nelements),
                                      "dofs": int(bas.mdl.ndof), "element": "10-node quadratic tetrahedron"},
                             "notes": notes, "_gov": grun if with_field else None})
        for g in ([] if plate else groups):
            cases = [{"name": c["name"], "gravity": c.get("gravity"),
                      "loads": [{"tri": tris(p["faces"]), "force_n": float(np.linalg.norm(p["force_n"])),
                                 "direction": list(map(float, p["force_n"]))} for p in c["patches"]]}
                     for c in g["cases"]]
            runs.append(fea._analyse_mesh(X, tets, tris(gc["fixed_faces"]), [], mat, None, (bb.xlen, bb.ylen, bb.zlen), cases=cases))
    except engine.DesignError as e:
        return _unknown(pid, title, f"the analysis did not run: {e}", loads=loads_json, supports=gc["fixed"])
    worst_eq = worst_off = 0.0
    for c, got in zip(every, [x for a_ in runs for x in a_["cases"]]):
        applied = np.sum([p["force_n"] for p in c["patches"]], axis=0)
        bf = got["results"].get("body_force_n", 0.0)
        if c.get("gravity"):      # the reported total holds the plate's own weight too
            d = np.array(c["gravity"]["direction"], float)
            applied = applied + d / np.linalg.norm(d) * bf
        worst_eq = max(worst_eq, got["results"]["equilibrium_error"])
        worst_off = max(worst_off, float(np.linalg.norm(np.array(got["results"]["applied_n"]) - applied)
                                         / max(np.linalg.norm(applied), 1e-9)))
    a = runs[0]
    strength_mpa = a["material"]["strength_mpa"]
    if plate:
        envs = [r["envelope"] for r in runs]
        gi = max(range(len(envs)), key=lambda i: envs[i]["p99_von_mises_mpa"])
        if with_field:      # the surface is encoded once, for the winning group only; the others' fields are dropped
            runs[gi].update(bas.field(runs[gi]["_gov"], (bb.xlen, bb.ylen, bb.zlen)))
        for r_ in runs:
            r_.pop("_gov", None)
        p99 = envs[gi]["p99_von_mises_mpa"]
        peak = max(e["max_von_mises_mpa"] for e in envs)
        r0 = runs[gi]["results"]
        governing = f"{groups[gi]['name']}, the weights toward the worst corner at each point"
        disp = max(r["envelope"]["max_displacement_mm"] for r in runs)
    else:
        gi = 0
        r0 = a["results"]
        p99, peak = r0["p99_von_mises_mpa"], r0["max_von_mises_mpa"]
        governing = r0["case"]
        disp = r0["max_displacement_mm"]
    sf, sf_peak = (strength_mpa / p99 if p99 > 1e-300 else fea_basis.SF_MAX), (strength_mpa / peak if peak > 1e-300 else fea_basis.SF_MAX)
    sf, sf_peak = min(sf, fea_basis.SF_MAX), min(sf_peak, fea_basis.SF_MAX)
    weights = dict(gc["weights"])
    if plate:
        weights["bound"] = {"corners": 8, "thrust_paths": 2, "pointwise": True, "peak_stress_mpa": peak, "p99_stress_mpa": p99,
                            "rule": "per load case, the solver's envelope (worst of the 8 corners, each with the thrust on the lip and with none, at each point), then its "
                                    "99th percentile by volume; the worst load case"}
    extra = {"loads": loads_json, "supports": gc["fixed"], "results": {
        "max_von_mises_mpa": peak, "p99_von_mises_mpa": p99,
        "safety_factor": sf_peak, "safety_factor_p99": sf,
        "max_displacement_mm": disp, "strength_mpa": strength_mpa,
        "strength_kind": a["material"]["strength_kind"], "material": a["material"]["name"],
        "applied_n": r0["applied_n"], "reaction_n": r0["reaction_n"], "equilibrium_error": worst_eq,
        "own_weight_n": weights["own_n"], "load_factor": lf, "target_sf": target_sf, "governing_case": governing,
        "cases": [{"name": c["name"], "p99_von_mises_mpa": c["results"]["p99_von_mises_mpa"],
                   "max_von_mises_mpa": c["results"]["max_von_mises_mpa"],
                   "safety_factor_p99": c["results"]["safety_factor_p99"]} for r in runs for c in r["cases"]],
        "weights": weights,
        **({"patch": gc["patch"]} if gc.get("patch") else {}),
        "gripper": {"torque_nmm": ms["torque_nmm"], "pitch_radius_mm": ms["pitch_radius_mm"],
                    "grip_force_n": ms["grip_force_n"], "efficiency": ms["efficiency"], "friction": ms["friction"]},
        "mesh": {**a["mesh"], "size_mm": round(h, 3), "quality": quality}}}
    if worst_eq > EQUILIBRIUM_TOL or worst_off > EQUILIBRIUM_TOL:
        return _unknown(pid, title, "the analysis ran but did not balance (the supports' reactions differ from the "
                        f"applied loads by {100 * worst_eq:.1f} %, and the loads on the mesh from the derived ones by "
                        f"{100 * worst_off:.1f} %), so its stresses are not reported.", **extra)
    status = judge(sf, target_sf)
    T = ms["torque_nmm"]
    top = max(gc["cases"], key=lambda c: float(np.linalg.norm(np.sum([p["force_n"] for p in (c.get("loads") or [c])], axis=0))))
    push = float(np.linalg.norm(np.sum([p["force_n"] for p in (top.get("loads") or [top])], axis=0)))
    standstill = ("The gears' torque balance is closed at standstill, where a mesh dissipates nothing, so the tooth force is "
                  "the same on both gears and the finger's push is the whole torque's (efficiency 1): these loads are the "
                  f"larger ones; the build's Grip force keeps the duty's efficiency {ms['efficiency']:g}, a lower figure. "
                  "No loss couple is needed.")
    if plate:
        w = gc["weights"]
        what = (f"The shaft turns {built.parts[ms['shaft']].label} through its two bearings, so the forces on it (the gears' "
                f"teeth, up to {max(s['f_t'] for s in ms['states']):.1f} N along the pitch circle, and finger B's push on the "
                f"object) reach {part.label} through the bearing's seat: up to {push:.1f} N there with the load factor "
                f"{lf:g} ({top['name']}), before the weights.")
        assumptions_load = [
            "the bearing's push is spread evenly over the wall of its seat; a real bearing presses on the half it is "
            "pushed toward, so the pressure right at the seat is higher than shown",
            f"weights: a gripper duty does not say which way is down. Across the shaft, what rides on it ({w['ride_total_n']:.2f} N; "
            "each part at its own centre along the shaft, the seat's own bearing directly on the seat; a ball bearing's mass "
            f"is not on record, so it is counted as a solid steel ring, an upper bound) puts {w['transverse_n']:.2f} N on this "
            f"seat. Along the shaft, which stops take the thrust is not known, so two ends are both analysed: the whole "
            f"{w['thrust_n']:.2f} N on this seat's lip, and none on it (the opposite stop takes it); any share between is a mix "
            "of the two, and the stress is linear in the share. The plate's own "
            f"{w['own_n']:.2f} N is a body force. Every direction is covered by the 8 corners of a cube around them (each "
            "analysed, the worst corner taken at every point before the percentile); the cube is larger than the sphere of "
            "directions, so this is conservative"]
        ending = (f"{len(gc['cases'])} load cases, each with the weights toward 8 corners and the thrust on the lip or not (16 cases), were analysed; these figures are "
                  f"the worst ({governing}).")
    else:
        pt, w = gc["patch"], gc["weights"]
        what = (f"The motor's holding torque presses each finger with up to {max(float(np.linalg.norm(c['state']['finger_force'][pid])) for c in gc['cases']):.1f} N "
                f"at the contact the Grip force check found (the build's Grip force, with its efficiency, is {ms['grip_force_n']:.2f} N "
                f"per finger). The largest load on {part.label} is {push:.1f} N with the load factor {lf:g} ({top['name']}), "
                f"applied at the contact as the same force and moment on a {pt['length_mm']:g} × {pt['width_mm']:g} mm patch "
                "whose outer end is that contact. Its own weight "
                f"({w['own_n']:.2f} N) is left out: {100 * w['share_of_smallest_load']:.1f} % of the smallest load on it, "
                f"under {100 * WEIGHT_SMALL:g} %.")
        assumptions_load = [
            f"the contact's force and moment are carried by a {pt['length_mm']:g} × {pt['width_mm']:g} mm patch whose outer end "
            "is the contact point the Grip force check found (as wide as the pad and as long as wide, at most half the pad: "
            "the contact is not a line, and the geometry gives no narrower figure). The force is moved to the patch's centre "
            f"({pt['shift_mm']:.2f} mm inboard) with its couple, carried exactly by two halves of the patch (the outer half "
            "takes more, the inner half a pull): the resultant and the moment about any point are the contact's",
            f"friction at its limit: the load along the finger is tan(atan μ − s δ) times the load across it (μ = {ms['friction']:g}, "
            "δ the pad's measured tilt off the object's side, s = ±1 for a pull toward and away from the tips), a force on the "
            "friction cone at that tilt; both ways analysed, so the payload's weight and its direction are not needed",
            f"the finger's own weight ({w['own_n']:.2f} N) is left out: it is {100 * w['share_of_smallest_load']:.1f} % of the "
            f"smallest load on it, under {100 * WEIGHT_SMALL:g} %"]
        ending = f"{len(gc['cases'])} load cases were analysed; these figures are the worst ({governing})."
    detail = (what + " " + standstill + f" Held at {' and '.join(gc['fixed'])}, {part.label} reaches {p99:.2f} MPa (99th "
              f"percentile von Mises; {peak:.2f} MPa at the single highest point) against a "
              f"{a['material']['strength_kind']} strength of {strength_mpa:g} MPa for {a['material']['name']}: "
              f"safety factor {words.factor(sf, 1.0, target_sf)} ({sf_peak:.1f} at the highest point); {target_sf:g} is asked. "
              f"It moves {disp:.3f} mm at most. {ending}")
    out = {
        "id": f"strength:{pid}", "title": title, "part": pid, "status": status, "basis": "calculated", "gate": False,
        "detail": detail,
        "formula": "T = F_a A_a + F_t r_1;  F_t r_2 = F_b A_b (standstill, η = 1);  F_r = F_t tan α;  bearing shares from the "
                   "shaft as a beam on two supports;  finite elements (linear static, 10-node tetrahedra): K u = f;  safety "
                   "factor = strength / von Mises stress (99th percentile by volume)",
        "assumptions": [
            f"the motor's holding torque ({T / 10:g} N·cm, datasheet) is the most it gives at standstill; load factor {lf:g} "
            "on every force (shock, a jammed finger): an assumption, not a measurement",
            f"friction {ms['friction']:g} is the duty's assumption; spur teeth at {ms['pressure_angle_deg']:g}°: no force along "
            "the shafts; friction between the teeth left out. At standstill the mesh loses nothing: each gear's torque balance "
            f"has efficiency 1, so these loads are larger than the build's Grip force (efficiency {ms['efficiency']:g}) gives",
            "the fingers are rigid and the grip is the one the Grip force check found at the object's width: the forces' "
            "lever arms are the ones it measured",
            *assumptions_load,
            f"{part.label} is analysed by itself, held rigidly at " + " and ".join(gc["fixed"]) + "; how the screws share the "
            "load depends on how the parts bend, which is not modelled",
            "linear static, small displacements, one isotropic bulk material; no fatigue",
            "the status rests on the 99th-percentile stress, because the highest point sits on an edge of a held or "
            "loaded hole where linear elasticity overstates it; both figures are given",
            *_strength_source(mat),
            *(["a printed part is weaker across its layers (often 50 to 70 % of this strength): not included in the "
               "safety factor"] if "FDM" in mat["process"] else []),
        ],
        "notes": ([f"The notes below are those of one corner case, the worst of its load state ({runs[gi]['corner']}); the safety "
                   f"factor above is taken from the envelope of all the corners, whose 99th percentile is {p99:.3g} MPa."]
                  if plate else []) + (runs[gi]["notes"] if plate else a["notes"]), **extra,
    }
    if with_field:
        out["field"] = {"surface": runs[gi]["surface"], "deform_scale": runs[gi]["deform_scale"]}
    return out


def _without_rigid_motion(a: dict, displacement: str) -> tuple[np.ndarray, float]:
    """(the surface's displacement with its best-fitting rigid motion taken out, area-weighted least
    squares; the largest of it). A part that nothing holds has no other position to measure from."""
    def arr(s: str, t) -> np.ndarray:
        return np.frombuffer(base64.b64decode(s), dtype=t).reshape(-1, 3)

    P, T = arr(a["surface"]["positions"], np.float32).astype(float), arr(a["surface"]["indices"], np.uint32)
    U = arr(displacement, np.float32).astype(float)
    area = np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1)
    w = np.zeros(len(P))
    for k in range(3):
        np.add.at(w, T[:, k], area)
    r = P - (P * w[:, None]).sum(axis=0) / w.sum()
    A = np.zeros((len(P), 3, 6))
    A[:, 0, 0] = A[:, 1, 1] = A[:, 2, 2] = 1.0
    A[:, 1, 3], A[:, 2, 3] = -r[:, 2], r[:, 1]
    A[:, 0, 4], A[:, 2, 4] = r[:, 2], -r[:, 0]
    A[:, 0, 5], A[:, 1, 5] = -r[:, 1], r[:, 0]
    s = np.sqrt(w)[:, None, None]
    q, *_ = np.linalg.lstsq((A * s).reshape(-1, 6), (U * s[:, 0]).ravel(), rcond=None)
    V = U - A @ q
    return V, float(np.linalg.norm(V, axis=1).max())


def _check_base(built: Assembled, part, title: str, bc: dict, target_sf: float, quality: str, with_field: bool,
                hold: int = 0) -> dict:
    """The analysis of `base_case`: every case on one mesh. The loads balance by themselves; one
    mesh triangle far from all of them is held so that the equations have one solution, and it
    carries only what the mesh's rounding leaves over, which is measured and reported. `hold`
    picks another triangle (0 the farthest): the result must not depend on it."""
    pid, lf, cases, shape = part.id, bc["load_factor"], bc["cases"], bc["shape"]
    if not fea.available():
        return _unknown(pid, title, "the finite-element mesher is not installed on this server.")
    if part.world[0].mesh_scale > 1:
        return _unknown(pid, title, fea.NO_FEA_ON_THREADS)
    if quality not in QUALITIES:
        quality = "normal"
    mat, bb, u = get_material(part.material), engine.exact_bbox(shape), np.array(bc["up"])
    size = (bb.xlen, bb.ylen, bb.zlen)
    supports = ["nothing: the forces on it balance (one small triangle of the mesh is held, only to fix its place)"]
    try:
        X, tets, surf, h = fea._mesh_for(shape, quality)
        ids = sorted({i for c in cases for ld in c["loads"] for i in ld["faces"]})
        fmap = fea._match_faces(shape, surf, ids)

        def tris(face_ids) -> np.ndarray:
            return np.concatenate([surf[fmap[i]][2] for i in face_ids])

        loaded = set(fmap.values())
        free = np.concatenate([t for s, (_, _, t) in surf.items() if s not in loaded and len(t)])
        far = np.linalg.norm(X[free].mean(axis=1)[:, None] - bc["points"][None], axis=2).min(axis=1)
        held = free[np.argsort(-far, kind="stable")[hold]][None]
        a = fea._analyse_mesh(X, tets, held, [], mat, None, size, cases=[
            {"name": c["name"], "gravity": {"g": c["own"], "direction": (-u).tolist()},
             "loads": [{"tri": tris(ld["faces"]), "force_n": float(np.linalg.norm(ld["force_n"])), "direction": ld["force_n"]}
                       for ld in c["loads"] if np.linalg.norm(ld["force_n"]) > 1e-9]} for c in cases])
    except engine.DesignError as e:
        return _unknown(pid, title, f"the analysis did not run: {e}", loads=cases[0]["groups"], supports=supports)

    # ---- what the held triangle carries: the net force (from the solver) and the net moment of the loads as meshed
    corner = X[tets]
    vol = np.abs(np.linalg.det(corner[:, 1:] - corner[:, :1])) / 6
    middle, length = (corner.mean(axis=1) * vol[:, None]).sum(axis=0) / vol.sum(), max(size)
    rows, worst = [], 0.0
    for c, got in zip(cases, a["cases"]):
        r = got["results"]
        M = np.zeros(3)                                   # about the part's own centre: its weight has no moment there
        for ld in c["loads"]:
            t = X[tris(ld["faces"])]
            ar = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
            M += np.cross((t.mean(axis=1) * ar[:, None]).sum(axis=0) / ar.sum() - middle, ld["force_n"])
        down = float(np.linalg.norm(np.sum([f["force_n"] for f in c["reactions"]], axis=0)))
        net = float(max(np.linalg.norm(r["applied_n"]), np.linalg.norm(r["reaction_n"])))
        solver = float(np.linalg.norm(np.add(r["applied_n"], r["reaction_n"])))
        error = max(net, solver, float(np.linalg.norm(M)) / length) / down
        worst = max(worst, error)
        V, bend = _without_rigid_motion(a, got["displacement"])
        rows.append({"name": c["name"], "own_factor": c["own"], "payload_factor": c["pay"], "how_it_stands": c["how"],
                     "ground_n": down, "p99_von_mises_mpa": r["p99_von_mises_mpa"], "max_von_mises_mpa": r["max_von_mises_mpa"],
                     "safety_factor_p99": r["safety_factor_p99"], "max_displacement_mm": bend, "net_force_n": net,
                     "net_moment_nmm": float(np.linalg.norm(M)), "reactions": c["reactions"], "_field": V})
    fields = [r.pop("_field") for r in rows]
    gi = max(range(len(rows)), key=lambda i: rows[i]["p99_von_mises_mpa"])
    gov, r = cases[gi], a["cases"][gi]["results"]
    p99, peak = rows[gi]["p99_von_mises_mpa"], max(c["max_von_mises_mpa"] for c in rows)
    bend, strength = max(c["max_displacement_mm"] for c in rows), a["material"]["strength_mpa"]
    sf, sf_peak = strength / p99, strength / peak
    extra = {"loads": gov["groups"] + [{"parts": [pid], "names": part.label, "forces": gov["direct"], "screws": []}],
             "supports": supports, "results": {
        "max_von_mises_mpa": peak, "p99_von_mises_mpa": p99, "safety_factor": sf_peak, "safety_factor_p99": sf,
        "max_displacement_mm": bend, "strength_mpa": strength,
        "strength_kind": a["material"]["strength_kind"], "material": a["material"]["name"],
        "applied_n": r["applied_n"], "reaction_n": r["reaction_n"], "equilibrium_error": worst,
        "own_weight_n": r["body_force_n"], "load_factor": lf, "target_sf": target_sf, "governing_case": gov["name"],
        "cases": rows, "mesh": {**a["mesh"], "size_mm": round(h, 3), "quality": quality}}}
    if worst > EQUILIBRIUM_TOL:
        return _unknown(pid, title, "the analysis ran but the loads on the mesh did not balance (they are off by "
                        f"{100 * worst:.1f} % of the weight), so its stresses are not reported.", **extra)
    # the 99th percentile leaves out 1 % of the volume, which on a large plate can be the whole area round a
    # bracket's screws; nothing is held rigidly here, so the highest point is no artefact of a support: both count
    low = min(sf, sf_peak)
    status = judge(low, target_sf)
    # the factor the verdict rests on, so a card can show that one beside it (not the 99th percentile alone)
    extra["results"]["safety_factor_governing"] = low
    screws = [s for g in gov["groups"] for s in g["screws"]]
    top = max(screws, key=lambda s: abs(float(np.dot(s["force_n"], u))), default=None)
    ground = "; ".join(f"{f['what'].removeprefix('ground reaction under ')} {np.linalg.norm(f['force_n']):.2f} N"
                       for f in gov["reactions"])
    lines: dict[str, int] = {}
    for f in [f for g in gov["groups"] for f in g["forces"]] + gov["direct"]:
        line = f"{f['what']}: {np.linalg.norm(f['force_n']):.2f} N in the governing case ({f['source']})"
        lines[line] = lines.get(line, 0) + 1
    few = [f"{i} clears the ground by {g:.2f} mm" for i, g in bc["gaps"].items() if g > BELOW_TOL]
    detail = (
        f"Standing on level ground, {part.label} is held by nothing: its own weight, "
        + ("the payload " if bc["has_payload"] else "")
        + f"and what the parts screwed to it pass on balance. In the governing case ({gov['name']}) the ground pushes up with "
        f"{rows[gi]['ground_n']:.2f} N ({ground}); {gov['how']}. "
        + (f"The most one screw pulls or pushes on it is {abs(float(np.dot(top['force_n'], u))):.1f} N ({top['title']}). " if top else "")
        + f"{part.label} reaches {p99:.2f} MPa (99th percentile von Mises; {peak:.2f} MPa at the single highest point) "
        f"against a {a['material']['strength_kind']} strength of {strength:g} MPa for {a['material']['name']}: safety factor "
        f"{words.factor(low, 1.0, target_sf)} (the lower of the two: {'at the highest point' if low == sf_peak else 'at the 99th percentile'}; "
        f"{words.factor(max(sf, sf_peak), 1.0, target_sf)} {'at the 99th percentile' if low == sf_peak else 'at the highest point'}); {target_sf:g} is asked of both. It bends {bend:.3f} mm at most. "
        + (f"{len(rows)} load cases were analysed; each figure is the worst of them." if len(rows) > 1 else ""))
    out = {
        "id": f"strength:{pid}", "title": title, "part": pid, "status": status, "basis": "calculated", "gate": False,
        "detail": detail,
        "formula": "ΣF = 0, ΣM = 0 on the whole base: the support on the centre of gravity's side of the wheels' line "
                   "carries W e / s, the wheels the rest by the lever rule. Screw loads: f_i = F / n + ω × r_i with J ω = M (rigid bolt group). Finite elements "
                   "(linear static, 10-node tetrahedra): K u = f; safety factor = strength / von Mises stress",
        "assumptions": [
            f"load factor {lf:g} (handling and bumps): an assumption, not a measurement"
            + ("; cases analysed: " + " | ".join(c["name"] for c in rows) if len(rows) > 1 else ""),
            *[(f"{n} × " if n > 1 else "") + line for line, n in lines.items()],
            "its own weight acts through its whole volume (a body force)",
            "standing still on level ground; driving, braking, a slope, one wheel off the ground, being lifted or dropped, "
            "impact and fatigue are not included",
            *(["a support that is not needed for balance carries nothing"
               + (f" ({'; '.join(few)}); the small tilt before one touches is left out" if few else "")] if bc["gaps"] else []),
            *([f"the duty gives the payload's centre, not its footprint: it is put on a {PAYLOAD_PATCH_D:g} mm disc under its "
               "centre (no footprint between the wheels bends the part more from wheel to wheel)"
               + (f" and, as a second case, half each on two such discs {bc['ends_mm']:g} mm to the front and rear (the farthest that "
                  "lie on the face clear of holes; this bends the ends most)" if bc["ends_mm"] else
                  "; a payload resting near the part's ends is not covered (no place for it was found)")
               + ". A payload off its stated centre, or over the part's edge, is not covered",
               "the payload's height does not matter standing level: its weight acts straight down through its centre"]
              if bc["has_payload"] else []),
            "nothing holds the part, so no support adds or hides stress: one mesh triangle far from the loads is held to fix "
            f"its place, and it carries {100 * worst:.3f} % of the weight or less (the mesh's rounding)",
            "each attached group is rigid and passes its load to the walls of its screw holes, spread evenly over each wall; "
            "contact pressure between the faces and screw preload are not modelled (contact would take the pushing side of "
            "a bracket's moment at a longer lever, so the screws' forces here are on the high side)",
            "whether the screw threads hold in the part is not part of this result",
            "the movement is the part's bending alone: the best-fitting rigid motion of its surface is taken out",
            "linear static, small displacements, one isotropic bulk material",
            "the status needs the target at the 99th-percentile stress and at the highest point too: on a large plate the "
            "highest 1 % of the volume can be the whole area round a bracket's screws, and the percentile uses each element's "
            "average, which in a plate one or two elements thick is below the bending stress at its surface",
            *_strength_source(mat),
            *(["a printed part is weaker across its layers (often 50 to 70 % of this strength): not included in the "
               "safety factor"] if "FDM" in mat["process"] else []),
        ],
        "notes": [n for n in a["notes"] if not n.startswith(("Large deflection", "The peak stress"))]
                 + ([f"Large deflection: {bend:.3g} mm is beyond small-displacement theory; treat these numbers as approximate."]
                    if bend > 0.05 * length else []),
        **extra,
    }
    if with_field:
        out["field"] = {"surface": {**a["surface"], "displacement": fea._b64(fields[gi].astype(np.float32))},
                        "deform_scale": 0.08 * float(np.linalg.norm(size)) / max(rows[gi]["max_displacement_mm"], 1e-12)}
    return out


def plan(built: Assembled, pid: str, load_factor: float = LOAD_FACTOR, up: str | None = None) -> str | None:
    """Why `check` would give this part no result, found the way `check` finds it but without a finite-element
    solve: the reason as `check` would word it, or None when the loads can be derived and the part will be
    analysed. For saying so before a run; whether the solve then balances is only known by running it."""
    if not load_factor > 0:
        return "the load factor must be above zero."
    part = built.parts.get(pid)
    try:
        if mesh_case(built, pid, load_factor) is None and _gripper_cases(built, pid, load_factor) is None \
                and base_case(built, pid, load_factor, up) is None:
            derive(built, pid, load_factor, up)
    except NotDerivable as e:
        return str(e)
    if part is not None and not fea.available():
        return "the finite-element mesher is not installed on this server."
    if part is not None and part.world and part.world[0].mesh_scale > 1:
        return fea.NO_FEA_ON_THREADS
    return None


def strength_plan(raw: Any, options: dict | None = None) -> dict:
    """The worker job `system_strength_plan`: for each made part, whether a strength run will analyse it and,
    when not, why. Nothing is solved."""
    from .view import _assemble

    o = options or {}
    built = _assemble(raw)
    lf = float(o.get("load_factor") or LOAD_FACTOR)
    rows = [{"part": p.id, "label": p.label, "why_not": plan(built, p.id, lf, o.get("up") or None)}
            for p in built.parts.values() if p.kind == "made"]
    from .package import STRENGTH_BUDGET_S

    return {"load_factor": lf, "budget_s": STRENGTH_BUDGET_S, "parts": rows}


def strength_view(raw: Any, part: str, options: dict | None = None) -> dict:
    """The worker job `system_strength`: build the system, then check one part. Options:
    load_factor, target_sf, quality, up, field (include the stress field)."""
    from .view import _assemble

    o = options or {}
    built = _assemble(raw)
    return {"part": part, "check": check(
        built, part, float(o.get("load_factor") or LOAD_FACTOR), float(o.get("target_sf") or TARGET_SF),
        str(o.get("quality") or "normal"), o.get("up") or None, bool(o.get("field")))}
