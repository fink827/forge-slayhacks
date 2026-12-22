"""What kind of thing a request asks for, and whether the machine is that kind (systems/kind.py): ordinary code, no model.

A false "FORGE can't make this" costs as much as a false pass, so most of these tests are about requests that must go through."""
import os
import re
from pathlib import Path

import pytest

from forge.ownmodel import daily
from forge.systems import kind, kind_words, shorthand
from forge.systems.kind import NO, UNKNOWN, YES

SENTENCES = Path(__file__).parent / "data" / "kind_sentences.txt"
BASE = shorthand.read("from robot_base")


def _phrases(xs) -> set[str]:
    return {daily.bare(x) for x in xs}


def _split(s: str) -> set[str]:
    return {p.strip() for p in s.split("|") if p.strip()}


# ------------------------------------------------------------------------------------------ the lists stay those of the lessons
def test_the_list_of_what_forge_makes_is_the_one_its_model_is_taught():
    assert set(kind_words.MADE) == {d.key for d in daily.DESIGNS}
    for d in daily.DESIGNS:
        assert _split(kind_words.MADE[d.key]) == _phrases(d.nouns + d.ways + d.wants), d.key


def test_the_list_of_what_forge_cant_make_is_the_one_its_model_is_taught():
    def key(r: str) -> str:
        return r.removeprefix(daily.NO) if r.startswith(daily.NO) else {daily.LARGE: "too large", daily.NOT_A_MACHINE: "not a machine"}[r]
    lessons = {key(r): _phrases(a + b) for r, a, b in daily.MISSING if r != daily.NO_REQUEST}
    assert {k: _split(v) for k, v in kind_words.LACKS.items()} == lessons
    assert _split(kind_words.TALK) == _phrases(daily.TALK)
    extras: dict[str, set[str]] = {}
    for v in daily.SPOILERS.values():
        for w, ways in v:
            extras.setdefault(w, set()).update(_phrases(ways))
    assert {k: _split(v) for k, v in kind_words.EXTRAS.items()} == extras
    assert set(kind.WHY) >= set(kind_words.LACKS) | set(kind.ALSO)


def test_the_running_site_does_not_load_the_lessons():
    for name in ("kind.py", "kind_words.py"):
        text = (Path(kind.__file__).parent / name).read_text()
        assert "ownmodel" not in text.replace("ownmodel/daily.py", "")


# ------------------------------------------------------------------------------------------ every request of the lessons
@pytest.mark.parametrize("start", [0, 1])
def test_no_request_of_a_lesson_that_gets_a_machine_is_declined_or_called_another_kind(start):
    wrong, seen = [], 0
    for seed in range(8_100_000 + start * 1500, 8_100_000 + (start + 1) * 1500):
        p = daily.generate(seed)
        if p.shorthand.startswith("cannot"):
            continue
        seen += 1
        if found := kind.declined(p.request):
            wrong.append((p.request, found["lacks"]))
        elif (k := kind.compare(p.request, shorthand.read(p.shorthand)))["answer"] == NO:
            wrong.append((p.request, k))
    assert seen > 1000 and wrong == []


def test_most_requests_the_lessons_answer_with_cannot_are_declined_at_once():
    asked = declined = 0
    for seed in range(8_200_000, 8_203_000):
        p = daily.generate(seed, "daily_cannot")
        if p.shorthand.startswith(daily.NO) and p.shorthand.removeprefix(daily.NO) in kind_words.LACKS:
            asked += 1
            declined += kind.declined(p.request) is not None
    assert asked > 1000 and declined / asked > 0.6          # the rest goes to the model, which may still decline


def test_a_machine_of_another_design_is_mostly_called_another_kind():
    designs = {d.key: shorthand.read(daily.generate(77, "daily_" + d.key).shorthand) for d in daily.DESIGNS}
    alike = [{"table", "riser", "plant", "stool", "bench", "pedestal", "bridge", "tubes", "shelf", "sandwich", "phone", "book", "bookend", "napkin", "dividers",
              "headphones", "roll", "box", "tray", "cup"}, {"turntable", "susan", "carousel", "prize"}, {"robot", "car", "rover", "toy_car", "cart"},
             {"arm", "arm_3"}, {"sweep", "barrier"}, {"gearbox", "gears"}, {"motor_stand", "motor_mount", "motor_wheel", "motor_disc", "winch", "stirrer"},
             {"crank", "roller", "shaft", "seesaw", "winch"}]
    group = {k: {i for i, g in enumerate(alike) if k in g} or {k} for k in designs}
    keys, said = sorted(designs), {YES: 0, NO: 0, UNKNOWN: 0}
    for seed in range(8_300_000, 8_301_500):
        p = daily.generate(seed)
        k = p.family.removeprefix("daily_")
        if k == "cannot":
            continue
        other = next(o for o in keys[seed % len(keys):] + keys if not group[o] & group[k])
        said[kind.compare(p.request, designs[other])["answer"]] += 1
    assert said[NO] / sum(said.values()) > 0.85 and said[YES] / sum(said.values()) < 0.04, said


# ------------------------------------------------------------------------------------------ sentences written for this test
def _sentences():
    rows = [line.rstrip("\n").split(" | ", 2) for line in SENTENCES.read_text().splitlines() if line and not line.startswith("#")]
    return [(i % 2 == 1, want.split(), trap == "trap", text) for i, (want, trap, text) in enumerate(rows, 1)]


def _read(text: str) -> str:
    w = kind.asked(text)
    return "cant" if w.lacks else w.key or "open"


def test_there_are_150_sentences_half_of_them_traps():
    rows = _sentences()
    assert len(rows) == 150 and sum(trap for _, _, trap, _ in rows) == 75


def test_the_sentences_kind_py_was_improved_on():
    for tuned, want, _, text in _sentences():
        if tuned and want != ["open"]:
            assert _read(text) in want or _read(text) == "open" and "cant" not in want and len(want) > 1, text


