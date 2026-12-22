# The training-data factory: what it makes and how good it is

Ordinary code writes a request and a machine together, builds the machine with FORGE's real builder, and keeps the pair only if it
builds, no check fails, and every number in the request is found on the built machine. No AI is used in any of these steps.

- Code: `backend/forge/ownmodel/` (`factory.py`, `words.py`, `verify.py`, `mistakes.py`) and `backend/forge/systems/shorthand.py`
- Sample: seeds 1002000 to 1002319, commit `[revision omitted]`, code version `b309fc167211`, 4 processes
- Times were taken on a Mac that was heavily loaded by other work (load average 45 to 100), so they are far above what an idle machine
  needs. The median is 13.3 s per pair and the slowest took 160 s; the limit is 180 s.

## Accept rate, time and reasons

```
304 accepted, 16 rejected (95.0% accepted)

family            tried  accepted    rate  s/build  slowest  chars  longest
cannot               42        42    100%      0.2      8.0     47       63
from_gears           11         8     73%     62.6     92.0    157      190
from_gripper          9         7     78%     76.2    152.9     49       81
from_robot           15        13     87%     56.4    159.7    284     1640
from_stand            6         6    100%     11.0     13.6    167      273
gear_pair            14        14    100%     45.2    100.2   1227     1494
gear_train            7         7    100%     29.2     43.3    993     1152
lid                   4         4    100%      5.8      7.8    258      259
loose                 9         9    100%     26.1     84.4     19     1096
mixed                28        26     93%     30.4     83.3   1247     2520
motor_bracket        24        24    100%     13.2     36.6    642      909
motor_only           11        11    100%      1.5      2.2    160      262
motor_plate          23        22     96%     13.4     39.7    389      511
plates               18        18    100%     15.2     30.1    409      767
screwed              16        15     94%      5.1     13.7    242      294
shaft_bearings       22        22    100%     15.6     34.0   1045     1242
spindle               6         6    100%      5.1      6.1    606      720
stack                35        30     86%     32.2    105.2   1265     2519
two_joints           10        10    100%     16.7     29.2    622      662
upright              10        10    100%     25.5     53.1    841     1080

reasons for rejection (a pair can have several):
     4  too long: the page takes # characters
     3  asked: 
     2  check grip: At # mm the drive gear is turned #° and the fingers touch 
     1  check drive: The load needs # N·cm at the output. The motor holds # N·
     1  unreadable: Line #: angle_#: Base holes collide with the bend — use fe
     1  check interference: # pairs of parts overlap: post_# and block by # mm
     1  check interference: # pairs of parts overlap: motor_l/Motor and top_de
     1  check interference: # pairs of parts overlap: post_# and motor/Motor b
     1  check teeth: At # × the motor's holding torque the tooth-root bending 
     1  check interference: # pair of parts overlap: motor/Shaft and pinion by

requests that occur twice: 0; the same but for their numbers: 0; machines that occur twice: 7
FORGE's own reader on the accepted: {'matches': 873, 'not compared': 352}

75 pairs also have a wrong first answer, 22 of them with advice. The mistakes:
    14  a material that isn't there
    11  a part that nothing places
     9  a word that isn't a size
     8  no hole for the shaft
     7  an interface that isn't there
     7  a plate that is too narrow
     7  a part that isn't declared
     6  a screw into air
     6  an item that isn't in the library
     4  a plate that is too small
     4  on the wrong side
     3  a name for the item instead of the part
     3  a bearing that isn't pressed in
     2  a shaft of another size
     2  the plate above left on the one below
     2  spacers beyond the plate
     2  turns inside the plate
     2  a shaft that is too short
     1  gears too far apart
     1  a bracket too small for its motor
     1  a bearing seat as deep as the plate
```

"FORGE's own reader" is `asked.py`: the numbers it can read and compare itself. Those it lists as "not compared" were measured directly
by `verify.py`. A number that neither can confirm rejects the pair.

`s/build` covers everything done for one pair: the build, the checks, the measuring, and often a second build for the
wrong answer.

