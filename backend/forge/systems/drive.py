"""The Arduino program that runs a built system's motors, with its wiring table: ordinary code, no model.

Which way each motor turns and how far the machine goes for it come from motion.plan, the same motion the page runs; the
wheels' size and the distance between them are measured on the solids; steps per turn come from the hardware library, and
where the library has none (a generic NEMA 17) the program says so and claims nothing. Speed and acceleration are the
duty's where it gives them; where it gives none, the program names the number as FORGE's own pick.

"play" is what setup() does as numbers, for the page to draw on the 3D machine: a preview of the program, made of the
same values the program is written from, with no slip and no load.

A base on wheels with a side each way can also be given a path, leg by leg (`along`): a point to drive to, or a turn and a
distance. setup() is then written with exactly those moves, in whole degrees and millimetres. Each leg starts from where
the whole steps of the legs before it have left the base, so rounding does not add up along the path.

The program uses no library: plain step pulses with a trapezoid ramp. tests/test_systems_drive.py compiles it against a
stand-in for Arduino.h, runs it, counts the pulses and compares what each motor did with what motion.py says the machine
does. It has not been run on real electronics, and says so.
"""
from __future__ import annotations

import math
import re
import textwrap
from typing import Any

import numpy as np

from . import motion, validate
from .export import _safe
from .library import LIBRARY

MICROSTEPS = 8
ASSUMED_FULL_STEPS = 200      # written into the program only as a number to check, where the library gives none
FAST_STEPS = 4000             # steps a second above which the page warns that a small board may not keep up
DEMO_MM, DEMO_DEG = 200, 90
MOTOR_RPM = 60                # FORGE's pick where a design gives no speed: gear drive and other machines
GRIP_RPM = 10                 # and for a gripper, whose motor only turns a few degrees
RAMP_S = 0.5                  # FORGE's pick: seconds to reach that speed
WIDTH = 78                    # of a line of the program, where a comment can be wrapped
START_MS = 3000               # setup() waits this long before a motor is switched on
PATH_LEGS = 12                # a path has at most this many legs
PATH_WAIT_MS = 500            # the program's pause between two moves of a path
PATH_NEAR_MM = 10             # a point nearer than this is where the base already stands
UNTESTED = "FORGE has not run this program on real electronics."
CURRENT = "Set each driver's current limit by hand, from your motor's datasheet, before you power a motor."


def _plain(text: str) -> str:
    """A name as it may stand in a // comment: one line, and no backslash, which would join the next line to it."""
    return re.sub(r"[\x00-\x1f\x7f\u2028\u2029\\]+", " ", str(text)).strip()


def _comment(text: str, indent: str = "") -> list[str]:
    """A sentence as // lines of the program."""
    return textwrap.wrap(text, WIDTH, initial_indent=f"// {indent}", subsequent_indent=f"// {indent}", break_on_hyphens=False)


def _g(x: float, digits: int = 6) -> str:
    """A number as it is written in the program: -0 is 0, and no exponent for the sizes used here."""
    v = float(f"{x:.{digits}g}")
    return str(int(v)) if v == int(v) else repr(v)


def _say(x: float) -> str:
    """A number as a person reads it."""
    if abs(x) >= 100:
        return f"{x:,.0f}"
    return f"{x:.3g}"


def _pins(i: int) -> tuple[int, int, int]:
    return 2 + 3 * i, 3 + 3 * i, 4 + 3 * i


class _Motor:
    def __init__(self, built, m: dict, pid: str, i: int):
        self.id, self.i = pid, i
        item = LIBRARY[built.resolved.spec.part(pid).hardware]
        self.label = _plain(built.parts[pid].label)
        self.name = _plain(item.props.get("designation") or item.name)
        self.step_angle = item.props.get("step_angle_deg")
        self.current = item.props.get("rated_current_a")
        self.full = round(360 / self.step_angle) if self.step_angle else ASSUMED_FULL_STEPS
        # degrees this motor's shaft turns, counter-clockwise seen from its end, for one unit of the motion
        shaft = built.parts[pid].transform @ built.parts[pid].interfaces["shaft"].matrix()
        g = next(g for g in m["groups"] if g["motor"] == pid and not (g["mesh"] and m["kind"] == "turn"))
        self.per_unit = g["per_unit"] * float(np.sign(np.dot(g["axis"], shaft[:3, 2])))
        self.pins = _pins(i)

    @property
    def steps_per_turn(self) -> int:
        return self.full * MICROSTEPS


def _lround(x: float) -> int:
    """C's lround: a half goes away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _move(steps: list[int], amount: float, speed: float, accel: float) -> dict:
    """One run() of the program as it will go: each motor's steps (signed: positive is counter-clockwise from the shaft's
    end), how long it takes, and the step rate and acceleration of the motor with the most steps. The numbers are the
    ones written into the program, and the arithmetic is run()'s own."""
    n = max(abs(x) for x in steps)
    if n == 0:
        return {"steps": steps, "s": 0.0, "rate": 0.0, "accel": 0.0}
    per = n / amount
    k = np.arange(n)
    rate = np.minimum(np.sqrt(2.0 * accel * per * (np.minimum(k, n - 1 - k) + 0.5)), speed * per)
    return {"steps": steps, "s": float(np.sum(1.0 / rate)), "rate": speed * per, "accel": accel * per}


