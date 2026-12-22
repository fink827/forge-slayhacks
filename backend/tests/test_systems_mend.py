"""The mender (forge/systems/mend.py): every rule on a real answer of FORGE's own model, with the problems FORGE found in it.
The answers are from the development data of the mender (generated requests, the model's first answer to each). Nothing is built
here except in the two tests that say so: a candidate must read without problems, and say in a sentence what was changed."""
import asyncio

import pytest

from forge.systems import mend, own, shorthand

CASES = {
 "2102324": {
  "request": "Create five NEMA 17 steppers under a plate (550 x 60 x 10mm) in a row each turning a 60mm wheel.",
  "answer": "name Plate with motors and wheel\nplate: plate petg length=550 width=60 thickness=10 corner_holes=no\nmotor_*5: @nema17\nwheel_*5: wheel petg diameter=60 width=15 bore_type=round bore_diameter=motor_*.shaft_diameter tire_groove=no\nplate.bottom > motor_*.face at=-110,0;-40,0;40,0;110,0\nmotor_*.shaft > wheel_*.hub_back +plate.thickness+4\npass motor_*.pilot thru plate c=0.3\nbolt motor_*.mount_* thru plate",
  "problems": [
   "Line 5: at= has 4 places for a group of 5."
  ]
 },
 "2101444": {
  "request": "Please design five NEMA 17 stepper motors each with a 35 mm long shaft and a 25 mm long body mouted on top of a 480×90×9 mm plate in a line, with 100 mm between their shafts, with their shafts pointing down through the plate, each turning a wheel 50 mm across and 30 mm wide. The plate stands on eight 60 mm alu feet that are 10 mm diameter.",
  "answer": "name Plate with motors and wheel on legs\nplate: plate petg length=480 width=90 thickness=9 corner_holes=no\nfoot_*8: cylinder al6061 diameter=10 height=60\nmotor_*5: @nema17 body_length=25 shaft_length=35\nwheel_*5: wheel petg diameter=50 width=30 bore_type=round bore_diameter=motor_*.shaft_diameter tire_groove=no\nplate.bottom > foot_*.top at=plate.length/2-8,plate.width/2-8;(plate.length/2-8)/3,plate.width/2-8;-(plate.length/2-8)/3,plate.width/2-8;-(plate.length/2-8),plate.width/2-8;plate.length/2-8,-(plate.width/2-8);0,-(plate.width/2-8);-(plate.length/2-8),-(plate.width/2-8)\nplate.top > motor_*.face at=-100,0;-50,0;0,0;50,0;100,0\nmotor_*.shaft > wheel_*.hub_back +plate.thickness+4\nbolt foot_*.top M3 thru plate into foot_*\npass motor_*.pilot thru plate c=0.3\nbolt motor_*.mount_* thru plate",
  "problems": [
   "Line 6: at= has 7 places for a group of 8."
  ]
 },
 "2100000": {
  "request": "Create a rover base with plate 215.9 mm x 152.4 mm x 10 mm, a pair of 5 inch wheels 19 mm wide and two NEMA 17 motors. It can carry 0.75kg.",
  "answer": "from robot_base\ndeck: length=215.9 width=152.4 thickness=10\nwheel_l: diameter=127 width=19\nduty payload_kg=0.75",
  "problems": [
   "Interference between parts: 10 pairs of parts overlap: wheel_l and screw_3 by 39.40 mm³; wheel_l and screw_4 by 39.40 mm³; wheel_l and screw_5 by 39.40 mm³. wheel_l hits screw_3 as it turns (by 5.50 mm); wheel_l hits screw_4 as it turns (by 5.50 mm); wheel_l hits screw_5 as it turns (by 5.50 mm)."
  ]
 },
 "2102506": {
  "request": "Please build me a gearbox driven by a StepperOnline NEMA 17. Below it is a bottom plate (170 millimetres x 95 millimetres), and five 80 millimetres legs 10 millimetres in diameter between the two.",
  "answer": "from gear_reduction\nbase: length=170 width=95\nleg_*5: cylinder petg diameter=10 height=80\nback.bottom > leg_*.top at=back.length/2-20,back.width/2-8;0,back.width/2-8;-(back.length/2-20),back.width/2-8;back.length/2-20,-(back.width/2-8);-(back.length/2-20),-(back.width/2-8)\nbolt leg_*.top M3 thru back into leg_*",
  "problems": [
   "Line 2: 'base' needs what it is right after the colon: @ and a library item, or one of plate, gear, box, cylinder, tube, bracket, wheel; not 'length=170'."
  ]
 },
 "2102694": {
  "request": "Can you make a motor stand: a StepperOnline NEMA 17 on a bracket on a 135 x 95 x 8mm plate, turning a 50mm wheel (20mm wide)? The plate sits on eight 75mm feet 10mm diameter. Don't bother with a spring.",
  "answer": "from motor_stand\nbase: length=135 width=95 thickness=8\nmotor: @stepperonline_17hs19_2004s1\nwheel: wheel petg diameter=50 width=20 bore_diameter=motor.shaft_diameter flat_depth=motor.shaft_diameter-motor.shaft_flat_across tire_groove=no\nfoot_*8: cylinder petg diameter=10 height=75\nmotor.shaft > wheel.hub_back +max(bracket.thickness+4,motor.shaft_length-15)\nbase.bottom > foot_*.top at=base.length/2-8,base.width/2-8;(base.length/2-8)/3,base.width/2-8;-(base.length/2-8)/3,base.width/2-8;-(base.length/2-8),base.width/2-8;base.length/2-8,-(base.width/2-8);(base.length/2-8)/3,-(base.width/2-8);-(base.length/2-8)/3,-(base.width/2-8);-(base.length/2-8),-(base.width/2-8)\nbolt foot_*.top M3 thru base into foot_*",
  "problems": [
   "Line 4: 'wheel' is already a part of motor_stand: write only what changes, `wheel: key=value`."
  ]
 },
 "2100600": {
  "request": "Give me a gearbox on a NEMA 17 stepper. The output turns a 55 mm long arm 20 mm wide and 5 mm thick. Mount it over a base plate measuring 185x110x7 mm on four 75 mm legs (10 mm across).",
  "answer": "from gear_reduction\ndrop wheel\nbase: length=185 width=110 thickness=7\narm: box petg length=55 width=20 height=5\nleg_*4: cylinder petg diameter=10 height=75\nshaft.axis > arm.bottom +back.height+spacer_1.height+front.height+4\nback.bottom > leg_*.top corners=back.length/2-20,back.width/2-8\npass shaft.axis thru arm c=0.1\nbolt leg_*.top M3 thru back into leg_*",
  "problems": [
   "Line 2: 'drop wheel': drop takes a part of the example, a mate (a.x > b.y), a joint (bolt a.x), `features id` or `duty`.",
   "Line 3: 'base' needs what it is right after the colon: @ and a library item, or one of plate, gear, box, cylinder, tube, bracket, wheel; not 'length=185'."
  ]
 },
 "2100614": {
  "request": "I'd like a reduction gearbox on a StepperOnline NEMA 17 stepper. The output shaft carries round knob (5 cm diameter, 1 cm wide) and then gear.",
  "answer": "from gear_reduction\nshaft: height=back.height+spacer_1.height+front.height+21\nknob: cylinder petg diameter=50 height=10\ngear: gear petg module=1.5 teeth=30 face_width=8 bore_diameter=shaft.diameter flat_depth=gear.flat_depth bore_type=d_shaft\nshaft.axis > knob.bottom +back.height+spacer_1.height+front.height+4\nshaft.axis = gear.bore +back.height+spacer_1.height+front.height+4+knob.height+2\npass shaft.axis thru knob c=0.1",
  "problems": [
   "Line 4: 'gear' is already a part of gear_reduction: write only what changes, `gear: key=value`."
  ]
 },
 "2103880": {
  "request": "lower plate 135 by 120 by 10 mm,\nupper plate 130 by 110 by 10 mm above lower plate on five 70 mm pillars 10 mm across, each 20 mm from the edges,\non upper plate: a pair of NEMA 17s on PETG L bracket, one at each end, 100 mm ABS wheel on each shaft",
  "answer": "name Two plates with motor brackets and wheel\nlower: plate petg length=135 width=120 thickness=10 corner_holes=no\nupper: plate petg length=130 width=110 thickness=10 corner_holes=no\npost_*5: cylinder petg diameter=10 height=70\nbracket_*2: bracket petg base_length=50 upright_height=motor_1.flange+bracket_1.thickness+10 width=motor_1.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4\nmotor_*2: @nema17\nwheel_*2: wheel abs diameter=100 width=15 bore_type=round bore_diameter=motor_*.shaft_diameter tire_groove=no\nlower.top > post_*.bottom at=upper.length/2-20,upper.width/2-20;(upper.length/2-20)/3,upper.width/2-20;-(upper.length/2-20)/3,upper.width/2-20;-(upper.length/2-20),upper.width/2-20;upper.length/2-20,-(upper.width/2-20);0,-(upper.width/2-20);-(upper.length/2-20),-(upper.width/2-20)\nlower.top > upper.bottom +post_1.height\nupper.top > bracket_*.base_bottom at=-(upper.length/2-bracket_1.base_length/2),0,0;upper.length/2-bracket_1.base_length/2,0,180\nbracket_*.upright_inner > motor_*.face\nmotor_*.shaft > wheel_*.hub_back +bracket_*.thickness+4\nbolt post_*.bottom M3 thru lower into post_*\nbolt post_*.top M3 thru upper into post_*\npass motor_*.pilot thru bracket_* c=0.3\nbolt motor_*.mount_* thru bracket_*\nbolt bracket_*.base_hole_* M3 thru bracket_* into upper",
  "problems": [
   "Line 8: at= has 7 places for a group of 5."
  ]
 }
}

