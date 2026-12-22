"""One dimensioned sheet per made part, after the assembly sheets in drawing.pdf (sheets.py).

Each sheet has the views its part needs, at one standard scale; overall dimensions and the steps
between its flat faces; every round hole and bore, numbered on a view and listed with its diameter,
depth, position from a datum and what it is for; the round outsides of a turned part, lettered; what
the design's own parameters say; material, mass, quantity.

Where the numbers come from: diameters, depths, positions and steps are read from the faces of the
solid that goes into the part's STEP and STL files (after the joints cut it), through the STEP
importer's hole recognition. What a hole is for comes from the joint or mate whose axis, diameter and
place along the axis it has. Nothing depends on which template or example a part comes from.

A number on the view goes where it covers no line and no other text. When there is no such place it
is left off and the table says so. A section is drawn through a round part with something inside;
elsewhere the only hidden lines are those of blind and stepped holes.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_IN
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics

from .. import engine, importer
from ..report import ACCENT, INK, LINE, MUTED
from ..templates import TEMPLATES
from . import sheets as assembly
from .build import Assembled, Placed
from .frames import inverse
from .sheets import AXES, BLOCK, DIM_COLOR, M, SCALES, _Doc, _bounds, _lines, _polylines, _split, _title_block, printable

PARTS_BUDGET = 0.8        # of sheets.DRAWING_BUDGET_S: after that no further part is projected; its sheet then has its tables only
PART_SCALES = (0.1, 0.2, 0.25, 1 / 3, 0.4, 0.5, 2 / 3, *(n for n in SCALES if n >= 1))   # 1:n; small parts are enlarged
TOL = 0.02                # mm: two axes are one line, two diameters are equal
HATCH = HexColor("#9ca3af")
XYZ = np.eye(3)
R_TAG = 6.5               # radius of a numbered tag, points


def num(v: float, places: int = 3) -> str:
    t = f"{v + 1e-9:.{places}f}".rstrip("0").rstrip(".")   # 75.625 is 75.625 here, not 75.62 beside 28.38
    return "0" if t == "-0" else t


# ------------------------------------------------------------------------------------ measuring
@dataclass(eq=False)
class Round:
    """A round hole, or a round outside or recess, of one solid, in the part's own coordinates."""
    d: float
    axis: np.ndarray                   # unit, pointing up its own main axis
    foot: np.ndarray                   # the point of the axis line nearest the origin
    s0: float                          # where it starts and ends along the axis
    s1: float
    ends: tuple[str, str] = ("", "")   # holes: "open", "shoulder" (goes on narrower) or "closed"
    flats: list[dict] = field(default_factory=list)   # [{normal, distance, s0, s1}]
    inside: bool = True                # its wall faces inward
    use: str = ""
    order: int = 999
    tag: str = ""
    marked: bool = True
    wall: float = 0.0                  # it opens into a bore it crosses: the wall there, on its own axis
    out: int = 0                       # and which way along its axis leads out of the bore

    @property
    def k(self) -> int | None:
        """The coordinate axis it runs along, or None when it is tilted."""
        k = int(np.abs(self.axis).argmax())
        return k if abs(self.axis[k]) > 1 - 1e-9 else None

    @property
    def through(self) -> bool:
        return self.ends == ("open", "open")

    def at(self, s: float) -> np.ndarray:
        return self.foot + self.axis * s

    @property
    def size(self) -> str:
        t = f"Ø{num(self.d)}"
        if len(self.flats) == 1:
            t += f", {num(self.d / 2 + self.flats[0]['distance'])} across its flat"
        elif len(self.flats) == 2 and self.flats[0]["normal"] @ self.flats[1]["normal"] < -0.999:
            t += f", {num(sum(f['distance'] for f in self.flats))} across its flats"
        return t

    @property
    def depth(self) -> str:
        """"through", or how deep from which side, or through which wall of a bore and which way."""
        if self.wall:
            return f"through {num(self.wall)} wall toward {_toward(self.axis * self.out)}"
        if self.through:
            return "through"
        t = f"{num(self.s1 - self.s0)} deep"
        if "open" in self.ends and self.k is not None:
            t += f" from {'+' if self.ends[1] == 'open' else '-'}{'XYZ'[self.k]}"
        return t


def _toward(d: np.ndarray) -> str:
    """"+Y"; "30° from +X to +Y" for a direction between two axes; its X, Y and Z for any other."""
    on = [i for i in range(3) if abs(d[i]) > 1e-6]
    names = [f"{'+' if d[i] > 0 else '-'}{'XYZ'[i]}" for i in on]
    if len(on) == 2:
        return f"{num(math.degrees(math.atan2(abs(d[on[1]]), abs(d[on[0]]))))}° from {names[0]} to {names[1]}"
    return names[0] if len(on) == 1 else "(" + ", ".join(num(v) for v in d) + ")"


def _walls(holes: list[Round], recesses: list[Round]) -> None:
    """Find the holes that go from outside into a bore they cross (a set screw's) or into a ring-shaped
    recess (the way in through a wheel's rim): `wall` and `out`."""
    for h in (h for h in holes if h.through):
        for o in holes + recesses:
            n = np.cross(h.axis, o.axis)
            if o is h or o.d < h.d or np.linalg.norm(n) < 0.999 or (e := abs(float((h.foot - o.foot) @ n))) >= o.d / 2:
                continue
            mid, at = float((o.foot - h.foot) @ h.axis), float((h.foot - o.foot) @ o.axis)
            inner = [w for w, s in ((1, h.s0), (-1, h.s1)) if 0 < w * (s - mid) < o.d / 2 + TOL]   # an end inside the bore
            if len(inner) != 1 or not o.s0 < at < o.s1:
                continue
            reach = min([math.sqrt(o.d ** 2 / 4 - e ** 2)] + [f["distance"] for f in o.flats if f["normal"] @ h.axis * inner[0] < -0.999])
            wall = (h.s1 - mid if inner[0] > 0 else mid - h.s0) - reach
            if wall > TOL:       # a hub's hole lies wholly inside the recess round it, and does not cross that wall
                h.out, h.wall = inner[0], wall


def _flats(planes: list[tuple], r: Round) -> list[dict]:
    """Flat faces that cut into a cylinder along its axis: a D-shaft's flat, a D-bore's."""
    out = []
    for n, c, face in planes:
        if abs(n @ r.axis) > 1e-6:
            continue
        off = c - r.foot - r.axis * float((c - r.foot) @ r.axis)
        dist = float(n @ off) * (-1 if r.inside else 1)
        if not 0 < dist < r.d / 2 - 1e-3 or np.linalg.norm(off) > r.d / 2:
            continue
        s = np.array([v.toTuple() for v in face.Vertices()]) @ r.axis
        if len(s) and s.min() > r.s0 - TOL and s.max() < r.s1 + TOL:
            out.append({"normal": n, "distance": dist, "s0": float(s.min()), "s1": float(s.max())})
    return out


def _span(c: dict) -> tuple[float, float]:
    """Where a cylindrical face starts and ends along its axis. The kernel's own limits are a few µm
    wide of a curved end, where a hole comes out through a round side: that edge is sampled."""
    edges = c["face"].Edges()
    if all(e.geomType() in ("LINE", "CIRCLE") for e in edges):
        return c["s0"], c["s1"]
    s = np.array([p.toTuple() for e in edges for p in e.positions(np.linspace(0, 1, 361).tolist())]) @ c["axis"]
    return float(s.min()), float(s.max())


