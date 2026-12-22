"""Whether an arm's motors can hold it: one calculated row, "Holding torque", run after the build on its measured solids.

What each motor carries is read from the machine, never from its name, the way motion.py reads what turns: what is fixed
to a motor's shaft turns with it, a gear in mesh turns at the ratio of the teeth, and a motor screwed to a part that turns
rides on it with everything on its own shaft. So every motor is a joint, and "beyond" it is what it turns and whatever rides
on that.

For each joint the weight beyond it is put where it pulls hardest: every joint further out turned so that the arm reaches
furthest from this joint's axis. With M = |Σ mᵢ rᵢ| (kg·mm; rᵢ is each mass's distance from the axis, as a vector across
it), holding it still takes T = g · M · sin β, where β is the angle between the axis and straight up: nothing about an
upright axis (the weight bends the shaft and loads the bearings, it does not turn them), all of it about an axis that lies
level. Both are said: the torque as the machine is drawn, which decides the row, and the torque with the axis lying
level, the arm stretched out level, which is the most it can ever be.

The masses are the ones the build measures: each made solid's volume times its material's density, each purchased part's
datasheet mass at the centre of its envelope. A purchased part with no mass on record leaves the row "not checked", unless
what is known is already more than the motor holds. The motor's torque is its holding torque from the library, through any
gears at the ratio of their teeth and an assumed mesh efficiency. A motor with no torque on record is never passed: its
joint is "not checked", and the row says what it would have to hold. The one exception is a joint that is asked nothing at
all (an upright axis as drawn): no number is needed to say that it holds.

A motor's torque only holds what is fixed to its shaft. Where nothing in the design fixes a part there (a round hole on a
round shaft, or a part that only lies where a mate put it) the torque is still compared, as if it were fixed, and the row
warns and says so: enough torque is not a pass while nothing carries it. Too little torque fails whatever carries it.

A failed row refuses a change (`gate`): the motor holds less than the arm needs standing still, by the masses measured.
Under MARGIN times the need it warns. With no duty the arm holds its own weight; a duty of kind "arm" adds a load at the
tool end and may tip the machine (spec.ArmDutySpec)."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import engine
from ..materials import MATERIALS
from . import motion, plain, words
from .validate import G

log = logging.getLogger(__name__)

CID, TITLE = "arm_hold", "Holding torque"
MARGIN = 1.5             # FORGE's own margin for a motor that only has to hold still; not a standard
GATE = True              # a clear fail refuses a change
SHOW_NCM = 0.1           # with no duty the row is shown when some shaft, lying level, would be asked this much: under it nothing arm-like hangs there
NOTHING_NCM = 0.005      # under this a joint is asked nothing (an upright axis; a balanced wheel)
MESH_EFFICIENCY = 0.9    # of each pair of gears between a motor and its joint: an assumption, the same as a gear duty's default
PARALLEL = 1e-6          # two axes are parallel when 1 − |a·b| is under this
FORMULA = ("T_need = g · |Σ mᵢ rᵢ| · sin β  (rᵢ: each mass's distance from the joint's axis, every joint beyond it turned to "
           "reach furthest; β: the axis's angle from straight up, 90° when it lies level);  through gears "
           "T_have = T_hold × z₂ / z₁ × η;  factor = T_have / T_need")


@dataclass(eq=False)
class Link:
    """What turns as one piece about one axis: a motor's shaft with what is fixed to it, or a gear that shaft drives."""
    motor: str
    origin: np.ndarray
    axis: np.ndarray
    rate: float                      # turns of it for each turn of its motor's shaft
    meshes: int                      # pairs of gears between the motor and it
    nodes: set
    lead: str = ""                   # the gear it is, when it is one
    assumed: list[str] = field(default_factory=list)      # parts that nothing in the design fixes to it: on its shaft, or only placed
    carrier: "Link | None" = None    # the link its motor is screwed to; None: the motor stands still
    depth: int = 0
    masses: list[tuple[float, np.ndarray, str]] = field(default_factory=list)   # (kg, where, part id) of what is fixed to it
    unknown: list[str] = field(default_factory=list)     # parts fixed to it with no mass on record
    carried: list["Link"] = field(default_factory=list)
    # worked out by _moments
    kg: float = 0.0                  # everything beyond it
    first: float = 0.0               # kg·mm about its axis with the arm stretched out
    far: float = 0.0                 # kg·mm about its origin, whichever way the joints stand (an upper bound)
    exact: bool = True               # False: an axis further out is not parallel to this one, so `first` is an upper bound
    beyond: list[str] = field(default_factory=list)
    beyond_unknown: list[str] = field(default_factory=list)


