"""Builds a generated pair with FORGE and keeps it only if the machine is what the request says.

A pair is accepted when
  - its shorthand reads, the machine builds and no check fails (a check that only warns or can't tell is kept with the pair);
  - every number in the request is covered by a claim, the words of the claim say that number, and the number is measured on
    the built solids (sizes, distances, teeth, holes, screws) or is the duty the machine was checked for;
  - what the request says without a number is true of the solids too: which side the motor is on, what stands on what, what is
    on which shaft, and that the machine has no part the request doesn't speak of;
  - FORGE's own reader of requests (systems/asked.py), which knows nothing of the claims, finds no number that differs.
A number that can't be measured rejects the pair. Every rejection is written down with its reasons.

    python -m forge.ownmodel.verify run --seeds 0:20000 --workers 12 --out data        # goes on where it stopped
    python -m forge.ownmodel.verify run --kind daily --seeds 0:4000 --workers 12 --out daily  # everyday requests (daily.py), judged the same way
    python -m forge.ownmodel.verify run --kind gap --seeds 0:4000 --workers 12 --out gap      # what the model still gets wrong (gaps.py)
    python -m forge.ownmodel.verify run --kind near --seeds 7000000:7003000 --workers 12 --out near   # near-misses and their mirrors (near.py)
    python -m forge.ownmodel.verify report data                                        # accept rate, times, reasons, lengths
    python -m forge.ownmodel.verify rows data --to training                            # training rows, through systems/own.py

About a third of the accepted pairs also get a plausible wrong first answer (mistakes.py) with FORGE's own problems and advice for
it, when FORGE does find something wrong with it.

A run writes data/pairs-0-20000.jsonl (accepted) and data/rejected-0-20000.jsonl. Several machines can each take their own
range of seeds. Ordinary code, no model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing as mp
import multiprocessing.connection
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

LONGEST = 500                # characters of a request the page takes (own.MAX_REQUEST)
TOL = 0.02                   # mm: the solids are exact, this only covers rounding in sums
REACH = 15.0                 # mm a gripper's fingers must stick out of its plates: it holds things 10 mm from the tips
UNITS = {"mm": 1.0, "millimetre": 1.0, "millimeter": 1.0, "cm": 10.0, "in": 25.4, "inch": 25.4, '"': 25.4}
UNIT = re.compile(r'\s*(millimet(?:re|er)s?|mm|cm|inch(?:es)?|in\b|")', re.I)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
COUNTS = {w: i for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])} | {
    "a pair of": 2, "a single": 1}
SPOKEN = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|pair|couple|dozen|single|half|double|triple)\b", re.I)


class Wrong(Exception):
    """The machine isn't what the request says, or it can't be told."""


# ------------------------------------------------------------------------------------------ the words against the claims
def said_values(request: str, claims: list[dict[str, Any]]) -> list[str]:
    """Reads each claim's words again and compares them with its value; finds numbers no claim covers. Returns what is wrong."""
    bad = []
    spans = [tuple(c["at"]) for c in claims]
    for m in [*NUMBER.finditer(request), *SPOKEN.finditer(request)]:
        if not any(a <= m.start() and m.end() <= b for a, b in spans) and not re.match(r"\b3D[- ]?print", request[m.start():], re.I):
            bad.append(f"number not covered: {m[0]}")
    for c in claims:
        a, b = c["at"]
        if request[a:b] != c["text"]:
            bad.append("claim out of place")
            continue
        text, want = c["text"].lower(), c["value"]
        if c["kind"] in ("count", "screw_count", "corner_holes", "hole_count", "count_each", "in_rows", "hole_rows", "two", "rows", "cols"):
            text = text.removesuffix(" rows")                      # factory.py claims "2 rows", gaps.py only the number
            got = COUNTS.get(text, int(text) if text.isdigit() else None)
        elif c["kind"] in ("hardware", "material", "frame"):
            continue
        elif c["kind"] in ("screw", "all_screws"):
            got, want = text, want.lower()
        else:
            number = NUMBER.search(text)
            if not number:
                bad.append(f"no number in claim: {text}")
                continue
            got = float(number[0])
            if c["kind"] in ("size", "pitch", "gap", "axis_height", "overall", "corner_hole", "hole", "pcd", "hole_pitch", "off_centre", "gap_each", "between", "inset", "hole_inset", "hole_in", "step_x", "step_y", "hole_end", "hole_side") or c.get("key") == "object_width":
                unit = UNIT.match(request, a + number.end())
                if not unit:                                        # "100 x 80 x 6 mm": the unit at the end of the row
                    row = re.match(r'(?:\s*(?:x|×|by|\*)\s*\d+(?:\.\d+)?)+', request[b:], re.I)
                    unit = UNIT.match(request, b + row.end()) if row else None
                word = unit[1].lower() if unit else "mm"
                got *= next(v for k, v in UNITS.items() if word == k or word.rstrip("s") == k or word == "inches" and k == "inch")
            elif c.get("key") == "payload_kg" and re.search(r"\d\s*(g|grams?)$", text):
                got /= 1000
            elif c.get("key") == "load_torque_ncm" and re.search(r"n[·]?m$", text):
                got *= 100
        if got is None or (abs(got - want) > 1e-6 if isinstance(got, (int, float)) else got != want):
            bad.append(f"words and value disagree: {c['text']} is not {want}")
    return bad