def test_the_sentences_kind_py_has_not_seen_are_mostly_read_right_and_none_is_declined_wrongly():
    rows = [(want, text) for tuned, want, _, text in _sentences() if not tuned]
    right = sum(_read(t) in w or w == ["open"] and _read(t) in ("open", "parts") for w, t in rows)
    assert all(_read(t) != "cant" for w, t in rows if "cant" not in w)
    assert right >= 0.9 * len(rows)


def test_a_two_wheel_robot_base_is_not_what_the_judge_asked_for():
    for text, called in [("a robot arm with two joints, lifts 200 g", "a robot arm with two joints"), ("little car, four wheels, one motor", "a car with four wheels"),
                         ("a robot car with four wheels", "a car with four wheels"), ("turntable for photographing shoes, 200 mm", "a turntable")]:
        assert kind.compare(text, BASE) == {"answer": NO, "asked": called, "got": "a two-wheel robot base"}, text
    assert kind.compare("a small two-wheeled robot", BASE)["answer"] == YES
    assert kind.compare("a plate with two motors and a wheel on each", BASE)["answer"] in (YES, UNKNOWN)


def test_what_forge_cant_make_is_declined_with_a_reason_a_person_can_act_on():
    found = kind.declined("a drone that flies for 20 minutes")
    assert found == {"what": "a drone", "lacks": "propellers", "why": kind.WHY["propellers"]}
    for text in ("make me a helicopter", "a humanoid robot that does the dishes", "a conveyor belt for small packages", "a chocolate cake"):
        assert kind.declined(text), text
    for text in ("a stand for my drone", "drone motor mount", "a robot that follows a drone", "a robot arm with two joints",
                 "a car with four wheels", "a six wheeled rover", "a lazy susan", "a winch", "a parking barrier", "a gripper", "a turntable"):
        assert kind.declined(text) is None, text


def test_a_word_with_a_slip_is_read_but_never_makes_a_no():
    w = kind.asked("Create a turntabel for spin art")
    assert w.key == "turntable" and not w.sure
    assert kind.compare("sppinniing tray.", shorthand.read("from motor_stand"))["answer"] != NO


