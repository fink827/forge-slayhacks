# Teaching the small model to change the machine on screen

The first skill of FORGE's own model is to start a machine from a sentence. This is the second: the machine is there, the person says
"make the arm 2 cm longer" or "take the legs off", and the model writes what changes. This page says which form the answer has and why,
how the training pairs are made and checked, and what was measured. No model has been trained on these pairs yet.

The generator, the verifier and FORGE's checks are ordinary code. Only the model that will be trained on the pairs is AI.

## The answer: only the lines that change

The model is shown the machine as shorthand and the request. It answers with changed lines, in the words the shorthand already has for
changing an example:

| Line | What it does |
|---|---|
| `arm: length=90+20` | this size; FORGE works out the sum |
| `leg_*: height=80` | all of a group |
| `arm: al6061` | the material |
| `motor: @stepperonline_17hs19_2004s1` | another bought part |
| `drop arm` | the part goes, with its mates and screws; `drop leg_*` for a group |
| `plate.top > motor.face dx=20` | puts the motor there, in place of the line that placed it |
| `bolt leg_*.top M4 thru plate into leg_*` | in place of the screws at the same spot |
| a new part with its mate and joint lines | a part comes |
| `duty payload_kg=2` | a number of the duty |
| `cannot <sentence>` | nothing changes, and why |

Why not the whole machine again:

- **Length.** Counted with the model's own vocabulary, a machine alone takes 215 tokens at the median, 769 at the 90th percentile and 1,049 for
  the gripper. It would have to be read and then written again, so the longer machines would go far past the limit of about 900 tokens. With changed
  lines, machine, request and answer together take 319 tokens at the median and 864 at the 90th percentile. In the sample of 113 pairs, 3 are over 900; the longest has 932.
- **Speed.** Writing is the slow part on two processor cores. The answers of the sample have 11 tokens at the median and 71 at most.
- **Nothing else can change.** What the answer doesn't name is kept by code. A small model that had to copy a whole machine could miscopy a line.
- **It knows the form.** The first skill uses the same lines after `from robot_base`.

Two decisions follow from it:

- **The model does no arithmetic.** "20 mm longer" on a 90 mm arm is `90+20`, "a quarter longer" `90*1.25`, "1.5 inches" `1.5*25.4`. It only has to find and copy the numbers.
- **Links stay.** A wheel that follows another, or legs that sit at the plate's corners, follow the change as they do when a person drags a dimension.

`backend/forge/systems/own_edit.py` holds the whole format: `messages(spec, request)` for training and the site alike, `apply(spec, answer)`, which returns
the new machine and never touches the old one, `grammar()` for llama.cpp, and `undo_asked(request)`. A bare "undo that" is the page's
to answer, since the page keeps the machines that came before and the model doesn't see them. If it reaches the model, it says so.

A long machine is shown without its fine settings (bend radius, bore clearance and so on). They aren't lost: the answer is applied to the machine itself.

## What vague words mean

"Longer" has no number, so there is one fixed reading for each such word, and the person sees the result and can go on from there.

| Words | Meaning |
|---|---|
| longer, bigger, thicker | × 1.25 |
| shorter, smaller, thinner | × 0.8 |
| a bit, a little, a touch | × 1.1 or × 0.9 |
| much, a lot, way | × 1.5 or × 0.6 |
| sturdier, too flimsy, bends | thickness × 1.5 |
| a bigger plate | length and width |
| right, left | along the plate's length, right is +x |
| a second motor, no distance given | 50 mm to the right |
| a new part, no sizes given | arm 80 × 20 × 10, disc 60 × 8, wheel 60 × 15, block 40 × 30 × 20, legs 12 across |

The model declines what FORGE has no part for, a change to a part that isn't there, another size for a bought part, and questions.
It does not decline a size that won't work, such as a plate too thin for its bearing: FORGE's checks refuse that, with the exact reason and numbers.

## How a pair is made and checked

