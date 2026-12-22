"""What FORGE tells the Systems Architect's model about a proposal that failed, beyond the failed
check itself: which parts, which mate carries them, which way and how far to move.

`precheck` reads a raw spec and names structural mistakes all at once, before anything is built (the
builder stops at the first kind it meets). `advice` reads a build whose checks failed. Both are
deterministic. Advice is measured on the boxes round the parts, so a distance in it is enough to
separate two parts but not always the smallest one; nothing here decides whether a system passes.
"""
from __future__ import annotations

import base64
import copy
import re
from typing import Any

import numpy as np
from pydantic import ValidationError

from ..templates import TEMPLATES
from . import expr
from .frames import Interface
from .interfaces import template_interfaces
from .library import LIBRARY
from .spec import JointSpec, MateSpec, PartSpec, SystemSpec

GAP = 1.0          # mm left between two parts that are moved apart
SLIDE = 8.0        # mm a part may be told to slide along the shaft it sits on
MAX_LINES = 8
LINE = 800         # characters of one line; the longest for a real proposal lists a part's interfaces
AXES = "xyz"
REMARKS = {"why", "note", "notes", "title", "comment", "description"}      # words only: nothing is lost with them


def _mm(v: float) -> str:
    return f"{v:+.1f}"


# ------------------------------------------------------------------------------- before the build
def _interfaces(part: dict, linked: set[str]) -> list[str] | None:
    """The interface names of a raw part; None when they can't be told from here (the builder will)."""
    pid, params = part["id"], part.get("params") or {}
    try:
        if part.get("hardware"):
            it = LIBRARY[part["hardware"]]
            return [i.name for i in it.interfaces(it.resolve({})[0])]
        if any(x in linked for x in (f"{pid}.base_holes", f"{pid}.upright_holes", f"{pid}.corner_holes", f"{pid}.base_shape")):
            return None
        tpl = TEMPLATES[part["template"]]
        v = tpl.defaults()
        for k, x in params.items():
            v[k] = tpl.param(k).coerce(x)
        return [i.name for i in template_interfaces(part["template"], v)]
    except Exception:  # noqa: BLE001  an invalid part: the builder's own message is better
        return None


def precheck(spec: dict) -> list[str]:
    """What is wrong with a raw spec, all at once; empty when it can be built. A spec of the wrong shape (a
    number for the mates, thousands of parts) is the model's mistake too, and gets the spec's own message."""
    out: list[str] = []
    if all(len(v) <= 200 for k in ("parts", "mates", "joints", "links") if isinstance(v := spec.get(k), list)):      # the spec's own limit
        try:
            out = _mistakes(spec)
        except (TypeError, AttributeError, KeyError, ValueError):      # a value of a type it cannot read
            pass
    if not out:
        try:
            SystemSpec.model_validate(spec)
        except ValidationError as e:      # the builder's message for a missing field does not say where
            out = [(f"{'.'.join(map(str, d['loc']))}: " if not d["msg"].startswith("Value error") else "")
                   + d["msg"].removeprefix("Value error, ") for d in e.errors()[:50]]
    # the lines quote the proposal: kept short, and free of half characters no request can carry
    return list(dict.fromkeys(x[:LINE].encode(errors="replace").decode() for x in out))


