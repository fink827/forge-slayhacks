"""How to build the machine on screen, one step at a time: POST /api/systems/guide.

The order is the build package's (package.build_order). For each step this module works out, on the solids:

  - where the new part comes from: the way off its mate along which it can leave without touching what is already there
    (way.gap). If there is none, a way that also turns the part (way.around), or the step says that none was found;
  - whether each screw can be put in from its head's side, and whether a straight hex key as wide as its socket reaches
    it from outside the machine (way.rod), against everything assembled by then and the step's other screws;
  - when one of these fails because of a part put on earlier that could wait, the order is changed and tried again.

The words are put together from the mates, the joints and those measurements. Ordinary engineering code, no language
model. Not looked at: hands, the handle of a driver, parts that bend, wiring. Nothing here changes a check."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import assembly as asm
from .. import engine, fasteners
from . import way
from .build import Assembled, Placed
from .library import LIBRARY
from .package import _gap, _placed_on, _shut_in, _touched, _tree, build_order, needs
from .printing import PRINTED

LEVEL = 0.05        # mm: two ends this near are level, and a gap this small is contact
SIDE = 0.7          # how far along the world's z a direction must point to be called above or underneath
TIGHT = 2.0         # mm: a turned way that passes something nearer than this is called tight
FAR = 60.0          # mm a part that is put in comes from in the picture, at least
LIMITS = ("Checked on the CAD model: each part's way in, and a straight way for each screw and a hex key as wide as its "
          "socket. Not checked: room for hands, a driver's handle, cables. FORGE has not built this design.")


@dataclass
class _Put:
    """One part going to its place."""
    part: Placed
    with_: list[str]                        # the parts and screws already on it, which move with it
    here: list[str]                         # what is already there: the machine, or the part it is fitted to in the hand
    host: str | None                        # the closing part it goes into before that part is on the machine
    out: np.ndarray | None = None           # unit vector: the way off again
    stop: tuple[float, str | None] = (way.INF, None)     # how far it could still go inward, and what stops it
    near: tuple[float, str | None] = (way.INF, None)     # the same, leaving out the part it is on
    block: tuple[float, str | None] | None = None        # when there is no straight way: how far back it can go, and what stops it
    turn: dict | None = None
    screws: list[dict] = field(default_factory=list)


class _Bodies:
    """The solids with their meshes, and what was measured between them: each thing once, however often the order is tried."""

    def __init__(self, built: Assembled):
        self.built, self.have, self.gaps, self.kept = built, {}, {}, {}

    def once(self, key: tuple, make):
        if key not in self.kept:
            self.kept[key] = make()
        return self.kept[key]

    def aside(self, moving: list[str], still: list[str], d: np.ndarray, sides: list[np.ndarray], free: float) -> dict | None:
        return self.once(("aside", tuple(moving), frozenset(still), tuple(d)), lambda: way.aside(self(moving), self(still), d, sides, free))

    def __call__(self, ids) -> list[way.Body]:
        out = []
        for i in ids:
            if i not in self.have:
                self.have[i] = [way.Body(i, c.shape) for c in self.built.parts[i].world]
            out += self.have[i]
        return out

    def room(self, moving: list[str], still: list[str], d: np.ndarray) -> tuple[float, str | None]:
        """way.room, each pair of parts measured once."""
        best: tuple[float, str | None] = (way.INF, None)
        for a in moving:
            for b in still:
                key = a, b, tuple(np.round(d, 6))
                if key not in self.gaps:
                    self.gaps[key] = way.room(self([a]), self([b]), d)[0]
                if self.gaps[key] < best[0]:
                    best = self.gaps[key], b
        return best


def _ways(built: Assembled, p: Placed) -> list[np.ndarray]:
    """The ways off its mate to try for a part, the likeliest first: off the face it lies on, or along its shaft (the end
    away from what it is on first), then across."""
    m = built.mates[p.placed_by]
    other = _placed_on(built, p)
    ref = m["a"] if m["a"].split(".")[0] == other else m["b"]
    q = built.parts[other]
    f = q.transform @ q.interfaces[ref.split(".", 1)[1]].matrix()
    z = f[:3, 2]
    if m["kind"] != "against":
        z = z if (_middle(p) - _middle(q)) @ z >= 0 else -z
    return [z, -z, f[:3, 0], -f[:3, 0], f[:3, 1], -f[:3, 1]]


def _middle(p: Placed) -> np.ndarray:
    b = engine.exact_bbox(p.world[0].shape)
    return np.array([b.xmin + b.xmax, b.ymin + b.ymax, b.zmin + b.zmax]) / 2


def _screw_at(j: dict) -> dict:
    """Where a screw of a joint row sits along its axis: head or outer end, thread length, socket and what is needed to get in."""
    size, frame = j["size"], np.array(j["frame"])
    if j.get("press_on"):
        top = j["seat_mm"] + j["length_mm"]
        return {"frame": frame, "kind": "set", "top": top, "length": j["length_mm"], "key": j["key_mm"],
                "body": fasteners.major_max(size) / 2, "from": j.get("hub_top_mm", top), "own": j["into"],
                "travel": j["length_mm"] + max(0.0, (j.get("access_to_mm") or top) - top)}      # from outside the rim
    dk, k, s, _, _ = fasteners.SOCKET_HEAD[size]
    return {"frame": frame, "kind": "socket", "top": j["clamp_mm"] + k, "length": j["length_mm"], "key": s,
            "body": dk / 2, "from": j["clamp_mm"], "own": None, "travel": j["length_mm"]}


def _reach(bodies: _Bodies, j: dict, here: list[str], far: float) -> dict:
    """Whether one screw can go in and be turned with `here` in place (it is not in `here` itself)."""
    s = _screw_at(j)
    still = bodies(here)
    # the screw starts with its tip at the mouth of its hole: its head passes everything from its seat to that far above it.
    # A set screw without a way in through the rim only has its key looked at: its own thread is round it
    skip = {s["own"]} if s["kind"] == "set" and not j.get("access_hole_mm") else set()
    z, by = way.rod(s["body"], s["from"] + 0.01, s["top"] + s["travel"] + 0.01, s["frame"], still, skip)
    if by:
        return {"status": "blocked", "by": by, "room_mm": max(0.0, z - s["top"])}
    z, by = way.rod(s["key"] / math.sqrt(3), s["top"] + 0.01, far, s["frame"], still)
    if not by:
        return {"status": "straight", "by": [], "room_mm": None}
    room = z - s["top"]
    arm = fasteners.KEY_SHORT_ARM.get(s["key"])
    # the short end of an L-key, and the thickness of the key lying across the top of it
    return {"status": "short" if arm and room >= arm + s["key"] else "blocked", "by": by, "room_mm": room}


def _walk(built: Assembled, bodies: _Bodies, order: list[Placed], into: dict[str, str], far: float) -> list[_Put]:
    """The parts in order, each with its way in and its screws, measured against what is there by then."""
    ground = next(p.id for p in built.parts.values() if p.placed_by is None)
    machine: list[str] = [ground]
    hand: dict[str, list[str]] = {}         # a closing part not yet on the machine: what is fitted to it, screws included
    left = [j for j in built.joints if j["kind"] == "bolt" and j.get("screw_id")]
    out = []
    for p in order:
        host = into.get(p.id)
        mine = [p.id, *hand.pop(p.id, [])]
        here = [host, *hand.get(host, [])] if host else list(machine)
        u = _Put(p, mine[1:], here, host)
        tries, best = _ways(built, p), None
        for d in tries:
            free = bodies.room(mine, here, d)
            if free[0] == way.INF:
                u.out = d
                break
            if u.block is None or free[0] > u.block[0]:
                u.block, best = free, d
        if u.out is None:
            u.out = best
            u.turn = bodies.aside(mine, here, best, [w for w in tries if abs(w @ best) < 0.5], u.block[0])
        if u.out is not best or u.turn:
            u.block = None
        u.stop = bodies.room(mine, here, -u.out)
        u.near = bodies.room(mine, [h for h in here if h != _placed_on(built, p) and not h.startswith("screw_")], -u.out)
        there = here + mine
        ready = [j for j in left if _touched(j) <= set(there)]
        left = [j for j in left if j not in ready]
        ids = [j["screw_id"] for j in ready]
        for j in ready:
            there_ = there + [i for i in ids if i != j["screw_id"]]
            u.screws.append({"joint": j, "reach": bodies.once((j["screw_id"], frozenset(there_)), lambda: _reach(bodies, j, there_, far))})
        if host:
            hand.setdefault(host, []).extend([*mine, *ids])
        else:
            machine += [*mine, *ids]
        out.append(u)
    return out


def _nearest(bodies: _Bodies, u: _Put) -> tuple[float, str]:
    """(how near a turned way comes to something, what), exactly, at the positions the page is given."""
    best = way.INF, ""
    for a, b, deg in u.turn["way"]:
        if not deg:
            continue
        at = way.location(way.pose(u.turn["centre"], a * u.out + b * u.turn["side"], u.turn["axis"], deg))
        for m in bodies([u.part.id, *u.with_]):
            moved = m.shape.moved(at)
            best = min([best, *((asm.min_distance(moved, x.shape), x.part) for x in bodies(u.here))])
    return best


def _loop(before: dict[str, set[str]]) -> list[str]:
    """The parts that each wait for another, when no order exists; empty when there is one."""
    left = dict(before)
    while True:
        ready = [p for p, b in left.items() if not (b & left.keys())]
        if not ready:
            return sorted(left)
        for p in ready:
            del left[p]


def _arrange(built: Assembled, bodies: _Bodies, far: float) -> tuple[list[_Put], dict[str, set[str]], list[dict]]:
    """The package's order, changed where a part put on early is in the way of a later part or screw and can wait.
    (the steps, what has to be on before what besides package.needs, why each of those)."""
    before, into, _ = needs(built)
    extra: dict[str, set[str]] = {}
    why: list[dict] = []
    refused: set[tuple[str, str]] = set()
    steps = _walk(built, bodies, build_order(built)[0], into, far)
    for _ in range(3 * len(before)):
        asks = []
        for u in steps:
            if u.block:
                asks.append((u.block[1], {u.part.id}, {"part": u.part.id, "by": u.block[1]}))
            for s in u.screws:
                if s["reach"]["status"] != "straight":
                    asks += [(b, {t for t in _touched(s["joint"]) if t in before}, {"screw": s["joint"]["screw_id"], "by": b})
                             for b in s["reach"]["by"]]
        new = None
        for late, first, reason in asks:
            if late not in before or late in first or not first or any((late, f) in refused for f in first):
                continue
            if _loop({p: b | extra.get(p, set()) | (first if p == late else set()) for p, b in before.items()}):
                # it cannot wait. If that is because of a change made here, that one was no use either: take it back
                for f in first:
                    refused.add((late, f))
                    if late in extra.get(f, set()):
                        refused.add((f, late))
                        extra[f].discard(late)
                        why[:] = [w for w in why if (w["late"], w["first"]) != (f, late)]
                        new = new or "again"
                continue
            extra.setdefault(late, set()).update(first)
            why += [{**reason, "late": late, "first": f} for f in first]
            new = "again"
            break
        if not new:
            break
        steps = _walk(built, bodies, build_order(built, extra)[0], into, far)
    return steps, {k: v for k, v in extra.items() if v}, why


# ---------------------------------------------------------------------------------------------------------- words
def low(label: str) -> str:
    """A part's name inside a sentence: "Front plate" is "front plate"; "NEMA 17" and "Motor Bracket" stay as they are."""
    return label[:1].lower() + label[1:] if label[1:2].islower() and not re.search(r"\s[A-Z][a-z]", label) else label


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


