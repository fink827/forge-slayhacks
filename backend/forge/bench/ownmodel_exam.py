"""The independent exam for FORGE's own model: the grader and the runner.

Written by the examiner, before any model was run, and not changed after a model's output was seen.

    python -m forge.bench.ownmodel_exam grade-refs  EXAM.json REFS.json        # every reference must get full credit
    python -m forge.bench.ownmodel_exam run EXAM.json --out DIR --url http://127.0.0.1:8080/v1 [--system FILE] [--final]
    python -m forge.bench.ownmodel_exam run EXAM.json --out DIR --source-func pkg.mod:fn [--convert pkg.mod:fn]
    python -m forge.bench.ownmodel_exam run EXAM.json --out DIR --source-cmd "cmd args"    # request JSON on stdin, text on stdout

The exam file: {"set": "practice"|"sealed", "requests": [{"id", "category": near|compose|combine|decline, "request": str,
"expect": [..], "missing": [words]}]}. A DESIGN request has a list of expectations (below); a DECLINE request has none.

FULL GRADE of a design: the answer built; no check of FORGE's failed; and EVERY expectation holds on the built machine.
Every number and every countable thing a request states is one expectation, measured on the placed solids wherever a solid
carries it (sizes from the part's own bounding box, gaps from the solids' faces, distances between shaft axes, gear teeth
and module from the tip circles and the axis distance, bolt counts from FORGE's own joint rows, holes from the cylinder faces
of the cut solid). What lives in no solid (a duty's load, slope, payload; a material) is read from the built spec.
Tolerances are those of backend/forge/bench/architect_eval.py: 0.5 mm on sizes and positions, 2 % on a ratio, 0.05 mm for contact.

Expectation types (`type`), with `sel` a selector over the spec's parts, every key of it must hold:
  hw: id or list (a trailing * is a prefix), tpl: template or list, shape: custom base_shape or list, made: true (not purchased),
  flat: true (a plate: a mounting_plate or a flat custom box among the largest flat parts)
  count   sel, n                        exactly n parts match
  round   sel, [d], [len], [n=1], [exact]   at least n (exactly n) parts that are d across and len along their own z axis
  box     sel, [l], [w], [t], [n=1]     at least n parts whose sorted box edges are l >= w >= t
  motor   sel, [body_length], [shaft_length], [n=1]   motors measured on the solid, from the mounting face
  gap     sel, mm, [n]                  the faces between consecutive parallel plates of `sel` (all gaps, or n of them)
  gaps    sel, mm: [g1, g2, ..]         the gaps in order from one end of the stack (either end first)
  gear    [sel], teeth, module          one spur gear: its tip circle is Ø module * (teeth + 2)
  apart   sel | [selA, selB], mm, by: axes | centres
  at      sel, on: plate sel, [along], [across], [edge]   a part's axis in a plate: |x| on the long side, |y| across, nearest edge
  screws  n, [size], [into], [through]  distinct screws FORGE chose, exactly n
  holes   sel, d, n, [inset]            holes along the part's z of that diameter in the selected parts, exactly n; each centre is
                                        `inset` from the nearest edge of the part's box
  gears   [ratio], [teeth: [z1, z2]], [module]   of the two spur gears, measured from tip circles and axis distance
  duty    field, is                     a number of the duty in the built spec
  material sel, is                      every part of sel is made of it
  coaxial [selA, selB]                  the axes of the two parts agree
  through axis: sel, plate: sel         the axis of a part crosses one of the plates, inside its outline, with no material on it
  touch   [selA, selB], [within=0.05]   every part of A is within that many mm of a part of B
  between [selA, selB], mm              the shortest distance between the solids of A and of B
  fits    [a, b, c]                     the machine's box, sorted, is no larger
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

MM, RATIO, TOUCH, ANG = 0.5, 0.02, 0.05, 1.0
COS = math.cos(math.radians(ANG))
SEALED = "sealed"      # a folder of this name holds sealed exams, and the log of every run of one
CATEGORIES = ("near", "compose", "combine", "decline")


# ================================================================================= what an answer is
@dataclasses.dataclass
class Answer:
    """What a model's text means: a SystemSpec (dict), an explicit decline, or nothing usable (`error` says why)."""
    kind: str                       # "spec" | "decline" | "invalid"
    spec: dict | None = None
    reason: str = ""
    error: str = ""


def json_convert(text: str) -> Answer:
    """The default converter: plain JSON, a SystemSpec bare or under "spec", or {"cannot": "..."}; a code fence is fine."""
    if not isinstance(text, str) or "{" not in text:
        return Answer("invalid", error="The answer held no JSON object.")
    try:
        obj = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except (ValueError, RecursionError) as e:
        return Answer("invalid", error=f"The answer is not valid JSON ({str(e)[:120]}).")
    if not isinstance(obj, dict):
        return Answer("invalid", error="The JSON is not an object.")
    why = obj.get("cannot")
    if isinstance(why, str) and why.strip() and not obj.get("spec") and not obj.get("parts"):
        return Answer("decline", reason=" ".join(why.split())[:300])
    spec = obj.get("spec") if isinstance(obj.get("spec"), dict) else obj
    if spec.get("kind") != "system" or not isinstance(spec.get("parts"), list):
        return Answer("invalid", error='The JSON has no SystemSpec under "spec" (kind "system" with a list of parts).')
    return Answer("spec", spec=spec)


