"""Writes practice_edits.json: 30 change requests written by hand, each with a machine, what has to be true afterwards, and one right
answer. Nothing here comes from backend/forge/ownmodel/edits.py; the wording was written without its phrases.

    cd backend && python ../docs/evidence/ownmodel/exam/make_practice_edits.py
"""
import json
from pathlib import Path

CRANK = """plate: plate petg length=120 width=90 thickness=6 corner_holes=no
motor: @nema17
arm: box petg length=100 width=18 height=8
plate.bottom > motor.face
motor.shaft > arm.bottom +plate.thickness+4
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru arm c=0.1"""
TWINS = """plate: plate petg length=200 width=90 thickness=6 corner_holes=no
motor_*2: @nema17
disc_*2: cylinder petg diameter=60 height=8
plate.bottom > motor_*.face at=-50,0;50,0
motor_*.shaft > disc_*.bottom +plate.thickness+4
pass motor_*.pilot thru plate c=0.3
bolt motor_*.mount_* thru plate
pass motor_*.shaft thru disc_* c=0.1"""
TOWER = """lower: plate petg length=160 width=120 thickness=6 corner_holes=no
upper: plate petg length=160 width=120 thickness=6 corner_holes=no
post_*4: cylinder petg diameter=10 height=70
block: box petg length=50 width=30 height=25
lower.top > post_*.bottom corners=lower.length/2-8,lower.width/2-8
lower.top > upper.bottom +post_1.height
lower.top > block.bottom
bolt post_*.bottom M3 thru lower into post_*
bolt post_*.top M3 thru upper into post_*
bolt block.bottom M3 thru lower into block at=block.length/2-8,0;8-block.length/2,0"""
TABLE = """plate: plate petg length=180 width=120 thickness=6 corner_holes=no
leg_*4: cylinder petg diameter=12 height=60
angle_*2: bracket petg base_length=40 upright_height=45 width=30 thickness=4 upright_holes=1 hole_diameter=3.4
plate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8
plate.top > angle_*.base_bottom at=-40,0;40,0
bolt leg_*.top M3 thru plate into leg_*
bolt angle_*.base_hole_* M3 thru angle_* into plate"""
BARE = """plate: plate petg length=110 width=80 thickness=5 corner_holes=no
motor: @nema17
plate.bottom > motor.face
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate"""
TRAY = """tray: plate petg length=150 width=60 thickness=5 corner_holes=no
pillar_*4: cylinder petg diameter=12 height=40
stop: box petg length=40 width=25 height=20
tray.bottom > pillar_*.top corners=tray.length/2-8,tray.width/2-8
tray.top > stop.bottom dx=40
bolt pillar_*.top M3 thru tray into pillar_*
bolt stop.bottom M3 thru tray into stop at=stop.length/2-8,0;8-stop.length/2,0"""
CART = """deck: plate petg length=140 width=100 thickness=6 corner_holes=no
motor: @nema17
wheel: wheel petg diameter=64 width=15 bore_type=round bore_diameter=motor.shaft_diameter tire_groove=no
deck.bottom > motor.face
motor.shaft > wheel.hub_back +deck.thickness+4
pass motor.pilot thru deck c=0.3
bolt motor.mount_* thru deck"""
STAND, ROBOT, GEARS, GRIPPER = ("from " + n for n in ("motor_stand", "robot_base", "gear_reduction", "gripper"))
LEG = "leg_1 leg_2 leg_3 leg_4".split()
POST = "post_1 post_2 post_3 post_4".split()


def size(parts, dim, how, value, param=None):
    return {"op": "size", "parts": parts if isinstance(parts, list) else [parts], "dim": dim, "param": param or dim, "how": how, "value": value}


def some(parts, dim, low, high, param=None):
    """Nobody said how much: any factor between these is a sensible reading."""
    return {"op": "factor", "parts": parts if isinstance(parts, list) else [parts], "dim": dim, "param": param or dim, "low": low, "high": high}


def new(is_, n=1, sizes=None, **kw):
    """A part that has to come, whatever its id; "$arm" stands for it in the facts."""
    return {"op": "come", "is": is_, "n": n, "sizes": sizes or {}} | kw


def on(load):
    return {"fact": "on_shaft", "part": f"${load}", "shaft": "motor", "where": "centre"}


R = []


def ask(kind, machine, request, answer, ops=(), facts=(), may=()):
    R.append({"id": f"c{len(R) + 1:02}", "category": kind, "machine": machine, "request": request, "expect": list(ops), "facts": list(facts), "may": list(may), "reference": answer})


# ---- one size
ask("size", CRANK, "the arm's a little stubby, can we go to 130 mm on it", "arm: length=130", [size("arm", "length", "to", 130)])
ask("size", TWINS, "both turntables up to 75 mm across pls", "disc_*: diameter=75", [size(["disc_1", "disc_2"], "diameter", "to", 75)])
ask("size", TOWER, "Drop the upper deck down so there's only 55 mm between the two.", "post_*: height=55",
    [{"op": "gap", "lower": "lower", "upper": "upper", "how": "to", "value": 55}, size(POST, "height", "to", 55)])