def like(spec) -> bool:
    """Whether a machine is an arm by its parts, before anything is built: a motor turns a bar, a plate or a block, or carries
    another motor, and no other job is given for it (kind.Machine: its name is not looked at)."""
    from .kind import Machine
    try:
        m = Machine(spec)
    except Exception:      # noqa: BLE001  a machine that can't be read is no arm
        return False
    return bool(m.motors) and m.duty is None and (m.joints >= 2 or any(m.has(shape, m.driven) for shape in ("bar", "plate", "block")))


def part_masses(built) -> dict[str, tuple[float, np.ndarray] | None]:
    """part id → (kg, centre of mass in the world), by the build's own rule (build.assemble); None: a purchased part with no
    mass on record."""
    out: dict[str, tuple[float, np.ndarray] | None] = {}
    values = built.resolved.values
    for p in built.parts.values():
        solids = [c for c in p.world if not c.reference]
        if solids:
            g, moment = 0.0, np.zeros(3)
            for c in solids:
                m = engine.volume(c.shape, c.adaptive_volume) / 1000.0 * MATERIALS[c.material]["density"]
                com = c.shape.Center()
                g, moment = g + m, moment + m * np.array([com.x, com.y, com.z])
            out[p.id] = (g / 1000.0, moment / g) if g > 0 else None
            continue
        given = float(values.get(p.id, {}).get("mass_g") or 0)
        if given <= 0:
            out[p.id] = None
            continue
        vols = np.array([c.shape.Volume() for c in p.world])
        cen = np.array([[c.shape.Center().x, c.shape.Center().y, c.shape.Center().z] for c in p.world])
        out[p.id] = (given / 1000.0, (cen * vols[:, None]).sum(axis=0) / vols.sum())
    return out


