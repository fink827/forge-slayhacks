"""Checks of a "gear_drive" duty: a motor, a pinion on its shaft, a gear it meshes with.

The mesh check is measured on the placed parts (where the two axes really are) and can refuse a
change. Torque and tooth stress are closed-form calculations with their assumptions listed; they
report and never refuse. Helical pairs and pressure angles other than 20° are not judged for tooth
stress: the form factors below are for 20° full-depth teeth only.
"""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq
import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

from ..materials import MATERIALS, strength_basis
from ..templates.gear import gear_geom, gear_solid
from . import fits, plain, words
from .frames import inverse, location

STEPPER_MARGIN = 2.0     # the same rule of thumb as for a wheeled base
CENTRE_TOL = 0.02        # of a module: how far the measured centre distance may be from the nominal one
PARALLEL_TOL = 0.01      # degrees between the two axes
MIN_CONTACT_RATIO = 1.2  # common design minimum for spur gears
TOOTH_SF = 2.0           # safety factor asked of the tooth root against the material's strength
TOOTH_LOAD_FACTOR = 2.0  # on the motor's holding torque: the same assumed factor as Shaft stress (strength.LOAD_FACTOR)
MIN_TOOTH_E_MPA = 1000.0  # under this modulus a tooth is outside the stiffness the Lewis stress is used for here (FORGE's cut-off)
TOOTH_CUT = 1e-3         # of a tooth: less than this gone is the kernel's rounding, not a cut
MAX_TURN = 6.0           # degrees a gear may turn on its shaft before the shape of the bore stops it

CUT_TEETH = "A joint cuts into the teeth or the rim under them (see Gear mesh), and the formula is for whole teeth."

# Lewis form factor Y for 20° full-depth involute teeth, by tooth count
# (Shigley's Mechanical Engineering Design, table 14-2). Between rows: linear.
LEWIS_Y = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303), (18, 0.309), (19, 0.314),
           (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337), (26, 0.346), (28, 0.353), (30, 0.359), (34, 0.371),
           (38, 0.384), (43, 0.397), (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460), (300, 0.472)]


def lewis_y(z: int) -> float | None:
    """Form factor for z teeth; None outside the table."""
    if z < LEWIS_Y[0][0] or z > LEWIS_Y[-1][0]:
        return None
    for (z0, y0), (z1, y1) in zip(LEWIS_Y, LEWIS_Y[1:]):
        if z0 <= z <= z1:
            return y0 + (y1 - y0) * (z - z0) / (z1 - z0)
    return None


def contact_ratio(m: float, z1: int, z2: int, alpha_deg: float, a: float) -> float:
    """Transverse contact ratio of two standard spur gears at centre distance a."""
    al = math.radians(alpha_deg)
    r1, r2 = m * z1 / 2, m * z2 / 2
    rb1, rb2 = r1 * math.cos(al), r2 * math.cos(al)
    ra1, ra2 = r1 + m, r2 + m
    aw = math.acos(min(1.0, (rb1 + rb2) / a))   # working pressure angle at this centre distance
    line = math.sqrt(max(ra1 ** 2 - rb1 ** 2, 0)) + math.sqrt(max(ra2 ** 2 - rb2 ** 2, 0)) - a * math.sin(aw)
    return line / (math.pi * m * math.cos(al))


def tooth_stress(torque_nmm: float, m: float, z: int, face: float) -> float | None:
    """Lewis bending stress at the tooth root, MPa: σ = F_t / (b m Y), F_t = T / r."""
    y = lewis_y(z)
    return None if y is None else (torque_nmm / (m * z / 2)) / (face * m * y)


def _unknown(cid: str, title: str, why: str) -> dict:
    return {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False, "detail": why}


def _axis(p, name: str = "bore"):
    f = p.transform @ p.interfaces[name].matrix()
    return f[:3, 3], f[:3, 2]


