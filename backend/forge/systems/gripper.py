"""Checks of a "gripper" duty: a motor turns a gear, that gear turns a second one the other way,
and a finger is fastened to each gear, so the two fingers swing apart and together.

The system is built closed. To judge the open position the moving parts (each gear, its finger,
the screws that hold the two together, and the motor's shaft) are turned about their own axes and
the solids are measured again: nothing is read from parameters.

Measured, and able to refuse a change: the mesh, and that nothing overlaps on the way open.
Measured: the gap between the fingers closed and open. Calculated, with formula and assumptions:
the grip on the object at the width it has, with the fingers turned that far, from the motor's
holding torque; and the tooth-root stress. Not judged at all: see
NOT_CHECKED, which goes into the report as it is.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

import cadquery as cq
import numpy as np

from .. import assembly as asm
from .. import engine
from . import gears, plain, words
from .frames import inverse, location

G = 9.80665            # m/s², standard gravity (ISO 80000-3)
STEP_DEG = 10.0        # the way open is checked in steps no larger than this
BAND = 1.0             # mm: width of the strip of each finger the gap is measured between
REACH = 2000.0
MAX_CONE = math.radians(89)
FLAT_TOL = 1e-3        # mm: a finger's face counts as flat across the strip within this
NOT_CHECKED = ("Not checked: the positions between the ones listed; the fingers bending under the grip; what the "
               "two screws and the printed flat carry; the grip on anything but two parallel faces; how the "
               "motor is driven and whether it loses steps; any stop at the ends of travel.")


def _unknown(cid: str, title: str, why: str, **more) -> dict:
    return {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False, "detail": why} | more


def turn(origin: np.ndarray, axis: np.ndarray, deg: float) -> np.ndarray:
    """4×4 rotation by `deg` about the line through `origin` along the unit vector `axis`."""
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    t = math.radians(deg)
    m = np.eye(4)
    m[:3, :3] = np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * (k @ k)
    m[:3, 3] = origin - m[:3, :3] @ origin
    return m


def moved(group: dict, value: float) -> np.ndarray:
    """Where one group of a motion (see run: out["motion"]) is at `value` of the motion: a 4×4."""
    return turn(np.array(group["origin"], float), np.array(group["axis"], float), value * group["per_unit"])


def grip_force(torque_nmm: float, lever_a: float, lever_b: float, z_drive: int, z_driven: int, efficiency: float) -> float:
    """Force (N) each finger puts across the object. The motor's torque T is shared: finger A is on the
    motor's own gear (F × L_a), finger B is reached through the mesh (F × L_b × z1 / z2 / η)."""
    return torque_nmm / (lever_a + lever_b * z_drive / (z_driven * efficiency))


def lean(strip, inward: int, lever: float) -> float | None:
    """How far (degrees) a closed finger's inner face leans away from the other finger toward the tip,
    read from its contact strip in the finger's frame (x across, y along; `inward` is the sign of x
    toward the other finger). None when the face is not flat across the strip."""
    at, d = [], BAND / 2 - 0.05
    lo, hi = lever - d, lever + d
    # a contact line less than half the strip from the fingertip (or from the finger's other end): the
    # strip stops where the finger does, and the face is read on what there is of it
    box = engine.exact_bbox(strip)
    if box.ymax < hi + 0.05 - 1e-6:
        hi = box.ymax - 0.05
    if box.ymin > lo - 0.05 + 1e-6:
        lo = box.ymin + 0.05
    if hi - lo < 0.2:
        return None
    for y in (lo, (lo + hi) / 2, hi):
        cut = strip.intersect(cq.Workplane("XY").box(2 * REACH, 0.1, 2 * REACH).translate((0, y, 0)).val())
        try:
            bb = engine.exact_bbox(cut)
        except Exception:  # noqa: BLE001  nothing of the finger at this line: its face is not read
            return None
        at.append(bb.xmax if inward > 0 else -bb.xmin)
    if abs(at[0] + at[2] - 2 * at[1]) > FLAT_TOL:
        return None
    return math.degrees(math.atan2(at[0] - at[2], hi - lo))


