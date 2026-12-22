"""Lessons for near-misses: a kind of machine FORGE makes, asked for with more than FORGE has, and its mirror that FORGE does make.

    generate(seed) -> Pair                     as factory.generate, with families named "gap_near_…"

"A robot arm" is made; "a robot arm that slides along a rail" is not, for want of rails. "A robot with eight wheels" is made; one
with ten is not. Every family that ends in `_no` answers `cannot <reason>`; the family of the same name without it asks for the
same kind of machine in words that sound like a stretch and are not, and answers with the machine.

Every limit is read from FORGE's own code, here below: the most drives a wheeled base's duty takes, the fingers a gripper's duty
names, the teeth a gear may have, the heaviest load and the steepest slope a duty takes. Nothing is refused that the builder makes
and checks: an arm with four, five or six joints builds and passes every check, and so does a base with eight driven wheels, so
those are lessons with a machine, not refusals.
verify.py judges the pairs as it does daily.py's. Ordinary code, no model.
"""
from __future__ import annotations

import random
import re
from typing import Any, Callable

from ..systems.spec import DutySpec, GearDutySpec, GripperDutySpec
from ..templates import TEMPLATES
from . import words as W
from .daily import DESIGNS, NO, SAME, STEPPER, Design, Make, Option, Said, _arm_two, _compose, _finish, duty, material, printed, ratio, size
from .factory import Pair, Retry, Work, ids
from .gaps import set_aside


# ------------------------------------------------------------------------------------------ FORGE's limits, read from its code
def _most(model: Any, field: str) -> float:
    """The largest value a duty's field takes, or the most items of its list."""
    for m in model.model_fields[field].metadata:
        for key in ("le", "max_length"):
            if getattr(m, key, None) is not None:
                return float(getattr(m, key))
    raise KeyError(field)


WHEELS = int(_most(DutySpec, "drives"))                        # driven wheels of a wheeled base
CARRIES, CLIMBS, DRIVES = _most(DutySpec, "payload_kg"), _most(DutySpec, "slope_deg"), _most(DutySpec, "speed_m_s")
FINGERS = sum(k.startswith("finger_") for k in GripperDutySpec.model_fields)
HOLDS, OPENS = _most(GripperDutySpec, "payload_kg"), _most(GripperDutySpec, "open_deg")
TORQUE = _most(GearDutySpec, "load_torque_ncm") / 100          # N·m
_TEETH = next(p for p in TEMPLATES["spur_gear"].params if p.name == "teeth")
RATIO = _TEETH.max / _TEETH.min                                # the most one pair of gears can give: its only pair (GearDutySpec)

