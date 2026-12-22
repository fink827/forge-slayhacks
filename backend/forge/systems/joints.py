"""Joints: what FORGE cuts and adds once the parts are in place.

A bolt joint finds the material around its axis by intersecting probe solids with the placed
parts (so thicknesses are measured, never read from parameters), cuts an ISO 273 clearance hole
through each part under the head and a tap-drill hole (d − P) in the part the screw threads into,
picks the screw length from ISO 4762 (forge/fasteners.py) and adds the screw as a purchased part.
A set screw joint threads a headless ISO 4026 screw through the wall of a hub until its tip is on the
shaft inside: where the shaft's surface and the hub's wall are is probed the same way.
A pass joint cuts an opening for a shaft or boss, or a blind seat that leaves a lip behind it.

All of this is planned on the parts as they were before any joint cut them. One joint's cut can take
away what another rests on, so `recheck` measures what each screw clamps again on the finished parts,
and that those parts touch each other all the way from the head to the thread (`_contact`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cadquery as cq
import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

from .. import engine, fasteners
from ..threads import ISO_COARSE
from . import expr
from .frames import FLIP, Interface, inverse, location, rot_z, trans

REACH = 1000.0      # how far along the axis a probe looks, mm
TOL = 1e-6
ACROSS = np.array([[0.0, 1, 0, 0], [0, 0, 1, 0], [1, 0, 0, 0], [0, 0, 0, 1]])   # its z is the old y, its x the old z
# Thread engagement asked, in screw diameters: working rules of thumb (fasteners.select_screw says the same). No standard
# or handbook page was read for them (the pages tried on 2026-12-14 refused automated reading), so they are labelled as
# rules of thumb wherever they are shown, and no load is compared with a thread's strength.
PLASTIC_ENGAGEMENT_D = 1.5   # a screw cutting its own thread in a tap-drill hole in plastic
TAPPED_ENGAGEMENT_D = 1.0    # a tapped hole in purchased hardware: the figure usually given for a steel thread. A motor's
                             # flange is often aluminium, where 1.5 to 2 × d is usual: its material is not on record, so
                             # the Fasteners row says what the engagement is and that the rule is the steel one
HEAD_MIN = 0.5               # share of the ring under a screw's head that must be there for it to count as a clamp
HEAD_FULL = 0.95             # below this share it is reported
PUSH = 0.02                  # mm: a part is pushed this far along the screw to see whether it meets the next one, so a
                             # gap smaller than this counts as contact.
TOUCH_MIN = 0.5              # mm² that must meet for two parts to count as touching
ACCESS_PLAY = 0.5      # mm: the way in to a set screw, on the diameter of the socket head that passes it


@dataclass
class Cut:
    part: str
    tool: cq.Shape          # in world coordinates
    what: str


@dataclass
class JointResult:
    cuts: list[Cut] = field(default_factory=list)
    screws: list[dict] = field(default_factory=list)   # {id, shape (local), transform, designation, into, row}
    rows: list[dict] = field(default_factory=list)     # one per joint, for the report
    errors: list[str] = field(default_factory=list)


def _extent(shape_world: cq.Shape, frame: np.ndarray, probe: cq.Shape) -> tuple[float, float] | None:
    """Where `probe` (given in the joint's frame, axis = z) meets the part: (lowest z, highest z),
    or None when it doesn't."""
    local = shape_world.moved(location(inverse(frame)))
    common = local.intersect(probe)
    try:
        if not common.Solids() or common.Volume() <= 1e-6:
            return None
    except Exception:  # noqa: BLE001  an empty compound
        return None
    bb = engine.exact_bbox(common)   # BoundingBox() pads by the mesh tolerance once a shape has been meshed
    return round(bb.zmin, 6), round(bb.zmax, 6)


def _ring(r_in: float, r_out: float, z0: float, z1: float) -> cq.Shape:
    return cq.Workplane("XY").workplane(offset=z0).circle(r_out).circle(r_in).extrude(z1 - z0).val()


def _rod(r: float, z0: float, z1: float) -> cq.Shape:
    return cq.Workplane("XY").workplane(offset=z0).circle(r).extrude(z1 - z0).val()


def _runs(shape_world: cq.Shape, frame: np.ndarray, r: float) -> list[tuple[float, float]]:
    """The pieces of material a rod of radius r meets going up the frame's z from its origin:
    [(from, to)], nearest first."""
    common = shape_world.moved(location(inverse(frame))).intersect(_rod(r, 0.0, REACH))
    boxes = [engine.exact_bbox(s) for s in common.Solids() if s.Volume() > 1e-6]
    return sorted((round(b.zmin, 6), round(b.zmax, 6)) for b in boxes)


def _set_screw(j, label: str, frame: np.ndarray, parts: dict, hub: cq.Shape, sid: str, out: JointResult) -> bool:
    """One set screw: `frame` has its origin on the bore's axis and z out through the hub's wall.
    Returns whether a screw was added. The row is a "bolt" row with nothing under a head, so what
    reads screws (steps, parts that move together, loads) needs no second case; `press_on` marks it."""
    size = j.size.upper()
    if size not in fasteners.SET_SCREW:
        out.errors.append(f"The joint '{label}': '{size}' is not a size FORGE has ISO 4026 data for.")
        return False
    d, pitch = ISO_COARSE[size]["d"], ISO_COARSE[size]["P"]
    dp, key = fasteners.SET_SCREW[size][:2]
    # the shaft is the solid the bore's axis runs through; its tip rests where that solid ends
    shaft = [r[0][1] for c in parts[j.onto].world if (r := _runs(c.shape, frame, dp / 2)) and r[0][0] <= 1e-3]
    if not shaft:
        out.errors.append(f"The joint '{label}': {j.onto} has no shaft where the screw crosses the bore of {j.at}.")
        return False
    seat = max(shaft)
    wall = [r for r in _runs(hub, frame, d / 2) if r[1] > seat]
    if not wall:
        out.errors.append(f"The joint '{label}': {j.into} has no material around the shaft for the screw to thread into.")
        return False
    top = wall[0][1]
    row: dict[str, Any] = {"kind": "bolt", "title": label, "at": j.at, "size": size, "clamp_mm": 0.0, "stack": [], "gaps": [],
                           "into": j.into, "press_on": j.onto, "ok": True, "notes": [], "seat_mm": seat,
                           "wall_mm": top - wall[0][0], "frame": frame.tolist()}
    out.rows.append(row)
    length = fasteners.set_screw_length(size, top - seat)
    if length is None:
        row["ok"] = False
        row["notes"].append(f"{top - seat:.2f} mm from the shaft to the outside of {j.into} is too little for the "
                            f"shortest {size} set screw ({fasteners.SET_SCREW[size][3]:g} mm)")
        return False
    solid = fasteners.set_screw(size, length)
    at = frame @ trans(0, 0, seat)
    ring = np.pi / 4 * (fasteners.major_max(size) ** 2 - (d - pitch) ** 2)
    held = solid.cut(_rod((d - pitch) / 2, -1, length + 1)).intersect(hub.moved(location(inverse(at))))
    engaged = float(held.Volume() / ring) if held.Solids() else 0.0   # full thread in the wall: the chamfer holds less
    need = PLASTIC_ENGAGEMENT_D
    row.update({"screw": f"ISO 4026 {size}×{length:g}", "length_mm": length, "engagement_mm": engaged, "engagement_d": engaged / d,
                "thread_material_mm": engaged, "minimum_d": need, "meets_minimum": engaged >= need * d - 1e-6,
                "tap_drill_mm": d - pitch, "pilot_depth_mm": top - wall[0][0], "key_mm": key, "screw_id": sid,
                "key_room_mm": wall[1][0] - seat - length if len(wall) > 1 else None})
    if j.access and len(wall) > 1:
        # wide enough for the head of a socket head screw, which cuts the thread before the set screw goes in (or for a
        # tap: the shank of a small one is thicker than its thread, 3.5 mm on an M3)
        wide = fasteners.SOCKET_HEAD[size][0] + ACCESS_PLAY
        end = max(wall[-1][1], _runs(hub, frame, wide / 2)[-1][1])   # the outside as wide as the hole: a groove's edges too
        # the key's long arm: from outside, in to the bottom of the socket
        row.update({"key_room_mm": None, "access_hole_mm": wide, "former_mm": next(
                        (x for x in fasteners.standard_lengths(size) if x >= top - wall[0][0] + 1.5), None), "access_from_mm": wall[1][0], "access_to_mm": end, "hub_top_mm": top,
                    "key_reach_mm": end - seat - length + fasteners.SET_SCREW[size][2]})
        out.cuts.append(Cut(j.into, _rod(wide / 2, (top + wall[1][0]) / 2, end + 0.01).moved(location(frame)),
                            f"Ø{wide:g} way in to the {size} set screw"))
    arm = fasteners.KEY_SHORT_ARM.get(key)
    if arm and row["key_room_mm"] is not None and row["key_room_mm"] < arm:
        row["notes"].append(f"{row['key_room_mm']:.1f} mm between the screw and the next wall of {j.into}: the short arm "
                            f"of a {key:g} mm L-key is {arm:g} mm (DIN 911), so it does not go in")
    out.cuts.append(Cut(j.into, _rod((d - pitch) / 2, 0.0, top + 0.01).moved(location(frame)),
                        f"Ø{d - pitch:g} tap-drill hole for an {size} set screw"))
    out.screws.append({"id": sid, "shape": solid, "transform": at, "designation": row["screw"], "into": j.into,
                       "source": fasteners.SET_SCREW_SOURCE})
    return True


def plan(joints, parts: dict[str, Any], world_shape, get=None) -> JointResult:
    """Work out every joint. `parts` maps id → build.Placed; `world_shape(part)` is the solid of
    a made part in world coordinates (its first component); `get("part.name")` supplies the
    values an offset written as an expression reads."""
    out = JointResult()
    n_screw = 0
    screw_shapes: dict[tuple[str, float], cq.Shape] = {}
    shift: dict[int, np.ndarray] = {}
    for j in joints:
        try:
            dx, dy = (float(v) if not isinstance(v, str) else float(expr.evaluate(v, get)) for v in (j.dx, j.dy))
        except (expr.ExprError, KeyError, TypeError, ValueError) as e:
            out.errors.append(f"An offset of the joint '{j.title or j.at}': {e}")
            dx = dy = 0.0
        shift[id(j)] = trans(dx, dy, 0.0) @ (FLIP if j.reverse else np.eye(4))
    seat: dict[int, tuple[float | None, float]] = {}
    for j in joints:
        try:
            seat[id(j)] = tuple(None if v is None else float(v) if not isinstance(v, str) else float(expr.evaluate(v, get))
                                for v in (j.depth, j.opening))
        except (expr.ExprError, KeyError, TypeError, ValueError) as e:
            out.errors.append(f"The seat of the joint '{j.title or j.at}': {e}")
    if out.errors:
        return out
    for j in joints:
        label = j.title or f"{j.kind} at {j.at}"
        pid, iname = j.at.split(".", 1)
        host = parts.get(pid)
        if host is None or iname not in host.interfaces:
            out.errors.append(f"The joint '{label}' names {j.at}, which doesn't exist.")
            continue
        iface: Interface = host.interfaces[iname]
        frame = host.transform @ iface.matrix() @ shift[id(j)]
        bad = [t for t in [*j.through, *([j.into] if j.into else [])] if t not in parts or parts[t].kind != "made"]
        if bad:
            out.errors.append(f"The joint '{label}' cuts {bad[0]}, which is not a made part of this system.")
            continue

        if j.kind == "set_screw":
            if j.onto not in parts:
                out.errors.append(f"The joint '{label}' presses on {j.onto}, which is not a part of this system.")
                continue
            if iface.kind != "bore":
                out.errors.append(f"The joint '{label}': a set screw goes through the wall of a bore, and {j.at} is a {iface.kind}.")
                continue
            try:
                along, angle = (float(v) if not isinstance(v, str) else float(expr.evaluate(v, get)) for v in (j.along, j.angle))
            except (expr.ExprError, KeyError, TypeError, ValueError) as e:
                out.errors.append(f"The place of the joint '{label}': {e}")
                continue
            across = host.transform @ iface.matrix() @ trans(0, 0, along) @ rot_z(angle) @ ACROSS
            before = len(out.rows)
            n_screw += _set_screw(j, label, across, parts, world_shape(parts[j.into]), f"screw_{n_screw + 1}", out)
            if len(out.rows) > before and not np.allclose(shift[id(j)], np.eye(4)):
                out.rows[-1]["notes"].append("dx, dy and reverse do not move a set screw (along and angle do), so they were left out")
            continue

        if j.kind == "pass":
            if not iface.diameter:
                out.errors.append(f"The joint '{label}': {j.at} has no diameter to make an opening for.")
                continue
            r = (iface.diameter + j.clearance) / 2
            row = {"kind": "pass", "title": label, "at": j.at, "opening_mm": 2 * r, "through": [], "frame": frame.tolist()}
            depth, hole = seat[id(j)]
            if depth is not None and (depth <= 0 or not 0 <= hole < 2 * r):
                out.errors.append(f"The joint '{label}': a seat needs a depth above 0 and a hole through its lip "
                                  f"smaller than the seat (Ø{2 * r:g} mm).")
                continue
            for t in j.through:
                ext = _extent(world_shape(parts[t]), frame, _rod(r, -REACH, REACH))
                if ext is None:
                    out.errors.append(f"The joint '{label}': {t} has no material on the axis of {j.at}.")
                    continue
                if depth is not None:
                    lip = ext[1] - ext[0] - depth
                    if lip <= TOL:
                        out.errors.append(f"The joint '{label}': a seat {depth:g} mm deep leaves no lip in {t}, which is "
                                          f"{ext[1] - ext[0]:g} mm thick there.")
                        continue
                    tool = _rod(r, ext[1] - depth, ext[1] + 0.01)
                    if hole:
                        tool = tool.fuse(_rod(hole / 2, ext[0] - 0.01, ext[1])).clean()
                    out.cuts.append(Cut(t, tool.moved(location(frame)), f"Ø{2 * r:g} seat {depth:g} mm deep for {j.at}"
                                        + (f", Ø{hole:g} through its lip" if hole else "")))
                    row["through"].append({"part": t, "from_mm": ext[1] - depth, "to_mm": ext[1], "lip_mm": lip,
                                           "lip_opening_mm": hole})
                    continue
                out.cuts.append(Cut(t, _rod(r, ext[0] - 0.01, ext[1] + 0.01).moved(location(frame)),
                                    f"Ø{2 * r:g} opening for {j.at}"))
                row["through"].append({"part": t, "from_mm": ext[0], "to_mm": ext[1]})
            out.rows.append(row)
            continue

        # ---- bolt
        tapped = bool(iface.meta.get("tapped"))
        size = (j.size or iface.meta.get("thread") or "").upper()
        if size not in fasteners.SOCKET_HEAD:
            out.errors.append(f"The joint '{label}' needs a screw size (M2 … M12)"
                              + (f"; '{size}' is not one FORGE has ISO 4762 data for." if size else "."))
            continue
        if tapped == bool(j.into):
            out.errors.append(f"The joint '{label}': " + (
                f"{j.at} is a tapped hole in purchased hardware, so there is no part to drill." if tapped
                else f"say which part the screw threads into ({j.at} is not a tapped hole)."))
            continue
        if tapped and size != str(iface.meta.get("thread") or "").upper():
            named = iface.meta.get("thread")
            out.rows.append({"kind": "bolt", "title": label, "at": j.at, "size": size, "stack": [], "gaps": [], "into": None,
                             "clamp_mm": 0.0, "engagement_mm": 0.0, "ok": False, "frame": frame.tolist(), "notes": [
                                 f"an {size} screw does not thread into the {named} hole of {j.at}: leave the size out, or "
                                 f"give {named}" if named else f"the thread of {j.at} is not on record, so no screw is chosen for it"]})
            continue
        d, pitch = ISO_COARSE[size]["d"], ISO_COARSE[size]["P"]
        dk, k = fasteners.SOCKET_HEAD[size][0], fasteners.SOCKET_HEAD[size][1]
        hole = fasteners.clearance_hole(size, j.fit)
        # under the head: the ring the head bears on, looked for along +z
        stack = []
        if j.through:
            ring = _ring(hole / 2, dk / 2, -0.001, REACH)
        for t in j.through:
            ext = _extent(world_shape(parts[t]), frame, ring)
            if ext is None:
                out.errors.append(f"The joint '{label}': {t} has no material around the screw's axis: where this screw goes, "
                                  f"nothing of {t} is under its head (the hole is off the edge of {t}, in an opening of it, or {t} is on the "
                                  "other side of the joint).")
                continue
            stack.append((max(ext[0], 0.0), ext[1], t))
        if len(stack) != len(j.through):
            continue
        stack.sort()
        gaps, at = [], 0.0
        for z0, z1, t in stack:
            if z0 - at > 1e-4:
                gaps.append({"before": t, "gap_mm": z0 - at})
            at = max(at, z1)
        clamp = at
        row: dict[str, Any] = {"kind": "bolt", "title": label, "at": j.at, "size": size, "clearance_hole_mm": hole,
                               "clamp_mm": clamp, "stack": [{"part": t, "from_mm": a, "to_mm": b} for a, b, t in stack],
                               "gaps": gaps, "into": j.into, "ok": True, "notes": [], "frame": frame.tolist()}
        depth = iface.length if tapped else None
        if j.into:
            ext = _extent(world_shape(parts[j.into]), frame, _rod(d / 2, -REACH, 0.001))
            if ext is None or ext[1] < -1e-4:
                out.errors.append(f"The joint '{label}': {j.into} has no material behind {j.at} for the screw to thread into.")
                continue
            depth = -ext[0]
            # another screw comes into the same part along the same axis from the far end:
            # each gets half of what lies between them, less half a millimetre
            for o in joints:
                if o is j or o.kind != "bolt" or o.into != j.into:
                    continue
                oh = parts.get(o.at.split(".", 1)[0])
                if oh is None or o.at.split(".", 1)[1] not in oh.interfaces:
                    continue
                of = oh.transform @ oh.interfaces[o.at.split(".", 1)[1]].matrix() @ shift[id(o)]
                gap = of[:3, 3] - frame[:3, 3]
                along = float(-gap @ frame[:3, 2])
                if float(of[:3, 2] @ frame[:3, 2]) < -0.999 and along > 0 and float(np.linalg.norm(gap + along * frame[:3, 2])) < 0.01:
                    depth = min(depth, along / 2 - 0.5)
                    row["shares_axis_mm"] = along
            row["thread_material_mm"] = depth
        need_d = TAPPED_ENGAGEMENT_D if tapped else PLASTIC_ENGAGEMENT_D
        try:
            pick = fasteners.select_screw(size, clamp, depth, min_engagement_d=need_d)
        except ValueError as e:
            row["ok"] = False
            row["notes"].append(str(e))
            out.rows.append(row)
            continue
        row.update({"screw": pick["designation"], "length_mm": pick["length_mm"],
                    "engagement_mm": pick["engagement_mm"], "engagement_d": pick["engagement_d"],
                    "minimum_d": need_d, "meets_minimum": pick["meets_minimum"],
                    "tap_drill_mm": None if tapped else d - pitch})
        for z0, z1, t in stack:
            # a part clamped to itself (the jaws of a split clamp): its thread starts at 0, so the cut must not reach below
            lo = z0 if t == j.into and z0 <= TOL else z0 - 0.01
            out.cuts.append(Cut(t, _rod(hole / 2, lo, z1 + 0.01).moved(location(frame)),
                                f"Ø{hole:g} clearance hole for {size}"))
        if j.into:
            through = pick["engagement_mm"] >= depth - 1e-6
            deep = depth + 0.01 if through else min(depth, pick["engagement_mm"] + 1.0)
            row["pilot_depth_mm"] = depth if through else deep
            out.cuts.append(Cut(j.into, _rod((d - pitch) / 2, -deep, 0.01).moved(location(frame)),
                                f"Ø{d - pitch:g} tap-drill hole for {size}"))
        n_screw += 1
        sid = f"screw_{n_screw}"
        key = size, pick["length_mm"]
        # Give each screw its own topology so later meshing cannot affect another instance.
        if key in screw_shapes:
            shape = screw_shapes[key].copy()
        else:
            shape = screw_shapes[key] = fasteners.socket_head_screw(*key)
        out.screws.append({"id": sid, "shape": shape,
                           "transform": frame @ trans(0, 0, clamp), "designation": pick["designation"],
                           "into": j.into, "head_height": k})
        row["screw_id"] = sid
        out.rows.append(row)
    return out


def recheck(rows: list[dict], parts: dict[str, Any], world_shape) -> None:
    """Measure, on the finished parts, what each headed screw still clamps: every part of its stack is
    as thick round the screw as the plan found it, the ring under the head is there
    (`head_bearing_mm2`), and the parts touch from the head to the thread (`contacts`). What is missing
    goes into the row's notes; a screw whose head rests on less than half of its ring, whose stack lost
    a layer, or whose stack has a gap nothing fills, is no longer a clamp (`ok` False)."""
    for r in rows:
        if r["kind"] != "bolt" or not r.get("screw_id") or not r["stack"]:
            continue
        frame, hole, dk = np.array(r["frame"]), r["clearance_hole_mm"], fasteners.SOCKET_HEAD[r["size"]][0]
        ring = _ring(hole / 2, dk / 2, -0.001, REACH)
        for s in r["stack"]:
            ext = _extent(world_shape(parts[s["part"]]), frame, ring)
            if ext is None:
                r["ok"] = False
                r["notes"].append(f"nothing of {s['part']} is left under its head: another joint's cut took it away")
            elif abs(max(ext[0], 0.0) - s["from_mm"]) > 0.01 or abs(ext[1] - s["to_mm"]) > 0.01:
                r["ok"] = False
                r["notes"].append(f"{s['part']} was {s['to_mm'] - s['from_mm']:.2f} mm thick round the screw when its length was "
                                  f"chosen, and another joint's cut left {ext[1] - max(ext[0], 0.0):.2f} mm")
        # the slice of material just under the head, as an area
        thin, top = 0.01, r["clamp_mm"]
        slab = _ring(hole / 2, dk / 2, top - thin, top)
        area = 0.0
        for s in r["stack"]:
            if abs(s["to_mm"] - top) <= 1e-4:
                common = world_shape(parts[s["part"]]).moved(location(inverse(frame))).intersect(slab)
                area += common.Volume() / thin if common.Solids() else 0.0
        full = np.pi / 4 * (dk ** 2 - hole ** 2)
        r["head_bearing_mm2"], share = float(area), float(area / full)
        if share < HEAD_FULL and r["ok"]:
            r["ok"] = share >= HEAD_MIN
            r["notes"].append(f"only {100 * share:.0f} % of the ring under its head rests on material")
        if r["ok"]:
            _contact(r, parts, frame, dk, HEAD_MIN * full)


def _boxes_meet(p: cq.BoundBox, q: cq.BoundBox) -> bool:
    return all(getattr(p, f"{k}min") <= getattr(q, f"{k}max") and getattr(q, f"{k}min") <= getattr(p, f"{k}max") for k in "xyz")


def _contact_box(shape: cq.Shape) -> Bnd_Box:
    box = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, box, False)  # conservative bounds including shape tolerances, without meshing
    return box