def arms(sides: list[tuple[float, float, float]], s: int, friction: float) -> tuple[list[float], list[float]] | None:
    """([tan(φ − s δ) per finger], [A = y + s x tan(φ − s δ) per finger]) for a pull toward the tips (s = 1) or away
    from them (s = −1): what `hold` uses. None when a side cannot hold that way (the object is squeezed out)."""
    phi = math.atan(friction)
    share = [math.tan(min(phi - s * math.radians(d), MAX_CONE)) for *_, d in sides]
    if min(share) <= 0:
        return None
    return share, [y + s * x * v for (x, y, _), v in zip(sides, share)]


def hold(torque_nmm: float, sides: list[tuple[float, float, float]], z_drive: int, z_driven: int, efficiency: float,
         friction: float) -> tuple[float, float]:
    """(F, K) when the grip is about to slip: the force (N) each finger puts across the object, and what
    the two sides together hold along the fingers as a multiple of it, so F × K is the heaviest weight.
    `sides` is, per finger, (x, y, δ): the contact point from the finger's axis, x toward the other
    finger, and the tilt of its face from the object's side in degrees, positive when the faces open
    toward the tips.

    A tilted face pushes the object along the fingers, and friction (angle φ = atan μ) has to stop that
    first. For a pull toward the tips (s = 1) or away from them (s = −1) each side holds F tan(φ − s δ),
    which loads its finger with F A, A = y + s x tan(φ − s δ), about the axis. The weaker way counts.
    K = 0: the object is squeezed out, however hard the motor turns. A below 0 for the finger on the
    motor's gear: the pull closes it and so helps the motor. NaN: one way the object would drive the
    mesh backward (A of the other finger), or the whole would lock itself; neither is modelled."""
    ways = []
    for s in (1, -1):
        got = arms(sides, s, friction)
        if got is None:
            return 0.0, 0.0
        share, (a, b) = got
        known = b > 0 and a + b * z_drive / (z_driven * efficiency) > 0
        ways.append((grip_force(torque_nmm, a, b, z_drive, z_driven, efficiency) if known else math.nan, sum(share)))
    return (math.nan, math.nan) if any(math.isnan(f) for f, _ in ways) else min(ways, key=lambda w: w[0] * w[1])


def outline(shape, inward: int) -> np.ndarray:
    """Points all over a solid in its finger's frame, as (x toward the other finger, y along): its
    corners, and its round faces to a micrometre or so."""
    pts, _ = shape.copy().tessellate(1e-3, 0.05)        # a copy: meshing the solid itself would grow its BoundingBox
    return np.array([(inward * p.x, p.y) for p in pts])


def touch(points: np.ndarray, deg: float) -> tuple[float, float, float]:
    """Where a finger turned `deg` open meets a flat side square to the line between the axes:
    (x, y) from its axis, the furthest out when a whole stretch lies flat; and y of it when closed."""
    t = math.radians(deg)
    x, y = points[:, 0] * math.cos(t) - points[:, 1] * math.sin(t), points[:, 1] * math.cos(t) + points[:, 0] * math.sin(t)
    flat = np.flatnonzero(x > x.max() - 1e-6)
    i = flat[y[flat].argmax()]
    return float(x[i]), float(y[i]), float(points[i, 1])


def _apart(touching: list[list[np.ndarray]], i: int, axes: float, deg: float, ratio: float) -> float:
    """Distance across between outline `i` of the two fingers with the drive gear turned `deg`."""
    return float(axes) - touch(touching[0][i], deg)[0] - touch(touching[1][i], deg * ratio)[0]