## Lengths

Shorthand of the accepted machines, in characters (declines left out): half are under 625, nine in ten under 1310, the longest has 2520.

| design | full JSON | shorthand | shortest form |
|---|---|---|---|
| robot_base | 7548 | 2419 | 15 |
| gear_reduction | 8990 | 2422 | 19 |
| gripper | 10731 | 3297 | 12 |
| motor_stand | 2220 | 597 | 16 |
| dev_arm_90 | 2911 | 324 | 324 |
| dev_base_200 | 11527 | 2154 | 402 |
| dev_gears_4 | 11657 | 2134 | 2134 |
| dev_gripper_100 | 14256 | 2848 | 594 |
| dev_shaft_bearings | 4964 | 1045 | 1045 |
| dev_stand_80 | 4651 | 615 | 143 |
| dev_two_plates | 5418 | 431 | 431 |

The shortest form starts from an example (`from robot_base`) where that is possible.

`own.py` stopped an answer at 700 tokens when this was written; since then it is 1,000. No tokenizer was run here, so this is in characters: of 8,000 generated requests (seeds from 1,000,000),
3.5 % of the machines are longer than 1,750 characters and 1.4 % longer than 2,100. The limit should be checked with the model's own tokenizer.

## Copies

In the same 8,000 (generated, not built): 2 requests occur twice, and 7 are the same as another but for their numbers. 751 machines occur more than once, because
requests that leave everything open get the same sensible default. `verify rows` leaves out repeated requests.

## Wrong first answers

A quarter of the accepted pairs here (75 of 304) also have a plausible wrong answer: mistakes of 25 kinds are put into the right one. FORGE's own code
then says what is wrong, exactly as it would to the model, and the row is kept only if it does find a problem. In training only the last
message should count; the wrong answer is there to be read, not to be learned.

## What it can't cover

- It makes what its blocks make: plates, spacers, end walls, legs, brackets, blocks, lids, motors, shafts in bearings, discs, wheels, arms, gear pairs, two-jointed arms,
  and changes to the four examples. A machine outside these is not in the data, even if FORGE could build it: gear trains of three or more
  gears, frames made of bars, machines with joints that the examples don't have, sheet-metal parts beyond plain brackets.
- Changes to the gripper, the gearbox and the robot are changes of sizes, motors, duty, and for the robot an upper deck. Their structure is otherwise the example's.
- The wording is written by code. It has many forms, typing mistakes and units, but a person will always write something it doesn't. Every request is
  in English, and nearly every one is about sizes and parts, not about what the machine is for.
- No conversation: no follow-up changes, no questions back, no requests that contradict themselves. Where two numbers could clash, the factory doesn't write them.
- FORGE's checks turn gears and wheels to see what they hit, but not arms: a block standing in an arm's way passes. The factory leaves room for an arm's whole circle,
  and a separate scan turned every arm in this sample (43) and in earlier samples (74, some from data version 1) all the way round in steps of 15 degrees: none hit anything.
  The scan isn't part of `verify.py`, so it isn't run on each new pair. FORGE itself would still accept a model's answer in which an arm hits something.
- A part can be possible in general and not for FORGE, for instance a NEMA 23 motor. The declines reflect the hardware FORGE has today; if hardware is added, they must be made again.
- "Plausible" values are the author's choice: where a request leaves a size open, the answer is one sensible value, not the only one.
- Warnings are allowed: only failed checks reject a pair. 153 of the 304 accepted pairs carry at least one. The commonest, on 125, says how a part is held along its shaft (or that only friction does it).
- Data version 1 (commit `[revision omitted]`, seeds below 1,000,000) has requests with a sentence that isn't true of their machine: "It should all be 3D printable" beside metal parts,
  "No duty or load to check" beside a machine with a duty. `verify rows` finds and leaves out those pairs.

## Making more

From the `backend` folder, on Linux or macOS, with any number of machines taking different seeds (the command goes on where it stopped):