`edits.py` takes a machine of the factory, or sometimes one of FORGE's examples, and asks for a change: one size or several, to a number, by a number, times a
number or with no number, parts by name or by what they do ("the bracket that holds the motor"), in mm, cm or inches, materials, bought parts, screws,
parts that come, go or are swapped, moves, the gap between plates, gears, the duty. One seed is a short session of three
changes, each made to the machine the one before left.

`verify_edits.py` builds the machine before and after and accepts the pair only if

1. the answer reads, and the new machine builds with no failed check;
2. every number in the request is accounted for, read a second time by separate code;
3. what was asked is measured on the solids: 20 mm longer is the old length plus 20;
4. nothing else is different, apart from what follows through a link that was already there;
5. what was true before still is: the arm is on its shaft, the legs are under the plate.

A refusal is checked too: a part called absent must be absent.

## Measured

From the large run while it was going on, after 241 seeds: on a Linux laptop with 6 processes, next to another generator and a training run.

```
571 pairs accepted, 107 refused (84.2 % accepted), 15 of the 241 seeds without a machine to start from
2,130 pairs an hour, 10.2 s of one process for each accepted pair

kind of change    tried  accepted   rate
several at once     172       117    68%
size by a number     90        82    91%
size to a number     79        72    91%
declined             70        70   100%
size, no number      57        51    89%
a part is added      40        18    45%
material             28        28   100%
screws               27        27   100%
size times a number  27        23    85%
a part is moved      17        14    82%
a part is removed    16        16   100%
gears                15        13    87%
a part is swapped    10        10   100%
bought part          10        10   100%
corner holes          9         9   100%
duty                  6         6   100%
gap between plates    5         5   100%

longest row 2,895 characters; same request for the same machine twice: 0
```

A separate sample of 50 seeds on a Mac that was busy with other work gave 113 pairs and 19 refusals (85.6 %), at 15.1 s of one process a pair.

**Read through.** The AI session that wrote the code read all 113 pairs of the small sample and 60 drawn at random from the large run. Each answer did what
its request says. Reading also found faults, which were corrected before these numbers: two kinds of good change that were refused, openings that never came up, and clumsy
wording. No person has read them yet.

**Broken on purpose.** 52 accepted answers were damaged and judged again: a number changed (22), a line left out (11), one change too many (19). All 52 were
refused. This ran on the version just before the last corrections. It is a small test of three kinds of damage, not proof that nothing can slip through.

### Reasons for refusal

Most are machines that can't take the change: the new block stands where a bracket is, the plate gets too thin for its bearing, the wheel reaches the
base. That is why adding a part fails so often: the place is taken. Some are refused out of caution, such as a lid that would no longer have the outline of its box. In two, one change
moved what the other had measured. In one of the 678 the measuring code itself failed. Refused pairs are dropped, not repaired.

## Making 10,000 pairs

On Linux or a Mac, from `backend/`, with FORGE's Python environment:

```
PYTHONPATH=. python -m forge.ownmodel.verify_edits run --seeds 5000000:5005000 --workers 6 --out edits
PYTHONPATH=. python -m forge.ownmodel.verify_edits report edits
```

It can be stopped at any time; the same command goes on where it stopped. A seed gives about 2.4 pairs, so about 4,200 seeds make 10,000; the command has some to spare. At the speed measured above, with 6 processes, that takes about 5 hours. Each process takes about 0.8 GB of memory, so choose `--workers` by the memory that is free.

`edits/edits-*.jsonl` has one pair a line. `messages` is the finished training row, in the same form as the first skill's. For the trainer:

- The same request is right for many machines, with different answers. Duplicates have to be judged on the whole user message, not on the request alone.
- Pairs of one seed share a machine. Split off the development set by `seed`, not by line.
- Leave `docs/evidence/ownmodel/exam/practice_edits.json` out of training.

## The practice exam

