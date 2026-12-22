"""The program FORGE writes to run a machine's motors (forge/systems/drive.py), proved against the machine: it is compiled
with the computer's C++ compiler against a stand-in for Arduino.h, run, its step pulses counted, and what each motor did
compared with the motion of forge/systems/motion.py and with the built solids themselves. Nothing here touches hardware."""
from __future__ import annotations

import gzip
import io
import json
import math
import re
import shutil
import subprocess
import zipfile
from functools import lru_cache
from pathlib import Path

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.systems import drive, examples, made, motion, package
from forge.systems.frames import location
from forge.systems.gripper import turn
from forge.systems.view import _assemble

CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
needs_cxx = pytest.mark.skipif(CXX is None, reason="no C++ compiler on this computer")
STUB = Path(__file__).parent / "arduino_stub"


@lru_cache(maxsize=None)
def machine(name: str):
    """(built, motion, drive) of an example, or of a machine of /made."""
    spec = (getattr(examples, name)() if hasattr(examples, name) else
            json.loads(gzip.decompress((made.HERE / f"{name}.json.gz").read_bytes()))["build"]["spec"])
    built = _assemble(spec)
    return built, motion.plan(built)["motion"], drive.program(built)["drive"]


class Move:
    def __init__(self, motors: int):
        self.steps = [0] * motors          # signed: DIR high is positive
        self.ticks: list[int] = []         # when pulses began, µs
        self.enabled = True