_NUMBER = re.compile(r"\s+\d+$")
_OWN_NAME = re.compile(r"\s([A-Z]|\d+)$")       # "Finger A", "Spacer 2": a name already, so no "the"


def _names(built: Assembled, ids: list[str], the: str = "the ") -> str:
    """"the 4 spacers", "the front plate and the gear"."""
    n: dict[str, list[str]] = {}
    for i in ids:
        n.setdefault(_NUMBER.sub("", built.parts[i].label), []).append(i)
    out = [("" if _OWN_NAME.search(built.parts[v[0]].label) else the) + low(built.parts[v[0]].label) if len(v) == 1 else f"{the}{len(v)} {low(k)}{'' if k.endswith('s') else 's'}" for k, v in n.items()]
    return ", ".join(out[:-1]) + " and " + out[-1] if len(out) > 1 else out[0]


def _look(built: Assembled, p: Placed) -> str:
    """What to know a part by, besides its picture: its size, and for a gear its teeth. Measured on the solid."""
    sp, v = built.resolved.spec.part(p.id), built.resolved.values.get(p.id, {})
    b = engine.exact_bbox(p.components[0].shape)
    size = [b.xlen, b.ylen, b.zlen]

    def mm(x: float) -> str:
        return f"{round(x, 1):g}"
    if sp and sp.template == "spur_gear":
        return f"{v['teeth']:g} teeth, Ø{mm(max(b.xlen, b.ylen))} mm"
    if sp and (sp.template == "wheel" or (sp.hardware and LIBRARY[sp.hardware].category == "Bearings") or v.get("base_shape") in ("cylinder", "tube")):
        return f"Ø{mm(max(b.xlen, b.ylen))} × {mm(b.zlen)} mm"
    return " × ".join(mm(x) for x in sorted(size, reverse=True)) + " mm"