# ------------------------------------------------------------------------------------------ measuring the solids
class Solids:
    """Measurements of a built machine, taken from its solids."""

    def __init__(self, built):
        import cadquery as cq
        import numpy as np

        from .. import engine
        from ..systems.frames import inverse, location

        self.np, self.cq, self.b = np, cq, built
        self._bbox, self._inverse, self._location = engine.exact_bbox, inverse, location
        self.spec = built.resolved.spec
        self._own: dict[str, Any] = {}

    def part(self, pid: str):
        if pid not in self.b.parts:
            raise Wrong(f"there is no part {pid}")
        return self.b.parts[pid]

    def solid(self, pid: str):
        p = self.part(pid)
        w = [c.shape for c in p.world if not c.reference] or [c.shape for c in p.world]
        return w[0] if len(w) == 1 else self.cq.Compound.makeCompound(w)

    def box(self, pid: str, frame: str | None = None):
        """(low corner, high corner) of a part in its own axes, or in another part's."""
        key = f"{pid} in {frame or pid}"
        if key not in self._own:
            T = self.part(frame or pid).transform
            b = self._bbox(self.solid(pid).moved(self._location(self._inverse(T))))
            self._own[key] = self.np.array([b.xmin, b.ymin, b.zmin]), self.np.array([b.xmax, b.ymax, b.zmax])
        return self._own[key]

    def own(self, pid: str):
        """The part's main solid in its own axes."""
        p = self.part(pid)
        return self.solid(pid).moved(self._location(self._inverse(p.transform)))

    def probe(self, pid: str, at: tuple[float, float, float], along: int) -> float:
        """How much material a line through `at`, along one of the part's own axes, goes through."""
        lo, hi = self.box(pid)
        a, b = list(at), list(at)
        a[along], b[along] = float(lo[along]) - 1, float(hi[along]) + 1
        line = self.cq.Edge.makeLine(self.cq.Vector(*a), self.cq.Vector(*b))
        return sum(e.Length() for e in line.intersect(self.own(pid)).Edges())

    def axis(self, pid: str):
        """(a point, the direction) of the line a part turns about: a motor's shaft, a round part's middle."""
        p = self.part(pid)
        T, np = p.transform, self.np
        if line := p.interfaces.get("shaft") or p.interfaces.get("bore"):
            m = T @ line.matrix()
            return m[:3, 3], m[:3, 2]
        lo, hi = self.box(pid)
        mid = (lo + hi) / 2
        return (T @ np.array([*mid, 1.0]))[:3], T[:3, 2]

    def middle(self, pid: str):
        lo, hi = self.box(pid)
        return (self.part(pid).transform @ self.np.array([*(lo + hi) / 2, 1.0]))[:3]

    def off_axis(self, point, line) -> float:
        q, d = line
        v = point - q
        return float(self.np.linalg.norm(v - self.np.dot(v, d) * d))

    def extent(self, pid: str, line) -> tuple[float, float]:
        """Where a part begins and ends along a line."""
        q, d = line
        x = self.np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else self.np.array([0, 1.0, 0])
        x = x - self.np.dot(x, d) * d
        x /= self.np.linalg.norm(x)
        T = self.np.eye(4)
        T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = x, self.np.cross(d, x), d, q
        b = self._bbox(self.solid(pid).moved(self._location(self._inverse(T))))
        return b.zmin, b.zmax

    def apart(self, a: str, b: str) -> float:
        return float(self.solid(a).distance(self.solid(b)))

    def apart_from(self, shape, pid: str) -> float:
        return float(shape.distance(self.solid(pid)))

    def template(self, pid: str) -> str:
        p = self.spec.part(pid)
        return p.template or p.hardware

    def teeth(self, pid: str) -> int:
        """Teeth of a gear, counted: the pieces of its pitch circle that lie in the solid."""
        v = self.b.resolved.values[pid]
        r, z = v["module"] * v["teeth"] / 2, v["face_width"] / 2
        own = self.own(pid)
        # start the circle in a gap, so that no tooth is cut in two by its ends
        n = 0
        step = 180.0 / v["teeth"]
        circle = self.cq.Edge.makeCircle(r, self.cq.Vector(0, 0, z), self.cq.Vector(0, 0, 1), step, 360 + step)
        for e in circle.intersect(own).Edges():
            n += e.Length() > 1e-6
        return n

    def bolts(self) -> list[dict[str, Any]]:
        return [r | {"through": [x["part"] for x in r["stack"]]} for r in self.b.joints if r["kind"] == "bolt"]


SIDES = {"mounting_plate": {"length": 0, "width": 1, "thickness": 2}, "box": {"length": 0, "wall": 0, "width": 1, "thickness": 2, "height": 2},
         "cylinder": {"diameter": 0, "thickness": 2, "height": 2, "length": 2, "face": 2}, "wheel": {"diameter": 0, "width": 2},
         "tube": {"diameter": 0, "height": 2}, "enclosure": {"length": 0, "width": 1},
         "bracket": {"base_length": 0, "width": 1, "upright_height": 2}}


def size(s: Solids, pid: str, dim: str) -> float:
    """A size of a part, measured on its solid."""
    t = s.template(pid)
    lo, hi = s.box(pid)
    if t == "custom":
        t = s.b.resolved.values[pid]["base_shape"]
    if dim in ("body_length", "shaft_length") and t in ("nema17", "stepperonline_17hs19_2004s1"):
        return float(-lo[2] if dim == "body_length" else hi[2])      # the face is at 0, the shaft in front of it
    if t == "bracket" and dim == "thickness":
        return s.probe(pid, (0.0, 0.7, float(hi[2]) - 3.0), 0)         # near the upright's top corner, where no hole can be
    if t == "spur_gear" and dim == "face_width":
        v = s.b.resolved.values[pid]
        return s.probe(pid, (v["module"] * (v["teeth"] - 2.5) / 2 - 0.7, 0.0, 0.0), 2)
    if t not in SIDES or dim not in SIDES[t]:
        raise Wrong(f"no way to measure the {dim} of a {t}")
    k = SIDES[t][dim]
    if t in ("cylinder", "wheel", "tube") and k == 0 and abs((hi - lo)[0] - (hi - lo)[1]) > TOL:
        raise Wrong(f"{pid} is not round")
    return float((hi - lo)[k])


