"""Writes practice.json (the PRACTICE exam) and practice_refs.json (one reference SystemSpec per design request).

    cd backend && python ../docs/evidence/ownmodel/exam/make_practice.py

Run it again and the same two files come out. Check them with
    python -m forge.bench.ownmodel_exam grade-refs ../docs/evidence/ownmodel/exam/practice.json ../docs/evidence/ownmodel/exam/practice_refs.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import refkit as K  # noqa: E402

MOT = ["nema17", "stepperonline_17hs19_2004s1"]
SOM = ["stepperonline_17hs19_2004s1"]
FLAT = {"flat": True}
CYL = {"shape": ["cylinder", "tube"]}
CBOX = {"tpl": "custom", "shape": "box"}
ITEMS: list[tuple[dict, dict]] = []


def item(id_: str, category: str, request: str, expect: list[dict], ref: dict) -> None:
    ITEMS.append(({"id": id_, "category": category, "request": request, "expect": expect}, ref))


def decline(id_: str, request: str, missing: list[str], why: str) -> None:
    ITEMS.append(({"id": id_, "category": "decline", "request": request, "expect": [], "missing": missing}, {"cannot": why}))


def motors(n=1, hw=MOT, **kw):
    return [{"type": "count", "sel": {"hw": hw}, "n": n}] + ([{"type": "motor", "sel": {"hw": hw}, "n": n, **kw}] if kw else [])


# ------------------------------------------------------------------------------------------------ near the four examples
item("p01", "near",
     "ok so i got a NEMA 17 with a 34mm long body and I want it on an L-bracket on a 11 x 7.5 cm base plate, 7mm thick. "
     "put a 70mm wheel, 18mm wide, on the shaft. thx",
     motors(1, body_length=34) + [{"type": "box", "sel": FLAT, "l": 110, "w": 75, "t": 7}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 70, "len": 18},
                                  {"type": "count", "sel": {"tpl": "wheel"}, "n": 1}, {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.stand(body_length=34, plate_l=110, plate_w=75, plate_t=7, wheel_d=70, wheel_w=18))

item("p02", "near",
     "Our robotics team needs a base for this year's robot: two wheels, a deck 19 cm long and 13.5 cm wide, 100 mm wheels, "
     "driven by two StepperOnline NEMA 17 motors. It has to carry 2 kg up a 4 degree ramp.",
     motors(2, SOM) + [{"type": "box", "sel": FLAT, "l": 190, "w": 135}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 100, "n": 2},
                       {"type": "count", "sel": {"tpl": "wheel"}, "n": 2}, {"type": "duty", "field": "payload_kg", "is": 2},
                       {"type": "duty", "field": "slope_deg", "is": 4}],
     K.base(190, 135, 100, 2.0, 4.0))

item("p03", "near",
     "Gearbox for the StepperOnline 17HS19-2004S1 stepper: a pair of spur gears, 3 to 1, module 1.5, and it has to deliver "
     "80 N·cm at the output.",
     motors(1, SOM) + [{"type": "gears", "ratio": 3, "module": 1.5}, {"type": "duty", "field": "load_torque_ncm", "is": 80}],
     K.reduction(20, 60, 1.5, 80))

item("p04", "near",
     "gripper w/ two fingers, each 90mm long and 14mm wide, run by one StepperOnline NEMA17. It must pick up something "
     "35 mm wide that weighs 80 grams",
     motors(1, SOM) + [{"type": "box", "sel": CBOX, "l": 90, "w": 14, "n": 2}, {"type": "duty", "field": "object_width", "is": 35},
                       {"type": "duty", "field": "payload_kg", "is": 0.08}],
     K.gripper(90, 14, 35, 0.08))

item("p05", "near",
     "Motor stand pls. NEMA 17 with a 60 mm body and a 30 mm long shaft, on an L bracket, on a base plate 100 x 80 x 5 mm. "
     "50 mm wheel.",
     motors(1, body_length=60, shaft_length=30) + [{"type": "box", "sel": FLAT, "l": 100, "w": 80, "t": 5},
                                                   {"type": "round", "sel": {"tpl": "wheel"}, "d": 50}, {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.stand(body_length=60, shaft_length=30, plate_l=100, plate_w=80, plate_t=5, wheel_d=50))

item("p06", "near",
     "Two wheel robot, the deck is 8 inches long by 5 inches wide, wheels are 4 inch, and two StepperOnline NEMA 17 motors.",
     motors(2, SOM) + [{"type": "box", "sel": FLAT, "l": 203.2, "w": 127}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 101.6, "n": 2},
                       {"type": "count", "sel": {"tpl": "wheel"}, "n": 2}],
     K.base(203.2, 127, 101.6))

item("p07", "near",
     "I want a 2:1 reduction. The pinion has 24 teeth, module 1.25, on a StepperOnline NEMA 17, and the output shaft runs in "
     "two 625 bearings. 100 N·cm at the output please.",
     motors(1, SOM) + [{"type": "gears", "teeth": [24, 48], "module": 1.25}, {"type": "count", "sel": {"hw": "bearing_625"}, "n": 2},
                       {"type": "duty", "field": "load_torque_ncm", "is": 100}],
     K.reduction(24, 48, 1.25, 100))

item("p08", "near",
     "motor stand: nema17 (the 48mm body kind), L bracket, 9cm x 9cm plate 4mm thick, 6cm wheel 2cm wide",
     motors(1, body_length=48) + [{"type": "box", "sel": FLAT, "l": 90, "w": 90, "t": 4}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 60, "len": 20},
                                  {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.stand(body_length=48, plate_l=90, plate_w=90, plate_t=4, wheel_d=60, wheel_w=20))

# ------------------------------------------------------------------------------------------------ put together differently
item("p09", "compose",
     "Need a little shelf for my electronics: two plates 14 x 6 cm and 4 mm thick, 28 mm apart, held together by six standoffs "
     "with a screw at each end of every standoff.",
     [{"type": "count", "sel": FLAT, "n": 2}, {"type": "box", "sel": FLAT, "l": 140, "w": 60, "t": 4, "n": 2}, {"type": "gap", "sel": FLAT, "mm": 28},
      {"type": "count", "sel": CYL, "n": 6}, {"type": "screws", "n": 12, "into": CYL}],
     K.stack(2, 140, 60, 4, [28], six=True))

item("p10", "compose",
     "bench for my printer: a 150 x 100 mm top plate, 6mm thick, on four round legs, each 14 mm across and 80 mm tall, screwed "
     "up into the plate",
     [{"type": "box", "sel": FLAT, "l": 150, "w": 100, "t": 6}, {"type": "round", "sel": CYL, "d": 14, "len": 80, "n": 4, "exact": True},
      {"type": "screws", "n": 4, "into": CYL}],
     K.table(150, 100, 6, 14, 80))

item("p11", "compose",
     "winch: a NEMA 17 with a 40 mm shaft is bolted to a 90 x 90 mm plate that is 5 mm thick, the shaft comes up through the "
     "plate and carries a drum, 25 mm across and 30 mm long.",
     motors(1, shaft_length=40) + [{"type": "box", "sel": FLAT, "l": 90, "w": 90, "t": 5}, {"type": "round", "sel": CYL, "d": 25, "len": 30},
                                   {"type": "through", "axis": {"hw": MOT}, "plate": FLAT}, {"type": "coaxial", "sel": [{"hw": MOT}, CYL]}],
     K.topside(90, 90, 5, "nema17", shaft_len=40, out="drum", d=25, h=30))

item("p12", "compose",
     "I want to swing a flat arm. NEMA 17 on an L-bracket on a 100 x 70 base plate, and instead of a wheel the arm sits on the "
     "shaft: 120 long, 14 wide, 6 thick.",
     motors(1) + [{"type": "box", "sel": FLAT, "l": 100, "w": 70}, {"type": "box", "sel": CBOX, "l": 120, "w": 14, "t": 6},
                  {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}, {"type": "count", "sel": {"tpl": "wheel"}, "n": 0}],
     K.stand_with("arm", arm=(120, 14, 6), plate_l=100, plate_w=70))

item("p13", "compose",
     "NEMA 17 on an L-bracket on a base plate, but on the shaft I want a spur gear instead of a wheel: 24 teeth, module 2.",
     motors(1) + [{"type": "gear", "teeth": 24, "module": 2}, {"type": "count", "sel": {"tpl": "wheel"}, "n": 0},
                  {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.stand_with("gear", m=2, z=24))

item("p14", "compose",
     "A 10 mm shaft, 110 mm long, turns in two 6000 bearings. Each bearing sits in its own 100 x 60 mm plate and the plates are "
     "35 mm apart, held on standoffs.",
     [{"type": "count", "sel": {"hw": "bearing_6000"}, "n": 2}, {"type": "round", "sel": CYL, "d": 10, "len": 110},
      {"type": "count", "sel": FLAT, "n": 2}, {"type": "box", "sel": FLAT, "l": 100, "w": 60, "n": 2}, {"type": "gap", "sel": FLAT, "mm": 35}],
     K.two_plate_bearing_shaft("bearing_6000", 100, 60, 35, shaft_len=110))

item("p15", "compose",
     "two NEMA 17 motors on one 20 cm x 6 cm plate with their shafts 15 cm apart, and a 30 mm disc, 5 mm thick, on top of each shaft",
     motors(2) + [{"type": "apart", "sel": {"hw": MOT}, "mm": 150, "by": "axes"}, {"type": "round", "sel": CYL, "d": 30, "len": 5, "n": 2, "exact": True},
                  {"type": "box", "sel": FLAT, "l": 200, "w": 60}],
     K.two_motors_plate(200, 60, 6, 150, "nema17", "disc", d=30, h=5))

item("p16", "compose",
     "Three 100 x 70 mm plates, 4 mm thick, stacked on standoffs: 20 mm between the bottom and the middle plate and 45 mm "
     "between the middle and the top one.",
     [{"type": "count", "sel": FLAT, "n": 3}, {"type": "box", "sel": FLAT, "l": 100, "w": 70, "t": 4, "n": 3}, {"type": "gaps", "sel": FLAT, "mm": [20, 45]}],
     K.stack(3, 100, 70, 4, [20, 45]))

item("p17", "compose",
     "plate 12 x 7 cm and 5 mm thick, with a 6 mm hole near each corner, 1 cm in from the edges, and a NEMA 17 bolted to it in "
     "the middle",
     motors(1) + [{"type": "box", "sel": FLAT, "l": 120, "w": 70, "t": 5}, {"type": "holes", "sel": FLAT, "d": 6, "n": 4, "inset": 10},
                  {"type": "at", "sel": {"hw": MOT}, "on": FLAT, "along": 0, "across": 0}],
     K.plate_with_holes(120, 70, 5, 6, 10))

item("p18", "compose",
     "L-bracket on a small 80 x 50 mm plate, held down with two screws. A 625 bearing sits in the upright of the bracket and a "
     "5 mm rod, 60 mm long, runs in the bearing.",
     [{"type": "box", "sel": FLAT, "l": 80, "w": 50}, {"type": "screws", "n": 2, "into": FLAT}, {"type": "count", "sel": {"hw": "bearing_625"}, "n": 1},
      {"type": "round", "sel": CYL, "d": 5, "len": 60}, {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.cantilever("bearing_625", 80, 50, 5, 60))

item("p19", "compose",
     "two NEMA 17 motors, one at each end of a 20 x 8 cm plate, each on its own L-bracket facing outward, with a 50 mm wheel, "
     "15 mm wide, on each shaft",
     motors(2) + [{"type": "box", "sel": FLAT, "l": 200, "w": 80}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 50, "len": 15, "n": 2},
                  {"type": "count", "sel": {"tpl": "wheel"}, "n": 2}, {"type": "count", "sel": {"tpl": "bracket"}, "n": 2}],
     K.two_stands(200, 80, 6, 50, 15))

item("p20", "compose",
     "Two 100 x 60 mm plates, 40 mm apart on standoffs, with a 608 bearing in each. An 8 mm shaft goes through both bearings and "
     "carries a 50 mm wheel, 12 mm wide, between the plates.",
     [{"type": "count", "sel": {"hw": "bearing_608"}, "n": 2}, {"type": "box", "sel": FLAT, "l": 100, "w": 60, "n": 2}, {"type": "count", "sel": FLAT, "n": 2},
      {"type": "gap", "sel": FLAT, "mm": 40}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 50, "len": 12}, {"type": "round", "sel": CYL, "d": 8}],
     K.two_plate_bearing_shaft("bearing_608", 100, 60, 40, wheel=(50, 12)))

item("p21", "compose",
     "NEMA 17 under an 80 x 80 mm plate, the shaft up through it, and a 100 mm long arm, 12 mm wide, on the shaft above the plate",
     motors(1) + [{"type": "box", "sel": FLAT, "l": 80, "w": 80}, {"type": "box", "sel": CBOX, "l": 100, "w": 12},
                  {"type": "through", "axis": {"hw": MOT}, "plate": FLAT}],
     K.topside(80, 80, 6, "nema17", out="arm", arm=(100, 12, 6)))

item("p22", "compose",
     "four 80 x 80 mm plates, 3 mm thick, in a stack on standoffs with 15 mm between each plate and the next",
     [{"type": "count", "sel": FLAT, "n": 4}, {"type": "box", "sel": FLAT, "l": 80, "w": 80, "t": 3, "n": 4}, {"type": "gaps", "sel": FLAT, "mm": [15, 15, 15]}],
     K.stack(4, 80, 80, 3, [15, 15, 15]))

item("p23", "compose",
     "I need a plate, 100 x 60 x 4 mm, with five 5 mm holes in it.",
     [{"type": "box", "sel": FLAT, "l": 100, "w": 60, "t": 4}, {"type": "holes", "sel": FLAT, "d": 5, "n": 5}],
     None)  # filled below

item("p24", "compose",
     "A NEMA 17 on an L-bracket with a 60 mm wheel on its shaft, the bracket screwed to a 130 x 90 mm plate that is 6 mm thick.",
     motors(1) + [{"type": "round", "sel": {"tpl": "wheel"}, "d": 60}, {"type": "box", "sel": FLAT, "l": 130, "w": 90, "t": 6},
                  {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     K.stand(plate_l=130, plate_w=90, plate_t=6, wheel_d=60))

# ------------------------------------------------------------------------------------------------ two ideas in one machine
item("p25", "combine",
     "two 130 x 130 mm plates, 60 mm apart on standoffs, and a NEMA 17 on the top one with its shaft through the plate and a "
     "70 mm disc, 5 mm thick, on the shaft",
     motors(1) + [{"type": "count", "sel": FLAT, "n": 2}, {"type": "box", "sel": FLAT, "l": 130, "w": 130, "n": 2}, {"type": "gap", "sel": FLAT, "mm": 60},
                  {"type": "round", "sel": CYL, "d": 70, "len": 5}, {"type": "through", "axis": {"hw": MOT}, "plate": FLAT}],
     None)

item("p26", "combine",
     "A geared wheel: a StepperOnline NEMA 17 into a 3:1 spur gear reduction, and a 60 mm wheel, 12 mm wide, on the output "
     "shaft. 90 N·cm at the output.",
     motors(1, SOM) + [{"type": "gears", "ratio": 3}, {"type": "round", "sel": {"tpl": "wheel"}, "d": 60, "len": 12}, {"type": "count", "sel": {"tpl": "wheel"}, "n": 1},
                       {"type": "duty", "field": "load_torque_ncm", "is": 90}],
     K.reduction(20, 60, 1.5, 90, out="wheel", out_kw={"d": 60, "w": 12}))

item("p27", "combine",
     "Robot base, 22 cm by 14 cm, 90 mm wheels, two StepperOnline NEMA 17 motors, and a second deck of the same size 70 mm "
     "above the first one for the battery.",
     motors(2, SOM) + [{"type": "count", "sel": FLAT, "n": 2}, {"type": "box", "sel": FLAT, "l": 220, "w": 140, "n": 2}, {"type": "gap", "sel": FLAT, "mm": 70},
                       {"type": "round", "sel": {"tpl": "wheel"}, "d": 90, "n": 2}, {"type": "count", "sel": {"tpl": "wheel"}, "n": 2}],
     K.base(220, 140, 90, upper=(70, 4)))

item("p28", "combine",
     "A 120 x 120 mm top plate, 6 mm thick, stands on four 14 mm legs that are 70 mm tall. A NEMA 17 is bolted to the plate, its "
     "shaft through it, with an 80 mm disc, 6 mm thick, on the shaft.",
     motors(1) + [{"type": "box", "sel": FLAT, "l": 120, "w": 120, "t": 6}, {"type": "round", "sel": CYL, "d": 14, "len": 70, "n": 4, "exact": True},
                  {"type": "round", "sel": CYL, "d": 80, "len": 6}, {"type": "through", "axis": {"hw": MOT}, "plate": FLAT}],
     None)

item("p29", "combine",
     "motor stand (NEMA 17 on an L-bracket, 70 mm wheel) but I want the 120 x 80 mm base plate up on four legs 40 mm tall",
     motors(1) + [{"type": "round", "sel": {"tpl": "wheel"}, "d": 70}, {"type": "box", "sel": FLAT, "l": 120, "w": 80},
                  {"type": "round", "sel": CYL, "len": 40, "n": 4, "exact": True}, {"type": "count", "sel": {"tpl": "bracket"}, "n": 1}],
     None)

item("p30", "combine",
     "3:1 gear reduction with module 1.5 gears on a StepperOnline NEMA 17, and on the output shaft a flat arm 100 mm long and "
     "14 mm wide. It has to give 60 N·cm.",
     motors(1, SOM) + [{"type": "gears", "ratio": 3, "module": 1.5}, {"type": "box", "sel": CBOX, "l": 100, "w": 14}, {"type": "duty", "field": "load_torque_ncm", "is": 60}],
     K.reduction(20, 60, 1.5, 60, out="arm", out_kw={"arm": (100, 14, 6)}))

item("p31", "combine",
     "Two NEMA 17 motors 70 mm apart (shaft to shaft) on one 16 x 6 cm plate, and each turns its own 80 mm arm.",
     motors(2) + [{"type": "apart", "sel": {"hw": MOT}, "mm": 70, "by": "axes"}, {"type": "box", "sel": CBOX, "l": 80, "n": 2},
                  {"type": "box", "sel": FLAT, "l": 160, "w": 60}],
     K.two_motors_plate(160, 60, 6, 70, "nema17", "arm", arm=(80, 12, 5)))

item("p32", "combine",
     "A plate 15 x 9 cm and 5 mm thick, four 5 mm holes in it, each 1 cm from the nearest edge, standing on four legs 60 mm tall "
     "with a screw into each leg.",
     [{"type": "box", "sel": FLAT, "l": 150, "w": 90, "t": 5}, {"type": "holes", "sel": FLAT, "d": 5, "n": 4, "inset": 10},
      {"type": "round", "sel": CYL, "len": 60, "n": 4, "exact": True}, {"type": "screws", "n": 4, "into": CYL}],
     None)

# ------------------------------------------------------------------------------------------------ cannot be made
decline("p33", "Can you design me a little robot arm with three SG90 servos, the small blue ones? About 20 cm long all stretched out.",
        ["servo"], "Hobby servos are not in the hardware library, and no part of FORGE's can stand in for one.")
decline("p34", "cheap 2wd car: two yellow TT gear motors with 65 mm wheels on a 15 cm plate",
        ["tt", "dc", "gear motor", "gearmotor"], "FORGE has no DC gear motors, only NEMA 17 steppers.")
decline("p35", "Stand for my NEMA 23 stepper (the 57 mm square one) with a 100 mm wheel on its shaft",
        ["nema 23", "nema23", "23"], "A NEMA 23 stepper is not in the hardware library.")
decline("p36", "A door latch that a 12 V solenoid pulls back, 10 mm stroke, on a 6 cm plate",
        ["solenoid"], "Solenoids are not in the hardware library.")
decline("p37", "I need a linear slide: an MGN12 rail with its carriage, pulled by a stepper turning a lead screw",
        ["rail", "carriage", "lead screw", "leadscrew", "linear"], "Linear rails, carriages and lead screws are not in the hardware library.")
decline("p38", "bevel gears to turn the stepper's rotation by 90 degrees, 2:1",
        ["bevel"], "Only spur gears exist; there is no bevel gear.")
decline("p39", "A worm gear reducer for my NEMA 17, 30:1, so the output can't be back-driven",
        ["worm"], "Only spur gears exist; there is no worm and worm wheel.")
decline("p40", "rack and pinion: the stepper pushes a 200 mm long rack along a guide",
        ["rack"], "There is no rack, and no linear guide; only spur gears and plates.")


# ------------------------------------------------------------------------------------------------ the references not yet built
def fill() -> None:
    refs = {e["id"]: r for e, r in ITEMS}
    # p23: one plate with five holes
    s = K.empty("Plate with holes", "plate")
    pl = K.box("plate", 100, 60, 4)
    pl["features"] = [{"op": "hole", "x": -32 + 16 * i, "y": 0, "diameter": 5} for i in range(5)]
    K.add(s, [pl])
    refs["p23"] = s
    # p25: a plate pair with a motor on the top one
    s = K.stack(2, 130, 130, 5, [60])
    K.motor_under(s, "p2", "motor", "nema17")
    K.output_on_shaft(s, "disc", "motor.shaft", "p2.thickness + 4", d=70, h=5)
    refs["p25"] = s
    # p28: a plate on four legs, motor through it, a disc
    s = K.table(120, 120, 6, 14, 70)
    K.motor_under(s, "top", "motor", "nema17")
    K.output_on_shaft(s, "disc", "motor.shaft", "top.thickness + 4", d=80, h=6)
    refs["p28"] = s
    # p29: the motor stand with its base on legs
    s = K.stand(plate_l=120, plate_w=80, wheel_d=70)
    K.legs_under(s, "base", K.corners("base.length", "base.width", 10), 12, 40)
    refs["p29"] = s
    # p32: a plate with four holes on legs
    s = K.plate_with_holes(150, 90, 5, 5, 10)
    s["parts"] = [p for p in s["parts"] if p["id"] != "motor"]
    s["mates"], s["joints"] = [], []
    K.legs_under(s, "plate", K.corners("plate.length", "plate.width", 22), 12, 60)
    refs["p32"] = s
    for i, (e, r) in enumerate(ITEMS):
        ITEMS[i] = (e, refs[e["id"]])


def main() -> None:
    fill()
    exam = {"set": "practice", "note": "PRACTICE exam for FORGE's own model: written by the examiner, who saw neither the model nor the factory. "
            "Others may read it and train against it; the sealed exam is another file.",
            "requests": [e for e, _ in ITEMS]}
    (HERE / "practice.json").write_text(json.dumps(exam, indent=1, ensure_ascii=False) + "\n")
    (HERE / "practice_refs.json").write_text(json.dumps({e["id"]: r for e, r in ITEMS}, indent=1, ensure_ascii=False) + "\n")
    from collections import Counter
    print(Counter(e["category"] for e, _ in ITEMS))


if __name__ == "__main__":
    main()