# ================================================================================= building
def build(spec: dict):
    """(Assembled | None, problems). Problems are FORGE's words: why it did not build, or each failed check."""
    from .. import engine
    from ..systems import repair
    from ..systems.view import _assemble

    try:
        pre = repair.precheck(copy.deepcopy(spec))
    except Exception as e:  # noqa: BLE001 - a malformed spec the precheck cannot read: the build says why
        pre = []
        del e
    if pre:
        return None, list(pre)
    try:
        b = _assemble(copy.deepcopy(spec))
    except engine.DesignError as e:
        return None, list(e.errors) or [str(e)]
    except Exception as e:  # noqa: BLE001 - anything the kernel throws is "did not build"
        return None, [f"FORGE could not build it ({type(e).__name__}: {str(e)[:150]})."]
    return b, [f"{c['title']}: {c['detail']}" for c in b.checks if c["status"] == "fail"]


# ================================================================================= measuring a built machine
def _inv(m: np.ndarray) -> np.ndarray:
    return np.linalg.inv(m)


class Machine:
    """The built system, measured. Everything here reads placed solids, interfaces or FORGE's joint rows."""

    def __init__(self, built):
        self.b = built
        self.parts = built.parts
        self.spec = built.resolved.spec
        self.psp = {p.id: p for p in self.spec.parts}
        self.values = built.resolved.values
        self._box: dict[str, Any] = {}
        self._shape: dict[str, Any] = {}

    # ---- solids
    def shape(self, pid: str):
        import cadquery as cq

        if pid not in self._shape:
            w = [c.shape for c in self.parts[pid].world]
            self._shape[pid] = w[0] if len(w) == 1 else cq.Compound.makeCompound(w)
        return self._shape[pid]

    def own(self, pid: str):
        """The part's solid in its own frame, as an exact box."""
        from .. import engine
        from ..systems.frames import location

        if pid not in self._box:
            self._box[pid] = engine.exact_bbox(self.shape(pid).moved(location(_inv(self.parts[pid].transform))))
        return self._box[pid]

    def extents(self, pid: str) -> tuple[float, float, float]:
        bb = self.own(pid)
        return bb.xlen, bb.ylen, bb.zlen

    # ---- selecting
    def is_made(self, pid: str) -> bool:
        return self.psp[pid].template is not None

    def flat(self) -> list[str]:
        cand = []
        for pid, p in self.psp.items():
            if p.template == "mounting_plate" or (p.template == "custom" and self.values[pid].get("base_shape") == "box"):
                a, b, c = sorted(self.extents(pid), reverse=True)
                if c <= 0.35 * b:
                    cand.append((a * b, pid))
        big = max((a for a, _ in cand), default=0)
        return [pid for a, pid in cand if a >= 0.5 * big]

    def select(self, sel: dict | None) -> list[str]:
        sel = sel or {}
        out = list(self.psp)

        def want(v):
            return [v] if isinstance(v, str) else list(v)

        def has(value, options):
            return any(value is not None and (value.startswith(o[:-1]) if o.endswith("*") else value == o) for o in options)

        if "hw" in sel:
            out = [p for p in out if has(self.psp[p].hardware, want(sel["hw"]))]
        if "tpl" in sel:
            out = [p for p in out if has(self.psp[p].template, want(sel["tpl"]))]
        if "shape" in sel:
            out = [p for p in out if self.psp[p].template == "custom" and has(self.values[p].get("base_shape"), want(sel["shape"]))]
        if sel.get("made"):
            out = [p for p in out if self.psp[p].template is not None]
        if sel.get("flat"):
            f = set(self.flat())
            out = [p for p in out if p in f]
        return out

    # ---- axes
    def axis(self, pid: str) -> tuple[np.ndarray, np.ndarray] | None:
        """(a point on the axis, its unit direction) in the world: the shaft of a motor, the bore of a wheel, gear or bearing,
        the axis of a custom cylinder."""
        p = self.parts[pid]
        for name in ("shaft", "bore", "axis"):
            if name in p.interfaces:
                m = p.transform @ p.interfaces[name].matrix()
                return np.asarray(m)[:3, 3], np.asarray(m)[:3, 2]
        sp = self.psp[pid]
        if sp.template in ("wheel", "spur_gear") or (sp.template == "custom" and self.values[pid].get("base_shape") in ("cylinder", "tube")):
            return p.transform[:3, 3], p.transform[:3, 2]          # a round part is turned about its own z axis
        return None

    def centre(self, pid: str) -> np.ndarray:
        bb = self.own(pid)
        mid = np.array([(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2, 1.0])
        return (self.parts[pid].transform @ mid)[:3]

    def axes_apart(self, a: str, b: str) -> float | None:
        x, y = self.axis(a), self.axis(b)
        if x is None or y is None or abs(float(np.dot(x[1], y[1]))) < COS:
            return None
        d = y[0] - x[0]
        return float(np.linalg.norm(d - np.dot(d, x[1]) * x[1]))

    # ---- screws
    def screws(self) -> list[dict]:
        rows = [r for r in self.b.joints if r["kind"] == "bolt" and r.get("screw_id") and not r.get("press_on") and r.get("ok", True)]
        out: list[dict] = []
        for r in rows:
            o = np.asarray(r["frame"])[:3, 3]
            if all(np.linalg.norm(o - q["o"]) > MM for q in out):
                out.append({"o": o, "size": r["size"], "into": r.get("into") or r["at"].split(".", 1)[0],
                            "through": [s["part"] for s in r["stack"]]})
        return out

    # ---- holes
    def holes(self, pid: str, d: float) -> list[tuple[float, float]]:
        """The (x, y) of every cylindrical hole of diameter d in the part's own frame (a boss does not count)."""
        from ..systems.frames import location

        shape = self.shape(pid).moved(location(_inv(self.parts[pid].transform)))
        found: list[tuple[float, float]] = []
        for f in shape.Faces():
            if f.geomType() != "CYLINDER":
                continue
            cyl = f._geomAdaptor().Cylinder()
            ax = cyl.Axis()
            loc, dr = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()]), np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
            if abs(2 * cyl.Radius() - d) > 0.3:
                continue
            import cadquery as cq

            u0, u1, v0, v1 = f._uvBounds()
            pt = f._geomAdaptor().Value((u0 + u1) / 2, (v0 + v1) / 2)       # a point on the face itself
            to_c = np.array([pt.X(), pt.Y(), pt.Z()]) - loc
            radial = to_c - np.dot(to_c, dr) * dr
            n = f.normalAt(cq.Vector(pt.X(), pt.Y(), pt.Z()))
            if float(np.dot([n.x, n.y, n.z], radial)) >= 0:        # the normal points away from the axis: a boss, not a hole
                continue
            foot = loc - np.dot(loc, dr) * dr                       # the axis's point nearest the origin
            if abs(dr[2]) < 0.99:                                   # a hole across the part's z: the exam asks only for those along z
                continue
            xy = (float(foot[0] - foot[2] * dr[0] / dr[2]), float(foot[1] - foot[2] * dr[1] / dr[2]))
            if all(math.dist(xy, k) > MM for k in found):
                found.append(xy)
        return found

    # ---- gears
    def gears(self) -> dict | None:
        """{z: [z1, z2] (sorted), module, ratio} from the two spur gears, or None. A gear's tip radius is its farthest vertex from
        its own axis; the tips and the distance between the two axes give the module m, since Da = m (z + 2) and a = m (z1 + z2) / 2."""
        from ..systems.frames import location

        ids = [p for p, s in self.psp.items() if s.template == "spur_gear"]
        if len(ids) != 2:
            return None
        ra = []
        for pid in ids:
            sh = self.shape(pid).moved(location(_inv(self.parts[pid].transform)))
            ra.append(max(math.hypot(v.X, v.Y) for v in sh.Vertices()))
        a = self.axes_apart(*ids)
        if a is None:
            return None
        m = (2 * ra[0] + 2 * ra[1] - 2 * a) / 4
        if m <= 0:
            return None
        z = sorted(2 * r / m - 2 for r in ra)
        return {"z": z, "module": m, "ratio": z[1] / z[0] if z[0] else None}

    def duty(self) -> dict:
        return self.spec.duty.model_dump() if self.spec.duty is not None else {}

    def box(self) -> list[float]:
        return sorted(self.b.bbox["size"], reverse=True)