```
PYTHONPATH=$PWD python -m forge.ownmodel.verify run --seeds 1000000:1020000 --workers 13 --out data2
PYTHONPATH=$PWD python -m forge.ownmodel.verify report data2
PYTHONPATH=$PWD python -m forge.ownmodel.verify rows data data2 --to training      # needs forge/systems/own.py
```

A new version of the code needs a new `--out` folder.

## 15 accepted pairs, drawn at random

**Seed 1002005, spindle**

> For a science fair: Could you design a shaft standing vertically in a bearing pressed into a flat plate, with a 120 mm wheel 30 mm wide on its upper end? Choose whatever you need for the rest.

```
name Plate with spindle and wheel
plate: plate petg length=100 width=80 thickness=bearing.width corner_holes=no
bearing: @bearing_608
shaft: cylinder steel1018 diameter=bearing.bore_diameter height=60
wheel: wheel petg diameter=120 width=30 bore_type=round bore_diameter=shaft.diameter hub_diameter=shaft.diameter+12 tire_groove=no
plate.top > bearing.side_b +1-bearing.width
bearing.bore = shaft.axis -bearing.width/2-4
shaft.axis > wheel.hub_back +shaft.height-wheel.width
pass bearing.outer thru plate c=0 depth=bearing.width-1 opening=bearing.outer_diameter-2.6
setscrew wheel.bore M3 onto shaft access
```

**Seed 1002008, from_gears**

> what i need is a spur gear reduction for a nema 17 motor, delivering 0.3 n·m at the output shaft.

```
from gear_reduction
duty load_torque_ncm=30
```

**Seed 1002018, cannot**

> I want a flexible coupling between a NEMA 17 and an 8 mm shaft standing on four legs 80 mm high.

```
cannot FORGE's parts include no shaft couplings
```

**Seed 1002028, from_stand**

> I'm making a camera rig. I need a small motor stand: a NEMA 17 stepper motor held by an L-bracket on a 10 mm thick base, with a 40 mm bar on the shaft.

```
from motor_stand
drop wheel
base: thickness=10
arm: box petg length=40 width=20 height=10
motor.shaft > arm.bottom +bracket.thickness+4
pass motor.shaft thru arm c=0.1
```

**Seed 1002062, motor_plate**

> Design me a stepper motor mounted under a mounting plate, turning a 50 mm turntable. The mounting plate sits on four 60 mm high legs that are 10 mm in diameter.

```
name Plate with motor and disc on legs
plate: plate petg length=100 width=90 thickness=6 corner_holes=no
leg_*4: cylinder petg diameter=10 height=60
motor: @nema17
disc: cylinder petg diameter=50 height=8
plate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8
plate.bottom > motor.face
motor.shaft > disc.bottom +plate.thickness+4
bolt leg_*.top M3 thru plate into leg_*
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru disc c=0.1
```

**Seed 1002080, motor_bracket**

> Part of a bigger machine: an aluminum plate with a length of 80 mm, a width of 80 mm and a thickness of 7 mm. A NEMA 17 sits on an L bracket bolted to the plate. It turns a platter 50 mm in diameter and 10 mm thick. M3 screws throughout.

```
name Plate with motor bracket and disc
plate: plate al6061 length=80 width=80 thickness=7 corner_holes=no
bracket: bracket petg base_length=50 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4
motor: @nema17
disc: cylinder petg diameter=50 height=10
plate.top > bracket.base_bottom dx=-(plate.length/2-bracket.base_length/2)
bracket.upright_inner > motor.face
motor.shaft > disc.bottom +bracket.thickness+4
pass motor.pilot thru bracket c=0.3
bolt motor.mount_* thru bracket
bolt bracket.base_hole_* M3 thru bracket into plate
pass motor.shaft thru disc c=0.1
```

**Seed 1002086, gear_train**

> I'm trying to make an aluminium mounting plate (120 by 70mm). Two meshing spur gears (20 and 45 teeth), each on an upright rod in a ball bearing, the bearings pressed into the mounting plate.