def _frame(origin: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = u, v, np.cross(u, v), origin
    return m


def _groups(duty, parts: dict, joints: list[dict]) -> tuple[list[set[str]], dict[str, bool], list[str], list[tuple[str, str]]]:
    """Which parts turn with each gear: ([group A, group B] as part ids, finger → is it screwed to
    its gear, screws that tie a moving part to something that does not move with it, the
    (screw, part) pairs that overlap by design because the screw threads into the part)."""
    pairs = ((duty.drive_gear, duty.finger_a), (duty.driven_gear, duty.finger_b))
    groups = [{g, f} for g, f in pairs]
    held = {f: False for _, f in pairs}
    tied, threaded = [], []
    for r in joints:
        if r.get("kind") != "bolt" or not r.get("screw_id"):
            continue
        holds = r.get("ok", True)                   # a screw whose joint failed turns along but fastens nothing
        touched = {s["part"] for s in r.get("stack", [])} | {r["at"].split(".")[0]} | ({r["into"]} if r.get("into") else set())
        if r.get("into"):
            threaded.append((r["screw_id"], parts[r["into"]].world[0].name))
        for grp, (g, f) in zip(groups, pairs):
            if touched <= {g, f}:
                grp.add(r["screw_id"])
                held[f] = held[f] or (holds and touched == {g, f})
            elif touched & {g, f}:
                tied.append(f"{r['title']} fastens {', '.join(sorted(touched & {g, f}))} to "
                            f"{', '.join(sorted(touched - {g, f}))}")
    return groups, held, tied, threaded


def run(spec, parts: dict, values: dict[str, dict[str, Any]], joints: list[dict]) -> tuple[list[dict], dict]:
    duty = spec.duty
    out: dict[str, Any] = {"kind": duty.kind}
    checks: list[dict] = []
    mesh, numbers, state = gears.mesh(spec, parts, values, duty.drive_gear, duty.driven_gear, float(duty.open_deg))
    if mesh is None:
        return [_unknown("mesh", "Gear mesh", f"{state['not_a_gear']} is not a spur gear, so the gripper is not judged.")], out
    checks.append(mesh)
    out.update(numbers)
    z1, z2 = numbers["teeth"]
    M = values[duty.motor]
    torque = float(M.get("holding_torque_ncm") or 0)
    groups, held, tied, threaded = _groups(duty, parts, joints)

    # ---------------------------------------------------------------- what carries the torque
    grips, slips, odd, short = gears.on_flat(values, parts, duty.drive_gear, duty.motor)
    loose = [f"nothing fastens {f} to its gear: join them with bolt joints" for f, ok in held.items() if not ok]
    checks.append({
        "id": "coupling", "title": "Gear on the motor, fingers on the gears", "gate": False,
        "basis": "not checked" if odd and not slips and not loose else "calculated",
        "status": "fail" if slips or loose else "unknown" if odd else "warn" if short else "pass",
        **plain.field(None if slips or loose or odd or short else
                      "The drive gear sits on the flat of the motor's shaft, and each finger is screwed to its gear."),
        "detail": ("; ".join(slips + loose) + "." if slips or loose else "; ".join(odd) + "." if odd else
                   "; ".join(short) + "." if short else
                   "; ".join(grips) + f". Each finger is screwed to its gear, so {duty.driven_gear} only turns on "
                   "its shaft and no torque passes through that shaft. The torque the printed flat carries is "
                   "estimated in its own row, Torque through the flats; what the screws carry is not calculated."),
        "formula": "gap = bore Ø / 2 − flat depth − (shaft across flat − shaft Ø / 2); screws read from the joints"})

    # ---------------------------------------------------------------- the frame the fingers are measured in
    (oa, a1), (ob, _) = gears._axis(parts[duty.drive_gear]), gears._axis(parts[duty.driven_gear])
    d = ob - oa
    d = d - (d @ a1) * a1
    if state["bad"] or np.linalg.norm(d) < 1e-6:
        why = "The gears do not mesh, so the fingers' travel and grip are not judged."
        return checks + [_unknown(cid, title, why) for cid, title in (
            ("travel", "Way open"), ("jaw", "Jaw opening"), ("grip", "Grip force"), ("teeth", "Tooth strength"))], out
    u = d / np.linalg.norm(d)                       # from the drive gear's axis to the driven gear's
    v = np.cross(a1, u)
    fa, fb = parts[duty.finger_a].world[0].shape, parts[duty.finger_b].world[0].shape
    box = engine.exact_bbox(fa.moved(location(inverse(_frame(oa, u, v)))))
    if box.ymax < -box.ymin:                        # the fingers point the other way
        v = -v
    axis = np.cross(u, v)                           # turning +θ about it swings finger A away from finger B
    ob = oa + d                                     # the driven axis, in the drive gear's plane
    frames = [_frame(oa, u, v), _frame(ob, u, v)]
    levers, strips = [], []
    leans, lips = [], []                            # per finger with a strip: its face's lean there; does it stand out further on
    touching: list[list[np.ndarray]] = [[], []]     # outlines per finger: the strip; from the strip to the tip
    for shape, f, inward in zip((fa, fb), frames, (1, -1)):
        local = shape.moved(location(inverse(f)))
        lever = engine.exact_bbox(local).ymax - duty.contact_from_tip
        levers.append(lever)
        slab = cq.Workplane("XY").box(2 * REACH, BAND, 2 * REACH).translate((0, lever, 0)).val()
        strip = local.intersect(slab)
        try:
            ok = bool(strip.Solids()) and strip.Volume() > 1e-6
        except Exception:  # noqa: BLE001  an empty compound
            ok = False
        strips.append(strip.moved(location(f)) if ok and lever > 0 else None)
        if strips[-1] is not None:
            tilt = lean(strip, inward, lever)
            leans.append(tilt)
            on = cq.Workplane("XY").box(2 * REACH, REACH, 2 * REACH).translate((0, lever + (REACH - BAND) / 2, 0)).val()
            touching[len(leans) - 1] = [outline(strip, inward), outline(local.intersect(on), inward)]
            # turned so that the strip's face is square to the line between the axes, nothing further on may pass it
            lips.append(tilt is not None and touch(touching[len(leans) - 1][1], -tilt)[0] > touch(touching[len(leans) - 1][0], -tilt)[0] + 10 * FLAT_TOL)
    out.update({"lever_mm": levers, "open_deg": duty.open_deg})

    # the motion, as data: each group of solids turns about a line by `per_unit` degrees for every
    # degree of the drive gear. The checks below pose the solids from this, and so does the page.
    turning = [{"origin": oa.tolist(), "axis": axis.tolist(), "per_unit": 1.0},
               {"origin": ob.tolist(), "axis": axis.tolist(), "per_unit": -z1 / z2}]

    def pose(deg: float) -> tuple[np.ndarray, np.ndarray]:
        a, b = (moved(g, deg) for g in turning)
        return a, b

    # ---------------------------------------------------------------- the way open (measured, gates)
    moving: list[dict[str, Any]] = [{}, {}]         # component name → component, per group
    for grp, bucket in zip(groups, moving):
        for pid in (p for p in parts if p in grp):     # in the system's order: a set's order changes with the hash seed
            for c in parts[pid].world:
                bucket[c.name] = c
    motor = parts[duty.motor]
    shaft = motor.interfaces.get("shaft")
    shaft_turns = bool(shaft is not None and shaft.component and len(motor.world) > 1)
    if shaft_turns:
        c = motor.world_of(shaft)
        moving[0][c.name] = c
    if not tied:                                    # tied to something still: there is no motion to show
        out["motion"] = {
            "id": "open", "label": "Open", "kind": "turn", "unit": "°", "min": 0.0, "max": float(duty.open_deg),
            "of": duty.drive_gear,
            "groups": [g | {"components": sorted(bucket)} for g, bucket in zip(turning, moving)],
            "note": f"The turn of {duty.drive_gear} the checks measure: the same solids, about the same axes. "
                    "Only the angles named in Way open were checked for overlap."}
    everything = [c for p in parts.values() for c in p.world]
    still = [c for c in everything if c.name not in moving[0] and c.name not in moving[1]]
    skip = list(threaded)
    skip += [(x.name, y.name) for i, x in enumerate(still) for y in still[i + 1:]]          # measured closed already
    for bucket in moving:
        names = list(bucket)
        skip += [(x, y) for i, x in enumerate(names) for y in names[i + 1:]]                 # they turn as one
    if not shaft_turns:
        skip += [(c.name, parts[duty.drive_gear].world[0].name) for c in motor.world]
    steps = max(1, math.ceil(duty.open_deg / STEP_DEG - 1e-9))
    angles = [duty.open_deg * k / steps for k in range(1, steps + 1)]
    clashes, unverified, pairs = [], 0, 0
    for deg in angles:
        ta, tb = pose(deg)
        comps = list(still)
        for bucket, t in zip(moving, (ta, tb)):
            comps += [dataclasses.replace(c, shape=c.shape.moved(location(t))) for c in bucket.values()]
        got = asm.interference(comps, tuple(skip))
        pairs += got["pairs_checked"]
        unverified += len(got["unverified"])
        clashes += [(deg, c["a"], c["b"], c["volume_mm3"]) for c in got["clashes"]]
    at = ", ".join(f"{a:g}°" for a in angles)
    checks.append({
        "id": "travel", "title": "Way open", "basis": "measured", "gate": True,
        "status": "fail" if clashes or tied else "warn" if unverified else "pass",
        **plain.field(None if tied else
                      f"Opening to {duty.open_deg:g}° is blocked: at {clashes[0][0]:g}° {clashes[0][1]} and {clashes[0][2]} overlap."
                      if clashes else
                      f"The fingers open to {duty.open_deg:g}° without hitting anything, checked at {at}"
                      + (f"; {plain.pairs(unverified)} could not be verified." if unverified else ".")),
        "detail": ("; ".join(tied) + ": it cannot turn." if tied else
                   f"Turning {duty.drive_gear} to {duty.open_deg:g}° is blocked: " + "; ".join(
                       f"at {deg:g}° {a} and {b} overlap by {vol:.2f} mm³" for deg, a, b, vol in clashes[:3]) + "."
                   if clashes else
                   f"{duty.drive_gear} with {duty.finger_a} was turned to {at} and {duty.driven_gear} with "
                   f"{duty.finger_b} the other way by z1 / z2 of that: no moving part overlaps anything "
                   f"({pairs} pairs checked)."
                   + ("" if shaft_turns else f" {duty.motor} is one solid, so its shaft against the gear is left out.")
                   + (f" {unverified} pairs could not be verified." if unverified else ""))
                  + " " + NOT_CHECKED,
        "formula": "V(A ∩ B) for every pair with a moving part, the moving solids turned about their gear's axis"})
    out["travel"] = {"angles_deg": angles, "clashes": [{"deg": d_, "a": a, "b": b, "volume_mm3": vol} for d_, a, b, vol in clashes]}

    # ---------------------------------------------------------------- jaw opening (measured)
    # why the grip on the object is not established; None when the fingers were measured to reach it
    apart: str | None = None
    if None in strips:
        apart = "the contact line is not on both fingers"
        checks.append(_unknown("jaw", "Jaw opening", f"The contact line, {duty.contact_from_tip:g} mm back from the "
                               "fingertips, does not lie on both fingers, so the gap is not measured."))
        gap = wide = None
    else:
        ta, tb = pose(duty.open_deg)
        blocked = bool(clashes or tied)
        gap = asm.min_distance(strips[0], strips[1])
        wide = asm.min_distance(strips[0].moved(location(ta)), strips[1].moved(location(tb)))
        out["jaw"] = {"closed_mm": gap, "open_mm": wide}
        w = duty.object_width
        fits = gap <= w <= wide
        if not w:
            apart = "no object width is given, so it is not known that the fingers reach it"
        elif w < gap:
            apart = f"the object is {w:g} mm wide and the fingers stop {gap:.2f} mm apart, so they do not touch it"
        elif w > wide:
            apart = f"the object is {w:g} mm wide and the fingers open only {wide:.2f} mm, so it does not go between them"
        elif blocked:
            apart = "the way open is blocked (see Way open)"
        elif None in leans:
            apart = "a finger's face is not flat at the contact line, so which way it pushes the object is not known"
        elif any(lips):
            apart = "a finger stands out between the contact line and its tip, so where it touches the object is not known"
        elif any(_apart(touching, i, np.linalg.norm(d), duty.open_deg, z1 / z2) < w for i in (0, 1)):
            apart = "fully open, the fingers are closer than that between the contact line and the tips"
        checks.append({
            "id": "jaw", "title": "Jaw opening", "basis": "measured", "gate": False,
            "status": "unknown" if not w else "pass" if fits and not blocked else "fail",
            "plain": (f"Not checked: no object width is given. The fingers open from {gap:.2f} mm to {wide:.2f} mm." if not w else
                      "The way open is blocked (see Way open)." if fits and blocked else
                      f"The fingers open from {gap:.2f} mm to {wide:.2f} mm; the {w:g} mm object fits." if fits else
                      f"The object is {w:g} mm wide, thinner than the closed gap of {gap:.2f} mm." if w < gap else
                      f"The object is {w:g} mm wide; the fingers open only to {wide:.2f} mm."),
            "detail": (f"Between the fingers, {duty.contact_from_tip:g} mm back from their tips: {gap:.2f} mm closed "
                       f"(as built) and {wide:.2f} mm with {duty.drive_gear} turned {duty.open_deg:g}°. "
                       + ("No object width is given, so nothing is compared." if not w else
                          f"The object is {w:g} mm wide: " + (
                              "the way open is blocked (see Way open)." if fits and blocked else
                              "it fits." if fits else "it is thinner than the closed gap." if w < gap
                              else "the fingers do not open that far."))
                       + " The fingers swing, so their faces tilt as they open (see Grip force)."),
            "formula": f"smallest distance between a {BAND:g} mm strip of each finger at the contact line (exact geometry)"})

    # ---------------------------------------------------------------- grip force (calculated)
    title = "Grip force"
    if not torque:
        checks.append(_unknown("grip", title, f"No holding torque is on record for {duty.motor}, so the grip force is "
                               "not calculated. Choose a motor from the library that has one."))
    elif slips or loose or odd or short:
        checks.append(_unknown("grip", title, ("Nothing carries" if slips or loose else "It is not established that "
                               "anything carries") + " the motor's torque to both fingers (see Gear on the motor, fingers on the "
                               "gears), so no grip force is claimed."))
    elif state["cut"]:
        checks.append(_unknown("grip", title, "A joint cuts into the gears' teeth or the rim under them (see Gear mesh), so no grip force is claimed."))
    elif min(levers) <= 0:
        checks.append(_unknown("grip", title, "The contact line is not on the fingers, so there is no lever arm."))
    else:
        need_closed = duty.payload_kg * G / (2 * duty.friction)
        assumptions = [f"mesh efficiency {duty.efficiency:g}; friction coefficient {duty.friction:g} between finger and object",
                       "holding torque is at standstill with the motor powered; a stepper's torque falls with speed",
                       "rigid fingers; friction at the pivots is left out"]
        if apart:                                       # only what closed, parallel fingers could do
            force = grip_force(torque * 10.0, levers[0], levers[1], z1, z2, duty.efficiency)
            out["grip"] = {"force_n": force, "motor_holding_ncm": torque}
            said = (f"The motor holds {torque:g} N·cm. Closed and parallel, pressing {levers[0]:.1f} and {levers[1]:.1f} mm from "
                    f"their gears' axes (measured), the fingers would put {force:.2f} N on an object. ")
            checks.append(_unknown("grip", title, said + (f"That is not compared with the {need_closed:.2f} N the payload needs: "
                                   f"{apart}." if duty.payload_kg > 0 else "No payload is given, so nothing is compared."),
                                   basis="calculated", formula="F = T_hold / (L_a + L_b × z1 / (z2 × η))", assumptions=assumptions))
        else:
            # a small object sits in the contact strip; one that reaches the tips can meet them first. There a finger's
            # edge can also rest on the object's side, and then pushes square to that side, whatever the face's tilt.
            cases = []
            for i, square in ((0, False), (1, False), (1, True)):
                lo, hi = 0.0, float(duty.open_deg)      # the turn at which the fingers are the object's width apart
                while hi - lo > 1e-9:
                    mid = (lo + hi) / 2
                    lo, hi = (lo, mid) if _apart(touching, i, np.linalg.norm(d), mid, z1 / z2) > w else (mid, hi)
                at_ = [touch(t[i], a) for t, a in zip(touching, (hi, hi * z1 / z2))]
                tilts = [hi + leans[0], hi * z1 / z2 + leans[1]]
                used = [(x, y, 0.0 if square else t) for (x, y, _), t in zip(at_, tilts)]
                got = hold(torque * 10.0, used, z1, z2, duty.efficiency, duty.friction)
                cases.append((got, hi, tilts, [lever + duty.contact_from_tip - y0 for lever, (*_, y0) in zip(levers, at_)], used))
            # the weakest counts: squeezed out first, then one that cannot be calculated
            (force, share), hi, tilts, back, sides = min(cases, key=lambda c: (c[0][1] != 0, not math.isnan(c[0][0]), c[0][0] * c[0][1]))
            tilt, limit = max(map(abs, tilts)), math.degrees(math.atan(duty.friction))
            out["grip"] = {"motor_holding_ncm": torque, "turn_deg": hi, "face_tilt_deg": tilts, "from_tip_mm": back,
                           # where the load of each finger is, for the strength check (strength.gripper_statics): the contact
                           # (x, y, δ) per finger in its own frame, and the frame itself
                           "contacts": [[float(c) for c in t] for t in sides],
                           "frame": {"across": u.tolist(), "along": v.tolist(), "axis": axis.tolist(),
                                     "origins": [oa.tolist(), ob.tolist()]}}
            if share > 0:
                out["grip"]["force_n"] = force
            where = "at their tips" if max(back) < 0.05 else f"{max(back):.1f} mm from their tips"
            said = (f"At {w:g} mm the drive gear is turned {hi:.1f}° and the fingers touch the object {where}, their faces "
                    f"{tilt:.1f}° off its sides (measured; past {limit:.1f}° they push it out). ")
            common = {"id": "grip", "title": title, "basis": "calculated", "gate": False,
                      "formula": "φ = atan μ;  F = T_hold / (A_a + A_b × z1 / (z2 × η)), A = y + s x tan(φ − s δ);  "
                                 "F_needed = m g / (tan(φ − s δ_a) + tan(φ − s δ_b));  s = ±1, the weaker",
                      "assumptions": [*assumptions, "δ: a face's tilt off the object's side (0: an edge on it); (x, y): contact from the axis",
                                      "a flat-sided object this wide, at the contact line or from there to the tips (the weaker), no further back; "
                                      "friction alone holds it"]}
            if share <= 0:
                out["grip"]["margin"] = 0.0
                checks.append(common | {"status": "fail", "detail": said + "The object is squeezed out, however hard the motor turns.",
                                        "plain": "The object is squeezed out, however hard the motor turns."})
            elif math.isnan(force):
                checks.append(common | {"status": "unknown", "detail": said + "One way, the pull itself would turn a finger: "
                                        "what holds then is the mesh driven backward or locking, which is not modelled."})
            elif duty.payload_kg <= 0:
                checks.append(common | {"status": "unknown", "detail": said + f"The motor holds {torque:g} N·cm, so each finger "
                                        f"presses with {force:.2f} N. No payload is given, so nothing is compared.",
                                        "plain": f"Not checked: no payload is given. Each finger presses with {force:.2f} N."})
            else:
                need = duty.payload_kg * G / share
                k = force / need
                out["grip"] |= {"needed_n": need, "margin": k}
                ask = f"at least {gears.STEPPER_MARGIN:g}× is asked of a stepper"
                times = words.factor(k, 1.0, gears.STEPPER_MARGIN, places=2)
                checks.append(common | {
                    "status": "pass" if k >= gears.STEPPER_MARGIN else "warn" if k >= 1 else "fail",
                    "plain": (f"Each finger presses with {force:.2f} N, {'only ' if k < gears.STEPPER_MARGIN else ''}{times} times what holding "
                              f"{duty.payload_kg:g} kg needs; at least {gears.STEPPER_MARGIN:g} times is asked." if k >= 1 else
                              f"Each finger presses with {force:.2f} N, {times} times what holding {duty.payload_kg:g} kg needs: the object slips."),
                    "detail": said + f"The motor holds {torque:g} N·cm, so each finger presses with {force:.2f} N. Holding "
                              f"{duty.payload_kg:g} kg by friction needs {need:.2f} N from each: the motor has "
                              + (f"{times} times that; {ask}." if k >= 1 else f"{times} times that: the object slips.")})

    # ---------------------------------------------------------------- tooth root stress (Lewis)
    title = "Tooth strength"
    P = values[duty.drive_gear]
    if state["helical"] or abs(float(P["pressure_angle"]) - 20.0) > 1e-9:
        checks.append(_unknown("teeth", title, "The form factors FORGE has are for 20° spur teeth; this pair is not judged."))
    elif state["cut"]:
        checks.append(_unknown("teeth", title, gears.CUT_TEETH))
    elif not torque:
        checks.append(_unknown("teeth", title, f"No holding torque is on record for {duty.motor}, so the force on "
                               "the teeth is not known."))
    else:
        checks.append(gears.teeth_row(
            spec, values, duty.drive_gear, duty.driven_gear, torque * 10.0, state["shared"],
            f"With {gears.TOOTH_LOAD_FACTOR:g} × the motor's whole holding torque going through the mesh (finger A free, "
            "finger B blocked)", out))
    return checks, out
