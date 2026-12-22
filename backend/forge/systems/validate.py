"""Checks of a whole system against the job it has to do (`SystemSpec.duty`).

Every result says what it rests on. "measured": read from the placed solids. "calculated": a
closed-form formula, written out, over measured values and the listed assumptions. "not checked":
a number the calculation needs is not on record (a motor's mass or torque), and the check says
which. Nothing is filled in with a typical value.

Only the ground-contact check can refuse a change (`gate`): it is geometry. The others report, so
a visitor can raise the payload past what the motors hold and see the check fail.
"""
from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np

from .. import engine
from . import fits, plain, words
from .frames import location
from .library import LIBRARY

G = 9.80665            # m/s², standard gravity (ISO 80000-3)
LEVEL_TOL = 0.05       # mm: wheels count as standing on one plane within this
BELOW_TOL = 0.01       # mm
TILT_MAX = 5.0         # degrees: a support further off the ground than this much tilt is not part of the footprint
TOUCH_MESH = 0.05      # mm: the mesh of a support whose points are turned to the ground
FLAT_PLAY = fits.FLAT_MATCH    # mm between the bore's flat and the shaft's: more and the wheel knocks
STEPPER_MARGIN = 2.0   # rule of thumb: a stepper is sized to twice the torque it must deliver


def _up_frame(spec, parts) -> np.ndarray:
    """A rotation whose third row is the up direction, so `R @ p` has height as its z."""
    if spec.duty.up:
        pid, name = spec.duty.up.split(".", 1)
        z = (parts[pid].transform @ parts[pid].interfaces[name].matrix())[:3, 2]
    else:
        ground = spec.ground or spec.parts[0].id
        z = parts[ground].transform[:3, 2]
    z = z / np.linalg.norm(z)
    x = np.cross([0.0, 1.0, 0.0], z)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross([1.0, 0.0, 0.0], z)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z])


def _lowest(shape, R: np.ndarray) -> float:
    """Height of the shape's lowest point (exact geometry, not the mesh), to 1e-6 mm: below that it is the
    kernel's own padding and its approximation of the edge where two cylinders cross."""
    m = np.eye(4)
    m[:3, :3] = R
    return round(float(engine.exact_bbox(shape.moved(location(m))).zmin), 6)


def accurate(shape) -> tuple[float, np.ndarray]:
    """(volume, centre of volume), integrated adaptively to 1e-7. The kernel's quick rule, which `Volume()` and
    `Center()` use, is up to 2e-5 off on a large round face with a hole through it (a wheel's tread): enough to
    move the wheel's centre 0.00014 mm off its axis, and to give the same solid another volume once it is
    written to a STEP file and read back. About 10 ms for a part, 0.1 s for a gear."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g, 1e-7)
    c = g.CentreOfMass()
    return g.Mass(), np.array([c.X(), c.Y(), c.Z()])


def _centre(p, R: np.ndarray) -> np.ndarray:
    """Centre of volume of a part's solids, in the up frame."""
    v = np.array([c.shape.Volume() for c in p.world])
    pts = np.array([[c.shape.Center().x, c.shape.Center().y, c.shape.Center().z] for c in p.world])
    return R @ (pts * v[:, None]).sum(axis=0) / v.sum()


def _wheel_centre(p, R: np.ndarray, template: str | None = None) -> np.ndarray:
    """The centre of a wheel, in the up frame. FORGE's own wheel: its bore's origin, the middle of its tread
    (as strength.py takes it). Any other part: its centre of volume moved square onto the axis of its bore. A
    set screw's hole moves the centre of volume off the axis, and a web to one side moves it along."""
    c = _centre(p, R)
    bore = p.interfaces.get("bore")
    if bore is None:
        return c
    f = p.transform @ bore.matrix()
    o, z = R @ f[:3, 3], R @ f[:3, 2]
    return o if template == "wheel" else o + float((c - o) @ z) * z