def _rests(upper, lower, z: np.ndarray, near: cq.Shape | None = None) -> float:
    """Area (mm²) on which `upper` would press on `lower` when pushed against z: what the two share once
    it has moved PUSH, over how far it went in (PUSH less the distance between them before the push, measured
    on the solids). Exact for flat faces square to z that are all at one gap under PUSH. Never more than the
    true area; less where one solid of `upper` has seats at different gaps, because the smallest distance is
    used for all of them. A push of under 1e-6 mm is not divided by, so the last 1e-6 mm under PUSH reads as no
    contact. Faces that only slide past each other share nothing, and a round or sloped seat counts. With
    `near`, only inside that solid."""
    total = 0.0
    near_box = _contact_box(near) if near is not None else None
    lower_boxes = [(b.shape, _contact_box(b.shape)) for b in lower.world]
    for a in upper.world:
        moved = a.shape.translate(tuple(float(v) for v in -PUSH * z))
        moved_box = _contact_box(moved)
        if near_box is not None and moved_box.IsOut(near_box):
            continue
        candidates = [s for s, box in lower_boxes
                      if not moved_box.IsOut(box) and (near_box is None or not near_box.IsOut(box))]
        if not candidates:
            continue
        if near_box is not None:
            moved = moved.intersect(near)
        if not moved.Solids():
            continue
        exact = engine.exact_bbox(moved)
        for shape in candidates:
            if _boxes_meet(exact, engine.exact_bbox(shape)):
                common = moved.intersect(shape)
                volume = common.Volume() if common.Solids() else 0.0
                if volume <= 0.0:
                    continue
                # they share something after the push, so they were less than PUSH apart before it
                went_in = PUSH - min(float(moved.translate(tuple(float(v) for v in PUSH * z)).distance(shape)), PUSH)
                if went_in > 1e-6:
                    total += volume / went_in
    return float(total)


