"""How a built system moves, and what its moving parts run into on the way.

`plan` derives the motion from the machine itself, never from its name: every motor whose housing is screwed to the
fixed part turns its own shaft; what is fixed to that shaft turns with it (a bore the shaft cannot turn in, measured on
the solids; a set screw that presses on it; screws between parts); a spur gear that meshes with a turning one turns the
other way at the ratio of their teeth, and takes along what is fixed to it. Everything else stands still. A gripper
swings between its open position and the object, as its duty's checks turned it (gripper.py). What cannot be derived is
said (`reason`), and then there is no motion to show. One thing is assumed, and named when it is: a part that sits on a
motor's shaft (or on the shaft the duty calls the output) with nothing to fix it there is turned as if it were fixed.

`check` then steps the solids through that motion and intersects the moving ones with everything else. It says how many
positions it tested. A build does not wait for it. Once it has run, its result is a check of the machine like the others
(`row`), with a title of its own; it reads none of them and changes none.

Gear teeth in mesh. FORGE's gears are drawn with backlash, each tooth in the middle of the other gear's gap, and
interference.py's rule for them is the rule for any two parts: they may touch, they may not share volume. The same rule
is used here at positions across one whole tooth pitch, after which the pattern repeats, and the smallest gap between
the two gears is measured at each: teeth that mesh keep it above zero and nearly constant. In use one flank closes that
gap and pushes; the parts are not drawn pushed together.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Extrema import Extrema_ExtFlag_MIN

from .. import assembly as asm
from .. import engine
from . import gears, retention, running, validate
from .frames import inverse, location
from .gripper import turn
from .library import LIBRARY

log = logging.getLogger("forge.systems")

POSITIONS = 24         # over a full turn, or over a gripper's way to the object
TEETH_POSITIONS = 12   # over one tooth pitch of a pair in mesh
FINE_DEG = 2.0         # a pair whose paths cross is stepped this finely until it meets
ONSET_DEG = 0.05       # and the angle where it meets is narrowed to this
TRAVEL = 1.5           # mm: between two positions, solids nearer than this are looked at again each time they have gone this far
BUDGET_S = 120.0       # the stepping stops here and says how far it got
KEYED_DEG = 15.0       # a bore the shaft cannot turn this far in, either way, carries it round
PLAY_MAX = 0.6         # mm on the diameter: a hole wider than this round a shaft is an opening, not a fit
AXIS_TOL = 0.01        # mm
TILT_TOL = 1e-4        # of a unit vector


class Still(Exception):
    """Why no motion is shown, as a sentence."""


@dataclass
class Rotor:
    """Everything that turns as one piece: about the line through `origin` along `axis`, by `rate` degrees for each
    degree its motor's shaft turns about its own axis (pointing out of the motor)."""
    motor: str
    origin: np.ndarray
    axis: np.ndarray
    rate: float
    nodes: set = field(default_factory=set)
    lead: str = ""
    how: list[dict] = field(default_factory=list)      # [{part, by, words}], in the order it was found
    mesh: tuple[str, str] | None = None                # (the gear that drives it, its own gear)


# ------------------------------------------------------------------------------------------------ what turns with what
def _motors(spec) -> list[str]:
    return [p.id for p in spec.parts if p.hardware and LIBRARY[p.hardware].category == "Motors"]


def _is(spec, pid: str, category: str) -> bool:
    p = spec.part(pid)
    return bool(p and p.hardware and LIBRARY[p.hardware].category == category)


class _Links:
    """Reads, from the mates, the joints and the solids, which parts are fixed to which shafts."""

    def __init__(self, built):
        self.spec, self.parts, self.joints = built.resolved.spec, built.parts, built.joints
        self.body = retention.bodies(self.parts, self.joints)
        self.ground = self.spec.ground or self.spec.parts[0].id
        self.fixed = self.body[self.ground]
        self.of: dict[str, list[str]] = {}
        for pid, b in self.body.items():
            self.of.setdefault(b, []).append(pid)
        self.pairs = self._on_shafts()
        self._grip: dict[tuple, tuple[str, str] | None] = {}

    def shaft_node(self, pid: str):
        """A motor's shaft is a solid of its own, which turns in the housing; any other shaft is its part."""
        p = self.parts[pid]
        own = pid in self._motor_ids and len(p.world) > 1
        return ("shaft", pid) if own else self.body[pid]

    def frame(self, pid: str, name: str) -> np.ndarray:
        return self.parts[pid].transform @ self.parts[pid].interfaces[name].matrix()

    def label(self, pid: str) -> str:
        return self.parts[pid].label

    def _on_shafts(self) -> list[tuple[str, str, str, float]]:
        """[(the part with the shaft, its interface, the part round it, play on the diameter)]: a mate puts the part on the
        shaft, or the shaft is a motor's, and a hole of that part really is round the shaft."""
        self._motor_ids = set(_motors(self.spec))
        out, seen = [], set()
        for m in self.spec.mates:
            a, b = m.a.split(".", 1), m.b.split(".", 1)
            for (s, sn), (h, _) in ((a, b), (b, a)):
                i = self.parts[s].interfaces[sn]
                if (i.kind != "shaft" or not i.diameter or (s, h) in seen or _is(self.spec, s, "Bearings") or _is(self.spec, h, "Bearings")
                        or (s in self._motor_ids and sn != "shaft")):
                    continue
                play = self._round(s, sn, h)
                if play is not None:
                    seen.add((s, h))
                    out.append((s, sn, h, play))
        # what stands round a motor's shaft is on it, whichever mate put it there
        for m in sorted(self._motor_ids):
            for p in self.spec.parts:
                if (m, p.id) in seen or p.id in self._motor_ids or self.body[p.id] == self.fixed or _is(self.spec, p.id, "Bearings"):
                    continue
                play = self._round(m, "shaft", p.id)
                if play is not None:
                    out.append((m, "shaft", p.id, play))
        return out

    def _round(self, s: str, sn: str, h: str) -> float | None:
        """How much wider than the shaft the hole of `h` round it is; None when there is no hole round it."""
        i, f = self.parts[s].interfaces[sn], self.frame(s, sn)
        best = None
        to = location(inverse(f))
        for c in self.parts[h].world:
            for face in c.shape.moved(to).Faces():
                if face.geomType() != "CYLINDER":
                    continue
                cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
                at, way = cyl.Axis().Location(), cyl.Axis().Direction()
                play = 2 * cyl.Radius() - i.diameter
                if abs(abs(way.Z()) - 1) > TILT_TOL or math.hypot(at.X(), at.Y()) > AXIS_TOL or not -0.2 <= play <= PLAY_MAX:
                    continue
                bb = engine.exact_bbox(face)
                if min(bb.zmax, i.length or math.inf) - max(bb.zmin, 0.0) > 0.5 and (best is None or play < best):
                    best = play
        return best

    def grip(self, s: str, sn: str, h: str) -> tuple[str, str] | None:
        """What makes `h` turn with the shaft of `s`: (kind, in words), or None when nothing does."""
        if (s, h) not in self._grip:
            self._grip[(s, h)] = self._measure(s, sn, h)
        return self._grip[(s, h)]

    def _measure(self, s: str, sn: str, h: str) -> tuple[str, str] | None:
        host, hub = self.parts[s], self.parts[h]
        i, f = host.interfaces[sn], self.frame(s, sn)
        rod = cq.Workplane("XY").circle(i.diameter / 2 + 1.0).extrude(2000, both=True).val().moved(location(f))
        shaft = host.world_of(i).shape
        o, z = f[:3, 3], f[:3, 2]

        def meets(deg: float) -> bool:
            for core in cores:
                common = core.moved(location(turn(o, z, deg))).intersect(shaft)
                if common.Solids() and common.Volume() > asm.VOLUME_TOL:
                    return True
            return False

        cores = [x for c in hub.world if (x := c.shape.intersect(rod)).Solids()]
        if meets(0.0):
            return "tight", "its bore, drawn tighter than the shaft,"
        if meets(KEYED_DEG) and meets(-KEYED_DEG):
            return "shape", "the shape of its bore"
        if any(r.get("pressed") and r.get("into") == h and r.get("press_on") == s for r in self.joints):
            return "set_screw", "its set screw"
        return None