def measure(shape: cq.Shape) -> tuple[list[Round], list[Round], list[dict]]:
    """(holes, round outsides and ring-shaped recesses, flat faces) of a solid."""
    cyls, planes = importer._faces(shape)
    # a gear's tooth tips and roots are many short arcs of one cylinder: not a round outside
    feats = importer._merge([c for c in cyls if c["hole"] or c["span"] > 1.5], least=math.pi + 0.1)
    sides = [(np.array(f.normalAt().toTuple()), np.array(f.Center().toTuple()), f) for f in shape.Faces() if f.geomType() == "PLANE"]
    where = BRepClass3d_SolidClassifier(shape.wrapped)

    def solid(p: np.ndarray) -> bool:
        where.Perform(gp_Pnt(*map(float, p)), 1e-6)
        return where.State() == TopAbs_IN

    def beyond(r: Round, way: int, off) -> bool:
        """Material just past an end of the hole, `off` its axis. The near probes find a floor down to 0.001 mm."""
        return any(solid(r.at(r.s1 + x if way > 0 else r.s0 - x) + off) for x in (0.0005, 0.005, 0.05))

    def ring(m: dict) -> bool:
        """Material stands inside it: a round outside on the same axis (a hub in a wheel's recess)."""
        return any(not o["hole"] and o["radius"] < m["radius"] and abs(o["axis"] @ m["axis"]) > 1 - 1e-6 and np.linalg.norm(o["foot"] - m["foot"]) < TOL
                   and min(o["s1"], m["s1"]) - max(o["s0"], m["s0"]) > 0.5 * (m["s1"] - m["s0"]) for o in feats)
    holes, rest = [], []
    for m in feats:
        own = [_span(c) for c in cyls if c["hole"] == m["hole"] and abs(c["radius"] - m["radius"]) < TOL and abs(c["axis"] @ m["axis"]) > 1 - 1e-6
               and np.linalg.norm(c["foot"] - m["foot"]) < TOL and m["s0"] - TOL < c["s0"] and c["s1"] < m["s1"] + TOL] if m["hole"] else []
        if own:
            m["s0"], m["s1"] = min(a for a, _ in own), max(b for _, b in own)
        r = Round(2 * m["radius"], m["axis"], m["foot"], m["s0"], m["s1"], inside=m["hole"])
        whole = m["span"] > 2 * math.pi - 0.05
        if not r.inside or ring(m) or solid(r.at((r.s0 + r.s1) / 2)):
            r.flats = [] if r.inside else _flats(sides, r)
            rest.append(r)
            continue
        u, v = importer._basis(r.axis)
        ends = []
        for way in (-1, 1):
            rim = sum(beyond(r, way, 0.485 * r.d * (math.cos(t) * u + math.sin(t) * v)) for t in np.arange(8) * math.pi / 4 + 0.2)
            ends.append("closed" if beyond(r, way, 0.0) else "shoulder" if rim > 4 else "open")
        r.ends = (ends[0], ends[1])
        r.flats = [] if whole else _flats(sides, r)
        holes.append(r)
    _walls(holes, [r for r in rest if r.inside])
    return holes, rest, planes


def uses(built: Assembled, pid: str) -> list[dict]:
    """What joints and mates put on this part: [{text, d, a, b}], a to b being where along which
    line, in the part's own coordinates (b None: anywhere on it)."""
    part, res, out = built.parts[pid], built.resolved, []
    back = inverse(part.transform)

    def add(text: str, d: float, frame: np.ndarray, z0: float, z1: float | None) -> None:
        f = back @ frame
        out.append({"text": text, "d": d, "dir": f[:3, 2], "a": f[:3, 3] + f[:3, 2] * z0,
                    "b": None if z1 is None else f[:3, 3] + f[:3, 2] * z1})

    for j, row in zip(res.spec.joints, built.joints):   # joints.plan writes one row per joint, in order
        host, iface = built.parts[j.at.split(".", 1)[0]], built.parts[j.at.split(".", 1)[0]].interfaces[j.at.split(".", 1)[1]]
        frame = np.array(row["frame"])
        if row.get("press_on"):     # a set screw: its line crosses the bore, and its thread starts at the shaft it presses on
            if row["into"] == pid and row.get("tap_drill_mm"):
                fits = [built.parts[q.split(".", 1)[0]].interfaces[q.split(".", 1)[1]] for m in built.mates
                        for me, q in ((m["a"], m["b"]), (m["b"], m["a"])) if me == row["at"] and q.split(".", 1)[0] == row["press_on"]]
                onto = "the shaft's flat" if any(f.diameter and row["seat_mm"] < f.diameter / 2 - TOL for f in fits) else "the shaft"
                add(f"Tap drill for {row['size']} set screw onto {onto}: {row['title']}",
                    row["tap_drill_mm"], frame, row["seat_mm"], row["seat_mm"] + row["wall_mm"])
                if row.get("access_hole_mm"):
                    add(f"Way in for the screw and its key: {row['title']}", row["access_hole_mm"], frame, row["access_from_mm"], row["access_to_mm"])
            continue
        if row["kind"] == "bolt":
            for s in row["stack"]:
                if s["part"] == pid:
                    add(f"Clearance for {row['size']}: {row['title']}", row["clearance_hole_mm"], frame, s["from_mm"], s["to_mm"])
            if row["into"] == pid and row.get("pilot_depth_mm"):
                add(f"Tap drill for {row['size']}: {row['title']}", row["tap_drill_mm"], frame, -row["pilot_depth_mm"], 0.0)
            continue
        for s in row["through"]:
            if s["part"] != pid:
                continue
            if "lip_mm" in s:
                size = f"Ø{num(iface.diameter)}" + (f" × {num(iface.length)}" if iface.length else "")
                add(f"Seat for {host.label} ({size})", row["opening_mm"], frame, s["from_mm"], s["to_mm"])
                if s["lip_opening_mm"]:
                    add(f"Through the lip behind the seat for {host.label}", s["lip_opening_mm"], frame, s["from_mm"] - s["lip_mm"], s["from_mm"])
            else:
                over = row["opening_mm"] - iface.diameter
                add(f"Opening for Ø{num(iface.diameter)}{f' + {num(over)}' if over > 1e-6 else ''}: {row['title']}", row["opening_mm"], frame, s["from_mm"], s["to_mm"])
    for m in built.mates:
        for me, other in ((m["a"], m["b"]), (m["b"], m["a"])):
            if me.split(".", 1)[0] != pid:
                continue
            mine, q = part.interfaces[me.split(".", 1)[1]], built.parts[other.split(".", 1)[0]]
            theirs = q.interfaces[other.split(".", 1)[1]]
            if mine.kind in ("bore", "hole") and mine.diameter and theirs.kind == "shaft" and theirs.diameter:
                add(f"Shaft fit, Ø{num(theirs.diameter)}: {q.label}", mine.diameter, part.transform @ mine.matrix(), 0.0, None)
    return out