def _hull(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Convex hull, counter-clockwise (Andrew's monotone chain)."""
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in pts))
    if len(pts) < 3:
        return pts
    def half(seq):
        out: list[tuple[float, float]] = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def tip_margin(hull: list[tuple[float, float]], cg: tuple[float, float]) -> float:
    """Distance from `cg` to the nearest edge of a counter-clockwise polygon: positive inside,
    negative outside."""
    best = math.inf
    for i, a in enumerate(hull):
        b = hull[(i + 1) % len(hull)]
        ex, ey = b[0] - a[0], b[1] - a[1]
        n = math.hypot(ex, ey)
        best = min(best, (ex * (cg[1] - a[1]) - ey * (cg[0] - a[0])) / n)
    return best


def tilt_to_touch(gap: float, away: float) -> float:
    """Degrees the base tilts before a support `gap` mm off the ground, `away` mm from the wheels' line, touches."""
    return math.degrees(math.atan2(max(gap, 0.0), away)) if away > 0 else (90.0 if gap > BELOW_TOL else 0.0)


def touch_deg(part, R: np.ndarray, ground: float, centres: list[np.ndarray]) -> float | None:
    """Degrees the base tilts before any of the part touches the ground (None: not within 90°). Two driven wheels:
    it pitches about their axle, a wheel's radius above the ground. Three or more: it tips over the edge of the area
    between them, on the ground. Every point of the part's mesh is turned, so the end that reaches the ground
    first decides, whichever it is."""
    m = np.eye(4)
    m[:3, :3] = R
    pts = np.vstack([np.array([v.toTuple() for v in c.shape.moved(location(m)).copy().tessellate(TOUCH_MESH, 0.3)[0]]) for c in part.world])
    h = pts[:, 2] - ground
    if h.min() <= BELOW_TOL:
        return 0.0
    feet = [(float(c[0]), float(c[1])) for c in centres]
    if len(_hull(feet)) == 2:
        a, b = centres[0], centres[-1]
        pivot = float((a[2] + b[2]) / 2 - ground)
        d = (b - a)[:2] / np.linalg.norm((b - a)[:2])
        x = np.abs((pts[:, 0] - a[0]) * d[1] - (pts[:, 1] - a[1]) * d[0])
    else:
        pivot, x = 0.0, np.array([_far(feet, (float(p[0]), float(p[1]))) for p in pts])

    def height(t):          # of each point once the base has tilted by t (radians) toward it
        return pivot + (h - pivot) * np.cos(t) - x * np.sin(t)

    grid = np.radians(np.arange(0.0, 90.0 + 1e-9, 0.25))
    lo, hi = 0.0, None
    for t0, t1 in zip(grid[:-1], grid[1:]):
        if (height(t1) <= 0).any():
            lo, hi = t0, t1
            break
    if hi is None:
        return None
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if (height(mid) <= 0).any() else (mid, hi)
    return math.degrees(hi)


def _far(wheels: list[tuple[float, float]], at: tuple[float, float]) -> float:
    """How far a point is from the wheels' line, or outside the area between three or more of them."""
    hull = _hull(wheels)
    if len(hull) >= 3:
        return max(0.0, -tip_margin(hull, at))
    (ax, ay), (bx, by) = hull[0], hull[-1]
    n = math.hypot(bx - ax, by - ay)
    return abs((bx - ax) * (at[1] - ay) - (by - ay) * (at[0] - ax)) / n if n > 1e-6 else math.hypot(at[0] - ax, at[1] - ay)


def _reaches(part, R: np.ndarray, one: np.ndarray, two: np.ndarray, radius: float) -> bool:
    """Can any of the part be turned down to the ground about the axle through `one` and `two` (wheel centres, in the
    up frame), `radius` above it? By the part's box, so only a sure no is a no."""
    m = np.eye(4)
    m[:3, :3] = R
    axle = (two - one) / max(float(np.linalg.norm(two - one)), 1e-9)
    for c in part.world:
        b = engine.exact_bbox(c.shape.moved(location(m)))
        for p in itertools.product((b.xmin, b.xmax), (b.ymin, b.ymax), (b.zmin, b.zmax)):
            if np.linalg.norm(np.cross(np.array(p) - one, axle)) >= radius:
                return True
    return False