def _go(w: dict, text: str, left_mm: float, right_mm: float) -> tuple:
    """wheels(left, right) of the program in its own single-precision arithmetic, so that the same whole steps come out.
    `w` holds the numbers the program is written with."""
    f = np.float32
    steps = [_lround(float(f(left_mm if not w["both"] or s < 0 else right_mm) / f(per_turn) * f(spt)))
             for per_turn, spt, s in zip(w["per_turn"], w["steps_per_turn"], w["side"])]
    return text, _move(steps, float(max(abs(f(left_mm)), abs(f(right_mm)))), w["speed"], w["accel"])


def _spin(w: dict, text: str, degrees: float) -> tuple:
    """turnLeft(degrees) of the program; a negative number is a turn to the right."""
    arc = np.float32(float(np.float32(degrees)) * math.pi / 180 * float(np.float32(w["track"])) / 2)
    return _go(w, text, -arc, arc)


def _pose(w: dict, pose: tuple, steps: list[int]) -> tuple:
    """Where the base stands after these steps, rolling without slip: mm ahead of its start, mm to the left of it, and how
    far it has turned to the left (radians). The same arc the page draws (frontend/src/lib/playClock.ts)."""
    x, y, h = pose
    left, right = (float(np.mean([n * mm for n, mm, s in zip(steps, w["mm_per_step"], w["side"]) if s == which]))
                   for which in (-1, 1))
    d, t = (left + right) / 2, (right - left) / w["track_mm"]
    ahead, aside = (d, 0.0) if abs(t) < 1e-9 else (d * math.sin(t) / t, d * (1 - math.cos(t)) / t)
    return x + ahead * math.cos(h) - aside * math.sin(h), y + ahead * math.sin(h) + aside * math.cos(h), h + t


def _path(w: dict, legs: list[dict]) -> tuple[list[tuple], list[dict]]:
    """The moves of a path and where each leg leaves the base. A leg is a point ({"ahead", "left"}: whole mm from where
    the program began) or a move ({"turn", "forward"}: whole degrees to the left, then whole mm)."""
    pose, demo, out = (0.0, 0.0, 0.0), [("// the path pointed out on FORGE's page, from where it stands at power-up", None)], []
    for leg in legs:
        if "ahead" in leg:
            dx, dy = leg["ahead"] - pose[0], leg["left"] - pose[1]
            far = math.hypot(dx, dy)
            turn = _lround((math.degrees(math.atan2(dy, dx) - pose[2]) + 180) % 360 - 180) if far >= PATH_NEAR_MM else 0
            turn, forward = (180 if turn == -180 else turn), (_lround(far) if far >= PATH_NEAR_MM else 0)
        else:
            turn, forward = int(leg["turn"]), int(leg["forward"])
        moves = []
        if turn:
            moves.append(_spin(w, f"turnLeft({turn});" if turn > 0 else f"turnRight({-turn});", turn))
        if forward:
            moves.append(_go(w, f"forward({forward});", forward, forward))
        for move in moves:
            if any(isinstance(what, dict) for _, what in demo):
                demo.append((f"delay({PATH_WAIT_MS});", PATH_WAIT_MS))
            demo.append(move)
            pose = _pose(w, pose, move[1]["steps"])
        out.append({"turn": turn, "forward": forward,
                    "end": {"ahead": round(pose[0], 2), "left": round(pose[1], 2), "heading": round(math.degrees(pose[2]), 2)},
                    "off_mm": round(math.hypot(leg["ahead"] - pose[0], leg["left"] - pose[1]), 1) if "ahead" in leg else None})
    return [*demo, ("stop();", None)], out


def _timeline(demo: list[tuple]) -> tuple[list[dict], float]:
    """What setup() does, line by line with its time: the moves, and the waits between them."""
    moves = [{"line": f"delay({START_MS});", "at": 0.0, "s": START_MS / 1000, "steps": None}]
    at = START_MS / 1000
    for text, what in demo:
        if what is None:                              # stop(): switches off, takes no time
            continue
        line = text.split("//")[0].strip()
        move = what if isinstance(what, dict) else {"s": what / 1000, "steps": None}
        moves.append({"line": line, "at": at, **move})
        at += move["s"]
    return moves, at


def _groups(m: dict, motors: list[_Motor]) -> list[dict]:
    """The motion's groups of solids, each with the degrees it turns about its line for one step of its motor."""
    index = {x.id: i for i, x in enumerate(motors)}
    out = []
    for g in m["groups"]:
        x = motors[index[g["motor"]]]
        shaft = 360 / x.steps_per_turn
        per_step = shaft * g["ratio_to_motor"] if m["kind"] == "turn" else shaft / x.per_unit * g["per_unit"]
        out.append({"components": g["components"], "part": g["part"], "origin": g["origin"], "axis": g["axis"],
                    "motor": x.i, "per_step": per_step})
    return out