def links(built) -> tuple[list[Link], list[str], Any]:
    """(every link with what it carries, what could not be read as sentences, motion's reading of the machine)."""
    lk, values = motion._Links(built), built.resolved.values
    out: list[Link] = []
    odd: list[str] = []
    of_motor: dict[str, list[Link]] = {}
    for m in motion._motors(lk.spec):
        if "shaft" not in lk.parts[m].interfaces:
            continue
        try:
            rotors = motion._train(lk, m, values, set())
        except motion.Still as e:
            odd.append(str(e))
            continue
        mine: list[Link] = []
        for r in rotors:
            up = next((x for x in mine if r.mesh and lk.body[r.mesh[0]] in x.nodes), None)
            mine.append(Link(m, np.asarray(r.origin, float), np.asarray(r.axis, float), float(r.rate), up.meshes + 1 if up else 0,
                             set(r.nodes), lead=r.lead, assumed=[h["part"] for h in r.how if h["by"] == "assumed"]))
        of_motor[m] = mine
        out += mine
    # which link carries each motor: the smallest set of turning bodies that holds its housing
    reach = {m: set().union(*(x.nodes for x in ls)) for m, ls in of_motor.items()}
    for m, ls in of_motor.items():
        house = lk.body[m]
        if house == lk.fixed:
            continue
        hosts = [x for k, xs in of_motor.items() if k != m for x in xs if house in x.nodes]
        if hosts:
            host = min(hosts, key=lambda x: len(reach[x.motor]))
            for x in ls:
                x.carrier = host
    for x in out:
        seen, up = {id(x)}, x.carrier
        while up is not None and id(up) not in seen:
            seen.add(id(up))
            x.depth, up = x.depth + 1, up.carrier
        if up is not None:
            raise motion.Still("Two motors each ride on what the other turns, so which carries which is not known.")
    for x in out:
        if x.carrier is not None:
            x.carrier.carried.append(x)
    # each body belongs to the link furthest out that holds it
    owner: dict[Any, Link | None] = {lk.fixed: None}
    for x in sorted(out, key=lambda x: x.depth):
        for n in x.nodes:
            owner[n] = x
    # a part that nothing fastens lies where its mate put it: it counts with the part it was placed on
    mates = lk.spec.mates
    for _ in range(len(lk.parts)):
        grew = False
        for pid, p in lk.parts.items():
            if lk.body[pid] in owner or p.placed_by is None or not 0 <= p.placed_by < len(mates):
                continue
            m = mates[p.placed_by]
            host = next((q for q in (m.a.split(".", 1)[0], m.b.split(".", 1)[0]) if q != pid and lk.body.get(q) in owner), None)
            if host is not None:
                owner[lk.body[pid]] = on = owner[lk.body[host]]
                if on is not None and not pid.startswith("screw_"):
                    on.assumed.append(pid)
                grew = True
        if not grew:
            break
    masses = part_masses(built)
    for pid in lk.parts:
        x = owner.get(lk.body[pid])
        if x is None:
            continue
        got = masses[pid]
        if got is None:
            x.unknown.append(pid)
        else:
            x.masses.append((got[0], got[1], pid))
    return out, odd, lk


def _across(x: Link, p: np.ndarray) -> np.ndarray:
    """`p` from the link's axis, as a vector square to it."""
    d = np.asarray(p, float) - x.origin
    return d - float(d @ x.axis) * x.axis


def _moments(x: Link) -> None:
    """Fills in what is beyond the link and its first moment with the arm stretched out. A link further out on a parallel axis
    can be turned to point the same way as everything nearer, so the sizes add (exact); on an axis that is not parallel the
    most it can be from its own origin is added instead (an upper bound)."""
    fixed = sum((m * _across(x, c) for m, c, _ in x.masses), np.zeros(3))
    x.kg = sum(m for m, _, _ in x.masses)
    x.far = sum(m * float(np.linalg.norm(c - x.origin)) for m, c, _ in x.masses)
    x.beyond, x.beyond_unknown, x.exact = [pid for _, _, pid in x.masses], list(x.unknown), True
    turned = 0.0
    for c in x.carried:
        _moments(c)
        fixed = fixed + c.kg * _across(x, c.origin)
        same = 1.0 - abs(float(x.axis @ c.axis)) < PARALLEL
        turned += c.first if same else c.far
        x.exact = x.exact and same and c.exact
        x.kg += c.kg
        x.far += c.kg * float(np.linalg.norm(c.origin - x.origin)) + c.far
        x.beyond += c.beyond
        x.beyond_unknown += c.beyond_unknown
    x.first = float(np.linalg.norm(fixed)) + turned


def _tip(lk, x: Link) -> tuple[np.ndarray, str] | None:
    """The point of what is fixed to the link furthest from its axis, and the part it is on (measured on the solids)."""
    best = None
    for _, _, pid in x.masses:
        p = lk.parts[pid]
        if p.kind != "made" or pid.startswith("screw_"):
            continue
        for c in p.world:
            for v in c.shape.Vertices():
                at = np.array(v.toTuple())
                r = float(np.linalg.norm(_across(x, at)))
                if best is None or r > best[0]:
                    best = (r, at, pid)
    return (best[1], best[2]) if best else None


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _what(lk, ids: list[str], payload: str | None) -> str:
    """"Arm, Elbow motor, Forearm and 4 screws", in the order they are carried."""
    ids = list(dict.fromkeys(ids))
    names = [lk.label(i) for i in ids if not i.startswith("screw_") and i != "payload"]
    screws = sum(i.startswith("screw_") for i in ids)
    shown = names[:4] + ([f"{len(names) - 4} more part{'s' if len(names) - 4 != 1 else ''}"] if len(names) > 4 else [])
    shown += [f"{screws} screw{'s' if screws != 1 else ''}"] if screws else []
    shown += [payload] if payload and "payload" in ids else []
    return _list(shown) if shown else "nothing"