def measure(s: Solids, c: dict[str, Any]) -> list[float] | list[str]:
    """What the machine has where the claim points: every value must be the claimed one."""
    kind, ids = c["kind"], c.get("parts", [])
    if kind == "size":
        return [size(s, p, d) for p in ids for d in ([c["dim"]] + ([c["also"]] if "also" in c else []))]
    if kind == "overall":                                          # the whole machine as it stands, from its lowest part to its highest
        ends = [s.box(p.id, s.spec.ground or s.spec.parts[0].id) for p in s.spec.parts]
        k = {"length": 0, "width": 1, "height": 2}[c["dim"]]
        return [float(max(hi[k] for _, hi in ends) - min(lo[k] for lo, _ in ends))]
    if kind == "count":
        if len({s.template(p) for p in ids}) != 1:
            raise Wrong("parts counted together are not alike")
        return [float(len(ids))]
    if kind == "two":                                              # "between each two plates": only a way of saying it
        return [2.0]
    if kind == "count_each":                                       # "four spacers in each gap"
        if len({s.template(p) for g in c["groups"] for p in g}) != 1:
            raise Wrong("parts counted together are not alike")
        return [float(len([p for p in g if s.part(p)])) for g in c["groups"]]
    if kind == "in_rows":
        return [float(_rows(s, ids, c["over"]))]
    if kind == "inset":                                            # centres: each from its long edge, the outermost from the short ones too
        lo, hi = s.box(c["over"])
        T = s._inverse(s.part(c["over"]).transform)
        at = [(T @ s.np.array([*s.middle(p), 1.0]))[:2] for p in ids]
        out = [float(min(q[1] - lo[1], hi[1] - q[1])) for q in at]
        return out + [float(min(q[0] for q in at) - lo[0]), float(hi[0] - max(q[0] for q in at))]
    if kind == "hole_in":                                          # a hole from the nearer end of a bar
        out = []
        for p in ids:
            lo, hi = s.box(p)
            out += [float(min(x - lo[0], hi[0] - x)) for x, _ in holes(s, p, None, c["dia"])]
        return out
    if kind == "hardware":
        return [s.spec.part(p).hardware or "made" for p in ids]
    if kind == "frame":                                            # a NEMA 17 of any make: its face is 42.3 mm square
        return ["NEMA 17" if "17" in (s.spec.part(p).hardware or "") and all(abs(float((s.box(p)[1] - s.box(p)[0])[k]) - 42.3) < TOL for k in (0, 1)) else "another"
                for p in ids]
    if kind == "all_screws":
        return sorted({r["size"] for r in s.b.joints if r["kind"] in ("bolt", "set_screw")})
    if kind == "off_centre":
        T = s._inverse(s.part(c["over"]).transform)
        line = s.axis(ids[0])[0] if s.template(ids[0]) in ("nema17", "stepperonline_17hs19_2004s1") else s.middle(ids[0])
        at, (lo, hi) = (T @ s.np.array([*line, 1.0]))[:3], s.box(c["over"])
        if abs(at[1] - (lo[1] + hi[1]) / 2) > TOL:
            raise Wrong(f"{ids[0]} is off centre the other way too")
        return [abs(float(at[0] - (lo[0] + hi[0]) / 2))]
    if kind in ("hole_count", "pcd", "hole_pitch", "rows"):
        out = []
        for p in ids:
            at = [s.np.array(q) for q in holes(s, p, None, c["dia"])]
            if kind == "hole_count":
                out.append(float(len(at)))
            elif kind == "rows":
                out.append(float(len({round(float(q[1]), 2) for q in at})))
            elif kind == "pcd":                                    # all equally far from the part's middle, and evenly spread
                lo, hi = s.box(p)
                out += [2 * float(s.np.linalg.norm(q - ((lo + hi) / 2)[:2])) for q in at]
                turns = sorted(math.atan2(*(q - ((lo + hi) / 2)[:2])) for q in at)
                if max(abs((b - a) % (2 * math.pi) - 2 * math.pi / len(at)) for a, b in zip(turns, turns[1:] + turns[:1])) > 1e-3:
                    raise Wrong("the holes are not evenly spread")
            else:                                                   # to the nearest hole
                out += [min(float(s.np.linalg.norm(a - b)) for j, b in enumerate(at) if j != i) for i, a in enumerate(at)]
        return out
    if kind in ("cols", "step_x", "step_y", "hole_end", "hole_side"):
        out = []
        for p in ids:
            at, (lo, hi) = holes(s, p, None, c["dia"]), s.box(p)
            k = 1 if kind in ("step_y", "hole_side") else 0
            lines = sorted({round(float(q[k]), 2) for q in at})
            if kind == "cols":
                out.append(float(len(lines)))
            elif kind in ("step_x", "step_y"):                     # from one column, or row, to the next
                out += [b - a for a, b in zip(lines, lines[1:])]
            elif len(at) == 1:                                     # one hole: from the nearer edge
                out.append(min(lines[0] - float(lo[k]), float(hi[k]) - lines[0]))
            else:                                                  # the outermost ones, from both
                out += [lines[0] - float(lo[k]), float(hi[k]) - lines[-1]]
        return out
    if kind == "hole":
        return [d for p in ids for d in holes(s, p, c["n"], c["value"]).values()]
    if kind == "material":
        return [s.part(p).material or "none" for p in ids]
    if kind == "pitch":
        m = [s.middle(p) if s.template(p).startswith("bearing") else s.axis(p)[0] for p in ids]
        if c.get("axes"):                                          # two parallel shafts: across, wherever their parts lie along them
            return [s.off_axis(b, s.axis(p)) for p, b in zip(ids, m[1:])]
        if c.get("near"):                                          # in a square: the two nearest of every one
            return [d for i, a in enumerate(m) for d in sorted(float(s.np.linalg.norm(a - b)) for j, b in enumerate(m) if j != i)[:2]]
        return [float(s.np.linalg.norm(b - a)) for a, b in zip(m, m[1:])]
    if kind == "gap":
        return [s.apart(*ids)]
    if kind == "gap_each":
        return [s.apart(a, b) for a, b in c["pairs"]]
    if kind == "between":                                          # what is free between neighbours
        return [s.apart(a, b) for a, b in zip(ids, ids[1:])]
    if kind == "axis_height":
        T = s._inverse(s.part(c["over"]).transform)
        return [float((T @ s.np.array([*s.axis(ids[0])[0], 1.0]))[2] - s.box(c["over"])[1][2])]
    if kind in ("screw", "screw_count"):
        out: list[Any] = []
        for p in ids:
            mine = [r for r in s.bolts() if r["into"] in c["into"] and (p == r["into"] or p in r["through"])
                    and (not c.get("by") or set(c["by"]) & set(r["through"]))]
            if not mine:
                raise Wrong(f"no screw holds {p}")
            out += [r["size"] for r in mine] if kind == "screw" else [float(len(mine))]
        return out
    if kind in ("corner_hole", "corner_holes", "hole_inset", "hole_rows"):
        at = _edge_holes(s, ids[0], c["all"])
        if kind == "corner_holes":
            return [float(len(at))]
        if kind == "hole_rows":
            return [float(len({y for _, y in at}))]
        if kind == "corner_hole":
            return list(at.values())
        lo, hi = s.box(ids[0])
        return [float(v) for x, y in at for v in (min(y - lo[1], hi[1] - y),)] + [float(min(x for x, _ in at) - lo[0]), float(hi[0] - max(x for x, _ in at))]
    if kind == "teeth":
        return [float(s.teeth(p)) for p in ids]
    if kind == "module":                                          # the tip circle is m (z + 2)
        return [_tip(s, p) / (s.teeth(p) + 2) for p in ids]
    if kind == "ratio":
        z = [s.teeth(p) for p in ids]
        return [max(z) / min(z)]
    if kind == "duty":
        duty = s.spec.duty
        if duty is None or not hasattr(duty, c["key"]):
            raise Wrong(f"no duty has {c['key']}")
        return [float(getattr(duty, c["key"]))]
    raise Wrong(f"no way to measure a {kind}")


def _edge_holes(s: Solids, pid: str, n: int) -> dict[tuple[float, float], float]:
    """The holes along the edges of a plate and their diameters: one in each corner, or two rows along the long edges, each spread
    evenly from corner to corner. All of them within 20 mm of the edge, and there must be n."""
    own, (lo, hi) = s.own(pid), s.box(pid)
    found = {}
    for face in own.Faces():
        if face.geomType() == "CYLINDER":
            g = face._geomAdaptor().Cylinder()
            q, d = g.Axis().Location(), g.Axis().Direction()
            # a hole, not a rounded corner: its axis is in the empty middle of a full circle
            if (abs(abs(q.Y()) - hi[1]) < 20 and abs(d.Z()) > 0.999 and face.BoundingBox().xlen > 1.9 * g.Radius()
                    and not own.isInside(s.cq.Vector(q.X(), q.Y(), float(lo[2] + hi[2]) / 2), 1e-6)):
                found[round(q.X(), 3), round(q.Y(), 3)] = 2 * g.Radius()
    if len(found) != n:
        raise Wrong(f"{len(found)} holes along the edges")
    rows_ = defaultdict(list)
    for x, y in found:
        rows_[y].append(x)
    for xs in rows_.values():
        xs.sort()
        steps = [b - a for a, b in zip(xs, xs[1:])]
        if len(xs) != n / 2 or abs(abs(xs[0]) - hi[0]) > 20 or abs(xs[0] + xs[-1]) > TOL or max(steps) - min(steps) > TOL:
            raise Wrong("the holes are not spread from corner to corner")
    return found


def _rows(s: Solids, ids: list[str], plate: str) -> int:
    """In how many rows along a plate some alike parts stand."""
    T = s._inverse(s.part(plate).transform)
    at = [(T @ s.np.array([*(s.axis(p)[0] if s.template(p) in ("nema17", "stepperonline_17hs19_2004s1") else s.middle(p)), 1.0]))[:3] for p in ids]
    return len({round(float(q[1]), 2) for q in at})