def _assign(holes: list[Round], found: list[dict]) -> None:
    for h in holes:
        said = []
        for i, u in enumerate(found):
            off = u["a"] - h.foot
            if abs(u["d"] - h.d) > TOL or abs(u["dir"] @ h.axis) < 1 - 1e-6 or np.linalg.norm(off - h.axis * (off @ h.axis)) > TOL:
                continue
            if u["b"] is not None:
                lo, hi = sorted((float(u["a"] @ h.axis), float(u["b"] @ h.axis)))
                if min(hi, h.s1) - max(lo, h.s0) < 0.5 * min(hi - lo, h.s1 - h.s0):
                    continue
            said.append(u["text"])
            h.order = min(h.order, i)
        h.use = "; ".join(said) or "No joint or mate uses it"


def merged(texts: list[str]) -> str:
    """One text for the same hole of several identical parts: "Left/Right motor screw 1"."""
    texts = list(dict.fromkeys(texts))
    words = [re.findall(r"\w+|\W", t) for t in texts]
    if len({len(w) for w in words}) == 1:
        return "".join("/".join(dict.fromkeys(col)) for col in zip(*words))
    return " or ".join(texts)


def same_solid(a: tuple[float, np.ndarray], b: tuple[float, np.ndarray]) -> bool:
    """Two solids, each as (volume, a row per face: size and centre), have the same faces in the same
    places of their own coordinates."""
    if abs(a[0] - b[0]) > 1e-6 * a[0] or len(a[1]) != len(b[1]):
        return False
    d = np.abs(a[1][:, None] - b[1][None]).max(axis=2)
    return bool((d.min(axis=1) < 1e-3).all() and (d.min(axis=0) < 1e-3).all())


def outline(shape: cq.Shape) -> tuple[float, np.ndarray]:
    return shape.Volume(), np.array([[f.Area() ** 0.5, *f.Center().toTuple()] for f in shape.Faces()])


def groups(built: Assembled) -> list[list[str]]:
    """The made parts, one list per sheet: parts of one material with the same solid share one."""
    out: list[tuple[str, tuple, list[str]]] = []
    for p in (p for p in built.parts.values() if p.kind == "made" and not p.bought):     # a bought part has no fabrication sheet
        o = outline(p.components[0].shape)
        g = next((ids for material, q, ids in out if material == p.material and same_solid(q, o)), None)
        if g is None:
            out.append((p.material, o, [p.id]))
        else:
            g.append(p.id)
    return [ids for *_, ids in out]


# ------------------------------------------------------------------------------------ what to draw
@dataclass(eq=False)
class View:
    label: str
    right: np.ndarray
    up: np.ndarray
    slot: tuple[int, int]              # column and row, third angle: (1, 0) is right of the main view, (0, 1) above it
    width_dim: bool = False
    height_dim: bool = False
    section: bool = False
    lines: list = field(default_factory=list)
    wires: list = field(default_factory=list)      # the cut faces of a section
    bounds: list[float] = field(default_factory=list)

    @property
    def out(self) -> np.ndarray:
        return np.cross(self.right, self.up)

    def flat(self, p: np.ndarray) -> np.ndarray:
        return np.array([p @ self.right, p @ self.up])


@dataclass(eq=False)
class Sheet:
    ids: list[str]
    label: str
    holes: list[Round]
    rounds: list[Round]
    lo: np.ndarray
    hi: np.ndarray
    datum: np.ndarray
    datum_text: str
    radius: float | None               # of a round part
    k: int | None                      # its axis, or the one a flat part is seen along
    steps: dict[int, list[float]]      # per coordinate axis, the flat faces between the two ends, from the datum
    views: list[View]
    iso: list
    why: str = ""                      # no views, and why
    unplaced: list[tuple[int, float]] = field(default_factory=list)   # steps with no room for their dimension


def _ways(right: np.ndarray, up: np.ndarray) -> str:
    """"X to the right, Y up": which way the part's own axes point on the page."""
    i, j = int(np.abs(right).argmax()), int(np.abs(up).argmax())
    if abs(up[j]) < 1 - 1e-6:           # turned so that the section goes along a cross hole
        return f"{_toward(up)} up"
    return f"{'XYZ'[i]} to the {'right' if right[i] > 0 else 'left'}, {'XYZ'[j]} {'up' if up[j] > 0 else 'down'}"


def _round_axis(shape: cq.Shape, feats: list[Round], lo: np.ndarray, hi: np.ndarray) -> tuple[int, np.ndarray, float] | None:
    """(coordinate axis, a point on it, radius) when the part is round about one: no vertex lies
    further out than half its width, as a square's corners do."""
    V = np.array([v.toTuple() for v in shape.Vertices()])
    best = None
    for f in feats:
        if f.k is None or not len(V):
            continue
        a, b = (hi - lo)[[i for i in range(3) if i != f.k]]
        off = (V - f.foot) - np.outer((V - f.foot) @ f.axis, f.axis)
        R = float(np.linalg.norm(off, axis=1).max())
        if abs(a - b) <= 0.04 * max(a, b) and R <= 1.03 * max(a, b) / 2 and (best is None or R < best[2] - TOL):
            best = (f.k, f.foot, max(R, max(a, b) / 2 if R < max(a, b) / 2 - TOL else R))
    return best


def _prism_axis(holes: list[Round], rest: list[Round], planes: list[dict], size: np.ndarray) -> int | None:
    """The axis a flat part is seen along: every hole runs along it and every flat face of any size
    is square to it or along it, so a face view and an edge view show everything."""
    total = sum(p["area"] for p in planes)

    def levels(k: int) -> int:   # an L-section has a step along every axis but its own
        return len({round(float(p["point"][k]), 2) for p in planes if abs(p["normal"][k]) > 0.999 and p["area"] > 0.02 * total})
    fits = [k for k in range(3) if all(r.k == k for r in holes + rest) and all(
        p["area"] < 0.02 * total or abs(p["normal"][k]) > 0.999 or abs(p["normal"][k]) < 1e-3 for p in planes)]
    return min(fits, key=lambda k: (levels(k), size[k]), default=None)


def _frame(k: int, sign: int) -> tuple[np.ndarray, np.ndarray]:
    """Page right and up for a view with the viewer on the `sign` side of axis k."""
    if k == 2:
        return sign * XYZ[0], XYZ[1]
    if k == 0:
        return sign * XYZ[1], XYZ[2]
    return -sign * XYZ[0], XYZ[2]


