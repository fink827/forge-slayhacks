"""How a system moves, and what its moving solids run into (forge/systems/motion.py): known answers."""
import copy
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import worker
from forge.api import app
from forge.systems import build_cache, examples, motion, shorthand, view
from forge.systems.build import assemble
from forge.systems.gripper import turn

H = {"X-Forge-Client": "c" * 32}
_built: dict = {}


def motor_arm() -> dict:
    """The motor stand with a bar where its wheel was: 110 × 14 × 6 mm, held at its middle, level, over a wide base."""
    s = copy.deepcopy(examples.motor_stand())
    s["parts"][0]["params"]["width"] = 140
    s["parts"][3] = {"id": "arm", "template": "custom", "name": "Arm", "material": "petg",
                     "params": {"base_shape": "box", "length": 110, "width": 14, "height": 6}}
    s["links"] = [x for x in s["links"] if not x["set"].startswith("wheel.")]
    s["mates"][2] = {"a": "motor.shaft", "b": "arm.bottom", "kind": "align", "offset": "motor.shaft_length - arm.height / 2", "title": "Arm on the shaft"}
    s["joints"].append({"kind": "pass", "at": "motor.shaft", "through": ["arm"], "clearance": 0.1, "title": "Shaft through the arm"})
    return s


def motor_only() -> dict:
    s = copy.deepcopy(examples.motor_stand())
    s["parts"].pop()
    s["mates"].pop()
    s["links"] = [x for x in s["links"] if not x["set"].startswith("wheel.")]
    return s


MAKE = {"robot": examples.robot_chassis, "gears": examples.gear_reduction, "gripper": examples.gripper, "stand": examples.motor_stand,
        "arm": motor_arm, "bare": motor_only}


@pytest.fixture
def machine():
    def get(name):
        if name not in _built:
            b = assemble(MAKE[name]())
            _built[name] = (b, motion.plan(b))
        return _built[name]
    return get


def ids(g):
    return {n.split("/")[0] for n in g["components"]}


def speed_at(g, p):
    """Velocity (mm for one degree of the motion) of a point that turns with group `g`."""
    w = math.radians(g["per_unit"]) * np.array(g["axis"])
    return np.cross(w, np.array(p) - np.array(g["origin"]))


# ---------------------------------------------------------------------------------------- what moves, and how fast
def test_the_gear_reduction_turns_at_the_ratio_of_its_teeth(machine):
    built, got = machine("gears")
    m = got["motion"]
    pinion, gear = m["groups"]
    assert got["reason"] is None and m["of"] == "motor"
    assert pinion["components"] == ["motor/Shaft", "pinion"]           # the motor's body is not among them
    assert ids(gear) == {"gear", "shaft"}                              # the D of the bore takes the output shaft along
    assert pinion["per_unit"] == 1.0 and gear["per_unit"] == pytest.approx(-18 / 45)
    assert gear["mesh"] == ["pinion", "gear"] and pinion["axis"] == gear["axis"]
    # rolling without slip: where the pitch circles touch, both gears move the same way at the same speed
    a, b = (np.array(g["origin"]) for g in m["groups"])
    d = (b - a) * [1, 1, 0]
    touch = a + d * 18 / 63
    assert speed_at(pinion, touch)[:2] == pytest.approx(speed_at(gear, touch)[:2]) and np.linalg.norm(speed_at(pinion, touch)) > 0.1
    assert [(s["label"], s["per_unit"]) for s in m["speeds"]] == [("Motor", 1.0), ("Output shaft", pytest.approx(0.4))]
    assert "gives no speed" in m["speed_from"] and m["assumed"] == []
    assert any("bearing" in s and "stand still" in s for s in m["still"])


def test_both_wheels_roll_the_base_the_same_way_without_slipping(machine):
    built, got = machine("robot")
    m = got["motion"]
    left, right = m["groups"]
    assert "wheel_l" in ids(left) and "wheel_r" in ids(right) and not ids(left) & ids(right)
    # the set screw of each wheel goes round with it, the deck, the brackets and the skids do not move
    assert all(sum(x.startswith("screw_") for x in ids(g)) == 1 for g in m["groups"])
    assert {n for g in m["groups"] for n in ids(g) if not n.startswith("screw_")} == {"motor_l", "motor_r", "wheel_l", "wheel_r"}
    r = built.resolved.values["wheel_l"]["diameter"] / 2
    assert m["speed_m_s"] == 0.3 and m["speeds"][0]["rpm"] == pytest.approx(0.3 * 60000 / (2 * math.pi * r))
    assert m["speeds"][0]["rpm"] == pytest.approx(built.duty["drive"]["wheel_rpm"])       # the number the drive check uses
    assert m["unit_per_s"] == pytest.approx(m["speeds"][0]["rpm"] * 6)
    ground = np.array(m["ground"]["direction"]) * m["ground"]["mm_per_unit"]
    assert np.linalg.norm(ground) == pytest.approx(math.pi * r / 180)
    for g in (left, right):
        low = np.array(g["origin"]) - r * np.array(m["ground"]["up"])
        assert speed_at(g, low) == pytest.approx(ground, abs=1e-9)      # the rim's lowest point goes with the ground


