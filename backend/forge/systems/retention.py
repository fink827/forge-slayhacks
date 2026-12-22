"""Axial retention: what stops a shaft, a bearing, a gear or a wheel from sliding along its axis.

Nobody lists who holds whom. Parts that screws tie together move as one body. For two bodies and
one direction, the flat faces that look along the direction on the first are compared with the
flat faces that look back on the second: where two of them overlap, seen along the axis, the
first body can slide no further than the distance between them.

A body that runs into another pushes it along, so being stopped by a loose part is not being held.
The travel reported is the shortest chain of such gaps that ends at the grounded part (or something
screwed to it): shaft → gear → front bearing → front plate, 0 + 0.2 + 0 mm.

Only flat faces square to the axis count. A stop by a cone, a ball or a rounded edge is missed, which
can report a held part as free but never a free part as held. Friction in a fit, press fits and glue
never count.

A set screw is the one hold that is not a stop. Where its tip is measured to touch the shaft and enough
of its thread is in the hub, the two are clamped, and the result says so ("clamped", not "stopped"):
it is friction under a tightened screw, whose strength is not calculated. Whichever acts after the shorter
travel is reported, a real stop when both act at once.
"""
from __future__ import annotations

import heapq
import re
from typing import Any

import cadquery as cq
import numpy as np

from .. import engine

TRAVEL = 2.0        # mm: a part that can slide further than this before it is stopped counts as free
LOOK = 25.0         # mm: how far ahead a stop is looked for, so a far one can be named
MIN_AREA = 0.5      # mm² of face against face that counts as a stop
TOUCH = 1e-4        # mm: two faces this far "past" each other are touching
SQUARE = 1 - 1e-9   # cosine between a face's normal and the axis
ROUND = {"shaft", "bore", "hole"}


def bodies(parts: dict, joints: list[dict]) -> dict[str, str]:
    """part id → the body it moves with (named by one of its parts): a screw ties together
    everything it passes through or threads into, when its joint holds on the finished parts (`ok`)."""
    root = {pid: pid for pid in parts}

    def find(a: str) -> str:
        while root[a] != a:
            a = root[a]
        return a

    for r in joints:
        if r["kind"] != "bolt" or not r.get("screw_id") or not r.get("ok", True):
            continue
        # the thread is in `into`, or in the tapped hardware the joint is at; with `into`, `at` only says where
        tied = [r["screw_id"], r.get("into") or r["at"].split(".", 1)[0], *(s["part"] for s in r["stack"])]
        for t in tied[1:]:
            root[find(t)] = find(tied[0])
    return {pid: find(pid) for pid in parts}


def press(parts: dict, joints: list[dict]) -> None:
    """Measure, on the solids, where each set screw's tip is: `tip_gap_mm` to the part it should press
    on, `tip_on_flat_mm2` of the tip lying on a flat face of it (0 on a round shaft, which it touches
    along a line), and `pressed`: it touches, and enough of its thread is in the hub."""
    for r in joints:
        if not r.get("press_on") or not r.get("screw_id"):
            continue
        screw, onto = parts[r["screw_id"]], parts[r["press_on"]]
        d = -screw.transform[:3, 2]                       # the way the tip points
        tip = max(_flats(screw, d)[0], key=lambda f: f[0])
        # only what lies straight ahead of the tip can stop it: a touch on the screw's side presses on nothing
        path = cq.Solid.extrudeLinear(tip[1].outerWire(), [], cq.Vector(*(LOOK * d)))
        ahead = [x for c in onto.world if (x := path.intersect(c.shape)).Solids()]
        r["tip_gap_mm"] = min((float(tip[1].distance(x)) for x in ahead), default=None)
        r["tip_on_flat_mm2"] = sum(_area(tip[1], tip[2], f, box, (s - tip[0]) * d)
                                   for s, f, box in _flats(onto, d)[1] if abs(s - tip[0]) <= TOUCH)
        touches = r["tip_gap_mm"] is not None and r["tip_gap_mm"] <= TOUCH
        if not touches:
            r["ok"] = False
            r["notes"].append(f"{r['press_on']} is not in front of its tip" if r["tip_gap_mm"] is None else
                              f"its tip is {r['tip_gap_mm']:.2f} mm short of {r['press_on']}")
        r["pressed"] = touches and r["meets_minimum"]