def plan(built: Assembled, ids: list[str], rows: list[dict] = ()) -> Sheet:
    """Measure one part and decide its views. Nothing is projected yet."""
    part = built.parts[ids[0]]
    shape = part.components[0].shape
    holes, rest, planes = measure(shape)
    _assign(holes, uses(built, ids[0]))
    if len(ids) > 1:
        texts = [[h.use] for h in holes]
        for other in ids[1:]:
            twin = [Round(h.d, h.axis, h.foot, h.s0, h.s1) for h in holes]
            _assign(twin, uses(built, other))
            for t, h in zip(texts, twin):
                t.append(h.use)
        for h, t in zip(holes, texts):
            h.use = merged(t)
    bb = engine.exact_bbox(shape)
    lo, hi = np.array([bb.xmin, bb.ymin, bb.zmin]), np.array([bb.xmax, bb.ymax, bb.zmax])
    about = _round_axis(shape, holes + rest, lo, hi)
    # the viewer's side of each axis: where most blind holes open; else the top, the right and the front (-Y)
    side = {k: int(np.sign(sum((h.ends[1] == "open") - (h.ends[0] == "open") for h in holes if h.k == k))) or (-1 if k == 1 else 1) for k in range(3)}
    datum, radius = lo.copy(), None
    if about:
        k, foot, radius = about
        across = [i for i in range(3) if i != k]
        datum[across] = foot[across]
        right, up = _frame(k, side[k])
        cross = [h.axis * (h.out or 1) for h in holes if abs(h.axis[k]) < 1e-6]
        show = cross + [f["normal"] for r in holes + rest for f in r.flats]
        if show and abs(show[0] @ up) < 0.1:      # turn it so the section goes along a cross hole (a set screw's), or shows the flat
            right, up = up, -right
        elif cross and abs(cross[0] @ up) < 1 - 1e-6:
            right, up = np.cross(cross[0], np.cross(right, up)), cross[0]
        on_axis = [r for r in holes + rest if r.inside and r.k == k and np.linalg.norm((r.foot - foot)[across]) < TOL]
        views = [View("FACE", right, up, (0, 0), height_dim=True),
                 View("SECTION A-A" if on_axis else "SIDE", -np.cross(right, up), up, (1, 0), width_dim=True, section=bool(on_axis))]
        text = f"the part's axis and its -{'XYZ'[k]} end"
    elif (k := _prism_axis(holes, rest, planes, hi - lo)) is not None:
        right, up = _frame(k, side[k])
        o = np.cross(right, up)
        views = [View("FACE", right, up, (0, 0), width_dim=True, height_dim=True),
                 View("EDGE", -o, up, (1, 0), width_dim=True), View("EDGE", right, o, (0, -1), height_dim=True)]   # one is kept: compose()
        text = "the part's lowest X, Y and Z"
    else:
        right, up = _frame(1, side[1])
        o = np.cross(right, up)
        sx = side[0] * int(round(right[0]))
        views = [View("FRONT", right, up, (0, 0), width_dim=True, height_dim=True),
                 View("TOP", right, -o, (0, 1), height_dim=True) if side[2] > 0 else View("BOTTOM", right, o, (0, -1), height_dim=True),
                 View("RIGHT", -o, up, (1, 0), width_dim=True) if sx > 0 else View("LEFT", o, up, (-1, 0), width_dim=True)]
        text = "the part's lowest X, Y and Z"
    for v in views:
        v.label += f" ({_ways(v.right, v.up)})"
        a, b = v.flat(lo), v.flat(hi)
        x0, y0, x1, y1 = *np.minimum(a, b), *np.maximum(a, b)
        if about:
            c = v.flat(datum)
            y0, y1 = c[1] - radius, c[1] + radius
            if v.slot == (0, 0):
                x0, x1 = c[0] - radius, c[0] + radius
        v.bounds = [float(t) for t in (x0, y0, x1, y1)]
    # the floor of a hole is in the hole table
    floors = [(h.k, s, math.pi * h.d ** 2 / 4) for h in holes if h.k is not None for s, e in zip((h.s0, h.s1), h.ends) if e != "open"]
    steps: dict[int, list[float]] = {}
    for k in range(3):
        a, b = (hi - lo)[[i for i in range(3) if i != k]]
        whole = math.pi * radius ** 2 if about and about[0] == k else a * b
        level: dict[float, float] = {}
        for p in planes:
            s = float(p["point"][k])
            if abs(p["normal"][k]) > 0.999 and lo[k] + 0.05 < s < hi[k] - 0.05:
                level[round(s, 3)] = level.get(round(s, 3), 0.0) + p["area"]
        for fk, s, area in floors:
            if fk == k and round(s, 3) in level:
                level[round(s, 3)] -= area
        # about a round part's axis only: across it, a step is the flat of a bore or shaft, or a tooth
        steps[k] = [s - float(lo[k]) for s, area in sorted(level.items()) if area > 0.03 * whole and (not about or about[0] == k)]
    holes.sort(key=lambda h: (h.order, -h.d, *h.foot.round(3), h.s0))
    for i, h in enumerate(holes, 1):
        h.tag = str(i)
    rounds = []
    if about:   # the round outsides and recesses along its axis, but for the one the overall size gives
        for r in sorted(rest, key=lambda r: (r.s0, -r.d)):
            if r.k == about[0] and not (abs(r.d - 2 * radius) < TOL and r.s1 - r.s0 > 0.98 * (hi - lo)[r.k]):
                r.tag = chr(ord("A") + len(rounds)) if len(rounds) < 26 else f"A{len(rounds)}"
                rounds.append(r)
    label = next((r["part"] for r in rows if len(ids) > 1 and r["ids"] == ids), merged([built.parts[i].label for i in ids]))
    return Sheet(ids, label, holes, rounds, lo, hi, datum, text, radius,
                 k if about or len(views) == 3 and views[1].label.startswith("EDGE") else None, steps, views, [])


def _wire(w: cq.Wire) -> np.ndarray:
    """A closed wire as points: corners kept, curves sampled."""
    out: list[np.ndarray] = []
    for e in w:
        n = {"LINE": 2, "CIRCLE": 181}.get(e.geomType(), 17)
        out.append(np.array([e.positionAt(t).toTuple() for t in np.linspace(0, 1, n)]))
    for i, e in enumerate(out):   # the edges come in order, not all in one direction
        if i == 0 and len(out) > 1:
            turn = min(np.linalg.norm(e[0] - out[1][j]) for j in (0, -1)) < min(np.linalg.norm(e[-1] - out[1][j]) for j in (0, -1))
        else:
            turn = i > 0 and np.linalg.norm(e[-1] - out[i - 1][-1]) < np.linalg.norm(e[0] - out[i - 1][-1])
        if turn:
            out[i] = e[::-1]
    return np.concatenate(out)