def pair_stress(spec, values: dict[str, dict[str, Any]], pinion: str, gear: str, torque_nmm: float,
                shared: float) -> tuple[list[tuple], float | None]:
    """Lewis stress in both gears with `torque_nmm` on the pinion: ([(part, MPa, safety factor, material, which
    strength: "yield" or "tensile", why not when it can't be judged)], the smaller safety factor). A row holds None
    where it can't be calculated: a tooth count outside the table, no strength on record, or a material too soft for
    the formula (`MIN_TOOTH_E_MPA`), with the reason last."""
    P, Gr = values[pinion], values[gear]
    m, z1, z2 = float(P["module"]), int(P["teeth"]), int(Gr["teeth"])
    rows, worst = [], None
    for pid, v, z in ((pinion, P, z1), (gear, Gr, z2)):
        y = lewis_y(z)
        mat = spec.part(pid).made_of
        strength, kind, _ = strength_basis(MATERIALS[mat])
        soft = float(MATERIALS[mat].get("e_mpa") or 0) < MIN_TOOTH_E_MPA
        why = (f"{pid} has {z} teeth, outside the form-factor table (12 to 300)" if y is None
               else f"no strength is on record for {MATERIALS[mat]['name']}" if not strength
               else f"{pid} is {MATERIALS[mat]['name']} (modulus {MATERIALS[mat].get('e_mpa'):g} MPa): too soft for the Lewis "
                    f"formula, which takes a stiff tooth; how far such a tooth bends is not calculated (FORGE's cut-off is "
                    f"{MIN_TOOTH_E_MPA:g} MPa)" if soft
               else "the faces do not lie beside each other" if shared <= 0 else None)
        if why:
            rows.append((pid, None, None, mat, kind, why))
            continue
        f_t = torque_nmm / (m * z1 / 2)                 # the same tooth force on both gears
        sigma = f_t / (min(shared, float(v["face_width"])) * m * y)
        sf = strength / sigma
        rows.append((pid, sigma, sf, mat, kind, None))
        worst = sf if worst is None else min(worst, sf)
    return rows, worst


def teeth_row(spec, values: dict[str, dict[str, Any]], pinion: str, gear: str, hold_nmm: float, shared: float,
              lead: str, out: dict) -> dict:
    """The "Tooth strength" row of a meshing pair: Lewis at `TOOTH_LOAD_FACTOR` × the motor's holding torque, each
    gear against its own material's strength, with which strength it is (yield, or tensile where no yield is on
    record) and where the figure comes from. "Not checked", with the reason, when either gear can't be judged."""
    title = "Tooth strength"
    rows, worst = pair_stress(spec, values, pinion, gear, TOOTH_LOAD_FACTOR * hold_nmm, shared)
    bad = [r[5] for r in rows if r[1] is None]
    if bad:
        return _unknown("teeth", title, "Not checked: " + "; ".join(bad) + ".")
    out["tooth_safety_factor"] = worst
    out["tooth_load_factor"] = TOOTH_LOAD_FACTOR
    sources = list(dict.fromkeys(
        f"{MATERIALS[mat]['name']}: {kind} strength {strength_basis(MATERIALS[mat])[0]:g} MPa, {strength_basis(MATERIALS[mat])[2]}"
        for _, _, _, mat, kind, _ in rows))
    return {
        "id": "teeth", "title": title, "basis": "calculated", "gate": False,
        "status": "pass" if worst >= TOOTH_SF else "warn" if worst >= 1.0 else "fail",
        "plain": plain.factor("The weakest gear tooth has", worst, TOOTH_SF, places=1),
        "detail": (f"{lead} the tooth-root bending stress is "
                   + " and ".join(f"{s_:.1f} MPa in {pid} ({MATERIALS[mat]['name']}, safety factor {words.factor(sf, 1.0, TOOTH_SF)} "
                                  f"against its {kind} strength)" for pid, s_, sf, mat, kind, _ in rows)
                   + f". A factor of {TOOTH_SF:g} or more is asked."),
        "formula": "F_t = load factor × T / (m z1 / 2);  σ = F_t / (b m Y)   (Lewis);  safety factor = strength / σ",
        "assumptions": [f"load factor {TOOTH_LOAD_FACTOR:g} on the motor's holding torque, the same as Shaft stress: an "
                        "assumption, not a measurement",
                        "the whole force on one tooth, at its tip; no stress concentration at the root",
                        "a steady load: no shock beyond the load factor, no fatigue, no wear",
                        *sources,
                        "the material's bulk strength; a printed tooth is weaker across its layers",
                        "form factor Y for 20° full-depth teeth (Shigley, table 14-2)"],
        "numbers": {"safety_factor": worst, "load_factor": TOOTH_LOAD_FACTOR,
                    "teeth": [{"part": pid, "sigma_mpa": s_, "safety_factor": sf, "strength_kind": kind}
                              for pid, s_, sf, _, kind, _ in rows]}}