def _side(d: np.ndarray) -> str:
    return "above" if d[2] > SIDE else "underneath" if d[2] < -SIDE else "the side"


def _seat_of(built: Assembled, p: Placed, other: str) -> dict | None:
    """The opening a joint cut in `other` for this part: {tight, lip}."""
    for j in built.joints:
        if j["kind"] == "pass" and j["at"].split(".")[0] == p.id:
            for t in j["through"]:
                if t["part"] == other:
                    d = p.interfaces[j["at"].split(".", 1)[1]].diameter
                    return {"tight": j["opening_mm"] - d <= LEVEL, "lip": t.get("lip_mm") is not None}
    return None


def _mesh(built: Assembled, u: _Put) -> str | None:
    """The gear already there whose teeth this gear's go between: spur gears of one module on parallel axes, as far
    apart as their pitch circles, side by side."""
    spec, vals = built.resolved.spec, built.resolved.values

    def gear(i):
        sp = spec.part(i)
        return sp is not None and sp.template == "spur_gear"
    if not gear(u.part.id):
        return None
    v, f = vals[u.part.id], u.part.transform
    for i in u.here:
        if not gear(i) or abs(vals[i]["module"] - v["module"]) > 1e-6:
            continue
        g = built.parts[i].transform
        off = g[:3, 3] - f[:3, 3]
        along = float(off @ f[:3, 2])
        apart = float(np.linalg.norm(off - along * f[:3, 2]))
        if (abs(f[:3, 2] @ g[:3, 2]) > 0.999 and abs(apart - v["module"] * (v["teeth"] + vals[i]["teeth"]) / 2) < 0.5 * v["module"]
                and abs(along) < max(v["face_width"], vals[i]["face_width"])):
            return i
    return None