def _within(p: np.ndarray, wires: list[np.ndarray]) -> np.ndarray:
    """Which points lie inside closed outlines (inside an even number of them: in a hole)."""
    hit = np.zeros(len(p), int)
    for w in wires:
        a, b = w, np.roll(w, -1, axis=0)
        over = (a[:, 1] > p[:, 1:2]) != (b[:, 1] > p[:, 1:2])
        with np.errstate(divide="ignore", invalid="ignore"):
            x = a[:, 0] + (p[:, 1:2] - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
        hit += (over & (p[:, :1] < x)).sum(axis=1)
    return hit % 2 == 1


def face_lines(shape: cq.Shape, right: np.ndarray, up: np.ndarray) -> list | None:
    """The visible edges of a solid made only of flat faces square to the view and walls along it (a
    plate, a spur gear with its hub), seen along the walls: the outlines of the faces toward the
    viewer, less what a nearer one covers. None for any other solid. OpenCascade's hidden-line
    removal gives the same lines, but takes 2 to 5 s for a gear seen this way: its walls are edge-on."""
    out, seen = np.cross(right, up), []
    for f in shape.Faces():
        if f.geomType() == "PLANE":
            along = float(np.array(f.normalAt().toTuple()) @ out)
            if along > 1 - 1e-9:
                seen.append((float(np.array(f.Center().toTuple()) @ out),
                             [np.stack([w @ right, w @ up], axis=1) for w in map(_wire, [f.outerWire(), *f.innerWires()])]))
            if min(abs(along), 1 - abs(along)) > 1e-9:
                return None
            continue
        ad = BRepAdaptor_Surface(f.wrapped)
        for a in (0.1, 0.5, 0.9):
            for b in (0.1, 0.5, 0.9):
                q = BRepLProp_SLProps(ad, ad.FirstUParameter() * (1 - a) + ad.LastUParameter() * a, ad.FirstVParameter() * (1 - b) + ad.LastVParameter() * b, 1, 1e-6)
                if not q.IsNormalDefined() or abs(np.array([q.Normal().X(), q.Normal().Y(), q.Normal().Z()]) @ out) > 1e-6:
                    return None
    lines = []
    for z, wires in seen:
        nearer = [ws for h, ws in seen if h > z + 1e-6]
        for w in wires:
            mid, show = (w + np.roll(w, -1, axis=0)) / 2, np.ones(len(w), bool)
            for ws in nearer:
                show &= ~_within(mid, ws)
            run: list = []
            for i in range(len(w)):
                if show[i]:
                    run = run or [w[i].tolist()]
                    run.append(w[(i + 1) % len(w)].tolist())
                elif run:
                    lines.append(run)
                    run = []
            lines += [run] if run else []
    return lines


def project(sheet: Sheet, shape: cq.Shape) -> None:
    """Draw the sheet's views by hidden-line removal; a section is the view of the solid cut in half."""
    for v in sheet.views:
        s = shape
        if v.section:
            at, big = float(sheet.datum @ v.out), 4 * float(np.linalg.norm(sheet.hi - sheet.lo)) + 10
            plane = cq.Plane(origin=tuple(v.out * at + v.right * float(sheet.datum @ v.right) + v.up * float(sheet.datum @ v.up)),
                             xDir=tuple(v.right), normal=tuple(v.out))
            s = shape.cut(cq.Workplane(plane).rect(big, big).extrude(big).val())
            for f in s.Faces():
                if f.geomType() == "PLANE" and np.array(f.normalAt().toTuple()) @ v.out > 0.9999 and abs(np.array(f.Center().toTuple()) @ v.out - at) < 1e-4:
                    v.wires += [np.stack([p @ v.right, p @ v.up], axis=1) for p in map(_wire, [f.outerWire(), *f.innerWires()])]
        v.lines = (face_lines(s, v.right, v.up) if v.slot == (0, 0) else None) or _lines(s, (v.right, v.up))
    right, up = np.array(AXES["iso"])
    if any(v.out[2] < -0.5 for v in sheet.views):   # the face drawn is the underside: the picture shows it too
        up = np.cross(np.array([1, -1, -1]) / 3 ** 0.5, right)
    sheet.iso = _lines(shape, (right, up))


# ------------------------------------------------------------------------------------ placing
class Paper:
    """What is already on the drawing area, in points, so a text goes only where nothing else is."""

    def __init__(self, box: tuple[float, float, float, float]):
        self.box, self.ink, self.texts = box, [np.zeros((0, 2))], []

    def line(self, pts) -> None:
        p = np.asarray(pts, float)
        for a, b in zip(p[:-1], p[1:]):
            self.ink.append(a + (b - a) * np.linspace(0, 1, int(np.hypot(*(b - a)) / 1.5) + 2)[:, None])

    def text(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.texts.append((x0, y0, x1, y1))

    def free(self, x0: float, y0: float, x1: float, y1: float, pad: float = 1.5) -> bool:
        x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        bx0, by0, bx1, by1 = self.box
        if x0 < bx0 or y0 < by0 or x1 > bx1 or y1 > by1 or any(x0 < c and x1 > a and y0 < d and y1 > b for a, b, c, d in self.texts):
            return False
        if len(self.ink) > 1:
            self.ink = [np.concatenate(self.ink)]
        p = self.ink[0]
        return not bool(((p[:, 0] > x0) & (p[:, 0] < x1) & (p[:, 1] > y0) & (p[:, 1] < y1)).any())

    def clear_of_text(self, a: np.ndarray, b: np.ndarray) -> bool:
        p = a + (b - a) * np.linspace(0, 1, int(np.hypot(*(b - a))) + 2)[:, None]
        return not any(((p[:, 0] > x0 - 1) & (p[:, 0] < x1 + 1) & (p[:, 1] > y0 - 1) & (p[:, 1] < y1 + 1)).any() for x0, y0, x1, y1 in self.texts)


def _size(n: float) -> str:
    return f"{num(1 / n)}:1" if n < 1 else f"1:{num(n)}"


STEP = 14   # room for one step dimension


def compose(sheet: Sheet, w: float, h: float) -> tuple[list[View], dict, float, str]:
    """(the views to draw, where the lower left corner of each slot's drawing goes, points per mm,
    the scale as text): the largest standard scale at which the views and their dimensions fit."""
    options = [sheet.views]
    if len(sheet.views) == 3 and sheet.views[1].label.startswith("EDGE"):
        options = [[sheet.views[0], sheet.views[1]], [sheet.views[0], sheet.views[2]]]
    best = None
    for views in options:
        need = {}   # slot → left, bottom, right, top margins
        for v in views:
            sx, sy = _shown(sheet, views, v)
            need[v.slot] = (32 if v.height_dim else 20, 30 if v.width_dim else 20, 20 + STEP * len(sy), 32 + STEP * len(sx))
        cols, rows = sorted({v.slot[0] for v in views}), sorted({v.slot[1] for v in views})
        wide = {c: max(v.bounds[2] - v.bounds[0] for v in views if v.slot[0] == c) for c in cols}
        tall = {r: max(v.bounds[3] - v.bounds[1] for v in views if v.slot[1] == r) for r in rows}
        L, R = ({c: max(need[v.slot][i] for v in views if v.slot[0] == c) for c in cols} for i in (0, 2))
        B, T = ({r: max(need[v.slot][i] for v in views if v.slot[1] == r) for r in rows} for i in (1, 3))
        most = min((w - sum(L.values()) - sum(R.values())) / sum(wide.values()), (h - sum(B.values()) - sum(T.values())) / sum(tall.values()))
        n = next((n for n in PART_SCALES if mm / n <= most), None)
        s = mm / n if n else most
        spare_x, spare_y = w - sum(L.values()) - sum(R.values()) - s * sum(wide.values()), h - sum(B.values()) - sum(T.values()) - s * sum(tall.values())
        under = len(rows) == 1 and spare_y > 100   # one row: the space goes below it, for the picture
        at, x = {}, 0.0
        for c in cols:
            x += L[c] + spare_x / (2 * len(cols))
            y = 0.0
            for r in rows:
                y += B[r] + (spare_y if under else spare_y / (2 * len(rows)))
                at[(c, r)] = (x, y)
                y += tall[r] * s + T[r] + spare_y / (2 * len(rows))
            x += wide[c] * s + R[c] + spare_x / (2 * len(cols))
        if best is None or s > best[2] * 1.001:
            best = (views, at, s, _size(n) if n else "not to scale")
    return best


def _shown(sheet: Sheet, views: list[View], v: View) -> tuple[list[float], list[float]]:
    """The steps dimensioned on this view, along its width and its height: each axis once, on the
    first view it can be on, three at most."""
    out = []
    for d in (v.right, v.up):
        k = int(np.abs(d).argmax())
        first = next(q for q in views if any(abs(e[k]) > 0.5 for e in (q.right, q.up)))
        out.append(sheet.steps[k][:3] if first is v else [])
    return out[0], out[1]


# ------------------------------------------------------------------------------------ drawing
def _dim(c, paper: Paper, a: float, b: float, at: float, start: float, text: str, upright: bool, outside: float = -1) -> bool:
    """A dimension between a and b: along x at height `at` (upright False) or along y at x = `at`,
    with extension lines from `start`. Text on the side `outside` points to: in the middle, else past
    an end, where it covers nothing. False, and nothing drawn, when there is no such place."""
    def P(t: float, q: float) -> tuple[float, float]:
        return (q, t) if upright else (t, q)
    c.setStrokeColor(DIM_COLOR)
    c.setFillColor(DIM_COLOR)
    c.setLineWidth(0.4)
    a, b = min(a, b), max(a, b)
    half, q0 = c.stringWidth(text, "Helvetica", 8) / 2, at - 10 if outside < 0 else at + 2
    mid = next((m for m in ((a + b) / 2, b + 12 + half, a - 12 - half)
                if paper.free(*P(m - half, q0), *P(m + half, q0 + 8), 0.5)), None)
    if mid is None:
        return False
    sign = 1 if at > start else -1
    small = b - a < 11
    segs = [(P(a, start + 2 * sign), P(a, at + 2 * sign)), (P(b, start + 2 * sign), P(b, at + 2 * sign)),
            (P(a - 8, at), P(b + 8, at)) if small else (P(a, at), P(b, at))]
    for p, q in segs:
        c.line(*p, *q)
        paper.line([p, q])
    for t, way in ((a, -1 if small else 1), (b, 1 if small else -1)):
        path = c.beginPath()
        path.moveTo(*P(t, at))
        path.lineTo(*P(t + 4 * way, at + 1.4))
        path.lineTo(*P(t + 4 * way, at - 1.4))
        path.close()
        c.drawPath(path, fill=1, stroke=0)
    c.setFont("Helvetica", 8)
    if upright:
        x = at - 3 if outside < 0 else at + 9
        c.saveState()
        c.translate(x, mid)
        c.rotate(90)
        c.drawCentredString(0, 0, text)
        c.restoreState()
        paper.text(x - 7, mid - half, x + 2, mid + half)
    else:
        y = at - 9 if outside < 0 else at + 3
        c.drawCentredString(mid, y, text)
        paper.text(mid - half, y - 2, mid + half, y + 7)
    return True


def _tag(c, paper: Paper, text: str, p: np.ndarray, r: float, dot: bool) -> bool:
    """A circled number near the circle of radius r about p, joined to it by a line. False: no room."""
    rt = max(R_TAG, pdfmetrics.stringWidth(text, "Helvetica-Bold", 7.5) / 2 + 2.5)
    for gap in (5, 8, 12, 17, 23, 30, 38, 47, 57, 70, 85):
        for deg in (45, 135, 315, 225, 20, 160, 70, 110, 340, 200, 290, 250, 0, 180, 90, 270):
            d = np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg))])
            q = p + d * (r + gap + rt)
            a, b = p + d * r, q - d * rt
            if paper.free(q[0] - rt, q[1] - rt, q[0] + rt, q[1] + rt) and paper.clear_of_text(a, b):
                c.setStrokeColor(ACCENT)
                c.setFillColor(ACCENT)
                c.setLineWidth(0.6)
                c.line(*a, *b)
                if dot:
                    c.circle(*a, 1.2, stroke=0, fill=1)
                c.circle(*q, rt, stroke=1, fill=0)
                c.setFillColor(INK)
                c.setFont("Helvetica-Bold", 7.5)
                c.drawCentredString(q[0], q[1] - 2.7, text)
                paper.text(q[0] - rt, q[1] - rt, q[0] + rt, q[1] + rt)
                paper.line([a, b])
                return True
    return False