def _grow(lk: _Links, r: Rotor, seeds: list, assume: set[str]) -> None:
    """Add to the rotor everything fixed to it, directly or through another part of it."""
    queue = list(seeds)

    def add(node, how: dict | None = None) -> None:
        if node in r.nodes:
            return
        if node == lk.fixed:
            raise Still(f"{lk.label(r.motor)} cannot turn: {how['words'] if how else 'what is on its shaft is fastened to ' + lk.label(lk.ground)}.")
        r.nodes.add(node)
        if how:
            r.how.append(how)
        # a motor that rides on this body: its shaft is held still in it, and rides along
        for pid in lk.of.get(node, []):
            if pid in lk._motor_ids and lk.shaft_node(pid) != node:
                r.nodes.add(lk.shaft_node(pid))

    for n in queue:
        add(n)
    while True:
        before = len(r.nodes)
        for s, sn, h, play in lk.pairs:
            a, b = lk.shaft_node(s), lk.body[h]
            if (a in r.nodes) == (b in r.nodes):
                continue
            if got := lk.grip(s, sn, h):
                new, other = (h, s) if a in r.nodes else (s, h)
                what = lk.label(new)
                add(b if a in r.nodes else a, {"part": new, "by": got[0], "words": (
                    f"{what} is fastened to {lk.label(lk.ground)}" if (b if a in r.nodes else a) == lk.fixed else
                    f"{what} turns with {_shaft_of(lk, other)}: {got[1]} holds it" if new == h else
                    f"{what} turns with {lk.label(other)}: the shape of the bore holds it" if got[0] == "shape" else
                    f"{what} turns with {lk.label(other)}")})
        if len(r.nodes) > before:
            continue
        for s, sn, h, play in lk.pairs:
            a, b = lk.shaft_node(s), lk.body[h]
            if (a in r.nodes) == (b in r.nodes):
                continue
            new, node = (h, b) if a in r.nodes else (s, a)
            if (s in assume or new in assume) and node != lk.fixed and _free(lk, node, r):
                fit = f"its round hole is {play:.2f} mm wider than the shaft" if play > 0 else "its hole is round"
                on = _shaft_of(lk, s)
                add(node, {"part": new, "by": "assumed", "words":
                           f"Nothing in the design fixes {lk.label(h)} to {on} ({fit}). It is shown as if it were fixed there"})
                break
        if len(r.nodes) == before:
            return


def _shaft_of(lk: _Links, pid: str) -> str:
    """"the shaft of Motor", but "Output shaft" for a part that is one."""
    return f"the shaft of {lk.label(pid)}" if pid in lk._motor_ids else lk.label(pid)


def _free(lk: _Links, node, r: Rotor) -> bool:
    """Whether no mate puts this body on anything but the rotor or a bearing: then nothing but the shaft holds it."""
    mine = set(lk.of.get(node, []))
    for m in lk.spec.mates:
        p, q = m.a.split(".", 1)[0], m.b.split(".", 1)[0]
        for own, other in ((p, q), (q, p)):
            if own in mine and other not in mine and not _is(lk.spec, other, "Bearings"):
                if lk.body[other] not in r.nodes and lk.shaft_node(other) not in r.nodes and lk.body[other] == lk.fixed:
                    return False
    return True


def _train(lk: _Links, motor: str, values: dict, assume: set[str]) -> list[Rotor]:
    """The shaft of one motor and everything it turns, through any number of gears."""
    f = lk.frame(motor, "shaft")
    first = Rotor(motor, f[:3, 3], f[:3, 2], 1.0)
    _grow(lk, first, [("shaft", motor)], assume | {motor})
    rotors, todo = [first], [first]
    wheels = [p.id for p in lk.spec.parts if p.template == "spur_gear"]
    while todo:
        r = todo.pop(0)
        for g1 in (g for g in wheels if lk.body[g] in r.nodes):
            o1, a1 = gears._axis(lk.parts[g1])
            for g2 in (g for g in wheels if lk.body[g] not in r.nodes):
                o2, a2 = gears._axis(lk.parts[g2])
                if not _near(values[g1], values[g2], o1, a1, o2, a2):
                    continue
                _, numbers, state = gears.mesh(lk.spec, lk.parts, values, g1, g2)
                if state.get("bad") or "not_a_gear" in state:
                    raise Still(f"{lk.label(g1)} and {lk.label(g2)} are side by side but do not mesh, so how they would turn is not known.")
                if abs(abs(float(a1 @ r.axis)) - 1) > TILT_TOL or _off(r.origin, r.axis, o1) > AXIS_TOL:
                    raise Still(f"{lk.label(g1)} does not turn about its own axis, and a gear that is carried round is not worked out.")
                z1, z2 = numbers["teeth"]
                rate = -r.rate * z1 / z2 * float(np.sign(r.axis @ a2))
                old = next((x for x in rotors if lk.body[g2] in x.nodes), None)
                if old is not None:
                    same = old.rate * float(np.sign(old.axis @ a2))
                    if abs(same - rate) > 1e-9 * max(1.0, abs(rate)) or _off(old.origin, old.axis, o2) > AXIS_TOL:
                        raise Still(f"{lk.label(g2)} would have to turn at two speeds at once: the gears lock.")
                    continue
                new = Rotor(motor, o2, a2, rate, lead=g2, mesh=(g1, g2))
                new.how.append({"part": g2, "by": "mesh", "words": f"{lk.label(g1)} turns {lk.label(g2)} the other way through "
                                                                   f"{z1} : {z2} teeth, {_ratio(z1 / z2)}"})
                if lk.body[g2] == lk.fixed:
                    raise Still(f"{lk.label(g2)} meshes with {lk.label(g1)} and is fastened to {lk.label(lk.ground)}, so neither can turn.")
                _grow(lk, new, [lk.body[g2]], assume)
                rotors.append(new)
                todo.append(new)
    for i, a in enumerate(rotors):
        if any(a.nodes & b.nodes for b in rotors[i + 1:]):
            raise Still(f"Two gears of one train are on the same part, so {lk.label(motor)} cannot turn.")
    return rotors


def _ratio(k: float) -> str:
    """How many turns of the driven gear one turn of the other makes."""
    return f"{k:.4g} of a turn for each turn" if k < 1 else f"{k:.4g} turns for each turn" if k > 1 else "turn for turn"


def _near(P: dict, Q: dict, o1, a1, o2, a2) -> bool:
    """Whether two gears are beside each other, near the distance at which they would mesh."""
    if abs(abs(float(a1 @ a2)) - 1) > 1e-3:
        return False
    d = o2 - o1
    along = float(d @ a1)
    w1, w2 = float(P["face_width"]), float(Q["face_width"]) * (1 if float(a1 @ a2) > 0 else -1)
    if min(max(0.0, w1), max(along, along + w2)) - max(min(0.0, w1), min(along, along + w2)) <= 0:
        return False
    m1, m2 = float(P["module"]), float(Q["module"])
    return abs(float(np.linalg.norm(d - along * a1)) - (m1 * int(P["teeth"]) + m2 * int(Q["teeth"])) / 2) < (m1 + m2) / 2


def _off(origin, axis, p) -> float:
    d = np.asarray(p) - origin
    return float(np.linalg.norm(d - (d @ axis) * axis))