def _ncm(v: float) -> str:
    return f"{v:.1f}" if v >= 0.95 else f"{v:.2f}"


def judge(need: float, have: float, loose: bool = False, lower_bound: bool = False) -> str:
    """The status of one joint that needs `need` and has `have` (the same unit; 0: not on record). `loose`: nothing in the
    design fixes what it carries to its shaft. `lower_bound`: a mass is missing, so it needs at least `need`."""
    if need < NOTHING_NCM and not lower_bound:
        return "pass"
    if have <= 0:
        return "unknown"
    k = have / need if need > 0 else math.inf
    if k < 1:
        return "fail"
    if lower_bound:
        return "unknown"
    return "warn" if loose or k < MARGIN else "pass"


def check(built) -> dict | None:
    """The "Holding torque" row; None for a system whose duty is another job, or that has nothing arm-like on a motor."""
    spec, values = built.resolved.spec, built.resolved.values
    duty = spec.duty
    if duty is not None and duty.kind != "arm":
        return None
    if not motion._motors(spec):
        return None if duty is None else _unknown("there is no motor in this machine, so nothing holds an arm.")
    try:
        every, odd, lk = links(built)
    except motion.Still as e:
        return None if duty is None else _unknown(str(e))
    payload_kg = float(duty.payload_kg) if duty else 0.0
    tilt = float(duty.tilt_deg) if duty else 0.0
    carriers = [x for x in every if x.masses or x.unknown or x.carried]
    if not carriers:
        if duty is None:
            return None
        return _unknown((" ".join(dict.fromkeys(odd)) + " " if odd else "") + "No motor of this machine turns anything, so there is no arm to hold.")

    # ---- the load, at the tool end
    load = None
    if payload_kg > 0:
        if duty.payload_on:
            pid, name = duty.payload_on.split(".", 1)
            if name not in lk.parts[pid].interfaces:
                return _unknown(f"{lk.label(pid)} has no interface '{name}', so where the load hangs is not known.")
            at = lk.frame(pid, name)[:3, 3]
            on = next((x for x in every if any(i == pid for _, _, i in x.masses)), None)
            if on is None:
                return _unknown(f"The load is put on {lk.label(pid)}, which no motor turns: it asks nothing of the motors there, so nothing is compared.")
            load = (on, at, f"at {duty.payload_on}")
        else:
            tips = [(x, t) for x in carriers if not x.carried and (t := _tip(lk, x))]
            if not tips:
                return _unknown("No made part is on the last motor's shaft, so where the load would hang is not known.")
            on, (at, pid) = max(tips, key=lambda t: (t[0].depth, float(np.linalg.norm(_across(t[0], t[1][0])))))
            load = (on, at, f"at the point of {lk.label(pid)} furthest from its joint's axis "
                            f"({float(np.linalg.norm(_across(on, at))):.1f} mm, measured)")
        load[0].masses.append((payload_kg, np.asarray(load[1], float), "payload"))
    payload = (f"the {payload_kg:g} kg load" if payload_kg >= 1 else f"the {payload_kg * 1000:g} g load") if load else None

    for x in every:
        if x.carrier is None:
            _moments(x)
    ground = spec.ground or spec.parts[0].id
    up = lk.parts[ground].transform[:3, 2]
    up = up / np.linalg.norm(up)

    # ---- each motor: what it must hold, as drawn and lying level, against what it has
    joints = []
    for m in dict.fromkeys(x.motor for x in every):
        mine = [x for x in every if x.motor == m]
        level = drawn = 0.0
        for x in mine:
            lean = math.degrees(math.acos(min(1.0, abs(float(up @ x.axis)))))
            x_level = G * x.first / 10.0 * abs(x.rate) / MESH_EFFICIENCY ** x.meshes        # N·cm at the motor's shaft
            level += x_level
            drawn += x_level * math.sin(math.radians(min(90.0, lean + tilt)))
        loaded = [x for x in mine if G * x.first / 10.0 >= NOTHING_NCM or x.beyond_unknown]
        missing = list(dict.fromkeys(i for x in mine for i in x.beyond_unknown))
        if level < NOTHING_NCM and not missing:
            continue
        hold = float(values[m].get("holding_torque_ncm") or 0)
        loose = list(dict.fromkeys(i for x in loaded for i in x.assumed))
        main = max(loaded or mine, key=lambda x: x.first)
        said = loaded or [main]
        lean = math.degrees(math.acos(min(1.0, abs(float(up @ main.axis)))))
        asked = min(90.0, lean + tilt) > 1e-6        # an upright axis is asked nothing, whatever hangs on it
        gain = MESH_EFFICIENCY ** main.meshes / abs(main.rate) if len(loaded) <= 1 else 1.0   # the motor's torque, said at the joint
        joints.append({
            "motor": m, "link": main, "links": mine, "said": said, "hold": hold, "gain": gain, "lean": lean, "beta": min(90.0, lean + tilt),
            "need": drawn * gain, "level": level * gain, "have": hold * gain, "missing": missing, "loose": loose,
            "exact": all(x.exact for x in mine),
            "status": judge(drawn, hold, bool(loose), bool(missing) and asked),
            "level_status": judge(level, hold, bool(loose), bool(missing))})
    if duty is None and not any(j["level"] / j["gain"] >= SHOW_NCM or j["link"].carried for j in joints):
        return None
    if not joints:
        return _unknown((" ".join(dict.fromkeys(odd)) + " " if odd else "") + "Nothing hangs off the axis of any motor's shaft, and the load "
                        "is on none of them, so the motors are asked nothing that is compared.") if duty else None

    said = [_sentence(lk, j, payload, tilt) for j in joints]
    order = {"fail": 0, "unknown": 1, "warn": 2, "pass": 3}
    worst = min(joints, key=lambda j: (order[j["status"]], j["have"] / j["need"] if j["need"] > 0 and j["have"] > 0 else math.inf))
    status = worst["status"]
    if odd and status in ("pass", "warn"):
        status = "unknown"
    margins = [j["have"] / j["need"] for j in joints if j["need"] >= NOTHING_NCM and j["have"] > 0]
    levels = [j["have"] / j["level"] for j in joints if j["level"] >= NOTHING_NCM and j["have"] > 0]
    tail = ""
    if status == "fail":
        tail = (" Standing still the motor cannot hold this: use a stronger motor, gear it down, or make what it carries shorter or lighter.")
    elif status == "warn" and margins and min(margins) < MARGIN:
        tail = (f" {MARGIN:g} times the need is asked of a motor that only has to hold still; to move the arm it needs more, because "
                "a stepper gives less once it turns.")
    more = " Not judged: " + " ".join(dict.fromkeys(odd)) if odd else ""
    assumptions = [
        "the motors are powered and standing still: holding torque is at rated current; a turning stepper gives less, and "
        "without power only its detent torque holds, which is not on record",
        "up is the fixed part's own +z: the machine stands as it is drawn" + (f", tipped by up to {tilt:g}° whichever way is worst" if tilt else ""),
        "every joint further out is turned to where the arm reaches furthest, with no end stops",
        "each made part weighs its solid's volume × its material's density (a print with infill is lighter); each purchased "
        "part weighs its datasheet's mass, at the centre of its envelope",
        *([f"{payload} is a point mass {load[2]}"] if load else []),
        *([f"mesh efficiency {MESH_EFFICIENCY:g} for each pair of gears between a motor and its joint"] if any(x.meshes for j in joints for x in j["links"]) else []),
        *(["where two joints' axes are not parallel the reach is the most it could be, not worked out exactly"] if not all(j["exact"] for j in joints) else []),
        "wires, friction in the bearings and the motion itself (speeding up, stopping) are left out",
        f"{MARGIN:g} times the need is FORGE's own margin for holding still, not a standard"]
    return {
        "id": CID, "title": TITLE, "status": status, "gate": GATE,
        "basis": "not checked" if status == "unknown" and not margins else "calculated",
        **plain.field(_plain(lk, worst, status, tilt, bool(odd))),
        "detail": " ".join(said) + tail + more,
        "formula": FORMULA, "assumptions": assumptions,
        "numbers": {"margin": min(margins) if margins else None, "level_margin": min(levels) if levels else None,
                    "margin_asked": MARGIN, "payload_kg": payload_kg, "tilt_deg": tilt,
                    "joints": [{"motor": j["motor"], "needed_ncm": j["need"], "level_needed_ncm": j["level"],
                                "available_ncm": j["have"] or None, "holding_torque_ncm": j["hold"] or None,
                                "margin": j["have"] / j["need"] if j["need"] >= NOTHING_NCM and j["have"] > 0 else None,
                                "level_margin": j["have"] / j["level"] if j["level"] >= NOTHING_NCM and j["have"] > 0 else None,
                                "mass_kg": sum(x.kg for x in j["links"]),
                                "first_moment_kg_mm": j["link"].first, "axis_from_upright_deg": j["lean"],
                                "torque_gain": j["gain"], "status": j["status"], "level_status": j["level_status"], "missing_mass": j["missing"],
                                "not_fixed": j["loose"]} for j in joints]},
        "parts": sorted({j["motor"] for j in joints if j["status"] in ("fail", "warn")})}