def _hatch(wires: list[np.ndarray], pitch: float) -> list[np.ndarray]:
    """45° lines inside closed outlines (a point inside an even number of them is a hole)."""
    if not wires:
        return []
    edges = np.concatenate([np.stack([w, np.roll(w, -1, axis=0)], axis=1) for w in wires])
    turn = np.array([[1, 1], [-1, 1]]) / math.sqrt(2)
    e = edges @ turn.T   # along the lines, across them
    out = []
    for y in np.arange(e[..., 1].min() + pitch / 2 + 1e-4, e[..., 1].max(), pitch):
        a, b = e[:, 0], e[:, 1]
        hit = (a[:, 1] > y) != (b[:, 1] > y)
        a, b = a[hit], b[hit]
        xs = np.sort(a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1]))
        out += [np.array([[x0, y], [x1, y]]) @ turn for x0, x1 in zip(xs[::2], xs[1::2])]
    return out


def _draw_views(c, sheet: Sheet, box: tuple[float, float, float, float]) -> str:
    """Draw the views into the box; returns the scale as text."""
    bx, by, bw, bh = box
    views, at, s, scale = compose(sheet, bw, bh)
    paper = Paper((bx + 2, by + 2, bx + bw - 2, by + bh - 2))
    org = {id(v): np.array([bx + at[v.slot][0] - v.bounds[0] * s, by + at[v.slot][1] - v.bounds[1] * s]) for v in views}

    def to(v: View, p: np.ndarray) -> np.ndarray:
        return org[id(v)] + v.flat(p) * s
    stepped = [h for h in sheet.holes if not h.through or any(o is not h and not o.through and np.linalg.norm(o.foot - h.foot) < TOL
                                                            and abs(o.axis @ h.axis) > 0.999 for o in sheet.holes)]
    for v in views:
        ox, oy = org[id(v)]
        c.setLineCap(1)
        for seg in _hatch([w * s for w in v.wires], 4.5):
            c.setStrokeColor(HATCH)
            c.setLineWidth(0.3)
            c.line(ox + seg[0][0], oy + seg[0][1], ox + seg[1][0], oy + seg[1][1])
            paper.line(seg + org[id(v)])
        _polylines(c, v.lines, ox, oy, s, 0.7)
        for pl in v.lines:
            paper.line(np.array(pl) * s + org[id(v)])
        dashes = []
        for h in stepped:
            if v.section or h.k is None or abs(v.out[h.k]) > 0.5:
                continue
            across = np.cross(v.out, h.axis)
            lo, hi = -h.d / 2, h.d / 2
            for f in h.flats:
                lo, hi = (-f["distance"] if f["normal"] @ across > 0.99 else lo), (f["distance"] if f["normal"] @ across < -0.99 else hi)
            dashes += [(h.at(h.s0) + across * q, h.at(h.s1) + across * q) for q in (lo, hi)]
            dashes += [(h.at(e) + across * lo, h.at(e) + across * hi) for e, kind in zip((h.s0, h.s1), h.ends) if kind != "open"]
        c.setStrokeColor(HATCH)
        c.setLineWidth(0.5)
        c.setDash(2, 1.5)
        for a, b in dashes:
            c.line(*to(v, a), *to(v, b))
            paper.line([to(v, a), to(v, b)])
        # centre lines
        c.setDash([6, 1.5, 1.5, 1.5])
        c.setStrokeColor(MUTED)
        c.setLineWidth(0.3)
        marks = []
        for h in sheet.holes:
            if h.k is not None and abs(v.out[h.k]) > 0.5:
                p, q = to(v, h.foot), h.d / 2 * s + 2.5
                marks += [(p - (q, 0), p + (q, 0)), (p - (0, q), p + (0, q))]
        if sheet.radius is not None and v.slot != (0, 0):
            p, q = to(v, sheet.datum), (v.bounds[0] * s + ox - 5, v.bounds[2] * s + ox + 5)
            marks.append((np.array([q[0], p[1]]), np.array([q[1], p[1]])))
        for a, b in marks:
            c.line(*a, *b)
            paper.line([a, b])
        c.setDash()
        X0, Y0, X1, Y1 = (v.bounds[0] * s + ox, v.bounds[1] * s + oy, v.bounds[2] * s + ox, v.bounds[3] * s + oy)
        if v.width_dim:
            _dim(c, paper, X0, X1, Y0 - 13, Y0, num(v.bounds[2] - v.bounds[0], 2), False)
        if v.height_dim:
            _dim(c, paper, Y0, Y1, X0 - 13, X0, ("Ø" if sheet.radius is not None else "") + num(v.bounds[3] - v.bounds[1], 2), True)
        along, upward = _shown(sheet, views, v)
        zero = to(v, sheet.lo)
        for k_dir, lv in ((v.right, along), (v.up, upward)):   # the outermost first, so a nearer one's text keeps off its lines
            for i, d in reversed(list(enumerate(lv))):
                up_ = k_dir is v.up
                z = zero[1 if up_ else 0]
                if not _dim(c, paper, z, z + d * s * k_dir.sum(), (X1 if up_ else Y1) + 8 + STEP * i, X1 if up_ else Y1, num(d), up_, 1):
                    sheet.unplaced.append((int(np.abs(k_dir).argmax()), d))
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        y = Y1 + 14 + STEP * len(along)
        wide = c.stringWidth(v.label, "Helvetica", 7)
        x = min(max((X0 + X1) / 2 - wide / 2, bx + 4), bx + bw - 4 - wide)
        c.drawString(x, y, v.label)
        paper.text(x, y - 2, x + wide, y + 6)
        if any(q.section for q in views) and not v.section:   # where the section is cut
            mid = to(v, sheet.datum)[0]
            c.setStrokeColor(INK)
            c.setFillColor(INK)
            c.setFont("Helvetica-Bold", 8)
            c.setLineWidth(0.9)
            for y0, way in ((Y1 + 1, 1), (Y0 - 1, -1)):
                c.line(mid, y0, mid, y0 + 8 * way)
                paper.line([(mid, y0), (mid, y0 + 8 * way)])
                ty = y0 + 8 * way - (6 if way > 0 else 0)
                c.drawString(mid + 4, ty, "A")
                paper.text(mid + 4, ty - 2, mid + 10, ty + 6)
        # the datum
        p = to(v, sheet.datum)
        c.setStrokeColor(ACCENT)
        c.setFillColor(ACCENT)
        c.setLineWidth(0.8)
        c.circle(*p, 3, stroke=1, fill=0)
        c.circle(*p, 1, stroke=0, fill=1)
        t = np.linspace(0, 2 * math.pi, 13)
        paper.line(np.stack([p[0] + 3 * np.cos(t), p[1] + 3 * np.sin(t)], axis=1))

    for h in sheet.holes:   # on a view that shows its open end; else where its hidden lines or the section show it
        facing = [v for v in views if not v.section and abs(v.out @ h.axis) > 1 - 1e-6 and (h.ends[1 if v.out @ h.axis > 0 else 0] == "open")]
        beside = [v for v in views if v not in facing and (v.section and abs(v.out @ (h.foot - sheet.datum)) < TOL or not v.section and h in stepped)
                  and abs(v.out @ h.axis) < 1e-6]
        h.marked = any(_tag(c, paper, h.tag, to(v, h.foot), h.d / 2 * s, False) for v in facing) \
            or any(_tag(c, paper, h.tag, to(v, h.at((h.s0 + h.s1) / 2)), 0.0, True) for v in beside)
    for r in sheet.rounds:
        v = views[-1]
        tops = []
        for sign, f in ((a, b) for a in (1, -1) for b in (0.5, 0.3, 0.7)):
            at_s = r.s0 + f * (r.s1 - r.s0)
            reach = min([q["distance"] for q in r.flats if sign * q["normal"] @ v.up > 0.99 and q["s0"] < at_s < q["s1"]], default=r.d / 2)
            tops.append(to(v, r.at(at_s) + sign * v.up * reach))
        r.marked = any(_tag(c, paper, r.tag, p, 0.0, True) for p in tops)

    # a picture of the part, in an empty place outside the views
    for v in views:
        paper.text(v.bounds[0] * s + org[id(v)][0], v.bounds[1] * s + org[id(v)][1], v.bounds[2] * s + org[id(v)][0], v.bounds[3] * s + org[id(v)][1])
    x0, y0, x1, y1 = _bounds(sheet.iso)
    iw, ih = x1 - x0, y1 - y0
    best = None
    for frac in (0.46, 0.4, 0.34, 0.28, 0.23, 0.18):
        k = min(bw * frac / iw, bh * frac / ih, s * 1.0)
        w, h = iw * k, ih * k
        for X in np.linspace(bx + bw - max(w, 54) - 12, bx + 12, 14):
            for Y in np.linspace(by + 12, by + bh - h - 22, 14):
                if paper.free(X, Y, X + max(w, 54), Y + h + 10, 7):
                    best = (X, Y, k, h)
                    break
            if best:
                break
        if best:
            break
    if best:
        X, Y, k, h = best
        _polylines(c, sheet.iso, X - x0 * k, Y - y0 * k, k, 0.45)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(X, Y + h + 4, "NOT TO SCALE")
    return scale