`exam/practice_edits.json` has 30 requests written by hand, apart from the generator's wording: 25 changes and 5 to decline. Of 750 generated requests, none is the same as one
of them, and none shares a run of six words with one. The grader, `forge.bench.ownmodel_edits_exam`, builds the machine and measures it. It doesn't care how the answer is written or what a new part is called. Vague
requests pass within a range in the right direction.

| Answers | Passed |
|---|---|
| the written reference answers | 30 of 30 |
| always the unchanged machine | 0 of 30 |
| the trained model | not measured yet |

```
FORGE_OWN_MODEL_URL=http://127.0.0.1:8080 PYTHONPATH=. python -m forge.bench.ownmodel_edits_exam run ../docs/evidence/ownmodel/exam/practice_edits.json --out exam_out
```

## Limits

- Right and left are along the plate. Front and back are not taught.
- No free-form features: a slot or a text on a part can't be added this way.
- Feet and spacers are added four at a time, at the corners.
- The requests come from templates. Real people write in more ways than these, and the exam, written by one author, shows only part of that.
- Some changes are rare: motors moved apart, a module for the gears, another size for a bought part that can't have one. The whole set has to be counted before saying how well they are covered.
- A change to a lid or its box alone is usually refused, so the set has few of those.

## Twelve pairs in full

Drawn at random from the small sample: `show edits --n 12`, with its standard seed.

### 5000048/1 (size to, size to)

```
Machine:
plate: plate petg length=145 width=85 thickness=bearing.width corner_holes=no
motor: @stepperonline_17hs19_2004s1
bearing: @bearing_626
shaft: cylinder steel1018 diameter=bearing.bore_diameter height=bearing.width+8+30
pinion: gear petg module=1.5 teeth=20 face_width=8 bore_type=d_shaft bore_diameter=motor.shaft_diameter flat_depth=motor.shaft_diameter-motor.shaft_flat_across
gear: gear petg module=pinion.module teeth=40 face_width=pinion.face_width bore_diameter=shaft.diameter hub_diameter=shaft.diameter+12 hub_length=8
plate.bottom > motor.face dx=-pinion.module*(pinion.teeth+gear.teeth)/4
plate.top > bearing.side_b +1-bearing.width dx=pinion.module*(pinion.teeth+gear.teeth)/4
bearing.bore = shaft.axis -bearing.width/2-4
motor.shaft = pinion.bore +plate.thickness+4
shaft.axis = gear.bore +bearing.width+7 angle=(1-mod(gear.teeth,2))*180/gear.teeth
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass bearing.outer thru plate c=0 depth=bearing.width-1 opening=bearing.outer_diameter-2.6
setscrew gear.bore M3 onto shaft along=gear.face_width+4

Change: Also make the mounting plate 140mm long and the small gear 7mm wide, the rest can stay as it is.
```

Answer:

```
plate: length=140
pinion: face_width=7
```

### 5000022/2 (size by)

```
Machine:
plate: plate petg length=332 width=90 thickness=10 corner_holes=no
motor_*2: @stepperonline_17hs19_2004s1
wheel_*2: wheel petg diameter=70 width=15 bore_diameter=motor_*.shaft_diameter flat_depth=motor_*.shaft_diameter-motor_*.shaft_flat_across tire_groove=no
plate.bottom > motor_*.face at=-40,0;40,0
motor_*.shaft > wheel_*.hub_back +max(plate.thickness+4,motor_*.shaft_length-15)
pass motor_*.pilot thru plate c=0.3
bolt motor_*.mount_* thru plate

Change: now make the mounting plate 5 mm thicker.
```

Answer:

```
plate: thickness=10+5
```

### 5000043/1 (size times)

```
Machine:
base: plate petg length=90 width=70 thickness=6 corner_holes=no
bracket: bracket petg base_length=50 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4
motor: @nema17
wheel: wheel petg diameter=60 width=15 bore_type=round bore_diameter=motor.shaft_diameter tire_groove=no
base.top > bracket.base_bottom
bracket.upright_inner > motor.face
motor.shaft = wheel.bore +motor.shaft_length-wheel.width/2
pass motor.pilot thru bracket c=0.3
bolt motor.mount_* thru bracket
bolt bracket.base_hole_* M3 thru bracket into base

Change: make the motor 20 percent longer.
```