def _ends(bodies: _Bodies, part: str, d: np.ndarray) -> list[float]:
    return [float((b.P @ d).max()) for b in bodies([part])]


def _how_far(built: Assembled, bodies: _Bodies, u: _Put) -> str:
    """Where a part that slides along a shaft or into a bore ends up: what stops it, or what it is level with."""
    p, d = u.part, u.out
    if u.stop[0] <= LEVEL:
        return " until it stops"
    other = _placed_on(built, p)
    mine = max(_ends(bodies, p.id, d))
    if any(abs(e - mine) <= LEVEL for e in _ends(bodies, other, d)):
        return " until it is level with the end of the shaft"
    back = max(_ends(bodies, p.id, -d))
    for q in u.here:
        if not q.startswith("screw_") and abs(max(_ends(bodies, q, -d)) - back) <= LEVEL:
            return f" until its end is level with the {'bottom' if d[2] > SIDE else 'top' if d[2] < -SIDE else 'far side'} of {_names(built, [q])}"
    if u.near[0] < FAR:
        return f". Leave {u.near[0]:.1f}".removesuffix(".0") + f" mm between it and {_names(built, [u.near[1]])}"
    over = max(_ends(bodies, other, d)) - mine
    if p.interfaces and over > LEVEL:
        return f". Leave {over:.1f}".removesuffix(".0") + " mm of the shaft showing"
    return ""