def _mistakes(spec: dict) -> list[str]:
    """Sentences about mates and joints that name something that isn't there, and parts nothing places."""
    parts = {p["id"]: p for p in spec.get("parts", []) if isinstance(p, dict) and isinstance(p.get("id"), str)}
    mates = [m for m in spec.get("mates") or [] if isinstance(m, dict)]
    joints = [j for j in spec.get("joints") or [] if isinstance(j, dict)]
    linked = {str(ln.get("set")) for ln in spec.get("links") or [] if isinstance(ln, dict)}
    names = {pid: _interfaces(p, linked) for pid, p in parts.items()}
    out: list[str] = []

    def known(ref: Any, what: str) -> str | None:
        pid, _, name = str(ref).partition(".")
        if pid not in parts:
            out.append(f"{what} names {ref}, but there is no part '{pid}' (the parts are: {', '.join(parts)}).")
            return None
        if names[pid] is not None and name not in names[pid]:
            out.append(f"{what} names {ref}, but {pid} has no interface '{name}' (it has: {', '.join(names[pid]) or 'none'}).")
        return pid

    near: dict[str, set[str]] = {pid: set() for pid in parts}
    for m in mates:
        what = f"The mate {m.get('a')} → {m.get('b')}"
        a, b = known(m.get("a"), what), known(m.get("b"), what)
        if a and b and a != b:
            near[a].add(b)
            near[b].add(a)
    for j in joints:
        what = f"The joint '{j.get('title') or j.get('at')}'"
        known(j.get("at"), what)
        if j.get("kind") == "set_screw" and (onto := j.get("onto")) and onto not in parts:
            out.append(f"{what} presses on '{onto}', but there is no such part.")
        for t in [*(j.get("through") or []), *([j["into"]] if j.get("into") else [])]:
            if t not in parts:
                out.append(f"{what} cuts '{t}', but there is no such part.")
            elif parts[t].get("hardware"):
                out.append(f"{what} cuts {t}, which is purchased hardware: only made parts can be cut.")
    ground = spec.get("ground") or next(iter(parts), None)
    if ground in parts:
        reach, todo = {ground}, [ground]
        while todo:
            for q in near[todo.pop()] - reach:
                reach.add(q)
                todo.append(q)
        for pid in parts:
            if pid in reach:
                continue
            with_ = sorted(near[pid])
            out.append(f"Nothing places {pid}: " + (
                f"it is mated only to {', '.join(with_)}, and no mate ties that group to {ground}." if with_
                else "no mate names it. A joint does not place a part.")
                + f" Add one mate from an interface of a part that is already placed to an interface of {pid}"
                + (f" ({', '.join(names[pid])})." if names[pid] else "."))
    for what, rows, model in (("part", list(parts.values()), PartSpec), ("mate", mates, MateSpec), ("joint", joints, JointSpec)):
        for row in rows:      # a field the spec doesn't have would be dropped without a word, and the number in it with it
            for k in sorted(set(row) - set(model.model_fields) - REMARKS):
                out.append(f"The {what} {row.get('id') or row.get('title') or row.get('at') or row.get('b')} has a field '{k}' that FORGE does not "
                           f"read" + (": a part's values, a purchased part's options too, go in \"params\"." if what == "part" else
                                      f" (a {what} has: {', '.join(model.model_fields)})."))
    return out


# ------------------------------------------------------------------------------- after the build
class _Placed:
    """The built system as the advice needs it: boxes, frames and who was placed from whom."""

    def __init__(self, build: dict):
        self.build = build
        self.parts = {p["id"]: p for p in build["parts"]}
        self.mates = build["mates"]
        self.written = build["spec"]["mates"]      # as proposed, expressions and all
        self.template = {p["id"]: p.get("template") for p in build["spec"]["parts"]}
        self.params = {p["id"]: p["params"] for p in build["spec"]["parts"]}
        self.box: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.part_of = {}
        for c in build["components"]:
            self.part_of[c["name"]] = c["part"]
            P = np.frombuffer(base64.b64decode(c["mesh"]["positions"]), dtype="<f4").astype(float).reshape(-1, 3)
            lo, hi = P.min(axis=0), P.max(axis=0)
            if c["part"] in self.box:
                lo, hi = np.minimum(lo, self.box[c["part"]][0]), np.maximum(hi, self.box[c["part"]][1])
            self.box[c["part"]] = (lo, hi)
        self.screw = {r["screw_id"]: r["title"] for r in build["joints"] if r.get("screw_id")}
        self.screw_at = {r["screw_id"]: r["at"].split(".")[0] for r in build["joints"] if r.get("screw_id")}

    def frame(self, ref: str) -> np.ndarray:
        pid, name = ref.split(".", 1)
        i = next(x for x in self.parts[pid]["interfaces"] if x["name"] == name)
        return np.array(self.parts[pid]["transform"]) @ Interface(name, i["kind"], tuple(i["origin"]), tuple(i["z"]), tuple(i["x"])).matrix()

    def size_that_moves(self, text: str, by: float, mover: str) -> str | None:
        """The free size of a made part that an offset's expression reads, and the value that shifts the
        offset by `by`: the part then grows with what sits on it, instead of being left behind. Never a size of the mover: it
        would grow into what it has to clear."""
        values = {f"{p['id']}.{k}": v for p in self.build["spec"]["parts"] for k, v in p["params"].items()}
        made = {p["id"] for p in self.build["spec"]["parts"] if p.get("template")}
        try:
            now = expr.evaluate(text, values.__getitem__)
            for ref in sorted(expr.refs(text)):
                pid, name = ref.split(".", 1)
                if pid not in made or pid == mover or ref in self.build["driven"] or name not in ("length", "width"):
                    continue
                slope = expr.evaluate(text, (values | {ref: values[ref] + 1}).__getitem__) - now
                if abs(slope) > 1e-6 and by / slope > 0:
                    return f"make {ref} {values[ref] + by / slope:.1f} (now {values[ref]:g}); its mate's offset {text!r} follows"
        except (expr.ExprError, KeyError, TypeError):      # it reads a hardware property: only the offset itself is offered
            pass
        return None

    def kind(self, ref: str) -> str:
        pid, name = ref.split(".", 1)
        return next(x["kind"] for x in self.parts[pid]["interfaces"] if x["name"] == name)

    def chain(self, pid: str) -> list[tuple[str, dict, str]]:
        """From a part back to the grounded one: (part, the mate that placed it, the part it was placed from)."""
        out = []
        while (k := self.parts[pid]["placed_by"]) is not None and len(out) <= len(self.parts):
            m = self.mates[k]
            a, b = m["a"].split(".")[0], m["b"].split(".")[0]
            parent = a if b == pid else b
            out.append((pid, m, parent))
            pid = parent
        return out