Answer:

```
motor: body_length=40*1.2
```

### 5000024/2 (size to)

```
Machine:
back: box petg length=gear_a.module*(gear_a.teeth+gear_b.teeth+2)+30 width=90 height=bearing_back.width
front: box petg length=back.length width=back.width height=bearing_front.width
motor: @stepperonline_17hs19_2004s1
gear_a: gear petg module=1.5 teeth=31 face_width=10 bore_type=d_shaft bore_diameter=motor.shaft_diameter hub_diameter=8
gear_b: gear petg module=gear_a.module teeth=gear_a.teeth face_width=gear_a.face_width bore_diameter=bearing_back.bore_diameter hub_diameter=shaft.diameter+3
bearing_back: @bearing_625
bearing_front: @bearing_625
shaft: cylinder al6061 diameter=bearing_back.bore_diameter height=(back.height+spacer_1.height+front.height)*2
finger_a: box petg length=80 width=12 height=6
finger_b: box petg length=finger_a.length width=finger_a.width height=finger_a.height
spacer_*4: cylinder petg diameter=9 height=4+gear_a.face_width+finger_a.height+3+1
back.bottom > motor.face dx=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4)
motor.shaft = gear_a.bore +back.height+4
back.top > bearing_back.side_b +1-back.height dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
back.top > front.bottom +spacer_1.height
front.top > bearing_front.side_b -1-bearing_front.width dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
bearing_back.bore = shaft.axis -bearing_back.width/2-1
shaft.axis = gear_b.bore +back.height+4 angle=(1-mod(gear_b.teeth,2))*180/gear_b.teeth
finger_a.bottom > gear_a.front dx=8-finger_a.length/2 dy=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_a.width/2) angle=90
finger_b.top > gear_b.front dx=8-finger_b.length/2 dy=gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_b.width/2 angle=90-(1-mod(gear_b.teeth,2))*180/gear_b.teeth
back.top > spacer_*.bottom corners=back.length/2-7,back.width/2-7
pass motor.pilot thru back c=0.3
bolt motor.mount_* thru back
pass bearing_back.outer thru back c=0 depth=back.height-1 opening=bearing_back.outer_diameter-2.6
pass bearing_front.outer thru front c=0 depth=front.height-1 opening=bearing_front.outer_diameter-2.6 reverse
bolt finger_a.bottom M3 thru finger_a into gear_a at=5-finger_a.length/2,0;16-finger_a.length/2,0 reverse
bolt finger_b.top M3 thru finger_b into gear_b at=5-finger_b.length/2,0;16-finger_b.length/2,0 reverse
bolt spacer_*.bottom M4 thru back into spacer_*
bolt spacer_*.top M4 thru front into spacer_*
duty gripper motor=motor drive_gear=gear_a driven_gear=gear_b finger_a=finger_a finger_b=finger_b open_deg=25 object_width=40 payload_kg=0.05

Change: Let's make the shaft 40 mm long instead
```

Answer:

```
shaft: height=40
```

### 5000003/0 (size by, size to)

```
Machine:
plate: plate petg length=100 width=70 thickness=6 corner_holes=no
bracket: bracket petg base_length=60 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4
motor: @stepperonline_17hs19_2004s1
disc: cylinder petg diameter=100 height=8
plate.top > bracket.base_bottom dx=-(plate.length/2-bracket.base_length/2)
bracket.upright_inner > motor.face
motor.shaft > disc.bottom +bracket.thickness+4
pass motor.pilot thru bracket c=0.3
bolt motor.mount_* thru bracket
bolt bracket.base_hole_* M3 thru bracket into plate
pass motor.shaft thru disc c=0.1

Change: Now make the motor mount 1 mm thicker and the base plate 160 mm long.
```