def _sentence(lk, j: dict, payload: str | None, tilt: float) -> str:
    """One joint, in words: what it carries, what that asks as drawn, what the motor has, and what it would ask lying level."""
    x, name = j["link"], lk.label(j["motor"])
    carried = _what(lk, [i for y in j["said"] for i in y.beyond + y.beyond_unknown], payload)
    kg = sum(y.kg for y in j["said"])
    geared = j["gain"] != 1.0
    where = f"the axis of {lk.label(x.lead)}" if geared and x.lead else "its shaft's axis"
    lever = x.first / x.kg if x.kg > 0 else 0.0
    at_most = "" if j["exact"] else " at most (an upper bound: the joints' axes are not parallel)"
    out = (f"{name} carries {carried}: {kg * 1000:.0f} g, whose centre is {lever:.1f} mm from {where} with the arm stretched "
           f"out{at_most} (masses and distances measured).")
    if j["missing"]:
        out += (f" The mass of {_list([lk.label(i) for i in j['missing']])} is not on record, so that is the least it carries: "
                "enter it from the datasheet (the part's Mass value).")
    upright, level = j["beta"] < 1e-6, j["beta"] > 90 - 1e-6
    tipped = f" with the machine tipped {tilt:g}°" if tilt else ""
    if upright:
        out += (" As drawn that axis stands upright, so the weight turns nothing about it: it bends the shaft and loads the bearings, "
                "and asks no torque of the motor.")
    else:
        how = "lies level" if level else f"is {j['beta']:.0f}° from upright"
        least = "at least " if j["missing"] else ""
        out += f" That axis {how}{tipped}, so holding it still takes {least}{_ncm(j['need'])} N·cm" + (f" at {where}." if geared else ".")
    through = ""
    if geared:
        z = 1 / abs(x.rate)
        through = f"; through the gears ({z:.3g} : 1, efficiency {MESH_EFFICIENCY:g} assumed) that is {_ncm(j['have'])} N·cm at the joint"

    def compare(need: float, status: str) -> str:
        k = j["have"] / need
        if j["missing"] and status != "fail":
            return f"{words.factor(k, 1.0, MARGIN)} times what is known, which is not judged until the mass is"
        return f"{words.factor(k, 1.0, MARGIN)} times that" + (": not enough" if k < 1 else "")

    if not j["hold"]:
        if not upright:
            out += (f" No holding torque is on record for {name}, so this is compared with nothing: enter it from the motor's "
                    "datasheet (its Holding torque value).")
    elif not upright:
        out += f" {name} holds {j['hold']:g} N·cm at standstill{through}: {compare(j['need'], j['status'])}."
    if j["loose"] and not upright and j["status"] != "fail":
        one = len(j["loose"]) == 1
        out += (f" That takes {_list([lk.label(i) for i in j['loose']])} as fixed where {'it sits' if one else 'they sit'}, and "
                f"nothing in the design fixes {'it' if one else 'them'}: no flat with a matching bore, no set screw, no screw. Until "
                f"something does, the motor's torque does not reach {'it' if one else 'them'}.")
    if not level:
        side = f" Lying level (the machine on its side, the arm stretched out level) it would take {_ncm(j['level'])} N·cm"
        if j["hold"]:
            side += f"; {name}'s {_ncm(j['have'])} N·cm {'at the joint ' if geared else ''}is {compare(j['level'], j['level_status'])}."
        else:
            side += f", and no holding torque is on record for {name} to compare."
        out += side
    return out