def wheel_torque(mass_kg: float, radius_m: float, wheels: int, slope_deg: float, crr: float, accel: float) -> float:
    """Torque each driven wheel must deliver, N·m: (weight along the slope + rolling resistance
    + the force to accelerate) × wheel radius, shared equally."""
    th = math.radians(slope_deg)
    return mass_kg * (G * (math.sin(th) + crr * math.cos(th)) + accel) * radius_m / wheels


def running_torque(curve: dict, rpm: float) -> float | None:
    """The most torque (N·cm) a stepper gives at `rpm`, from its maker's pull-out curve: linear between
    the points, and never more than at a lower speed it has to pass on the way. Below the first
    point: the first point's. None past the last one."""
    pts = curve["points"]
    if rpm > pts[-1][0]:
        return None
    at = float(np.interp(rpm, [p[0] for p in pts], [p[1] for p in pts]))
    return min([at] + [t for n, t in pts if n <= rpm])


def _unknown(cid: str, title: str, why: str) -> dict:
    return {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False, "detail": why}


def _judge_drive(spec, wheels: list[dict], tau: float, rpm: float, hold: float, coupling: str, out: dict,
                 assumptions: list[str]) -> tuple[str, str]:
    """(status, sentence) for the torque `tau` (N·m) each wheel needs at `rpm`. The holding torque can only
    say no (a turning stepper has less); a pass takes the maker's curve at that speed and a wheel
    that is known to turn with its shaft. Margins go into `out`, what they rest on into `assumptions`."""
    if tau <= 1e-12:
        return "unknown", "Nothing is asked of the motors, so nothing is compared."
    k = out["margin"] = hold / tau
    ask = f"the rule of thumb used here asks for {STEPPER_MARGIN:g} times"
    held = f"The motor's holding torque, at standstill, is {hold * 100:.1f} N·cm, {words.factor(k, 1.0, STEPPER_MARGIN)} times that"
    if k < STEPPER_MARGIN:
        out["plain"] = plain.times("At standstill each motor holds", k, STEPPER_MARGIN, "the torque its wheel needs",
                                   "and a stepper delivers less once it turns")
        return ("warn" if k >= 1 else "fail"), f"{held}; {ask}, and a stepper delivers less once it turns."
    curves = {w["motor"]: LIBRARY[spec.part(w["motor"]).hardware].torque_curve if spec.part(w["motor"]).hardware else None
              for w in wheels}
    without = sorted(m for m, c in curves.items() if c is None)
    if without:
        return "unknown", (f"{held}. A stepper delivers less once it turns, and no torque-speed curve is on record for "
                           f"{', '.join(without)}, so whether it is enough at that speed is not judged.")
    if coupling != "pass":
        return "unknown", (f"{held}, but it is not established that the wheels turn with their shafts (see Wheels on their "
                           "shafts), so the drive is not judged.")
    run_at = {m: running_torque(c, rpm) for m, c in curves.items()}
    past = next((m for m, t in run_at.items() if t is None), None)
    if past:
        return "unknown", (f"{held}, but at {words.rpm(rpm)} rev/min the motor is past the end of its maker's torque curve "
                           f"({curves[past]['points'][-1][0]:g} rev/min), so its torque there is not known.")
    worst = min(run_at, key=run_at.get)
    curve, t = curves[worst], run_at[worst] / 100
    first = curve["points"][0][0]
    r = t / tau
    out |= {"running_torque_nm": t, "running_margin": r}
    out["plain"] = plain.times("At this speed each motor has", r, STEPPER_MARGIN, "the torque its wheel needs")
    assumptions += [f"torque while turning: {curve['source']}; typical values, measured with {curve['conditions']}: another "
                    "driver, supply or current setting gives another curve",
                    *([f"below {first:g} rev/min, where the curve starts, its first value is used"] if rpm < first else []),
                    "resonance, which can make a stepper lose steps at low speed, is not checked"]
    return ("pass" if r >= STEPPER_MARGIN else "warn" if r >= 1 else "fail"), (
        f"Turning that fast the motor gives up to {t * 100:.1f} N·cm (its maker's curve), {words.factor(r, 1.0, STEPPER_MARGIN)} times that; {ask}. {held}.")