def _near(a: float | None, b: float, tol: float = MM) -> bool:
    return a is not None and abs(a - b) <= tol


# ================================================================================= the expectations
def _count(m: Machine, e: dict) -> str | None:
    got = m.select(e["sel"])
    return None if len(got) == e["n"] else f"{len(got)} of {e['sel']}, wanted exactly {e['n']}"


def _round(m: Machine, e: dict) -> str | None:
    k = 0
    for pid in m.select(e["sel"]):
        x, y, z = m.extents(pid)
        k += ("d" not in e or _near(max(x, y), e["d"])) and ("len" not in e or _near(z, e["len"]))
    want = e.get("n", 1)
    return None if (k == want if e.get("exact") else k >= want) else f"{k} of {want} round parts {e.get('d', '?')} across, {e.get('len', '?')} long ({e['sel']})"


def _boxes(m: Machine, e: dict) -> str | None:
    k = 0
    for pid in m.select(e["sel"]):
        got = sorted(m.extents(pid), reverse=True)
        k += all(key not in e or _near(got[i], e[key]) for i, key in enumerate("lwt"))
    return None if k >= e.get("n", 1) else f"{k} of {e.get('n', 1)} parts with box {[e.get(x) for x in 'lwt']} ({e['sel']})"


def _motor(m: Machine, e: dict) -> str | None:
    k = 0
    for pid in m.select(e["sel"]):
        bb = m.shape(pid)
        from ..systems.frames import location
        face = m.parts[pid].transform @ m.parts[pid].interfaces["face"].matrix()
        from .. import engine
        box = engine.exact_bbox(bb.moved(location(_inv(face))))
        k += ("body_length" not in e or _near(-box.zmin, e["body_length"])) and ("shaft_length" not in e or _near(box.zmax, e["shaft_length"]))
    return None if k >= e.get("n", 1) else f"{k} of {e.get('n', 1)} motors with body {e.get('body_length')}, shaft {e.get('shaft_length')}"


def _gap(m: Machine, e: dict) -> str | None:
    gaps = _plate_gaps(m, e["sel"])
    if isinstance(gaps, str):
        return gaps
    k = sum(_near(g, e["mm"]) for g in gaps)
    ok = k == len(gaps) if "n" not in e else k >= e["n"]
    return None if ok else f"gaps between plates {[round(g, 2) for g in gaps]}, wanted {e.get('n', 'all')} of {e['mm']} mm"