def _array(values: list[str]) -> str:
    return "{" + ", ".join(values) + "}"


def _head(built, motors: list[_Motor], notes: list[str]) -> list[str]:
    out = [*_comment(f"{_plain(built.resolved.spec.name)}: the program that runs its motors."),
           "// Written by FORGE from this machine's parts and motion: ordinary code, no AI.",
           f"// {UNTESTED}",
           "//",
           *_comment(CURRENT)]
    for name, current in dict((m.name, m.current) for m in motors).items():
        out += _comment(f"{name}: " + (f"the maker's page gives a rated current of {_g(current)} A." if current else
                                        "check your motor's datasheet."), "  ")
    out += [*_comment("Run the machine on FORGE first: if it shows parts meeting, change that before you power it."),
            *(line for n in notes for line in _comment(n)),
            "#include <Arduino.h>",
            "",
            "// ---- your wiring: change these to match it ----",
            *_comment(f"Motors, in this order: {', '.join(m.label for m in motors)}."),
            f"const int MOTORS = {len(motors)};",
            f"const int STEP_PIN[MOTORS] = {_array([str(m.pins[0]) for m in motors])};",
            f"const int DIR_PIN[MOTORS] = {_array([str(m.pins[1]) for m in motors])};",
            f"const int EN_PIN[MOTORS] = {_array([str(m.pins[2]) for m in motors])};",
            "// true for a motor that turns the wrong way",
            f"const bool INVERT[MOTORS] = {_array(['false'] * len(motors))};",
            f"const long MICROSTEPS = {MICROSTEPS};     // as your drivers' jumpers or switches are set",
            "const int DRIVER_ON = LOW;     // EN level of a driver that is on: check yours",
            "",
            "// ---- from this machine ----"]
    kinds: dict[tuple, list[str]] = {}
    for m in motors:
        kinds.setdefault((m.step_angle, m.name), []).append(m.label)
    for (angle, name), labels in kinds.items():
        who = ", ".join(labels)
        out += _comment(f"{who}: {_g(angle)} degrees a step ({name})." if angle else
                        f"{who}: check your motor's datasheet. FORGE's library gives no step angle for it, so "
                        f"{ASSUMED_FULL_STEPS} steps a turn (1.8 degrees a step) is only the number to check.")
    out += ["// full steps in one turn of each shaft",
            f"const long FULL_STEPS[MOTORS] = {_array([str(m.full) for m in motors])};"]
    return out


_CORE = """
// ---- the motors ----
void drivers(bool on) {
  for (int i = 0; i < MOTORS; i++) digitalWrite(EN_PIN[i], on ? DRIVER_ON : !DRIVER_ON);
}

long stepsPerTurn(int i) { return FULL_STEPS[i] * MICROSTEPS; }

// One move: all motors take their steps together, speeding up, then slowing down.
// `amount` is how far the move goes; `speed` and `accel` use its unit, per second.
// A positive step is counter-clockwise seen from the end of the shaft.
void run(const long steps[], float amount, float speed, float accel) {
  long n = 0;
  for (int i = 0; i < MOTORS; i++) {
    digitalWrite(DIR_PIN[i], (steps[i] >= 0) != INVERT[i] ? HIGH : LOW);
    if (labs(steps[i]) > n) n = labs(steps[i]);
  }
  if (n == 0) return;
  delayMicroseconds(5);
  float perUnit = n / amount;
  long part[MOTORS];
  for (int i = 0; i < MOTORS; i++) part[i] = n / 2;
  for (long k = 0; k < n; k++) {
    unsigned long began = micros();
    for (int i = 0; i < MOTORS; i++) {
      part[i] += labs(steps[i]);
      if (part[i] >= n) { part[i] -= n; digitalWrite(STEP_PIN[i], HIGH); }
    }
    delayMicroseconds(3);
    for (int i = 0; i < MOTORS; i++) digitalWrite(STEP_PIN[i], LOW);
    long fromEnd = min(k, n - 1 - k);          // same ramp at both ends
    float rate = sqrt(2.0 * accel * perUnit * (fromEnd + 0.5));
    if (rate > speed * perUnit) rate = speed * perUnit;   // steps a second
    unsigned long wait = 1000000.0 / rate;
    while (micros() - began < wait) {}
  }
}
""".strip("\n")

_SETUP = """
void setup() {
  for (int i = 0; i < MOTORS; i++) {
    pinMode(STEP_PIN[i], OUTPUT);
    pinMode(DIR_PIN[i], OUTPUT);
    digitalWrite(EN_PIN[i], !DRIVER_ON);
    pinMode(EN_PIN[i], OUTPUT);
  }
  delay(3000);   // time to take your hands away
  drivers(true);
""".strip("\n")


