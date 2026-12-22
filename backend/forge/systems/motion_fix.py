"""After a collision in motion (motion.py): which change of one value clears it.

Ordinary code, no model. The levers are the numbers a machine already has: how far a mate holds a part along a shaft or
across a face, and the sizes of made parts. For each, `_Search.estimate` places the colliding solids again with that one
number changed (no solid but theirs is built) and finds the smallest step, on a grid of STEP mm, at which their paths stay
CLEAR mm apart. An estimate is never offered. `_Search.prove` applies it through the same transaction as any edit
(graph.apply_change), which rebuilds the machine and runs every check, and then runs the whole motion again. Only what
comes out with no failing check, no check worse than before, the same parts moving, no less of a shaft in any hole and a
clear motion is a choice. A choice is the smallest step of its own number that was found, not the best possible design.

A size the request states is not touched, nor one a link of the spec fixes to a plain number. When only such a change
works, it is said (`stated`), and left to whoever asked for it.
"""
from __future__ import annotations

import copy
import heapq
import itertools
import math
import re
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from .. import assembly as asm
from .. import engine
from ..templates import TEMPLATES
from . import asked, expr, motion, running
from .build import Assembled, SystemError_, _build_part, check_for_change, frames
from .frames import inverse, location
from .graph import apply_change, resolve
from .gripper import turn

STEP = 0.5            # mm: choices are whole steps of this
CLEAR = 0.5           # mm left between the paths of two solids
FURTHEST = 30.0       # mm a number may change by
SHRINK = 0.5          # a size keeps at least this share of itself
CHOICES = 3
BUDGET_S = 150.0      # of the whole search
HOLD_TOL = 0.05       # mm of a shaft's length in a hole that may go missing
WORSE = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}
SIZES = re.compile(r"(^|_)(length|width|height|thickness|diameter)$")
NOT_SIZES = re.compile(r"bore|hole|shaft|countersink|inner|slot|flat|pilot|lip|thread")
SMALLER = {"length": ("shorter", "longer"), "width": ("narrower", "wider"), "height": ("lower", "taller"),
           "thickness": ("thinner", "thicker"), "diameter": ("smaller", "larger")}


@dataclass
class Lever:
    """One number of the spec. `fixed`: stated by the request, or tied to a plain number by a link."""
    kind: str                  # "mate" or "size"
    param: str
    part: str                  # the part it moves, or whose size it is
    now: float
    mate: int | None = None
    link: int | None = None    # the link that holds it, when that link is a plain number
    written: Any = None        # the number or expression in the spec
    fixed: str | None = None   # why it is not FORGE's to change
    mm: float = 0.0

    def value(self, mm: float) -> Any:
        if self.kind == "mate" and isinstance(self.written, str):
            try:
                return round(float(self.written) + mm, 6)
            except ValueError:
                return f"({self.written}) {'+' if mm > 0 else '-'} {abs(mm):g}"
        return round(self.now + mm, 6)

    def edit(self, mm: float) -> dict:
        return ({"mate": self.mate, "param": self.param, "value": self.value(mm)} if self.kind == "mate"
                else {"part": self.part, "param": self.param, "value": self.value(mm)})


def _g(v: float) -> str:
    return f"{round(v, 3):g}"


def _short(why: str) -> str:
    """The first point of a reason: a check's own text lists every case."""
    cut = re.split(r"(?<=\D)\. |; ", why, maxsplit=1)[0].rstrip(".")
    return cut if len(cut) <= 200 else cut[:199].rsplit(" ", 1)[0] + "…"


def _numbers(request: str) -> set[float]:
    """Every number of the request as it is written, and its lengths in mm: "6 cm" is 6 and 60."""
    out = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", request or "")}
    for t in asked.read(request or ""):
        if t.kind in ("len", "dims"):
            out |= set(t.value) if isinstance(t.value, list) else {t.value}
    return {round(v, 3) for v in out}