def expr_reads(text: str) -> bool:
    try:
        return bool(expr.refs(text))
    except expr.ExprError:
        return False


def _moves(s: _Placed, mover: str, other: str) -> list[str]:
    """Ways to take `mover` clear of `other`, the shortest first: a direction, a distance and the
    number that does it. Purchased hardware on a face stays where its host carries it, so its host
    moves; a part on a shaft only slides a little along it."""
    (lo, hi), (olo, ohi) = s.box[mover], s.box[other]
    base = s.screw_at.get(other, other)      # a screw goes where the part its joint is at goes
    stop = {other, base} | {p for _, _, p in s.chain(base)}
    if mover in stop:
        return []
    path = []
    for step in s.chain(mover):          # only mates between the mover and what the two parts have in common
        path.append(step)
        if step[2] in stop:
            break
    found = []
    for k in range(3):
        for sign, d in ((1, ohi[k] - lo[k] + GAP), (-1, hi[k] - olo[k] + GAP)):
            way = f"{d:.1f} mm toward {'+' if sign > 0 else '−'}{AXES[k]}"
            for pid, m, _ in path:
                fa = s.frame(m["a"])
                on_shaft = m["kind"] == "align" and "face" not in (s.kind(m["a"]), s.kind(m["b"]))
                side = 1 if m["b"].split(".")[0] == pid else -1
                along = sign * d * side * fa[k, :3]        # the move along the mate's own x, y and z
                col = int(np.argmax(np.abs(along)))
                if abs(abs(along[col]) - d) > 1e-3 * d:
                    continue
                if on_shaft:
                    if col != 2 or d > SLIDE:
                        continue
                elif s.parts[pid]["kind"] == "purchased":
                    host = m["a"].split(".")
                    if col != 2 and host[0] != other and host[1].startswith("upright_") and abs(fa[k, 1]) > 0.999 and sign * fa[k, 1] > 0:
                        found.append((d, f"move {pid} {way}: make {host[0]}.upright_height {2 * d:.1f} mm larger ({pid} sits at its mid-height)"))
                        break
                    continue
                elif col == 2 and abs(m["offset"]) < 1e-9:
                    continue               # two faces that touch: they are meant to
                name = ("dx", "dy", "offset")[col]
                now = s.written[s.mates.index(m)].get(name, 0)
                if col == 2 and not on_shaft and isinstance(now, str) and expr_reads(now):
                    continue               # it stands off by another part's size: a number added there leaves a gap
                size = s.size_that_moves(now, along[col], pid) if isinstance(now, str) else None
                found.append((d, f"move {pid} {way}: " + (
                    size or f"add {_mm(along[col])} to `{name}` of the mate {m['a']} → {m['b']} (now {now if isinstance(now, str) else f'{now:g}'})")))
                break
    found.sort(key=lambda t: t[0])
    hub = _shorter_hub(s, mover, other)
    return ([hub] if hub else []) + [t for _, t in found[:2 if hub else 3]]