def _sketch(head: list[str], moves: list[str], demo: list[tuple]) -> str:
    return "\n".join([*head, "", _CORE, "", "// ---- what it can do ----", *moves, "", _SETUP,
                      *(f"  {line}" for line, _ in demo), "}", "",
                      "void loop() {}   // press reset to run it again", ""])


def _rate(label: str, motor: _Motor, turns_a_second: float, accel_turns: float) -> list[dict]:
    """Steps a second at the speed, and the acceleration, for one motor."""
    rate, acc = turns_a_second * motor.steps_per_turn, accel_turns * motor.steps_per_turn
    return [{"label": f"Steps a second, {label}", "value": _say(rate), "note": f"{_say(turns_a_second * 60)} rev/min",
             "rate": rate},
            {"label": f"Acceleration, {label}", "value": f"{_say(acc)} steps/s²"}]


def _wheeled(built, m: dict, motors: list[_Motor], notes: list[str]) -> dict:
    spec, duty = built.resolved.spec, built.resolved.spec.duty
    R = validate._up_frame(spec, built.parts)
    wheel = {d.motor: d.wheel for d in duty.drives}
    radius = {w["wheel"]: w["radius_mm"] for w in built.duty["ground"]["wheels"]}
    ahead = R @ -np.array(m["ground"]["direction"])
    left = np.cross([0.0, 0.0, 1.0], ahead)
    across = [float(validate._wheel_centre(built.parts[wheel[x.id]], R, spec.part(wheel[x.id]).template) @ left)
              for x in motors]
    mid = (max(across) + min(across)) / 2
    both = max(across) - min(across) > 1.0
    side = [-1 if not both or a > mid else 1 for a in across]                 # -1: left
    track = (np.mean([a for a, s in zip(across, side) if s < 0]) - np.mean([a for a, s in zip(across, side) if s > 0])
             if both else 0.0)
    # mm the base goes for one turn of each motor; negative: that motor faces the other way
    mm_turn = [360.0 / x.per_unit * m["ground"]["mm_per_unit"] for x in motors]
    dias = [2 * radius[wheel[x.id]] for x in motors]
    one = max(dias) - min(dias) < 1e-6
    ratio = [math.pi * d / abs(v) for v, d in zip(mm_turn, dias)]           # turns of the motor for one of its wheel
    plain = one and all(abs(k - 1) < 1e-9 for k in ratio)                   # a wheel on each motor's shaft
    around = [("-" if v < 0 else "") + ("TURN_MM" if plain else _g(abs(v))) for v in mm_turn]
    speed, accel = duty.speed_m_s * 1000, duty.accel_m_s2 * 1000
    picked = accel <= 0
    accel = accel if not picked else speed / RAMP_S

    head = _head(built, motors, notes)
    head += [f"const float WHEEL_MM = {_g(dias[0])};     // wheel diameter, measured on the parts"] if one else []
    head += ["const float TURN_MM = PI * WHEEL_MM;   // once round a wheel"] if plain else []
    head += ["// forward travel for one turn of each motor; negative: it faces the other way",
             f"const float MM_PER_TURN[MOTORS] = {_array(around)};",
             f"const float SPEED = {_g(speed)};         // mm/s: the speed the design asks for",
             f"const float ACCEL = {_g(accel)};         // mm/s2: " + ("FORGE's pick, the design gives none" if picked else
                                                                      "what the design asks for")]
    if both:
        head += [f"const float TRACK_MM = {_g(float(track), 5)};    // between the wheels, side to side, measured",
                 f"const int SIDE[MOTORS] = {_array([str(s) for s in side])};   // -1: left wheel, 1: right wheel"]
    pick = "SIDE[i] < 0 ? left : right" if both else "left"
    moves = ["void wheels(float left, float right) {   // mm each side goes, forward is positive",
             "  long steps[MOTORS];",
             "  for (int i = 0; i < MOTORS; i++) {",
             f"    float mm = {pick};",
             "    steps[i] = lround(mm / MM_PER_TURN[i] * stepsPerTurn(i));",
             "  }",
             "  run(steps, max(fabs(left), fabs(right)), SPEED, ACCEL);",
             "}",
             "void forward(float mm) { wheels(mm, mm); }",
             "void back(float mm) { wheels(-mm, -mm); }"]
    # the same moves as numbers, from the values just written
    per_turn = [math.copysign(math.pi * float(_g(dias[0])) if plain else float(_g(abs(v))), v) for v in mm_turn]

    # what _go and _spin need: the numbers as the program holds them, in single precision where it does
    turn_mm = float(np.float32(math.pi * float(np.float32(float(_g(dias[0]))))))
    numbers = {"per_turn": [math.copysign(turn_mm if plain else float(_g(abs(v))), v) for v in mm_turn],
               "steps_per_turn": [x.steps_per_turn for x in motors], "side": side, "both": both,
               "track": float(_g(float(track), 5)), "track_mm": float(track),
               "speed": float(_g(speed)), "accel": float(_g(accel))}
    numbers["mm_per_step"] = [v / x.steps_per_turn for v, x in zip(per_turn, motors)]

    def go(text: str, left_mm: float, right_mm: float) -> tuple:
        return _go(numbers, text, left_mm, right_mm)

    def spin(text: str, degrees: float) -> tuple:
        return _spin(numbers, text, degrees)

    demo = [go(f"forward({DEMO_MM});", DEMO_MM, DEMO_MM), ("delay(1000);", 1000), go(f"back({DEMO_MM});", -DEMO_MM, -DEMO_MM)]
    if both:
        moves += ["void turnLeft(float degrees) {   // on the spot",
                  "  float arc = degrees * PI / 180 * TRACK_MM / 2;",
                  "  wheels(-arc, arc);",
                  "}",
                  "void turnRight(float degrees) { turnLeft(-degrees); }"]
        demo += [("delay(1000);", 1000), spin(f"turnLeft({DEMO_DEG});", DEMO_DEG), ("delay(1000);", 1000),
                 spin(f"turnRight({DEMO_DEG});", -DEMO_DEG)]
    moves += ["void stop() { drivers(false); }   // the wheels turn freely"]
    demo += [("stop();", None)]

    centres = np.array([validate._wheel_centre(built.parts[wheel[x.id]], R, spec.part(wheel[x.id]).template) for x in motors])
    pivot = (np.mean([c for c, s in zip(centres, side) if s < 0], axis=0)
             + np.mean([c for c, s in zip(centres, side) if s > 0], axis=0)) / 2 if both else centres.mean(axis=0)
    ground = {"ahead": [float(v) for v in -np.array(m["ground"]["direction"])], "up": [float(v) for v in m["ground"]["up"]],
              "pivot": [float(v) for v in R.T @ pivot], "track_mm": float(track), "side": side if both else [0] * len(motors),
              "mm_per_step": numbers["mm_per_step"]}

    first = motors[0]
    per_step = abs(mm_turn[0]) / first.steps_per_turn
    facts = [{"label": "Wheel diameter", "value": f"{_say(dias[0])} mm"} if one else
             {"label": "Wheel diameters", "value": " and ".join(f"{_say(d)} mm" for d in dias)}]
    if both:
        facts.append({"label": "Between the wheels", "value": f"{_say(float(track))} mm"})
    facts.append({"label": "Gearing", "value": "none: a wheel on each motor's shaft" if abs(ratio[0] - 1) < 1e-9 else
                  f"{_g(ratio[0], 4)} turns of the motor for one of the wheel"})
    facts.append({"label": "Forward travel for a step", "value": f"{per_step:.3f} mm"})
    facts += _rate(f"at {_g(duty.speed_m_s)} m/s", first, speed / abs(mm_turn[0]), accel / abs(mm_turn[0]))
    does = ["Waits 3 seconds, then switches the motor drivers on.",
            f"Drives {DEMO_MM} mm forward and {DEMO_MM} mm back."]
    if both:
        does.append(f"Turns {DEMO_DEG}° left on the spot, then {DEMO_DEG}° right. Wheels slip, so expect the angle to be off a little.")
    does.append("Switches the drivers off.")
    calls = ["forward(mm)", "back(mm)", *(["turnLeft(degrees)", "turnRight(degrees)"] if both else []), "stop()"]
    return {"head": head, "moves": moves, "demo": demo, "facts": facts, "does": does, "calls": calls, "ground": ground,
            "numbers": numbers if both else None,
            "tips": ["Lift the wheels off the ground for the first run: if one turns backwards, set its INVERT to true."],
            "turns": {x.id: ("counter-clockwise" if v > 0 else "clockwise") for x, v in zip(motors, mm_turn)},
            "column": "Going forward, seen from the shaft end"}