def _between(u: str, targets: list[str], parts: dict[str, Any], z: np.ndarray) -> tuple[list[str], list[str]] | None:
    """(the parts the screw does not go through that fill the space between u and `targets`, from u down:
    each rests on the next, always going against z; every target such a route ends on). None when no route
    ends on a target. Every route counts, not the first one found, so the answer does not depend on the order
    the parts are listed in: the names come back sorted."""
    others = [p for p in parts if p != u and p not in targets and (parts[p].kind == "made" or parts[p].interfaces)]   # no screws

    def on(a: str, b: str) -> bool:
        return _rests(parts[a], parts[b], z) >= TOUCH_MIN

    under: dict[str, list[str]] = {}      # u and every part reached from it: the others it rests on
    ends: dict[str, list[str]] = {}       # a part reached from u: the targets it rests on
    queue = [u]
    while queue:
        a = queue.pop(0)
        under[a] = [b for b in others if b != a and on(a, b)]
        if a != u:
            ends[a] = [t for t in targets if on(a, t)]
        queue += [b for b in under[a] if b not in under and b not in queue]
    carries = {a for a, ts in ends.items() if ts}      # on a route that ends on a target
    while True:
        more = {a for a, bs in under.items() if a not in carries and any(b in carries for b in bs)}
        if not more:
            break
        carries |= more
    if u not in carries:
        return None
    via = sorted(carries - {u})
    return via, [t for t in targets if any(t in ends[a] for a in via)]