CASES = {int(k): v for k, v in CASES.items()}


def candidates(seed):
    c = CASES[seed]
    return mend.mend(c["answer"], c["problems"], c["request"])


def readable(m):
    return mend.read_problems(m.text) == []


def test_places_laid_out_again_for_motors_in_a_row():
    """seed 2102324: five motors, four places. The request says five, so the places are laid out again."""
    first = candidates(2102324)[0]
    assert first.rules == ("places",) and readable(first)
    assert first.says == ("Laid out 5 places for the group motor_*5: the text gave 4 places for 5 parts.",)
    spec = shorthand.read(first.text)
    assert len([p for p in spec["parts"] if p["id"].startswith("motor_")]) == 5
    assert len({(m.get("dx"), m.get("dy")) for m in spec["mates"] if m["b"].startswith("motor_")}) == 5     # five different places


def test_places_of_a_ring_of_legs_keep_the_inset():
    """seed 2101444: eight feet, seven places on the ring: one more place, written like the others."""
    first = candidates(2101444)[0]
    assert readable(first) and "8 places" in first.says[0]
    line = next(x for x in first.text.split("\n") if x.startswith("plate.bottom > foot_*.top"))
    assert line.count(";") == 7


def test_places_too_many_for_the_group():
    """seed 2103880: seven places for five posts: both readings are offered, the request (five) decides the order."""
    got = candidates(2103880)
    assert got[0].says[0].startswith("Laid out 5 places") and readable(got[0])
    assert any(m.says[0].startswith("Wrote 7 parts") for m in got)