def _plain(lk, j: dict, status: str, tilt: float, odd: bool) -> str | None:
    """The row's one sentence, about the joint that decides it."""
    name = lk.label(j["motor"])
    if j["status"] != status or odd:
        return None
    if status == "unknown":
        if not j["hold"]:
            return f"Not checked: no holding torque is on record for {name}. Holding the arm stretched out takes {_ncm(j['need'])} N·cm."
        return f"Not checked: the mass of {_list([lk.label(i) for i in j['missing']])} is not on record."
    if j["need"] < NOTHING_NCM:
        side = ""
        if j["have"] > 0 and j["level"] >= NOTHING_NCM and not j["missing"]:
            k = j["have"] / j["level"]
            side = (f" On its side, {name} would have {words.factor(k, 1.0, MARGIN)} times the torque the arm needs"
                    + (": not enough." if k < 1 else "."))
        return "As drawn, the arm turns about upright axes, so its weight asks no torque of the motors." + side
    k = j["have"] / j["need"]
    if j["loose"] and k >= 1:
        return (f"Standing still, {name} has {words.factor(k, 1.0, MARGIN)} times the torque it takes to hold the arm stretched out, but nothing "
                f"in the design fixes {_list([lk.label(i) for i in j['loose']])} to what turns it.")
    return plain.times(f"Standing still, {name} holds", k, MARGIN, "the torque it takes to hold the arm stretched out",
                       "and a stepper gives less once it turns")


def _unknown(why: str) -> dict:
    return {"id": CID, "title": TITLE, "status": "unknown", "basis": "not checked", "gate": GATE, "detail": "Not checked: " + why}


def checks(built) -> list[dict]:
    """The row for a built system, in a list. Nothing here may break a build: an unexpected fault leaves the row "not checked"
    when the machine has an arm's duty, and no row otherwise; either way it is logged."""
    try:
        row = check(built)
    except Exception:      # noqa: BLE001
        log.exception("%s failed", CID)
        duty = built.resolved.spec.duty
        row = _unknown("the check did not run (an unexpected fault; it is logged on the server).") if duty is not None and duty.kind == "arm" else None
    return [row] if row is not None else []
