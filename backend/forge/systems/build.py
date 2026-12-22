"""Build a system: resolve the links, build each part, place the parts by their mates, then
measure the result on the solids.

Placement is not a constraint solver. Parts are placed outward from the grounded part: a mate
whose one side is already placed puts the other side's part where the mate says. A mate between
two parts that are both already placed moves nothing; it is measured, and fails if the parts
don't meet as it says. Whatever placed a part, every shaft-in-bore, hole-on-hole and
face-on-face mate is then measured on the built solids (forge/assembly.py).

Each check carries a `basis`: "measured" (on the solids, by the CAD kernel), "calculated" (a
closed formula, shown), or "not checked" with the reason.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any, Callable

import cadquery as cq
import numpy as np

from .. import assembly as asm
from .. import engine, fasteners
from ..materials import MATERIALS
from ..templates import TEMPLATES
from ..templates.base import Component, Mate
from . import expr, fits, joints as jn, plain, retention, running, template_parts, validate
from .frames import Interface, frame_error, inverse, location, mate_transform
from .graph import Resolved, SystemError_, resolve
from .interfaces import template_interfaces
from .library import LIBRARY

FRAME_TOL_MM = 1e-6
FRAME_TOL_DEG = 1e-6
ROUND = {"shaft", "bore", "hole"}


@dataclass
class Placed:
    id: str
    kind: str                          # "made" | "purchased"
    label: str
    material: str | None
    components: list[Component]        # in the part's own coordinates
    interfaces: dict[str, Interface]
    transform: np.ndarray | None = None
    placed_by: int | None = None       # index of the mate that placed it; None for the grounded part
    order: int = 0                     # its turn in being placed: after the part it was placed on
    source: str | None = None          # purchased: the document its dimensions come from
    bought: bool = False               # a modelled (made-geometry) part that is bought: listed as purchased, never fabricated
    bought_claim: str | None = None    # the catalogue key the system names; whether it holds is `bought`
    bought_dropped: list[str] = field(default_factory=list)   # why a bought_from claim no longer holds (the part is made then)
    cuts: list[str] = field(default_factory=list)   # what joints cut into it
    world: list[Component] = field(default_factory=list)
    gear_body: cq.Shape | None = field(default=None, repr=False, compare=False)   # blank for the tooth check

    def comp_name(self, c: Component) -> str:
        return self.id if len(self.components) == 1 else f"{self.id}/{c.name}"

    def extras(self) -> list["Placed"]:
        """The made solids after the first (a wheel's tyre), each as a part of its own for files and printing."""
        return [dataclasses.replace(self, id=f"{self.id}_{c.name.lower().replace(' ', '_')}", label=f"{self.label}: {c.name}",
                                    material=c.material or self.material, components=[c], world=[w], interfaces={}, cuts=[])
                for c, w in list(zip(self.components, self.world))[1:] if not c.purchased and not c.reference] if self.kind == "made" else []

    def world_of(self, iface: Interface) -> Component:
        i = next((k for k, c in enumerate(self.components) if c.name == iface.component), 0)
        return self.world[i]


@dataclass
class Assembled:
    resolved: Resolved
    parts: dict[str, Placed]
    mates: list[dict]
    interference: dict
    joints: list[dict]
    checks: list[dict]
    mass: dict
    bbox: dict
    duty: dict | None = None           # the numbers behind the duty checks (validate.py)
    retention: list[dict] = field(default_factory=list)   # what stops each part along its axis (retention.py)

    @property
    def components(self) -> list[Component]:
        return [c for p in self.parts.values() for c in p.world]

    @property
    def failing(self) -> list[dict]:
        """Failed checks that refuse a change. A duty check that only reports (gate False) doesn't."""
        return [c for c in self.checks if c["status"] == "fail" and c.get("gate", True)]

    def summary(self) -> dict:
        """Everything but the solids, as JSON."""
        return {
            "spec": self.resolved.canonical(),
            "driven": self.resolved.driven,
            "parts": [{"id": p.id, "kind": p.kind, "label": p.label, "material": p.material,
                       "components": [p.comp_name(c) for c in p.components],
                       "interfaces": [i.to_json() for i in p.interfaces.values()],
                       "transform": p.transform.tolist(), "placed_by": p.placed_by,
                       "source": p.source, "bought": p.bought, "bought_dropped": p.bought_dropped}
                      for p in self.parts.values()],
            "mates": self.mates, "joints": self.joints,
            "interference": {k: v for k, v in self.interference.items() if k != "clashes"}
                            | {"clashes": [{k: v for k, v in c.items() if k != "_shape"}
                                           for c in self.interference["clashes"]]},
            "checks": self.checks, "mass": self.mass, "bbox": self.bbox, "duty": self.duty,
            "retention": self.retention,
        }


def _build_part(res: Resolved, sp) -> Placed:
    vals = res.values[sp.id]
    if sp.hardware:
        item = LIBRARY[sp.hardware]
        comps = item.build(vals)
        ifaces = item.interfaces(vals)
        return Placed(sp.id, "purchased", sp.name or item.name, None, comps, {i.name: i for i in ifaces},
                      source=item.source)
    tpl = TEMPLATES[sp.template]
    names = {p.name for p in tpl.params}
    design = {"template": sp.template, "name": sp.name or tpl.name, "material": sp.made_of,
              "params": {k: v for k, v in vals.items() if k in names}, "features": res.features[sp.id]}
    try:
        rd, comps = engine.build_components(design)
    except engine.DesignError as e:
        raise SystemError_([f"{sp.id}: {m}" for m in e.errors]) from e
    ifaces = template_interfaces(sp.template, rd.params)
    comps = [dataclasses.replace(c, material=c.material or design["material"]) for c in template_parts.bought_solids(sp.template, comps)]
    placed = Placed(sp.id, "made", design["name"], design["material"], comps, {i.name: i for i in ifaces})
    placed.bought_claim = sp.bought_from       # decided after the joints have cut it: see _decide_bought
    return placed


def _decide_bought(parts: dict[str, Placed]) -> None:
    """One decision, read by every listing: a part is bought only while its FINISHED solid is the cited part."""
    from . import bought
    for p in parts.values():
        if p.kind == "made" and p.bought_claim:
            why = bought.mismatches(p.bought_claim, p.components[0].shape, p.material)
            p.bought, p.bought_dropped = not why, why
            p.source = bought.BOUGHT[p.bought_claim]["source"] if not why else None


def _ids(ids) -> list[str]:
    """Part ids in first-seen order, each once."""
    return list(dict.fromkeys(ids))


def _iface(parts: dict[str, Placed], ref: str, errors: list[str]) -> tuple[Placed, Interface] | None:
    pid, name = ref.split(".", 1)
    part = parts.get(pid)
    if part is None:
        errors.append(f"A mate names {ref}, but there is no part '{pid}'.")
        return None
    if name not in part.interfaces:
        have = ", ".join(part.interfaces) or "none yet"
        errors.append(f"A mate names {ref}, but {pid} has no interface '{name}' (it has: {have}).")
        return None
    return part, part.interfaces[name]


def _place(res: Resolved, parts: dict[str, Placed]) -> list[dict]:
    """Give every part its transform from the mates, outward from the grounded part, and return the mates as
    read. Reads interfaces only, no solid. Raises SystemError_ when a mate can't be read or a part is joined to
    nothing."""
    sys_ = res.spec
    # ---- the mates, with their interfaces and offsets
    errors: list[str] = []
    rows: list[dict] = []
    for m in sys_.mates:
        A, B = _iface(parts, m.a, errors), _iface(parts, m.b, errors)
        try:
            off, dx, dy, ang = (float(v) if not isinstance(v, str) else float(expr.evaluate(v, res.get))
                                for v in (m.offset, m.dx, m.dy, m.angle))
        except (expr.ExprError, KeyError, TypeError, ValueError) as e:
            errors.append(f"An offset of the mate {m.a} → {m.b}: {e}")
            continue
        if A and B:
            if A[0].id == B[0].id:
                errors.append(f"The mate {m.a} → {m.b} joins a part to itself.")
                continue
            rows.append({"spec": m, "A": A, "B": B, "offset": off, "dx": dx, "dy": dy, "angle": ang})
    if errors:
        raise SystemError_(errors)

    # ---- placement, outward from the grounded part
    ground = sys_.ground or sys_.parts[0].id
    parts[ground].transform = np.eye(4)
    progress = True
    while progress:
        progress = False
        for i, r in enumerate(rows):
            (pa, ia), (pb, ib), m = r["A"], r["B"], r["spec"]
            if pa.transform is not None and pb.transform is None:
                pb.transform = mate_transform(pa.transform @ ia.matrix(), ib.matrix(), m.kind, r["offset"], r["angle"],
                                              r["dx"], r["dy"])
                pb.placed_by, pb.order = i, 1 + max(p.order for p in parts.values())
                progress = True
            elif pb.transform is not None and pa.transform is None:
                # the same mate read from b's side: a's frame must land where the mate puts it
                rel = mate_transform(ia.matrix(), ib.matrix(), m.kind, r["offset"], r["angle"], r["dx"], r["dy"])
                pa.transform = pb.transform @ np.linalg.inv(rel)
                pa.placed_by, pa.order = i, 1 + max(p.order for p in parts.values())
                progress = True
    loose = [p.id for p in parts.values() if p.transform is None]
    if loose:
        raise SystemError_([f"{', '.join(loose)} {'is' if len(loose) == 1 else 'are'} not joined to "
                            f"{ground} by any mate, so FORGE can't place {'it' if len(loose) == 1 else 'them'}."])
    return rows


def frames(spec) -> dict[str, Placed]:
    """Where every part of a system would be, without building a solid: its interfaces from its resolved
    parameters, its transform from the mates. For asking what an edit moves (repair.py). Raises SystemError_."""
    res = resolve(spec)
    if not res.ok:
        raise SystemError_(res.errors)
    parts: dict[str, Placed] = {}
    for sp in res.spec.parts:
        vals = res.values[sp.id]
        if sp.hardware:
            item = LIBRARY[sp.hardware]
            parts[sp.id] = Placed(sp.id, "purchased", sp.name or item.name, None, [], {i.name: i for i in item.interfaces(vals)})
            continue
        tpl = TEMPLATES[sp.template]
        names = {p.name for p in tpl.params}
        rd = engine.resolve({"template": sp.template, "name": sp.name or tpl.name, "material": sp.made_of,
                             "params": {k: v for k, v in vals.items() if k in names}, "features": res.features[sp.id]})
        if not rd.ok:
            raise SystemError_([f"{sp.id}: {m}" for m in rd.errors])
        parts[sp.id] = Placed(sp.id, "made", sp.name or tpl.name, sp.made_of, [], {i.name: i for i in template_interfaces(sp.template, rd.params)})
    _place(res, parts)
    return parts


def assemble(spec, say: Callable[[dict], None] | None = None) -> Assembled:
    """Resolve, build, place and measure. Raises SystemError_ when the system can't be built. `say` is told, for somebody who
    watches, the solids as soon as they are placed and each check when its result is final; it changes nothing (solids.py)."""
    res = spec if isinstance(spec, Resolved) else resolve(spec)
    if not res.ok:
        raise SystemError_(res.errors)
    sys_ = res.spec
    parts = {sp.id: _build_part(res, sp) for sp in sys_.parts}
    rows = _place(res, parts)
    for p in parts.values():
        loc = location(p.transform)
        p.world = [dataclasses.replace(c, name=p.comp_name(c), shape=c.shape.moved(loc),
                                       history=[], display_shape=None, mesh_split=None) for c in p.components]

    # ---- joints: holes cut where the hardware is, screws chosen and added
    plan = jn.plan(sys_.joints, parts, lambda p: p.world[0].shape, res.get)
    if plan.errors:
        raise SystemError_(plan.errors)
    for cut in plan.cuts:
        p = parts[cut.part]
        if not p.cuts:
            p.gear_body = next((s for name, s in p.components[0].history if name == "Gear body"), None)
        shape = p.world[0].shape.cut(cut.tool).clean()
        if not shape.isValid() or len(shape.Solids()) != 1:
            raise SystemError_([f"{cut.part}: the {cut.what} leaves it in {len(shape.Solids())} pieces. "
                                "Make the part larger there or move the hardware."])
        p.world[0] = dataclasses.replace(p.world[0], shape=shape)
        p.components[0] = dataclasses.replace(p.components[0], shape=shape.moved(location(inverse(p.transform))),
                                              history=[])
        p.cuts.append(cut.what)
    _decide_bought(parts)
    threaded: list[tuple[str, str]] = []
    for sc in plan.screws:
        comp = Component("Screw", sc["shape"], material="steel1018", feature="Screw", purchased=True,
                         bom_name=sc["designation"])
        sp_ = Placed(sc["id"], "purchased", sc["designation"], "steel1018", [comp], {}, transform=sc["transform"],
                     source=sc.get("source", "ISO 4762 (socket head cap screws); length series ISO 888"))
        sp_.world = [dataclasses.replace(comp, name=sc["id"], shape=comp.shape.moved(location(sc["transform"])))]
        parts[sc["id"]] = sp_
        if sc["into"]:
            threaded.append((sc["id"], parts[sc["into"]].world[0].name))

    from . import solids
    solids.tell(say, sys_, parts)

    # ---- measure every mate
    checks: list[dict] = []
    mates: list[dict] = []
    for i, r in enumerate(rows):
        (pa, ia), (pb, ib), m = r["A"], r["B"], r["spec"]
        fe = frame_error(pa.transform @ ia.matrix(), pb.transform @ ib.matrix(), m.kind, r["offset"], r["angle"],
                         r["dx"], r["dy"])
        # between two round interfaces a turn about the axis changes nothing if the part it turns looks the same at
        # every angle. A mate that places a part has no twist left, so this is only measured for one that closes a loop:
        # it may ask for the part turned from where another mate put it, which the shapes may not allow (a D-shaft in
        # its bore), or which would put the part somewhere else (which pose holds would then depend on mate order)
        symmetric = ia.kind in ROUND and ib.kind in ROUND
        clash = turned = None
        if symmetric and fe["twist_deg"] > FRAME_TOL_DEG and fe["origin_mm"] <= FRAME_TOL_MM and fe["tilt_deg"] <= FRAME_TOL_DEG:
            asked = mate_transform(pa.transform @ ia.matrix(), ib.matrix(), m.kind, r["offset"], r["angle"], r["dx"], r["dy"])
            move = location(asked @ inverse(pb.transform))
            clash = asm._overlap(pa.world_of(ia).shape, pb.world_of(ib).shape.moved(move))
            if clash is None:
                turned = next((c.name for c in pb.world if _moves(c.shape, c.shape.moved(move))), None)
            symmetric = clash is None and turned is None
        frame_ok = (fe["origin_mm"] <= FRAME_TOL_MM and fe["tilt_deg"] <= FRAME_TOL_DEG
                    and (symmetric or fe["twist_deg"] <= FRAME_TOL_DEG))
        placing = pa.placed_by == i or pb.placed_by == i
        row = {"a": m.a, "b": m.b, "kind": m.kind, "offset": r["offset"], "angle": r["angle"],
               "title": m.title or f"{m.b} on {m.a}", "placed": placing, "frame": fe, "frame_ok": frame_ok,
               "solid": None, "ok": frame_ok, "detail": ""}
        ca, cb = pa.world_of(ia), pb.world_of(ib)
        solid: Mate | None = None
        if ia.kind in ROUND and ib.kind in ROUND and ia.diameter and ib.diameter:
            inner, outer = ((ca, ia), (cb, ib)) if ia.diameter <= ib.diameter else ((cb, ib), (ca, ia))
            through = {ia.kind, ib.kind} == {"shaft", "bore"} or {ia.kind, ib.kind} == {"shaft", "hole"}
            solid = Mate("fit" if through else "coaxial", inner[0].name, outer[0].name, row["title"],
                         ra=inner[1].diameter / 2, rb=outer[1].diameter / 2,
                         expect=outer[1].diameter - inner[1].diameter)
            if through and (ia if ia.kind == "shaft" else ib).diameter > (ib if ia.kind == "shaft" else ia).diameter:
                row["ok"] = False
                row["detail"] = "the shaft is larger than the hole it goes into. "
        elif ia.kind == "face" and ib.kind == "face" and m.kind == "against" and abs(r["offset"]) <= FRAME_TOL_MM:
            solid = Mate("contact", ca.name, cb.name, row["title"])
        if solid is not None:
            got = asm.verify_mates([ca, cb], [solid])
            if got:
                row["solid"] = {k: got[0][k] for k in ("kind", "expected", "measured", "ok", "detail") if k in got[0]}
                row["ok"] = row["ok"] and got[0]["ok"]
                row["detail"] += got[0].get("detail", "")
                if solid.kind == "contact" and got[0]["ok"]:
                    area = retention.face_contact((pa, ia), (pb, ib))
                    row["solid"]["measured"]["area_mm2"] = area
                    if area < retention.MIN_AREA:
                        row["ok"] = False
                        row["detail"] = f"the two faces it names share {area:.2f} mm² of contact: the parts touch only at an edge or somewhere else. "
                if solid.kind == "fit" and got[0]["ok"]:
                    # two cylinders in line are not a fit until one is inside the other
                    (s_, si), (b_, bi) = ((pa, ia), (pb, ib)) if ia.kind == "shaft" else ((pb, ib), (pa, ia))
                    runs, gap = fits.engaged(s_, si, b_, bi)
                    row["engaged_mm"] = sum(hi - lo for lo, hi in runs)
                    if not runs:
                        row["ok"] = False
                        row["detail"] = f"the shaft is not in it: it ends {gap:.2f} mm short of the bore. " + row["detail"]
        if clash is not None:
            row["detail"] = (f"another mate placed it, and this one asks for it turned {fe['twist_deg']:.0f}° from there: "
                             "the shapes of the shaft and the bore do not allow that. ") + row["detail"]
        elif turned is not None:
            row["detail"] = (f"it asks for {pb.id} turned {fe['twist_deg']:.0f}° from where another mate placed it, and "
                             f"{pb.id} does not look the same turned: give both mates the same angle, or keep one. ") + row["detail"]
        elif not frame_ok:
            row["detail"] = (f"the two interfaces are {fe['origin_mm']:.3f} mm apart and {fe['tilt_deg']:.3f}° "
                             f"out of line: the parts were placed by other mates and don't meet here. ") + row["detail"]
        mates.append(row)
    bad = [m for m in mates if not m["ok"]]
    measured = sum(1 for m in mates if m["solid"])
    if mates:
        checks.append({
            "id": "mates", "title": "Mates", "status": "fail" if bad else "pass", "basis": "measured",
            "plain": f"{len(bad)} of {len(mates)} mates don't hold." if bad else f"All {len(mates)} mates hold.",
            "detail": (f"{len(bad)} of {len(mates)} mates don't hold: "
                       + "; ".join(f"{m['title']} ({m['detail'].strip()})" for m in bad[:3])) if bad
                      else (f"All {len(mates)} mates hold. {measured} were measured on the solids (axes in line, "
                            f"clearances, shafts inside their bores, faces touching); the other {len(mates) - measured} only place a part."
                            if measured < len(mates) else
                            f"All {len(mates)} mates hold, each measured on the solids (axes in line, "
                            "clearances, shafts inside their bores, faces touching)."),
            "formula": "axis offset and angle; bore Ø − shaft Ø; exact minimum distance between solids, and the area two mated faces share",
            # where it applies: the parts on both sides of each mate that doesn't hold
            "parts": _ids(r for m in bad for r in (m["a"].split(".", 1)[0], m["b"].split(".", 1)[0]))})

    solids.told(say, checks)

    # ---- overlap between every pair of solids
    comps = [c for p in parts.values() for c in p.world]
    part_of = {c.name: p.id for p in parts.values() for c in p.world}
    inter = asm.interference(comps, tuple(threaded)) if len(comps) > 1 else {"pairs_checked": 0, "clashes": [], "unverified": []}
    inter["threaded"] = len(threaded)          # screw / tap-drill pairs left out of the check (see Fasteners)
    n = len(inter["clashes"])
    worst = sorted(inter["clashes"], key=lambda c: (-round(c["volume_mm3"], 2), c["a"], c["b"]))[:3]
    checks.append({
        "id": "interference", "title": "Interference between parts", "basis": "measured",
        "status": "fail" if n else "warn" if inter["unverified"] else "pass",
        "plain": plain.overlap(n, len(inter["unverified"])),
        "detail": (f"{n} pair{'s' if n != 1 else ''} of parts overlap: "
                   + "; ".join(f"{c['a']} and {c['b']} by {c['volume_mm3']:.2f} mm³" for c in worst)) if n
                  else (f"No two parts overlap ({inter['pairs_checked']} pairs checked)."
                        + (f" {len(threaded)} screws thread into a tap-drill hole; those pairs are checked "
                           "under Fasteners instead." if threaded else "")),
        "formula": f"V(A ∩ B) for every pair of solids (exact B-rep boolean); up to {asm.VOLUME_TOL:g} mm³ counts as touching",
        # where it applies: the parts of every overlapping pair (or, with none, of every pair the
        # boolean couldn't settle), solid names such as "motor_l/Motor" read back to their part
        "parts": _ids(part_of[x] for c in (inter["clashes"] or inter["unverified"]) for x in (c["a"], c["b"]))})

    # ---- fasteners: stack, engagement, and that each thread really sits in its hole
    bolts = [r for r in plan.rows if r["kind"] == "bolt"]
    by_name = {c.name: c for c in comps}
    jn.recheck(bolts, parts, lambda p: p.world[0].shape)
    retention.press(parts, bolts)
    for r in bolts:
        if r.get("into") and r.get("screw_id"):
            common = by_name[r["screw_id"]].shape.intersect(parts[r["into"]].world[0].shape)
            td = r["tap_drill_mm"]
            ring = np.pi / 4 * (fasteners.major_max(r["size"]) ** 2 - td ** 2)
            r["thread_measured_mm"] = float(common.Volume() / ring) if common.Solids() else 0.0
            want = min(r["engagement_mm"], r["thread_material_mm"])
            if abs(r["thread_measured_mm"] - want) > 0.01:
                r["ok"] = False
                r["notes"].append(f"the thread sits in {r['thread_measured_mm']:.2f} mm of material, not {want:.2f} mm")
        if r.get("access_hole_mm"):
            _key_path(r, parts)
        if r.get("pressed") and not r["ok"]:
            r["pressed"] = False
        if r["gaps"] and not r.get("screw_id"):     # with a screw, joints.recheck has judged the gap
            r["notes"].append("; ".join(f"{g['gap_mm']:.2f} mm gap under {g['before']}" for g in r["gaps"]))
        if r.get("screw") and not r["meets_minimum"]:
            r["notes"].append(f"{r['engagement_mm']:.1f} mm of thread is {r['engagement_d']:.2f} × d; the rule of "
                              f"thumb is {r['minimum_d']:g} × d")
    if bolts:
        failed = [r for r in bolts if not r["ok"]]
        weak = [r for r in bolts if r["ok"] and r["notes"]]
        kinds: dict[str, int] = {}
        for r in bolts:
            if r.get("screw"):
                kinds[r["screw"]] = kinds.get(r["screw"], 0) + 1
        checks.append({
            "id": "fasteners", "title": "Fasteners", "basis": "measured",
            "status": "fail" if failed else "warn" if weak else "pass",
            "plain": plain.fasteners(len(bolts), failed, weak),
            "detail": ("; ".join(f"{r['title']}: {' / '.join(r['notes'])}" for r in (failed + weak)[:4]) + ". "
                       if failed or weak else "")
                      + ("Screws: " + ", ".join(f"{n} × {k}" for k, n in sorted(kinds.items())) + ". " if kinds else "")
                      + "Material under each head and behind each thread, and contact between the clamped parts, are "
                        "measured on the solids; lengths are picked from ISO 4762"
                      + (" (set screws: ISO 4026, the longest that does not stand out of the hub)"
                         if any(r.get("press_on") for r in bolts) else "") + ". "
                      + "Thread engagement is judged by a rule of thumb, not a strength calculation."
                      + _tapped_note(bolts),
            "formula": "clamp = top of the stack on the head's bearing ring; engagement = L − clamp, "
                       "limited by the material; minimum 1 × d in a tapped metal hole, 1.5 × d in plastic; contact = "
                       # kept short: one example's report is five full pages, and a longer line here made a sixth
                       f"V(A pushed {jn.PUSH:g} mm along the screw ∩ B) / ({jn.PUSH:g} mm − gap), gap < {jn.PUSH:g} mm",
            # where it applies: the joints the detail names: the hardware it sits in, the parts it
            # clamps, the part it threads into and its screw
            "parts": _ids(x for r in failed + weak
                          for x in [r["at"].split(".", 1)[0], *(s_["part"] for s_ in r["stack"]), r.get("into"),
                                    r.get("press_on"), r.get("screw_id"), *r.get("key_blocked_ids", [])] if x)})

    solids.told(say, [c for c in checks if c["id"] == "fasteners"])

    # ---- mass and centre of gravity of the made parts; size of everything
    total, moment, unknown = 0.0, np.zeros(3), []
    per_part = []
    for p in parts.values():
        g = 0.0
        for c in p.world:
            if c.reference:
                continue
            vol = engine.volume(c.shape, c.adaptive_volume)
            mass = vol / 1000.0 * MATERIALS[c.material]["density"]
            com = c.shape.Center()  # centre of volume = centre of mass for one material
            g += mass
            moment += mass * np.array([com.x, com.y, com.z])
        basis = "measured"
        if all(c.reference for c in p.world):
            # a purchased envelope: its mass is the datasheet's, when the record or the user gives one
            given = float(res.values.get(p.id, {}).get("mass_g") or 0)
            if given > 0:
                vols = np.array([c.shape.Volume() for c in p.world])
                cen = np.array([[c.shape.Center().x, c.shape.Center().y, c.shape.Center().z] for c in p.world])
                g, basis = given, "datasheet"
                moment += g * (cen * vols[:, None]).sum(axis=0) / vols.sum()
            else:
                unknown.append(p.id)
        per_part.append({"id": p.id, "mass_g": g if g else None, "basis": basis if g else None})
        total += g
    mass = {"made_g": total, "parts": per_part, "without_mass": unknown,
            "center_of_gravity": (moment / total).tolist() if total else None,
            "basis": "measured",
            "note": ("Volume of each solid × its material's density (screws as plain steel cylinders); a purchased "
                     "part's mass is its datasheet's, placed at the centre of its envelope. "
                     + (f"{len(unknown)} purchased part{'s' if len(unknown) != 1 else ''} "
                        f"({', '.join(unknown)}) ha{'s' if len(unknown) == 1 else 've'} no mass on record, so the "
                        "total and the centre of gravity leave them out." if unknown else "")
                     + (" " + ", ".join(p.label for p in parts.values() if p.bought) + " is bought but modelled as a solid: its mass is "
                        "measured from that solid (from its modelled solid), not a datasheet's." if any(p.bought for p in parts.values()) else ""))}
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for c in comps:
        bb = engine.exact_bbox(c.shape)  # not the mesh-padded box: the size must not depend on what was meshed before
        lo, hi = np.minimum(lo, [bb.xmin, bb.ymin, bb.zmin]), np.maximum(hi, [bb.xmax, bb.ymax, bb.zmax])
    bbox = {"min": lo.tolist(), "max": hi.tolist(), "size": (hi - lo).tolist()}
    more, duty = validate.run(res.spec, parts, res.values, mass, plan.rows)
    solids.told(say, more)
    stay, held = retention.check(res.spec, parts, plan.rows)
    solids.told(say, stay)
    clear = next(c for c in checks if c["id"] == "interference")
    _running(clear, *running.hits(res.spec, parts, plan.rows))
    solids.told(say, [clear])
    built = Assembled(res, parts, mates, inter, plan.rows, checks + more + stay, mass, bbox, duty, held)
    from . import shaft
    late = shaft.checks(built)      # after the build: they read its measured solids and derived forces
    from . import torque
    built.checks.extend(late)
    built.checks.extend(last := torque.checks(built))     # what a D-bore's flat carries; the pinion's push on the motor
    from . import arm
    built.checks.extend(held := arm.checks(built))        # whether each motor of an arm holds what hangs beyond it
    solids.told(say, late + last + held)
    return built


def _tapped_note(bolts: list[dict]) -> str:
    """One sentence for the Fasteners row when a screw in a tapped hole of purchased hardware has less than the
    1.5 × d usual in aluminium: the 1 × d asked there is the steel figure, and the hardware's material is not on record."""
    tapped = [r["engagement_d"] for r in bolts if r.get("screw") and not r.get("into") and not r.get("press_on")
              and r.get("minimum_d") == jn.TAPPED_ENGAGEMENT_D]
    if not tapped or min(tapped) >= jn.PLASTIC_ENGAGEMENT_D - 1e-9:
        return ""
    return (f" In the motor's tapped holes the least is {min(tapped):.2f} × d: the {jn.TAPPED_ENGAGEMENT_D:g} × d asked "
            "is the figure for a steel thread, and the flange's material is not on record.")


KEY_PAST = 10.0     # mm: how far past the hub's outside the way in for a set screw's key must be clear


def _moves(here, there) -> bool:
    """Whether a solid turned (`there`) is not where it was (`here`): more than the overlap tolerance of it is outside."""
    common = here.intersect(there)
    return here.Volume() - (common.Volume() if common.Solids() else 0.0) > max(asm.VOLUME_TOL, 1e-6 * here.Volume())


def _key_path(r: dict, parts: dict[str, Placed]) -> None:
    """What lies in the straight way in to a set screw with `access`, from the outside of the hub's wall (inside it
    the key and the screw pass through the tapped hole) to KEY_PAST beyond the hub. Two tools go in there. The
    socket screw that cuts the thread goes in once, into the wheel by itself before it goes on its shaft (see
    ASSEMBLY.md and PRINTING.md), so only the wheel's own solids must clear its head. The key goes in whenever the
    screw is tightened, into the finished system, so everything must clear it (a rod round its corners). A part can
    be taken off to reach the screw (the steps then say so); the hub's own solid cannot."""
    frame = np.array(r["frame"])
    start, end = r["hub_top_mm"] + 0.01, r["access_to_mm"] + KEY_PAST
    head = fasteners.SOCKET_HEAD[r["size"]][0] / 2
    key = r["key_mm"] / math.sqrt(3)
    rods = {"former": jn._rod(head, start, end).moved(location(frame)), "key": jn._rod(key, start, end).moved(location(frame))}
    hub = parts[r["into"]]
    hit: dict[str, list] = {"former": [], "key": []}
    for which, rod in rods.items():
        rb = engine.exact_bbox(rod)
        for p in ([hub] if which == "former" else parts.values()):
            for c in p.world:
                if c.name == r.get("screw_id") or not _boxes_meet(rb, c.shape.BoundingBox()):   # loose, so never too small
                    continue
                common = rod.intersect(c.shape)
                if common.Solids() and common.Volume() > asm.VOLUME_TOL:
                    hit[which].append((p, c))

    def name(p, c, label=False) -> str:
        own = p.label if label else p.id
        return own if len(p.world) == 1 else f"{own}'s {c.name.split('/')[-1].lower()}"

    body = hub.world[0]
    if any(c is body for _, c in hit["former"] + hit["key"]):
        r["ok"] = False
        r["notes"].append(f"{r['into']} itself is in the straight way in to the screw, so "
                          + ("neither its key nor" if any(c is body for _, c in hit["key"]) else "not") + " the screw that cuts its thread can reach it")
    keyed = [(p, c) for p, c in hit["key"] if c is not body]
    formed = [(p, c) for p, c in hit["former"] if c is not body and all(c is not k for _, k in keyed)]
    r["key_blocked_ids"] = list(dict.fromkeys(p.id for p, _ in keyed))
    r["key_blocked_by"] = list(dict.fromkeys(name(p, c, True) for p, c in keyed))
    r["former_blocked_by"] = list(dict.fromkeys(name(p, c, True) for p, c in formed))
    if keyed:
        off = list(dict.fromkeys(name(p, c) for p, c in keyed))
        r["notes"].append(f"{', '.join(off)} {'is' if len(off) == 1 else 'are'} in the straight way in for the key (Ø{2 * key:.2f} mm "
                          f"across its corners, to {KEY_PAST:g} mm past {r['into']}): take {'it' if len(off) == 1 else 'them'} off "
                          "to tighten the screw, and again to tighten it after the first run")
    if formed:
        off = list(dict.fromkeys(name(p, c) for p, c in formed))
        r["notes"].append(f"{', '.join(off)} {'is' if len(off) == 1 else 'are'} in the way of the screw that cuts the thread "
                          f"(Ø{2 * head:g} mm head): fit {'it' if len(off) == 1 else 'them'} after the thread is cut")
    r["notes"] = list(dict.fromkeys(r["notes"]))


def _boxes_meet(a, b) -> bool:
    return a.xmin <= b.xmax and b.xmin <= a.xmax and a.ymin <= b.ymax and b.ymin <= a.ymax and a.zmin <= b.zmax and b.zmin <= a.zmax


def _running(check: dict, hits: list[dict], turning: list[str]) -> None:
    """Add to the interference check what the parts that turn would run into."""
    if not turning:
        return
    check["formula"] += "; a part that turns against a fixed one: do both have material at the same distance from the axis and height along it"
    if hits:
        said = "; ".join(f"{h['part']} hits {h['by']} as it turns (by {h['deep_mm']:.2f} mm)" for h in hits[:3]) + "."
        check["detail"] = said + " " + check["detail"] if check["status"] != "fail" else check["detail"] + ". " + said
        check["plain"] = plain.running_hit(check, hits)
        check["status"] = "fail"
        check["parts"] = _ids([*check["parts"], *(h[k] for h in hits for k in ("part", "by"))])
    else:
        if check["status"] == "pass":
            check["plain"] = "No two parts overlap, and nothing fixed is in the way of the parts that turn."
        check["detail"] += (". " if check["status"] == "fail" else " ") + f"Nothing fixed is in the way of {' and '.join(turning)} turning."


def check_for_change(res: Resolved) -> tuple[list[str], Any]:
    """The check `graph.apply_change` runs: the changed system must build, and no check may fail."""
    try:
        built = assemble(res)
    except SystemError_ as e:
        return e.errors, None
    return [f"{c['title']}: {c['detail']}" for c in built.failing], built