def run(spec, parts: dict, values: dict[str, dict[str, Any]], mass: dict,
        joints: list[dict] | None = None) -> tuple[list[dict], dict | None]:
    """(checks, the numbers behind them) for the spec's duty; ([], None) without one. `joints`
    are the rows of the joint plan: which screw holds which parts."""
    duty = spec.duty
    if duty is None:
        return [], None
    if duty.kind == "gear_drive":
        from . import gears
        return gears.run(spec, parts, values)
    if duty.kind == "gripper":
        from . import gripper
        return gripper.run(spec, parts, values, joints or [])
    if duty.kind == "arm":       # its one row reads the finished build: arm.py, after the build
        return [], {"kind": duty.kind}
    if why := duty.twice():
        nothing = f"Not checked until the drives are corrected: {why}."
        return [_unknown("ground", "Ground contact", nothing), _unknown("coupling", "Wheels on their shafts", nothing),
                _unknown("stability", "Tipping", nothing),
                {"id": "drive", "title": "Drive torque", "status": "fail", "basis": "measured", "gate": True,
                 "detail": f"In the duty's drives, {why}. Correct them; until then nothing about the drive is calculated.",
                 "formula": "each motor and each wheel in one drive"}], {"kind": duty.kind, "withheld": why}
    R = _up_frame(spec, parts)
    checks: list[dict] = []
    out: dict[str, Any] = {"kind": duty.kind}

    # ---------------------------------------------------------------- ground contact (measured)
    wheels = []
    for d in duty.drives:
        w = parts[d.wheel]
        c = _wheel_centre(w, R, spec.part(d.wheel).template)
        low = min(_lowest(s.shape, R) for s in w.world)
        wheels.append({"wheel": d.wheel, "motor": d.motor, "low": low, "centre": c, "radius_mm": float(c[2] - low)})
    ground = min(w["low"] for w in wheels)
    uneven = [w for w in wheels if w["low"] - ground > LEVEL_TOL]
    driven = {d.wheel for d in duty.drives}
    below, rests = [], []
    for p in parts.values():
        if p.id in driven:
            continue
        low = min(_lowest(s.shape, R) for s in p.world)
        if low < ground - BELOW_TOL:
            below.append((p.id, ground - low))
        if p.id in duty.supports:
            c = _centre(p, R)
            rests.append({"part": p.id, "gap_mm": low - ground, "at": (float(c[0]), float(c[1])),
                          "touch_deg": touch_deg(p, R, ground, [w["centre"] for w in wheels])})
    feet = [(float(w["centre"][0]), float(w["centre"][1])) for w in wheels]
    high = [r for r in rests if r["touch_deg"] is None or r["touch_deg"] > TILT_MAX]
    never = [r["part"] for r in high if len(_hull(feet)) == 2
             and not _reaches(parts[r["part"]], R, wheels[0]["centre"], wheels[-1]["centre"], min(w["radius_mm"] for w in wheels))]
    contacts = feet + [r["at"] for r in rests if r not in high]
    hull = _hull(contacts)
    bad = bool(uneven or below)
    gaps = [r for r in rests if r["gap_mm"] > BELOW_TOL]
    if uneven:
        detail = ("The wheels do not stand on one plane: " + ", ".join(
            f"{w['wheel']} is {w['low'] - ground:.2f} mm higher" for w in uneven) + ".")
    elif below:
        detail = "; ".join(f"{pid} reaches {d:.2f} mm below the ground the wheels stand on" for pid, d in below[:3]) + "."
    else:
        detail = (f"{len(wheels)} wheels stand on one plane (within {LEVEL_TOL} mm); nothing else reaches below it."
                  + (" " + "; ".join(f"{r['part']} clears the ground by {r['gap_mm']:.2f} mm" for r in gaps) + "."
                     if gaps else ""))
    if not bad and len(hull) < 3:
        detail += (" Without supports that reach the ground its wheels are on one line, so it cannot stand by itself." if high else
                   " The wheels and supports are on one line, so it cannot stand by itself.")
    checks.append({"id": "ground", "title": "Ground contact", "basis": "measured", "gate": True,
                   "status": "fail" if bad else "warn" if len(hull) < 3 else "pass", "detail": detail,
                   **({} if bad else {"plain": f"The {len(wheels)} wheels stand on one plane, but what touches the ground is on one line: "
                                               "it cannot stand by itself." if len(hull) < 3 else
                                               f"The {len(wheels)} wheels stand on one plane; nothing else reaches below it."}),
                   "formula": "lowest point of each solid along the up direction (exact geometry)"})
    out["ground"] = {"wheels": [{"wheel": w["wheel"], "radius_mm": w["radius_mm"], "lift_mm": w["low"] - ground}
                                for w in wheels], "supports": rests}

    # ---------------------------------------------------------------- wheel on its shaft
    grips, slips, odd, rubs, short = [], [], [], [], []
    screwed = {}
    for d in duty.drives:
        screw = next((r for r in joints or [] if r.get("into") == d.wheel and r.get("press_on") == d.motor and r.get("pressed")), None)
        if screw:
            screwed[d.wheel] = screw
        wv, mv = values[d.wheel], values[d.motor]
        kind, across = wv.get("bore_type"), mv.get("shaft_flat_across")
        if kind == "round" and screw:
            rubs.append(f"{d.wheel} has a round bore, and the tip of its set screw ({screw['screw']}) rests on " + (
                "the shaft's flat: that one tip carries all the torque" if screw["tip_on_flat_mm2"] else
                "the round of the shaft: only friction under that tip carries the torque"))
        elif kind == "round":
            slips.append(f"{d.wheel} has a round bore {wv.get('bore_clearance', 0):g} mm larger than the shaft")
        elif kind == "d_shaft" and across:
            gap = (wv["bore_diameter"] + wv["bore_clearance"]) / 2 - wv["flat_depth"] - (across - mv["shaft_diameter"] / 2)
            on, how = fits.judge_flat(d.wheel, d.motor, fits.on_flat(parts[d.motor], mv, parts[d.wheel]), mv["shaft_diameter"])
            fit = f"{d.wheel}: {gap:.2f} mm between the bore's flat and the shaft's"
            if not fits.flats_meet(gap):
                slips.append(fit)
            else:
                {"ok": grips, "off": slips, "short": short, "unknown": odd}[on].append(f"{fit}, {how}" if on == "ok" else how)
        elif kind == "d_shaft":
            odd.append(f"{d.wheel} has a D-shaped bore, but no flat is on record for {d.motor}'s shaft")
        else:
            odd.append(f"{d.wheel}: a {kind} bore is not judged")
    coupling = "fail" if slips else "unknown" if odd else "warn" if rubs or short else "pass"
    checks.append({
        "id": "coupling", "title": "Wheels on their shafts", "gate": False,
        "basis": "not checked" if odd and not slips else "calculated",
        "status": coupling,
        **plain.field(
            "Nothing carries the torque: a wheel would turn on its shaft. Use a motor with a flat on its shaft and a "
            "D-shaped bore." if slips else None if odd else
            "Only the tip of a set screw carries the torque, and how much that holds is not calculated. Use a motor with a "
            "flat on its shaft and a D-shaped bore." if rubs else
            "Too little of a shaft's flat presses inside its wheel's bore. Push the wheel further onto its shaft, and keep "
            "openings off the flat in its bore." if short else
            "Each wheel's D-shaped bore sits on the flat of its motor's shaft, as drawn."),
        "detail": ("; ".join(slips) + ": nothing carries the torque, so the wheel would turn on its shaft. Use a motor "
                   "with a flat on its shaft and a D-shaped bore." if slips
                   else "; ".join(odd) + "." if odd
                   else "; ".join(rubs + grips) + ". How much that holds is not calculated; the wheel may turn on its shaft. "
                        "Use a motor with a flat on its shaft and a D-shaped bore." if rubs
                   else "; ".join(short + grips) + ". Push the wheel further onto its shaft, and keep openings off the flat in its bore." if short
                   else "Each wheel's D-shaped bore sits on the flat of its motor's shaft (" + "; ".join(grips)
                        + f"; up to {FLAT_PLAY} mm is accepted). That is the fit of the CAD solids. Assumed, not measured: a printed bore comes out 0.1 to 0.2 mm smaller (see the assumptions). The torque a flat carries is estimated in its own row, Torque through the flats."
                        + "".join(f" {w}'s set screw presses on " + (f"the flat too ({r['tip_on_flat_mm2']:.2f} mm² of its tip, measured)."
                                  if r["tip_on_flat_mm2"] else "the round of the shaft, not on its flat.") for w, r in screwed.items())
                        + (" Nothing but the fit keeps a wheel without a set screw that holds from sliding off its shaft."
                           if len(screwed) < len(duty.drives) else "")),
        "formula": "gap = (bore Ø + clearance) / 2 − flat depth − (shaft across flat − shaft Ø / 2); the length of flat "
                   "inside the bore is measured on the solids",
        **({"assumptions": ["a printed bore comes out 0.1 to 0.2 mm smaller than drawn: a rule of thumb, not a property of "
                            "your printer, material or print orientation; print one part and measure its bore"]} if coupling == "pass" else {})})

    # ---------------------------------------------------------------- mass with the payload
    missing = list(mass["without_mass"])
    m_kg = mass["made_g"] / 1000 + duty.payload_kg
    cg = None
    if mass["center_of_gravity"] is not None:
        own = R @ np.array(mass["center_of_gravity"])
        pay = own
        if duty.payload_kg and duty.payload_on:
            pid, name = duty.payload_on.split(".", 1)
            f = parts[pid].transform @ parts[pid].interfaces[name].matrix()
            pay = R @ f[:3, 3] + np.array([0.0, 0.0, duty.payload_height])
        cg = (own * mass["made_g"] / 1000 + pay * duty.payload_kg) / m_kg if m_kg else own
    out["mass_kg"] = m_kg
    out["missing_mass"] = missing
    need_mass = ("the mass of " + ", ".join(missing) + " is not on record. Enter it from the datasheet "
                 "(the part's Mass value) and this is calculated.") if missing else ""

    # ---------------------------------------------------------------- tipping (calculated)
    if missing:
        checks.append(_unknown("stability", "Tipping", "Not checked: " + need_mass))
    elif duty.payload_kg and duty.payload_height and not duty.payload_on:
        checks.append(_unknown("stability", "Tipping", f"Not checked: the payload's centre is {duty.payload_height:g} mm above something, but "
                               "the duty does not say what (payload_on)."))
    elif not bad and len(hull) < 3 and never:
        checks.append({"id": "stability", "title": "Tipping", "basis": "measured", "gate": False, "status": "fail",
                       "detail": f"{', '.join(never)} can never touch the ground, however far the base tilts on its wheels: "
                                 "nothing keeps it from tipping.",
                       "formula": "furthest point of the support from the axle against the wheel's radius"})
    elif not bad and len(hull) < 3 and high:
        checks.append(_unknown("stability", "Tipping", f"Not checked: the base would have to tilt more than {TILT_MAX:g}° before "
                               f"{', '.join(r['part'] for r in high)} touch{'es' if len(high) == 1 else ''} the ground, and how it stands then is not calculated."))
    elif bad or len(hull) < 3 or cg is None:
        checks.append(_unknown("stability", "Tipping", "Not checked: the machine does not stand on the ground (see Ground contact)."))
    else:
        d = tip_margin(hull, (float(cg[0]), float(cg[1])))
        h = float(cg[2] - ground)
        angle = math.degrees(math.atan2(d, h)) if h > 0 else 90.0
        ok = angle > duty.slope_deg
        checks.append({
            "id": "stability", "title": "Tipping", "basis": "calculated", "gate": False,
            "status": "pass" if ok and angle >= duty.slope_deg + 10 else "warn" if ok else "fail",
            **plain.field(None if d <= 0 else
                          f"It tips only beyond a {angle:.1f}° slope" + (f"; the duty asks for {duty.slope_deg:g}°." if duty.slope_deg else ".")
                          if ok and angle >= duty.slope_deg + 10 else
                          f"It tips beyond a {angle:.1f}° slope, less than 10° past the {duty.slope_deg:g}° the duty asks for." if ok else
                          f"It tips at a {angle:.1f}° slope; the duty asks for {duty.slope_deg:g}°."),
            "detail": (f"The centre of gravity ({m_kg:.2f} kg with the payload) is {h:.1f} mm above the ground and "
                       f"{d:.1f} mm inside the nearest edge of its footprint: it tips beyond a {angle:.1f}° slope"
                       + (f"; the duty asks for {duty.slope_deg:g}°." if duty.slope_deg else ".")
                       if d > 0 else
                       f"The centre of gravity lies {-d:.1f} mm outside its footprint: it falls over standing still."),
            "formula": "tip angle = atan(d / h): d from the centre of gravity to the nearest footprint edge, h its height",
            "assumptions": ["standing still, on a rigid slope in the worst direction",
                            "each purchased part's mass sits at the centre of its envelope",
                            "the payload is a point mass where the duty puts it",
                            "the footprint runs to the supports; the gap under them is ignored"]})
        out["stability"] = {"tip_angle_deg": angle, "cg_height_mm": h, "edge_distance_mm": d}

    # ---------------------------------------------------------------- drive (calculated)
    r_mm = [w["radius_mm"] for w in wheels]
    rpm = duty.speed_m_s / (2 * math.pi * (min(r_mm) / 1000)) * 60
    out["drive"] = {"wheel_rpm": rpm, "wheel_radius_mm": min(r_mm)}
    off_axis = []
    for w in wheels:  # the formula below is for a wheel directly on its motor's shaft
        m = parts[w["motor"]]
        sh = m.interfaces.get("shaft")
        if sh is None:
            off_axis.append(w["wheel"])
            continue
        f = m.transform @ sh.matrix()
        c = R.T @ w["centre"] - f[:3, 3]   # the wheel's centre from the shaft's origin, in the world
        if np.linalg.norm(c - (c @ f[:3, 2]) * f[:3, 2]) > 0.05:
            off_axis.append(w["wheel"])
    if missing:
        checks.append(_unknown("drive", "Drive torque", "Not checked: " + need_mass
                               + f" At {duty.speed_m_s:g} m/s the wheels turn at {words.rpm(rpm)} rev/min."))
    elif off_axis:
        checks.append(_unknown("drive", "Drive torque", f"Not checked: {', '.join(off_axis)} is not on its motor's shaft, "
                               "and a drive through gears or a belt is not calculated yet."))
    else:
        tau = wheel_torque(m_kg, max(r_mm) / 1000, len(wheels), duty.slope_deg, duty.rolling_resistance, duty.accel_m_s2)
        have = [float(values[w["motor"]].get("holding_torque_ncm") or 0) / 100 for w in wheels]
        out["drive"] |= {"torque_needed_nm": tau, "holding_torque_nm": min(have)}
        base = (f"Each of the {len(wheels)} driven wheels (radius {max(r_mm):.1f} mm, measured) needs {tau * 100:.1f} N·cm "
                f"to move {m_kg:.2f} kg up {duty.slope_deg:g}° while accelerating at {duty.accel_m_s2:g} m/s², and turns at "
                f"{words.rpm(rpm)} rev/min for {duty.speed_m_s:g} m/s. ")
        common = {"id": "drive", "title": "Drive torque", "gate": False,
                  "formula": "τ = m (g (sin θ + Crr cos θ) + a) r / n;  n = v / (2π r)",
                  "assumptions": [f"rolling resistance coefficient Crr = {duty.rolling_resistance:g}",
                                  "the wheels do not slip", "the load is shared equally by the driven wheels"]}
        if min(have) <= 0:
            checks.append(common | {"status": "unknown", "basis": "calculated", "detail": base
                                    + "The motors' torque is not on record, so this is not compared with it: enter the "
                                      "holding torque from the datasheet."})
        else:
            status, why = _judge_drive(spec, wheels, tau, rpm, min(have), coupling, out["drive"], common["assumptions"])
            checks.append(common | {"status": status, "basis": "calculated", "detail": base + why}
                          | plain.field(out["drive"].pop("plain", None)))
    return checks, out