# ------------------------------------------------------------------------------------ the tables
def _position(sheet: Sheet, h: Round) -> list[str]:
    """X, Y, Z from the datum; "-" along the hole's own axis. A tilted hole: the middle of its axis,
    but one square to a round part's axis and through it needs only its place along that axis."""
    p = h.at((h.s0 + h.s1) / 2) - sheet.datum
    if sheet.radius and h.k is None and abs(h.axis[sheet.k]) < 1e-6 and abs(np.cross(p, h.axis)[sheet.k]) < TOL:
        return [num(round(float(p[k]), 4) + 0.0) if k == sheet.k else "-" for k in range(3)]
    return ["-" if k == h.k else num(round(float(p[k]), 4) + 0.0) for k in range(3)]


def made_by(built: Assembled, part: Placed) -> list[str]:
    """What the part's own parameters say, from its template's feature list."""
    sp = built.resolved.spec.part(part.id)
    tpl = TEMPLATES[sp.template]
    names = {p.name for p in tpl.params}
    vals = {k: v for k, v in built.resolved.values[part.id].items() if k in names}
    if getattr(tpl, "supports_features", False):
        nodes = tpl.feature_tree_features(vals, tpl.parse_features(built.resolved.features[part.id])[0])
    else:
        nodes = tpl.feature_tree(vals)
    return [(f"{n.name}: {n.detail}" if n.detail else n.name).replace("_", " ") for n in nodes if n.enabled]