```
name Plate with gears
plate: plate al6061 length=120 width=70 thickness=bearing_1.width corner_holes=no
bearing_*2: @bearing_608
shaft_*2: cylinder steel1018 diameter=bearing_*.bore_diameter height=bearing_*.width+8+30
gear_1: gear petg module=1.5 teeth=20 face_width=8 bore_diameter=shaft_1.diameter hub_diameter=shaft_1.diameter+12 hub_length=8
gear_2: gear petg module=gear_1.module teeth=45 face_width=gear_1.face_width bore_diameter=shaft_2.diameter hub_diameter=shaft_2.diameter+12 hub_length=8
plate.top > bearing_*.side_b +1-bearing_*.width at=-gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0;gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0
bearing_*.bore = shaft_*.axis -bearing_*.width/2-4
shaft_1.axis = gear_1.bore +bearing_1.width+7
shaft_2.axis = gear_2.bore +bearing_2.width+7 angle=(1-mod(gear_2.teeth,2))*180/gear_2.teeth
pass bearing_*.outer thru plate c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6
setscrew gear_*.bore M3 onto shaft_* along=gear_*.face_width+4
```

**Seed 1002115, gear_train**

> A panel (130mm x 65mm) with two gears of 22 and 44 teeth in mesh, module 1.5, each on an upright axle in a 6200 bearing, ratio 2 : 1, both bearings set into the plate. Nothing fancy

```
name Plate with gears
plate: plate petg length=130 width=65 thickness=bearing_1.width corner_holes=no
bearing_*2: @bearing_6200
shaft_*2: cylinder steel1018 diameter=bearing_*.bore_diameter height=bearing_*.width+8+30
gear_1: gear petg module=1.5 teeth=22 face_width=8 bore_diameter=shaft_1.diameter hub_diameter=shaft_1.diameter+12 hub_length=8
gear_2: gear petg module=gear_1.module teeth=44 face_width=gear_1.face_width bore_diameter=shaft_2.diameter hub_diameter=shaft_2.diameter+12 hub_length=8
plate.top > bearing_*.side_b +1-bearing_*.width at=-gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0;gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0
bearing_*.bore = shaft_*.axis -bearing_*.width/2-4
shaft_1.axis = gear_1.bore +bearing_1.width+7
shaft_2.axis = gear_2.bore +bearing_2.width+7 angle=(1-mod(gear_2.teeth,2))*180/gear_2.teeth
pass bearing_*.outer thru plate c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6
setscrew gear_*.bore M3 onto shaft_* along=gear_*.face_width+4
```

**Seed 1002132, shaft_bearings**

> Let's make a mounting plate. A rod turns in 2 ball bearings, each held in an L-bracket on the mounting plate. Earlier I thought about a chain drive, but not any more.

```
name Plate with shaft in bearings
plate: plate petg length=110 width=80 thickness=6 corner_holes=no
support_*2: bracket petg base_length=30 upright_height=2*30-support_1.thickness width=bearing_1.outer_diameter+12 thickness=bearing_1.width bend_radius=1 base_holes=1 upright_holes=0 hole_diameter=3.4
bearing_*2: @bearing_608
shaft: cylinder steel1018 diameter=bearing_1.bore_diameter height=100
plate.top > support_*.base_bottom at=support_1.base_length/2-support_1.thickness/2-41,0,0;-(support_1.base_length/2-support_1.thickness/2-41),0,180
support_*.upright_inner > bearing_*.side_b +1-bearing_*.width
bearing_1.bore = shaft.axis -(shaft.height-80)/2
bolt support_*.base_hole_* M3 thru support_* into plate
pass bearing_*.outer thru support_* c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6
```

**Seed 1002154, from_gripper**

> hi, i need a two finger gripper that holds an object weighing 150 g.

```
from gripper
duty payload_kg=0.15
```

**Seed 1002185, from_robot**

> need a small robot chassis with two wheels (14 mm wide).

```
from robot_base
wheel_l: width=14
```

**Seed 1002194, cannot**

> model a battery pack for a small robot.

```
cannot FORGE's parts include no electronics
```

**Seed 1002200, stack**