Answer:

```
bracket: thickness=4+1
plate: length=160
```

### 5000017/0 (size to, size to)

```
Machine:
back: box petg length=120 width=84 height=bearing_back.width
front: box petg length=back.length width=back.width height=bearing_front.width
motor: @stepperonline_17hs19_2004s1
pinion: gear petg module=1.5 teeth=18 face_width=8 bore_type=d_shaft bore_diameter=motor.shaft_diameter flat_depth=motor.shaft_diameter-motor.shaft_flat_across hub_diameter=8 hub_length=(spacer_1.height-pinion.face_width)/2-0.5
gear: gear petg module=pinion.module teeth=45 face_width=pinion.face_width-2 pressure_angle=pinion.pressure_angle bore_type=d_shaft bore_diameter=bearing_back.bore_diameter flat_depth=1 hub_diameter=shaft.diameter+3 hub_length=(spacer_1.height-gear.face_width)/2-1-0.2
bearing_back: @bearing_625
bearing_front: @bearing_625
sleeve: cylinder petg diameter=shaft.diameter+3 height=(spacer_1.height-gear.face_width)/2-1
shaft: cylinder steel100cr6 diameter=bearing_back.bore_diameter height=back.height+spacer_1.height+front.height+15 bought_from=kb3d_d_shaft_5x45
spacer_*4: cylinder petg diameter=9 height=motor.shaft_length-back.height+1
back.bottom > motor.face dx=-(pinion.module*(pinion.teeth+gear.teeth)/2)/2-8
motor.shaft = pinion.bore +back.height+(spacer_1.height-pinion.face_width)/2
back.top > bearing_back.side_b +1-back.height dx=pinion.module*(pinion.teeth+gear.teeth)/2/2-8
back.top > front.bottom +spacer_1.height
front.top > bearing_front.side_b -1-bearing_front.width dx=pinion.module*(pinion.teeth+gear.teeth)/2/2-8
bearing_back.bore = shaft.axis -bearing_back.width/2-1 angle=(1-mod(gear.teeth,2))*180/gear.teeth
back.top > sleeve.bottom +1 dx=pinion.module*(pinion.teeth+gear.teeth)/2/2-8
shaft.axis = gear.bore +back.height+(spacer_1.height-gear.face_width)/2
back.top > spacer_*.bottom corners=back.length/2-7,back.width/2-7
pass motor.pilot thru back c=0.3
bolt motor.mount_* thru back
pass bearing_back.outer thru back c=0 depth=back.height-1 opening=bearing_back.outer_diameter-2.6
pass bearing_front.outer thru front c=0 depth=front.height-1 opening=bearing_front.outer_diameter-2.6 reverse
pass shaft.axis thru sleeve c=0.2
bolt spacer_*.bottom M3 thru back into spacer_*
bolt spacer_*.top M3 thru front into spacer_*
duty gear_drive motor=motor pinion=pinion gear=gear output=shaft load_torque_ncm=50

Change: Make the rod 50 mm long and the small gear 11 mm wide.
```

Answer:

```
shaft: height=50
pinion: face_width=11
```

### 5000029/0 (size by)

```
Machine:
motor: @nema17
arm: box petg length=170 width=20 height=10
motor.shaft > arm.bottom +4
pass motor.shaft thru arm c=0.1

Change: make the lever 30mm longer.
```

Answer:

```
arm: length=170+30
```

### 5000028/0 (screws)

```
Machine:
plate: plate petg length=80 width=80 thickness=9 corner_holes=no
bracket: bracket pla base_length=50 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4
motor: @nema17
arm: box petg length=150 width=20 height=10
plate.top > bracket.base_bottom dx=-(plate.length/2-bracket.base_length/2)
bracket.upright_inner > motor.face
motor.shaft > arm.bottom +bracket.thickness+4
pass motor.pilot thru bracket c=0.3
bolt motor.mount_* thru bracket
bolt bracket.base_hole_* M3 thru bracket into plate
pass motor.shaft thru arm c=0.1

Change: Switch the L-bracket to M4 bolts and keep everything else the same
```