# ------------------------------------------------------------------------------------------------ the motion, as data
def _components(lk: _Links, r: Rotor) -> list[str]:
    out = []
    for pid, p in lk.parts.items():
        shaft = lk.shaft_node(pid)
        for c in p.world:
            own = shaft if isinstance(shaft, tuple) and c is p.world_of(p.interfaces["shaft"]) else lk.body[pid]
            if own in r.nodes:
                out.append(c.name)
    # a screw whose joint does not hold is tied to nothing, but it goes where the parts it touches go
    for row in lk.joints:
        sid = row.get("screw_id")
        if row.get("kind") == "bolt" and sid and row.get("ok") is False and lk.body[sid] not in r.nodes:
            touched = {s["part"] for s in row.get("stack", [])} | {row.get("into") or row["at"].split(".", 1)[0]}
            if touched and all(lk.body[t] in r.nodes for t in touched):
                out += [c.name for c in lk.parts[sid].world]
    return list(dict.fromkeys(out))


def _lead(lk: _Links, r: Rotor, named: list[str]) -> str:
    """The part a rotor is called after: one the duty names, else its gear, else its largest made part."""
    ids = [p for n in r.nodes if not isinstance(n, tuple) for p in lk.of[n] if not p.startswith("screw_")]
    for p in [*named, r.lead]:
        if p in ids:
            return p
    made = [p for p in ids if lk.parts[p].kind == "made"]
    return max(made or ids, key=lambda p: sum(c.shape.Volume() for c in lk.parts[p].world)) if ids else r.motor


def _group(lk: _Links, r: Rotor, scale: float, named: list[str]) -> dict:
    lead = _lead(lk, r, named)
    return {"part": lead, "label": lk.label(lead), "motor": r.motor, "motor_label": lk.label(r.motor),
            "components": _components(lk, r), "origin": [float(v) for v in r.origin], "axis": [float(v) for v in r.axis],
            "per_unit": float(r.rate * scale), "ratio_to_motor": float(r.rate),
            "mesh": list(r.mesh) if r.mesh else None}


def _drive_all(lk: _Links, motors: list[str], values: dict, assume: set[str]) -> dict[str, list[Rotor]]:
    trains: dict[str, list[Rotor]] = {}
    why: list[str] = []
    for m in motors:
        if lk.body[m] != lk.fixed:
            why.append(f"{lk.label(m)} is not screwed to {lk.label(lk.ground)}, or to anything that is, so its body is as free to turn as its shaft.")
            continue
        got = _train(lk, m, values, assume)
        if len(got) == 1 and len(got[0].nodes) == 1:
            on = next((h for s, _, h, _ in lk.pairs if s == m and lk.body[h] != lk.fixed), None)
            why.append(f"No part that could turn is on the shaft of {lk.label(m)}." if on is None else
                       f"{lk.label(on)} is round the shaft of {lk.label(m)}, but it is placed from a part that stands still and nothing fixes it to the shaft.")
            continue
        trains[m] = got
    if not trains:
        raise Still(" ".join(dict.fromkeys(why)) or "There is no motor in this machine, so nothing turns it.")
    used: dict[Any, str] = {}
    for m, rs in trains.items():
        for node in (n for r in rs for n in r.nodes):
            if used.setdefault(node, m) != m:
                raise Still(f"{lk.label(used[node])} and {lk.label(m)} both turn the same part, so how it moves is not known.")
    return trains


def _loose(lk: _Links, moving: set[str]) -> tuple[list[str], list[str]]:
    """(bearings, other parts that nothing fastens): drawn still."""
    ring, loose = [], []
    for pid, p in lk.parts.items():
        if lk.body[pid] == lk.fixed or any(c.name in moving for c in p.world) or pid.startswith("screw_"):
            continue
        if _is(lk.spec, pid, "Bearings"):
            ring.append(p.label)
        else:
            loose.append(p.label)
    return ring, loose


def _left_out(lk: _Links, values: dict, moving: set[str]) -> list[dict]:
    """The motors that would turn something and are not in the motion: [{motor, labels (what is drawn still for it), words}]."""
    out = []
    for m in _motors(lk.spec):
        shaft = lk.parts[m].interfaces.get("shaft")
        if shaft is None or lk.parts[m].world_of(shaft).name in moving or not any(s == m and lk.body[h] != lk.fixed for s, _, h, _ in lk.pairs):
            continue
        try:
            nodes = {n for r in _train(lk, m, values, set()) for n in r.nodes}
        except Still:
            nodes = {lk.shaft_node(m), *(lk.body[h] for s, _, h, _ in lk.pairs if s == m)}
        on = [p for p in lk.parts if lk.body[p] in nodes and p != m and not p.startswith("screw_")]
        if not on:                    # it would turn by itself: nothing that could run into anything
            continue
        why = (f"it is not screwed to {lk.label(lk.ground)}, or to anything that is" if lk.body[m] != lk.fixed else
               "the job this machine is checked for does not name it" if lk.spec.duty and lk.spec.duty.kind != "arm" else "how it turns could not be worked out")
        labels = [lk.label(p) for p in on]
        out.append({"motor": m, "labels": [lk.label(m), *labels],
                    "words": f"{lk.label(m)} turns {_list(labels)}, but {why}: drawn still, and not checked in motion."})
    return out


def _wheeled(lk: _Links, built, values: dict) -> dict:
    duty, numbers = lk.spec.duty, built.duty or {}
    if numbers.get("withheld"):
        raise Still(f"The duty's drives have to be corrected first: {numbers['withheld']}.")
    trains = _drive_all(lk, [d.motor for d in duty.drives], values, {d.wheel for d in duty.drives})
    up = validate._up_frame(lk.spec, lk.parts)[2]
    radius = {w["wheel"]: w["radius_mm"] for w in numbers["ground"]["wheels"]}
    ahead = None
    turns: dict[str, tuple[Rotor, float]] = {}         # wheel → its rotor, and mm along `ahead` for a degree of it
    for d in duty.drives:
        r = next((r for r in trains.get(d.motor, []) if lk.body[d.wheel] in r.nodes), None)
        if r is None:
            raise Still(f"{lk.label(d.motor)} does not turn {lk.label(d.wheel)}: it is not on that motor's shaft, nor on a gear it drives.")
        roll = np.cross(r.axis, up)                     # the way the base goes when the wheel turns forward about its axis
        if abs(float(r.axis @ up)) > 1e-6 or np.linalg.norm(roll) < 1e-9:
            raise Still(f"{lk.label(d.wheel)} does not stand upright on the ground, so which way it rolls is not known.")
        roll = roll / np.linalg.norm(roll)
        if ahead is None:
            # nothing in a design says which way is forward: the way nearest to the fixed part's own +x is drawn
            x = lk.parts[lk.ground].transform[:3, 0]
            ahead = roll if float(roll @ x) > 1e-9 or (abs(float(roll @ x)) <= 1e-9 and roll[np.argmax(np.abs(roll))] > 0) else -roll
        if abs(abs(float(roll @ ahead)) - 1) > 1e-6:
            raise Still("The wheels' axles are not parallel, so the base cannot roll straight ahead.")
        turns[d.wheel] = (r, math.radians(1) * radius[d.wheel] * float(np.sign(roll @ ahead)))
    first = duty.drives[0]
    per_deg = math.radians(1) * radius[first.wheel]     # mm the base goes while the first wheel turns one degree
    groups, rows, how = [], [], []
    for d in duty.drives:
        r, along = turns[d.wheel]
        scale = per_deg / along / r.rate                # degrees of the motor for each degree of the first wheel
        rpm = duty.speed_m_s * 1000 / (2 * math.pi * radius[d.wheel]) * 60
        groups += [_group(lk, x, scale, [d.wheel]) for x in trains[d.motor]]
        if abs(abs(r.rate) - 1) > 1e-9:
            rows.append({"label": lk.label(d.motor), "rpm": rpm / abs(r.rate), "per_unit": abs(scale)})
        rows.append({"label": lk.label(d.wheel), "rpm": rpm, "per_unit": abs(r.rate * scale)})
        how += [h for x in trains[d.motor] for h in x.how]
    rpm = duty.speed_m_s * 1000 / (2 * math.pi * radius[first.wheel]) * 60
    return {"kind": "turn", "of": first.wheel, "of_label": lk.label(first.wheel), "groups": groups, "how": how,
            "unit_per_s": rpm * 6.0, "speed_m_s": duty.speed_m_s, "speeds": rows,
            "speed_from": f"{duty.speed_m_s:g} m/s is the speed the design asks for; a wheel of radius r turns at v / (2π r).",
            "ground": {"direction": [float(v) for v in -ahead], "up": [float(v) for v in up], "mm_per_unit": per_deg}}