NUMBER = dict(enumerate(W.NUMBERS)) | {13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen", 18: "eighteen", 20: "twenty", 24: "twenty-four"}

WHEELS_NO = f"cannot FORGE's robot bases have at most {WHEELS} driven wheels"
FINGERS_NO = f"cannot FORGE's grippers have {NUMBER[FINGERS]} fingers"
GEARS_NO = f"cannot FORGE's gearboxes have one pair of gears, at most {RATIO:g}:1"
HEAVY = f"cannot FORGE's robot bases carry at most {CARRIES:g} kg"
STEEP = f"cannot FORGE's robot bases climb at most {CLIMBS:g} degrees"
FAST = f"cannot FORGE's robot bases drive at most {DRIVES:g} m/s"
GRIP_HEAVY = f"cannot FORGE's grippers hold at most {HOLDS:g} kg"
GRIP_WIDE = f"cannot FORGE's grippers open at most {OPENS:g} degrees"
STRONG = f"cannot FORGE's gearboxes deliver at most {TORQUE:g} Nm"

D = {d.key: d for d in DESIGNS}


# ------------------------------------------------------------------------------------------ small tools
def _plain(post: str, it: str) -> Said:
    """Words that state no size: "that slides along a rail", "It should slide along a rail."."""
    return Said("", post, it, 9)


def _said(w: Work, options: list[Option], p: dict[str, Any], must: tuple[Option, ...] = ()) -> list[Said]:
    """What a person adds to a design, as daily.py draws it: none, one or two of its options, and all of `must`."""
    r = w.rng
    n = r.choices([0, 1, 2], [50, 38, 12])[0] if options else 0
    out = []
    for opt in [*must, *r.sample(options, min(n, len(options)))]:
        before = set(p)
        s = opt(w, p)
        if len(set(p)) == len(before) and s.pre != "3D printed":                # the same thing twice
            raise Retry("said twice")
        out.append(s)
    return out


def _refused(w: Work, d: Design, reason: str, more: list[Said], nouns: list[str] | None = None, ways: list[str] | None = None,
             must: tuple[Option, ...] = (), options: list[Option] | None = None) -> str:
    """A design of daily.py with what a person adds to it, and one thing more that FORGE doesn't have."""
    said = _said(w, d.options if options is None else options, {"made": []}, must)
    w.parts = [reason]
    return _compose(w, d.nouns if nouns is None else nouns, d.ways if ways is None else ways, d.uses, [], said + more)


def _mirror(w: Work, d: Design, more: list[Said], nouns: list[str] | None = None, ways: list[str] | None = None,
            must: tuple[Option, ...] = (), options: list[Option] | None = None) -> str:
    """The same, with something more that changes nothing or that FORGE has: the machine is built."""
    p: dict[str, Any] = {"made": []}
    said = _said(w, d.options if options is None else options, p, must)
    m = Make(w, p, d.own, d.scaled)
    w.name = d.title
    d.build(m)
    if any(s.pre == "3D printed" for s in said) and (re.search(r" (steel1018|al6061|brass|ss304) ", "\n".join(w.parts)) or p.get("mat")):
        raise Retry("not all of it is printed")
    return _compose(w, d.nouns if nouns is None else nouns, d.ways if ways is None else ways, d.uses, [], said + more)


def _counted(d: Design) -> tuple[list[str], list[str]]:
    """The ways to ask for a design that say how many: "[four|wheel_1,…]-wheeled robot"."""
    return [x for x in d.nouns if "[" in x], [x for x in d.ways if "[" in x]


def _way(w: Work, n: int) -> tuple[str, str]:
    """(a number as people write it, the same in digits)"""
    return w.rng.choice([NUMBER[n], NUMBER[n], str(n)]) if n in NUMBER else str(n), str(n)


# ------------------------------------------------------------------------------------------ driven wheels
def _driven(n: int) -> Callable[[Make], None]:
    """daily.py's deck with a motor for every wheel, for any even number of them: half on each side."""
    def build(m: Make) -> None:
        half = n // 2
        m.plate("deck", f"{half}*wheel_1.diameter+{10 * half}", m["width"])
        m.part(f"bracket_*{n}", "bracket", base_length=50, upright_height="motor_1.flange+bracket_1.thickness+10", width="motor_1.flange+4", thickness=4, bend_radius=2, upright_holes=0, hole_diameter=3.4)
        m.bought(f"motor_*{n}", STEPPER)
        m.part(f"wheel_*{n}", "wheel", diameter=m["wheel"], width=15, web_position="flush", hub_diameter=16, bore_diameter="motor_*.shaft_diameter",
               flat_depth="motor_*.shaft_diameter-motor_*.shaft_flat_across", bore_clearance=0.3, bore_lead_in=0.5, tire_groove=False)
        y, step = "deck.width/2-bracket_1.base_length/2", "(wheel_1.diameter+10)"
        xs = [f"{(half - 1) / 2 - k:g}*{step}" for k in range(half)]
        m.mate("deck.top > bracket_*.base_bottom at=" + ";".join([f"{x},{y},-90" for x in xs] + [f"{x},-({y}),90" for x in xs]),
               "bracket_*.upright_inner > motor_*.face", "motor_*.shaft = wheel_*.bore +motor_*.shaft_length-wheel_*.width/2")
        m.join("pass motor_*.pilot thru bracket_* c=0.3", "bolt motor_*.mount_* thru bracket_*", "bolt bracket_*.base_hole_* M3 thru bracket_* into deck",
               "setscrew wheel_*.bore M3 onto motor_* along=wheel_*.web_thickness/2 access")
        m.w.duty = "duty wheeled_base drives=" + ",".join(f"motor_{i}:wheel_{i}" for i in range(1, n + 1)) + f" up=deck.top payload_kg={m['payload']:g} payload_on=deck.top payload_height=40 slope_deg=5"
        m.fact("wheels_on_ground", wheels=ids("wheel", n))
        m.fact("feet", parts=ids("wheel", n))
    return build


_W8, _M8, _SIDE = ",".join(ids("wheel", 8)), ",".join(ids("motor", 8)), ",".join(ids("wheel", 4))
EIGHT = Design("base_8", 1, "Base with a motor for each of its eight wheels", _driven(8), {"wheels": 8, "wheel": 90, "width": 120, "payload": 1},
               [f"[eight|{_W8}]-wheeled robot", f"[eight|{_W8}]-wheeled rover", f"[8|{_W8}]-wheel robot", f"robot with [eight|{_W8}] wheels", f"robot with [8|{_W8}] wheels", f"[8|{_W8}]WD robot", f"[8|{_W8}]x[8|{_M8}] robot",
                f"[eight|{_W8}]-wheel drive robot", f"robot base with [eight|{_W8}] wheels", f"rover with [eight|{_W8}] wheels", f"robot car with [eight|{_W8}] wheels", f"[eight|{_W8}]-wheel robot base"],
               [f"a robot with [eight|{_W8}] driven wheels", f"a vehicle with [eight|{_W8}] driven wheels", f"a chassis with [eight|{_W8}] powered wheels", f"a vehicle with [eight|{_M8}] motors, a motor for every wheel",
                f"a robot with [four|{_SIDE}] wheels on each side", f"a robot base with a motor on each of its [eight|{_W8}] wheels"],
               ["for school", "for rough ground", "for my robotics club", "for a science fair", "for the garden"], [],
               [duty("payload", "payload_kg", [2, 3], "kg", "that carries {}|that can carry {}"), size("wheel", _W8, "diameter", 80, 120, 5, own="wheels"), printed, SAME], (), "robot")


def wheels_no(w: Work) -> str:
    """A base with more driven wheels than a wheeled base's duty takes."""
    r = w.rng
    n = r.choice([k for k in (10, 10, 10, 12, 12, 12, 14, 16, 16, 18, 20, 24) if k > WHEELS])
    a, d = _way(w, n)
    h = r.choice([NUMBER[n // 2], str(n // 2)])
    nouns = [f"{a}-wheeled robot", f"{a}-wheeled robot", f"{a}-wheel drive robot", f"{d}WD robot", f"{a}-wheel robot", f"robot with {a} wheels", f"robot with {a} wheels", f"robot with {a} driven wheels", f"{a}-wheeled rover", f"{d}x{d} robot",
             f"robot car with {a} wheels", f"rover with {a} wheels", f"robot base with {a} wheels", f"robot base on {a} wheels", f"{a}-wheel robot base", f"robot chassis with {a} motors and wheels", f"all-wheel-drive robot with {a} wheels",
             f"robot truck with {a} wheels", f"{a}-wheeled robot car", f"Mars rover with {a} wheels"]
    ways = [f"a robot with {a} driven wheels", f"a vehicle with {a} driven wheels", f"a chassis with {a} powered wheels", f"a vehicle with {a} motors, a motor for every wheel", f"a robot with {h} wheels on each side",
            f"a robot base with a motor on each of its {a} wheels", f"a car with a motor on every one of its {a} wheels", f"a rover that drives on {a} wheels"]
    return _refused(w, D[r.choice(["car", "car", "rover", "robot"])], WHEELS_NO, [], nouns, ways)


def wheels(w: Work) -> str:
    """Four, six or eight driven wheels, the number said."""
    d = w.rng.choice([D["car"], D["rover"], D["rover"], EIGHT, EIGHT, EIGHT])
    return _mirror(w, d, [], *_counted(d))


# ------------------------------------------------------------------------------------------ joints of an arm
def _arm(n: int) -> Callable[[Make], None]:
    """daily.py's arm with a motor on each link, for any number of joints from three: every link but the last is wide enough for the next motor."""
    def build(m: Make) -> None:
        _arm_two(m, 46)
        last = "forearm"
        for k in range(3, n + 1):
            motor, link = ("wrist_motor", "hand") if k == 3 else (f"motor_{k}", f"link_{k}")
            end = k == n
            m.bought(motor, "nema17")
            m.part(link, "box", length=60 if end else 110, width=20 if end else 46, height=8)
            m.mate(f"{last}.bottom > {motor}.face dx={last}.length/2-23", f"{motor}.shaft > {link}.bottom +{last}.height+4 dx={link}.length/2-{10 if end else 23}")
            m.join(f"pass {motor}.pilot thru {last} c=0.3", f"bolt {motor}.mount_* thru {last}", f"pass {motor}.shaft thru {link} c=0.1")
            m.fact("motor_on_plate", motor=motor, plate=last, side="below")
            m.fact("on_shaft", part=link, shaft=motor, where="end")
            last = link
    return build


def _arm_design(n: int) -> Design:
    j = ",".join(["motor", "elbow_motor", "wrist_motor"] + [f"motor_{k}" for k in range(4, n + 1)])
    a, d = f"[{NUMBER[n]}|{j}]", f"[{n}|{j}]"
    return Design(f"arm_{n}", 1, f"Robot arm with {NUMBER[n]} joints", _arm(n), {"arm": 150, "forearm": 130},
                  [f"{a}-joint robot arm", f"robot arm with {a} joints", f"robot arm with {d} joints", f"robot arm with {a} motors", f"{d}-axis robot arm", f"{a}-axis robot arm", f"{a}-jointed arm", f"{d} axis arm", f"arm with {a} joints",
                   f"{d}-joint robot arm", f"robotic arm with {a} joints", f"{a}-axis robotic arm"],
                  [f"a robot arm that bends in {a} places", f"an arm with {a} motors", f"an arm with {a} joints, each with its own motor", f"a robot arm with a motor at each of its {a} joints"],
                  ["for my desk", "for school", "for my robotics class", "for my lab", "for a beginner"], [],
                  [size("arm", "arm", "length", 150, 220, 10, own="a upper arm"), size("forearm", "forearm", "length", 130, 180, 10, own="a forearm"), material, printed, SAME], (), "motor")


ARMS = {n: _arm_design(n) for n in (4, 5, 6)}


def joints(w: Work) -> str:
    """An arm with two to six joints, the number said."""
    d = w.rng.choice([D["arm"], D["arm_3"], D["arm_3"], ARMS[4], ARMS[4], ARMS[5], ARMS[6], ARMS[6]])
    return _mirror(w, d, [], *_counted(d))


# ------------------------------------------------------------------------------------------ fingers of a gripper
_F = "finger_a,finger_b"
TWO_FINGERS = ([f"[two|{_F}]-finger gripper", f"[two|{_F}]-fingered gripper", f"[2|{_F}]-finger gripper", f"gripper with [two|{_F}] fingers", f"robot hand with [two|{_F}] fingers", f"claw with [two|{_F}] fingers", f"[two|{_F}]-jaw gripper",
                f"gripper with [two|{_F}] jaws", f"[two|{_F}]-prong claw", f"robot gripper with [2|{_F}] fingers", f"[two|{_F}]-finger robot hand", f"[two|{_F}]-finger claw"],
               [f"[two|{_F}] fingers that close on things", f"a claw with [two|{_F}] fingers that close on things", f"a hand for my robot with [two|{_F}] fingers", f"[two|{_F}] fingers that a motor opens and closes"])


def fingers_no(w: Work) -> str:
    """A gripper with more fingers than a gripper's duty names."""
    n = w.rng.choice([k for k in (3, 3, 3, 3, 4, 4, 5, 5, 6) if k != FINGERS])
    a, d = _way(w, n)
    nouns = [f"{a}-finger gripper", f"{a}-finger gripper", f"{a}-fingered gripper", f"{d}-finger gripper", f"gripper with {a} fingers", f"gripper with {a} fingers", f"robot hand with {a} fingers", f"claw with {a} fingers", f"{a}-jaw gripper",
             f"gripper with {a} jaws", f"{a}-prong claw", f"robot gripper with {d} fingers", f"{a}-finger robot hand", f"{a}-finger claw", f"claw machine claw with {a} prongs", f"{a}-fingered robot hand", f"robotic claw with {a} fingers"]
    ways = [f"{a} fingers that close on things", f"a claw with {a} fingers that close on things", f"a hand for my robot with {a} fingers", f"{a} fingers that a motor opens and closes", f"a gripper that closes {a} fingers around a ball",
            f"a robot hand with {a} moving fingers"]
    return _refused(w, D["gripper"], FINGERS_NO, [], nouns, ways)


def fingers(w: Work) -> str:
    return _mirror(w, D["gripper"], [], *TWO_FINGERS)


# ------------------------------------------------------------------------------------------ stages and ratio of a gearbox
_G = "pinion,gear"
ONE_PAIR = (["one-stage gearbox", "gearbox with one stage", "one-stage gear reduction", f"gearbox with [two|{_G}] gears", f"[two|{_G}]-gear gearbox", "gearbox with one gear stage", f"gear reducer with [two|{_G}] spur gears",
             "one-stage reduction gearbox", f"gearbox with [2|{_G}] gears"],
            ["a motor with one gear stage after it", f"a motor that turns a shaft through [two|{_G}] gears", f"[two|{_G}] gears that slow a motor down"])


def gears_no(w: Work) -> str:
    """A gearbox with more stages than its one pair, or a ratio no pair of FORGE's gears reaches."""
    r = w.rng
    d = D["gearbox"]
    rest = [o for o in d.options if o is SAME] + [duty("torque", "load_torque_ncm", [20, 40, 60, 75], "Ncm", "for a load of {}|that delivers {}", "It has to deliver {}.")]
    if r.random() < 0.5:
        big = [x for x in (30, 36, 40, 48, 50, 50, 60, 64, 75, 80, 100, 100, 100, 120, 150, 200, 256, 500, 1000) if x > RATIO]
        return _refused(w, d, GEARS_NO, [], must=(ratio(big),), options=rest)
    n = r.choice([2, 2, 2, 3, 3, 4])
    a, _ = _way(w, n)
    nouns = [f"{a}-stage gearbox", f"{a}-stage gearbox", f"gearbox with {a} stages", f"gearbox with {a} stages", f"{a}-stage gear reduction", f"gear reducer with {a} stages", f"{a}-stage reduction gearbox", f"gearbox with {a} pairs of gears",
             f"gearbox with {a} gear stages", f"{a}-stage speed reducer", f"{a}-stage spur gear gearbox"] + {2: ["double reduction gearbox", "double-reduction gear drive", "compound gearbox"], 3: ["triple reduction gearbox"]}.get(n, [])
    ways = [f"gears that slow a motor down in {a} stages", f"a motor with {a} gear stages after it", f"{a} pairs of gears one after the other", f"a gearbox that steps the speed down {a} times in a row"]
    return _refused(w, d, GEARS_NO, [], nouns, ways, options=rest)


def gears(w: Work) -> str:
    """One pair of gears, said so. Its ratio stays within what daily.py asks for: from 6:1 on, the stock gearbox's output shaft fails
    FORGE's stress check (a test builds one), so a larger ratio is neither a lesson with a machine nor, up to 25:1, a refusal."""
    return _mirror(w, D["gearbox"], [], *ONE_PAIR)


# ------------------------------------------------------------------------------------------ loads, slopes and speeds
def _over(limit: float, values: list[float]) -> list[float]:
    return [x for x in values if x > limit]


def duty_no(w: Work) -> str:
    """A load, a slope, a speed or an opening past what the duty of that machine takes."""
    r = w.rng
    what = r.choices(["heavy", "steep", "fast", "grip", "wide", "strong"], [30, 20, 18, 14, 9, 9])[0]
    if what in ("heavy", "steep", "fast"):
        d = D[r.choice(["robot", "robot", "car", "car", "rover"])]
        rest = [o for o in d.options if o in (printed, material)] + [size("wheel", "wheel_1", "diameter", 80, 120, 5, own="wheels")]
        if what == "heavy":
            return _refused(w, d, HEAVY, [], options=rest, must=(duty("payload", "payload_kg", _over(CARRIES, [120, 150, 150, 200, 200, 250, 300, 400, 500, 800, 1000]), "kg",
                                                                      "that carries {}|that can carry {}|that holds {}|to carry {}|for a load of {}", "It has to carry {}.|It should be able to carry {}."),))
        if what == "steep":
            return _refused(w, d, STEEP, [], options=rest, must=(duty("slope", "slope_deg", _over(CLIMBS, [50, 55, 60, 60, 65, 70, 75, 80]), "degree slope", "that can climb a {}|that drives up a {}", "It must climb a {}."),))
        if r.random() < 0.5:
            fast = duty("speed", "speed_m_s", _over(DRIVES, [12, 15, 20, 20, 25, 30, 40, 50]), "m/s", "that drives {}|that goes {}|with a top speed of {}|that reaches {}", "It has to drive {}.|It should reach {}.")
        else:
            fast = duty("speed", "speed_m_s", _over(DRIVES * 3.6, [50, 60, 60, 80, 100, 100, 120, 150]), "km/h", "that drives {}|that goes {}|with a top speed of {}|that reaches {}", "It has to drive {}.|It should reach {}.")
        return _refused(w, d, FAST, [], options=rest, must=(fast,))
    if what == "grip":
        d = D["gripper"]
        return _refused(w, d, GRIP_HEAVY, [], options=[o for o in d.options if o is SAME], must=(
            duty("mass", "payload_kg", _over(HOLDS, [120, 150, 200, 250, 300, 500]), "kg", "that can lift {}|that holds {}|that can pick up {}", "It has to hold {}."),))
    if what == "wide":
        d = D["gripper"]
        n = r.choice(_over(OPENS, [130, 135, 140, 150, 160, 170, 180]))
        t = f"{n:g} degrees"
        return _refused(w, d, GRIP_WIDE, [_plain(r.choice([f"whose fingers each open {t}", f"with fingers that each swing {t} open", f"that opens each finger by {t}"]), f"Each finger should open {t}.")],
                        options=[o for o in d.options if o is SAME])
    d = D["gearbox"]
    return _refused(w, d, STRONG, [], options=[o for o in d.options if o is SAME], must=(
        duty("torque", "load_torque_ncm", _over(TORQUE * 100, [150000, 200000, 250000, 300000, 500000]), "Ncm", "for a load of {}|that delivers {}|that turns a load of {}", "It has to deliver {}."),))


# what a duty takes and the checks pass, past what daily.py asks for (verify.py builds every one)
MORE_LOAD = {"robot": [3.5, 4, 5], "car": [4, 5, 6], "rover": [4, 5, 6]}
MORE_SLOPE = [12, 15]


def duties(w: Work) -> str:
    """A load or a slope that sounds like much and is within what the machine does."""
    r = w.rng
    key = r.choice(["robot", "robot", "car", "car", "rover"])
    d = D[key]
    rest = [o for o in d.options if o is printed]
    if key != "robot" or r.random() < 0.65:
        more = duty("payload", "payload_kg", MORE_LOAD[key], "kg", "that carries {}|that can carry {}|that holds {}|to carry {}|for a load of {}", "It has to carry {}.|It should be able to carry {}.")
    else:
        more = duty("slope", "slope_deg", MORE_SLOPE, "degree slope", "that can climb a {}|that drives up a {}", "It must climb a {}.")
    return _mirror(w, d, [], must=(more,), options=rest)


# ------------------------------------------------------------------------------------------ a motion or a part more
# by kind of design: (the part that is missing, [(after the noun, as a sentence of its own)])
MOTION_NO: list[tuple[tuple[str, ...], list[tuple[str, list[tuple[str, str]]]]]] = [
    (("arm", "arm", "arm_3", "sweep"), [
        ("linear rails or linear bearings", [("that slides along a rail", "It should slide along a rail."), ("on a linear track", "It should ride on a linear track."), ("with a telescoping forearm", "Its forearm should telescope."),
                                             ("that extends and retracts", "It should extend and retract."), ("that moves sideways on a slide", "It should move sideways on a slide."), ("that travels along a rail", "The whole arm should travel along a rail.")]),
        ("lead screws or ball screws", [("that lifts its hand straight up and down", "Its hand should lift straight up and down."), ("with a lifting column", "It should stand on a lifting column."), ("that raises itself on a screw", "A screw should raise and lower it."),
                                        ("with a Z axis that goes up and down", "It needs a Z axis that goes up and down.")]),
        ("ropes or cables", [("with cable-driven joints", "Its joints should be pulled by cables."), ("moved by tendons", "Tendons should move its joints."), ("with joints pulled by strings", "Strings should pull its joints.")]),
        ("pneumatic parts", [("with a suction cup at the end", "It should pick things up with a suction cup."), ("with a vacuum gripper", "It should hold things by vacuum."), ("moved by air cylinders", "Air cylinders should move it.")]),
        ("magnets", [("with a magnet at the tip", "It should pick up screws with a magnet."), ("with an electromagnet to pick up nails", "An electromagnet should pick up nails.")]),
        ("springs", [("with a spring that balances its weight", "A spring should balance its weight."), ("with a spring-loaded elbow", "Its elbow should be spring-loaded.")]),
        ("sensors", [("that feels when it touches something", "It should feel when it touches something."), ("with force feedback", "It needs force feedback."), ("that sees what it picks up", "It should see what it picks up.")]),
        ("clutches or brakes", [("with brakes on its joints", "Its joints need brakes."), ("with a brake that holds it in place", "A brake should hold it in place.")])]),
    (("turntable", "turntable", "carousel", "susan"), [
        ("lead screws or ball screws", [("that also moves up and down", "It should also move up and down."), ("that rises as it turns", "It should rise as it turns."), ("with a top that lifts", "Its top should lift up and down.")]),
        ("linear rails or linear bearings", [("that slides from side to side", "It should slide from side to side."), ("on a sliding carriage", "It should sit on a sliding carriage."), ("that also moves along a rail", "It should also move along a rail.")]),
        ("hinges", [("that tilts on a hinge", "It should tilt on a hinge."), ("with a top that tips up on a hinge", "Its top should tip up on a hinge.")]),
        ("slip rings", [("with a slip ring for power", "It needs a slip ring for power."), ("with a slip ring in the middle", "Put a slip ring in the middle.")]),
        ("sensors", [("that stops at exact angles with an encoder", "An encoder should stop it at exact angles."), ("that weighs what is on it", "It should weigh what is on it.")]),
        ("clutches or brakes", [("with a brake", "It needs a brake."), ("with a brake to hold it still", "A brake should hold it still.")]),
        ("magnets", [("that floats on magnets", "It should float on magnets.")])]),
    (("gripper",), [
        ("linear rails or linear bearings", [("with parallel jaws that slide", "Its jaws should slide in parallel."), ("with jaws on a linear guide", "Its jaws should run on a linear guide."), ("whose jaws slide together", "Its jaws should slide together.")]),
        ("lead screws or ball screws", [("closed by a lead screw", "A lead screw should close it."), ("with a screw that pulls the jaws together", "A screw should pull the jaws together.")]),
        ("ropes or cables", [("closed by a cable", "A cable should pull it shut."), ("pulled shut by a string", "A string should pull it shut.")]),
        ("springs", [("that springs open by itself", "A spring should open it."), ("with a return spring", "It needs a return spring."), ("with spring-loaded fingers", "Its fingers should be spring-loaded.")]),
        ("pneumatic parts", [("with suction cups on its fingers", "Its fingers should have suction cups."), ("closed by compressed air", "Compressed air should close it.")]),
        ("sensors", [("with a pressure sensor in each finger", "Each finger needs a pressure sensor."), ("that knows when it holds something", "It should know when it holds something.")]),
        ("magnets", [("with magnetic fingertips", "Its fingertips should be magnetic.")])]),
    (("robot", "robot", "car", "rover"), [
        ("mecanum or omni wheels", [("that drives sideways", "It should be able to drive sideways."), ("with mecanum wheels", "It should have mecanum wheels."), ("with omni wheels", "It should have omni wheels."), ("that can strafe", "It should be able to strafe."),
                                    ("that moves in any direction without turning", "It should move in any direction without turning."), ("on omnidirectional wheels", "It should roll on omnidirectional wheels.")]),
        ("springs", [("that can jump", "It should be able to jump."), ("that hops over obstacles", "It should hop over obstacles.")]),
        ("propellers", [("that can swim", "It should also swim."), ("that also drives on water", "It should also drive on water.")]),
        ("lead screws or ball screws", [("with a lifting platform on top", "Its deck should lift up and down."), ("with a fork that lifts", "It should have a fork that lifts."), ("with a scissor lift on top", "It needs a scissor lift on top.")]),
        ("hinges", [("with a tipping bed", "Its deck should tip to dump the load."), ("that folds in half", "It should fold in half."), ("with a dump bed", "It needs a bed that tips.")]),
        ("magnets", [("that climbs steel walls with magnets", "It should climb steel walls with magnets.")]),
        ("pneumatic parts", [("that climbs windows with suction cups", "It should climb windows with suction cups.")]),
        ("clutches or brakes", [("with brakes", "It needs brakes."), ("with a parking brake", "It needs a parking brake.")]),
        ("sensors", [("that balances on its wheels", "It should balance on its wheels."), ("that stops before it hits a wall", "It should stop before it hits a wall."), ("that finds its way home", "It should find its way home.")])]),
    (("winch", "winch", "crank"), [
        ("ratchets", [("with a ratchet so it can't unwind", "A ratchet should stop it unwinding."), ("with a ratchet and pawl", "It needs a ratchet and pawl.")]),
        ("linear rails or linear bearings", [("with a guide that slides back and forth", "A guide should slide back and forth to lay the line evenly."), ("with a sliding line guide", "It needs a sliding line guide.")]),
        ("clutches or brakes", [("with a clutch", "It needs a clutch."), ("with a slip clutch", "It needs a slip clutch.")]),
        ("ropes or cables", [("with a steel cable on it", "It should come with a steel cable."), ("with the rope and a hook", "It should come with the rope and a hook.")]),
        ("sensors", [("that counts the metres wound", "It should count the metres it has wound."), ("that stops when the line is tight", "It should stop when the line is tight.")]),
        ("springs", [("with a spring that keeps the line tight", "A spring should keep the line tight.")])]),
    (("barrier",), [
        ("sensors", [("that opens when a car comes", "It should open when a car comes."), ("with a sensor that sees the car", "A sensor should see the car.")]),
        ("lights or displays", [("with a red light", "It needs a red light."), ("with a flashing light", "It needs a flashing light.")]),
        ("springs", [("with a spring that lifts the arm", "A spring should lift the arm."), ("with a counterweight spring", "It needs a counterweight spring.")]),
        ("hinges", [("with an arm that folds in the middle", "Its arm should fold in the middle.")])]),
    (("gearbox",), [
        ("clutches or brakes", [("that I can shift between speeds", "I want to shift it between speeds."), ("with a gear lever", "It needs a gear lever to change speed."), ("with a brake on the output", "It needs a brake on the output.")]),
        ("shaft couplings", [("with a flexible coupling on the output", "Put a flexible coupling on the output."), ("with a coupler to my shaft", "It needs a coupler to my shaft.")]),
        ("sensors", [("with an encoder on the output shaft", "Put an encoder on the output shaft.")]),
        ("seals", [("sealed against dust", "It has to be sealed against dust."), ("in a sealed oil bath", "It should run in a sealed oil bath.")])])]

# by kind of design: words that sound like more and are what the machine does anyway
MOTION: list[tuple[tuple[str, ...], list[tuple[str, str]]]] = [
    (("arm", "arm", "arm_3"), [("that swings left and right", "It should swing left and right."), ("with a motor at every joint", "Every joint should have its own motor."), ("driven by stepper motors", "Use stepper motors."),
                               ("that turns at the shoulder and at the elbow", "It should turn at the shoulder and at the elbow."), ("that reaches all around its base", "It should reach all around its base."),
                               ("that stands on its own legs", "It should stand on its own legs."), ("with a forearm that swings", "Its forearm should swing."), ("that bends and stretches out again", "It should bend and stretch out again.")]),
    (("sweep",), [("that swings left and right", "It should swing left and right."), ("driven by a stepper motor", "Use a stepper motor."), ("that turns all the way round", "It should turn all the way round."), ("that stands on its own legs", "It should stand on its own legs.")]),
    (("turntable", "turntable", "carousel"), [("that spins both ways", "It should spin both ways."), ("that turns slowly", "It should turn slowly."), ("driven by a stepper motor", "Use a stepper motor."), ("that turns all the way round", "It should turn all the way round."),
                                              ("that stands on legs", "It should stand on legs."), ("with the motor underneath", "Put the motor underneath."), ("that keeps turning", "It should keep turning.")]),
    (("gripper",), [("that opens and closes with a motor", "A motor should open and close it."), ("with geared fingers", "Its fingers should be geared together."), ("whose fingers swing apart", "Its fingers should swing apart."),
                    ("driven by a stepper motor", "Use a stepper motor."), ("with fingers that move together", "Its fingers should move together."), ("between plates", "Its gears should sit between plates.")]),
    (("robot",), [("that turns on the spot", "It should turn on the spot."), ("that drives forwards and backwards", "It should drive forwards and backwards."), ("with a motor for each wheel", "Each wheel should have its own motor."),
                  ("with stepper motors", "Use stepper motors."), ("that steers by turning its wheels at different speeds", "It should steer by turning its wheels at different speeds."), ("that can turn around", "It should be able to turn around."),
                  ("with a flat deck on top", "It needs a flat deck on top.")]),
    (("car", "rover"), [("with a motor on every wheel", "Every wheel should have its own motor."), ("that drives forwards and backwards", "It should drive forwards and backwards."), ("with all-wheel drive", "All its wheels should be driven."),
                        ("with stepper motors", "Use stepper motors."), ("with a flat deck on top", "It needs a flat deck on top."), ("with every wheel powered", "Every wheel should be powered.")]),
    (("winch",), [("that winds and unwinds", "It should wind and unwind."), ("with a grooved spool", "Its spool should have a groove."), ("driven by a stepper motor", "Use a stepper motor."), ("that turns both ways", "It should turn both ways."),
                  ("on a base plate", "It should sit on a base plate.")]),
    (("gearbox",), [("with spur gears", "Use spur gears."), ("with the motor on it", "The motor should be part of it."), ("between plates", "The gears should sit between plates."), ("with an output shaft", "It needs an output shaft."),
                    ("that turns both ways", "It should turn both ways."), ("with straight-cut gears", "Its gears should be straight-cut.")]),
    (("barrier",), [("that swings up and down", "It should swing up and down."), ("driven by a stepper motor", "Use a stepper motor."), ("on a base plate", "It should sit on a base plate."), ("with the motor on a bracket", "Put the motor on a bracket.")])]


def motion_no(w: Work) -> str:
    """A machine FORGE makes, and a motion or a part more that FORGE has no parts for."""
    r = w.rng
    keys, missing = r.choices(MOTION_NO, [len(x[0]) + len(x[1]) for x in MOTION_NO])[0]
    what, ways = r.choices(missing, [1 + len(x[1]) for x in missing])[0]
    post, it = r.choice(ways)
    return _refused(w, D[r.choice(keys)], NO + what, [_plain(post, it)])


def motion(w: Work) -> str:
    """The same machines with words for what they do anyway."""
    r = w.rng
    keys, ways = r.choices(MOTION, [len(x[0]) + len(x[1]) for x in MOTION])[0]
    post, it = r.choice(ways)
    return _mirror(w, D[r.choice(keys)], [_plain(post, it)])


# ------------------------------------------------------------------------------------------ the families
# name: (share, how a request is written, whether the answer is `cannot`)
FAMILIES: dict[str, tuple[float, Callable[[Work], str], bool]] = {
    "gap_near_wheels_no": (4, wheels_no, True), "gap_near_fingers_no": (3.5, fingers_no, True), "gap_near_gears_no": (3.5, gears_no, True), "gap_near_duty_no": (4.5, duty_no, True), "gap_near_motion_no": (9, motion_no, True),
    "gap_near_wheels": (5, wheels, False), "gap_near_joints": (6, joints, False), "gap_near_fingers": (4, fingers, False), "gap_near_gears": (4, gears, False), "gap_near_duty": (4.5, duties, False), "gap_near_motion": (11, motion, False)}
DECLINED = tuple(k for k, x in FAMILIES.items() if x[2])


def generate(seed: int, family: str | None = None) -> Pair:
    """The pair of a seed; the same seed always gives the same pair. A draw that can't be said or built is drawn again."""
    rng = random.Random(f"forge-own-model-near-1:{seed}")
    name = family or rng.choices(list(FAMILIES), [x[0] for x in FAMILIES.values()])[0]
    _, make, declined = FAMILIES[name]
    for _ in range(600):
        w = Work(rng)
        w.base, w.v.terse, w.v.unitless = None, False, False
        try:
            request = make(w)
        except (Retry, IndexError):                                              # IndexError: no size on this person's grid
            continue
        if re.search(r"\b(\w+) \1\b", W.bare(request)) or len(W.bare(request)) > 300:
            continue
        text, claims = _finish(w, request)
        if re.search(r"\b3D(?! print)", text, re.I) and not declined:            # a slip in "printed": the 3 would read as a number
            continue
        if len(text) < 8:                                                        # the page takes no shorter request (own.MIN_REQUEST)
            continue
        if declined:
            claims, w.facts = [], []
        pair = Pair(seed, name, text, w.text(), claims, w.facts, [] if declined else [name.removeprefix("gap_")])
        if set_aside(pair):                                                      # three sets of sizes that no lesson may have (gaps.py)
            continue
        return pair
    raise RuntimeError(f"seed {seed}: no draw of {name} fits together")