def holes(s: Solids, pid: str, n: int | None, want: float) -> dict[tuple[float, float], float]:
    """Where the plain holes along a part's z are that are as wide as asked, and their diameters; there must be n of them, right through."""
    own, (lo, hi) = s.own(pid), s.box(pid)
    found = {}
    for face in own.Faces():
        if face.geomType() == "CYLINDER":
            g = face._geomAdaptor().Cylinder()
            q, d = g.Axis().Location(), g.Axis().Direction()
            b = face.BoundingBox()
            if abs(d.Z()) > 0.999 and abs(2 * g.Radius() - want) <= TOL and b.zlen > hi[2] - lo[2] - TOL and b.xlen > 1.9 * g.Radius():
                found[round(q.X(), 3), round(q.Y(), 3)] = 2 * g.Radius()
    if not found or n is not None and len(found) != n:
        raise Wrong(f"{pid} has {len(found)} such holes, not {n}")
    return found


def grips(s: Solids) -> list[str]:
    """What is wrong with a gripper's fingers: both must stick out of each plate on the same side, by at least REACH. FORGE's checks
    work out the force at the tips, not whether the plates are in the way."""
    duty = s.spec.duty
    if getattr(duty, "kind", "") != "gripper":
        return []
    fingers = [duty.finger_a, duty.finger_b]
    out = []
    for plate in ("back", "front"):
        if plate not in s.b.parts:
            continue
        lo, hi = s.box(plate)
        ends = [s.box(f, plate) for f in fingers]
        far = max(min(side) for k in (0, 1) for side in ([float(lo[k] - a[k]) for a, _ in ends], [float(b[k] - hi[k]) for _, b in ends]))
        if far < REACH:
            out.append(f"{fingers[0]} and {fingers[1]} " + (f"stick out of {plate} by only {far:.1f} mm" if far > 0 else f"end inside {plate}"))
    return out


def _tip(s: Solids, pid: str) -> float:
    """Tip diameter: twice the farthest point of the teeth from the axis."""
    own = s.own(pid)
    v = s.b.resolved.values[pid]
    far = max(math.hypot(x.X, x.Y) for x in own.Vertices())
    r = v["module"] * (v["teeth"] + 2) / 2
    ring = s.cq.Edge.makeCircle(r + 0.01, s.cq.Vector(0, 0, v["face_width"] / 2), s.cq.Vector(0, 0, 1))
    if ring.intersect(own).Edges():
        raise Wrong(f"{pid} is larger than its tip circle")
    return 2 * max(far, 0.0)