def _geared(lk: _Links, built, values: dict) -> dict:
    duty = lk.spec.duty
    trains = _drive_all(lk, [duty.motor], values, {duty.output} if duty.output else set())
    rs = trains[duty.motor]
    out = next((r for r in rs if lk.body[duty.gear] in r.nodes), None)
    if out is None or lk.body[duty.pinion] not in rs[0].nodes:
        raise Still(f"{lk.label(duty.motor)} does not turn {lk.label(duty.gear)} through {lk.label(duty.pinion)}: the gears do not mesh, "
                    "or the pinion is not on the motor's shaft.")
    got = {"kind": "turn", "of": duty.motor, "of_label": lk.label(duty.motor),
           "groups": [_group(lk, r, 1.0, [duty.pinion, duty.gear]) for r in rs], "how": [h for r in rs for h in r.how]}
    k = abs(out.rate)
    curve = LIBRARY[lk.spec.part(duty.motor).hardware].torque_curve
    lo, hi = (curve["points"][0][0], curve["points"][-1][0]) if curve else (None, None)
    got["speeds"] = [{"label": lk.label(duty.motor), "rpm": None, "per_unit": 1.0}, {"label": lk.label(duty.output or duty.gear), "rpm": None, "per_unit": k}]
    got["speed_from"] = ("The design gives no speed." + (
        f" Over the {lo:g} to {hi:g} rev/min of the motor's torque curve the output turns at {lo * k:.4g} to {hi * k:.4g} rev/min." if curve else ""))
    return got


def _gripping(lk: _Links, built) -> dict:
    duty, numbers = lk.spec.duty, built.duty or {}
    m = numbers.get("motion")
    if not m:
        raise Still("The gears do not mesh, or something holds the fingers, so they cannot swing (see Gear mesh and Way open).")
    grip, jaw = numbers.get("grip") or {}, numbers.get("jaw") or {}
    at = grip.get("turn_deg")
    if numbers.get("travel", {}).get("clashes"):
        at = None
    groups = [{"part": g, "label": f"{lk.label(g)} with {lk.label(f)}", "motor": duty.motor, "motor_label": lk.label(duty.motor),
               "components": list(x["components"]), "origin": x["origin"], "axis": x["axis"], "per_unit": x["per_unit"],
               "ratio_to_motor": x["per_unit"], "mesh": [duty.drive_gear, duty.driven_gear] if k else None}
              for k, (x, g, f) in enumerate(zip(m["groups"], (duty.drive_gear, duty.driven_gear), (duty.finger_a, duty.finger_b)))]
    z1, z2 = numbers["teeth"]
    out = {"kind": "swing", "of": duty.drive_gear, "of_label": lk.label(duty.drive_gear), "groups": groups,
           "how": [{"part": duty.drive_gear, "by": "duty", "words": f"{lk.label(duty.motor)} turns {lk.label(duty.drive_gear)}, with {lk.label(duty.finger_a)} screwed to it"},
                   {"part": duty.driven_gear, "by": "mesh", "words": f"{lk.label(duty.drive_gear)} turns {lk.label(duty.driven_gear)}, with "
                                                                     f"{lk.label(duty.finger_b)}, the other way through {z1} : {z2} teeth, {_ratio(z1 / z2)}"}],
           "open": float(m["max"]), "close": float(at) if at is not None else 0.0, "speeds": [], "object": None,
           "jaw_mm": {"open": jaw.get("open_mm"), "closed": jaw.get("closed_mm")},
           "speed_from": "The design gives no closing speed."}
    on = next((p for p in lk.pairs if p[0] == duty.motor and p[2] == duty.drive_gear), None)
    if on is None or lk.grip(*on[:3]) is None:
        out["how"].append({"part": duty.drive_gear, "by": "assumed", "words": f"Nothing in the design fixes {lk.label(duty.drive_gear)} to the "
                                                                              f"shaft of {lk.label(duty.motor)}. It is shown as if it were fixed there"})
    if at is not None:
        out["object"] = _object(lk, duty, grip)
        out["grip_n"] = grip.get("force_n")
    else:
        out["no_object"] = ("No object width is given, so the fingers are closed as far as they are built." if not duty.object_width else
                            f"The fingers do not close on a {duty.object_width:g} mm object (see Jaw opening and Grip force), so they are closed as far as they are built.")
    return out


def _object(lk: _Links, duty, grip: dict) -> dict:
    """A block as wide as the object, where the fingers meet it. The design gives only its width: how long and how high
    it is drawn is a drawing choice, and said so."""
    f = grip["frame"]
    u, v, a = (np.array(f[k]) for k in ("across", "along", "axis"))
    oa, ob = (np.array(o) for o in f["origins"])
    (xa, ya, _), (xb, yb, _) = grip["contacts"]
    w = float(duty.object_width)
    place = np.eye(4)
    place[:3, 0], place[:3, 1], place[:3, 2], place[:3, 3] = u, v, a, oa
    box = engine.exact_bbox(lk.parts[duty.finger_a].world[0].shape.moved(location(inverse(place))))
    mid = (xa + float((ob - oa) @ u) - xb) / 2
    back = box.ymax - duty.contact_from_tip            # no further back than the contact line: the fingers tilt there
    long = max(duty.contact_from_tip + 8.0, 16.0)
    high = 2.5 * (box.zmax - box.zmin)
    centre = oa + mid * u + (back + long / 2) * v + (box.zmin + box.zmax) / 2 * a
    return {"width_mm": w, "size": [w, long, high], "center": centre.tolist(), "axes": [u.tolist(), v.tolist(), a.tolist()],
            "note": f"The block is {w:g} mm wide, the object's width in the design. Its length and height are not given: they are only drawn."}


def _any(lk: _Links, built, values: dict) -> dict:
    motors = _motors(lk.spec)
    trains = _drive_all(lk, motors, values, set())
    rows = []
    for m, rs in trains.items():
        for r in rs:
            g = _group(lk, r, 1.0, [])
            if r is not rs[0] or len(trains) > 1 or len(rs) > 1:
                rows.append({"label": g["label"], "rpm": None, "per_unit": abs(r.rate)})
    first = next(iter(trains))
    if not rows:
        rows.append({"label": _group(lk, trains[first][0], 1.0, [])["label"], "rpm": None, "per_unit": 1.0})
    return {"kind": "turn", "of": first, "of_label": lk.label(first), "groups": [_group(lk, r, 1.0, []) for rs in trains.values() for r in rs],
            "how": [h for rs in trains.values() for r in rs for h in r.how], "speeds": rows, "speed_from": "The design gives no speed."}