def _plate_gaps(m: Machine, sel: dict) -> list[float] | str:
    ids = m.select(sel)
    if len(ids) < 2:
        return f"{len(ids)} plates, wanted at least two"
    n0 = m.parts[ids[0]].transform[:3, 2]
    span = []
    for pid in ids:
        if abs(float(np.dot(m.parts[pid].transform[:3, 2], n0))) < COS:
            return "the plates are not parallel"
        bb, T = m.own(pid), m.parts[pid].transform
        z = [float(np.dot((T @ np.array([x, y, zz, 1.0]))[:3], n0)) for x in (bb.xmin, bb.xmax) for y in (bb.ymin, bb.ymax) for zz in (bb.zmin, bb.zmax)]
        span.append((min(z), max(z)))
    span.sort()
    return [b[0] - a[1] for a, b in zip(span, span[1:])]


def _gaps(m: Machine, e: dict) -> str | None:
    """The gaps between consecutive plates, in order from one end of the stack: e['mm'] is the list (either end first)."""
    got = _plate_gaps(m, e["sel"])
    if isinstance(got, str):
        return got
    want = e["mm"]
    ok = len(got) == len(want) and (all(_near(g, w) for g, w in zip(got, want)) or all(_near(g, w) for g, w in zip(got[::-1], want)))
    return None if ok else f"gaps {[round(g, 2) for g in got]}, wanted {want} (from either end)"


def _gear(m: Machine, e: dict) -> str | None:
    """One spur gear: its tip circle must be that of module m and z teeth: Da = m (z + 2)."""
    from ..systems.frames import location

    ids = m.select(e.get("sel", {"tpl": "spur_gear"}))
    if len(ids) != 1:
        return f"{len(ids)} gears, wanted one"
    sh = m.shape(ids[0]).moved(location(_inv(m.parts[ids[0]].transform)))
    da = 2 * max(math.hypot(v.X, v.Y) for v in sh.Vertices())
    want = e["module"] * (e["teeth"] + 2)
    return None if _near(da, want) else f"tip circle Ø{da:.2f}, a gear of module {e['module']} with {e['teeth']} teeth has Ø{want:.2f}"


def _apart(m: Machine, e: dict) -> str | None:
    s = e["sel"]
    if isinstance(s, dict):
        ids = m.select(s)
        if len(ids) != 2:
            return f"{len(ids)} parts of {s}, wanted two"
        a, b = ids
    else:
        la, lb = m.select(s[0]), m.select(s[1])
        if len(la) != 1 or len(lb) != 1:
            return f"{len(la)} and {len(lb)} parts selected, wanted one each"
        a, b = la[0], lb[0]
    d = m.axes_apart(a, b) if e["by"] == "axes" else float(np.linalg.norm(m.centre(a) - m.centre(b)))
    return None if _near(d, e["mm"]) else f"{e['by']} are {None if d is None else round(d, 2)} mm apart, wanted {e['mm']}"