def _plain(text: Any) -> bool:
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def _held(built: Assembled) -> dict[tuple[str, str], float]:
    """(part with the shaft, part round it) → mm of the shaft's length that is inside that part's hole."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    lk, out = motion._Links(built), {}
    for s, sn, h, _ in lk.pairs:
        i, to = built.parts[s].interfaces[sn], location(inverse(lk.frame(s, sn)))
        best = 0.0
        for face in (f for c in built.parts[h].world for f in c.shape.moved(to).Faces()):
            if face.geomType() != "CYLINDER":
                continue
            cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
            at = cyl.Axis().Location()
            if (abs(abs(cyl.Axis().Direction().Z()) - 1) < motion.TILT_TOL and math.hypot(at.X(), at.Y()) < motion.AXIS_TOL
                    and -0.2 <= 2 * cyl.Radius() - i.diameter <= motion.PLAY_MAX):
                bb = engine.exact_bbox(face)
                best = max(best, min(bb.zmax, i.length or math.inf) - max(bb.zmin, 0.0))
        out[s, h] = best
    return out


class _Search:
    def __init__(self, built: Assembled, m: dict, got: dict, request: str | None, budget: float):
        self.t0 = time.monotonic()
        self.end = self.t0 + budget
        self.built, self.m, self.got, self.request = built, m, got, request or ""
        self.spec = built.resolved.canonical()
        self.parts = built.parts
        self.sw = motion._Sweep(built, m, budget)
        self.home = {p.id: p.transform for p in built.parts.values()}
        self.values = built.resolved.values
        at = {r["screw_id"]: r["at"].split(".")[0] for r in built.joints if r.get("screw_id")}
        self.host = {n: at.get(pid, pid) for n, pid in self.sw.part.items()}
        self.solo = {n: (None if self.host[n] != pid else k) for pid, p in built.parts.items()
                     for k, n in enumerate(c.name for c in p.world)}
        self._local: dict = {}
        self._mesh: dict = {}
        self.pairs: list[tuple[str, str]] = []
        for c in got["clashes"]:
            self.add(c["a"], c["b"])
        self.around()
        # what already shares room as built has to come apart too, or that check goes on failing
        self.stuck = [(c["a"], c["b"]) for c in built.interference["clashes"] if c["a"] in self.host and c["b"] in self.host]
        self.resized: frozenset = frozenset()
        self.tried: list[dict] = []
        self.looked = 0
        self.before = {c["id"]: c["status"] for c in built.checks}
        self.hold: dict | None = None
        self.said: list[dict] | None = None

    # ------------------------------------------------------------------ what has to come apart
    def late(self) -> bool:
        return time.monotonic() > self.end

    def add(self, a: str, b: str) -> bool:
        if a not in self.host or b not in self.host or (a, b) in self.pairs or (b, a) in self.pairs:
            return False
        self.pairs.append((a, b))
        return True

    def around(self) -> None:
        """Every fixed solid in the way of a part that met one, not only the first it met on each side."""
        if self.m["kind"] == "swing":
            return
        for a in dict.fromkeys(a for a, b in self.pairs if b not in self.sw.group):
            g = self.m["groups"][self.sw.group[a]]
            q = motion._ring(self.sw, a, g)
            to = inverse(motion._axis_frame(g))
            for b in self.sw.still:
                if (frozenset((a, b)) in self.sw.threaded or self.late()
                        or not motion._paths_near(q, running._ring(self.sw.comp[b].shape, to)) or self.sw.shared(a, b, 0.0)):
                    continue
                if not self.apart(a, b, self.home, {}, 0.0):
                    self.add(a, b)

    # ------------------------------------------------------------------ the solids, with one number changed
    def local(self, name: str, res=None, changed: frozenset = frozenset()):
        """(a key, the solid in its host's own coordinates); a part whose sizes changed is built again, without the holes
        its joints cut."""
        host, k = self.host[name], self.solo[name]
        if res is None or host not in changed or k is None:
            key = (name,)
            if key not in self._local:
                self._local[key] = self.sw.comp[name].shape.moved(location(inverse(self.home[host])))
        else:
            key = (name, repr(sorted(res.values[host].items(), key=lambda x: x[0])))
            if key not in self._local:
                self._local[key] = _build_part(res, res.spec.part(host)).components[k].shape
        return key, self._local[key]

    def axis(self, g: dict, at: dict) -> dict:
        """The line a group turns about, gone along with the motor it belongs to (or the part, for a geared shaft)."""
        o, z = np.array(g["origin"]), np.array(g["axis"])
        shaft = self.parts[g["motor"]].interfaces.get("shaft")
        f = self.home[g["motor"]] @ shaft.matrix() if shaft else None
        own = f is not None and motion._off(o, z, f[:3, 3]) < motion.AXIS_TOL and abs(abs(float(f[:3, 2] @ z)) - 1) < 1e-6
        p = g["motor"] if own else g["part"]
        d = at[p] @ inverse(self.home[p])
        return {"origin": (d[:3, :3] @ o + d[:3, 3]).tolist(), "axis": (d[:3, :3] @ z).tolist()}

    def apart(self, a: str, b: str, at: dict, solids: dict, margin: float) -> bool:
        """Whether the two stay clear of each other all the way, with the parts placed at `at`."""
        (ka, sa), (kb, sb) = (solids.get(n) or self.local(n) for n in (a, b))
        Ta, Tb = at[self.host[a]], at[self.host[b]]
        ga = self.sw.group.get(a)
        if ga is None:
            a, b, ka, kb, sa, sb, Ta, Tb, ga = b, a, kb, ka, sb, sa, Tb, Ta, self.sw.group[b]
        G = self.m["groups"]
        if b not in self.sw.group and self.m["kind"] != "swing":
            to = inverse(motion._axis_frame(self.axis(G[ga], at)))
            P, Q = self.seen(ka, sa, to @ Ta), self.seen(kb, sb, to @ Tb)
            for dz in ((-margin, 0.0, margin) if margin else (0.0,)):
                R = (Q[0] + np.array([0, 0, dz]), Q[1])
                lo, hi = max(P[0][:, 2].min(), R[0][:, 2].min()), min(P[0][:, 2].max(), R[0][:, 2].max())
                if hi - lo > running.THIN and running._depth(P, R, lo, hi) > (-margin if margin else running.DEEP):
                    return False
            return True
        axes = {k: self.axis(G[k], at) for k in {ga, self.sw.group.get(b, ga)}}

        def put(n, s, T, v):
            k = self.sw.group.get(n)
            return s.moved(location(T if k is None else turn(np.array(axes[k]["origin"]), np.array(axes[k]["axis"]), v * G[k]["per_unit"]) @ T))

        for v in self.stops():
            if self.late() or asm._overlap(put(a, sa, Ta, v), put(b, sb, Tb, v)) is not None:
                return False
        return True

    def stops(self) -> list[float]:
        """The values of the motion to look at: where they met first, then the others."""
        n = motion.POSITIONS
        if self.m["kind"] == "swing":
            every = [float(v) for v in np.linspace(self.m["open"], self.m["close"], n)]
        else:
            slow = max(360.0 / abs(g["per_unit"]) for g in self.m["groups"])
            every = [slow * k / n for k in range(n)]
        return list(dict.fromkeys([c["seen_at"] for c in self.got["clashes"]] + every))

    def seen(self, key: tuple, shape, to: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if key not in self._mesh:
            self._mesh[key] = running.mesh(shape, np.eye(4))
        P, T = self._mesh[key]
        return P @ to[:3, :3].T + to[:3, 3], T

    # ------------------------------------------------------------------ the numbers that can change
    def levers(self) -> list[Lever]:
        out, stated = [], _numbers(self.request)

        def why(v: float) -> str | None:
            return "your request says" if round(abs(v), 3) in stated and v else None

        for i, (m, row) in enumerate(zip(self.built.resolved.spec.mates, self.built.mates)):
            if not row["placed"]:
                continue
            a, b = m.a.split(".")[0], m.b.split(".")[0]
            moved = b if self.parts[b].placed_by == i else a
            kinds = {self.parts[x.split(".")[0]].interfaces[x.split(".")[1]].kind for x in (m.a, m.b)}
            # along a shaft, or across a face: two faces that touch stay touching
            for name in ("offset",) if kinds & {"shaft", "bore"} else ("dx", "dy"):
                written = getattr(m, name)
                now = float(expr.evaluate(written, self.built.resolved.get)) if isinstance(written, str) else float(written)
                out.append(Lever("mate", name, moved, now, mate=i, written=written, fixed=why(now)))
        links = {ln.set: (k, ln) for k, ln in enumerate(self.built.resolved.spec.links)}
        for p in self.built.resolved.spec.parts:
            if not p.template or self.parts[p.id].bought:
                continue
            for q in TEMPLATES[p.template].params:
                v, ref = self.values[p.id].get(q.name), f"{p.id}.{q.name}"
                if q.unit != "mm" or not SIZES.search(q.name) or NOT_SIZES.search(q.name) or isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                    continue
                if ref not in links:
                    out.append(Lever("size", q.name, p.id, float(v), written=v, fixed=why(float(v))))
                elif _plain(links[ref][1].to):
                    out.append(Lever("size", q.name, p.id, float(v), link=links[ref][0], written=v,
                                     fixed=why(float(v)) or "a rule of this design fixes it at"))
        return out

    def edited(self, lv: Lever, mm: float) -> dict:
        spec = copy.deepcopy(self.spec)
        if lv.kind == "mate":
            spec["mates"][lv.mate][lv.param] = lv.value(mm)
        elif lv.link is not None:
            spec["links"][lv.link]["to"] = lv.value(mm)
        else:
            next(p for p in spec["parts"] if p["id"] == lv.part)["params"][lv.param] = lv.value(mm)
        return spec

    def placed(self, lv: Lever, mm: float) -> tuple[dict, dict] | None:
        """(where every part is, the solids of the pairs) with the change made; None when there is no such machine."""
        try:
            spec = self.edited(lv, mm)
            res = resolve(spec)
            if not res.ok:
                return None
            at = {p: q.transform for p, q in frames(spec).items()}
            changed = frozenset(p for p, v in res.values.items() if v != self.values[p])
            self.resized = changed
            return at, {n: self.local(n, res, changed) for n in dict.fromkeys(x for pair in self.pairs for x in pair)}
        except (SystemError_, engine.DesignError, ValueError):
            return None

    def estimate(self, lv: Lever) -> list[float]:
        """The smallest step up and the smallest step down at which the pairs stay clear."""
        out = []
        for sign in (1, -1):
            most = FURTHEST if lv.kind == "mate" or sign > 0 else min(FURTHEST, lv.now * SHRINK)
            first = self.placed(lv, sign * STEP)
            if first is None or not self.matters(*first):
                continue
            last, reach = 0, None
            end = int(most / STEP + 1e-9)
            steps = [*(k for k in (1, 2, 4, 8, 16, 32) if k < end), end] if end else []
            for k in steps:
                if self.late():
                    return out
                if self.clears(lv, sign * k * STEP):
                    reach = k
                    break
                last = k
            if reach is None:
                continue
            while reach - last > 1:
                mid = (reach + last) // 2
                last, reach = (last, mid) if self.clears(lv, sign * mid * STEP) else (mid, reach)
            out.append(sign * reach * STEP)
        return out

    def matters(self, at: dict, solids: dict) -> bool:
        """Whether the change moves one of every pair that has to come apart against the other, or alters a shape of it. A
        pair it leaves as it is goes on overlapping: no step of this number can be the answer."""
        for a, b in [*self.pairs, *self.stuck]:
            if any(len(solids[n][0]) > 1 for n in (a, b) if n in solids) or {self.host[a], self.host[b]} & self.resized:
                continue
            if a not in self.sw.group:
                a, b = b, a
            now, was = inverse(at[self.host[b]]), inverse(self.home[self.host[b]])
            if not np.allclose(now @ at[self.host[a]], was @ self.home[self.host[a]], atol=1e-6):
                continue
            if a in self.sw.group and (a, b) in self.pairs:      # both moved alike, but the axis did not
                g = self.m["groups"][self.sw.group[a]]
                now, was = inverse(motion._axis_frame(self.axis(g, at))), inverse(motion._axis_frame(g))
                if not np.allclose(now @ at[self.host[a]], was @ self.home[self.host[a]], atol=1e-6):
                    continue
            return False
        return True

    def clears(self, lv: Lever, mm: float) -> bool:
        got = self.placed(lv, mm)
        return got is not None and all(self.apart(a, b, *got, CLEAR) for a, b in self.pairs)

    # ------------------------------------------------------------------ one change, for real
    def prove(self, lv: Lever) -> dict | str:
        """The change made and the machine built, checked and run again: what came out, or why it is no choice."""
        if lv.link is None:
            ch = apply_change(self.spec, [lv.edit(lv.mm)], check_for_change)
            if not ch.ok:
                return ch.errors[0]
            built = ch.result
        else:
            res = resolve(self.edited(lv, lv.mm))
            if not res.ok:
                return res.errors[0]
            reasons, built = check_for_change(res)
            if reasons:
                return reasons[0]
        bad = [c for c in built.checks if c["status"] == "fail"]      # also one that does not stop a change
        if bad:
            return f"{bad[0]['title']}: {bad[0]['detail']}"
        worse = [c for c in built.checks if WORSE[c["status"]] > WORSE.get(self.before.get(c["id"], "pass"), 0)]
        if worse:
            return f"{worse[0]['title']}: {worse[0]['detail']}"
        if self.hold is None:
            self.hold = _held(self.built)
        now = _held(built)
        for (s, h), mm in self.hold.items():
            if now.get((s, h), 0.0) < mm - HOLD_TOL:
                return (f"{self.parts[h].label} would sit on {_g(now.get((s, h), 0.0))} mm of the shaft of {self.parts[s].label} "
                        f"instead of {_g(mm)} mm")
        if self.request and asked.has_numbers(self.request):
            if self.said is None:
                self.said = asked.compare(self.request, self.built)
            for was, row in zip(self.said, asked.compare(self.request, built)):
                if was["status"] == asked.MATCH and row["status"] != asked.MATCH:
                    return f"your request says \"{row['quote']}\", and that would no longer be so"
        plan = motion.plan(built)
        m = plan["motion"]
        turns = [sorted({g["part"], *(self.host[n] for n in g["components"] if n in self.host)}) for g in self.m["groups"]]
        if m is None or m["kind"] != self.m["kind"] or turns != [sorted({g["part"], *(self.host.get(n, n) for n in g["components"])}) for g in m["groups"]]:
            return "other parts would move than before"
        run = motion.check(built, m, min(motion.BUDGET_S, max(1.0, self.end - time.monotonic())))
        if run["status"] == "collision":
            for c in run["clashes"]:
                self.add(c["a"], c["b"])
        if run["status"] != "clear":
            return run["headline"].rstrip(".")
        return {"built": built, "plan": plan, "run": run}

    # ------------------------------------------------------------------ in words
    def label(self, pid: str) -> str:
        return self.parts[pid].label

    def words(self, lv: Lever) -> tuple[str, str]:
        """(the change as an order, the number it changes)."""
        mm = _g(abs(lv.mm))
        if lv.kind == "size":
            q = TEMPLATES[self.built.resolved.spec.part(lv.part).template].param(lv.param)
            less, more = SMALLER[SIZES.search(lv.param)[2]]
            if lv.param == "height" and lv.now < min((self.values[lv.part].get(k) or math.inf) for k in ("length", "width")):
                less, more = "thinner", "thicker"
            return (f"Make {self.label(lv.part)} {mm} mm {more if lv.mm > 0 else less}",
                    f"{q.label}: {_g(lv.now)} → {_g(lv.now + lv.mm)} mm")
        m = self.built.resolved.spec.mates[lv.mate]
        other = (m.a if m.b.split(".")[0] == lv.part else m.b).split(".")[0]
        at, _ = self.placed(lv, lv.mm)
        d = at[lv.part][:3, 3] - self.home[lv.part][:3, 3]
        along = "along its shaft" if lv.param == "offset" else f"across {self.label(other)}"
        way = self.way(lv, d).replace(f"the middle of {self.label(other)}", "its middle")
        name = {"offset": f"Distance along the shaft of {self.label(other)}" if self.has_shaft(other) else "Distance along its shaft",
                "dx": f"Position across {self.label(other)}", "dy": f"Position across {self.label(other)}"}[lv.param]
        if abs(d[2]) > 0.999 * np.linalg.norm(d):
            return f"{'Raise' if d[2] > 0 else 'Lower'} {self.label(lv.part)} by {mm} mm", f"{name}: {_g(lv.now)} → {_g(lv.now + lv.mm)} mm"
        return f"Move {self.label(lv.part)} {mm} mm {along}{way}", f"{name}: {_g(lv.now)} → {_g(lv.now + lv.mm)} mm"

    def words_of(self, lv: Lever, mm: float) -> str:
        lv = copy.copy(lv)
        lv.mm = mm
        return self.words(lv)[0]

    def has_shaft(self, pid: str) -> bool:
        return any(i.kind == "shaft" for i in self.parts[pid].interfaces.values())

    def way(self, lv: Lever, d: np.ndarray) -> str:
        """Which of the two is further from it afterwards, when that can be said."""
        a, b = self.pairs[0]
        for x in (b, a):
            pid = self.sw.part[x]
            if pid == lv.part or pid in self.along(lv):
                continue
            gap = self.centre(self.sw.part[a if x == b else b]) - self.centre(pid)
            if abs(gap @ d) > 1e-6:
                return f", {'away from' if gap @ d > 0 else 'toward'} the middle of {self.label(pid)}"
        return ""

    def centre(self, pid: str) -> np.ndarray:
        bb = self.parts[pid].world[0].shape.BoundingBox()
        return np.array([bb.center.x, bb.center.y, bb.center.z])

    def along(self, lv: Lever) -> list[str]:
        """The parts that go with it, the screws left out."""
        got = self.placed(lv, lv.mm)
        return [] if got is None or lv.kind != "mate" else [p for p, T in got[0].items() if p != lv.part and not np.allclose(T, self.home[p], atol=1e-6)]

    def choice(self, lv: Lever, got: dict) -> dict:
        what, number = self.words(lv)
        built, run = got["built"], got["run"]
        n = len(built.checks)
        passed = sum(c["status"] == "pass" for c in built.checks)
        checks = (f"all {n} checks pass" if passed == n and n > 1 else
                  f"{passed} of {n} checks pass, none fails" if passed < n else "its check passes")
        turns = (f"closes from {self.m['open']:.0f}° without touching anything" if self.m["kind"] == "swing" else "turns all the way round")
        goes = [self.label(p) for p in self.along(lv)]
        return {"edit": lv.edit(lv.mm), "text": what, "result": f"{turns}, {checks}", "number": number, "mm": abs(lv.mm),
                "also": f"{motion._list(goes)} {'goes' if len(goes) == 1 else 'go'} with it." if goes else None,
                "positions": run["tested"], "checks": {"total": n, "pass": passed}}

    def advised(self, lv: Lever) -> str:
        """The same change in the words repair.py uses for the fields of a spec."""
        if lv.kind == "size":
            return f"set {lv.part}.{lv.param} to {_g(lv.now + lv.mm)} (now {_g(lv.now)}){', in its link' if lv.link is not None else ''}"
        m = self.built.resolved.spec.mates[lv.mate]
        now = lv.written if isinstance(lv.written, str) else _g(lv.now)
        return f"add {lv.mm:+g} to `{lv.param}` of the mate {m.a} → {m.b} (now {now})"

    # ------------------------------------------------------------------ the search
    def run(self, most: int = CHOICES) -> dict:
        free, fixed = [], []
        order = itertools.count()
        queue: list = []

        def put(lv: Lever) -> None:
            for mm in self.estimate(lv):
                heapq.heappush(queue, (abs(mm), lv.kind != "mate", next(order), copy.copy(lv), mm, len(self.pairs)))

        for lv in self.levers():
            (fixed if lv.fixed else free).append(lv)
        self.looked = len(free)
        for lv in free:
            put(lv)
        self.guesses = [(x[3], x[4]) for x in sorted(queue, key=lambda x: x[:3])]
        found: list[tuple[Lever, dict]] = []
        cost = 0.0
        while queue and len(found) < most and time.monotonic() + cost < self.end:
            *_, lv, mm, known = heapq.heappop(queue)
            lv.mm = mm
            t0 = time.monotonic()
            got = self.prove(lv)
            cost = max(cost, time.monotonic() - t0)
            if isinstance(got, dict):
                found.append((lv, got))
                continue
            self.tried.append({"text": self.words(lv)[0], "why": _short(got)})
            if len(self.pairs) > known:       # it met something else on its new way: look again with that in mind
                again = [x for x in self.estimate(lv) if x * mm > 0 and abs(x) > abs(mm)]
                for x in again:
                    heapq.heappush(queue, (abs(x), lv.kind != "mate", next(order), copy.copy(lv), x, len(self.pairs)))
        stated = self.stated_lever = None
        if not found:
            queue = []
            for lv in fixed:
                if self.late():
                    break
                put(lv)
            while queue and stated is None and time.monotonic() + cost < self.end:
                *_, lv, mm, _ = heapq.heappop(queue)
                lv.mm = mm
                request, self.request = self.request, ""     # it changes what the request says: that is what is reported
                got = self.prove(lv)
                self.request = request
                if isinstance(got, dict):
                    self.stated_lever = lv
                    c = self.choice(lv, got)
                    stated = {k: c[k] for k in ("text", "result", "number")} | {"why": f"{lv.fixed} {_g(lv.now)} mm"}
                else:
                    self.tried.append({"text": self.words(lv)[0], "why": _short(got)})
        found.sort(key=lambda x: abs(x[0].mm))
        self.found = found
        finished = not self.late() and not queue or len(found) >= most
        return {"choices": [self.choice(*x) for x in found], "stated": stated, "tried": self.tried[:8], "looked": self.looked + (0 if found else len(fixed)),
                "rebuilt": len(self.tried) + len(found) + bool(stated), "finished": bool(finished),
                "seconds": round(time.monotonic() - self.t0, 1)}


def search(built: Assembled, m: dict, got: dict, request: str | None = None, budget: float = BUDGET_S) -> dict:
    """`m`: motion.plan's motion; `got`: motion.check's answer, a collision."""
    s = _Search(built, m, got, request, budget)
    out = s.run()
    n = len(out["choices"])
    if n:
        head = "This one change clears it." if n == 1 else f"Any one of these {n} changes clears it."
    elif out["stated"]:
        head = "Only a size that is fixed would clear it."
    elif not out["finished"]:
        head = "No change was proven to clear it in the time FORGE gives this."
    else:
        head = "FORGE found no single change that clears it."
    out["headline"] = head
    bad = [c["title"] for c in built.checks if c["status"] == "fail"]
    out["failing"] = bad       # as built, before any change: a change has to clear these too
    out["_proven"] = [{"spec": g["built"].resolved.canonical(), "answer": motion.answer(g["plan"], g["run"])} for _, g in s.found]
    return out


def fix_view(raw: Any, request: str | None = None, answer: dict | None = None, budget: float = BUDGET_S) -> dict:
    """The worker's job for POST /api/systems/motion/fix. `answer`: what motion_view said of the same spec, when it is known."""
    from .view import _assemble

    t0 = time.monotonic()
    built = _assemble(raw)
    plan = motion.plan(built)
    got = (answer or {}).get("check") or (motion.check(built, plan["motion"]) if plan["motion"] else None)
    if got is None or got["status"] != "collision":
        return {"choices": [], "stated": None, "tried": [], "looked": 0, "rebuilt": 0, "finished": True, "seconds": 0.0, "failing": [],
                "headline": "Nothing ran into anything, so there is nothing to fix.", "_proven": []}
    return search(built, plan["motion"], got, request, budget - (time.monotonic() - t0))


# ------------------------------------------------------------------------------------------------ for a model that proposes
LIMIT_S = 40.0


def advice(spec: Any, request: str | None = None, limit: float = LIMIT_S) -> tuple[list[str], list[str]]:
    """What a collision in motion means for the model that proposed the machine: (what is wrong, what would fix it), in
    repair.py's words, both [] when nothing runs into anything or the machine has no motion FORGE can derive.

    `spec`: a spec that builds, or the Assembled build of it. `request`: the visitor's words; without them a size they
    stated is not known to be one, and may be among what is advised. `limit`: seconds from the moment the machine is built (a
    build can't be cut short here; the worker pool's own limit holds for it). Stepping it through its motion comes first; what
    is left goes to trying changes. A change that was rebuilt, checked and run again says so;
    when the time is up before that, the nearest estimate is given and said to be one."""
    from .view import _assemble

    built = spec if isinstance(spec, Assembled) else _assemble(spec)
    end = time.monotonic() + limit
    m = motion.plan(built)["motion"]
    if m is None:
        return [], []
    got = motion.check(built, m, max(1.0, min(motion.BUDGET_S, end - time.monotonic())))
    if got["status"] != "collision":
        return [], []
    joint = {r["screw_id"]: r["title"] for r in built.joints if r.get("screw_id")}

    def name(comp: str) -> str:
        pid = s.sw.part[comp]
        return f"{pid} (the screw of the joint '{joint[pid]}')" if pid in joint else pid

    s = _Search(built, m, got, request, max(0.0, end - time.monotonic()))
    problems, pairs = [], []
    for c in got["clashes"]:
        pair = frozenset((s.sw.part[c["a"]], s.sw.part[c["b"]]))
        if pair in pairs:
            continue
        pairs.append(pair)
        where = (f"open by {c['seen_deg']:.1f}°" if m["kind"] == "swing" else f"after turning {c['angle_deg']:.1f}°")
        problems.append(f"In motion, {name(c['a'])} runs into {name(c['b'])} {where}: they share {motion._mm3(c['volume_mm3'])} mm³ there.")
    c = got["clashes"][0]
    head = f"To keep {s.sw.part[c['a']]} clear of {s.sw.part[c['b']]} in motion: "
    out = s.run(most=2)
    if s.found:
        return problems, [head + "; or ".join(s.advised(lv) for lv, _ in s.found) + ". FORGE tried "
                          + ("this: it turns" if len(s.found) == 1 else "each: it turns") + " freely and no check fails."]
    if s.stated_lever is not None:
        return problems, [head + f"only a size that is fixed would do it ({s.advised(s.stated_lever)}). Keep that size and arrange the parts another way."]
    untried = [g for g in s.guesses if s.words_of(*g) not in {t["text"] for t in s.tried}]
    if not out["finished"] and untried:
        lv, lv.mm = untried[0]
        return problems, [head + s.advised(lv) + ". That is an estimate: FORGE had no time to try it."]
    if not out["finished"]:
        return problems, [head + "put them further apart along the shaft, or arrange them another way. (FORGE had no time to try a change.)"]
    return problems, [head + "FORGE found no single number that does it. Put them further apart along the shaft, or arrange them another way."]


def advice_view(raw: Any, request: str | None = None, limit: float = LIMIT_S) -> dict:
    """The same as a worker's job."""
    problems, lines = advice(raw, request, limit)
    return {"problems": problems, "advice": lines}