def plan(built) -> dict:
    """{"motion": the motion or None, "reason": why there is none}. See the module's text for what is derived."""
    try:
        lk, values = _Links(built), built.resolved.values
        duty = lk.spec.duty
        out = (_any(lk, built, values) if duty is None or duty.kind == "arm" else
               {"wheeled_base": _wheeled, "gear_drive": _geared}[duty.kind](lk, built, values) if duty.kind != "gripper" else
               _gripping(lk, built))
    except Still as e:
        return {"motion": None, "reason": str(e)}
    except Exception as e:  # noqa: BLE001  a motion is an extra: a system it cannot read is still built, checked and shown
        log.warning("No motion derived: %s: %s", type(e).__name__, e)
        return {"motion": None, "reason": "How this machine moves could not be worked out."}
    moving = {n for g in out["groups"] for n in g["components"]}
    out["left_out"] = _left_out(lk, values, moving)
    rings, loose = _loose(lk, moving)
    loose = [x for x in loose if not any(x in o["labels"] for o in out["left_out"])]
    out["assumed"] = [h["words"] + "." for h in out["how"] if h["by"] == "assumed"]
    out["how"] = [h["words"] + "." for h in out["how"] if h["by"] != "assumed"]
    out["still"] = ([f"{', '.join(rings)}: drawn as one plain ring, so {'it stands' if len(rings) == 1 else 'they stand'} still; the inner ring of a real one turns with the shaft."]
                    if rings else []) + [f"{x}: nothing in the design turns it, so it is drawn still." for x in loose] + [o["words"] for o in out["left_out"]]
    out["parts_moving"] = len({p.id for p in built.parts.values() for c in p.world if c.name in moving})
    return {"motion": out, "reason": None}


# ------------------------------------------------------------------------------------------------ the check
class _Sweep:
    def __init__(self, built, m: dict, budget: float):
        self.m, self.parts = m, built.parts
        self.end = time.monotonic() + budget
        self.comp = {c.name: c for p in built.parts.values() for c in p.world}
        self.label = {c.name: (p.label if len(p.world) == 1 else f"{p.label} ({c.name.split('/')[-1].lower()})")
                      for p in built.parts.values() for c in p.world}
        self.part = {c.name: p.id for p in built.parts.values() for c in p.world}
        self.group = {n: k for k, g in enumerate(m["groups"]) for n in g["components"]}
        self.still = [n for n in self.comp if n not in self.group]
        self.threaded = {frozenset((r["screw_id"], built.parts[r["into"]].world[0].name)) for r in built.joints
                         if r.get("screw_id") and r.get("into")}
        self.faces = {n: len(c.shape.Faces()) for n, c in self.comp.items()}
        self.box: dict = {}
        self.tests = 0
        self.stopped = False           # the time ran out before everything was tested
        self.unsure: set[tuple[str, str]] = set()

    def late(self) -> bool:
        self.stopped = self.stopped or time.monotonic() > self.end
        return self.stopped

    def place(self, name: str, value: float) -> np.ndarray:
        g = self.m["groups"][self.group[name]]
        return turn(np.array(g["origin"]), np.array(g["axis"]), value * g["per_unit"])

    def at(self, name: str, value: float):
        """(the solid, its box) with the motion at `value`."""
        key = (name, value if name in self.group else 0.0)
        if key not in self.box:
            s = self.comp[name].shape
            if name in self.group and value:
                s = s.moved(location(self.place(name, value)))
            self.box[key] = (s, s.BoundingBox())
        return self.box[key]

    def shared(self, a: str, b: str, value: float) -> float:
        """Volume (mm³) two solids share there: 0 when they are apart or only touch."""
        (sa, ba), (sb, bb) = self.at(a, value), self.at(b, value)
        self.tests += 1
        got = asm._overlap(sa, sb, ba, bb, lambda: self.faces[a], lambda: self.faces[b])
        if isinstance(got, str):
            self.unsure.add((a, b))
            return 0.0
        return 0.0 if got is None else float(got.Volume())

    def forget(self) -> None:
        self.box = {k: v for k, v in self.box.items() if k[1] == 0.0}


def _distance(a: cq.Shape, b: cq.Shape) -> float:
    """asm.min_distance, without looking for the furthest points as well: half the time."""
    d = BRepExtrema_DistShapeShape()
    d.LoadS1(a.wrapped), d.LoadS2(b.wrapped)
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.Perform()
    if not d.IsDone():
        raise RuntimeError("distance computation failed")
    return float(d.Value())


class _Teeth:
    """Two gears in mesh, cut down once to the teeth that can meet while the motion goes from one value to another: the
    boolean of two whole gears takes most of a second, and one is asked for at every position. Seen from a gear's axis, all
    of the other gear (radius R, axes d apart) lies within asin(R / d) of the line to its axis, so what is outside that
    angle, widened by how far the gear itself turns, can never be in both."""

    def __init__(self, sw: _Sweep, a: str, b: str, lo: float, hi: float):
        self.sw, self.a, self.b = sw, a, b
        self.cut = [self._piece(x, y, lo, hi) for x, y in ((a, b), (b, a))]

    def _piece(self, name: str, other: str, lo: float, hi: float):
        sw, g, h = self.sw, self.sw.m["groups"][self.sw.group[name]], self.sw.m["groups"][self.sw.group[other]]
        whole, z, o = sw.comp[name].shape, np.array(g["axis"]), np.array(g["origin"])
        to = np.array(h["origin"]) - o
        to = to - (to @ z) * z
        d, (_, far, low, high), R = float(np.linalg.norm(to)), _ring(sw, name, g), _ring(sw, other, h)[1]
        turns = sorted((lo * g["per_unit"], hi * g["per_unit"]))
        half = (math.degrees(math.asin(R / d)) if R < d else 180.0) + (turns[1] - turns[0]) / 2 + 1.0
        if half > 75:
            return whole
        f = np.eye(4)
        f[:3, 0], f[:3, 1], f[:3, 2], f[:3, 3] = to / d, np.cross(z, to / d), z, o
        x, y = 1.05 * far, 1.05 * far * math.tan(math.radians(half))
        wedge = cq.Workplane("XY").workplane(offset=low - 1).polyline([(0, 0), (x, -y), (x, y)]).close().extrude(high - low + 2).val()
        piece = whole.intersect(wedge.moved(location(turn(o, z, -(turns[0] + turns[1]) / 2) @ f)))
        return piece if piece.Solids() else whole

    def at(self, value: float) -> tuple[float, float]:
        """(smallest distance between the two gears, mm; the volume they share, mm³)."""
        sw = self.sw
        s, t = (p.moved(location(sw.place(n, value))) for p, n in zip(self.cut, (self.a, self.b)))
        sw.tests += 1
        bs, bt = s.BoundingBox(), t.BoundingBox()
        s, t = asm._clipped(s, t, bs, bt), asm._clipped(t, s, bt, bs)      # to the few teeth where the two are beside each other
        if not s.Solids() or not t.Solids():
            return math.inf, 0.0
        gap = _distance(s, t)
        if gap > asm.APART_MM and not any(asm._inside(y, cq.Vector(*sol.Vertices()[0].toTuple())) for x, y in ((s, t), (t, s)) for sol in x.Solids()):
            return gap, 0.0
        got = asm._overlap(s, t)
        if isinstance(got, str):
            sw.unsure.add((self.a, self.b))
        return 0.0, float(got.Volume()) if got is not None and not isinstance(got, str) else 0.0


def _ring(sw: _Sweep, name: str, g: dict) -> tuple:
    """What a solid can reach when it turns about the group's axis: running._ring in that axis's frame."""
    return running._ring(sw.comp[name].shape, inverse(_axis_frame(g)))


def _paths_near(q: tuple, r: tuple) -> bool:
    """Whether two rings (nearest, furthest, lowest, highest) round one axis share any room: solids in rings that do not
    can never meet, however far one is turned."""
    return min(r[3], q[3]) - max(r[2], q[2]) > running.THIN and min(r[1], q[1]) > max(r[0], q[0])