def test_the_count_is_the_other_reading_when_the_request_says_it():
    c = CASES[2101444]
    # a request that names the places' count and not the parts' count: counting the parts as the places do comes first
    got = mend.mend(c["answer"], c["problems"], "plate on seven feet")
    assert got[0].says[0].startswith("Wrote 7 parts")


def test_wheel_seat_of_the_robot_base():
    """seed 2100000: the wheel turns into the motor's screws; the example seats a wheel of another size 5 mm clear."""
    got = candidates(2100000)
    assert got[0].rules == ("wheel_seat",) and readable(got[0])
    assert "drop motor_l.shaft = wheel_l.bore" in got[0].text and "wheel_r.width/2" in got[0].text
    assert "5 mm clear" in got[0].says[0]


def test_wheel_seat_only_for_that_problem():
    c = CASES[2100000]
    assert mend.mend(c["answer"], ["Plate: thickness is 4 mm."], c["request"]) == []


def test_a_plate_that_was_only_described_is_written_out_with_its_legs():
    """seed 2102506: `base: length=170 width=95` where the gearbox has no base."""
    got = candidates(2102506)
    first = next(m for m in got if m.rules == ("unmade_part",))
    assert readable(first)
    assert "base: plate petg length=170 width=95 thickness=6 corner_holes=no" in first.text
    assert "base.top > back.bottom +leg_1.height" in first.text and "bolt leg_*.bottom M3 thru base into leg_*" in first.text