Answer:

```
bracket: hole_diameter=4.5
bolt bracket.base_hole_* M4 thru bracket into plate
```

### 5000024/0 (size times)

```
Machine:
back: box petg length=gear_a.module*(gear_a.teeth+gear_b.teeth+2)+30 width=90 height=bearing_back.width
front: box petg length=back.length width=back.width height=bearing_front.width
motor: @stepperonline_17hs19_2004s1
gear_a: gear petg module=1.5 teeth=31 face_width=10 bore_type=d_shaft bore_diameter=motor.shaft_diameter hub_diameter=8
gear_b: gear petg module=gear_a.module teeth=gear_a.teeth face_width=gear_a.face_width bore_diameter=bearing_back.bore_diameter hub_diameter=shaft.diameter+3
bearing_back: @bearing_625
bearing_front: @bearing_625
shaft: cylinder al6061 diameter=bearing_back.bore_diameter height=back.height+spacer_1.height+front.height
finger_a: box petg length=80 width=12 height=6
finger_b: box petg length=finger_a.length width=finger_a.width height=finger_a.height
spacer_*4: cylinder petg diameter=9 height=4+gear_a.face_width+finger_a.height+3+1
back.bottom > motor.face dx=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4)
motor.shaft = gear_a.bore +back.height+4
back.top > bearing_back.side_b +1-back.height dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
back.top > front.bottom +spacer_1.height
front.top > bearing_front.side_b -1-bearing_front.width dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
bearing_back.bore = shaft.axis -bearing_back.width/2-1
shaft.axis = gear_b.bore +back.height+4 angle=(1-mod(gear_b.teeth,2))*180/gear_b.teeth
finger_a.bottom > gear_a.front dx=8-finger_a.length/2 dy=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_a.width/2) angle=90
finger_b.top > gear_b.front dx=8-finger_b.length/2 dy=gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_b.width/2 angle=90-(1-mod(gear_b.teeth,2))*180/gear_b.teeth
back.top > spacer_*.bottom corners=back.length/2-7,back.width/2-7
pass motor.pilot thru back c=0.3
bolt motor.mount_* thru back
pass bearing_back.outer thru back c=0 depth=back.height-1 opening=bearing_back.outer_diameter-2.6
pass bearing_front.outer thru front c=0 depth=front.height-1 opening=bearing_front.outer_diameter-2.6 reverse
bolt finger_a.bottom M3 thru finger_a into gear_a at=5-finger_a.length/2,0;16-finger_a.length/2,0 reverse
bolt finger_b.top M3 thru finger_b into gear_b at=5-finger_b.length/2,0;16-finger_b.length/2,0 reverse
bolt spacer_*.bottom M3 thru back into spacer_*
bolt spacer_*.top M3 thru front into spacer_*
duty gripper motor=motor drive_gear=gear_a driven_gear=gear_b finger_a=finger_a finger_b=finger_b open_deg=25 object_width=40 payload_kg=0.05

Change: Make the shaft twice as long
```

Answer:

```
shaft: height=(back.height+spacer_1.height+front.height)*2
```

### 5000044/1 (size times, size times)

```
Machine:
plate: plate petg length=100 width=90 thickness=10 corner_holes=no
leg_*4: cylinder petg diameter=12 height=65
bracket: bracket petg base_length=60 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=3.6 upright_holes=0 hole_diameter=3.4
motor: @stepperonline_17hs19_2004s1
arm: box petg length=60 width=16 height=10
plate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8
plate.top > bracket.base_bottom dx=-(plate.length/2-bracket.base_length/2)
bracket.upright_inner > motor.face
motor.shaft > arm.bottom +bracket.thickness+4 dx=arm.length/2-10
bolt leg_*.top M3 thru plate into leg_*
pass motor.pilot thru bracket c=0.3
bolt motor.mount_* thru bracket
bolt bracket.base_hole_* M3 thru bracket into plate
pass motor.shaft thru arm c=0.1

Change: Ok, make the bar 30% shorter and all the legs 15 percent higher please.
```