def _at(m: Machine, e: dict) -> str | None:
    plates = m.select(e["on"])
    if len(plates) != 1:
        return f"{len(plates)} plates selected, wanted one"
    plate = plates[0]
    bad, seen = [], 0
    for pid in m.select(e["sel"]):
        ax = m.axis(pid)
        if ax is None:
            bad.append(f"{pid} has no axis")
            continue
        seen += 1
        loc = (_inv(m.parts[plate].transform) @ np.append(ax[0], 1.0))[:3]
        bb = m.own(plate)
        loc = loc - np.array([(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, 0])
        along, across = (abs(loc[0]), abs(loc[1])) if bb.xlen >= bb.ylen else (abs(loc[1]), abs(loc[0]))
        half = (max(bb.xlen, bb.ylen) / 2, min(bb.xlen, bb.ylen) / 2)
        edge = min(half[0] - along, half[1] - across)
        for key, got in (("along", along), ("across", across), ("edge", edge)):
            if key in e and not _near(got, e[key]):
                bad.append(f"{pid} {key} {got:.2f}, wanted {e[key]}")
    return "; ".join(bad) if bad or seen else f"nothing of {e['sel']}"


def _screws(m: Machine, e: dict) -> str | None:
    rows = m.screws()
    if "size" in e:
        rows = [r for r in rows if r["size"] == e["size"]]
    if "into" in e:
        ids = set(m.select(e["into"]))
        rows = [r for r in rows if r["into"] in ids]
    if "through" in e:
        ids = set(m.select(e["through"]))
        rows = [r for r in rows if ids & set(r["through"])]
    return None if len(rows) == e["n"] else f"{len(rows)} screws {({k: v for k, v in e.items() if k != 'type'})}, wanted exactly {e['n']}"


def _holes(m: Machine, e: dict) -> str | None:
    pts: list[tuple[Machine, str, tuple[float, float]]] = [(m, p, xy) for p in m.select(e["sel"]) for xy in m.holes(p, e["d"])]
    if len(pts) != e["n"]:
        return f"{len(pts)} holes of Ø{e['d']}, wanted exactly {e['n']}"
    if "inset" in e:
        bad = []
        for _, p, (x, y) in pts:
            bb = m.own(p)
            hx, hy = (bb.xmax - bb.xmin) / 2, (bb.ymax - bb.ymin) / 2
            edge = min(hx - abs(x - (bb.xmin + bb.xmax) / 2), hy - abs(y - (bb.ymin + bb.ymax) / 2))
            if not _near(edge, e["inset"]):
                bad.append(round(edge, 2))
        if bad:
            return f"holes {bad} mm from the nearest edge, wanted {e['inset']}"
    return None


def _gears(m: Machine, e: dict) -> str | None:
    g = m.gears()
    if g is None:
        return "no pair of spur gears with parallel axes"
    z = g["z"]
    if any(abs(x - round(x)) > 0.3 for x in z):
        return f"the gears measure {[round(x, 2) for x in z]} teeth: not whole numbers, they cannot mesh as built"
    z = [round(x) for x in z]
    if "teeth" in e and sorted(e["teeth"]) != z:
        return f"teeth {z}, wanted {sorted(e['teeth'])}"
    if "ratio" in e and abs(z[1] / z[0] / e["ratio"] - 1) > RATIO:
        return f"gears with {z} teeth, wanted {e['ratio']} : 1"
    if "module" in e and abs(g["module"] - e["module"]) > 0.05:
        return f"module {g['module']:.3f}, wanted {e['module']}"
    return None


def _duty(m: Machine, e: dict) -> str | None:
    got = m.duty().get(e["field"])
    return None if isinstance(got, (int, float)) and abs(got - e["is"]) <= 1e-6 + 0.005 * abs(e["is"]) else f"duty {e['field']} is {got}, wanted {e['is']}"


def _material(m: Machine, e: dict) -> str | None:
    ids = m.select(e["sel"])
    wrong = [p for p in ids if m.psp[p].made_of != e["is"]]
    return None if ids and not wrong else f"{len(wrong)} of {len(ids)} parts of {e['sel']} are not {e['is']}"


def _coaxial(m: Machine, e: dict) -> str | None:
    la, lb = m.select(e["sel"][0]), m.select(e["sel"][1])
    if not la or not lb:
        return f"nothing selected ({len(la)}, {len(lb)})"
    ok = all(any((d := m.axes_apart(a, b)) is not None and d <= MM for b in lb) for a in la)
    return None if ok else f"axes of {e['sel'][0]} and {e['sel'][1]} do not agree"


def _through(m: Machine, e: dict) -> str | None:
    """The axis of each selected part passes through one of the selected plates: it crosses the plate inside its outline and no
    material of the plate lies within 1 mm of the axis."""
    import cadquery as cq

    plates = m.select(e["plate"])
    axes = m.select(e["axis"])
    if not plates or not axes:
        return f"{len(axes)} axes and {len(plates)} plates selected"
    for pid in axes:
        ax = m.axis(pid)
        if ax is None:
            return f"{pid} has no axis"
        o, d = ax
        why = []
        for plate in plates:
            inv = _inv(m.parts[plate].transform)
            bb = m.own(plate)
            far = 400.0
            rod = cq.Solid.makeCylinder(1.0, 2 * far, cq.Vector(*(o - far * d)), cq.Vector(*d))
            hit = m.shape(plate).intersect(rod)
            vol = float(hit.Volume()) if hit.Solids() else 0.0
            local = (inv @ np.append(o, 1.0))[:3]
            ld = inv[:3, :3] @ d
            if abs(ld[2]) < 1e-6:
                why.append(f"the axis lies along {plate}")
                continue
            t = ((bb.zmin + bb.zmax) / 2 - local[2]) / ld[2]
            x, y = local[0] + t * ld[0], local[1] + t * ld[1]
            if not (bb.xmin < x < bb.xmax and bb.ymin < y < bb.ymax):
                why.append(f"the axis misses {plate}")
            elif vol > 1e-3:
                why.append(f"{plate} has material on the axis")
            else:
                break
        else:
            return f"{pid}: " + "; ".join(why)
    return None


def _touch(m: Machine, e: dict) -> str | None:
    la, lb = m.select(e["sel"][0]), m.select(e["sel"][1])
    within = e.get("within", TOUCH)
    if not la or not lb:
        return f"nothing selected ({len(la)}, {len(lb)})"
    for a in la:
        if min(float(m.shape(a).distance(m.shape(b))) for b in lb) > within:
            return f"{a} is not within {within} mm of {e['sel'][1]}"
    return None


def _between(m: Machine, e: dict) -> str | None:
    """The shortest distance between the solids of two selections (the gap between two uprights, a part and a plate)."""
    la, lb = m.select(e["sel"][0]), m.select(e["sel"][1])
    if not la or not lb:
        return f"nothing selected ({len(la)}, {len(lb)})"
    d = min(float(m.shape(a).distance(m.shape(b))) for a in la for b in lb if a != b)
    return None if _near(d, e["mm"]) else f"{d:.2f} mm between {e['sel'][0]} and {e['sel'][1]}, wanted {e['mm']}"


def _fits(m: Machine, e: dict) -> str | None:
    got, want = m.box(), sorted(e["dims"], reverse=True)
    return None if all(g <= w + MM for g, w in zip(got, want)) else f"the machine's box is {[round(x, 1) for x in got]}, wanted within {want}"


EXPECT: dict[str, Callable[[Machine, dict], str | None]] = {
    "count": _count, "round": _round, "gaps": _gaps, "gear": _gear, "box": _boxes, "motor": _motor, "gap": _gap, "apart": _apart, "at": _at,
    "screws": _screws, "holes": _holes, "gears": _gears, "duty": _duty, "material": _material, "coaxial": _coaxial,
    "through": _through, "touch": _touch, "fits": _fits, "between": _between,
}


def measure(entry: dict, built) -> list[str]:
    """What is wrong with a built machine, against the request's expectations. Empty: every stated thing holds."""
    m = Machine(built)
    out = []
    for e in entry["expect"]:
        try:
            why = EXPECT[e["type"]](m, e)
        except Exception as x:  # noqa: BLE001 - a measurement that cannot be made is a failure, never a pass
            why = f"could not be measured ({type(x).__name__}: {str(x)[:120]})"
        if why:
            out.append(f"{e['type']}: {why}")
    return out


# ================================================================================= grading
def grade(entry: dict, answer: Answer, built=None, problems: list[str] | None = None) -> dict:
    """{pass, why: [..], declined: bool}. `built`/`problems` from `build()` when the answer is a spec."""
    if entry["category"] == "decline":
        ok = answer.kind == "decline"
        return {"pass": ok, "declined": ok, "why": [] if ok else ["no explicit decline" + (": a design was given" if answer.kind == "spec" else "")],
                "reason": answer.reason}
    if answer.kind == "decline":
        return {"pass": False, "declined": True, "why": ["declined a request FORGE's parts can make"], "reason": answer.reason}
    if answer.kind != "spec":
        return {"pass": False, "declined": False, "why": [answer.error or "no usable answer"]}
    if built is None:
        return {"pass": False, "declined": False, "why": ["did not build: " + "; ".join((problems or [])[:3])]}
    if problems:
        return {"pass": False, "declined": False, "why": ["a check failed: " + "; ".join(problems[:3])]}
    missed = measure(entry, built)
    return {"pass": not missed, "declined": False, "why": missed}


# ================================================================================= the runner
def load_exam(path: Path) -> dict:
    exam = json.loads(Path(path).read_text())
    for r in exam["requests"]:
        assert r["category"] in CATEGORIES, r["id"]
        assert (r["category"] == "decline") == (not r.get("expect")), f"{r['id']}: expectations and category disagree"
    return exam


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def feedback_text(problems: list[str], advice: list[str]) -> str:
    out = ["FORGE built and checked that. It is not acceptable yet:", *("- " + p for p in problems[:8])]
    if advice:
        out += ["What would fix it, measured on your proposal (world axes; one change often fixes several lines; keep the sizes "
                "the request states):", *("- " + a for a in advice)]
    return "\n".join([*out, "Answer with the whole corrected answer."])


def attempt(text: str, convert: Callable[[str], Answer]) -> tuple[Answer, Any, list[str], list[str]]:
    """(answer, built, problems, advice) for one answer text."""
    from ..systems import repair

    try:
        ans = convert(text)
        if not isinstance(ans, Answer):
            raise TypeError("the converter must return an Answer")
    except Exception as e:  # noqa: BLE001 - an unreadable answer is the model's, said back in the converter's words
        return Answer("invalid", error=f"{type(e).__name__}: {str(e)[:300]}" if not isinstance(e, ValueError) else str(e)[:300]), None, [], []
    if ans.kind != "spec":
        return ans, None, [], []
    built, problems = build(ans.spec)
    advice: list[str] = []
    if built is None:
        advice = repair.explain(problems)
    elif problems:
        try:
            advice = repair.advice(built.summary())
        except Exception:  # noqa: BLE001 - advice is a help, never a requirement
            advice = []
    return ans, built, problems, advice


def differences(spec: dict, request: str) -> list[str]:
    from ..systems import asked, own
    try:
        return own.differences(asked.asked_view(spec, request))
    except Exception:  # noqa: BLE001 - as on the site, a comparison that can't be made turns no machine down
        return []


def run_one(entry: dict, source: Callable[[str, list[dict]], str], convert: Callable[[str], Answer], out: Path,
            proposals: int = 3, log: Callable[[str], None] = print,
            mender: Callable[[str, list[str], str], tuple[str, list[str]] | None] | None = None) -> dict:
    """Up to `proposals` answers with FORGE's feedback in between; every attempt is saved to out/<id>.attempt<n>.json
    and a finished request to out/<id>.json. Resumable: saved attempts are not asked again.
    `mender(text, problems, request)` is FORGE's ordinary code that corrects small slips (systems/mend.py), as on the site: when
    it returns (a corrected text, what it changed) the corrected text is graded as this proposal, and the record keeps the model's own
    text in "answer" and the corrected one in "mended_text"."""
    final = out / f"{entry['id']}.json"
    if final.exists():
        return json.loads(final.read_text())
    history: list[dict] = []
    result: dict | None = None
    nearest: int | None = None
    for n in range(1, proposals + 1):
        f = out / f"{entry['id']}.attempt{n}.json"
        if f.exists():
            rec = json.loads(f.read_text())
        else:
            t0 = time.time()
            try:
                text = source(entry["request"], copy.deepcopy(history))
            except Exception as e:  # noqa: BLE001 - the source failing is recorded, not scored as an answer
                raise RuntimeError(f"the source failed on {entry['id']} (attempt {n}): {type(e).__name__}: {e}") from e
            ans, built, problems, advice = attempt(text, json_convert if convert is None else convert)
            sound = ans.kind == "spec" and built is not None and not problems
            if sound:       # as on the site: what differs from the request goes back to the model (own.py `run`)
                problems, advice = differences(ans.spec, entry["request"]), []
            mended: tuple[str, list[str]] | None = None
            if mender and problems and ans.kind in ("spec", "invalid") and entry["category"] != "decline":
                try:
                    mended = mender(text, problems if ans.kind == "spec" else [ans.error or "The answer could not be used."], entry["request"])
                except Exception:  # noqa: BLE001 - a mender that fails leaves the proposal as the model wrote it
                    mended = None
            if mended:
                ans2, built2, problems2, advice2 = attempt(mended[0], json_convert if convert is None else convert)
                if ans2.kind == "spec" and built2 is not None and not problems2 and not differences(ans2.spec, entry["request"]):
                    ans, built, problems, advice, sound = ans2, built2, [], [], True
                else:
                    mended = None
            stop = ans.kind == "decline" or (sound and not problems)
            g = grade(entry, ans, built, [] if sound else problems) if (stop or sound or n == proposals) else None
            fb = None if stop else feedback_text(problems or [ans.error or "The answer could not be used."], advice)
            rec = {"n": n, "answer": text, "kind": ans.kind, "reason": ans.reason, "error": ans.error, "built": built is not None,
                   "problems": problems[:8], "advice": advice, "feedback": fb, "sound": sound, "stop": stop, "grade": g, "seconds": round(time.time() - t0, 1)}
            if mended:
                rec |= {"mended": mended[1], "mended_text": mended[0]}
            f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
        history.append({"answer": rec["answer"], "feedback": rec["feedback"]})
        if rec.get("sound") and (nearest is None or len(rec["problems"]) < nearest):
            nearest, keep = len(rec["problems"]), True
        else:           # a later proposal replaces a sound machine only when fewer of its numbers differ
            keep = nearest is None
        if rec["grade"] is not None and keep:
            result = {"id": entry["id"], "category": entry["category"], "pass": rec["grade"]["pass"], "proposals": n,
                      "why": rec["grade"]["why"], "declined": rec["grade"].get("declined", False), "reason": rec["grade"].get("reason", "")}
        if rec.get("stop", rec["grade"] is not None):
            break
    assert result is not None
    final.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    return result


def summary(results: list[dict], exam: dict) -> dict:
    cats: dict[str, dict] = {}
    for c in CATEGORIES:
        rs = [r for r in results if r["category"] == c]
        if rs:
            cats[c] = {"passed": sum(r["pass"] for r in rs), "of": len(rs)}
    designs = [r for r in results if r["category"] != "decline"]
    declines = [r for r in results if r["category"] == "decline"]
    return {"set": exam.get("set"), "categories": cats,
            "designs": {"passed": sum(r["pass"] for r in designs), "of": len(designs)},
            "declines": {"passed": sum(r["pass"] for r in declines), "of": len(declines)},
            "wrongly_declined": sum(1 for r in designs if r.get("declined")),
            "mean_proposals": round(sum(r["proposals"] for r in results) / max(1, len(results)), 2)}


def print_summary(s: dict, out=print) -> None:
    out(f"exam {s['set']}: designs {s['designs']['passed']} of {s['designs']['of']}, declines {s['declines']['passed']} of {s['declines']['of']}"
        f" (designs declined by mistake: {s['wrongly_declined']}; mean proposals {s['mean_proposals']})")
    for c, v in s["categories"].items():
        out(f"  {c:8s} {v['passed']:3d} of {v['of']}")


def run_exam(exam_path: Path, source: Callable[[str, list[dict]], str], out: Path, convert: Callable[[str], Answer] = json_convert,
             only: list[str] | None = None, proposals: int = 3, final: bool = False, label: str = "",
             mender: Callable[[str, list[str], str], tuple[str, list[str]] | None] | None = None) -> dict:
    """Runs an exam file. A sealed exam is refused without `final`, and every sealed run is written to runs.log in the folder
    "sealed" it lies in, with the exam's SHA-256, the commit, and what was asked of."""
    exam = load_exam(exam_path)
    folder = sealed_folder(exam_path)
    sealed = exam.get("set") == "sealed" or folder is not None
    if sealed:
        if not final:
            raise SystemExit("The sealed exam is run once, on the final model: pass --final to run it.")
        if folder is None:
            raise SystemExit('A sealed exam is run from the folder "sealed" it is kept in, where its runs are logged.')
        if is_in_repo(out):
            raise SystemExit("A sealed run's records hold the sealed requests: --out must be outside every git repository.")
        log_sealed(folder, f"START exam={sha256(exam_path)} head={git_head()} model={label or '?'} out={out}")
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for entry in exam["requests"]:
        if only and entry["id"] not in only:
            continue
        r = run_one(entry, source, convert, out, proposals, mender=mender)
        results.append(r)
        print(f"{'PASS' if r['pass'] else 'FAIL'}  {entry['id']:10s} {entry['category']:8s} proposals {r['proposals']}"
              + ("" if sealed else f"  {'; '.join(r['why'])[:160]}"), flush=True)
    s = summary(results, exam)
    (out / "summary.json").write_text(json.dumps(s, indent=1) + "\n")
    print_summary(s)
    if sealed:
        log_sealed(folder, f"END exam={sha256(exam_path)} designs={s['designs']['passed']}/{s['designs']['of']} "
                   f"declines={s['declines']['passed']}/{s['declines']['of']} " + " ".join(f"{c}={v['passed']}/{v['of']}" for c, v in s["categories"].items()))
    return s


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=Path(__file__).parent).stdout.strip()
    except OSError:
        return "?"