def _shorter_hub(s: _Placed, gear: str, other: str) -> str | None:
    """A gear whose hub, not its teeth, runs into what stands in front of it."""
    q = s.params.get(gear, {})
    hub = q.get("hub_length") if s.template.get(gear) == "spur_gear" and q.get("hub_diameter") else None
    if not hub:
        return None
    z = np.array(s.parts[gear]["transform"])[:3, 2]
    k = int(np.argmax(np.abs(z)))
    (lo, hi), (olo, ohi) = s.box[gear], s.box[other]
    d = hi[k] - olo[k] if z[k] > 0 else ohi[k] - lo[k]
    new = hub - d - 0.2
    return f"make {gear}.hub_length {new:.2f} (now {hub:g}), by its link if it has one" if 0 < d < hub and new >= 0.5 else None


def _passes(s: _Placed, a: str, b: str, volume: float) -> str | None:
    """A shaft, boss or bearing of `a` whose axis runs through the made part `b` with no opening for it.
    An overlap larger than that shaft is something else."""
    if s.parts[b]["kind"] != "made" or a in s.screw or s.template.get(b) in ("spur_gear", "wheel"):
        return None
    lo, hi = s.box[b]
    open_ = {(r["at"], t["part"]) for r in s.build["joints"] if r["kind"] == "pass" for t in r["through"]}
    rows = [i for i in s.parts[a]["interfaces"] if i["kind"] == "shaft" and i["length"] and i["diameter"]
            and volume <= 1.2 * np.pi / 4 * i["diameter"] ** 2 * i["length"]]
    for i in sorted(rows, key=lambda i: -i["diameter"]):      # a motor's boss before its shaft
        ref = f"{a}.{i['name']}"
        f = s.frame(ref)
        pts = [f[:3, 3] + f[:3, 2] * i["length"] * t for t in np.linspace(0.05, 0.95, 19)]
        if any(np.all(p > lo + 0.01) and np.all(p < hi - 0.01) for p in pts):
            if (ref, b) in open_:
                return None
            return (f'if {a} is meant to go through or sit in {b}, add the joint {{"kind": "pass", "at": "{ref}", "through": ["{b}"]}}'
                    + (' (with "clearance": 0, "depth" and "opening" for a bearing\'s seat)' if i["name"] == "outer" else ""))
    return None


def _seat(s: _Placed, a: str, b: str) -> str | None:
    """A bearing in a part whose blind seat for it is on the wrong side or too shallow: the seat that fits
    where the bearing sits."""
    for j, row in zip(s.build["spec"]["joints"], s.build["joints"]):
        bearing = row["at"].split(".")[0]
        if row["kind"] != "pass" or bearing not in (a, b):
            continue
        host = b if bearing == a else a
        t = next((t for t in row["through"] if t["part"] == host and "lip_mm" in t), None)
        if t is None:
            continue
        iface = next(i for i in s.parts[bearing]["interfaces"] if i["name"] == row["at"].split(".")[1])
        lo, hi = t["from_mm"] - t["lip_mm"], t["to_mm"]      # the host's material along the joint's axis
        if j["reverse"]:
            lo, hi = -hi, -lo
        # the bearing fills 0 … length there: the seat each side would need, and the lip it leaves
        sides = [(d, lip, rev) for d, lip, rev in ((hi, -lo, "false"), (iface["length"] - lo, hi - iface["length"], "true"))
                 if lip >= 0.8 - 1e-6 and d > 0]
        if sides:
            d, lip, rev = min(sides)
            return (f'the seat does not match where {bearing} sits: in the joint at {row["at"]} set "depth": {d:.6g} and "reverse": {rev} '
                    f"(that leaves a {lip:.1f} mm lip)")
        return f"{bearing} goes right through {host}: make {host} at least 1 mm thicker, or let {bearing} stand 1 mm proud by the `offset` of its mate"
    return None