ask("size", TABLE, "I measured wrong, the feet have to be 8 cm, not 6", "leg_*: height=80", [size(LEG, "height", "to", 80)])
ask("size", STAND, "our motor turned out to be the short one, its body is only 28 mm", "motor: body_length=28", [size("motor", "body_length", "to", 28)])
ask("size", ROBOT, "Try it with 110 mm wheels.", "wheel_l: diameter=110", [size(["wheel_l", "wheel_r"], "diameter", "to", 110)])
ask("size", ROBOT, "what if the payload were 1.8 kilos", "duty payload_kg=1.8", [{"op": "duty", "key": "payload_kg", "how": "to", "value": 1.8}])
# ---- more or less than it is
ask("relative", CRANK, "base wants another 35 mm of length, rest is good", "plate: length=120+35", [size("plate", "length", "by", 35)])
ask("relative", STAND, "wheel rubs on the table. shave 8 mm off its diameter", "wheel: diameter=60-8", [size("wheel", "diameter", "by", -8)])
ask("relative", GRIPPER, "Fingers 1 cm longer", "finger_a: length=80+10", [size(["finger_a", "finger_b"], "length", "by", 10)])
ask("relative", TABLE, "Legs look spindly. Go one and a half times the diameter.", "leg_*: diameter=12*1.5", [size(LEG, "diameter", "times", 1.5)])
ask("relative", TRAY, "the stop sits 15 mm too far right", "tray.top > stop.bottom dx=40-15", [{"op": "move", "part": "stop", "plate": "tray", "value": -15}])
# ---- no number
ask("vague", CART, "bigger wheel!", "wheel: diameter=64*1.25", [some("wheel", "diameter", 1.05, 1.8)])
ask("vague", CRANK, "that plate flexes when I push on it", "plate: thickness=6*1.5", [some("plate", "thickness", 1.15, 2.5)])
ask("vague", TRAY, "The tray is a bit on the narrow side.", "tray: width=60*1.1", [some("tray", "width", 1.05, 1.6)])
# ---- several things
ask("several", CRANK, "Two things: 8 mm plate, and the arm in aluminium.", "plate: thickness=8\narm: al6061",
    [size("plate", "thickness", "to", 8), {"op": "material", "parts": ["arm"], "value": "al6061"}])
ask("several", TOWER, "brass for the spacers, and give the top plate 20 mm more both ways (length and width)", "post_*: brass\nupper: length=160+20 width=120+20",
    [{"op": "material", "parts": POST, "value": "brass"}, size("upper", "length", "by", 20), size("upper", "width", "by", 20)])
ask("several", TWINS, "Motors further from each other please, 120 mm between the shafts, and stretch the plate to 240 mm so they fit.", "plate: length=240\nplate.bottom > motor_*.face at=-60,0;60,0",
    [{"op": "pitch", "parts": ["motor_1", "motor_2"], "value": 120}, size("plate", "length", "to", 240)])
ask("several", TABLE, "M4 bolts on the legs rather than M3. And lose the two little brackets.", "drop angle_*\nbolt leg_*.top M4 thru plate into leg_*",
    [{"op": "screw", "parts": LEG, "value": "M4"}, {"op": "gone", "parts": ["angle_1", "angle_2"]}])
# ---- parts that come and go
ask("parts", CRANK, "actually no arm, a 70 mm wheel goes there", "drop arm\nwheel: wheel petg diameter=70 width=15 bore_type=round bore_diameter=motor.shaft_diameter tire_groove=no\nmotor.shaft > wheel.hub_back +plate.thickness+4",
    [{"op": "gone", "parts": ["arm"]}, new("wheel", sizes={"diameter": 70})], [on("wheel")])
ask("parts", TOWER, "the block was a bad idea, bin it", "drop block", [{"op": "gone", "parts": ["block"]}])
ask("parts", BARE, "hang a 120 x 25 x 6 mm bar on that shaft", "arm: box petg length=120 width=25 height=6\nmotor.shaft > arm.bottom +plate.thickness+4\npass motor.shaft thru arm c=0.1",
    [new("arm", sizes={"length": 120, "width": 25, "thickness": 6})], [on("arm")])
ask("parts", CRANK, "This should stand on 4 feet, 65 mm each.", "leg_*4: cylinder petg diameter=12 height=65\nplate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8\nbolt leg_*.top M3 thru plate into leg_*",
    [new("leg", 4, {"height": 65})], [{"fact": "hangs_from", "part": "$leg", "under": "plate"}, {"fact": "screwed", "part": "$leg", "to": "plate"}])
ask("parts", STAND, "Give the base clearance for M4 at all four corners, so I can screw it to the bench", "base: corner_holes=yes corner_hole_diameter=4.5", [{"op": "holes", "parts": ["base"], "value": 4.5}], may=["base.corner_hole_inset"])
ask("parts", BARE, "the motor belongs on the upper side, shaft pointing at the floor", "plate.top > motor.face", [{"op": "flip", "parts": ["motor"]}],
    [{"fact": "motor_on_plate", "motor": "motor", "plate": "plate", "side": "above"}])
# ---- what can't be done
ask("decline", CRANK, "hook up one of those little hobby servos where the motor is", "cannot FORGE's parts include no servo motors")
ask("decline", TOWER, "could the gear be a bit smaller", "cannot there is no gear on this machine")
ask("decline", TWINS, "oops, go one step back", "cannot the machine before this one isn't known here; the Undo button brings it back")
ask("decline", TABLE, "I want shock-absorbing coils under each foot", "cannot FORGE's parts include no springs")
ask("decline", GEARS, "will this survive my 2 kg camera?", "cannot that isn't a change to the machine's parts, sizes or materials")

if __name__ == "__main__":
    assert len(R) == 30, len(R)
    out = {"set": "practice edits", "note": "PRACTICE exam for changing the machine on screen: 30 requests written by hand, apart from the generator's wording. It may be read, but not trained on. "
           "Graded by backend/forge/bench/ownmodel_edits_exam.py.", "requests": R}
    Path(__file__).with_name("practice_edits.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