def _do(built: Assembled, bodies: _Bodies, group: list[_Put], placing: list, lineage: dict) -> tuple[str, list[str]]:
    """(what to do with the new part, what helps with it)."""
    u, p = group[0], group[0].part
    me, other = _names(built, [x.part.id for x in group]), _placed_on(built, p)
    m, host = built.mates[p.placed_by], built.parts[other]
    ends = {r.split(".")[0]: r.split(".")[1] for r in (m["a"], m["b"])}
    mine, its = p.interfaces[ends[p.id]], host.interfaces[ends[other]]
    it = _names(built, [other])
    hints: list[str] = []
    seat = _seat_of(built, p, other)
    v = built.resolved.values.get(p.id, {})
    if _gap(built, p) is not None:
        rests = _shut_in(built, p, placing, lineage, {q for q in lineage if p.id in lineage[q]})[1]
        text = f"Put {me} on {_names(built, rests)}" if rests else f"Hold {me} {_gap(built, p)['offset']:g} mm off {it}"
    elif seat and seat["tight"]:
        text = f"Press {me} into {it}" + (", as far as the lip" if seat["lip"] else "")
    elif mine.kind in ("bore", "hole") and its.kind == "shaft":
        text = f"Slide {me} onto {it}" + ("'s shaft" if len(host.world) > 1 else "") + _how_far(built, bodies, u)
    elif mine.kind == "shaft" and its.kind in ("bore", "hole"):
        text = f"Push {me} into {it}" + _how_far(built, bodies, u)
    elif u.out[2] > SIDE:
        text = f"Put {me} on {it}"
    elif u.out[2] < -SIDE:
        text = f"Hold {me} under {it}"
    else:
        text = f"Put {me} against {it}"
    if seat and not seat["tight"]:
        text = ("From underneath, put " if u.out[2] < -SIDE else "Put ") + me + ("'s shaft" if len(p.world) > 1 else "") + f" through {it}"
    if mine.kind == its.kind == "face" and u.screws and not text.startswith("Press"):
        text += " and line up the holes"
    if v.get("bore_type") == "d_shaft":
        hints.append("Line up the flat in its bore with the flat on the shaft.")
    if (g := _mesh(built, u)) is not None:
        hints.append(f"Turn it until its teeth go between those of {_names(built, [g])}.")
        duty = built.resolved.spec.duty
        if {p.id, g} == {getattr(duty, "drive_gear", None), getattr(duty, "driven_gear", None)}:      # a gripper: each gear carries a finger
            hints.append(f"Hold the holes for the two fingers so that the fingers will be parallel. One tooth off turns this one by {360 / v['teeth']:.0f}°.")
    for j in built.joints:
        if j.get("press_on") and j.get("into") == p.id and j.get("former_mm"):
            hints.insert(0, f"First cut the {j['size']} thread in its hub: run an {j['size']}×{j['former_mm']:g} socket screw slowly in and out, or use a tap.")
            break
    if u.turn and u.block:
        hints.append(f"It can't go straight in: {_names(built, [u.block[1]])} leaves only {u.block[0]:.0f} mm."
                     + f" Tip it about {max(abs(s[2]) for s in u.turn['way']):.0f}°, as shown.")
        if u.turn["near"][0] < TIGHT:
            hints[-1] += f" It is tight: on this way it comes within {max(u.turn['near'][0], 0.1):.1f} mm of {_names(built, [u.turn['near'][1]])}."
    elif u.block:
        hints.append(f"FORGE found no clear way in for this part: {_names(built, [u.block[1]]) if u.block[1] else 'something'} is in the way. "
                     "Try it with the printed parts before you go on.")
    return text + ".", hints