def _overlaps(s: _Placed) -> list[str]:
    out, seen = [], set()
    fitted = {}
    for m in s.mates:
        if {s.kind(m["a"]), s.kind(m["b"])} <= {"shaft", "bore", "hole"}:
            fitted[frozenset((m["a"].split(".")[0], m["b"].split(".")[0]))] = m
    for c in sorted(s.build["interference"]["clashes"], key=lambda c: -c["volume_mm3"]):
        a, b = s.part_of.get(c["a"], c["a"]), s.part_of.get(c["b"], c["b"])
        if frozenset((a, b)) in seen or a == b:
            continue
        seen.add(frozenset((a, b)))
        head = f"{a} and {b} overlap by {c['volume_mm3']:.1f} mm³: "
        if a in s.screw or b in s.screw:
            sc, o = (a, b) if a in s.screw else (b, a)
            out.append(head + f"{sc} is the screw of the joint '{s.screw[sc]}'. "
                       + (f"Its neighbour {o} is the screw of '{s.screw[o]}': move one joint" if o in s.screw
                          else "To clear the screw and its head: " + "; or ".join(
                              [*_moves(s, o, sc)[:2], "move that joint across its face (`dx`, `dy`) if it is not at a motor's hole"])) + ".")
        elif seat := _seat(s, a, b):
            out.append(head + seat + ".")
        elif (m := fitted.get(frozenset((a, b)))) is not None:
            dia = {x: next(i["diameter"] for i in s.parts[x.split(".")[0]]["interfaces"] if i["name"] == x.split(".")[1]) for x in (m["a"], m["b"])}
            out.append(head + "they share an axis (" + ", ".join(f"{k} Ø{v:g}" for k, v in dia.items() if v) + "). Either the bore is "
                       "smaller than the shaft, a flat in the bore has no flat on the shaft there (flat_depth, bore_type), or a collar or "
                       "another feature of one reaches into the other along the axis.")
        else:
            deep = sorted((a, b), key=lambda p: -len(s.chain(p)))
            hint = _passes(s, a, b, c["volume_mm3"]) or _passes(s, b, a, c["volume_mm3"])
            ways = _moves(s, *deep) or _moves(s, *deep[::-1])
            out.append(head + ("; or ".join([*([hint] if hint else []), *ways])
                              or "move one of them, or make one smaller") + ".")
    return out


def _ground(s: _Placed, spec: dict) -> list[str]:
    out, params = [], {p["id"]: p for p in spec["parts"]}
    duty = s.build.get("duty") or {}
    supports = {r["part"]: r["gap_mm"] for r in (duty.get("ground") or {}).get("supports", [])}
    for pid, gap in supports.items():
        h = params[pid]["params"].get("height") if pid in params else None
        if gap < 0 and h is not None:
            new = h + gap - 0.5
            out.append(f"{pid} is {-gap:.2f} mm too low: " + (
                f"make its height {new:.2f} mm (now {h:g}), by its link if it has one; it then ends 0.5 mm above the ground." if new >= 2
                else f"its height ({h:g} mm) has no room for that, so the part it hangs from is too low: use larger wheels, or carry "
                     "the motors lower on it."))
    text = next((c["detail"] for c in s.build["checks"] if c["id"] == "ground"), "")
    for pid, d in re.findall(r"(\w+) reaches ([\d.]+) mm below", text):
        if pid not in supports and pid not in s.screw:
            out.append(f"{pid} is {d} mm below the ground: make every driven wheel at least {2 * float(d) + 4:.1f} mm larger in diameter, "
                       f"or put {pid} higher relative to the motor shafts.")
    return out


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _nearer(frames, before: dict, spec: dict, u: str, lowers: list[str], z: np.ndarray) -> float | None:
    """How much nearer along z a rewritten spec puts `u` to the end of each of `lowers` that faces it, read from
    the placement itself (build.frames: no solid is built), so a part that follows the edit through a link, an
    expression or a chain of mates is seen to follow. None when the spec can't be placed, when a part turns, or
    when the lowers do not all come the same distance nearer."""
    try:
        after = frames(spec)
        if not np.allclose(after[u].transform[:3, :3], before[u].transform[:3, :3], atol=1e-9):
            return None
        up = float((after[u].transform[:3, 3] - before[u].transform[:3, 3]) @ z)
        got = set()
        for lo in lowers:
            end = "top" if float(before[lo].transform[:3, 2] @ z) > 0 else "bottom"
            if not np.allclose(after[lo].transform[:3, :3], before[lo].transform[:3, :3], atol=1e-9):
                return None
            at = [(p[lo].transform @ p[lo].interfaces[end].matrix())[:3, 3] for p in (before, after)]
            got.add(round(float((at[1] - at[0]) @ z) - up, 6))
        return got.pop() if len(got) == 1 else None
    except Exception:  # noqa: BLE001  an edit that can't be placed is not advice
        return None