def is_in_repo(path: Path) -> bool:
    p = Path(path).resolve()
    while not p.exists():
        p = p.parent
    r = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True, cwd=p)
    return r.returncode == 0 and r.stdout.strip() == "true"


def sealed_folder(exam_path: Path) -> Path | None:
    """The outermost folder "sealed" around this file: one log for all that lies under it."""
    return next((p for p in reversed(Path(exam_path).resolve().parents) if p.name.lower() == SEALED), None)


def log_sealed(folder: Path, line: str) -> None:
    with open(folder / "runs.log", "a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")


# ---- sources
def url_source(base: str, model: str = "", system: str = "", temperature: float = 0.2, max_tokens: int = 4000,
               timeout: float = 600.0, key: str = "") -> Callable[[str, list[dict]], str]:
    """An OpenAI-compatible chat endpoint (llama.cpp's llama-server: http://127.0.0.1:8080/v1). The conversation is the request, and
    for each earlier proposal the model's own answer and FORGE's feedback."""
    import httpx

    def source(request: str, history: list[dict]) -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": request}]
        for h in history:
            msgs += [{"role": "assistant", "content": h["answer"]}, {"role": "user", "content": h["feedback"] or ""}]
        body: dict = {"messages": msgs, "temperature": temperature, "max_tokens": max_tokens, "stream": False}
        if model:
            body["model"] = model
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        r = httpx.post(base.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=timeout)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"] or ""
    return source