def execute(tmp_path: Path, out: dict, calls: str) -> tuple[list[Move], str]:
    """Compile the program with a main() that runs `calls`, run it, and read the pulses of each call."""
    source = tmp_path / "program.cpp"
    lines = [line.strip() for line in calls.split(";") if line.strip()]
    body = "".join(f'  {line}; printf("mark\\n");\n' for line in lines)
    source.write_text(f'{out["code"]}\nint main() {{\n{body}  return 0;\n}}\n')
    binary = tmp_path / "program"
    done = subprocess.run([CXX, "-std=c++11", "-Wall", "-Werror", "-I", str(STUB), str(source), "-o", str(binary)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    log = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, check=True).stdout
    steps = [w["step"] for w in out["wiring"]]
    dirs = [w["dir"] for w in out["wiring"]]
    ens = [w["en"] for w in out["wiring"]]
    level = dict.fromkeys(range(100), 0)
    moves, now = [], Move(len(steps))
    for row in log.splitlines():
        kind, *rest = row.split()
        if kind == "w":
            t, pin, value = map(int, rest)
            level[pin] = value
            if value and pin in steps:
                i = steps.index(pin)
                now.steps[i] += 1 if level[dirs[i]] else -1
                now.enabled = now.enabled and level[ens[i]] == 0
                if not now.ticks or now.ticks[-1] != t:
                    now.ticks.append(t)
        elif kind == "mark":
            moves.append(now)
            now = Move(len(steps))
    return moves, log


def shaft_axis(built, pid: str) -> np.ndarray:
    return (built.parts[pid].transform @ built.parts[pid].interfaces["shaft"].matrix())[:3, 2]


def motor_ids(built, out: dict) -> list[str]:
    by_label = {p.label: p.id for p in built.parts.values()}
    return [by_label[w["motor"]] for w in out["wiring"]]


def turned(built, m: dict, out: dict, steps: list[int]) -> list[np.ndarray]:
    """What each group of the motion does when the motors take these steps: its turn as a vector (degrees along its
    axis), from motion.py's own numbers. A group turns `ratio_to_motor` of a degree for each degree of its motor's shaft."""
    ids = motor_ids(built, out)
    result = []
    for g in m["groups"]:
        i = ids.index(g["motor"])
        degrees = steps[i] * 360 / out["wiring"][i]["steps_per_turn"]
        axis = np.array(g["axis"])
        ratio = g["ratio_to_motor"]
        if m["kind"] == "swing":                                     # per_unit is about the group's axis there
            first = m["groups"][0]
            ratio = g["per_unit"] / (first["per_unit"] * np.sign(np.dot(first["axis"], shaft_axis(built, g["motor"]))))
        result.append(axis * degrees * ratio)
    return result


def bbox_centre(built, pid: str) -> np.ndarray:
    boxes = [c.shape.BoundingBox() for c in built.parts[pid].world]
    lo = np.min([[b.xmin, b.ymin, b.zmin] for b in boxes], axis=0)
    hi = np.max([[b.xmax, b.ymax, b.zmax] for b in boxes], axis=0)
    return (lo + hi) / 2


def travel(built, m: dict, out: dict, steps: list[int]) -> dict[str, np.ndarray]:
    """How far the hub of each driven wheel goes, rolling without slip on the ground: ω × (r up) = r (ω × up)."""
    up = np.array(m["ground"]["up"])
    radius = {w["wheel"]: w["radius_mm"] for w in built.duty["ground"]["wheels"]}
    got = {}
    for d in built.resolved.spec.duty.drives:
        name = built.parts[d.wheel].world[0].name
        vector = next(v for g, v in zip(m["groups"], turned(built, m, out, steps)) if name in g["components"])
        got[d.wheel] = radius[d.wheel] * np.cross(np.radians(vector), up)
    return got


def within_a_step(built, m: dict, out: dict) -> float:
    """The mm a wheel goes for one motor step, the most a rounded step count can be off."""
    w = next(x for x in built.duty["ground"]["wheels"])
    return 2 * math.pi * w["radius_mm"] / out["wiring"][0]["steps_per_turn"]


# ------------------------------------------------------------------------------------------------ the three examples
@needs_cxx
@pytest.mark.parametrize("name", ["robot_chassis", "p06", "m2104728"])
def test_robot_base_goes_and_turns_as_the_machine_does(name, tmp_path):
    built, m, out = machine(name)
    moves, _ = execute(tmp_path, out, "drivers(true); forward(500); back(500); turnLeft(90); turnRight(90)")
    _, forward, back, left, right = moves
    ahead, up = -np.array(m["ground"]["direction"]), np.array(m["ground"]["up"])
    step = within_a_step(built, m, out)
    for sign, move in ((1, forward), (-1, back)):
        assert move.enabled
        for got in travel(built, m, out, move.steps).values():
            assert np.allclose(got, sign * 500 * ahead, atol=step)
    hubs = {d.wheel: bbox_centre(built, d.wheel) for d in built.resolved.spec.duty.drives}
    middle = sum(hubs.values()) / len(hubs)
    for heading, move in ((90, left), (-90, right)):
        for wheel, got in travel(built, m, out, move.steps).items():
            # a turn on the spot: every hub goes as a rigid body turning about the middle between the wheels would
            arm = hubs[wheel] - middle
            expect = math.radians(heading) * np.cross(up, arm - np.dot(arm, up) * up)
            assert np.allclose(got, expect, atol=step + 0.6)
    for wheel, got in travel(built, m, out, left.steps).items():
        # turning left, the wheel on the left goes backwards and the one on the right forwards
        assert np.dot(got, ahead) * np.dot(hubs[wheel] - middle, np.cross(up, ahead)) < -1


@needs_cxx
def test_robot_base_keeps_the_speed_and_acceleration_of_its_duty(tmp_path):
    built, m, out = machine("robot_chassis")
    duty = built.resolved.spec.duty
    moves, _ = execute(tmp_path, out, "drivers(true); forward(500)")
    ticks = np.array(moves[1].ticks, float) / 1e6
    gaps = np.diff(ticks)
    per_mm = out["wiring"][0]["steps_per_turn"] / (math.pi * 2 * built.duty["ground"]["wheels"][0]["radius_mm"])
    cruise = duty.speed_m_s * 1000 * per_mm
    assert gaps[len(gaps) // 2] == pytest.approx(1 / cruise, rel=0.01)
    assert gaps.min() >= 0.99 / cruise                                # never faster than the duty's speed
    accel = duty.accel_m_s2 * 1000 * per_mm
    for k in (20, 200, 500):                                           # v² = 2 a s while it speeds up and slows down
        assert gaps[k] == pytest.approx(1 / math.sqrt(2 * accel * (k + 0.5)), rel=0.02)
        assert gaps[-k] == pytest.approx(gaps[k], rel=0.02)                # the same ramp at the far end
    ramp = (duty.speed_m_s ** 2 / (2 * duty.accel_m_s2)) * 1000       # mm to reach the speed: about 509 steps here
    assert gaps[800] == pytest.approx(1 / cruise, rel=0.01) and gaps[-800] == pytest.approx(1 / cruise, rel=0.01)
    assert np.argmax(gaps < 1.01 / cruise) == pytest.approx(ramp * per_mm, rel=0.05)


@needs_cxx
@pytest.mark.parametrize("name", ["gear_reduction", "p03"])
def test_gear_reduction_turns_its_output(name, tmp_path):
    built, m, out = machine(name)
    moves, _ = execute(tmp_path, out, "drivers(true); turnOutput(2); turnOutput(-1)")
    duty = built.resolved.spec.duty
    gear = built.parts[duty.gear].world[0].name
    teeth = built.resolved.values[duty.gear]["teeth"] / built.resolved.values[duty.pinion]["teeth"]
    for want, move in ((720, moves[1]), (-360, moves[2])):
        assert move.enabled
        vector = next(v for g, v in zip(m["groups"], turned(built, m, out, move.steps)) if gear in g["components"])
        assert np.dot(vector, shaft_axis(built, duty.motor)) == pytest.approx(want, abs=360 / out["wiring"][0]["steps_per_turn"])
        assert abs(move.steps[0]) == pytest.approx(abs(want) / 360 * teeth * out["wiring"][0]["steps_per_turn"], abs=1)


@needs_cxx
@pytest.mark.parametrize("name", ["gripper", "p04"])
def test_gripper_opens_and_closes_to_the_positions_the_motion_knows(name, tmp_path):
    built, m, out = machine(name)
    moves, _ = execute(tmp_path, out, "drivers(true); open(); close(); open()")
    at = 0
    step = out["wiring"][0]["steps_per_turn"]
    fingers = [built.parts[getattr(built.resolved.spec.duty, k)].world[0] for k in ("finger_a", "finger_b")]
    thing = m["object"]                                                 # the block of the design's object width
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 2], frame[:3, 3] = *thing["axes"], thing["center"]
    block = cq.Workplane("XY").box(*thing["size"]).val().moved(location(frame))
    for move, want in zip(moves[1:], (m["open"], m["close"], m["open"])):
        assert move.enabled
        at += move.steps[0]
        # the opening the motion counts by: what motion.py's first group does for these steps, in its own unit
        vector = turned(built, m, out, [at])[0]
        opened = float(np.dot(vector, m["groups"][0]["axis"])) / m["groups"][0]["per_unit"]
        assert opened == pytest.approx(want, abs=360 / step)
        for f in fingers:
            g = next(g for g in m["groups"] if f.name in g["components"])
            solid = f.shape.moved(location(turn(np.array(g["origin"]), np.array(g["axis"]), opened * g["per_unit"])))
            if want == m["close"]:
                assert solid.distance(block) < 0.3                      # on the object, to the step it is rounded to
            else:
                assert solid.distance(block) > 10


# ------------------------------------------------------------------------------------------------ other machines of /made
@needs_cxx
@pytest.mark.parametrize("name", ["p19", "m2103816", "m2103023", "m2100679", "p12"])
def test_other_machines_turn_each_motor_as_the_motion_says(name, tmp_path):
    built, m, out = machine(name)
    motors = motor_ids(built, out)
    assert sorted(motors) == sorted({g["motor"] for g in m["groups"]})
    calls = "drivers(true); " + "; ".join(f"turnMotor({i}, 1)" for i in range(len(motors)))
    moves, _ = execute(tmp_path, out, calls)
    for i, move in enumerate(moves[1:]):
        assert move.enabled and [bool(s) for s in move.steps] == [k == i for k in range(len(motors))]
        for g, vector in zip(m["groups"], turned(built, m, out, move.steps)):
            want = 360 * g["ratio_to_motor"] if g["motor"] == motors[i] else 0.0
            assert float(np.dot(vector, g["axis"])) == pytest.approx(want, abs=1)
        assert float(np.dot(turned(built, m, out, move.steps)[next(k for k, g in enumerate(m["groups"])
                            if g["motor"] == motors[i] and not g["mesh"])], shaft_axis(built, motors[i]))) == pytest.approx(360, abs=1)


@needs_cxx
@pytest.mark.parametrize("name", ["robot_chassis", "gear_reduction", "gripper", "p19", "m2103816", "m2104728"])
def test_the_demo_compiles_runs_and_ends_with_the_drivers_off(name, tmp_path):
    built, m, out = machine(name)
    moves, log = execute(tmp_path, out, "setup(); loop()")
    assert len(moves[0].ticks) > 100 and moves[0].enabled                 # it moved, and only with its drivers on
    level: dict[int, int] = {}
    for row in log.splitlines():
        if row.startswith("w "):
            _, pin, value = map(int, row.split()[1:])
            level[pin] = value
    assert all(level[w["en"]] == 1 for w in out["wiring"])                # EN high at the end: off
    if m["kind"] == "swing":                                             # a gripper ends open, letting go
        vector = turned(built, m, out, moves[0].steps)[0]
        opened = float(np.dot(vector, m["groups"][0]["axis"])) / m["groups"][0]["per_unit"]
        assert opened == pytest.approx(m["open"], abs=360 / out["wiring"][0]["steps_per_turn"])
    else:
        assert moves[0].steps == [0] * len(out["wiring"])                 # the others end where they began


# ------------------------------------------------------------------------------------------------ what it says, and what it doesn't
def said(code: str) -> str:
    """The program's comments as sentences again: a long one is wrapped over several lines."""
    return re.sub(r"\n// +", " ", code)


def test_numbers_come_from_the_machine():
    built, _, out = machine("robot_chassis")
    facts = {f["label"]: f["value"] for f in out["facts"]}
    wheel = built.resolved.values["wheel_l"]["diameter"]
    assert facts["Steps for one turn of a motor"] == "1,600"
    assert facts["Wheel diameter"] == f"{wheel:.3g} mm"
    assert facts["Forward travel for a step"] == f"{math.pi * wheel / 1600:.3f} mm"
    assert facts["Steps a second, at 0.3 m/s"] == f"{300 / (math.pi * wheel) * 1600:,.0f}"
    assert "Left motor, Right motor: 1.8 degrees a step (StepperOnline 17HS19-2004S1" in said(out["code"])
    assert "rated current of 2 A" in said(out["code"])
    assert "set each driver's current limit by hand" in said(out["code"]).lower()
    assert "has not run this program on real electronics" in out["code"]
    assert max(len(line) for line in out["code"].splitlines()) <= 112
    for w in out["wiring"]:
        assert f"| {w['motor']} | {w['step']} | {w['dir']} | {w['en']} |" in out["wiring_md"]
    assert "#include <Arduino.h>" in out["code"] and out["code"].count("#include") == 1
    assert out["file"] == "two_wheel_robot_base.ino"


def test_the_motors_of_a_robot_base_face_opposite_ways():
    _, _, out = machine("robot_chassis")
    assert [w["turns"] for w in out["wiring"]] in (["clockwise", "counter-clockwise"], ["counter-clockwise", "clockwise"])
    assert "MM_PER_TURN[MOTORS] = {TURN_MM, -TURN_MM}" in out["code"] or \
           "MM_PER_TURN[MOTORS] = {-TURN_MM, TURN_MM}" in out["code"]


def test_a_motor_the_library_gives_no_step_angle_for_is_not_claimed():
    built = _assemble(examples.robot_chassis("nema17"))
    out = drive.program(built)["drive"]
    assert all(w["assumed_steps"] for w in out["wiring"])
    assert "check your motor's datasheet" in said(out["code"]) and "1.8 degrees a step (StepperOnline" not in said(out["code"])
    assert any("Check your motor's datasheet" in w for w in out["warnings"])
    assert next(f for f in out["facts"] if f["label"] == "Steps for one turn of a motor")["note"].endswith("assumed")


def test_a_motor_the_duty_leaves_out_is_named_and_not_driven():
    _, m, out = machine("m2104728")
    assert len(out["wiring"]) == 2 and len(m["left_out"]) == 1
    assert out["left_out"] and "does not drive it" in out["left_out"][0]


@pytest.mark.parametrize(("name", "why"), [("m2100438", "no motor"), ("m2104548", "shaft")])
def test_machines_with_nothing_to_drive_say_why(name, why):
    built = _assemble(json.loads(gzip.decompress((made.HERE / f"{name}.json.gz").read_bytes()))["build"]["spec"])
    got = drive.program(built)
    assert got["drive"] is None and why in got["reason"]
    assert drive.package_files(built) == []


def test_a_name_cannot_write_code_into_the_program():
    spec = examples.robot_chassis()
    spec["name"] = "Base\\\nint bad = 1;\u2028*/ x\\"
    for part in spec["parts"]:
        if part["id"] == "motor_l":
            part["name"] = "M\r\nsystem(\"x\"); //\\"
    out = drive.program(_assemble(spec))["drive"]
    assert "\\" not in out["code"]
    for line in out["code"].splitlines():
        assert not line.startswith(("int bad", "system("))


def test_the_same_machine_gives_the_same_program_each_time():
    built, _, out = machine("robot_chassis")
    assert drive.program(built)["drive"] == out


# ------------------------------------------------------------------------------------------------ the preview on screen
def pulses(log: str, out: dict) -> list[dict]:
    """The compiled program's moves as they happened: the pulses between one delay() and the next, with their times."""
    step = [w["step"] for w in out["wiring"]]
    direction = [w["dir"] for w in out["wiring"]]
    level = dict.fromkeys(range(100), 0)
    got, now = [], []
    for row in log.splitlines():
        kind, *rest = row.split()
        if kind == "w":
            t, pin, value = map(int, rest)
            level[pin] = value
            if value and pin in step:
                i = step.index(pin)
                now.append((t / 1e6, i, 1 if level[direction[i]] else -1))
        elif kind == "d" and now:
            got.append(now)
            now = []
    if now:
        got.append(now)
    return [{"at": p[0][0], "end": p[-1][0], "times": p,
             "steps": [sum(d for _, i, d in p if i == k) for k in range(len(step))]} for p in got]


def done(move: dict, t: float) -> float:
    """The share of a move's steps sent after `t` seconds, as the page computes it (frontend/src/lib/playClock.ts)."""
    n = max(abs(s) for s in move["steps"])
    a, v = move["accel"], move["rate"]
    ramp = min(v / a, math.sqrt(n / a))
    v = min(v, a * ramp)
    whole = 2 * ramp + max(n - a * ramp * ramp, 0) / v
    t = min(max(t / move["s"], 0), 1) * whole
    if t < ramp:
        return a * t * t / 2 / n
    if t > whole - ramp:
        return 1 - a * (whole - t) ** 2 / 2 / n
    return (a * ramp * ramp / 2 + v * (t - ramp)) / n


@needs_cxx
@pytest.mark.parametrize("name", ["robot_chassis", "gear_reduction", "gripper", "p04", "p19", "m2103816", "m2104728"])
def test_the_preview_is_what_the_compiled_program_does(name, tmp_path):
    built, m, out = machine(name)
    play = out["play"]
    _, log = execute(tmp_path, out, "setup(); loop()")
    real = pulses(log, out)
    shown = [x for x in play["moves"] if x["steps"] is not None and any(x["steps"])]
    assert [x["steps"] for x in shown] == [x["steps"] for x in real]              # every move, every motor, every step
    for a, b in zip(shown, real):
        assert b["at"] == pytest.approx(a["at"], abs=0.05)                         # it starts when the preview says
        last = 1 / min(math.sqrt(a["accel"]), a["rate"])                           # the wait after the final pulse
        assert b["end"] - b["at"] + last == pytest.approx(a["s"], abs=0.002 + 0.01 * a["s"])
        n = max(abs(s) for s in a["steps"])
        lead = max(range(len(a["steps"])), key=lambda i: abs(a["steps"][i]))
        for share in (0.25, 0.5, 0.75):
            sent = sum(1 for t, i, _ in b["times"] if i == lead and t - b["at"] <= share * a["s"])
            assert sent == pytest.approx(done(a, share * a["s"]) * n, abs=max(3, 0.03 * n))
    assert play["moves"][-1]["at"] + play["moves"][-1]["s"] == pytest.approx(play["total_s"])
    for g in play["groups"]:                                                        # the solids turn as motion.py turns them
        i = motor_ids(built, out).index(motor_ids(built, out)[g["motor"]])
        steps = [200 if k == i else 0 for k in range(len(out["wiring"]))]
        vector = next(v for x, v in zip(m["groups"], turned(built, m, out, steps)) if x["components"] == g["components"])
        assert np.allclose(vector, np.array(g["axis"]) * 200 * g["per_step"], atol=1e-9)


@pytest.mark.parametrize("name", ["robot_chassis", "p06", "m2104728"])
def test_the_preview_drives_the_body_as_far_as_the_program_says(name):
    built, m, out = machine(name)
    ground = out["play"]["ground"]

    def body(move: dict) -> tuple[float, float]:
        """mm forward and degrees to the left, as the page moves the body (frontend/src/lib/playClock.ts)."""
        mm = [s * k for s, k in zip(move["steps"], ground["mm_per_step"])]
        left = np.mean([v for v, side in zip(mm, ground["side"]) if side < 0])
        right = np.mean([v for v, side in zip(mm, ground["side"]) if side > 0])
        return (left + right) / 2, math.degrees((right - left) / ground["track_mm"])

    moves = {x["line"]: x for x in out["play"]["moves"] if x["steps"] is not None}
    for line, forward, leftwards in (("forward(200);", 200, 0), ("back(200);", -200, 0),
                                     ("turnLeft(90);", 0, 90), ("turnRight(90);", 0, -90)):
        got = body(moves[line])
        assert got[0] == pytest.approx(forward, abs=0.2) and got[1] == pytest.approx(leftwards, abs=0.2)
    hubs = [bbox_centre(built, d.wheel) for d in built.resolved.spec.duty.drives]
    away = np.array(ground["pivot"]) - sum(hubs) / len(hubs)
    up = np.array(ground["up"])
    assert np.linalg.norm(away - np.dot(away, up) * up) < 1.0                      # it turns about the middle of its wheels
    assert np.allclose(ground["ahead"], -np.array(m["ground"]["direction"]))


# ------------------------------------------------------------------------------------------------ a path pointed out
# points (mm ahead, mm left of the start): ahead, beside, behind, and one nearer than the program moves for
POINTS = [(300, 0), (300, 300), (-250, 120), (-248, 121), (600, -700)]


def legs_of(points):
    return [{"ahead": a, "left": b} for a, b in points]


def path_of(name: str, legs: list[dict]) -> tuple:
    built, m, _ = machine(name)
    answer = drive.program(built)
    return built, m, drive.along(answer["kit"], legs)["drive"]


def setup_calls(code: str) -> list[str]:
    """The lines setup() of this program drives with, as written."""
    body = code.split("void setup() {")[1].split("\nvoid loop()")[0]
    return [line.strip().rstrip(";") for line in body.split("drivers(true);")[1].splitlines()
            if re.match(r"\s*(turnLeft|turnRight|forward)\(", line)]


def measured_end(built, m: dict, out: dict, moves: list, poses: list | None = None) -> np.ndarray:
    """Where the pulses leave the base: mm ahead and left of its start, and degrees turned. The wheels' size and places are
    measured on the solids here, not taken from what the program was written with."""
    ahead, up = -np.array(m["ground"]["direction"]), np.array(m["ground"]["up"])
    leftward = np.cross(up, ahead)
    hubs = {d.wheel: bbox_centre(built, d.wheel) for d in built.resolved.spec.duty.drives}
    across = {w: float(np.dot(c, leftward)) for w, c in hubs.items()}
    mid = (max(across.values()) + min(across.values())) / 2
    lefts, rights = [w for w in hubs if across[w] > mid], [w for w in hubs if across[w] < mid]
    track = np.mean([across[w] for w in lefts]) - np.mean([across[w] for w in rights])
    x = y = h = 0.0
    for move in moves:
        went = travel(built, m, out, move.steps)
        a, b = (float(np.mean([np.dot(went[w], ahead) for w in side])) for side in (lefts, rights))
        d, t = (a + b) / 2, (b - a) / track
        chord = d if abs(t) < 1e-9 else 2 * d / t * math.sin(t / 2)
        x, y, h = x + chord * math.cos(h + t / 2), y + chord * math.sin(h + t / 2), h + t
        if poses is not None:
            poses.append((x, y, math.degrees(h)))
    return np.array([x, y, math.degrees(h)])


@needs_cxx
@pytest.mark.parametrize("name", ["robot_chassis", "p06", "m2104728"])
def test_the_program_of_a_path_ends_where_it_was_pointed(name, tmp_path):
    built, m, out = path_of(name, legs_of(POINTS))
    calls = setup_calls(out["code"])
    assert calls and all(re.fullmatch(r"(turnLeft|turnRight|forward)\([1-9]\d*\)", c) for c in calls)
    moves, _ = execute(tmp_path, out, "drivers(true); " + "; ".join(calls))
    moves = moves[1:]
    shown = [x for x in out["play"]["moves"] if x["steps"] is not None]
    assert [x["line"].rstrip(";") for x in shown] == calls
    assert [x["steps"] for x in shown] == [x.steps for x in moves]                 # the preview is these pulses
    poses: list = []
    measured_end(built, m, out, moves, poses)
    done_moves, far = 0, 0.0
    for asked, leg in zip(POINTS, out["path"]):
        done_moves += bool(leg["turn"]) + bool(leg["forward"])
        x, y, _ = poses[done_moves - 1]
        assert math.hypot(x - leg["end"]["ahead"], y - leg["end"]["left"]) < 1.5   # the page's end is the measured end
        if leg["forward"]:
            far = leg["forward"]
        # half a degree of turn and half a millimetre of distance are rounded away, and each to a whole motor step:
        # it does not add up, since a leg starts from where the legs before it have truly left the base
        bound = far * math.sin(math.radians(0.6)) + 1.5 if leg["forward"] else drive.PATH_NEAR_MM + 1.5
        assert math.hypot(x - asked[0], y - asked[1]) <= bound, (asked, leg, x, y)
        assert leg["off_mm"] <= bound
    assert out["path"][3] == {**out["path"][3], "turn": 0, "forward": 0}           # too near to move for


@needs_cxx
def test_the_program_of_typed_moves_turns_and_drives_what_was_typed(tmp_path):
    legs = [{"turn": 90, "forward": 0}, {"turn": 0, "forward": 250}, {"turn": -180, "forward": 100}]
    built, m, out = path_of("robot_chassis", legs)
    calls = setup_calls(out["code"])
    assert calls == ["turnLeft(90)", "forward(250)", "turnRight(180)", "forward(100)"]
    moves, _ = execute(tmp_path, out, "drivers(true); " + "; ".join(calls))
    x, y, h = measured_end(built, m, out, moves[1:])
    assert (x, y) == (pytest.approx(0, abs=2), pytest.approx(150, abs=2))
    assert h == pytest.approx(-90, abs=0.5)
    _, log = execute(tmp_path, out, "setup(); loop()")                             # and the whole program runs as written
    assert [x["steps"] for x in pulses(log, out)] == [x.steps for x in moves[1:]]
    assert "Drives your path: 350 mm in all, with 270° of turning on the spot." in out["does"]
    assert "Drives your path" in out["wiring_md"]


def test_the_page_asks_for_a_path_and_only_bounded_whole_numbers_get_in():
    spec = examples.robot_chassis()
    with TestClient(app) as client:
        plain = client.post("/api/systems/drive", json={"spec": spec}).json()
        assert "kit" not in plain and plain["drive"]["play"]["path"] is None
        r = client.post("/api/systems/drive", json={"spec": spec, "path": [{"ahead": 200, "left": 100}]})
        assert r.status_code == 200, r.text
        got = r.json()["drive"]
        assert "turnLeft(27);" in got["code"] and "forward(224);" in got["code"] and "forward(200);" not in got["code"]
        assert got["play"]["path"][0]["ahead"] == pytest.approx(200, abs=3)
        assert client.post("/api/systems/drive", json={"spec": spec}).json() == plain      # the standard one is as it was
        bad = ["forward(1);", [], [{"ahead": "200", "left": 0}], [{"ahead": 200.5, "left": 0}], [{"ahead": True, "left": 0}],
               [{"ahead": 1001, "left": 0}], [{"turn": 181, "forward": 0}], [{"turn": 0, "forward": -1}],
               [{"turn": 0}], [{"turn": 0, "forward": 1, "line": "x"}], [{"ahead": 1, "left": 1}] * 13]
        for path in bad:
            assert client.post("/api/systems/drive", json={"spec": spec, "path": path}).status_code == 422, path
        r = client.post("/api/systems/drive", json={"spec": examples.gripper(), "path": [{"ahead": 100, "left": 0}]})
        assert r.status_code == 422 and "path" in r.text

# ------------------------------------------------------------------------------------------------ on the site and in the zip
def test_the_page_asks_for_it():
    with TestClient(app) as client:
        r = client.post("/api/systems/drive", json={"spec": examples.gripper()})
        assert r.status_code == 200, r.text
        assert r.json()["drive"]["file"] == "two_finger_gripper.ino"


def test_the_build_package_holds_the_same_program_and_wiring():
    spec = examples.gear_reduction()
    with TestClient(app) as client:
        shown = client.post("/api/systems/drive", json={"spec": spec}).json()["drive"]
        r = client.post("/api/systems/export/package/zip", json={"spec": spec})
        assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.read("drive/single_stage_gear_reduction/single_stage_gear_reduction.ino").decode() == shown["code"]
        assert z.read("drive/WIRING.md").decode() == shown["wiring_md"]


def test_the_machines_of_made_need_no_rebuild():
    """drive.py changes no build: it must not be part of the digest that says the machines of /made are stale."""
    assert "systems/drive.py" in made.OUTSIDE


def test_a_name_in_the_wiring_file_is_no_tag_and_no_picture():
    """The package of a shared machine is opened by somebody else. Its other .md files already kept names literal; this one didn't
    (found on 2026-12-20)."""
    s = examples.gear_reduction()
    s["name"] = '<img src="https://example.invalid/x.png"> ![x](https://example.invalid/y.png)'
    motor = next(p for p in s["parts"] if p.get("hardware"))
    motor["name"] = "Motor | <script>alert(1)</script>"
    data = package.package_file(s)[0]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        text = z.read("drive/WIRING.md").decode()
        programs = [z.read(n).decode() for n in z.namelist() if n.endswith(".ino")]
    assert "<img" not in text and "<script" not in text and "](" not in text.replace("\\](", "")
    assert "alert(1)" in text                       # the name itself is still there, to be read
    for line in "".join(programs).splitlines():     # and in the program a name stands in comments alone
        assert line.lstrip().startswith("//") or not ("example.invalid" in line.split("//")[0] or "alert" in line.split("//")[0])