def _open_stacks(s: _Placed) -> list[str]:
    """Screws whose clamped parts do not touch (`open` in a joint's row): which part is how far from which, and
    the number that closes the gap. The upper part comes down by its own mate's offset; or the parts under it
    grow to meet it, where they are made blocks or cylinders. A longer part is offered only when placing the
    rewritten system shows the gap closed by it (_nearer): not when the upper part follows that length. One line
    for a part that is clear of several by the same distance."""
    from .build import frames        # build.py and joints.py build the solids; nothing else here needs them
    from .joints import TOUCH_MIN
    groups: dict[tuple, list[str]] = {}
    slivers = []
    for r in s.build["joints"]:
        for o in r.get("open", []):
            if o.get("area_mm2"):
                slivers.append(f"{o['upper']} rests on {o['lower']} on only {o['area_mm2']:.2f} mm² round the screw, and less than "
                               f"{TOUCH_MIN:g} mm² does not count as touching: make {o['lower']} wider round the screw's clearance "
                               "hole, or move the joint.")
                continue
            z = np.array(r["frame"])[:3, 2]
            groups.setdefault((o["upper"], round(o["gap_mm"], 2), *np.round(z, 6)), []).append(o["lower"])
    out = list(dict.fromkeys(slivers))
    before = None
    for (u, gap, *z), lowers in groups.items():
        z, lowers = np.array(z), list(dict.fromkeys(lowers))
        if gap <= 0:
            out.append(f"{u} and {_list(lowers)} are level along the screw but not over each other: make "
                       f"{'it' if len(lowers) == 1 else 'each'} wider than the screw's clearance hole where the screw is, or move the joint.")
            continue
        if before is None:
            try:
                before = frames(copy.deepcopy(s.build["spec"]))
            except Exception:  # noqa: BLE001
                before = {}

        def closes(spec: dict) -> bool | None:
            """True: placing it shows the gap closed. False: shown not to. None: it could not be placed here."""
            if not before:
                return None
            d = _nearer(frames, before, spec, u, lowers, z)
            return None if d is None else abs(d - gap) < 1e-6 * max(gap, 1)

        ways = []
        k = s.parts[u]["placed_by"]
        if k is not None:
            m, now = s.mates[k], s.written[k].get("offset", 0)
            side = 1 if m["b"].split(".")[0] == u else -1
            along = -gap * side * float(s.frame(m["a"])[:3, 2] @ z)      # the way down the screw, along the mate's own z
            if abs(abs(along) - gap) < 1e-6 * max(gap, 1):
                moved = copy.deepcopy(s.build["spec"])
                moved["mates"][k]["offset"] = f"({now}) + ({along:.6g})" if isinstance(now, str) else now + along
                if closes(moved) is not False:      # what stands under it may be placed from it, and come down with it
                    ways.append(f"add {along:.6g} to `offset` of the mate {m['a']} → {m['b']} (now {now!r})" if isinstance(now, str)
                                else f"set `offset` of the mate {m['a']} → {m['b']} to {now + along:.6g} (now {now:g})")
        grow = [(lo, h) for lo in lowers if s.template.get(lo) == "custom" and f"{lo}.height" not in s.build["driven"]
                and isinstance(h := s.params.get(lo, {}).get("height"), (int, float)) and not isinstance(h, bool)]
        follows = any(f"{lo}.height" in d["reads"] for lo in lowers for t, d in s.build["driven"].items() if t.split(".")[0] == u)
        if grow and len({h for _, h in grow}) == 1 and not follows:
            longer = copy.deepcopy(s.build["spec"])
            for p in longer["parts"]:
                if any(p["id"] == lo for lo, _ in grow):
                    p["params"]["height"] = grow[0][1] + gap
            if closes(longer):
                ways.append(f"make {_list([f'{lo}.height' for lo, _ in grow])} {grow[0][1] + gap:.6g} (now {grow[0][1]:g})"
                            + ("; what is linked to it follows" if len(grow) < len(lowers) else ""))
        out.append(f"{u} is {gap:.2f} mm clear of {_list(lowers)} along {'its screw' if len(lowers) == 1 else 'their screws'}, and a screw "
                   "holds only parts that touch. " + ("Either " + "; or ".join(ways) if len(ways) > 1 else
                                                      ways[0][0].upper() + ways[0][1:] if ways else f"Move {u} that far toward {_list(lowers)}") + ".")
    return out


def _bad_mates(s: _Placed) -> list[str]:
    out = []
    for i, m in enumerate(s.mates):
        if m["ok"] or m["frame_ok"]:
            continue
        b = m["b"].split(".")[0]
        k = s.parts[b]["placed_by"]
        other = f"{s.mates[k]['a']} → {s.mates[k]['b']}" if k is not None and k != i else "other mates"
        out.append(f"The mate {m['a']} → {m['b']} does not hold because {b} is already placed by {other}. Delete one of the two: "
                   "one mate per part is enough.")
    return out