def _clamped(graph: dict, body: dict[str, str], joints: list[dict]) -> dict:
    """The same graph, with the two bodies of every set screw that presses holding each other."""
    out = {b: dict(to) for b, to in graph.items()}
    for r in joints:
        a, b = (body.get(r.get(k)) for k in ("into", "press_on"))
        if r.get("pressed") and a != b:
            hold = {"gap_mm": 0.0, "by": r["screw_id"], "area_mm2": r["tip_on_flat_mm2"]}
            out[a][b], out[b][a] = hold, hold
    return out


def _flats(part, d: np.ndarray) -> tuple[list[tuple], list[tuple]]:
    """The part's flat faces square to d: (those that look along d, those that look back), each
    (position along d, face, its exact box)."""
    ahead, back = [], []
    for c in part.world:
        for f in c.shape.Faces():
            if f.geomType() != "PLANE":
                continue
            n = f.normalAt()
            cos = float(np.dot((n.x, n.y, n.z), d))
            if abs(cos) < SQUARE:
                continue
            p = f.Center()
            (ahead if cos > 0 else back).append((float(np.dot((p.x, p.y, p.z), d)), f, engine.exact_bbox(f)))
    return ahead, back


def face_contact(one, two) -> float:
    """Area (mm²) that the faces named by two interfaces, each (placed part, interface), share on the finished solids."""
    found = []
    d = (one[0].transform @ one[1].matrix())[:3, 2]
    for (part, iface), way in ((one, 1), (two, -1)):
        f = part.transform @ iface.matrix()
        at, probe = float(f[:3, 3] @ d), (f @ [*iface.probe, 0, 1])[:3]
        own = []
        for face in part.world_of(iface).shape.Faces():
            if face.geomType() != "PLANE":
                continue
            n, c = face.normalAt(), face.Center()
            if way * float(np.dot((n.x, n.y, n.z), d)) > SQUARE and abs(float(np.dot((c.x, c.y, c.z), d)) - at) <= 1e-3:
                own.append(face)
        if iface.meta.get("one_face"):      # the plane has other faces too (a wheel's rim beside its hub)
            own = [x for x in own if x.distance(cq.Vertex.makeVertex(*map(float, probe))) < 1e-3]
        found.append([(x, engine.exact_bbox(x)) for x in own])
    return sum(_area(a, ba, b, bb, np.zeros(3)) for a, ba in found[0] for b, bb in found[1])


def _area(fa, ba, fb, bb, shift: np.ndarray) -> float:
    """Area the two faces share once the first is moved by `shift` into the second's plane."""
    for k, name in enumerate("xyz"):
        lo, hi = f"{name}min", f"{name}max"
        if getattr(ba, hi) + shift[k] < getattr(bb, lo) - 1e-6 or getattr(bb, hi) < getattr(ba, lo) + shift[k] - 1e-6:
            return 0.0
    common = fa.translate(tuple(float(v) for v in shift)).intersect(fb)
    return float(sum(f.Area() for f in common.Faces()))