def _geared(built, m: dict, motors: list[_Motor], notes: list[str]) -> dict:
    duty, x = built.resolved.spec.duty, motors[0]
    name = built.parts[duty.gear].world[0].name
    g = next(g for g in m["groups"] if name in g["components"])
    shaft = built.parts[x.id].transform @ built.parts[x.id].interfaces["shaft"].matrix()
    # turns of the output for one of the motor, seen from the same end; negative: the other way round
    out_per = g["ratio_to_motor"] * float(np.sign(np.dot(g["axis"], shaft[:3, 2])))
    ratio = 1 / out_per
    rpm = MOTOR_RPM * abs(out_per)
    label = _plain(built.parts[duty.output or duty.gear].label)
    head = _head(built, motors, notes)
    head += [*_comment(f"Turns of the motor for one turn of the output ({label}). Negative: they turn opposite ways."),
             f"const float GEAR = {_g(ratio, 10)};",
             *_comment(f"The design gives no speed. FORGE's pick: the motor turns at {MOTOR_RPM} rev/min."),
             f"const float OUTPUT_RPM = {_g(rpm, 6)};",
             f"const float ACCEL = {_g(rpm * 6 / RAMP_S, 6)};        // degrees/s2 of the output, FORGE's pick"]
    moves = ["// positive: counter-clockwise, seen from the end the motor's shaft points to",
             "void turnOutput(float turns) {",
             "  long steps[MOTORS] = {lround(turns * GEAR * stepsPerTurn(0))};",
             "  run(steps, fabs(turns) * 360, OUTPUT_RPM * 6, ACCEL);",
             "}",
             "void stop() { drivers(false); }"]
    def turn(t: int) -> tuple:
        steps = [_lround(t * float(_g(ratio, 10)) * x.steps_per_turn)]
        return f"turnOutput({t});", _move(steps, abs(t) * 360, float(_g(rpm, 6)) * 6, float(_g(rpm * 6 / RAMP_S, 6)))

    demo = [turn(1), ("delay(1000);", 1000), turn(-1), ("stop();", None)]
    k = abs(ratio)
    facts = [{"label": "Gear ratio", "value": f"{_g(k, 4)} : 1",
              "note": "the output turns " + ("the other way" if out_per < 0 else "the same way")},
             {"label": "Output for a step", "value": f"{360 / (x.steps_per_turn * k):.4g}°"},
             {"label": "Steps for one turn of the output", "value": _say(x.steps_per_turn * k)}]
    facts += _rate(f"at {_say(rpm)} rev/min out", x, MOTOR_RPM / 60, MOTOR_RPM / 60 / RAMP_S)
    does = ["Waits 3 seconds, then switches the motor driver on.",
            f"Turns the output once at {_say(rpm)} rev/min, waits, and turns it once back.", "Switches the driver off."]
    return {"head": head, "moves": moves, "demo": demo, "facts": facts, "does": does, "calls": ["turnOutput(turns)", "stop()"],
            "tips": [], "turns": {x.id: "counter-clockwise" if ratio > 0 else "clockwise"},
            "column": "For turnOutput(1), seen from the shaft end"}