def _column(built: Assembled, sheet: Sheet, rows: list[dict], w: float) -> list[tuple[float, list[tuple]]]:
    """The right-hand column as blocks that are never split: (height, [(dx, dy, font, size, color, text)])."""
    part = built.parts[sheet.ids[0]]
    mine = [r for r in rows if set(r["ids"]) & set(sheet.ids)]
    out: list[tuple[float, list[tuple]]] = []

    def para(text: str, size: float = 8, font: str = "Helvetica", color=INK, before: float = 0, x: float = 0) -> None:
        lines = _split(printable(text), font, size, w - x)
        out.append((before + len(lines) * (size + 1.6), [(x, before + (i + 1) * (size + 1.6) - 1.6, font, size, color, t) for i, t in enumerate(lines)]))
    para(sheet.label, 12, "Helvetica-Bold")
    n = len(sheet.ids)
    para(f"{n} off ({', '.join(sheet.ids)}) · item{'s' if len(mine) > 1 else ''} {', '.join(str(r['item']) for r in mine)} in the parts list", before=2)
    para(f"{mine[0]['material']}, {mine[0]['process']} · {mine[0]['mass_g']:.1f} g{' each' if n > 1 else ''} (volume × density)")
    size = sheet.hi - sheet.lo
    para(f"Size Ø{num(2 * sheet.radius, 2)} × {num(size[sheet.k], 2)} mm" if sheet.radius else "Size " + " × ".join(num(v, 2) for v in size) + " mm (X × Y × Z)")
    if len(part.components) > 1:
        para(f"This sheet covers its first solid only ({part.components[0].name}), of {len(part.components)}.")
    if sheet.holes:
        para("Holes and bores, measured on the solid, mm", 8.5, "Helvetica-Bold", before=8)
        para(f"X, Y, Z from the datum (ringed dot): {sheet.datum_text}.", 7.5, color=MUTED)
        cols = [0, 20, w - 102, w - 68, w - 34]
        out.append((11, [(x, 9, "Helvetica-Bold", 7.5, MUTED, t) for x, t in zip(cols, ("No.", "Size and depth", "X", "Y", "Z"))]))
    for h in sheet.holes:
        size = _split(printable(f"{h.size}, {h.depth}"), "Helvetica-Bold", 8, w - 126)
        cells = [(0, 10, "Helvetica-Bold", 8, INK, h.tag), *((x, 10, "Helvetica", 8, INK, t) for x, t in zip(cols[2:], _position(sheet, h)))]
        cells += [(20, 10 + 9.6 * i, "Helvetica-Bold", 8, INK, t) for i, t in enumerate(size)]
        use = h.use + ("" if h.marked else ". Not numbered on a view")
        y = 10 + 9.6 * (len(size) - 1)
        for t in _split(printable(use), "Helvetica", 7.5, w - 20):
            y += 9.1
            cells.append((20, y, "Helvetica", 7.5, INK, t))
        out.append((y + 3, [("rule",), *cells]))
    if sheet.rounds:
        k = "XYZ"[sheet.k]
        para("Round outsides and recesses", 8.5, "Helvetica-Bold", before=8)
        for r in sheet.rounds:
            z = float(sheet.lo[sheet.k])
            text = f"{r.size}{' recess' if r.inside else ''}, {k} {num(r.s0 - z)} to {num(r.s1 - z)}"
            text += "".join(f"; flat {k} {num(f['s0'] - z)} to {num(f['s1'] - z)}" for f in r.flats if f["s1"] - f["s0"] < r.s1 - r.s0 - TOL)
            para(text + ("" if r.marked else ". Not lettered on a view: no clear space"), x=20)
            height, cells = out[-1]
            out[-1] = (height, [(0, cells[0][1], "Helvetica-Bold", 8, INK, r.tag), *cells])
    more = {k: lv[0 if sheet.why else 3:] + [d for q, d in sheet.unplaced if q == k] for k, lv in sheet.steps.items()}
    left = [f"{'XYZ'[k]} {', '.join(num(v) for v in sorted(lv))}" for k, lv in more.items() if lv]
    if left:
        para(("Steps" if sheet.why else "More steps") + " between flat faces, from the datum: " + "; ".join(left), before=6)
    para("Design parameters (nominal, not measured)", 8.5, "Helvetica-Bold", before=8)
    for t in made_by(built, part):
        para(t, 7.5)
    return out


def pages(doc: _Doc, built: Assembled, rows: list[dict], validation_md: str, sheet: Sheet) -> None:
    c, name = doc.c, built.resolved.spec.name
    title = f"{name} · part drawing · {sheet.label}"
    W, top = doc.page(landscape(A4), title)
    low = M + BLOCK + 8
    bw = (W - 2 * M) * 0.645
    c.setStrokeColor(LINE)
    c.setLineWidth(1)
    c.rect(M, low, bw, top - low)
    if sheet.why:
        c.setFillColor(INK)
        c.setFont("Helvetica", 9)
        for i, t in enumerate(_split(printable(f"No views: {sheet.why}"), "Helvetica", 9, bw - 40)):
            c.drawString(M + 20, top - 30 - 12 * i, t)
        note = "no views"
    else:
        note = f"third-angle projection · views {_draw_views(c, sheet, (M, low, bw, top - low))} on A4 · dimensions in mm"
    _title_block(doc, built, rows, validation_md, note, M, W - 2 * M, sheet.label)
    x, y = M + bw + 12, top
    w, more = W - M - x, False
    for height, cells in _column(built, sheet, rows, w):
        if y - height < low:
            if more and x + 2 * w + 20 <= W - M:
                x, y = x + w + 20, top
            else:
                W, y = doc.page(landscape(A4), title + " (continued)")
                _title_block(doc, built, rows, validation_md, "tables, continued: size and depth, X, Y, Z", M, W - 2 * M, sheet.label)
                x, more = M, True
        for cell in cells:
            if cell == ("rule",):
                c.setStrokeColor(LINE)
                c.setLineWidth(0.5)
                c.line(x, y, x + w, y)
                continue
            dx, dy, font, size, color, text = cell
            c.setFillColor(color)
            c.setFont(font, size)
            c.drawString(x + dx, y - dy, text)
        y -= height


def part_sheets(built: Assembled, rows: list[dict]) -> list[Sheet]:
    """Every made part measured and projected, one sheet for identical ones. A part that can't be
    projected in time, or at all, keeps its tables, and `why` says so."""
    budget = PARTS_BUDGET * assembly.DRAWING_BUDGET_S
    deadline, out = time.monotonic() + budget, []
    for ids in groups(built):
        part = built.parts[ids[0]]
        sheet = plan(built, ids, rows)
        if part.components[0].display_shape is not None:
            sheet.why = "this part has modelled threads, which take minutes to project."
        elif time.monotonic() > deadline:
            sheet.why = f"projecting the parts of this system takes longer than the {budget:.0f} s allowed for it."
        else:
            try:
                project(sheet, part.components[0].shape)
            except Exception as e:  # noqa: BLE001  a kernel error in a projection is no reason to lose the package
                sheet.why = f"the projection failed ({type(e).__name__})."
        out.append(sheet)
    return out