def _screws(built: Assembled, group: list[_Put]) -> list[dict]:
    """The step's screws, the same ones from the same side together."""
    rows: dict[tuple, dict] = {}
    for u in group:
        for s in u.screws:
            j, at = s["joint"], _screw_at(s["joint"])
            axis = at["frame"][:3, 2]
            key = j["screw"], tuple(np.round(axis, 3) + 0.0), s["reach"]["status"]
            row = rows.setdefault(key, {
                "ids": [], "kind": at["kind"], "size": j["size"], "length_mm": j["length_mm"], "name": f"{j['size']}×{j['length_mm']:g}",
                "key_mm": at["key"], "travel_mm": at["travel"], "axis": axis.tolist(), "reach": s["reach"]["status"], "by": [], "room_mm": s["reach"]["room_mm"], "_j": j})
            row["ids"].append(j["screw_id"])
            row["by"] = list(dict.fromkeys(row["by"] + s["reach"]["by"]))
    out = []
    for r in rows.values():
        j, n = r.pop("_j"), len(r["ids"])
        hints = []
        if r["kind"] == "set":
            text = (f"Turn {'the' if n == 1 else n} {r['name']} set screw{'s' if n > 1 else ''} in"
                    + (" through the hole in the rim" if j.get("access_hole_mm") else "") + f" until {'its tip presses' if n == 1 else 'the tips press'} on the shaft.")
            if j.get("key_reach_mm"):
                hints.append(f"The key's long arm must be longer than {math.ceil(j['key_reach_mm'] - 1e-6)} mm.")
            hints.append("Plastic gives way: tighten it again after the first run.")
        else:
            text = f"Put in {n} {r['name']} screw{'s' if n > 1 else ''} from {_side(np.array(r['axis']))}."
            if j.get("into") and built.parts[j["into"]].material in PRINTED:
                hints.append(f"Drive {'it' if n == 1 else 'them'} in slowly: {'it cuts its' if n == 1 else 'they cut their'} own thread in the plastic.")
        by = _names(built, [b for b in r["by"] if not b.startswith("screw_")]) if any(not b.startswith("screw_") for b in r["by"]) else "another screw"
        if r["reach"] == "short":
            hints.append(f"Use the short end of an L-key: {by} is {r['room_mm']:.0f} mm from the head.")
        elif r["reach"] == "blocked":
            hints.append(f"A hex key can't reach {'it' if n == 1 else 'them'} here: {by} is in the way, and FORGE found no order in which it isn't.")
        r["by"] = [built.parts[b].label for b in r["by"]]
        out.append({**r, "text": text, "hints": hints})
    return out


# ------------------------------------------------------------------------------------------------------- the answer
def _quaternion(R: np.ndarray) -> list[float]:
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2       # never turned by more than 75°, so w is not small
    return [float((R[2, 1] - R[1, 2]) / (4 * w)), float((R[0, 2] - R[2, 0]) / (4 * w)), float((R[1, 0] - R[0, 1]) / (4 * w)), w]


def _path(u: _Put, travel: float) -> dict:
    """The way in as the page draws it: positions from the first to the seat, each {move, turn (a quaternion about `centre`)}."""
    still = [0.0, 0.0, 0.0, 1.0]
    if not u.turn:
        return {"centre": [0.0, 0.0, 0.0], "keys": [{"move": (u.out * travel).tolist(), "turn": still}, {"move": [0.0, 0.0, 0.0], "turn": still}]}
    t = u.turn
    keys = []
    for a, b, deg in t["way"]:
        m = way.pose(t["centre"], a * u.out + b * t["side"], t["axis"], deg)
        keys.append({"move": (a * u.out + b * t["side"]).tolist(), "turn": _quaternion(m[:3, :3])})
    last = keys[-1]
    first = {"move": (np.array(last["move"]) + travel * t["leave"]).tolist(), "turn": last["turn"]}
    return {"centre": t["centre"].tolist(), "keys": [first, *keys[::-1], {"move": [0.0, 0.0, 0.0], "turn": still}]}


def _alike(built: Assembled, item: dict[str, int], a: _Put, b: _Put) -> bool:
    """Whether two steps after each other are the same thing done twice (the second spacer)."""
    def sig(u: _Put):
        return (item.get(u.part.id), _NUMBER.sub("", u.part.label), _placed_on(built, u.part), u.host, u.block is None, tuple(np.round(u.out, 3) + 0.0),
                sorted((s["joint"]["screw"], s["reach"]["status"], tuple(np.round(np.array(s["joint"]["frame"])[:3, 2], 3) + 0.0)) for s in u.screws))
    return item.get(a.part.id) is not None and sig(a) == sig(b) and not a.with_ and not b.with_