def _gripping(built, m: dict, motors: list[_Motor], notes: list[str]) -> dict:
    x = motors[0]
    open_deg, close_deg = m["open"], m["close"]
    sign = x.per_unit            # degrees of the motor's shaft for one degree of opening
    jaw = m.get("jaw_mm") or {}
    width = (m.get("object") or {}).get("width_mm")
    at_close = (f"where FORGE's model has the fingers reaching the {_g(width)} mm object" if width else
                "the fingers as they are built")
    head = _head(built, motors, notes)
    head += [*_comment("Before you power it, set the fingers parallel by hand: that is where the program takes them to be."),
             "// opened this far from parallel, as the design says",
             f"const float OPEN_DEG = {_g(open_deg, 8)};",
             *_comment(f"closed to here: {at_close}"),
             f"const float CLOSE_DEG = {_g(close_deg, 8)};",
             "// degrees of the motor's shaft for one degree of opening",
             f"const float MOTOR_PER_OPEN = {_g(sign, 10)};",
             "// degrees of opening: FORGE's pick, the design gives no speed",
             f"const float SPEED = {GRIP_RPM * 6};         // a second",
             f"const float ACCEL = {_g(GRIP_RPM * 6 / RAMP_S * 2)};        // a second, each second"]
    moves = ["long at = 0;   // where the motor is, in steps from parallel",
             "void moveTo(float degrees) {",
             "  long target = lround(degrees * MOTOR_PER_OPEN / 360 * stepsPerTurn(0));",
             "  long steps[MOTORS] = {target - at};",
             "  run(steps, fabs(steps[0] * 360.0 / stepsPerTurn(0) / MOTOR_PER_OPEN), SPEED, ACCEL);",
             "  at = target;",
             "}",
             "void open() { moveTo(OPEN_DEG); }",
             "void close() { moveTo(CLOSE_DEG); }",
             "void stop() { drivers(false); }   // lets go: a held object can drop"]
    at = 0

    def go(text: str, degrees: float) -> tuple:
        nonlocal at
        per_open = float(_g(sign, 10))
        target = _lround(float(_g(degrees, 8)) * per_open / 360 * x.steps_per_turn)
        steps, at = target - at, target
        return text, _move([steps], abs(steps * 360.0 / x.steps_per_turn / per_open), GRIP_RPM * 6,
                           float(_g(GRIP_RPM * 6 / RAMP_S * 2)))

    demo = [go("open();", open_deg), ("delay(2000);", 2000), go("close();", close_deg), ("delay(2000);", 2000),
            go("open();   // it stays open: going on to parallel would squeeze past the object", open_deg), ("stop();", None)]
    step = 360 / x.steps_per_turn / abs(sign)
    facts = [{"label": "Opens to", "value": f"{open_deg:.3g}° from parallel",
              **({"note": f"{_say(jaw['open'])} mm between the fingers"} if jaw.get("open") is not None else {})},
             {"label": "Closes to", "value": f"{close_deg:.3g}° from parallel",
              "note": f"for the {_g(width)} mm object" if width else "as built"},
             {"label": "Gearing", "value": "the motor turns one finger's gear; the other gear mirrors it"},
             {"label": "Opening for a step", "value": f"{step:.3g}°"}]
    facts += _rate("opening", x, GRIP_RPM * abs(sign) / 60, GRIP_RPM * abs(sign) / 60 / RAMP_S * 2)
    does = ["Waits 3 seconds, then switches the motor driver on. The fingers must be parallel then.",
            "Opens, waits, closes, waits, and opens again.",
            "Switches the driver off with the fingers open. Set them parallel again before the next start."]
    tips = ["There is no switch that tells it where the fingers are: set them parallel by hand before every start."]
    if width:
        tips.append("It stops where the fingers reach the object and does not press harder. If the object slips, lower CLOSE_DEG a little.")
    return {"head": head, "moves": moves, "demo": demo, "facts": facts, "does": does, "calls": ["open()", "close()", "stop()"],
            "tips": tips, "turns": {x.id: "counter-clockwise" if sign > 0 else "clockwise"},
            "column": "Opening, seen from the shaft end"}