# ------------------------------------------------------------------------------------------ what the words say without a number
def fact(s: Solids, x: dict[str, Any]) -> None:
    """Raises Wrong unless the machine is as the words say."""
    np, what = s.np, x["fact"]

    def need(ok: bool, why: str) -> None:
        if not ok:
            raise Wrong(why)

    def up(plate: str):
        return s.part(plate).transform[:3, 2]

    if what == "whole":
        have = {p.id for p in s.spec.parts}
        need(have == set(x["ids"]), f"parts the request doesn't speak of, or the other way round: {sorted(have ^ set(x['ids']))}")
    elif what == "kind":
        need(s.spec.part(x["part"]).hardware == x["is_"], f"{x['part']} is another item")
    elif what == "motor_on_plate":
        m, p, below = x["motor"], x["plate"], x["side"] == "below"
        lo, hi = s.box(m, p)
        plo, phi = s.box(p)
        point, d = s.axis(m)
        need(float(np.dot(d, up(p))) * (1 if below else -1) > 0.999, f"{m}'s shaft points the wrong way")
        body = s.b.resolved.values[m]["body_length"]
        need(abs((plo[2] - body) - lo[2]) < TOL if below else abs((phi[2] + body) - hi[2]) < TOL, f"{m} doesn't sit on that side of {p}")
        need(hi[2] > phi[2] + 1 if below else lo[2] < plo[2] - 1, f"{m}'s shaft doesn't come out of {p}")
        need(all(lo[k] > plo[k] - TOL and hi[k] < phi[k] + TOL for k in (0, 1)), f"{m} stands out beyond {p}")
        need(s.apart(m, p) < TOL, f"{m} doesn't touch {p}")
    elif what == "motor_on_bracket":
        m, b, p = x["motor"], x["bracket"], x["plate"]
        point, d = s.axis(m)
        need(abs(float(np.dot(d, up(p)))) < 1e-6, f"{m}'s shaft isn't level")
        need(float(np.dot(d, s.middle(m) - s.middle(p))) > -TOL or x["plate"] == "base", f"{m}'s shaft points inward")
        need(s.apart(m, b) < TOL and s.apart(b, p) < TOL, f"{m}, {b} and {p} don't touch")
        need(s.box(b, p)[0][2] > s.box(p)[1][2] - TOL, f"{b} isn't on top of {p}")
    elif what == "on_shaft":
        part, line = x["part"], s.axis(x["shaft"])
        a, b = s.extent(part, line), s.extent(x["shaft"], line)
        need(min(a[1], b[1]) - max(a[0], b[0]) > 2, f"the shaft doesn't reach into {part}")
        turns = s.template(part) == "spur_gear"                    # teeth make its box lopsided, so its bore is taken
        off = s.off_axis(s.axis(part)[0] if turns else s.middle(part), line)
        if x["where"] == "centre":
            need(off < TOL, f"{part} is {off:.2f} mm off its shaft")
        else:
            lo, hi = s.box(part)
            at = (s._inverse(s.part(part).transform) @ np.array([*line[0], 1.0]))[:3]
            near = min(abs(at[0] - lo[0]), abs(hi[0] - at[0]))
            need(near <= 0.3 * (hi[0] - lo[0]) and abs(at[1]) < TOL, f"{part} isn't held at one end")
    elif what == "along":
        line = s.axis(x["shaft"])
        a, b = s.extent(x["part"], line), s.extent(x["shaft"], line)
        if x["where"] == "middle":
            need(abs(sum(a) - sum(b)) / 2 < 1, f"{x['part']} isn't in the middle of the shaft")
        elif x["where"] == "start":
            need(abs(a[0] - b[0]) < 1, f"{x['part']} isn't at the other end of the shaft")
        else:
            need(min(abs(a[1] - b[1]), abs(a[0] - b[0]) if x["where"] == "end" else 9) < 1, f"{x['part']} isn't at the end of the shaft")
    elif what == "clear":                                          # carried round by a motor, it never reaches the plate
        line = s.axis(x["turns"])
        far = max(s.off_axis(np.array([c.x, c.y, c.z]), line) for c in (w.Center() for w in s.solid(x["b"]).Vertices()))
        lo, hi = s.box(x["a"])
        half = math.hypot(*(hi - lo)[:2]) / 2
        need(s.off_axis(s.middle(x["a"]), line) - half > far, f"{x['a']} hits {x['b']} when it is turned")
    elif what == "swings":                                         # FORGE's checks turn no arms: everything a whole turn of it passes through
        line = s.axis(x["shaft"])
        a, b = s.extent(x["part"], line)
        far = max(s.off_axis(np.array([c.X, c.Y, c.Z]), line) for c in s.solid(x["part"]).Vertices())
        q = line[0] + a * line[1]
        turn = s.cq.Solid.makeCylinder(far, b - a, s.cq.Vector(*map(float, q)), s.cq.Vector(*map(float, line[1])))
        for p in s.spec.parts:
            if p.id in (x["part"], x["shaft"]) or (p.template and s.off_axis(s.middle(p.id), line) < TOL):      # what is round the same axis turns, or has the shaft in it
                continue
            need(s.apart_from(turn, p.id) > 0, f"{x['part']} hits {p.id} when it is turned")
    elif what == "on_edge":                                        # its faces are upright, its long edge level, its foot on the base
        T, n = s.part(x["plate"]).transform, up(x["base"])
        lo, hi = s.box(x["plate"], x["base"])
        need(abs(float(np.dot(T[:3, 2], n))) < 1e-6 and abs(float(np.dot(T[:3, 0], n))) < 1e-6, f"{x['plate']} isn't on edge")
        need(abs(lo[2] - s.box(x["base"])[1][2]) < TOL, f"{x['plate']} doesn't stand on {x['base']}")
        blo, bhi = s.box(x["base"])
        need(min(abs(lo[0] - blo[0]), abs(hi[0] - bhi[0])) < TOL, f"{x['plate']} isn't at the end of {x['base']}")
    elif what == "screwed":
        rows = [r for r in s.bolts() if {x["part"], x["to"]} <= {r["into"], *r["through"]}]
        need(bool(rows), f"no screw joins {x['part']} and {x['to']}")
    elif what in ("stands_on", "hangs_from", "over"):
        a, b = {"stands_on": ("part", "on"), "hangs_from": ("part", "under"), "over": ("upper", "lower")}[what]
        a, b = x[a], x[b]
        (alo, ahi), (blo, bhi) = s.box(a, b), s.box(b)
        if what == "over":
            need(alo[2] > bhi[2] + 1, f"{a} isn't above {b}")
        else:
            need(abs(alo[2] - bhi[2]) < TOL if what == "stands_on" else abs(ahi[2] - blo[2]) < TOL, f"{a} and {b} don't meet")
        mid = (alo + ahi) / 2
        need(all(blo[k] < mid[k] < bhi[k] for k in (0, 1)), f"{a} isn't over {b}")
    elif what == "bearing_in":
        need(s.off_axis(s.middle(x["bearing"]), s.axis(x["shaft"])) < TOL, f"{x['bearing']} isn't on the shaft")
        (lo, hi), (hlo, hhi) = s.box(x["bearing"], x["host"]), s.box(x["host"])
        mid = (lo + hi) / 2
        need(all(hlo[k] - TOL < mid[k] < hhi[k] + TOL for k in range(3)) and s.apart(x["bearing"], x["host"]) < TOL, f"{x['bearing']} isn't in {x['host']}")
        a, b = (s.extent(x[k], s.axis(x["shaft"])) for k in ("bearing", "shaft"))
        need(a[0] > b[0] - TOL and a[1] < b[1] + TOL, f"the shaft doesn't go through {x['bearing']}")
    elif what in ("level", "upright"):
        along = abs(float(np.dot(s.axis(x["shaft"])[1], up(x["plate"]))))
        need(along < 1e-6 if what == "level" else along > 1 - 1e-6, f"{x['shaft']} doesn't run the way it should")
    elif what == "mesh":
        (p1, d1), (p2, d2) = s.axis(x["a"]), s.axis(x["b"])
        v = s.b.resolved.values
        want = v[x["a"]]["module"] * (s.teeth(x["a"]) + s.teeth(x["b"])) / 2
        need(abs(abs(float(np.dot(d1, d2))) - 1) < 1e-6 and abs(s.off_axis(p2, (p1, d1)) - want) < TOL, "the gears don't mesh")
        a, b = s.extent(x["a"], (p1, d1)), s.extent(x["b"], (p1, d1))
        need(min(a[1], b[1]) - max(a[0], b[0]) > 3, "the gears pass each other")
    elif what == "feet":                                           # the machine stands on these, and nothing hangs lower
        n = up(s.spec.ground or s.spec.parts[0].id)
        low = {p.id: s.extent(p.id, (np.zeros(3), n))[0] for p in s.spec.parts}
        need(max(low[i] for i in x["parts"]) - min(low.values()) < 0.05, f"it doesn't stand on {x['parts'][0]} and the others")
    elif what == "wheels_on_ground":
        low = [s.extent(i, (np.zeros(3), up(s.spec.ground or s.spec.parts[0].id)))[0] for i in x["wheels"]]
        need(max(low) - min(low) < 0.05, "the wheels don't stand on one plane")
    elif what == "same_outline":
        (alo, ahi), (blo, bhi) = s.box(x["a"], x["b"]), s.box(x["b"])
        need(all(abs(alo[k] - blo[k]) < TOL and abs(ahi[k] - bhi[k]) < TOL for k in (0, 1)), f"{x['a']} and {x['b']} differ in outline")
    elif what == "corner_holes":
        _edge_holes(s, x["plate"], x["n"])
    elif what == "in_rows":
        need(_rows(s, x["parts"], x["on"]) == x["rows"], f"{x['parts'][0]} and the others don't stand in {x['rows']} rows")
    elif what == "order":                                          # first one, then the other, along the shaft
        line = s.axis(x["shaft"])
        a, b = s.extent(x["inner"], line), s.extent(x["outer"], line)
        need(a[1] <= b[0] + TOL, f"{x['outer']} isn't beyond {x['inner']}")
    elif what == "between":
        line = s.axis(x["shaft"])
        ends = [s.extent(p, line) for p in x["of"]]
        for p in x["parts"]:
            a = s.extent(p, line)
            need(min(e[1] for e in ends) <= a[0] + TOL and a[1] - TOL <= max(e[0] for e in ends), f"{p} isn't between {x['of']}")
    elif what == "holes_at":                                       # these holes, at these places, and (only) no others in the plate
        have = sorted(holes(s, x["part"], len(x["at"]), x["dia"]))
        need(all(min(math.dist(a, b) for b in have) < TOL for a in x["at"]), f"the holes of {x['part']} are in other places")
        if x["only"]:
            own, others = s.own(x["part"]), set()
            for face in own.Faces():
                if face.geomType() == "CYLINDER":
                    g = face._geomAdaptor().Cylinder()
                    q, d, b = g.Axis().Location(), g.Axis().Direction(), face.BoundingBox()
                    lo, hi = s.box(x["part"])
                    if abs(d.Z()) > 0.999 and b.xlen > 1.9 * g.Radius() and not own.isInside(s.cq.Vector(q.X(), q.Y(), float(lo[2] + hi[2]) / 2), 1e-6):
                        others.add((round(q.X(), 3), round(q.Y(), 3)))
            need(others == set(have), f"{x['part']} has {len(others - set(have))} other holes too")
    elif what == "seat_in":                                        # a bearing's seat: material all round it, and a lip behind it
        q, d = s.axis(x["bearing"])
        T = s._inverse(s.part(x["host"]).transform)
        q, d = (T @ np.array([*q, 1.0]))[:3], T[:3, :3] @ d
        along = int(np.argmax(np.abs(d)))
        need(abs(d[along]) > 1 - 1e-6, f"{x['bearing']} stands askew in {x['host']}")
        r, side = s.b.resolved.values[x["bearing"]]["outer_diameter"] / 2, 1 if along != 1 else 0
        lip, thick = (s.probe(x["host"], tuple(float(v) + (r + e if k == side else 0.0) for k, v in enumerate(q)), along) for e in (-0.6, 0.6))
        need(lip > 0.9, f"nothing is left behind {x['bearing']}: the seat is as deep as {x['host']} is thick")
        need(thick - lip > 1.9, f"the seat in {x['host']} is only {thick - lip:.1f} mm deep")
    elif what == "screws":
        need(len(s.bolts()) == x["n"], f"{len(s.bolts())} screws, not {x['n']}")
    elif what == "clear_above":                                    # a wheel over a plate: above the heads of the screws in it
        need(s.box(x["part"], x["over"])[0][2] - s.box(x["over"])[1][2] > x["least"], f"{x['part']} is too low over {x['over']}")
    elif what == "apart":
        for i, a in enumerate(x["parts"]):
            for b in x["parts"][:i]:
                need(s.apart(a, b) > x["least"], f"{a} and {b} are too close")
    else:
        raise Wrong(f"no way to check “{what}”")