def test_a_part_written_again_in_full_is_written_as_what_changes():
    """seed 2102694: `wheel: wheel petg ...` after `from motor_stand`, which has a wheel."""
    first = candidates(2102694)[0]
    assert first.rules == ("remade_part",) and readable(first)
    assert "wheel: diameter=" in first.text and "wheel petg" not in first.text
    assert first.says == ("Wrote only what changes of `wheel`, which the motor_stand already has.",)


def test_a_second_gear_gets_another_name():
    """seed 2100614: a gear after `from gear_reduction`, which has one; the later lines that name it follow."""
    first = candidates(2100614)[0]
    assert readable(first) and "gear_2: gear petg" in first.text and "shaft.axis = gear_2.bore" in first.text
    assert first.says == ("Named the new part `gear_2`: the gear_reduction already has a part called gear.",)


def test_drop_of_a_part_the_example_does_not_have():
    """seed 2100600: `drop wheel` after `from gear_reduction`."""
    got = candidates(2100600)
    assert any(m.rules == ("unknown_drop",) and "drop wheel" not in m.text for m in got)


def test_a_declining_answer_is_never_mended():
    assert mend.mend("cannot FORGE's parts include no springs", ["Line 1: x"], "a spring") == []
    assert mend.mend("", ["x"], "") == []


def test_mend_is_pure_and_deterministic():
    assert candidates(2102324) == candidates(2102324)


def test_search_tries_the_cheapest_candidate_and_counts_builds():
    c = CASES[2102324]
    asked = []

    async def judge(text):
        asked.append(text)
        return []

    got = asyncio.run(mend.search(c["answer"], c["problems"], c["request"], judge))
    assert got is not None and got.text == asked[0] and len(asked) == 1


def test_search_stops_after_three_builds():
    c = CASES[2103880]
    asked = []

    async def judge(text):
        asked.append(text)
        return ["Interference between parts: 1 pair of parts overlap: a and b by 1 mm³"]

    assert asyncio.run(mend.search(c["answer"], c["problems"], c["request"], judge)) is None
    assert len(asked) <= mend.MAX_BUILDS


def test_search_skips_texts_that_do_not_read_without_a_build():
    c = CASES[2102324]
    asked = []

    async def judge(text):
        asked.append(text)
        return []

    assert asyncio.run(mend.search(c["answer"], c["problems"] + ["Line 99: x"], "x", judge)) is not None
    assert all(mend.read_problems(t) == [] for t in asked)


def test_own_run_counts_a_mended_proposal_as_that_proposal(monkeypatch):
    """The model's first text has a slip; FORGE's code corrects it; it is attempt 1 and carries the sentences and both texts."""
    c = CASES[2102324]
    monkeypatch.setenv("FORGE_OWN_MODEL_URL", "http://127.0.0.1:9")
    asked = []

    async def fake_generate(url, text, temperature, seconds, rules=None, so_far=None):
        asked.append(text)
        return c["answer"], 10, False

    async def build_job(spec, seconds, say):
        return {"checks": [{"id": "fit", "title": "Fit", "status": "pass", "detail": ""}], "spec": spec}

    monkeypatch.setattr(own, "generate", fake_generate)
    monkeypatch.setattr(own.architect, "judge", lambda build: [])

    async def go():
        return [e async for e in own.run(c["request"], build_job)]

    events = asyncio.run(go())
    attempt = next(e for e in events if e["type"] == "attempt")
    assert attempt["n"] == 1 and attempt["ok"] and attempt["mended"][0].startswith("Laid out 5 places")
    assert attempt["model_text"].strip() == c["answer"].strip() and attempt["mended_text"] != attempt["model_text"]
    assert attempt["model_problems"] == c["problems"]
    result = events[-1]["data"]
    assert result["ok"] and result["mended"] == attempt["mended"] and len(asked) == 1 and len(result["attempts"]) == 1