def _any(built, m: dict, motors: list[_Motor], notes: list[str]) -> dict:
    head = _head(built, motors, notes)
    for x in motors:
        turns = [f"{_plain(g['label'])} at {_g(abs(g['ratio_to_motor']), 4)} of the motor's speed"
                 for g in m["groups"] if g["motor"] == x.id and g["mesh"]]
        if turns:
            head += _comment(f"{x.label} also turns, through its gears: {', '.join(turns)}.")
    head += ["// the design gives no speed: these are FORGE's pick, for the motor's shaft",
             f"const float RPM = {MOTOR_RPM};",
             f"const float ACCEL = {_g(MOTOR_RPM * 6 / RAMP_S)};      // degrees/s2"]
    moves = ["// positive: counter-clockwise, seen from the end of that motor's shaft",
             "void turnMotor(int motor, float turns) {",
             "  long steps[MOTORS] = {0};",
             "  steps[motor] = lround(turns * stepsPerTurn(motor));",
             "  run(steps, fabs(turns) * 360, RPM * 6, ACCEL);",
             "}",
             "void stop() { drivers(false); }"]
    def turn(x: _Motor, t: float) -> tuple:
        steps = [_lround(t * x.steps_per_turn) if y is x else 0 for y in motors]
        text = f"turnMotor({x.i}, {t});" + (f"   // {x.label}" if t > 0 else "")
        return text, _move(steps, abs(t) * 360, MOTOR_RPM * 6, float(_g(MOTOR_RPM * 6 / RAMP_S)))

    demo = []
    for x in motors:
        demo += [turn(x, 0.25), ("delay(500);", 500), turn(x, -0.25), ("delay(500);", 500)]
    demo.append(("stop();", None))
    facts = [{"label": f"Steps for one turn, {x.label}", "value": _say(x.steps_per_turn),
              "note": f"{360 / x.steps_per_turn:.4g}° a step"} for x in motors]
    for g in m["groups"]:
        if g["mesh"]:
            facts.append({"label": f"Gear ratio to {_plain(g['label'])}", "value": f"{_g(1 / abs(g['ratio_to_motor']), 4)} : 1"})
    facts += _rate(f"at {MOTOR_RPM} rev/min", motors[0], MOTOR_RPM / 60, MOTOR_RPM / 60 / RAMP_S)
    does = ["Waits 3 seconds, then switches the motor drivers on.",
            "Turns " + ("its motor" if len(motors) == 1 else "each motor in turn") + " a quarter turn, and back.",
            "Switches the drivers off."]
    return {"head": head, "moves": moves, "demo": demo, "facts": facts, "does": does,
            "calls": ["turnMotor(motor, turns)", "stop()"],
            "tips": ["FORGE knows what each motor turns, not how far the machine is meant to go: keep the first moves small."],
            "turns": {x.id: "counter-clockwise" for x in motors}, "column": "For a positive turn, seen from the shaft end"}


def _wiring_md(name: str, file: str, out: dict) -> str:
    L = [f"# {name}: wiring", "", f"For the program `{file}`. {UNTESTED}", "",
         "| Motor | STEP | DIR | EN |", "|---|---|---|---|"]
    L += [f"| {w['motor']} | {w['step']} | {w['dir']} | {w['en']} |" for w in out["wiring"]]
    L += ["", "The numbers are the board's digital pins. Change them at the top of the program if you wire it another way.", ""]
    L += [f"- {t}" for t in out["safety"]]
    L += ["", "## What the program does", ""] + [f"{i}. {t}" for i, t in enumerate(out["does"], 1)]
    return "\n".join(L) + "\n"