# ------------------------------------------------------------------------------------------ sentences about the whole machine
def _made(spec: dict[str, Any]) -> list[str]:
    return [p.get("material", "") for p in spec["parts"] if not p.get("hardware")]


def _hardware(spec: dict[str, Any], word: str) -> bool:
    return any(word in (p.get("hardware") or "") for p in spec["parts"])


def _gears(spec: dict[str, Any]) -> bool:
    return any(p.get("template") == "spur_gear" for p in spec["parts"])


PRINTED = ("pla", "petg", "abs", "asa", "nylon", "tpu", "pc")          # what systems/view.py calls 3D printed; a test compares them
MOTORS = ("nema17", "17hs19")
# (what the words look like, what they mean, is it so?) Read from the request itself, knowing nothing of what factory.py meant to say
SENTENCES: list[tuple[str, str, Any]] = [
    (r"3d[- ]?print|printable|print every|made parts in", "every made part is printed", lambda s: all(m in PRINTED for m in _made(s))),
    (r"printed parts|that is printed|print everything|made parts in", "one printed material", lambda s: len({m for m in _made(s) if m in PRINTED}) == 1),
    (r"no duty|no (particular )?load\b|nothing to carry", "no duty", lambda s: not s.get("duty")),
    (r"no motor|by hand|no electronics|mechanical parts", "no motor", lambda s: not any(_hardware(s, m) for m in MOTORS)),
    (r"no (belts or )?gears?\b|no gearbox|direct drive|without gears", "no gears", lambda s: not _gears(s)),
    (r"direct drive|drives it directly", "a motor", lambda s: any(_hardware(s, m) for m in MOTORS)),
    (r"keep it simple|nothing fancy|few parts", "few parts", lambda s: len(s["parts"]) <= 9),
    (r"as (small|light|cheap|strong|stiff) as|smallest|lightest|compact\b|waterproof|\bcheap", "can't be told", lambda s: False),
]


def sentences(request: str, spec: dict[str, Any]) -> list[str]:
    """What the request says of the whole machine that isn't so. Needs only the spec, so old files can be read again."""
    if "cannot" in spec:
        return []
    return [f"{what} (“{m[0]}”)" for words, what, so in SENTENCES if (m := re.search(words, request, re.I)) and not so(spec)]


# ------------------------------------------------------------------------------------------ one pair
DECLINED = ("cannot", "daily_cannot", "gap_cannot",          # the families whose answer is that FORGE's parts can't make it
            "gap_near_wheels_no", "gap_near_fingers_no", "gap_near_gears_no", "gap_near_duty_no", "gap_near_motion_no")       # near.py's; a test holds the two lists equal
_BUILT: dict[str, Any] = {}                    # machines of daily.py and gaps.py already built in this process, by their shorthand


def check(pair) -> dict[str, Any]:
    """{"ok", "reasons", "measured", "warnings", "asked"} of a pair. `reasons` start with a short word for what kind they are."""
    from ..systems import asked, shorthand
    from ..systems.build import assemble
    from ..systems.graph import SystemError_

    out: dict[str, Any] = {"ok": False, "reasons": []}
    why = out["reasons"]
    try:
        spec = shorthand.read(pair.shorthand)
    except shorthand.ShorthandError as e:
        why += [f"unreadable: {x}" for x in e.errors]
        return out
    if pair.family in DECLINED or "cannot" in spec:
        if not (pair.family in DECLINED and "cannot" in spec):
            why.append("decline: a request that can be built is declined, or the other way round")
        if len(pair.request) > LONGEST:
            why.append(f"too long: the page takes {LONGEST} characters")
        out["ok"] = not why
        return out
    why += [f"words: {x}" for x in said_values(pair.request, pair.claims)]
    why += [f"sentence: {x}" for x in sentences(pair.request, spec)]
    if len(pair.request) > LONGEST:
        why.append(f"too long: the page takes {LONGEST} characters")
    if why:
        return out
    try:
        built = _BUILT.get(pair.shorthand) or assemble(spec)
    except SystemError_ as e:
        why += [f"not built: {x}" for x in e.errors]
        return out
    if pair.family.startswith(("daily_", "gap_")):                           # many of these ask for the same machine: the last few are kept
        _BUILT.pop(pair.shorthand, None)
        _BUILT[pair.shorthand] = built
        if len(_BUILT) > 24:
            del _BUILT[next(iter(_BUILT))]
    why += [f"check {c['id']}: {c.get('detail', '')[:200]}" for c in built.checks if c["status"] == "fail"]
    out["warnings"] = sorted(c["id"] for c in built.checks if c["status"] == "warn")
    if why:
        return out
    s = Solids(built)
    got = []
    for c in pair.claims:
        try:
            values = measure(s, c)
        except Wrong as e:
            why.append(f"not measured: {c['kind']} {c.get('dim', '')} “{c['text']}”: {e}")
            continue
        want = c["value"]
        ok = all(v == want for v in values) if isinstance(want, str) else all(abs(v - want) <= (TOL if c["kind"] != "module" else 0.005) for v in values)
        if not values or not ok:
            why.append(f"differs: {c['kind']} {c.get('dim', '')} “{c['text']}”: wanted {want}, measured {values[:4]}")
        got.append({"text": c["text"], "kind": c["kind"], "measured": [round(v, 3) if isinstance(v, float) else v for v in values]})
    for x in pair.facts:
        try:
            fact(s, x)
        except Wrong as e:
            why.append(f"not so: {x['fact']}: {e}")
    why += [f"fingers: {x}" for x in grips(s)]
    rows = asked.compare(pair.request, built)
    out["asked"] = dict(Counter(r["status"] for r in rows))
    why += [f"asked: “{r.get('asked')}” {r.get('thing', '')}: {r.get('measured')}" for r in rows if r["status"] == "differs"]
    out["measured"] = got
    out["ok"] = not why
    return out


def judged(answer: str, request: str = "") -> tuple[list[str], list[str]]:
    """(problems, advice) FORGE has for an answer, found the way own.py finds them for a real proposal: the reader, the check
    before a build, the build, its checks, and last the numbers of the request that the machine has otherwise."""
    from ..engine import DesignError
    from ..systems import architect, asked, repair, shorthand
    from ..systems.view import build_view

    try:
        spec = shorthand.read(answer)
    except shorthand.ShorthandError as e:
        return e.errors, []
    if problems := repair.precheck(spec):
        return problems, []
    try:
        build = build_view(spec)
    except DesignError as e:
        problems = list(e.errors) or [str(e)]
        return problems, repair.explain(problems)
    problems = architect.judge(build)
    if problems or not request:
        return problems, repair.advice(build) if problems else []
    try:
        found = asked.asked_view(spec, request)
    except Exception:                                                  # noqa: BLE001  then nothing was compared, as in own.py
        return [], []
    return differences(found), []