def stops(flats: dict, body: dict[str, str], fixed: str, d: np.ndarray) -> dict[str, dict[str, dict]]:
    """For every body but the fixed one, the bodies it runs into when it slides along the unit vector d:
    {body: {other: {gap_mm, by (the part met), area_mm2}}}, the nearest stop of each. `flats` is
    part id → _flats(part, d)."""
    out: dict[str, dict[str, dict]] = {b: {} for b in dict.fromkeys(body.values())}   # in a fixed order
    for a, (ahead, _) in flats.items():
        if body[a] == fixed:
            continue
        for b, (_, back) in flats.items():
            if body[a] == body[b]:
                continue
            best = out[body[a]].get(body[b])
            for sa, fa, ba in ahead:
                for sb, fb, bb in back:
                    gap = sb - sa
                    if gap < -TOUCH or gap > LOOK or (best and gap >= best["gap_mm"]):
                        continue
                    area = _area(fa, ba, fb, bb, gap * d)
                    if area >= MIN_AREA:
                        best = {"gap_mm": max(gap, 0.0), "by": b, "area_mm2": area}
            if best:
                out[body[a]][body[b]] = best
    return out


def _reversed(flats: dict) -> dict:
    """The same faces for the opposite direction."""
    return {pid: tuple([(-s, f, box) for s, f, box in side] for side in (back, ahead)) for pid, (ahead, back) in flats.items()}


def chain(graph: dict[str, dict[str, dict]], start: str, fixed: str) -> tuple[float, list[str]] | None:
    """How far `start` slides before the fixed body stops it, pushing loose bodies ahead of it, and
    the parts in the chain, nearest first. None when nothing ties it back to the fixed body."""
    queue: list[tuple[float, str, list[str]]] = [(0.0, start, [])]
    done: set[str] = set()
    while queue:
        travel, b, via = heapq.heappop(queue)
        if b == fixed:
            return travel, via
        if b in done:
            continue
        done.add(b)
        for other, s in graph[b].items():
            if other not in done:
                heapq.heappush(queue, (travel + s["gap_mm"], other, [*via, s["by"]]))
    return None


def _centre(p) -> np.ndarray:
    v = np.array([c.shape.Volume() for c in p.world])
    pts = np.array([[c.shape.Center().x, c.shape.Center().y, c.shape.Center().z] for c in p.world])
    return (pts * v[:, None]).sum(axis=0) / v.sum()


def _way(apart: np.ndarray, host, d: np.ndarray) -> str:
    s = float(apart @ d)
    k = int(np.argmax(np.abs(d)))
    way = f"{'+' if d[k] > 0 else '−'}{'xyz'[k]}" if abs(d[k]) > 0.999 else "(%.2f, %.2f, %.2f)" % tuple(d)
    return f"{'away from' if s > 0 else 'toward'} {host.id} ({way})" if abs(s) > 0.5 else f"along {way}"


def measure(spec, parts: dict, joints: list[dict]) -> list[dict]:
    """One row per part that sits on an axis (in a shaft-in-bore mate, or in the seat or opening of
    a pass joint) and is not screwed to the grounded part: {part, on, ways: [{way, direction, held,
    travel_mm, by: [part ids], clamped: is a set screw's grip part of it}, the other way]}."""
    body = bodies(parts, joints)
    fixed = body[spec.ground or spec.parts[0].id]
    seen: set[str] = set()
    rows: list[tuple[Any, Any, np.ndarray]] = []

    def add(pid: str, host: str, axis: np.ndarray) -> None:
        if body[pid] != fixed and body[pid] not in seen:
            seen.add(body[pid])
            rows.append((parts[pid], parts[host], axis))

    def frame(ref: str):
        pid, name = ref.split(".", 1)
        return pid, parts[pid].interfaces[name], (parts[pid].transform @ parts[pid].interfaces[name].matrix())[:3, 2]

    for m in spec.mates:
        (pa, ia, z), (pb, ib, _) = frame(m.a), frame(m.b)
        if m.kind == "align" and ia.kind in ROUND and ib.kind in ROUND and "shaft" in (ia.kind, ib.kind):
            add(pb, pa, z)
            add(pa, pb, z)
    for j in spec.joints:
        if j.kind == "pass":
            pid, _, z = frame(j.at)
            add(pid, j.through[0], z)

    graphs: dict[tuple, dict] = {}
    out = []
    for part, host, axis in rows:
        ways = []
        apart = _centre(part) - _centre(host)
        for sign in (1, -1):
            d = sign * axis / np.linalg.norm(axis)
            key = tuple(np.round(d, 9) + 0.0)
            if key not in graphs:
                flats = {pid: _flats(p, d) for pid, p in parts.items()}
                graphs[key] = stops(flats, body, fixed, d)
                graphs[tuple(np.round(-d, 9) + 0.0)] = stops(_reversed(flats), body, fixed, -d)
            got, clamped = chain(graphs[key], body[part.id], fixed), False
            if not got or got[0] > TOUCH:       # it does not already sit against a stop: a set screw grips sooner
                tight = chain(_clamped(graphs[key], body, joints), body[part.id], fixed)
                if tight and tight[0] <= TRAVEL + TOUCH and (not got or tight[0] < got[0] - TOUCH):
                    got, clamped = tight, True
            ways.append({"way": _way(apart, host, d), "direction": d.tolist(), "held": bool(got and got[0] <= TRAVEL + TOUCH),
                         "travel_mm": got[0] if got else None, "by": got[1] if got else [],
                         "clamped": clamped})
        out.append({"part": part.id, "on": host.id, "ways": ways})
    return out