def _axis_frame(g: dict) -> np.ndarray:
    z = np.array(g["axis"])
    x = np.cross(z, [1.0, 0, 0] if abs(z[0]) < 0.9 else [0, 1.0, 0])
    x /= np.linalg.norm(x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, np.cross(z, x), z, g["origin"]
    return m


def _touch_between(sw: _Sweep, a: str, b: str, clear: float, hit: float) -> float:
    """The value of the motion at which the two meet, between one where they are clear and one where they overlap."""
    g = abs(sw.m["groups"][sw.group[a]]["per_unit"])
    while abs(hit - clear) * g > ONSET_DEG:
        mid = (clear + hit) / 2
        clear, hit = (clear, mid) if sw.shared(a, b, mid) else (mid, hit)
        sw.forget()
    return hit


def _speed(sw: _Sweep, a: str, b: str) -> float:
    """The most two solids can come nearer to each other for a unit of the motion, in mm: no point goes faster than the one furthest from its axis."""
    groups = [(n, sw.m["groups"][sw.group[n]]) for n in (a, b) if n in sw.group]
    return sum(math.radians(abs(g["per_unit"])) * _ring(sw, n, g)[1] for n, g in groups)


def _between(sw: _Sweep, a: str, b: str, start: float, end: float) -> tuple[float, float, float] | None:
    """Follows two solids that are clear at `start` to `end`: (where they first meet, where that was seen, the volume they share
    there), or None when they don't (or the time ran out: `sw.stopped`). Two solids `room` apart can't meet before they have
    gone that far (_speed): the next look is there. Nearer than TRAVEL, they are intersected each time they have gone TRAVEL."""
    speed = _speed(sw, a, b)
    way, v = (1 if end > start else -1), start
    while (left := abs(end - v)) * speed > 1e-6:
        if sw.late():
            return None
        (s, p), (t, q) = sw.at(a, v), sw.at(b, v)
        room = max(p.xmin - q.xmax, q.xmin - p.xmax, p.ymin - q.ymax, q.ymin - p.ymax, p.zmin - q.zmax, q.zmin - p.zmax)
        if room < min(left * speed, 10 * TRAVEL):      # the boxes alone don't settle it
            sw.tests += 1
            room = _distance(s, t)
        step = min(left, max(room, TRAVEL) / speed)
        new = v + way * step
        if room < TRAVEL and (x := sw.shared(a, b, new)):
            return _touch_between(sw, a, b, v, new), new, x
        v = new
        sw.forget()
    return None


def _clash(sw: _Sweep, a: str, b: str, at: float, seen_at: float, volume: float) -> dict:
    g = sw.m["groups"][sw.group[a]]
    return {"a": a, "b": b, "a_label": sw.label[a], "b_label": sw.label[b], "parts": list(dict.fromkeys([sw.part[a], sw.part[b]])),
            "at": at, "angle_deg": abs(at * g["per_unit"]), "of": g["label"], "seen_at": seen_at,
            "seen_deg": abs(seen_at * g["per_unit"]), "volume_mm3": volume}


def _turning(sw: _Sweep) -> dict:
    """Parts that turn right round. Each rotor is turned through a full turn against everything that stands still, at
    POSITIONS angles; a pair whose paths cross is then stepped finely both ways to where it first meets."""
    m, out = sw.m, {"clashes": [], "built": [], "crossing": [], "done": POSITIONS, "pairs": 0}
    near: list[tuple[str, str, float]] = []            # (turning, still, value of one full turn of it)
    for g in m["groups"]:
        to = inverse(_axis_frame(g))
        still = {n: running._ring(sw.comp[n].shape, to) for n in sw.still}
        for a in g["components"]:
            q = _ring(sw, a, g)
            for b, r in still.items():
                if _paths_near(q, r) and frozenset((a, b)) not in sw.threaded:
                    near.append((a, b, 360.0 / abs(g["per_unit"])))
    out["pairs"] = len(near)
    for a, b, _ in near:
        if v := sw.shared(a, b, 0.0):
            out["built"].append((a, b, v))
    near = [x for x in near if not any(x[:2] == y[:2] for y in out["built"])]
    met: set[tuple[str, str]] = set()
    for k in range(1, POSITIONS):
        if sw.late():
            out["done"] = k
            break
        for a, b, full in near:
            if (a, b) not in met and sw.shared(a, b, full * k / POSITIONS):
                met.add((a, b))
        sw.forget()
    # between those positions: no point of a still part is as far from the axis, at the same height, as one of the
    # turning part. A pair that fails this does meet somewhere, so it is looked for at finer steps.
    shadows: dict = {}

    def shadow(name: str, k: int) -> tuple:
        if (name, k) not in shadows:
            shadows[name, k] = running.mesh(sw.comp[name].shape, inverse(_axis_frame(m["groups"][k])))
        return shadows[name, k]

    crossing = set(met)
    for a, b, _ in near:
        if (a, b) in met:
            continue
        if sw.late():
            out["between"] = False
            break
        k = sw.group[a]
        p, q = shadow(a, k), shadow(b, k)
        lo, hi = max(p[0][:, 2].min(), q[0][:, 2].min()), min(p[0][:, 2].max(), q[0][:, 2].max())
        if hi - lo > running.THIN and running._depth(p, q, lo, hi) > running.DEEP:
            crossing.add((a, b))
    else:
        out["between"] = not crossing
    first: dict[int, dict] = {}
    for way in (1, -1):
        limit, hits = math.inf, []
        for a, b, full in near:
            if (a, b) not in crossing:
                continue
            step = full * FINE_DEG / 360
            for k in range(1, int(360 / FINE_DEG) + 1):
                if step * (k - 1) >= limit or sw.late():
                    break
                v = sw.shared(a, b, way * step * k)
                sw.forget()
                if v:
                    at = _touch_between(sw, a, b, way * step * (k - 1), way * step * k)
                    hits.append((abs(at) / full * 360, sw.part[a], sw.part[b]))
                    if abs(at) < limit:
                        limit, first[way] = abs(at), _clash(sw, a, b, at, way * step * k, v)
                    break
        if way in first:      # a bar through its middle meets two screws at once: each of them is where it stops
            c = first[way]
            c["parts"] = list(dict.fromkeys([*c["parts"], *(p for deg, *both in hits if deg <= c["angle_deg"] + 2 * ONSET_DEG for p in both)]))
    out["clashes"] = [first[w] for w in (1, -1) if w in first]
    out["unfound"] = [] if first else sorted(crossing)
    return out


def _teeth(sw: _Sweep, values: dict) -> list[dict]:
    """Each pair of gears in mesh, at positions across one tooth pitch."""
    out = []
    for g in sw.m["groups"]:
        if not g["mesh"]:
            continue
        one, two = g["mesh"]
        a, b = (sw.parts[p].world[0].name for p in (one, two))
        ga = sw.m["groups"][sw.group[a]]
        pitch = 360.0 / int(values[one]["teeth"])
        row = {"a": one, "b": two, "a_label": sw.parts[one].label, "b_label": sw.parts[two].label, "pitch_deg": pitch,
               "positions": 0, "gap_min_mm": math.inf, "gap_max_mm": 0.0, "clash": None}
        pair = _Teeth(sw, a, b, 0.0, pitch / abs(ga["per_unit"]))
        for k in range(TEETH_POSITIONS):
            if sw.late():
                break
            at = pitch / abs(ga["per_unit"]) * k / TEETH_POSITIONS
            gap, v = pair.at(at)
            row["positions"] += 1
            row["gap_min_mm"], row["gap_max_mm"] = min(row["gap_min_mm"], gap), max(row["gap_max_mm"], gap)
            if v:
                row["clash"] = _clash(sw, a, b, at, at, v)
                break
        if not math.isfinite(row["gap_min_mm"]):
            row["gap_min_mm"] = row["gap_max_mm"] = None
        out.append(row)
    return out


def _reach(sw: _Sweep, name: str, g: dict) -> tuple[np.ndarray, np.ndarray]:
    """A box (lowest corner, highest corner) round everything a turning solid can reach."""
    _, far, lo, hi = _ring(sw, name, g)
    o, z = np.array(g["origin"]), np.array(g["axis"])
    side = far * np.sqrt(np.clip(1 - z ** 2, 0, 1))
    p, q = o + lo * z, o + hi * z
    return np.minimum(p, q) - side, np.maximum(p, q) + side


def _each_other(sw: _Sweep) -> dict:
    """Turning parts against parts of another rotor, all of them turned together; gears in mesh are left to _teeth. First at
    POSITIONS angles, then between them, for as many turns as it takes until the two stand to each other as at the start."""
    m = sw.m
    reach = {n: _reach(sw, n, g) for g in m["groups"] for n in g["components"]}
    meshing = {frozenset(sw.parts[p].world[0].name for p in g["mesh"]) for g in m["groups"] if g["mesh"]}
    names = list(reach)
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if sw.group[a] == sw.group[b] or frozenset((a, b)) in meshing:
                continue
            (al, ah), (bl, bh) = reach[a], reach[b]
            if (al < bh).all() and (bl < ah).all() and not _side_by_side(sw, a, b):
                pairs.append((a, b))
    slow = max(360.0 / abs(g["per_unit"]) for g in m["groups"])
    out = {"pairs": len(pairs), "clashes": [], "done": POSITIONS if pairs else 0, "between": True}
    for k in range(POSITIONS if pairs else 0):
        if sw.late():
            out["done"] = k
            break
        for a, b in pairs:
            at = slow * k / POSITIONS
            if v := sw.shared(a, b, at):
                before = slow * (k - 1) / POSITIONS
                first = _touch_between(sw, a, b, before, at) if k else 0.0
                out["clashes"].append(_clash(sw, a, b, first, at, v))
        sw.forget()
        if out["clashes"]:
            out["clashes"].sort(key=lambda c: abs(c["at"]))
            out["done"] = k + 1
            return out
    for a, b in pairs:
        ga, gb = (m["groups"][sw.group[n]]["per_unit"] for n in (a, b))
        again = 360.0 * Fraction(ga / gb).limit_denominator(100_000).denominator / abs(gb)
        if hit := _between(sw, a, b, 0.0, again):
            out["clashes"].append(_clash(sw, a, b, *hit))
    out["clashes"].sort(key=lambda c: abs(c["at"]))
    out["between"] = not sw.stopped
    return out


def _side_by_side(sw: _Sweep, a: str, b: str) -> bool:
    """Two solids that turn about parallel axes further apart than both reach, or at other heights, never meet."""
    ga, gb = (sw.m["groups"][sw.group[n]] for n in (a, b))
    za, zb = np.array(ga["axis"]), np.array(gb["axis"])
    if abs(abs(float(za @ zb)) - 1) > 1e-9:
        return False
    ra, rb = _ring(sw, a, ga), _ring(sw, b, ga | {"origin": gb["origin"]})
    shift = float((np.array(gb["origin"]) - np.array(ga["origin"])) @ za)
    apart = _off(np.array(ga["origin"]), za, gb["origin"])
    return apart > ra[1] + rb[1] or min(ra[3], rb[3] + shift) - max(ra[2], rb[2] + shift) <= running.THIN


def _swinging(sw: _Sweep) -> dict:
    """A gripper: every moving solid against everything that does not move with it, at POSITIONS angles from open to the
    object (or closed), the gears and the two fingers included, and the fingers against the object."""
    m = sw.m
    lo, hi = m["close"], m["open"]
    values = [hi + (lo - hi) * k / (POSITIONS - 1) for k in range(POSITIONS)]
    names = list(sw.group)
    pairs = []
    for g in m["groups"]:
        to = inverse(_axis_frame(g))
        still = {n: running._ring(sw.comp[n].shape, to) for n in sw.still}
        for a in g["components"]:
            q = _ring(sw, a, g)
            pairs += [(a, b) for b, r in still.items() if frozenset((a, b)) not in sw.threaded and _paths_near(q, r)]
    pairs += [(a, b) for i, a in enumerate(names) for b in names[i + 1:] if sw.group[a] != sw.group[b]]
    block = None
    if m["object"]:
        o = m["object"]
        f = np.eye(4)
        f[:3, 0], f[:3, 1], f[:3, 2], f[:3, 3] = *o["axes"], o["center"]
        block = cq.Workplane("XY").box(*o["size"]).val().moved(location(f))
    fingers = [sw.parts[getattr(m["duty"], k)].world[0].name for k in ("finger_a", "finger_b")]
    meshing = next((tuple(sw.parts[p].world[0].name for p in g["mesh"]) for g in m["groups"] if g["mesh"]), None)
    teeth = _Teeth(sw, *meshing, lo, hi)
    out = {"pairs": len(pairs), "clashes": [], "done": 0, "early": None, "gap": None, "between": False}
    for k, v in enumerate(values):
        if sw.late():
            break
        for a, b in pairs:
            if x := teeth.at(v)[1] if {a, b} == set(meshing) else sw.shared(a, b, v):
                out["clashes"].append(_clash(sw, a, b, v, v, x))
        if block is not None:
            gaps = []
            for n in fingers:
                s = sw.at(n, v)[0]
                got = asm._overlap(s, block)
                sw.tests += 1
                if got is not None and not isinstance(got, str) and k < POSITIONS - 1:
                    out["early"] = v
                gaps.append(asm.min_distance(s, block) if k == POSITIONS - 1 else None)
            if k == POSITIONS - 1:
                out["gap"] = max(gaps)
        out["done"] = k + 1
        sw.forget()
        if out["clashes"]:
            return out
    step = abs(hi - lo) / (POSITIONS - 1)
    for a, b in pairs if out["done"] == POSITIONS else []:
        if {a, b} != set(meshing) and step * _speed(sw, a, b) > TRAVEL and not (b in sw.group and _side_by_side(sw, a, b)) and (hit := _between(sw, a, b, hi, lo)):
            out["clashes"].append(_clash(sw, a, b, *hit))
    out["clashes"].sort(key=lambda c: -c["at"])        # the one met first on the way from open to closed
    out["between"] = out["done"] == POSITIONS and not sw.stopped
    return out


def _n(k: int, what: str) -> str:
    return f"{k} {what}{'' if k == 1 else 's'}"


def _mm3(v: float) -> str:
    return f"{v:.3g}" if v < 1000 else f"{v:.0f}"


def _said(c: dict, swing: bool = False) -> str:
    if swing:      # a gripper's angle is how far it is open, and it was stepped from open to closed
        return f"Open by {c['seen_deg']:.1f}°, {c['a_label']} and {c['b_label']} share {_mm3(c['volume_mm3'])} mm³"
    return (f"{c['a_label']} meets {c['b_label']} after {c['angle_deg']:.1f}°; "
            f"at {c['seen_deg']:.1f}° they share {_mm3(c['volume_mm3'])} mm³")


def check(built, m: dict, budget: float = BUDGET_S) -> dict:
    """Steps the motion `m` of `plan` through and reports what was measured: {status, headline, lines, free, clash, …}.
    status: "clear", "collision", or "unknown" (not finished, or a pair the kernel could not settle)."""
    t0 = time.monotonic()
    m = m | {"duty": built.resolved.spec.duty}
    sw = _Sweep(built, m, budget)
    lines: list[str] = []
    out: dict[str, Any] = {"positions": POSITIONS, "free": None, "clash": None, "teeth": []}
    left = m.get("left_out") or []
    if m["kind"] == "swing":
        got = _swinging(sw)
        n, clashes = got["done"], got["clashes"]
        done = n == POSITIONS
        what = f"{m['of_label']} was turned from {m['open']:.1f}° (open) {'to' if done else 'toward'} {m['close']:.1f}°"
        clear = (f"Closed from {m['open']:.1f}° to {m['close']:.1f}° in {POSITIONS} steps: "
                 + ("the fingers reach the object and " if m["object"] else "") + "no part runs into another")
        lines.append(f"{what} in {_n(n, 'position') if done else f'{n} of {POSITIONS} positions'}, {abs(m['open'] - m['close']) / (POSITIONS - 1):.2g}° apart"
                     + ("" if done else ", and no further") + ". In each, the moving solids "
                     f"were intersected with every solid near their paths that does not move with them ({_n(got['pairs'], 'pair')}), the two gears included.")
        if done and got["gap"] is not None:
            lines.append(f"At the last one each finger is within {max(got['gap'], 0.001):.3f} mm of a block {m['object']['width_mm']:g} mm wide"
                         + ("; before it, none reached into the block." if got["early"] is None else "."))
            if got["early"] is not None or got["gap"] > 0.01:
                done = False
                lines.append("That is not the clean contact the grip force was calculated for.")
        lines.append("Between those positions: " + (
            f"every pair but the gears was followed, and looked at again before it could have closed the gap between its two solids, or after {TRAVEL:g} mm where that is less."
            if got.get("between") else "not all of them were tested."))
        done = done and got.get("between", False)
        out["tested"] = n
    else:
        one = _turning(sw)
        out["teeth"] = _teeth(sw, built.resolved.values)
        two = _each_other(sw)
        clashes = [*one["clashes"], *(t["clash"] for t in out["teeth"] if t["clash"]), *two["clashes"]]
        n = one["done"]
        done = (n == POSITIONS and two["done"] in (0, POSITIONS) and not one["unfound"] and not one["built"]
                and one.get("between") is not False and two["between"] and all(t["positions"] == TEETH_POSITIONS for t in out["teeth"]))
        turned = list(dict.fromkeys(g["label"] for g in m["groups"]))
        together = two["pairs"] and len({g["motor"] for g in m["groups"]}) > 1
        clear = f"Turned through 360° in {POSITIONS} steps{', every motor by the same angle' if together else ''}: no part runs into another"
        lines.append(f"{_list(turned)}: turned through 360° in {_n(n, 'position')}, {360 / POSITIONS:g}° apart"
                     + ("" if n == POSITIONS else f" of the {POSITIONS} planned, when the time ran out")
                     + f". In each, the turning solids were intersected with the {_n(one['pairs'], 'fixed solid')} near their paths.")
        if one["between"] and not one["built"]:
            lines.append("Between those positions: at no height does a fixed part come as close to an axis as a part turning about it "
                         f"reaches there (compared on fine meshes; an overlap under {running.DEEP:g} mm would not be seen).")
        for t in out["teeth"]:
            if not t["positions"]:
                continue
            lines.append(f"Teeth of {t['a_label']} and {t['b_label']}: {_n(t['positions'], 'position')} across one tooth pitch ({t['pitch_deg']:.3g}° of "
                         f"{t['a_label']}), after which the teeth repeat. " + (
                             "They cut into each other." if t["clash"] else
                             f"They never share volume, and the smallest gap between them stays at {_span(t)} mm: the backlash they are "
                             "drawn with, half on each side. In use one flank closes it and pushes."))
        if two["pairs"]:
            lines.append(f"Turning parts against each other: {_n(two['pairs'], 'more pair')} at {_n(two['done'], 'position')} of the whole machine"
                         + (", with every motor turned by the same angle" if together else "") + (
                             f"; between those, each pair was followed until it stands as at the start, and looked at again before it could have closed the gap "
                             f"between its two solids, or after {TRAVEL:g} mm where that is less." if two["between"] else "; not every position between those was tested."))
        if one["built"]:
            a, b, v = max(one["built"], key=lambda x: x[2])
            lines.insert(0, f"{sw.label[a]} and {sw.label[b]} already share {_mm3(v)} mm³ as built (see Interference between parts); they were left out of the turning.")
        if one["unfound"] and not clashes:
            a, b = one["unfound"][0]
            lines.append(f"The paths of {sw.label[a]} and {sw.label[b]} cross, but at steps of {FINE_DEG:g}° they were not found to meet.")
        limits = {1 if c["at"] > 0 else -1: c["at"] for c in one["clashes"]}
        if len(limits) == 2:
            out["free"] = [limits[-1], limits[1]]
            g = m["groups"][sw.group[one["clashes"][0]["a"]]]["per_unit"]
            lines.insert(0, f"It can swing from {-abs(limits[-1] * g):.1f}° to {abs(limits[1] * g):.1f}° from where it is built: "
                            + "; the other way, ".join(_said(c) for c in one["clashes"]) + f". (Pairs whose paths cross were stepped every {FINE_DEG:g}°, "
                            f"and the angle narrowed to {ONSET_DEG:g}°.)")
        out["tested"] = n
    lines += [x["words"] for x in left]
    out["clashes"] = clashes
    out["clash"] = clashes[0] if clashes else None
    out["unverified"] = [[sw.label[a], sw.label[b]] for a, b in sorted(sw.unsure)]
    if sw.unsure:
        lines.append(f"{_n(len(sw.unsure), 'pair')} could not be settled by the CAD kernel: " + "; ".join(f"{a} and {b}" for a, b in out["unverified"][:3]) + ".")
    out["status"] = "collision" if clashes else "clear" if done and not sw.unsure and not left else "unknown"
    out["headline"] = (_said(clashes[0], m["kind"] == "swing") + "." if clashes else clear + "." if out["status"] == "clear" else
                       lines[0] if m["kind"] != "swing" and one["built"] else
                       f"Not finished: {_n(n, 'position')} of {POSITIONS} tested, and nothing ran into anything in them." if n < POSITIONS else
                       f"What was turned ran into nothing, but not everything was turned. {left[0]['words']}" if done and not sw.unsure else
                       "Nothing was found to collide, but not everything could be settled.")
    out["lines"] = lines
    out["assumes"] = m.get("assumed", [])
    out["tests"] = sw.tests
    out["finished"] = not sw.stopped
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


def _span(t: dict) -> str:
    lo, hi = f"{t['gap_min_mm']:.3f}", f"{t['gap_max_mm']:.3f}"
    return lo if lo == hi else f"{lo} to {hi}"


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


STATUS = {"clear": "pass", "collision": "fail", "unknown": "unknown"}


def row(m: dict, got: dict) -> dict:
    """What `check` found, as a check of the machine: the same fields as the rows of a build (validate.py)."""
    tail = " So this is neither a pass nor a fail." if got["status"] == "unknown" else ""
    return {"id": "motion", "title": "Interference in motion", "status": STATUS[got["status"]], "basis": "measured",
            "plain": got["headline"] + tail, "detail": " ".join(got["lines"]),
            "parts": list(dict.fromkeys(p for c in got["clashes"] for p in c["parts"])),
            "assumptions": m.get("assumed", [])}


def answer(got: dict, checked: dict | None) -> dict:
    """The answer of POST /api/systems/motion: `got` from `plan`, `checked` from `check`."""
    return got | {"check": checked, "row": row(got["motion"], checked) if checked else None}


# ------------------------------------------------------------------------------------------------ the worker's job
def motion_view(raw: Any) -> dict:
    """The answer of POST /api/systems/motion: the motion (or why there is none), and what the solids did on the way."""
    from .view import _assemble

    built = _assemble(raw)
    got = plan(built)
    return answer(got, check(built, got["motion"]) if got["motion"] else None)