def differences(found: dict[str, Any]) -> list[str]:
    """The lines own.differences writes for a machine that passes but has another number than the request says. A test there
    compares the two."""
    from ..systems.asked import DIFFER

    out = []
    for r in found.get("rows", []):
        if r["status"] == DIFFER and r["measured"]:
            text = " ".join(f"The request says \"{r['quote']}\", but {r['thing'] or 'it'} is {r['measured']}.".split())
            out.append(text if len(text) <= 200 else text[:199].rsplit(" ", 1)[0] + "…")
    return out


def wrong(pair, share: float = 0.35) -> dict[str, Any] | None:
    """For some pairs: a plausible wrong answer and what FORGE says to it. None when none is drawn, or FORGE has nothing against it."""
    from .mistakes import spoil

    rng = random.Random(f"mistake:{pair.seed}")
    if pair.family in DECLINED or rng.random() >= share:
        return None
    for _ in range(3):
        if not (made := spoil(pair.shorthand, rng)):
            return None
        problems, advice = judged(made[0], pair.request)
        if problems:
            return {"answer": made[0], "problems": problems[:8], "advice": advice[:8], "mistakes": made[1]}
    return None


def maker(kind: str):
    """The function that makes the pairs of a kind: factory.py's lessons, daily.py's everyday requests, gaps.py's for what the model still gets wrong, or near.py's near-misses."""
    if kind == "daily":
        from .daily import generate
    elif kind == "gap":
        from .gaps import generate
    elif kind == "near":
        from .near import generate
    else:
        from .factory import generate
    return generate


def one(seed: int, kind: str = "factory") -> dict[str, Any]:
    generate = maker(kind)

    start = time.perf_counter()
    try:
        pair = generate(seed)
    except Exception as e:                                             # noqa: BLE001  a seed that can't be drawn is a rejection too
        return {"seed": seed, "family": "?", "ok": False, "reasons": [f"not drawn: {type(e).__name__}: {e}"], "seconds": 0.0}
    try:
        row = check(pair)
    except Exception as e:                                             # noqa: BLE001  nor is a crash an acceptance
        row = {"ok": False, "reasons": [f"crash: {type(e).__name__}: {str(e)[:200]}"]}
    if row["ok"]:
        try:
            if bad := wrong(pair):
                row["wrong"] = bad
        except Exception as e:                                         # noqa: BLE001  the pair itself is good
            row["no_wrong"] = f"{type(e).__name__}: {str(e)[:120]}"
    return pair.to_json() | row | {"seconds": round(time.perf_counter() - start, 2)}


# ------------------------------------------------------------------------------------------ many pairs
def version(kind: str = "factory") -> str:
    """Which factory wrote a file: a fingerprint of the code that makes and judges pairs."""
    here = Path(__file__).parent
    files = [here / "factory.py", here / "words.py", here / "verify.py", here / "mistakes.py", here.parent / "systems" / "shorthand.py"] + {"daily": [here / "daily.py"], "gap": [here / "daily.py", here / "gaps.py"], "near": [here / "daily.py", here / "gaps.py", here / "near.py"]}.get(kind, [])
    return hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:12]


def _work(pipe, kind: str = "factory") -> None:
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[name] = "1"
    while (seed := pipe.recv()) is not None:
        pipe.send(one(seed, kind))


class Worker:
    """A process that builds one pair after another. It is ended when a build takes too long, and now and then to free memory."""

    def __init__(self, ctx, kind: str = "factory"):
        self.ctx, self.kind = ctx, kind
        self.start()

    def start(self) -> None:
        self.pipe, other = self.ctx.Pipe()
        self.process = self.ctx.Process(target=_work, args=(other, self.kind), daemon=True)
        self.process.start()
        other.close()
        self.seed: int | None = None
        self.done = 0

    def give(self, seed: int) -> None:
        self.pipe.send(seed)
        self.seed, self.since = seed, time.monotonic()

    def stop(self, kill: bool = False) -> None:
        if kill:
            self.process.kill()
        else:
            self.pipe.send(None)
        self.process.join(10)
        if self.process.is_alive():
            self.process.kill()
        self.pipe.close()


def _finished(path: Path, mine: str) -> set[int]:
    """The seeds a file already has. A last line cut short by a stop is taken off."""
    if not path.exists():
        return set()
    seeds, good = set(), 0
    raw = path.read_bytes()
    for line in raw.splitlines(keepends=True):
        try:
            row = json.loads(line)
        except ValueError:
            break
        if not line.endswith(b"\n"):
            break
        if row.get("version") != mine:
            raise SystemExit(f"{path} was written by another version of the factory ({row.get('version')}, this is {mine}). Use another --out.")
        seeds.add(row["seed"])
        good += len(line)
    if good < len(raw):
        with path.open("r+b") as f:
            f.truncate(good)
    return seeds


def run(first: int, last: int, workers: int, out: Path, limit: float, quiet: bool = False, stop_after: float | None = None, kind: str = "factory") -> Counter:
    """Makes and checks the pairs of seeds first … last-1. Can be stopped at any time and started again with the same arguments."""
    out.mkdir(parents=True, exist_ok=True)
    mine = version() if kind == "factory" else version(kind)
    good, bad = out / f"pairs-{first}-{last}.jsonl", out / f"rejected-{first}-{last}.jsonl"
    have = _finished(good, mine) | _finished(bad, mine)
    left = iter([s for s in range(first, last) if s not in have])
    ctx = mp.get_context("spawn")
    tally: Counter = Counter()
    begun = time.monotonic()
    total = last - first - len(have)
    if have and not quiet:
        print(f"{len(have)} of {last - first} are done already", flush=True)
    team = [Worker(ctx, kind) for _ in range(min(workers, max(total, 1)))]
    with good.open("a") as fg, bad.open("a") as fb:
        def keep(row: dict[str, Any]) -> None:
            ok = row.pop("ok")
            f = fg if ok else fb
            f.write(json.dumps({"version": mine} | row, ensure_ascii=False) + "\n")
            f.flush()
            tally["accepted" if ok else "rejected"] += 1
            n = tally.total()
            if not quiet and (n % 50 == 0 or n == total):
                took = time.monotonic() - begun
                print(f"{n}/{total}  accepted {tally['accepted']}  {took / n:.2f} s each  {(total - n) * took / n / 3600:.1f} h left", flush=True)

        def feed(w: Worker) -> bool:
            if stop_after and time.monotonic() - begun > stop_after:
                return False
            seed = next(left, None)
            if seed is None:
                return False
            if w.done >= 200:
                w.stop()
                w.start()
            w.give(seed)
            return True

        busy = [w for w in team if feed(w)]
        while busy:
            ready = mp.connection.wait([w.pipe for w in busy], timeout=1.0)
            for w in list(busy):
                if w.pipe in ready:
                    try:
                        row = w.pipe.recv()
                    except (EOFError, OSError):                        # the process died inside the CAD kernel
                        row = {"seed": w.seed, "family": "?", "ok": False, "reasons": ["crash: the process ended"], "seconds": round(time.monotonic() - w.since, 2)}
                        w.stop(kill=True)
                        w.start()
                    keep(row)
                    w.done += 1
                elif time.monotonic() - w.since > limit:
                    keep({"seed": w.seed, "family": _family(w.seed, kind), "ok": False, "reasons": [f"time limit: {limit:g} s"], "seconds": round(limit, 2)})
                    w.stop(kill=True)
                    w.start()
                else:
                    continue
                if not feed(w):
                    busy.remove(w)
    for w in team:
        w.stop()
    return tally