> Make me a bottom plate (10 cm long 10 cm wide) with an alu upper plate 10 cm long and 10 cm wide above the bottom plate on posts and M3 screws. Two gears of 20 and 30 teeth in mesh module 1.5 each on an upright shaft in a 626 ball bearing the bearings pressed into the upper plate.

```
name Two plates with gears
lower: plate petg length=100 width=100 thickness=6 corner_holes=no
upper: plate al6061 length=100 width=100 thickness=bearing_1.width corner_holes=no
post_*4: cylinder petg diameter=10 height=30
bearing_*2: @bearing_626
shaft_*2: cylinder steel1018 diameter=bearing_*.bore_diameter height=bearing_*.width+8+30
gear_1: gear petg module=1.5 teeth=20 face_width=8 bore_diameter=shaft_1.diameter hub_diameter=shaft_1.diameter+12 hub_length=8
gear_2: gear petg module=gear_1.module teeth=30 face_width=gear_1.face_width bore_diameter=shaft_2.diameter hub_diameter=shaft_2.diameter+12 hub_length=8
lower.top > post_*.bottom corners=upper.length/2-8,upper.width/2-8
lower.top > upper.bottom +post_1.height
upper.top > bearing_*.side_b +1-bearing_*.width at=-gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0;gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0
bearing_*.bore = shaft_*.axis -bearing_*.width/2-4
shaft_1.axis = gear_1.bore +bearing_1.width+7
shaft_2.axis = gear_2.bore +bearing_2.width+7 angle=(1-mod(gear_2.teeth,2))*180/gear_2.teeth
bolt post_*.bottom M3 thru lower into post_*
bolt post_*.top M3 thru upper into post_*
pass bearing_*.outer thru upper c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6
setscrew gear_*.bore M3 onto shaft_* along=gear_*.face_width+4
```

**Seed 1002253, stack**

> I'm looking for a base plate and an upper plate above the base plate on pillars. Two meshing spur gears (20 and 36 teeth), each on an upright shaft in a ball bearing, the bearings pressed into the upper plate.

```
name Two plates with gears
lower: plate petg length=120 width=100 thickness=6 corner_holes=no
upper: plate petg length=lower.length width=lower.width thickness=bearing_1.width corner_holes=no
post_*4: cylinder petg diameter=10 height=30
bearing_*2: @bearing_608
shaft_*2: cylinder steel1018 diameter=bearing_*.bore_diameter height=bearing_*.width+8+30
gear_1: gear petg module=1.5 teeth=20 face_width=8 bore_diameter=shaft_1.diameter hub_diameter=shaft_1.diameter+12 hub_length=8
gear_2: gear petg module=gear_1.module teeth=36 face_width=gear_1.face_width bore_diameter=shaft_2.diameter hub_diameter=shaft_2.diameter+12 hub_length=8
lower.top > post_*.bottom corners=upper.length/2-8,upper.width/2-8
lower.top > upper.bottom +post_1.height
upper.top > bearing_*.side_b +1-bearing_*.width at=-gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0;gear_1.module*(gear_1.teeth+gear_2.teeth)/4,0
bearing_*.bore = shaft_*.axis -bearing_*.width/2-4
shaft_1.axis = gear_1.bore +bearing_1.width+7
shaft_2.axis = gear_2.bore +bearing_2.width+7 angle=(1-mod(gear_2.teeth,2))*180/gear_2.teeth
bolt post_*.bottom M3 thru lower into post_*
bolt post_*.top M3 thru upper into post_*
pass bearing_*.outer thru upper c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6
setscrew gear_*.bore M3 onto shaft_* along=gear_*.face_width+4
```

**Seed 1002281, stack**

> A base plate and an upper plate above the base plate on four round spacers. A NEMA 17 sits under the base plate, its shaft coming up through the base plate. I'll add the electronics myself