def on_flat(values: dict[str, dict[str, Any]], parts: dict, gear: str,
            motor: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """How the gear `gear` is driven by `motor`'s shaft: (what grips, what slips, what is not judged,
    what has too little of the flat in it)."""
    P, M = values[gear], values[motor]
    slips, odd, grips, short = [], [], [], []
    kind, across = P.get("bore_type"), M.get("shaft_flat_across")
    if kind == "round":
        slips.append(f"{gear} has a round bore on the motor shaft")
    elif kind == "d_shaft" and across:
        gap = P["bore_diameter"] / 2 - P["flat_depth"] - (across - M["shaft_diameter"] / 2)
        fit = f"{gear}: {gap:.2f} mm between the bore's flat and the motor shaft's"
        on, how = fits.judge_flat(gear, motor, fits.on_flat(parts[motor], M, parts[gear]), M["shaft_diameter"])
        if not fits.flats_meet(gap):
            slips.append(fit)
        else:
            {"ok": grips, "off": slips, "short": short, "unknown": odd}[on].append(f"{fit}, {how}" if on == "ok" else how)
    elif kind == "d_shaft":
        odd.append(f"{gear} has a D-shaped bore, but no flat is on record for {motor}'s shaft")
    else:
        odd.append(f"{gear}: a {kind} bore is not judged")
    return grips, slips, odd, short


def _on_output(gear, shaft, bore_d: float, duty) -> tuple[str, str]:
    """`fits.judge_flat` for a D-shaped bore on the output shaft: a bore that stops on something other than a flat is
    not said to be driven by one."""
    si = shaft.interfaces.get("axis")
    patch = fits.flat_patch(shaft, si, gear, gear.interfaces["bore"], bore_d / 2) if si is not None else None
    if patch is None or patch["length_mm"] <= 1e-6:
        return "off", (f"{duty.gear} stops turning against {duty.output}, but no flat of its bore lies on a flat of the shaft "
                       f"(up to {fits.FLAT_MATCH:g} mm apart is accepted), so what carries the torque is not judged")
    return fits.judge_flat(duty.gear, duty.output, {"length_mm": patch["length_mm"], "whole_mm": fits.whole_length(patch)}, bore_d)


def free_turn(gear, shaft, limit: float = MAX_TURN) -> list[float | None]:
    """How far the placed gear can turn on the shaft part, each way, before its bore runs into it:
    [degrees one way, the other], to 0.05°; None when it still turns freely at `limit`. Measured
    on the solids, so it holds for a D, a double D or a hex alike. [0, 0] when the two already share material as
    placed: that is a collision, not a stop."""
    o, z = _axis(gear)
    reach = float(gear.interfaces["bore"].diameter) / 2 + 1.0    # the gear round its bore is all that can touch
    core_f = gear.transform @ gear.interfaces["bore"].matrix()
    rod = cq.Workplane("XY").circle(reach).extrude(2000, both=True).val().moved(location(core_f))
    core = gear.world[0].shape.intersect(rod)
    a, b = cq.Vector(*o), cq.Vector(*(o + z))

    def hits(deg: float) -> bool:
        common = core.rotate(a, b, deg).intersect(shaft.world[0].shape)
        return bool(common.Solids()) and common.Volume() > 1e-6

    if hits(0.0):
        return [0.0, 0.0]
    out: list[float | None] = []
    for sign in (1, -1):
        if not hits(sign * limit):
            out.append(None)
            continue
        lo, hi = 0.0, limit
        while hi - lo > 0.05:
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if hits(sign * mid) else (mid, hi)
        out.append(hi)
    return out


def _volume(shape) -> float:
    return sum(s.Volume() for s in shape.Solids())


def _faces_beyond(shape, r: float) -> tuple[int, float]:
    """How many faces of a gear (axis z) may reach further than r from its axis (by their boxes), and the
    area of those that are not its flat ends."""
    n, area = 0, 0.0
    for f in shape.Faces():
        box = Bnd_Box()
        BRepBndLib.Add_s(f.wrapped, box, False)
        x0, y0, _, x1, y1, _ = box.Get()
        if math.hypot(x0 + x1, y0 + y1) / 2 + math.hypot(x1 - x0, y1 - y0) / 2 > r:
            n += 1
            area += 0.0 if f.geomType() == "PLANE" and abs(f.normalAt().z) > 0.999 else f.Area()
    return n, area


def cut_teeth(part, v: dict[str, Any], z0: float, z1: float, toward: np.ndarray, arc: float) -> tuple[int, int]:
    """What the joints took from the teeth of a placed gear: (teeth more than half gone, other teeth
    cut into, or with the rim cut within a module under them). The finished solid is compared with the
    whole gear between z0 and z1 along its axis, for the teeth within `arc` radians of `toward` (world)."""
    if not part.cuts:
        return 0, 0
    m, z = float(v["module"]), int(v["teeth"])
    g = gear_geom(m, z, v["pressure_angle"], v["helix_angle"])
    whole = getattr(part, "gear_body", None)
    if whole is None:
        whole = gear_solid(m, z, v["pressure_angle"], v["backlash"], v["face_width"],
                           v["helix_angle"], 1 if v["helix_hand"] == "right" else -1)
    mine = part.world[0].shape.moved(location(inverse(part.transform)))
    (n, area), (n0, area0) = (_faces_beyond(s, g["rf"] - m) for s in (mine, whole.clean()))
    if n == n0 and abs(area - area0) < 1e-6 * area0:    # a hole there adds a face, a missing tooth takes area away
        return 0, 0
    ring = cq.Workplane("XY", origin=(0, 0, z0)).circle(g["ra"] + 1).circle(g["rf"] - m).extrude(z1 - z0).val()
    band = whole.intersect(ring)
    lost = band.cut(mine)
    core = cq.Workplane("XY", origin=(0, 0, z0 - 1)).circle(g["rf"]).extrude(z1 - z0 + 2).val()
    tooth, pitch = _volume(band.cut(core)) / z, 2 * math.pi / z
    if _volume(lost) < TOOTH_CUT * tooth:
        return 0, 0
    d = part.transform[:3, :3].T @ toward
    at, gone, nicked = math.atan2(d[1], d[0]), 0, 0
    twist = (1 if v["helix_hand"] == "right" else -1) * (z0 + z1) / 2 * math.tan(g["beta"]) / g["r"]
    for k in range(z):                                  # a tooth is centred on +x at z = 0
        c = k * pitch + twist
        if abs(math.remainder(c - at, 2 * math.pi)) > arc + pitch / 2:
            continue
        far = 2 * g["ra"]
        wedge = (cq.Workplane("XY", origin=(0, 0, z0 - 1)).polyline([(0, 0), *((far * math.cos(c + s * pitch / 2), far * math.sin(c + s * pitch / 2))
                 for s in (-1, 1))]).close().extrude(z1 - z0 + 2).val())
        piece = lost.intersect(wedge)
        if _volume(piece) < TOOTH_CUT * tooth:
            continue
        if _volume(piece.cut(core)) > 0.5 * tooth:
            gone += 1
        else:
            nicked += 1
    return gone, nicked


def mesh(spec, parts: dict, values: dict[str, dict[str, Any]], pinion: str, gear: str,
         travel: float | None = None) -> tuple[dict | None, dict, dict]:
    """The mesh of two placed spur gears: (the check, the numbers, what later checks need).
    The check is None when one of the two is not a spur gear. `travel`: how far (degrees) the pinion
    turns from here, either way; None: right round, so every tooth is needed."""
    P, Gr = values[pinion], values[gear]
    out: dict[str, Any] = {}
    is_gear = [pid for pid in (pinion, gear) if spec.part(pid).template != "spur_gear"]
    if is_gear:
        return None, out, {"not_a_gear": is_gear[0]}
    m, z1, z2, alpha = float(P["module"]), int(P["teeth"]), int(Gr["teeth"]), float(P["pressure_angle"])
    ratio = z2 / z1
    out.update({"ratio": ratio, "module": m, "teeth": [z1, z2]})

    # ---------------------------------------------------------------- the mesh (measured)
    bad, notes = [], []
    if abs(Gr["module"] - m) > 1e-9:
        bad.append(f"the modules differ ({m:g} and {Gr['module']:g} mm), so the teeth have different pitches")
    if abs(Gr["pressure_angle"] - alpha) > 1e-9:
        bad.append(f"the pressure angles differ ({alpha:g}° and {Gr['pressure_angle']:g}°)")
    b1, b2 = float(P.get("helix_angle") or 0), float(Gr.get("helix_angle") or 0)
    helical = bool(b1 or b2)
    if abs(b1 - b2) > 1e-9:
        bad.append(f"the helix angles differ ({b1:g}° and {b2:g}°)")
    elif helical and P.get("helix_hand") == Gr.get("helix_hand"):
        bad.append(f"both are {P.get('helix_hand')}-hand: helical gears on parallel shafts need opposite hands, not the same hand")
    (o1, a1), (o2, a2) = _axis(parts[pinion]), _axis(parts[gear])
    tilt = math.degrees(math.acos(min(1.0, abs(float(a1 @ a2)))))
    d = o2 - o1
    centre = float(np.linalg.norm(d - (d @ a1) * a1))
    nominal = m * (z1 + z2) / 2 / math.cos(math.radians(b1))     # module is measured square to the teeth
    if tilt > PARALLEL_TOL:
        bad.append(f"the two axes are {tilt:.2f}° out of parallel")
    elif abs(centre - nominal) > CENTRE_TOL * m:
        bad.append(f"the axes are {centre:.3f} mm apart; these teeth need {nominal:.3f} mm")
    # how much of the two faces lie beside each other along the axis
    s1, s2 = 0.0, float(d @ a1)
    w1, w2 = float(P["face_width"]), float(Gr["face_width"]) * (1 if float(a1 @ a2) > 0 else -1)
    lo, hi = max(min(s1, s1 + w1), min(s2, s2 + w2)), min(max(s1, s1 + w1), max(s2, s2 + w2))
    shared = max(0.0, hi - lo)
    narrow = min(float(P["face_width"]), float(Gr["face_width"]))
    if not bad and shared < 0.5 * narrow:
        bad.append(f"only {shared:.1f} mm of the two tooth faces lie beside each other")
    elif not bad and shared < narrow - 0.01:
        notes.append(f"only {shared:.1f} of {narrow:g} mm of the narrower face is in mesh")
    # the teeth themselves: the formulas above and below are for whole ones, and a joint can cut them away
    cut = False
    if not bad:
        tips = [gear_geom(m, z, alpha, b1)["ra"] for z in (z1, z2)]
        for pid, v, o, a, way, ra, rb, turn in ((pinion, P, o1, a1, d, *tips, 1.0), (gear, Gr, o2, a2, -d, *tips[::-1], z1 / z2)):
            ends = sorted(float((o1 + a1 * s - o) @ a) for s in (lo, hi))
            # the two tip circles cross this far either side of the line between the axes
            reach = math.acos(max(-1.0, min(1.0, (centre ** 2 + ra ** 2 - rb ** 2) / (2 * centre * ra))))
            arc = math.pi if travel is None else reach + math.radians(travel * turn)
            gone, nicked = cut_teeth(parts[pid], v, *ends, way, arc)
            if gone:
                bad.append(f"{gone} of the {v['teeth']} teeth of {pid} are more than half cut away by a joint")
            elif nicked:
                cut = True
                notes.append(f"a joint cuts into {nicked} of the teeth of {pid}, or the rim under them, so what they carry is not judged")
            if gone or nicked:
                out.setdefault("teeth_cut", {})[pid] = gone + nicked
    eps = None
    if not bad and not helical:
        eps = contact_ratio(m, z1, z2, alpha, centre)
        out["contact_ratio"] = eps
        if eps < MIN_CONTACT_RATIO:
            notes.append(f"the contact ratio is {eps:.2f}, under the usual minimum of {MIN_CONTACT_RATIO}")
    out.update({"centre_distance_mm": centre, "centre_nominal_mm": nominal, "face_in_mesh_mm": shared})
    if helical and not bad:
        notes.append("helical teeth: their contact ratio and their push along the shaft are not judged")
    rule = "m (z1 + z2) / (2 cos β)" if helical else "m (z1 + z2) / 2"
    check = ({
        "id": "mesh", "title": "Gear mesh", "basis": "measured", "gate": True,
        "status": "fail" if bad else "warn" if notes else "pass",
        "plain": (f"The gears do not mesh: {bad[0]}." if bad else
                  f"The gears mesh ({z1} and {z2} teeth, ratio {ratio:.3g} : 1), with a remark: {notes[0]}." if notes else
                  f"The gears mesh: {z1} and {z2} teeth, a ratio of {ratio:.3g} : 1."),
        "detail": ("The gears do not mesh: " + "; ".join(bad) + "." if bad else
                   f"Module {m:g}, {z1} and {z2} teeth: the axes are parallel and {centre:.3f} mm apart "
                   f"({rule} = {nominal:.3f}); {shared:.1f} mm of face in mesh"
                   + (f"; contact ratio {eps:.2f}" if eps is not None else "") + ". Ratio "
                   f"{ratio:.3g} : 1." + (" " + "; ".join(notes).capitalize() + "." if notes else "")
                   + " That no tooth cuts into another is measured under Interference."),
        "formula": f"a = {rule};" + ("" if helical else "  ε = (√(ra1² − rb1²) + √(ra2² − rb2²) − a sin α) / (π m cos α)")})
    # "mid": where the middle of the face in mesh is, in mm along the pinion's axis from its bore's origin
    return check, out, {"bad": bool(bad), "cut": cut, "shared": shared, "helical": helical, "mid": (lo + hi) / 2}


def run(spec, parts: dict, values: dict[str, dict[str, Any]]) -> tuple[list[dict], dict]:
    duty = spec.duty
    P, Gr, M = values[duty.pinion], values[duty.gear], values[duty.motor]
    checks: list[dict] = []
    out: dict[str, Any] = {"kind": duty.kind}
    check, numbers, state = mesh(spec, parts, values, duty.pinion, duty.gear)
    if check is None:
        why = f"{state['not_a_gear']} is not a spur gear, so the mesh, the torque and the teeth are not judged."
        return [_unknown("mesh", "Gear mesh", why)], out
    checks.append(check)
    out.update(numbers)
    (z1, z2), ratio, alpha = numbers["teeth"], numbers["ratio"], float(P["pressure_angle"])
    bad, shared, helical = state["bad"], state["shared"], state["helical"]

    # ---------------------------------------------------------------- gears on their shafts
    grips, slips, odd, loose = on_flat(values, parts, duty.pinion, duty.motor)
    if duty.output:
        turn = free_turn(parts[duty.gear], parts[duty.output])
        out["gear_free_turn_deg"] = turn
        on = how = None
        if None not in turn and max(turn) > 0 and Gr.get("bore_type") == "d_shaft":
            on, how = _on_output(parts[duty.gear], parts[duty.output], float(Gr["bore_diameter"]), duty)
        if None not in turn and max(turn) <= 0:
            odd.append(f"{duty.gear} and {duty.output} share material as they are placed (see Interference between parts), so whether one "
                       "turns the other is not judged")
        elif on in ("off", "unknown"):
            odd.append(how)
        elif on == "short":
            loose.append(how)
        elif None not in turn:
            grips.append(f"{duty.gear}: its bore meets the flat of {duty.output} within {max(turn):.1f}° of turning either "
                         "way (measured), so the shapes carry the torque")
        elif Gr.get("bore_type") == "round":
            loose.append(f"{duty.gear} has a round bore on {duty.output}: only friction carries the torque to the shaft. "
                         "It needs a flat on both, a pin or adhesive; a set screw on a round shaft adds friction, no more")
        else:
            loose.append(f"{duty.gear} turns more than {MAX_TURN:g}° on {duty.output} before its {Gr.get('bore_type')} bore "
                         "meets anything: the shaft has no shape to match")
    coupling = "fail" if slips else "warn" if loose else "unknown" if odd else "pass"
    checks.append({
        "id": "coupling", "title": "Gears on their shafts", "gate": False,
        "basis": "not checked" if odd and not slips and not loose else "calculated",
        "status": coupling,
        **plain.field("Nothing carries the motor's torque into the pinion." if slips else None if loose or odd else
                      "The flats of the shafts sit in the gears' bores, so the shapes carry the torque."),
        "detail": ("; ".join(slips) + ": nothing carries the motor's torque into the pinion." if slips
                   else "; ".join(grips + loose + odd) + "." + ("" if loose or odd else
                        " The torque a flat carries is estimated in its own row, Torque through the flats.")),
        "formula": "gap = bore Ø / 2 − flat depth − (shaft across flat − shaft Ø / 2); on the output shaft: the gear "
                   "turned on the solids until it runs into the shaft"})

    # ---------------------------------------------------------------- torque at the output
    hold = float(M.get("holding_torque_ncm") or 0)
    if not hold:
        checks.append(_unknown("drive", "Output torque", f"No holding torque is on record for {duty.motor}, so the "
                               "torque at the output is not calculated. Choose a motor from the library that has one."))
    elif bad:
        checks.append(_unknown("drive", "Output torque", "The gears do not mesh, so no torque at the output is claimed."))
    # a torque that is too little whatever carries it is still said (a fail); anything better needs the torque to arrive
    elif (coupling != "pass" or state["cut"]) and not hold * ratio * duty.efficiency < duty.load_torque_ncm:
        checks.append(_unknown("drive", "Output torque", "It is not established that the motor's torque reaches the output (see "
                               + ("Gears on their shafts" if coupling != "pass" else "Gear mesh") + "), so no torque there is claimed."))
    else:
        t_out = hold * ratio * duty.efficiency
        out.update({"motor_holding_ncm": hold, "output_holding_ncm": t_out, "load_ncm": duty.load_torque_ncm})
        if duty.load_torque_ncm <= 0:
            checks.append({**_unknown("drive", "Output torque", f"At most {t_out:.0f} N·cm at the output with the motor "
                                      "at standstill; no load torque is given, so nothing is compared."),
                           "formula": "T_out = T_hold × z2 / z1 × η"})
        else:
            margin = t_out / duty.load_torque_ncm
            out["margin"] = margin
            checks.append({
                "id": "drive", "title": "Output torque", "basis": "calculated", "gate": False,
                "status": "pass" if margin >= STEPPER_MARGIN else "warn" if margin >= 1 else "fail",
                "plain": plain.times("At standstill the output has", margin, STEPPER_MARGIN, "the torque the load needs",
                                     "under that it may stall or lose steps"),
                "detail": (f"The load needs {duty.load_torque_ncm:g} N·cm at the output. The motor holds {hold:g} N·cm; "
                           f"through {z1} : {z2} teeth that is {t_out:.1f} N·cm, {words.factor(margin, 1.0, STEPPER_MARGIN)} times the load"
                           + (f" (at least {STEPPER_MARGIN:g}× is asked of a stepper)." if margin >= STEPPER_MARGIN
                              else f". At least {STEPPER_MARGIN:g}× is asked of a stepper: under that it may stall or lose steps."
                              if margin >= 1 else f": at the assumed mesh efficiency of {duty.efficiency:g} the motor cannot hold the load.")),
                "formula": "T_out = T_hold × z2 / z1 × η;  margin = T_out / T_load",
                "assumptions": [f"mesh efficiency {duty.efficiency:g}", "holding torque is at standstill; a stepper's "
                                "torque falls with speed, and the duty gives no speed to judge it at",
                                "bearing friction is left out"]})

    # ---------------------------------------------------------------- tooth root stress (Lewis)
    title = "Tooth strength"
    if helical or abs(alpha - 20.0) > 1e-9:
        checks.append(_unknown("teeth", title, "The form factors FORGE has are for 20° spur teeth; this pair is not judged."))
    elif not hold:
        checks.append(_unknown("teeth", title, f"No holding torque is on record for {duty.motor}, so the force on "
                               "the teeth is not known."))
    elif bad:
        checks.append(_unknown("teeth", title, "The gears do not mesh, so the teeth are not judged."))
    elif state["cut"]:
        checks.append(_unknown("teeth", title, CUT_TEETH))
    else:
        # N·cm → N·mm; the most the motor can put on the pinion, times the load factor
        checks.append(teeth_row(spec, values, duty.pinion, duty.gear, hold * 10.0, shared,
                                f"At {TOOTH_LOAD_FACTOR:g} × the motor's holding torque", out))
    return checks, out