def _opening(build: dict) -> list[str]:
    """A gripper that is blocked on its way open, or doesn't open far enough: the turn its object needs."""
    d, out = build.get("duty") or {}, build["spec"].get("duty") or {}
    jaw, levers, w = d.get("jaw"), d.get("lever_mm"), out.get("object_width")
    if not (jaw and levers and w) or min(levers) <= 0:
        return []
    s = (w + 4 - jaw["closed_mm"]) / (levers[0] + levers[1])      # each finger's contact line swings L sin θ
    if not 0 < s < 0.95:
        return [f"The fingers are too short for a {w:g} mm object: lengthen them."] if s >= 0.95 else []
    need = float(np.ceil(np.degrees(np.arcsin(s))))
    if need == out.get("open_deg"):
        return ["The fingers need that turn, so move what blocks them: longer plates put the spacers further out, and longer "
                "fingers need less turn."]
    return [f"To take the {w:g} mm object the fingers need about {need:g}° (open_deg is {out.get('open_deg'):g}): set open_deg to {need:g}."]


def explain(errors: list[str]) -> list[str]:
    """More about the builder's refusals that a model tends to misread: a joint whose axis misses a part."""
    out = []
    for e in errors:
        if m := re.search(r": (\w+) has no material behind (\S+) for the screw", e):
            out.append(f"The screw's thread starts at the joint origin and runs against the joint's z. Check `dx`, `dy` and `reverse` at {m[2]}, or put `at` on the "
                       f"face of {m[1]} that touches the clamped part (for a spacer `{m[1]}.top` or `{m[1]}.bottom`), so the screw is where {m[1]} is.")
        elif m := re.search(r": (\w+) has no shaft where the screw crosses the bore of (\S+)\.$", e):
            out.append(f"Check the mate between {m[1]} and {m[2]}, then set `along` within the shaft's overlap with the hub, measured along the bore's z.")
        elif m := re.search(r"The joint '(.+)': (\w+) has no material around the shaft for the screw to thread into\.", e):
            out.append(f"For '{m[1]}', set `into` to the hub that owns the bore. If {m[2]} is that hub, adjust `along` or `angle` "
                       "so the screw crosses its wall where the shaft reaches it.")
        elif m := re.search(r": (\w+) has no material around the screw's axis", e):
            out.append(f"{m[1]} is not where the screw's head should sit. At a motor's hole: {m[1]} does not cover the whole motor face, so make "
                       f"{m[1]} larger or move the motor further in from its edge. Elsewhere: {m[1]} is too small to reach "
                       f"there (make it larger), or it is not on the +z side of the joint's `at` (use another interface or set `reverse`).")
        elif m := re.search(r": (\w+) has no material on the axis of (\S+)\.$", e):
            out.append(f"The axis of {m[2]} does not meet {m[1]}: take {m[1]} out of `through`, or move one of them.")
        elif m := re.search(r"leaves no lip in (\w+), which is ([\d.]+) mm thick", e):
            out.append(f"Make {m[1]} thicker than the seat is deep, or the seat's `depth` at most {float(m[2]) - 1:.6g}.")
        elif m := re.search(r"reads (\w+)\.\w+, which doesn't exist", e):
            out.append(f"In an expression a part is named by its id in `parts`, not by its library item or template: check '{m[1]}'.")
    return list(dict.fromkeys(out))[:4]


def advice(build: dict) -> list[str]:
    """What to change, for the failed checks FORGE can say more about. [] when it can't."""
    failed = {c["id"] for c in build["checks"] if c["status"] == "fail"}
    turn = _opening(build) if failed & {"travel", "jaw"} else []
    if not failed & {"mates", "interference", "ground", "fasteners"}:
        return turn
    s = _Placed(build)
    out = turn + (_bad_mates(s) if "mates" in failed else [])
    if "fasteners" in failed:
        out += _open_stacks(s)
    if "ground" in failed:
        out += _ground(s, build["spec"])
    if "interference" in failed:
        out += _overlaps(s)
    if len(out) > MAX_LINES:
        out = out[:MAX_LINES] + [f"and {len(out) - MAX_LINES} more; the first ones are the largest."]
    return out