```
name Two plates with motor
lower: plate petg length=100 width=80 thickness=6 corner_holes=no
upper: plate petg length=lower.length width=lower.width thickness=6 corner_holes=no
post_*4: cylinder petg diameter=10 height=30
motor: @nema17
lower.top > post_*.bottom corners=upper.length/2-8,upper.width/2-8
lower.top > upper.bottom +post_1.height
lower.bottom > motor.face
bolt post_*.bottom M3 thru lower into post_*
bolt post_*.top M3 thru upper into post_*
pass motor.pilot thru lower c=0.3
bolt motor.mount_* thru lower
```

## Two wrong first answers, drawn at random

**Seed 1002146** (a part that nothing places)

> Make a base plate with a 110 mm wide upright plate standing at one end, held by 2 brackets. A stepper is bolted to the upright plate, its shaft going through it.

Wrong answer:

```
name Upright plate on a base with a motor
base: plate petg length=140 width=120 thickness=6 corner_holes=no
wall: plate petg length=120 width=110 thickness=6 corner_holes=no
angle_*2: bracket petg base_length=40 upright_height=40 width=24 thickness=4 hole_diameter=3.4 upright_holes=0
motor: @nema17
base.top > angle_*.base_bottom at=angle_1.base_length/2+wall.thickness-base.length/2,wall.length/2-angle_1.width/2;angle_1.base_length/2+wall.thickness-base.length/2,-(wall.length/2-angle_1.width/2)
angle_1.upright_outer > wall.bottom dx=-(wall.length/2-angle_1.width/2) dy=(angle_1.upright_height+angle_1.thickness-wall.width)/2
bolt angle_*.base_hole_* M3 thru angle_* into base
bolt angle_*.upright_outer M3 thru angle_* into wall reverse at=0,10;0,-10
pass motor.pilot thru wall c=0.3
bolt motor.mount_* thru wall
```

FORGE's problems:

- Nothing places motor: no mate names it. A joint does not place a part. Add one mate from an interface of a part that is already placed to an interface of motor (shaft, face, pilot, back, mount_1, mount_2, mount_3, mount_4).

**Seed 1002299** (on the wrong side)

> mounting plate 130 x 90
> stepperonline 17hs19-2004s1 motor below, a pinion on shaft, a larger gear on axle turning in 626 bearing in the plate, 2:1, it has to deliver 25 ncm at the output shaft
> four 4.5 corner holes

Wrong answer:

```
name Plate with gear pair
plate: plate petg length=130 width=90 thickness=bearing.width corner_hole_diameter=4.5
motor: @stepperonline_17hs19_2004s1
bearing: @bearing_626
shaft: cylinder steel1018 diameter=bearing.bore_diameter height=bearing.width+38
pinion: gear petg module=1.5 teeth=20 face_width=8 bore_diameter=motor.shaft_diameter bore_type=d_shaft flat_depth=motor.shaft_diameter-motor.shaft_flat_across
gear: gear petg module=pinion.module teeth=40 face_width=pinion.face_width bore_diameter=shaft.diameter hub_diameter=shaft.diameter+12 hub_length=8
plate.top > motor.face dx=-pinion.module*(pinion.teeth+gear.teeth)/4
plate.top > bearing.side_b +1-bearing.width dx=pinion.module*(pinion.teeth+gear.teeth)/4
bearing.bore = shaft.axis -bearing.width/2-4
motor.shaft = pinion.bore +plate.thickness+4
shaft.axis = gear.bore +bearing.width+7 angle=(1-mod(gear.teeth,2))*180/gear.teeth
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass bearing.outer thru plate c=0 depth=bearing.width-1 opening=bearing.outer_diameter-2.6
setscrew gear.bore M3 onto shaft along=gear.face_width+4
duty gear_drive motor=motor pinion=pinion gear=gear output=shaft load_torque_ncm=25
```

FORGE's problems:

- Interference between parts: 1 pair of parts overlap: motor/Motor and gear by 1175.30 mm³. gear hits motor as it turns (by 7.65 mm).
- Gear mesh: The gears do not mesh: only 0.0 mm of the two tooth faces lie beside each other.

FORGE's advice:

- motor and gear overlap by 1175.3 mm³: move one of them, or make one smaller.