def program(built) -> dict:
    """{"drive": the program with what goes with it, or None, "reason": why there is none}, and for a base that can be given a
    path, "kit": what `along` writes it from."""
    spec = built.resolved.spec
    if not motion._motors(spec):
        return {"drive": None, "reason": "This machine has no motor, so there is nothing to run."}
    got = motion.plan(built)
    m = got["motion"]
    if not m:
        return {"drive": None, "reason": got["reason"]}
    turning = list(dict.fromkeys(g["motor"] for g in m["groups"]))
    motors = [_Motor(built, m, pid, i) for i, pid in enumerate(turning)]
    notes = [_plain(x["words"]) + " This program does not drive it." for x in m.get("left_out", [])]
    kind = spec.duty.kind if spec.duty else None
    make = {"wheeled_base": _wheeled, "gear_drive": _geared, "gripper": _gripping}.get(kind, _any)
    part = make(built, m, motors, notes)

    name = _plain(spec.name)
    file = (_safe(spec.name).lower()[:60].strip("_") or "machine") + ".ino"
    wiring = [{"motor": x.label, "model": x.name, "step": x.pins[0], "dir": x.pins[1], "en": x.pins[2],
               "turns": part["turns"][x.id], "full_steps": x.full, "steps_per_turn": x.steps_per_turn,
               "assumed_steps": not x.step_angle} for x in motors]
    warnings = []
    assumed = [x.label for x in motors if not x.step_angle]
    if assumed:
        warnings.append(f"Check your motor's datasheet: FORGE's library gives no step angle for {', '.join(assumed)}. "
                        f"The program assumes {ASSUMED_FULL_STEPS} full steps a turn.")
    if any(f.get("rate", 0) > FAST_STEPS for f in part["facts"]):
        warnings.append("That is a fast step rate for a small board. If the motors stall or run slow, lower MICROSTEPS "
                        "and set the driver to match.")
    if len(motors) > 6:
        warnings.append("These pins need a board with more of them than an Uno, such as a Mega.")
    steps = {x.steps_per_turn for x in motors}
    facts = ([] if len(steps) > 1 or any(f["label"].startswith("Steps for one turn,") for f in part["facts"]) else
             [{"label": "Steps for one turn of a motor", "value": _say(motors[0].steps_per_turn),
               "note": f"{motors[0].full} full steps × {MICROSTEPS} microsteps" + (", assumed" if assumed else "")}])
    facts += [{k: v for k, v in f.items() if k != "rate"} for f in part["facts"]]
    timeline, total = _timeline(part["demo"])
    play = {"moves": timeline, "total_s": total, "groups": _groups(m, motors), "ground": part.get("ground"),
            "object": m.get("object"), "motors": [x.label for x in motors], "path": None}
    out = {
        "file": file, "code": _sketch(part["head"], part["moves"], part["demo"]),
        "wiring": wiring, "turns_column": part["column"], "microsteps": MICROSTEPS,
        "facts": facts, "does": part["does"], "calls": part["calls"], "warnings": warnings, "left_out": notes,
        "safety": [CURRENT,
                   "Power the motors from their own supply, and join its ground to the board's ground.",
                   "If a motor turns the wrong way, set its INVERT to true: which way it turns depends on its wiring.",
                   *part["tips"]],
        "untested": UNTESTED,
        "play": play,
    }
    out["wiring_md"] = _wiring_md(name, file, out)
    kit = ({"out": out, "head": part["head"], "moves": part["moves"], "name": name, "numbers": part["numbers"]}
           if part.get("numbers") else None)
    return {"drive": out, "reason": None, **({"kit": kit} if kit else {})}


def along(kit: dict, legs: list[dict]) -> dict:
    """The answer for a base that is given a path: the same program with setup()'s moves rewritten, the preview of them,
    and where each leg leaves the base. Arithmetic only: nothing is built."""
    demo, path = _path(kit["numbers"], legs)
    timeline, total = _timeline(demo)
    out = kit["out"]
    mm, deg = sum(leg["forward"] for leg in path), sum(abs(leg["turn"]) for leg in path)
    got = {**out, "code": _sketch(kit["head"], kit["moves"], demo), "path": path,
           "play": {**out["play"], "moves": timeline, "total_s": total, "path": [leg["end"] for leg in path]},
           "does": ["Waits 3 seconds, then switches the motor drivers on.",
                    f"Drives your path: {mm:,} mm in all, with {deg:,}° of turning on the spot.",
                    "Switches the drivers off. Wheels slip, so expect it to end up off a little."]}
    got["wiring_md"] = _wiring_md(kit["name"], out["file"], got)
    return {"drive": got, "reason": None}


def package_files(built) -> list[tuple[str, bytes]]:
    """The same program and wiring as files of the build package; none for a machine FORGE writes no program for. The
    program sits in a folder of its own name, as the Arduino IDE wants it."""
    out = program(built)["drive"]
    if not out:
        return []
    return [(f"drive/{out['file'][:-4]}/{out['file']}", out["code"].encode()), ("drive/WIRING.md", out["wiring_md"].encode())]


def drive_view(raw: Any) -> dict:
    """The worker job `system_drive`: the answer of POST /api/systems/drive."""
    from .view import _assemble

    return program(_assemble(raw))