def _contact(r: dict, parts: dict[str, Any], frame: np.ndarray, near: float, enough: float) -> None:
    """Whether one screw's stack is in contact from its head to its thread, on the finished solids.

    Every part under the head must rest on another one lower in the stack, or on the part that has the
    thread, and every part the head does not touch must be pressed by one above it. "Rests" is measured
    within `near` mm (one head diameter) of the axis and listed in `contacts`. Three cases are a
    warning, because the screw does clamp there: less than `enough` mm² near the screw; contact only further out
    (a relief round the screw); a part beside the screw that fills the gap. Anything else is a failure, and
    is kept in `open` ({upper, lower, gap_mm}, and area_mm2 where they touch on less than TOUCH_MIN) for the
    advice (repair.py).
    Two layers of one part (a split clamp) need not touch."""
    z = frame[:3, 2]
    zone = _rod(near, -REACH, REACH).moved(location(frame))
    base = r["into"] or r["at"].split(".", 1)[0]
    r["contacts"] = []
    rested: set[str] = {base}     # what something above presses on
    for s in r["stack"]:
        u = s["part"]
        below = sorted((t for t in r["stack"] if t["from_mm"] < s["from_mm"] - TOL), key=lambda t: -t["to_mm"])
        lower = [*dict.fromkeys([*(t["part"] for t in below), base])]
        split = u in lower
        areas = {t: _rests(parts[u], parts[t], z, zone) for t in lower if t != u}
        got = {t: a for t, a in areas.items() if a >= TOUCH_MIN}
        r["contacts"] += [{"upper": u, "lower": t, "area_mm2": a} for t, a in got.items()]
        rested.update(got)
        if split:
            continue
        if got:
            if sum(got.values()) < enough:
                r["notes"].append(f"only {sum(got.values()):.1f} mm² of {u} rests on {' and '.join(got)} near the screw")
            continue
        far = [t for t in lower if _rests(parts[u], parts[t], z) >= TOUCH_MIN]
        if far:
            rested.update(far)
            r["notes"].append(f"{u} rests on {' and '.join(far)} only further than {near:g} mm from the screw, so tightening it bends {u}")
            continue
        gap = s["from_mm"] - max((t["to_mm"] for t in below if t["to_mm"] <= s["from_mm"] + TOL), default=0.0)
        space = f"{gap:.2f} mm gap under {u}" if gap > 1e-4 else f"nothing of {u} rests on {lower[0]}"
        bridge = _between(u, lower, parts, z)
        if bridge:
            rested.update(bridge[1])   # only the parts a bridge ends on are pressed: a layer they all pass by is not
            r["notes"].append(f"{space}, filled beside the screw by {' and '.join(bridge[0])}: tightening it bends {u}")
            continue
        r["ok"] = False
        t, a = max(areas.items(), key=lambda x: x[1], default=(lower[0], 0.0))
        if a > 1e-6:                   # something of it is on the part below, too little to count
            r.setdefault("open", []).append({"upper": u, "lower": t, "gap_mm": float(max(gap, 0.0)), "area_mm2": float(a)})
            r["notes"].append(f"only {a:.2f} mm² of {u} rests on {t} round the screw, and less than {TOUCH_MIN:g} mm² does not "
                              "count as touching, so this screw holds nothing tight")
            continue
        r.setdefault("open", []).append({"upper": u, "lower": lower[0], "gap_mm": float(max(gap, 0.0))})
        r["notes"].append(f"{space}: {u} and {lower[0]} do not touch, so this screw holds nothing tight" if gap > 1e-4 else
                          f"{space}: they are level but not over each other round the screw, so this screw holds nothing tight")
    if not r["ok"]:
        return
    for s in r["stack"]:
        t = s["part"]
        if t in rested or s["to_mm"] >= r["clamp_mm"] - 1e-4:
            continue
        if any(o["from_mm"] > s["from_mm"] + TOL and _rests(parts[o["part"]], parts[t], z) >= TOUCH_MIN for o in r["stack"]):
            r["notes"].append(f"{t} is pressed only further than {near:g} mm from the screw")
        else:
            r["ok"] = False
            r["notes"].append(f"nothing presses on {t}: it is loose under the screw's head")