@pytest.mark.skipif(not os.environ.get("FORGE_KIND_MINED"), reason="set FORGE_KIND_MINED to folders of right.jsonl, separated by ':'")
def test_no_accepted_request_of_the_mined_sets_is_declined_or_called_another_kind():
    import json
    wrong = []
    for folder in os.environ["FORGE_KIND_MINED"].split(":"):
        for line in (Path(folder) / "right.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r["right"].startswith("cannot"):
                continue
            if kind.declined(r["request"]) or kind.compare(r["request"], shorthand.read(r["right"]))["answer"] == NO:
                wrong.append(r["request"])
    assert wrong == []


def test_the_requests_the_page_offers_for_a_loose_motor_ask_for_a_design_whose_motor_is_held():
    """frontend/src/lib/loose.ts: a motor nothing holds gets one of these two sentences. Each is a way of asking that the model is taught,
    for a design with the motor screwed to a base."""
    for text, key in (("A motorized turntable with a 80 mm disc.", "turntable"), ("A motor with a wheel on a stand, the wheel 60 mm across.", "motor_stand")):
        assert kind.asked(text).key == key, text
        design = next(d for d in daily.DESIGNS if d.key == key)
        assert any(text.lower().startswith("a " + daily.bare(x).lower()) for x in design.nouns + design.ways), text
        for seed in range(20):
            m = kind.Machine(shorthand.read(daily.generate(seed, "daily_" + key).shorthand))
            assert m.motors and all(i in m.up for i in m.motors)
    loose = kind.Machine(shorthand.read(daily.generate(1, "daily_motor_disc").shorthand))
    assert [i for i in loose.motors if i not in loose.up] == ["motor"]


def test_a_models_refusal_is_believed_only_when_its_reason_holds_for_the_request():
    for reason in ("FORGE has no springs", "FORGE has no springs, and one can't be made from its solid parts", "FORGE's parts include no springs"):
        assert kind.refusal("A toy car driven by a clock spring", reason)["holds"], reason
    got = kind.refusal("a robot car with four wheels", "FORGE has no springs")
    assert not got["holds"] and got["can"] == "a car"
    assert not kind.refusal("a turntable for photographing shoes", "FORGE has no motors that small")["holds"]


def test_a_limit_is_believed_when_the_code_has_it_and_the_request_asks_past_it():
    wheels, fingers, gears = "FORGE's robot bases have at most 8 driven wheels", "FORGE's grippers have two fingers", "FORGE's gearboxes have one pair of gears, at most 25:1"
    heavy, steep, fast = "FORGE's robot bases carry at most 100 kg", "FORGE's robot bases climb at most 45 degrees", "FORGE's robot bases drive at most 10 m/s"
    grip, wide, strong = "FORGE's grippers hold at most 100 kg", "FORGE's grippers open at most 120 degrees", "FORGE's gearboxes deliver at most 1000 Nm"
    teeth, wheel, long = "FORGE's gears have at most 200 teeth", "FORGE's wheels are at most 500 mm in diameter", "FORGE's parts are at most 1000 mm long"
    for request, reason, holds in (
            ("a robot with fourteen wheels", wheels, True), ("A 12WD robot with 90mm wheels", wheels, True), ("a robot with 7 wheels on each side", wheels, True), ("a 10x10 robot", wheels, True),
            ("a 140 x 140 x 4 mm rectangular plate with nine holes", wheels, False), ("a 19x19 cm base plate", wheels, False), ("motor on a stand, 40 wheel 12 wide", wheels, False),
            ("a robot with eight wheels", wheels, False), ("a robot car with four 120 mm wheels", wheels, False), ("a 6x6 rover", wheels, False), ("a robot with 4 wheels on each side", wheels, False),
            ("a three-finger gripper", fingers, True), ("a claw with 5 prongs", fingers, True), ("a two-finger gripper with 90 mm fingers", fingers, False), ("a gripper", fingers, False),
            ("a gearbox with a ratio of 100:1", gears, True), ("a two-stage gearbox", gears, True), ("a double reduction gearbox", gears, True), ("something that makes my motor 500 times slower", gears, True),
            ("a gearbox with a ratio of 25:1", gears, False), ("a one-stage gearbox with a 4:1 ratio", gears, False), ("a gearbox for my stepper", gears, False),
            ("a robot to carry 200 kg", heavy, True), ("a robot to carry 1,000 kilos", heavy, True), ("a robot to carry 100 kg", heavy, False), ("a robot to carry 300 g", heavy, False),
            ("a rover that climbs a 60 degree slope", steep, True), ("a rover that climbs a 45 degree slope", steep, False), ("a robot with 60 mm wheels", steep, False),
            ("a car that drives 20 m/s", fast, True), ("a car that goes 80 km/h", fast, True), ("a car that goes 30 km/h", fast, False), ("a car that drives 1.5 m/s", fast, False),
            ("a gripper that holds 300 kg", grip, True), ("a gripper that holds 120 g", grip, False),
            ("a gripper whose fingers each open 150 degrees", wide, True), ("a gripper whose fingers each open 90 degrees", wide, False),
            ("a spur gear with 210 teeth and module 1", teeth, True), ("a gearbox whose big gear has 360 teeth", teeth, True), ("a gear with 200 teeth", teeth, False),
            ("a robot base with wheels 90 cm in diameter", wheel, True), ("a wheel of 70 cm on an axle", wheel, True), ("a robot base with 120 mm wheels on a 600 mm plate", wheel, False),
            ("a bench 2.5 metres long", long, True), ("a shelf 3 m wide", long, True), ("a shelf 80 cm wide", long, False),
            ("a gearbox for a load of 3000 Nm", strong, True), ("a gearbox for a load of 150000 Ncm", strong, True), ("a gearbox that delivers 60 Ncm", strong, False), ("a gearbox for a load of 900 Nm", strong, False)):
        assert kind.refusal(request, reason)["holds"] is holds, (request, reason)
    got = kind.refusal("a robot with fourteen wheels", wheels)
    assert got["lacks"] == "more driven wheels" and got["why"] == "Its robot bases have at most 8 driven wheels." and got["can"] == "a robot that drives"
    # a limit the code doesn't have, or one said of another kind of machine, is not believed
    assert not kind.refusal("a robot with fourteen wheels", "FORGE's robot bases have at most 6 driven wheels")["holds"]
    assert not kind.refusal("a robot arm with seven joints", "FORGE's arms have at most three joints")["holds"]
    assert not kind.refusal("a set of shelves that holds 200 kg", heavy)["holds"] and not kind.refusal("a robot to carry 200 kg", grip)["holds"]
    assert not kind.refusal("a gearbox with a ratio of 100:1", "FORGE's gearboxes have one pair of gears, at most 50:1")["holds"]


def test_the_limits_a_refusal_may_state_are_the_ones_the_duties_enforce():
    from pydantic import ValidationError
    from forge.systems.spec import DriveSpec, DutySpec, GearDutySpec, GripperDutySpec
    most = {pattern.split(" at most")[0].split(" have")[0] + "|" + pattern.rsplit(" ", 1)[1]: n for pattern, n, *_ in kind.LIMITS}
    assert len(kind.LIMITS) == 10 and kind.FINGERS == 2 and kind.PAIR == 25 and kind._TEETH.max == 200 and kind._WHEEL.max == 500
    drive = [DriveSpec(motor=f"m{i}", wheel=f"w{i}") for i in range(9)]
    base = {"payload_kg": 1.0, "drives": drive[:2]}
    for field, over in (("drives", drive), ("payload_kg", 100.5), ("slope_deg", 45.5), ("speed_m_s", 10.5)):
        assert DutySpec(**base)
        with pytest.raises(ValidationError):
            DutySpec(**(base | {field: over}))
    assert sorted(n for _, n, kinds, *_ in kind.LIMITS if "robot" in kinds) == [8, 10, 45, 100, 500]
    assert sorted(n for _, n, kinds, *_ in kind.LIMITS if "gripper" in kinds) == [2, 100, 120] and [n for _, n, kinds, *_ in kind.LIMITS if "gearbox" in kinds] == [200, 1000]
    assert GripperDutySpec.model_fields["open_deg"].metadata and GearDutySpec.model_fields["load_torque_ncm"].metadata and most


def test_the_words_of_the_lessons_for_a_missing_part_are_known():
    """What the own model is taught to refuse (ownmodel/near.py, gaps.py), in the words its lessons use: a reason the page doesn't believe
    is sent back to the model with "Write the machine"."""
    no = "FORGE's parts include no "
    for request, lacks in (("a robot that drives sideways", "mecanum or omni wheels"), ("a cart that moves in any direction without turning", "mecanum or omni wheels"),
                           ("a turntable with a slip ring in the middle", "slip rings"), ("a rover that hops over obstacles", "springs"), ("a wheel on a sprung arm", "springs"),
                           ("a robot with a dump bed", "hinges"), ("an arm that extends and retracts", "linear rails or linear bearings"), ("a carousel that rises as it turns", "lead screws or ball screws"),
                           ("an arm moved by tendons", "ropes or cables"), ("a rover that can swim", "propellers"), ("a gripper that knows when it holds something", "sensors"),
                           ("an arm with an electromagnet to pick up nails", "magnets"), ("a gearbox that I can shift between speeds", "clutches or brakes"),
                           ("a robot with 6 yellow TT motors", "DC motors"), ("a plate with an ESP32 board", "electronics"), ("a laser pointer on a motor", "lights or displays"),
                           ("a hatch opened by a linear actuator", "linear actuators")):
        assert kind.refusal(request, no + lacks)["holds"], request
    for request, lacks in (("a gear motor with spur gears for more torque", "DC motors"), ("a platform that raises my laptop", "lead screws or ball screws"), ("a balance beam 340 mm long", "sensors"),
                           ("something that stops books tipping over", "hinges"), ("a gate arm that lifts", "lead screws or ball screws"), ("a robot car with four wheels", "mecanum or omni wheels")):
        assert not kind.refusal(request, no + lacks)["holds"], request


def test_a_slip_in_3d_printed_is_not_read_as_three_wheels():
    base = shorthand.read(daily.generate(3, "daily_robot").shorthand)
    for said in ("3D printed", "3D printted", "3D pirnted", "3d prited", "3-D prinetd"):
        assert kind.asked(f"{said} wheeled robot to carry 1.5 kilos").n is None, said
        assert kind.compare(f"{said} wheeled robot to carry 1.5 kilos, with stepper motors!", base)["answer"] == kind.YES, said
    assert kind.asked("a 3d printted robot with 3 wheels").said == "robot with 3 wheels"        # wheels that are asked for stay
    assert kind.asked("a 3D printer").lacks == "linear rails or linear bearings"                 # a printer is a thing, and not one FORGE makes
def test_a_refusal_at_one_of_forges_limits_is_believed_when_the_request_asks_past_it():
    """Round five's reasons name the limits FORGE's own code has; each holds only for a request past that limit, in the model's wording or close to it."""
    wheels, fingers, gears = "FORGE's robot bases have at most 8 driven wheels", "FORGE's grippers have two fingers", "FORGE's gearboxes have one pair of gears, at most 25:1"
    heavy, mecanum = "FORGE's robot bases carry at most 100 kg", "FORGE's parts include no mecanum or omni wheels"
    for request, reason in (("Create a robot car with sixteen wheels", wheels), ("Little 14WD robot with 90mm wheels!", wheels), ("A robot with 7 wheels on each side", wheels),
                            ("build a twenty-four-wheel drive robot", wheels), ("a vehicle with 10 motors, a motor for every wheel", wheels), ("18x18 robot!", wheels),
                            ("a car with a motor on every one of its twelve wheels", wheels), ("a robot on ten 100 mm wheels", wheels),
                            ("a gripper with three fingers", fingers), ("a 5-finger robot hand", fingers), ("a three-jaw gripper", fingers),
                            ("a 50:1 gearbox", gears), ("Gearbox that makes it 60 times slower", gears), ("a gearbox with 150 times the torque", gears),
                            ("a double reduction gearbox", gears), ("a three-stage gearbox", gears), ("a gearbox that steps the speed down 3 times in a row", gears),
                            ("a robot that carries 200 kg", heavy), ("a robot base for half a tonne... that carries 1 t", heavy),
                            ("a robot that drives sideways", mecanum), ("a robot with mecanum wheels", mecanum), ("a cart that moves in any direction without turning", mecanum)):
        got = kind.refusal(request, reason)
        assert got["holds"] and got["why"], (request, reason)
    assert kind.refusal("a robot with sixteen wheels", "FORGE's robot bases have at most 8 driven wheels")["why"] == "Its robot bases have at most 8 driven wheels."
    for request, reason in (("a robot with ten wheels", "FORGE's robot bases can have at most eight wheels."), ("a robot with ten wheels", "FORGE’s robot bases have 8 driven wheels at most."),
                            ("a gripper with three fingers", "FORGE's grippers only have 2 fingers"), ("a gripper with three fingers", "FORGE's grippers have two jaws"),
                            ("a 60:1 gearbox", "FORGE's gearboxes have a single gear pair"), ("a 60:1 gearbox", "FORGE's gearboxes have at most 25 to 1"),
                            ("a robot that carries 150 kg", "FORGE's robot bases can carry a load of up to 100 kg"), ("a robot with omni wheels", "FORGE has no mecanum wheels")):
        assert kind.refusal(request, reason)["holds"], reason                  # the model's wording changes a little


def test_a_refusal_at_a_limit_holds_for_no_request_within_it():
    wheels, fingers, gears = "FORGE's robot bases have at most 8 driven wheels", "FORGE's grippers have two fingers", "FORGE's gearboxes have one pair of gears, at most 25:1"
    for request, reason in (("a robot with eight wheels", wheels), ("a robot with six 120 mm wheels", wheels), ("a robot with 12 mm wheels", wheels),
                            ("a robot with 120 millimetres wheels", wheels), ("a 4WD robot that carries 10 kg on 4 wheels", wheels),
                            ("a two-finger gripper", fingers), ("a gripper with 80 mm fingers", fingers), ("a gripper with 4.5 inch fingers", fingers),
                            ("a 20:1 gearbox", gears), ("a 25:1 gearbox", gears), ("a gearbox that makes it 5 times slower", gears), ("a gearbox from 2 to 10 Nm", gears),
                            ("a robot that carries 100 kg", "FORGE's robot bases carry at most 100 kg"), ("a robot car", "FORGE's parts include no mecanum or omni wheels"),
                            # a limit that is not FORGE's is not believed, even past it
                            ("a robot with ten wheels", "FORGE's robot bases have at most 6 driven wheels"), ("a 30:1 gearbox", "FORGE's gearboxes go up to 20:1"),
                            ("a robot that carries 80 kg", "FORGE's robot bases carry at most 50 kg"), ("a gripper with three fingers", "FORGE's grippers have four fingers")):
        assert not kind.refusal(request, reason)["holds"], (request, reason)


def test_forges_limits_are_read_from_the_code_that_enforces_them():
    from forge.ownmodel import near
    from forge.systems import spec
    from forge.templates import TEMPLATES
    assert (kind.WHEELS, kind.FINGERS, kind.RATIO, kind.CARRIES) == (near.WHEELS, near.FINGERS, near.RATIO, near.CARRIES) == (8, 2, 25, 100)
    with pytest.raises(ValueError):
        spec.DutySpec(drives=[spec.DriveSpec(motor="m", wheel="w")] * (kind.WHEELS + 1))
    with pytest.raises(ValueError):
        spec.DutySpec(drives=[spec.DriveSpec(motor="m", wheel="w")], payload_kg=kind.CARRIES + 1)
    teeth = next(p for p in TEMPLATES["spur_gear"].params if p.name == "teeth")
    assert teeth.max / teeth.min == kind.RATIO and set(spec.GearDutySpec.model_fields) >= {"pinion", "gear"}
    assert not any("mecanum" in i or "omni" in i for i in kind.LIBRARY)                       # no such wheel to buy


def test_3d_printed_is_how_a_thing_is_made_never_how_many_wheels_it_has():
    for text in ("3D printted wheeled robot", "3 D prnted wheeled robot", "a 3D printed wheeled robot", "3d-printable wheeled robot", "3D print a wheeled robot"):
        w = kind.asked(text)
        assert w.key == "robot" and w.n is None, (text, w)
        assert kind.compare(text, BASE)["answer"] == YES, text
    assert kind.asked("a 3d-printed 4 wheeled robot").n == 4 and kind.asked("3D printted robot with 4 wheels").n == 4
    assert kind.asked("a 3D printer").lacks and kind.asked("a 3D pen").lacks                  # still things FORGE has no parts for


def test_what_a_machine_holds_carries_or_serves_is_no_part_it_lacks():
    """Round five refused "something that can hold my camera" with "FORGE's parts include no sensors" and the page believed it, because the
    request says "camera". A stand for a camera has no camera in it: a reason is believed for what the machine is to have or do."""
    no = "FORGE's parts include no "
    got = kind.refusal("something that can hold my camera", no + "sensors")
    assert got == {"holds": False, "lacks": None, "why": None, "can": "a stand"}
    for request, lacks in (
            ("a camera stand", "sensors"), ("a stand for a camera", "sensors"), ("I'm making a camera rig. Design me a turntable.", "sensors"),
            ("a robot for my Arduino", "electronics"), ("a case for my Raspberry Pi", "electronics"), ("a phone stand", "electronics"), ("a cell phone stand for the kitchen", "electronics"),
            ("an electronics enclosure", "electronics"), ("I need to protect a circuit board from dust", "electronics"), ("something to put my screen on", "lights or displays"),
            ("My screen is too low, I need something under it.", "lights or displays"), ("a display pedestal", "lights or displays"), ("something to display a trophy on", "lights or displays"),
            ("a hand reel for Christmas lights", "lights or displays"), ("a speaker stand", "speakers"), ("something to hold sheet music on my desk", "speakers"),
            ("a cable reel for the garden", "ropes or cables"), ("something that winds up string", "ropes or cables"), ("a cable winder for a toy crane", "ropes or cables"),
            ("a gearbox for a garage door model", "hinges"), ("a cookbook stand", "heaters"), ("a paint brush holder", "DC motors"), ("something to carry water in", "nozzles or pipes"),
            ("a cake stand for a statue", "figures or free shapes"), ("a robot vacuum base for my Arduino", "pneumatic parts")):
        assert not kind.refusal(request, no + lacks)["holds"], (request, lacks)
    for request, lacks in (                                                 # what it is to have ("with a camera") or do ("that sees the car") is still a reason
            ("a stand with a camera that sees the car", "sensors"), ("a robot for my Arduino that follows a line", "sensors"), ("a plate with a motor on it that uses a camera module", "sensors"),
            ("a robot with an Arduino and a battery", "electronics"), ("something to charge my phone", "electronics"), ("a robot that I control with my phone", "electronics"),
            ("a motor bracket with a battery holder with batteries in it", "electronics"), ("a screw box with a screen", "lights or displays"), ("an LED ring on a stand", "lights or displays"),
            ("looking for an led ring on a stand.", "lights or displays"), ("a footstool with a built-in lamp", "lights or displays"), ("a phone stand that plays music", "speakers"),
            ("a gripper closed by a cable", "ropes or cables"), ("a motorised reel with a steel cable on it", "ropes or cables"), ("a book stand that folds up", "hinges"),
            ("a spacer frame that I can fold away for a circuit board", "hinges"), ("a fan motor holder with the motor", "DC motors"), ("a robot arm with a vacuum gripper", "pneumatic parts"),
            ("a robot with a lifting platform on top", "lead screws or ball screws"), ("a motor stand including a worm drive", "worm gears"), ("Looking for a servo-driven gripper.", "servo motors")):
        got = kind.refusal(request, no + lacks)
        assert got["holds"] and got["lacks"] == lacks, (request, lacks)


def test_a_word_that_only_looks_like_a_missing_part_is_no_reason():
    """ "50 mm of air between them" asks for no fan, "holes in the corners" for no bevel gears, and a table's legs are not a walker's."""
    no = "FORGE's parts include no "
    for request, lacks in (
            ("two plates with 50 mm of air between them", "pneumatic parts"), ("two plates with 50 mm of air between them", "fans"), ("a plate that measures 190 x 110 x 3 mm", "sensors"),
            ("a see-saw for dolls", "sensors"), ("a see-saw for dolls", "blades"), ("a headphone stand. I'd like to see it today.", "sensors"), ("a gearbox with straight-cut gears", "blades"),
            ("a cutting board rack", "blades"), ("a plate with four holes in the corners", "bevel gears"), ("a robot that drives forwards and backwards", "ratchets"),
            ("a robot that can climb a 12 degree slope", "joints for legs"), ("a tabletop with legs", "joints for legs"), ("a 3-legged plant stand", "joints for legs"),
            ("a boom gate for my model railway", "linear rails or linear bearings"), ("a robot with two sliding feet", "linear rails or linear bearings"), ("a planet rover", "wings"),
            ("a motor with a flywheel", "propellers"), ("a motor with a flywheel", "wings"), ("a barrier gate that swings up and down", "lead screws or ball screws"),
            ("a plate with an L-shaped bracket", "figures or free shapes"), ("a pipe with an outer diameter of 90 mm and a bore of 70 mm", "nozzles or pipes"), ("a folder organizer", "hinges"),
            ("a toast rack for my vinyl", "heaters"), ("a phone holder for watching videos", "switches or clockwork"), ("a robot that steers by turning its wheels at different speeds", "steering parts"),
            ("a 3D printed car with three 5 mm holes in its plate", "casters that swivel"), ("a base plate with three motors under it and three wheels 90 mm across on their shafts", "casters that swivel"),
            ("a spinning display with the motor underneath", "lights or displays"), ("I want to watch videos while I cook, make something for my phone", "heaters"),
            ("I want to watch videos while I cook, make something for my phone", "switches or clockwork"), ("a sturdy idler roller for fabric, 70 mm across", "cloth or leather")):
        assert not kind.refusal(request, no + lacks)["holds"], (request, lacks)
    for request, lacks in (
            ("a shelf with an air cylinder", "pneumatic parts"), ("something that measures temperature", "sensors"), ("an arm that sees what it picks up", "sensors"),
            ("a three-wheeled robot", "casters that swivel"), ("a car with three wheels that drives", "casters that swivel"), ("a platform that moves up and down", "lead screws or ball screws"),
            ("something shaped like a heart", "figures or free shapes"), ("a roller support that can only turn forwards", "ratchets"), ("something that climbs stairs", "joints for legs"),
            ("something that cuts paper", "blades"), ("a toaster", "heaters"), ("a robot with a sliding carriage", "linear rails or linear bearings"),
            ("A 4WD robot with legs.", "joints for legs")):
        got = kind.refusal(request, no + lacks)
        assert got["holds"] and got["lacks"] == lacks, (request, lacks)


def test_a_motor_size_or_a_bearing_is_missing_only_where_the_request_names_it():
    """ "FORGE's parts include no NEMA 23 motors" is no reason for a 23 cm plate: the number has to stand where it names the part."""
    no = "FORGE's parts include no "
    for request, lacks, holds in (
            ("a robot with six wheels on a 23 cm plate", "NEMA 23 motors", False), ("a NEMA 23 motor turning a wheel", "NEMA 23 motors", True), ("a NEMA 17 motor on an 8 mm plate", "NEMA 8 motors", False),
            ("a NEMA 17 motor turning a wheel", "NEMA 17 motors", False),                                                                # FORGE has that one
            ("a block with a 9 mm hole through the middle", "ball bearings for a 9 mm shaft", False), ("a 9 mm shaft in two ball bearings", "ball bearings for a 9 mm shaft", True),
            ("two ball bearings with a 30 mm bore and a shaft through them", "ball bearings for a 30 mm shaft", True), ("a shaft 40 mm long in a 6000 ball bearing", "ball bearings for a 40 mm shaft", False),
            ("a plate 620 mm long with a 608 bearing in it", "620 bearings", False), ("a shaft in two 6206 bearings", "6206 bearings", True), ("a shaft in two 6206 bearings", "6306 bearings", False),
            ("a shaft in two 608 bearings", "608 bearings", False)):                                                                    # and that one
        assert kind.refusal(request, no + lacks)["holds"] is holds, (request, lacks)


def test_a_slip_in_something_asks_for_nothing_the_thing_only_serves():
    """ "Let's make soething dolls can rock on" was read as a request for dolls and declined from FORGE's list before a model was asked.
    The list declines only what the machine is asked to be, and only when it still does with the slips read over."""
    for request in ("Let's make soething dolls can rock on, with a 350mm plank.", "somthing dolls can rock on", "sometihng dolls can rock on",
                    "i'm looking for somethign dolls can rock on, with a 14.5\" plank please"):
        w = kind.asked(request)
        assert (w.key, w.lacks, w.sure) == ("seesaw", None, False) and kind.declined(request) is None, request
        assert kind.compare(request, BASE)["answer"] == kind.UNKNOWN, request        # a slip read over is never ground for a "no"
    assert kind.asked("something dolls can rock on") == kind.Wish("seesaw", None, "something dolls can rock on")
    for request in ("something dolls can sit on", "a thing dolls can rock on", "a contraption cats can sleep on", "sometihng planes can land on", "a tihng dolls can rock on"):
        assert kind.declined(request) is None and kind.asked(request).key is None, request          # the dolls use it, they are not it: a model is asked
    for request, key in (("a platse sandwich", "sandwich"), ("Do you know how to make a plaate sandwich please?", "sandwich"),
                         ("Can you dseign a robot chassis? It has a load of 600 g. Add gliders 17 mm diameter.", "robot")):
        w = kind.asked(request)
        assert (w.key, w.lacks, w.sure) == (key, None, False), request
    for request, lacks in (("a doll", "figures or free shapes"), ("dolls", "figures or free shapes"), ("a drone", "propellers"), ("a flyng drone", "propellers"),
                           ("something that flies", "propellers"), ("some kind of drone thing", "propellers"), ("Please dsign something to charge my phone.", "electronics"),
                           ("an axe", "blades"), ("two axes for chopping wood", "blades")):
        assert kind.declined(request)["lacks"] == lacks, request                    # what is asked to be made is still declined
    for request in ("Build a 19.5*12 cm plate with a pinion driving a gear on a shaft in the same plate. The axes are 5.25 cm apart.", "two gears, their axes 40 mm apart"):
        assert kind.declined(request) is None, request                              # more than one axis is no axe


def test_a_slip_in_a_four_letter_word_or_after_the_first_letter_is_read_over_too():
    """ "plte sandwich", "rbot chassis: gliders" and "Can you dsign a robot chassis? ... gliders" were declined from FORGE's list: a word of four
    letters was never read over, and "dsign" was read as "sign". The first letter is never the slip, and a four-letter word is read only as the
    one five-letter word FORGE knows that it is with a letter dropped."""
    assert [kind._spell(w) for w in ("plte", "pate", "rbot", "dsign", "dseign")] == ["plate", "plate", "robot", "design", "design"]
    assert [kind._spell(w) for w in ("plae", "boat", "cart", "gear", "ham")] == ["plae", "boat", "cart", "gear", "ham"]   # three words fit "plae"
    for request, key in (("Need a plte sandwich for my electronics.", "sandwich"), ("A pate sandwich.", "sandwich"),
                         ("Do you know how to make an ABS plte sandwich? I only need the mechanical parts.", "sandwich"),
                         ("rbot chassis: 20mm gliders", "robot"), ("rbot platform: 2 gliders 2.2 cm across", "robot"),
                         ("Can you dsign a robot chassis? It has a load of 600 g. Add gliders 17 mm diameter. It also has a 210 × 210 × 8 mm deck.", "robot")):
        w = kind.asked(request)
        assert (w.key, w.lacks, w.sure) == (key, None, False) and kind.declined(request) is None, request
    for request, lacks in (("a ham sandwich", "not a machine"), ("a boat hull with gliders", "propellers"), ("Please dsign something to charge my phone.", "electronics"),
                           ("a plae sandwich", "not a machine"), ("a rbot drone", "propellers")):
        assert kind.declined(request)["lacks"] == lacks, request                    # what is asked to be made is still declined


def test_something_that_holds_a_thing_is_a_stand_or_holder_for_it():
    for text, want in (("something that can hold my camera", "riser"), ("something to hold my camera", "riser"), ("something that holds my phone", "phone"),
                       ("something that can hold my pens", "tubes"), ("a thing which could hold my headphones", "headphones"), ("a holder for my camera", "riser")):
        assert kind.asked(text).key == want, text
    assert kind.declined("something that can hold my camera") is None and kind.declined("a camera")["lacks"] == "sensors"
    assert kind.asked("Make a case for my camera").key == "box" and kind.asked("something that can hold my drone").key is None
    box = shorthand.read("box: enclosure petg length=120 width=80 height=50")
    assert kind.compare("something that can hold my camera", box) == {"answer": NO, "asked": "a stand", "got": "a box"}


def test_a_request_that_names_no_kind_is_restated_in_the_kind_read_from_it():
    assert kind.restated("something that can hold my camera") == "a stand that can hold my camera"
    assert kind.restated("I need something that can hold my camera steady") == "I need a stand that can hold my camera steady"
    assert kind.restated("a stand for my camera") is None                 # it names its kind
    assert kind.restated("something that can hold my drone") is None       # FORGE reads no kind from it
    assert kind.restated("make me a spaceship") is None


# ------------------------------------------------------------------------------------------ what a strict judge found on 2026-12-21
def _lesson(key: str) -> dict:
    return shorthand.read(daily.generate(77, "daily_" + key).shorthand)


def test_the_frame_of_a_thing_that_flies_is_declined_like_the_thing():
    """"A quadcopter frame with four motors" came back as a turntable that passed every check, and the page never said it was no quadcopter."""
    for text, what in (("a quadcopter frame with four motors", "a quadcopter frame"), ("a drone frame", "a drone frame"), ("FPV drone frame with 4 arms", "an FPV drone frame"),
                       ("a frame for my drone", "a frame for my drone"), ("a chassis for a small racing drone", "a chassis for a small racing drone"), ("the frame of a drone", "a frame of a drone"),
                       ("a multirotor", "a multirotor"), ("a multi-rotor frame", "a multi-rotor frame"), ("a hexacopter", "a hexacopter"), ("an octocopter frame", "an octocopter frame"),
                       ("a tricopter", "a tricopter"), ("a UAV frame", "a UAV frame"), ("a helicopter body", "a helicopter body")):
        assert kind.declined(text) == {"what": what, "lacks": "propellers", "why": kind.WHY["propellers"]}, text
    assert kind.declined("an airframe for a glider")["lacks"] == "wings"
    said = kind.compare("a quadcopter frame with four motors", _lesson("turntable"))          # and a machine made for it anyway is not called one
    assert (said["answer"], said["asked"]) == (NO, "a quadcopter frame")
    # what holds, carries or stores one is still made, and so is the frame of anything else
    for text in ("a stand for my drone", "drone motor mount", "a quadcopter stand", "a box for my drone", "a case for my quadcopter", "a landing pad for my drone", "a frame for my robot",
                 "a robot chassis", "a picture frame", "a frame with four motors", "a bike frame", "a frame", "a plate with four motors on it for my quadcopter"):
        assert kind.declined(text) is None, text


def test_a_winch_an_arm_and_a_turntable_are_known_as_what_they_are():
    """"FORGE can't confirm that this is what you asked for" stood over a spool on a motor that was asked for as a winch "with a hand-sized drum",
    and over an arm on a motor that was asked for as a robot arm: both are on FORGE's own list of what it makes."""
    winch, reel, sweep, arm, table = (_lesson(k) for k in ("winch", "crank", "sweep", "arm", "turntable"))
    for text in ("a winch that lifts 5 kg", "a winch that lifts 5 kg with a hand-sized drum", "a motorised spool, hand-sized", "a winch that fits in my hand and lifts 2 kg",
                 "a cable winch for my desk", "a hand-held electric reel", "a spool", "a hoist drum"):
        assert kind.compare(text, winch)["answer"] == YES, text
    for text in ("a reel", "a hand winch", "a hand-cranked spool", "a reel with a hand-sized drum", "a spool"):
        assert kind.compare(text, reel)["answer"] == YES, text
    for text in ("a turntable", "a hand-sized turntable", "a motorised turntable for a hand-held camera"):
        assert kind.compare(text, table)["answer"] == YES, text
    for text in ("a hand-cranked winch", "a hand winch", "a winch I turn by hand", "a hand-turned turntable"):          # asked for by hand, and it has a motor: no yes
        assert kind.compare(text, table if "turntable" in text else winch)["answer"] == UNKNOWN, text
    for text in ("a robot arm", "a robot arm that picks up a 200 g cup and drops it in a bin", "a small robotic arm for my desk", "a robot arm with one joint", "an arm", "an arm that lifts a pen"):
        assert kind.compare(text, sweep)["answer"] == YES, text                   # one motor turning an arm is an arm
    for text in ("a robot arm", "a robot arm that picks up a 200 g cup and drops it in a bin", "an arm", "a robot arm with two joints"):
        assert kind.compare(text, arm)["answer"] == YES, text
    assert kind.compare("a robot arm with two joints", sweep) == {"answer": NO, "asked": "a robot arm with two joints", "got": "a motor turning an arm"}
    for text in ("an arm with an elbow", "a jointed arm", "a SCARA arm", "an articulated arm", "an arm with a shoulder and an elbow", "a drawing robot arm"):
        assert kind.compare(text, sweep)["answer"] == UNKNOWN, text               # more than one joint is meant, though none is counted
    for text, machine in (("give me an arm with three mtors pease", sweep), ("an arm with 3 jionts", arm), ("a robot arm for my 2 kids", sweep)):
        assert kind.compare(text, machine)["answer"] == UNKNOWN, text            # a count this can't read may be a count of joints: no yes
    for text in ("a robot arm", "a winch", "a turntable"):
        assert kind.compare(text, BASE)["answer"] == NO, text
    for text in ("a spool", "a hoist drum", "an arm"):
        assert kind.compare(text, BASE)["answer"] == UNKNOWN, text                # a part's name alone is never ground for a "no", nor for a yes to any machine


def test_a_declined_thing_is_named_with_its_article_and_as_it_was_typed():
    """The page said "FORGE can't make robot that walks." """
    for text, what in (("a humanoid robot that walks on two legs", "a robot that walks"), ("A robot that walks", "a robot that can walk"), ("something that flies", "something that can fly"),
                       ("a machine that launches rockets", "a machine that can launch rockets"), ("a thing that makes noise", "something that can make noise"),
                       ("Make me an LED strip", "an LED strip"), ("fpv drone", "an FPV drone"), ("an umbrella", "an umbrella"), ("an hourglass", "an hourglass"),
                       ("a unicorn that grants wishes", "a unicorn that grants wishes"), ("a 3D pen", "a 3D pen"), ("scissors", "scissors"), ("a pair of roller skates", "roller skates"),
                       ("some money", "money"), ("a bus", "a bus"), ("a chest of drawers", "a chest of drawers"), ("a robot with six legs", "a robot with six legs"),
                       ("a million dollars", "a million dollars"), ("a bust of Einstein", "a bust of Einstein"), ("MAKE ME A DRONE", "a drone"), ("Drone", "a drone"), ("two drones", "drones"),
                       ("a four-legged robot", "a four-legged robot"), ("an e-bike", "an e-bike"), ("a USB hub", "a USB hub"), ("an iPad", "an iPad")):
        assert kind.declined(text)["what"] == what, text
    seen = 0
    for table in (kind.ALSO, kind_words.LACKS):                   # and every thing of the lists, alone and in a sentence
        for phrase in (p for all_ in table.values() for p in _split(all_)):
            for text in (phrase, f"I need {phrase if re.match(r'(?:an?|the|some|something|my) ', phrase) else 'a ' + phrase} for my desk"):
                if (found := kind.declined(text)) is None:
                    continue
                seen += 1
                what = found["what"]
                bare = re.sub(r"^(?:an?|the) ", "", what)
                head = re.split(rf" {kind._ABOUT} ", bare + " ")[0].split()[-1].lower()
                if what == bare:               # no article: it names itself ("something that …"), or is many things, or a stuff
                    assert re.match(kind._DETERMINED, what) or head in kind.NO_COUNT or head.endswith("s") and not head.endswith(("ss", "us", "is")), (text, what)
                else:
                    assert what.startswith("an ") == kind._an(re.split(r"\W", bare)[0]), (text, what)
                    assert not re.match(r"a [aeio]|an [bcdgjkpqtvwyz]", what), (text, what)
    assert seen > 900


def test_an_answer_that_cant_be_confirmed_still_says_which_kind_was_read_when_one_was():
    """The page's "can't confirm" box said FORGE couldn't tell what kind of thing was meant, also when it had read the kind. It names
    `asked` and `got` now, so both are there whenever a kind was read, and `asked` is None only when none was."""
    sweep, winch = _lesson("sweep"), _lesson("winch")
    for text, machine, asked in (("a jointed arm", sweep, "a robot arm"), ("an arm with an elbow", sweep, "a robot arm"), ("a hand-cranked winch", winch, "a reel"),
                                 ("a hand reel", winch, "a reel")):
        said = kind.compare(text, machine)
        assert (said["answer"], said["asked"]) == (UNKNOWN, asked) and said["got"] == kind.Machine(machine).name(), text
    for text in ("something nice for my desk", "a spool", "a plate"):
        assert kind.compare(text, BASE) == {"answer": UNKNOWN, "asked": None, "got": "a two-wheel robot base"}, text