def test_the_gripper_closes_as_far_as_its_grip_check_says(machine):
    built, got = machine("gripper")
    m = got["motion"]
    duty = built.duty
    assert (m["open"], m["close"]) == (30.0, pytest.approx(duty["grip"]["turn_deg"]))
    a, b = m["groups"]
    assert {"gear_a", "finger_a"} <= ids(a) and {"gear_b", "finger_b"} <= ids(b)
    assert a["per_unit"] * b["per_unit"] * float(np.dot(a["axis"], b["axis"])) == pytest.approx(-1)      # 31 : 31 teeth, the other way
    assert [g["components"] for g in m["groups"]] == [g["components"] for g in duty["motion"]["groups"]]
    assert m["object"]["size"][0] == m["object"]["width_mm"] == 40.0 and "only drawn" in m["object"]["note"]


def test_a_wheel_nothing_holds_is_shown_turning_and_said_to_be_assumed(machine):
    _, got = machine("stand")
    (g,) = got["motion"]["groups"]
    assert ids(g) == {"motor", "wheel"} and "motor/Shaft" in g["components"] and "motor/Motor" not in g["components"]
    assert len(got["motion"]["assumed"]) == 1 and "Nothing in the design fixes Wheel" in got["motion"]["assumed"][0]


def test_a_part_placed_from_another_turns_only_if_the_shaft_holds_it(machine):
    """The wheel at the same place, but placed from the bracket's face: the design may mean it to stand there, so it is
    not shown turning, unless its bore holds it to the shaft."""
    s = copy.deepcopy(examples.motor_stand())
    s["mates"][2] = {"a": "bracket.upright_inner", "b": "wheel.bore", "kind": "against", "offset": "wheel.width / 2 - motor.shaft_length", "title": "Wheel"}
    b = assemble(s)
    assert b.parts["wheel"].transform[:3, 3] == pytest.approx(machine("stand")[0].parts["wheel"].transform[:3, 3])
    assert motion.plan(b) == {"motion": None, "reason": "Wheel is round the shaft of Motor, but it is placed from a part that stands still and nothing fixes it to the shaft."}
    next(x for x in s["links"] if x["set"] == "wheel.bore_diameter")["to"] = "motor.shaft_diameter - 0.2"
    got = motion.plan(assemble(s))["motion"]
    assert [g["components"] for g in got["groups"]] == [g["components"] for g in machine("stand")[1]["motion"]["groups"]]
    assert got["assumed"] == []


def test_what_cannot_be_worked_out_gives_a_reason_and_no_motion(machine):
    assert machine("bare")[1] == {"motion": None, "reason": "No part that could turn is on the shaft of Motor."}
    plate = {"kind": "system", "name": "Plate", "ground": "p", "links": [], "mates": [], "joints": [],
             "parts": [{"id": "p", "template": "mounting_plate", "name": "Plate"}]}
    assert motion.plan(assemble(plate)) == {"motion": None, "reason": "There is no motor in this machine, so nothing turns it."}
    loose = copy.deepcopy(examples.motor_stand())
    loose["joints"] = [j for j in loose["joints"] if not j["title"].startswith("Motor screw")]
    got = motion.plan(assemble(loose))
    assert got["motion"] is None and "not screwed to Base" in got["reason"]


def test_a_fault_in_the_derivation_never_stops_a_build(machine, monkeypatch):
    monkeypatch.setattr(motion, "_Links", lambda built: 1 / 0)
    assert motion.plan(machine("stand")[0]) == {"motion": None, "reason": "How this machine moves could not be worked out."}


# ---------------------------------------------------------------------------------------- stepping the solids through it
def test_the_arm_stops_at_the_angle_geometry_gives(machine):
    """A level bar of half length 55 and half thickness 7, its axis h above the base: its lower corner reaches the base
    when 55 sin θ + 7 cos θ = h. The same both ways."""
    built, got = machine("arm")
    m = got["motion"]
    base = built.parts["base"].world[0].shape.BoundingBox()
    h = m["groups"][0]["origin"][2] - base.zmax
    theta = math.degrees(math.asin(h / math.hypot(55, 7)) - math.atan2(7, 55))
    c = motion.check(built, m)
    assert c["status"] == "collision" and {x["b"] for x in c["clashes"]} == {"base"} and c["clash"]["parts"] == ["arm", "base"]
    assert [x["angle_deg"] for x in c["clashes"]] == [pytest.approx(theta, abs=motion.ONSET_DEG + 0.01)] * 2
    assert c["free"] == [pytest.approx(-theta, abs=0.06), pytest.approx(theta, abs=0.06)]
    assert c["clash"]["volume_mm3"] > 0 and "Arm meets Base after" in c["headline"]
    # independently: the two solids are apart just before, and share material just after
    arm, g = built.parts["arm"].world[0].shape, m["groups"][0]
    for d, meets in ((theta - 0.2, False), (theta + 0.2, True)):
        x = arm.moved(motion.location(turn(np.array(g["origin"]), np.array(g["axis"]), d))).intersect(built.parts["base"].world[0].shape)
        assert (x.Volume() > 1e-3 if x.Solids() else False) is meets