def check(spec, parts: dict, joints: list[dict]) -> tuple[list[dict], list[dict]]:
    """([the check], its rows); ([], []) when no loose part sits on an axis."""
    rows = measure(spec, parts, joints)
    if not rows:
        return [], []
    free, held = [], []
    grip = any(w["clamped"] for r in rows for w in r["ways"])
    for r in rows:
        for w in r["ways"]:
            if w["clamped"]:
                held.append(f"{r['part']} {w['way']}: clamped by {' → '.join(w['by'])}, a set screw whose tip touches the "
                            "shaft (friction under the tightened screw, not a stop)")
            elif w["held"]:
                held.append(f"{r['part']} {w['way']}: held by {' → '.join(w['by'])} after {w['travel_mm']:.2f} mm")
            else:
                free.append(f"{r['part']} is free {w['way']}" + (
                    f" (the first stop is {' → '.join(w['by'])}, after {w['travel_mm']:.1f} mm)" if w["by"] else ""))
    # the sentence a visitor reads names the parts as the page does; the ids and the directions stay in the detail
    names = {pid: p.label for pid, p in parts.items()}
    first = re.sub(r" \([+−]?[xyz]\)", "", re.sub(r"\w+", lambda m: names.get(m[0], m[0]), free[0])) if free else ""
    return [{
        "id": "retention", "title": "Held along the axis", "basis": "measured", "gate": False,
        "status": "warn" if free else "pass",
        "plain": (f"{first}: only friction in the fit holds it." if len(free) == 1 else
                  f"Parts are free to slide {len(free)} ways along their axes, where only friction in the fit holds them. The first: {first}."
                  if free else f"All {len(rows)} parts that sit on an axis are held both ways."),
        "detail": ("; ".join(free) + ". Only friction in the fit holds a free part. " if free else
                   f"All {len(rows)} parts that sit on an axis are " + ("held both ways: stopped within "
                   f"{TRAVEL:g} mm, or clamped by a set screw. " if grip else f"stopped both ways within {TRAVEL:g} mm. "))
                  + ("; ".join(held) + "." if held else ""),
        "formula": "travel = the shortest chain of gaps between flat faces square to the axis that ends at the grounded part",
        "assumptions": ["parts joined by a screw move as one; a loose part that is pushed moves along",
                        "friction in a fit, press fits and glue are not counted",
                        *(["a set screw is tight, and stays tight: it is counted where its tip touches the shaft and at "
                           "least 1.5 × d of its thread is in the hub; the push it resists is not calculated"] if grip else []),
                        "only flat faces square to the axis count as a stop; a cone or a rounded edge is not seen",
                        "a bearing is drawn as one solid ring: whether a stop touches only its inner or only its "
                        "outer ring is not checked",
                        "how much push a stop can take is not calculated"]}], rows