@pytest.mark.parametrize("seed", [2102324, 2100000])
def test_a_mended_proposal_passes_everything_a_proposal_must(seed):
    """Built for real, once: the corrected text reads, builds, fails no check and has the numbers of the request."""
    from forge.ownmodel import verify

    c = CASES[seed]
    first = candidates(seed)[0]
    problems, _ = verify.judged(first.text, c["request"])
    assert problems == []


# ------------------------------------------------------------------------------------------ legs screwed into a motor
DISC = "a motor that spins a 150 mm disc, standing on four legs"
LEGS_INTO_MOTOR = ("name Motor with disc on legs\nmotor: @nema17\ndisc: cylinder petg diameter=150 height=8\nleg_*4: cylinder petg diameter=12 height=50\n"
                   "motor.shaft > disc.bottom +4\nmotor.shaft > leg_*.bottom corners=motor.shaft_diameter*0.3,0.3\npass motor.shaft thru disc c=0.1\n"
                   "bolt leg_*.bottom M3 thru motor into leg_*")      # round 4's own answer, all three times, on 2026-12-20
BOUGHT = ["Line 8: motor is a bought part, and only made parts are cut."]


def test_legs_screwed_into_a_motor_stand_under_a_plate_the_motor_is_bolted_to():
    got = [m for m in mend.mend(LEGS_INTO_MOTOR, BOUGHT, DISC) if m.rules == ("legs_into_motor",)]
    assert len(got) == 1 and readable(got[0]) and "can't be drilled" in got[0].says[0]
    lines = got[0].text.splitlines()
    assert "base: plate petg length=max(disc.diameter,90) width=base.length thickness=6 corner_holes=no" in lines
    assert {"base.bottom > motor.face", "bolt motor.mount_* thru base", "pass motor.pilot thru base c=0.3",
            "base.bottom > leg_*.top corners=base.length/2-8,base.width/2-8", "bolt leg_*.top M3 thru base into leg_*"} <= set(lines)
    assert "motor.shaft > disc.bottom +base.thickness+4" in lines           # as far above the plate as the text had it above the motor
    assert not any("thru motor into" in x or x.startswith("motor.shaft > leg_") for x in lines)


def test_legs_into_a_motor_only_for_that_problem_and_a_free_motor_face():
    assert not [m for m in mend.mend(LEGS_INTO_MOTOR, ["Line 8: something else."], DISC) if m.rules == ("legs_into_motor",)]
    held = LEGS_INTO_MOTOR.replace("pass motor.shaft", "plate: plate petg length=90 width=90 thickness=6\nplate.bottom > motor.face\npass motor.shaft")
    assert not [m for m in mend.mend(held, ["Line 10: motor is a bought part, and only made parts are cut."], DISC) if m.rules == ("legs_into_motor",)]
    three = LEGS_INTO_MOTOR.replace("leg_*4:", "leg_*3:")
    assert not [m for m in mend.mend(three, BOUGHT, DISC) if m.rules == ("legs_into_motor",)]


def test_legs_into_a_motor_mended_passes_everything_a_proposal_must():
    """Built for real, once: the plate reads, builds, fails no check, is the kind of thing asked and has the 150 mm disc."""
    from forge.ownmodel import verify
    from forge.systems import kind

    first = next(m for m in mend.mend(LEGS_INTO_MOTOR, BOUGHT, DISC) if m.rules == ("legs_into_motor",))
    problems, _ = verify.judged(first.text, DISC)
    assert problems == []
    assert kind.compare(DISC, shorthand.read(first.text))["answer"] == "yes"