def test_the_gears_mesh_at_the_true_ratio_and_cut_at_a_wrong_one(machine):
    built, got = machine("gears")
    m = got["motion"]
    c = motion.check(built, m)
    (t,) = c["teeth"]
    assert c["status"] == "clear" and c["tested"] == 24 and c["finished"] and "in 24 steps" in c["headline"]
    assert t["positions"] == motion.TEETH_POSITIONS and t["pitch_deg"] == pytest.approx(20)
    assert 0.05 < t["gap_min_mm"] <= t["gap_max_mm"] < t["gap_min_mm"] + 0.01      # an involute pair keeps its backlash all the way round
    wrong = copy.deepcopy(m)
    wrong["groups"][1]["per_unit"] = +0.4                 # the same way round: the teeth run into each other
    bad = motion.check(built, wrong)
    assert bad["status"] == "collision" and bad["clash"]["parts"] == ["pinion", "gear"] and bad["clash"]["volume_mm3"] > 0.01


def test_a_large_overlap_is_not_written_as_a_power_of_ten():
    assert [motion._mm3(v) for v in (0.4832, 16.31, 1110.4)] == ["0.483", "16.3", "1110"]


def test_wheels_turn_clear_and_time_running_out_is_said(machine):
    built, got = machine("robot")
    c = motion.check(built, got["motion"])
    assert c["status"] == "clear" and c["clashes"] == [] and c["free"] is None
    cut = motion.check(built, got["motion"], budget=0.0)
    assert cut["status"] == "unknown" and not cut["finished"] and cut["headline"].startswith("Not finished: 1 position of 24")


TWO_ARMS = """plate: plate petg length=220 width=80 thickness=6 corner_holes=no
motor_*2: @nema17
arm_*2: box petg length={length} width=10 height=6
plate.bottom > motor_1.face dx=-50
plate.bottom > motor_2.face dx=50
motor_1.shaft > arm_1.bottom +plate.thickness+4 angle=7.5
motor_2.shaft > arm_2.bottom +plate.thickness+4 angle=7.5
pass motor_*.pilot thru plate c=0.3
bolt {screwed}.mount_* thru plate
pass motor_*.shaft thru arm_* c=0.1"""


def test_arms_that_meet_only_between_two_positions_are_found():
    """Both arms start at 7.5 degrees, so the 24 positions, 15 apart, pass over the place where they cross."""
    built = assemble(shorthand.read(TWO_ARMS.format(length=140, screwed="motor_*")))
    m = motion.plan(built)["motion"]
    c = motion.check(built, m)
    assert c["status"] == "collision" and c["clash"]["parts"] == ["arm_1", "arm_2"]
    at = c["clash"]["at"]
    assert at % 15 > 1 and at % 15 < 14
    def shared(v):                                     # independently: apart just before, sharing material just after
        a, b = (built.parts[g["part"]].world[0].shape.moved(motion.location(turn(np.array(g["origin"]), np.array(g["axis"]), v * g["per_unit"])))
                for g in m["groups"])
        x = a.intersect(b)
        return x.Volume() if x.Solids() else 0.0
    assert shared(at - 0.2) < 1e-3 < shared(at + 0.2)


def test_arms_that_stay_clear_only_when_turned_alike_say_so():
    """At right angles to each other, arms of 104 mm never meet while both turn alike; turned apart they could. Arms of 94 mm never reach."""
    for length, could_meet in ((104, True), (94, False)):
        text = TWO_ARMS.format(length=length, screwed="motor_*").replace("arm_2.bottom +plate.thickness+4 angle=7.5", "arm_2.bottom +plate.thickness+4 angle=97.5")
        built = assemble(shorthand.read(text))
        c = motion.check(built, motion.plan(built)["motion"])
        assert c["status"] == "clear" and ("every motor by the same angle" in c["headline"]) is could_meet