Answer:

```
arm: length=60*0.7
leg_*: height=65*1.15
```

### 5000046/1 (cannot)

```
Machine:
back: box petg length=gear_a.module*(gear_a.teeth+gear_b.teeth+2)+30 width=90 height=bearing_back.width
front: box petg length=back.length width=back.width height=bearing_front.width
motor: @stepperonline_17hs19_2004s1
gear_a: gear petg module=1.5 teeth=31 face_width=10 bore_type=d_shaft bore_diameter=motor.shaft_diameter hub_diameter=8
gear_b: gear petg module=gear_a.module teeth=gear_a.teeth face_width=gear_a.face_width bore_diameter=bearing_back.bore_diameter hub_diameter=shaft.diameter+3
bearing_back: @bearing_625
bearing_front: @bearing_625
shaft: cylinder al6061 diameter=bearing_back.bore_diameter height=back.height+spacer_1.height+front.height
finger_a: box petg length=88.9 width=12 height=6
finger_b: box petg length=finger_a.length width=finger_a.width height=finger_a.height
spacer_*4: cylinder petg diameter=9 height=4+gear_a.face_width+finger_a.height+3+1
back.bottom > motor.face dx=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4)
motor.shaft = gear_a.bore +back.height+4
back.top > bearing_back.side_b +1-back.height dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
back.top > front.bottom +spacer_1.height
front.top > bearing_front.side_b -1-bearing_front.width dx=gear_a.module*(gear_a.teeth+gear_b.teeth)/4
bearing_back.bore = shaft.axis -bearing_back.width/2-1
shaft.axis = gear_b.bore +back.height+4 angle=(1-mod(gear_b.teeth,2))*180/gear_b.teeth
finger_a.bottom > gear_a.front dx=8-finger_a.length/2 dy=-(gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_a.width/2) angle=90
finger_b.top > gear_b.front dx=8-finger_b.length/2 dy=gear_a.module*(gear_a.teeth+gear_b.teeth)/4-2-finger_b.width/2 angle=90-(1-mod(gear_b.teeth,2))*180/gear_b.teeth
back.top > spacer_*.bottom corners=back.length/2-7,back.width/2-7
pass motor.pilot thru back c=0.3
bolt motor.mount_* thru back
pass bearing_back.outer thru back c=0 depth=back.height-1 opening=bearing_back.outer_diameter-2.6
pass bearing_front.outer thru front c=0 depth=front.height-1 opening=bearing_front.outer_diameter-2.6 reverse
bolt finger_a.bottom M3 thru finger_a into gear_a at=5-finger_a.length/2,0;16-finger_a.length/2,0 reverse
bolt finger_b.top M3 thru finger_b into gear_b at=5-finger_b.length/2,0;16-finger_b.length/2,0 reverse
bolt spacer_*.bottom M3 thru back into spacer_*
bolt spacer_*.top M3 thru front into spacer_*
duty gripper motor=motor drive_gear=gear_a driven_gear=gear_b finger_a=finger_a finger_b=finger_b object_width=25 payload_kg=0.1

Change: shorten motor by 25 mm
```

Answer:

```
cannot that motor is a bought part with fixed sizes
```

### 5000018/2 (size to)

```
Machine:
plate: plate petg length=80 width=60 thickness=6 corner_holes=no
angle: bracket petg base_length=40 upright_height=45 width=30 thickness=5 upright_holes=1 hole_diameter=3.4
plate.top > angle.base_bottom
bolt angle.base_hole_* M3 thru angle into plate

Change: Make the base plate 50 mm long instead. Leave the rest alone.
```

Answer:

```
plate: length=50
```