def cmd_source(cmd: str) -> Callable[[str, list[dict]], str]:
    """A command: {"request": .., "history": [{"answer", "feedback"}]} as JSON on stdin, the answer text on stdout."""
    def source(request: str, history: list[dict]) -> str:
        r = subprocess.run(cmd, shell=True, input=json.dumps({"request": request, "history": history}), capture_output=True, text=True, timeout=1800)
        if r.returncode:
            raise RuntimeError(f"{cmd!r} exited {r.returncode}: {r.stderr[-300:]}")
        return r.stdout
    return source


def func(spec: str) -> Callable:
    import importlib

    mod, name = spec.split(":")
    return getattr(importlib.import_module(mod), name)


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(prog="ownmodel_exam")
    sub = a.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("exam", type=Path)
    r.add_argument("--out", type=Path, required=True)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--url", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8080/v1")
    g.add_argument("--source-func", help="module:function (request, history) -> answer text")
    g.add_argument("--source-cmd", help="a command: JSON on stdin, answer text on stdout")
    r.add_argument("--convert", help="module:function answer text -> Answer (default: plain JSON)")
    r.add_argument("--system", type=Path, help="system prompt file, for --url")
    r.add_argument("--model", default="")
    r.add_argument("--temperature", type=float, default=0.2)
    r.add_argument("--max-tokens", type=int, default=4000)
    r.add_argument("--proposals", type=int, default=3)
    r.add_argument("--only", default="")
    r.add_argument("--final", action="store_true", help="required for the sealed exam")
    r.add_argument("--label", default="", help="what is being run, for the sealed log")
    r.add_argument("--mend", default="", help="module:function (text, problems, request) -> (corrected text, sentences) | None; FORGE's own "
                                              "ordinary code that corrects small slips, as the site does (forge.bench.ownmodel_source:mender)")
    c = sub.add_parser("grade-refs")
    c.add_argument("exam", type=Path)
    c.add_argument("refs", type=Path)
    c.add_argument("--only", default="")
    o = a.parse_args(argv)
    if o.cmd == "grade-refs":
        exam, refs = load_exam(o.exam), json.loads(o.refs.read_text())
        bad = 0
        for e in exam["requests"]:
            if o.only and e["id"] not in o.only.split(","):
                continue
            ref = refs[e["id"]]
            ans = Answer("decline", reason=ref["cannot"]) if "cannot" in ref else Answer("spec", spec=ref)
            built, problems = build(ans.spec) if ans.kind == "spec" else (None, [])
            g = grade(e, ans, built, problems)
            bad += not g["pass"]
            print(("PASS " if g["pass"] else "FAIL ") + e["id"], "; ".join(g["why"]), flush=True)
        sys.exit(1 if bad else 0)
    source = (url_source(o.url, o.model, o.system.read_text() if o.system else "", o.temperature, o.max_tokens) if o.url
              else func(o.source_func) if o.source_func else cmd_source(o.source_cmd))
    run_exam(o.exam, source, o.out, func(o.convert) if o.convert else json_convert, [x for x in o.only.split(",") if x] or None,
             o.proposals, o.final, o.label or o.url or o.source_func or o.source_cmd or "", func(o.mend) if o.mend else None)


if __name__ == "__main__":
    # run the imported module, not this copy of it: the converter makes its answers with the imported one's Answer
    from forge.bench import ownmodel_exam
    ownmodel_exam.main()