def test_a_motor_left_out_of_the_motion_is_named_and_not_called_clear():
    built = assemble(shorthand.read(TWO_ARMS.format(length=80, screwed="motor_1")))
    m = motion.plan(built)["motion"]
    assert [x["motor"] for x in m["left_out"]] == ["motor_2"]
    assert m["still"] == ["Motor 2 turns Arm 2, but it is not screwed to Plate, or to anything that is: drawn still, and not checked in motion."]
    c = motion.check(built, m)
    assert c["status"] == "unknown" and c["clashes"] == [] and "Motor 2 turns Arm 2" in c["headline"]


def test_the_fingers_reach_the_object_and_nothing_else(machine):
    built, got = machine("gripper")
    c = motion.check(built, got["motion"])
    assert c["status"] == "clear" and c["tested"] == 24 and "the fingers reach the object" in c["headline"]
    wide = copy.deepcopy(got["motion"])
    wide["close"] -= 2.0                                  # two degrees further they are inside it
    far = motion.check(built, wide)
    assert far["status"] == "unknown" and any("not the clean contact" in x for x in far["lines"])


def test_a_pin_the_finger_passes_between_two_positions_is_found():
    """Long fingers closing from 90 degrees go 3.8 degrees from one position to the next: 19 mm at the tip, more than the finger is wide."""
    built = assemble(shorthand.read("""from gripper
finger_a: length=300 width=12
finger_b: length=300 width=12
pin: cylinder steel1018 diameter=2 height=24
back: width=620 length=620
back.top > pin.bottom dx=-250.419 dy=180.905
bolt pin.bottom M2 thru back into pin
duty open_deg=90"""))
    m = motion.plan(built)["motion"]
    sw = motion._Sweep(built, m, 1e9)
    at = [m["open"] + (m["close"] - m["open"]) * k / (motion.POSITIONS - 1) for k in range(motion.POSITIONS)]
    assert not any(sw.shared("finger_a", "pin", v) for v in at) and sw.shared("finger_a", "pin", 54.5) > 1
    c = motion.check(built, m)
    assert c["status"] == "collision" and c["clash"]["parts"][0] == "finger_a" and 53 < c["clash"]["at"] < 57


def test_fingers_that_collide_are_said_at_the_opening_where_they_do(machine, monkeypatch):
    built, got = machine("gripper")
    hit = {"a": "finger_a", "b": "finger_b", "a_label": "Finger A", "b_label": "Finger B", "parts": ["finger_a", "finger_b"], "at": 30.0,
           "angle_deg": 30.0, "of": "Gear A", "seen_at": 30.0, "seen_deg": 30.0, "volume_mm3": 1039.2}
    monkeypatch.setattr(motion, "_swinging", lambda sw: {"pairs": 39, "clashes": [hit], "done": 1, "early": None, "gap": None})
    c = motion.check(built, got["motion"])
    assert c["status"] == "collision"
    assert c["headline"] == "Open by 30.0°, Finger A and Finger B share 1039 mm³."
    assert "1 of 24 positions" in c["lines"][0]


# ---------------------------------------------------------------------------------------- a result of its own
def test_the_build_carries_the_motion_and_nothing_else_changes(machine):
    built, got = machine("stand")
    before = copy.deepcopy(built.summary())
    drawn = view.view(built)
    assert drawn["run"] == got and drawn["motion"] is None
    motion.check(built, got["motion"])
    assert built.summary() == before


def test_the_route():
    with TestClient(app) as c:
        r = c.post("/api/systems/motion", json={"spec": examples.motor_stand()}, headers=H)
        assert r.status_code == 200 and r.json()["check"]["status"] == "clear" and r.json()["motion"]["groups"][0]["part"] == "wheel"
        r = c.post("/api/systems/motion", json={"spec": motor_only()}, headers=H)
        assert r.status_code == 200 and r.json()["motion"] is None and r.json()["check"] is None and r.json()["reason"]
        assert c.post("/api/systems/motion", json={"spec": {"kind": "system"}}, headers=H).status_code == 422


def test_an_answer_is_worked_out_once_and_an_unfinished_one_not_kept(monkeypatch):
    calls = []

    async def run(kind, spec, **kw):
        assert kind == "system_motion" and kw["timeout"] == worker.FEA_TIMEOUT_S
        calls.append(spec)
        return {"motion": {}, "check": {"finished": spec["a"] != 0}, "n": len(calls)}
    monkeypatch.setattr(build_cache, "_motion", type(build_cache._motion)())
    monkeypatch.setattr(worker.POOL, "run", run)
    with TestClient(app) as c:
        def ask(a):
            return c.post("/api/systems/motion", json={"spec": {"a": a}}, headers=H).json()["n"]
        assert [ask(1), ask(1), ask(0), ask(0), ask(1)] == [1, 1, 2, 3, 1]
        for k in range(build_cache.KEEP_MOTION + 3):
            ask(k + 5)
    assert len(build_cache._motion) == build_cache.KEEP_MOTION