def plan(built: Assembled) -> dict:
    """The whole guide: {found, why, steps, ...}. `found` is False, with `why`, when no order exists or parts overlap."""
    from .view import bom

    parts = {p.id: p for p in built.parts.values() if not p.id.startswith("screw_")}
    ground = next(p.id for p in parts.values() if p.placed_by is None)
    base = {"looks": {i: _look(built, p) for i, p in parts.items()}, "ground": ground, "limits": LIMITS}
    if stuck := _loop(needs(built)[0]):
        return {**base, "found": False, "steps": [], "why": f"FORGE can't find an order to build this machine in: {_names(built, stuck)} "
                "each have to go on before the other."}
    if len(parts) < 2:
        return {**base, "found": False, "steps": [], "why": "This is one part: there is nothing to put together."}
    if clashes := built.interference["clashes"]:
        part_of = {c.name: p.id for p in built.parts.values() for c in p.world}
        c = max(clashes, key=lambda c: c["volume_mm3"])
        two = list(dict.fromkeys((part_of[c["a"]], part_of[c["b"]])))
        return {**base, "found": False, "steps": [], "why": f"This machine can't be put together as it is: {_names(built, two)} are in the same place"
                + (f", and {len(clashes) - 1} more pair{'s' if len(clashes) > 2 else ''} of parts overlap" if len(clashes) > 1 else "") + ". The check for interference shows where."}
    bodies = _Bodies(built)
    far = float(np.linalg.norm(built.bbox["size"])) + 50
    puts, extra, why = _arrange(built, bodies, far)
    for u in puts:
        if u.block and u.block[0] > LEVEL:
            rest = [w for w in _ways(built, u.part) if abs(w @ u.out) < 0.5]
            rest.sort(key=lambda w: -w[2])      # upward first: that is where the open side of most machines is
            u.turn = way.around(bodies([u.part.id, *u.with_]), bodies(u.here), u.out, rest[:3], u.block[0])
            if u.turn:
                u.turn["near"] = _nearest(bodies, u)
    item = {i: r["item"] for r in bom(built) for i in r["ids"]}
    placing, _, lineage = _tree(built)
    groups: list[list[_Put]] = []
    for u in puts:
        if groups and _alike(built, item, groups[-1][0], u):
            groups[-1].append(u)
        else:
            groups.append([u])
    steps = []
    for n, g in enumerate(groups, 1):
        u = g[0]
        ids = [x.part.id for x in g]
        text, hints = _do(built, bodies, g, placing, lineage)
        size = max(float((b.hi - b.lo).max()) for b in bodies(ids))
        steps.append({
            "n": n, "parts": ids, "with": u.with_, "here": u.here, "in_hand": u.host is not None,
            "title": _cap(_names(built, ids, "")) if len(ids) > 1 else u.part.label,
            "text": text, "hints": hints, "from": u.out.tolist(), "side": _side(u.out),
            "way": "none" if u.block and not u.turn else "turned" if u.turn and any(k[2] for k in u.turn["way"]) else "straight",
            "path": _path(u, u.block[0] if u.block and not u.turn else max(FAR, 0.9 * size)), "screws": _screws(built, g)})
    rows = [s for u in puts for s in u.screws]
    keys = sorted({_screw_at(s["joint"])["key"] for s in rows})
    cutters = sorted({f"{j['size']}×{j['former_mm']:g}" for j in built.joints if j.get("press_on") and j.get("former_mm")})
    count = {k: sum(s["reach"]["status"] == k for s in rows) for k in ("straight", "short", "blocked")}
    return {**base, "found": True, "why": None, "steps": steps,
            "tools": [f"{k:g} mm hex key" for k in keys]
                     + [f"{c} socket screw or {c.split('×')[0]} tap, to cut the set screw thread" for c in cutters],
            "reach": {"screws": len(rows), **count}, "ways": {k: sum(s["way"] == k for s in steps) for k in ("straight", "turned", "none")},
            "moved": [f"{_cap(_names(built, [w['late']]))} goes on after {_names(built, [w['first']])}: it would be in the way of "
                      + ("a hex key." if "screw" in w else "that part.") for w in why]}


def guide_view(raw: Any) -> dict:
    """The worker job `system_guide`."""
    from .view import _assemble

    return plan(_assemble(raw))