def _family(seed: int, kind: str = "factory") -> str:
    try:
        return maker(kind)(seed).family
    except Exception:                                                  # noqa: BLE001
        return "?"


# ------------------------------------------------------------------------------------------ what came out
def rows(folder: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def load(pattern: str) -> list[dict[str, Any]]:
        return [json.loads(line) for f in sorted(folder.glob(pattern)) for line in f.read_text().splitlines()]
    return load("pairs-*.jsonl"), load("rejected-*.jsonl")


def plain(request: str) -> str:
    """A request without its numbers' values, for finding near copies."""
    return re.sub(r"\d+(\.\d+)?", "#", request.lower())


def report(folder: Path) -> str:
    good, bad = rows(folder)
    L = [f"{len(good)} accepted, {len(bad)} rejected ({len(good) / max(len(good) + len(bad), 1):.1%} accepted)", "",
         f"{'family':16}{'tried':>7}{'accepted':>10}{'rate':>8}{'s/build':>9}{'slowest':>9}{'chars':>7}{'longest':>9}"]
    fam: dict[str, list[list[dict[str, Any]]]] = defaultdict(lambda: [[], []])
    for k, group in enumerate((good, bad)):
        for r in group:
            fam[r["family"]][k].append(r)
    for name, (g, b) in sorted(fam.items()):
        t = [r["seconds"] for r in g + b]
        n = sorted(len(r["shorthand"]) for r in g) or [0]
        L.append(f"{name:16}{len(t):7}{len(g):10}{len(g) / len(t):8.0%}{sum(t) / len(t):9.1f}{max(t):9.1f}{n[len(n) // 2]:7}{n[-1]:9}")
    reasons: Counter = Counter()
    for r in bad:
        for what in {re.sub(r"\d+(\.\d+)?", "#", x.split("“")[0])[:70] for x in r["reasons"]}:
            reasons[what] += 1
    L += ["", "reasons for rejection (a pair can have several):"] + [f"{n:6}  {x}" for x, n in reasons.most_common(25)]
    same = Counter(r["request"] for r in good)
    alike, machines = Counter(plain(r["request"]) for r in good), Counter(r["shorthand"] for r in good if r["family"] not in DECLINED)
    L += ["", f"requests that occur twice: {sum(n - 1 for n in same.values())}; the same but for their numbers: {sum(n - 1 for n in alike.values())}; "
          f"machines that occur twice: {sum(n - 1 for n in machines.values())}"]
    read = Counter()
    for r in good:
        read.update(r.get("asked", {}))
    L.append(f"FORGE's own reader on the accepted: {dict(read)}")
    spoilt = [r["wrong"] for r in good if r.get("wrong")]
    if spoilt:
        L += ["", f"{len(spoilt)} pairs also have a wrong first answer, {sum(bool(w['advice']) for w in spoilt)} of them with advice. The mistakes:"]
        L += [f"{n:6}  {k}" for k, n in Counter(k for w in spoilt for k in w["mistakes"]).most_common()]
    from .spread import spread
    return "\n".join([*L, "", *spread(good)])


def export(folders: list[Path], to: Path) -> str:
    """Training rows, made by own.training_row: first.jsonl (request, answer) and repair.jsonl (request, wrong answer, FORGE's reply,
    right answer). Pairs whose free-standing sentences aren't true of their machine (data version 1 has some) and requests
    that occur twice are left out."""
    from ..systems import shorthand
    try:
        from ..systems import own
    except ImportError:
        raise SystemExit("forge/systems/own.py isn't in this copy yet: merge the branch that has it, then run this again.") from None
    n: Counter = Counter()
    seen: set[str] = set()
    # factory.py's few requests without sizes ("a turntable") have other machines than daily.py's: one sentence, one answer
    everyday = any('"family": "daily_' in f.open().readline() for folder in folders for f in folder.glob("pairs-*.jsonl"))
    to.mkdir(parents=True, exist_ok=True)
    with (to / "first.jsonl").open("w") as first, (to / "repair.jsonl").open("w") as again:
        for folder in folders:
            for row in rows(folder)[0]:
                said = own.clean(row["request"])
                if everyday and row["family"] == "loose":
                    n["left out: daily.py answers requests without sizes"] += 1
                elif said in seen:
                    n["left out: the request occurs twice"] += 1
                elif len(said) > LONGEST:
                    n["left out: longer than the page takes"] += 1
                elif why := sentences(row["request"], shorthand.read(row["shorthand"])):
                    n[f"left out: not so: {why[0].split(' (')[0]}"] += 1
                else:
                    seen.add(said)
                    first.write(json.dumps(own.training_row(row["request"], row["shorthand"]), ensure_ascii=False) + "\n")
                    n["first answers"] += 1
                    if w := row.get("wrong"):
                        again.write(json.dumps(own.training_row(row["request"], row["shorthand"], (w["answer"], w["problems"], w["advice"])), ensure_ascii=False) + "\n")
                        n["repairs"] += 1
    return "\n".join(f"{k:7}  {what}" for what, k in n.most_common())


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m forge.ownmodel.verify", description="Makes pairs and keeps those whose machine is what the request says.")
    sub = p.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run", help="make and check the pairs of a range of seeds; goes on where it stopped")
    r.add_argument("--seeds", required=True, help="first:last, the last not included")
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--limit", type=float, default=180, help="seconds a build may take (default 180)")
    r.add_argument("--stop-after", type=float, help="start no new build after this many minutes")
    r.add_argument("--kind", choices=["factory", "daily", "gap", "near"], default="factory", help="daily: everyday requests, daily.py; gap: what the model still gets wrong, gaps.py; near: near-misses and their mirrors, near.py (default factory)")
    q = sub.add_parser("report", help="accept rate, times, reasons, lengths and copies")
    q.add_argument("folder", type=Path)
    e = sub.add_parser("rows", help="training rows from one or more folders; needs forge/systems/own.py")
    e.add_argument("folders", type=Path, nargs="+")
    e.add_argument("--to", type=Path, required=True)
    o = sub.add_parser("one", help="show one seed: its request, shorthand and what was measured")
    o.add_argument("seed", type=int)
    o.add_argument("--kind", choices=["factory", "daily", "gap", "near"], default="factory")
    a = p.parse_args(argv)
    if a.what == "run":
        m = re.fullmatch(r"(\d+):(\d+)", a.seeds)
        if not m or int(m[1]) >= int(m[2]):
            p.error("--seeds is first:last, for example 0:20000")
        if hasattr(os, "nice"):
            os.nice(5)
        run(int(m[1]), int(m[2]), max(a.workers, 1), a.out, a.limit, stop_after=a.stop_after * 60 if a.stop_after else None, kind=a.kind)
    elif a.what == "report":
        print(report(a.folder))
    elif a.what == "rows":
        print(export(a.folders, a.to))
    else:
        row = one(a.seed, a.kind)
        print(row.pop("request", ""), "\n\n", row.pop("shorthand", ""), "\n", sep="")
        row.pop("claims", None), row.pop("facts", None)
        print(json.dumps(row, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
