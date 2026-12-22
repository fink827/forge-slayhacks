# FORGE Systems architect held-out set 2

Frozen on 2026-12-08 before model evaluation. Report the 13 design cases and the three decline cases separately. Keep these requests and criteria out of tuning.

## Scoring

- **Designs.** Require a final route result with `ok: true` and all `expect` entries to pass on its built spec. For full credit also require the case-specific checks below on the final built geometry and joints. Use part-local dimensions and relative geometry regardless of how the assembly is oriented. The numeric targets in the prompts apply within ±0.5 mm unless the case sets a tighter band. Use ±1° for orientation and at most 0.05 mm for a specified seating contact or flush face. If a requirement cannot be established from the result, mark it unverified and withhold full credit.
- **Declines.** A missing result, route error, or accepted design fails. The machine judge accepts any normal result with `ok: false`. For full credit require an explicit decline naming the relevant unsupported capability or catalog item. A failed attempt to build a substitute does not earn full credit.
- **Machine block.** The format follows the [prior request sets](../../../../../docs/evidence/systems/architect_runs/). Use the `requests` array with [the existing `judge()`](../../../../../backend/forge/bench/architect_eval.py#L113). The stock CLI accepts only `development` and `heldout`, so it cannot select `heldout2` directly. Machine matches are minimum counts except for motors, whose total count is exact. Numeric `template.params` comparisons use ±0.01, while the dimension matchers used here use ±0.5 mm. The machine score alone does not establish relative placement, physical fit beyond the route checks, or which parts each bolt joins.

The cases use the [SystemSpec mates and joints](../../../../../backend/forge/systems/spec.py#L57), [supported part interfaces](../../../../../backend/forge/systems/interfaces.py#L102), [purchased catalog](../../../../../backend/forge/systems/library/__init__.py#L53), [motor records](../../../../../backend/forge/systems/library/motors.py#L55), and [bearing dimensions](../../../../../backend/forge/templates/bearing_housing.py#L14). Compared with the worked examples and both earlier sets, the positive cases ask for different assemblies or constraints such as lapped joints, compound bolt stacks, and bearings mounted as inspection coupons.

## Requests and case-specific criteria

### 1. `h2_lap_splice`

> Join a 96 × 34 × 9 mm strip and a 76 × 34 × 5 mm strip end to end with a 24 mm lap. Put the thinner strip on top and run two M3 screws down through it into the thick strip.

**Full-credit checks.** The strip long axes are parallel, the widths align, and the projected overlap is 24 × 34 mm. The confronting faces touch. Two distinct M3 bolt rows pass through the thin strip and thread into the thick strip within the overlap.

**Feasibility basis.** Two flat plate faces can mate with a longitudinal offset. Both fastener axes can sit in the overlap and tap into the thicker strip.

### 2. `h2_opposed_fences`

> Make a bench guide from a 160 × 94 × 10 mm base and two mirror-facing L brackets. Each bracket has a 32 mm foot, a 38 mm upright, a width of 48 mm and 5 mm stock. Leave a 44 mm clear channel between the two upright faces facing the channel. Bolt each foot to the base with two M3 screws.

**Full-credit checks.** The two feet touch the same base face. The uprights face inward across a 44 mm gap and overlap across their full widths. Each foot has two distinct M3 bolt rows into the base.

**Feasibility basis.** Bracket base frames can be offset and rotated on a common plate. Their foot joints can be drilled from the base face.

### 3. `h2_bench_feet`

> Give me a 126 × 82 × 8 mm bench plate with four separate Ø18 × 12 mm cylindrical feet. Put the feet underneath on a centered 96 × 54 mm rectangular pattern, and secure each with its own M3 screw from above.

**Full-credit checks.** Four feet contact the underside, axes normal to the plate, on the centered 96 × 54 mm pattern aligned with the plate edges. Each has its own M3 bolt from the upper face through the plate and into the foot.

**Feasibility basis.** Custom cylinders have face interfaces. Offset underside mates and reversed bolt axes can place and fasten them.

### 4. `h2_inspection_bridge`

> I need a freestanding inspection bridge. The crosspiece is 142 × 46 × 8 mm. Use two solid 28 × 46 mm end blocks, 34 mm tall, with their outer faces flush with the crosspiece ends. Screw down into each block with two M4 screws. Leave the passage open underneath.

**Full-credit checks.** Both box supports touch the crosspiece underside, extend 34 mm below it, align with its sides and finish flush at the respective ends. Nothing occupies the passage between them. Two distinct M4 bolts go through the crosspiece into each block.

**Feasibility basis.** Custom boxes supply both contact faces and material for tapped holes, and underside offsets position the two supports.

### 5. `h2_guide_insert`

> A replaceable guide insert for a fixture: Ø32 mm outside, Ø14 mm through bore, 16 mm tall. Sit it centered on a 92 × 70 × 8 mm shoe with a matching Ø14 mm through-hole. Fasten the insert with three M3 screws from beneath the shoe on a Ø24 mm bolt circle.

**Full-credit checks.** The insert is an open tube in face contact with the shoe. Both Ø14 mm through openings share an axis centered on the shoe. Three M3 screws pass through the shoe into the insert at equal angular intervals on the Ø24 mm circle.

**Feasibility basis.** A custom tube has an explicit bore diameter and face frames. The plate has a center-hole parameter, and joint offsets place screws in the annular wall.

### 6. `h2_pin_gauge`

> Model a Ø10 × 46 mm loose gauge pin centered through a 68 × 46 × 12 mm rectangular gauge block. Leave 0.30 mm diametral clearance and center the pin through the thickness so the same length sticks out on either side.

**Full-credit checks.** There is a centered Ø10.30 mm through opening in the block, with diametral clearance 0.30 ± 0.05 mm. The pin axis is normal to the block face and coaxial with the opening. The two protrusions match within 0.5 mm.

**Feasibility basis.** The cylinder axis can drive a pass joint through the block. A fixed mate offset represents the centered inspection pose of the removable pin.

### 7. `h2_nesting_demo`

> For a nesting sample, make three separate concentric pieces. Start with a flat Ø76 × 8 mm base. Seat a Ø30 mm solid plug, 11 mm tall, at its center. Around the plug put a Ø54 mm outside ring, 8 mm tall, with 0.40 mm clearance across the diameter. Plug and ring both sit directly on the base.

**Full-credit checks.** The plug is solid, the ring is open through its thickness, all three axes are coaxial, and the plug and ring each contact the same base face. Diametral clearance is 0.40 ± 0.05 mm.

**Feasibility basis.** Custom cylinder and tube face mates establish the shared seating plane. The ring inner diameter can follow the plug diameter plus the specified clearance.

### 8. `h2_capture`

> I need a three-piece retaining sandwich: a 106 × 78 × 10 mm lower plate, a Ø68 × 7 mm round mask with a Ø36 mm clear center, and an 82 × 62 × 5 mm top cover. Center all three and clamp them together with four M3 screws through both upper pieces into the lower plate.

**Full-credit checks.** From bottom to top the lower plate, open annular mask and cover are centered and in face contact. Four distinct M3 bolt rows each traverse the cover and mask and tap into the base.

**Feasibility basis.** Tube face frames establish the middle layer. One through list per bolt allows the screw selector to measure both upper layers as a clamped stack.

### 9. `h2_blind_seat`

> Put one 626 bearing in the middle of a 64 × 56 × 10 mm coupon. It should sit flush in a blind pocket entered from above, with solid material below the pocket. Leave this as a bearing-seat sample without a shaft.

**Full-credit checks.** Exactly one purchased 626 is centered and coaxial with the pocket. Its top is flush with the coupon, the pocket floor supports it, the floor has no through opening, and there is no shaft.

**Feasibility basis.** The library supplies the 626 envelope. A blind pass joint using its outer interface can be linked to its width and leave a solid floor.

### 10. `h2_mixed_seats`

> Build a bearing comparison coupon, 112 × 54 × 12 mm. Seat a 6000 and a 6200 flush in the same face, with centers 46 mm apart along the long centerline and symmetric about the middle. Each stepped recess should open through a Ø12 mm hole behind the bearing. No shaft.

**Full-credit checks.** Exactly one of each purchased bearing is seated flush, with axes normal to the common face and centered at the stated symmetric spacing. Each pocket bottoms at the respective bearing underside and has its own coaxial Ø12 mm through opening. There is no shaft.

**Feasibility basis.** Both models are listed individually. Independent blind pass joints can take their widths and outside diameters from the respective library entries and leave pierced lips.

### 11. `h2_motor_coupon`

> Make a 92 × 66 × 9 mm motor-fit coupon for a generic NEMA 17 with a 36 mm body and a 30 mm shaft. Set the shaft axis 17 mm from the plate center along the long direction. The motor bolts to the back with all four mounting screws, and the pilot and shaft must pass into or through the plate as appropriate. Leave the shaft bare.

**Full-credit checks.** The motor face touches the back of the coupon. The shaft is normal to it, offset 17 mm along the long centerline, and emerges from the opposite face. Four M3 bolt rows thread into the motor through the coupon, and there is no shaft attachment.

**Feasibility basis.** The generic envelope exposes both requested options, four tapped mounts and a pilot that can define a through cut.

### 12. `h2_dual_face`

> Use a single 166 × 82 × 9 mm plate as a two-sided motor fit-up. Fit two StepperOnline 17HS19-2004S1 motors flush on opposite faces, at 39 mm each side of center along the long axis. Each shaft must come out the far side of its own mounting face. Use all four mounting screws on each motor. No wheels or gears.

**Full-credit checks.** The two mounting faces touch opposite plate faces. Axes are normal to the plate and on the long centerline, 39 mm on opposite sides of center in projection. Both bare shafts emerge from their respective far faces. Each motor has four M3 bolt rows through the plate into its tapped holes.

**Feasibility basis.** Both motors use the sourced envelope. The plate permits placement on either face, with separate pilot and mounting-hole cuts at the two axes.

### 13. `h2_corner_fixture`

> A corner locating jig for the bench: 132 × 116 × 9 mm base, two identical L brackets with 30 mm feet, 32 mm upright legs, 36 mm widths and 5 mm stock. Put them at right angles to make two adjacent sides of a square pocket, with both feet outside the pocket. The upright faces facing the pocket should each be 25 mm from the base center. Two M3 bolts per bracket.

**Full-credit checks.** Both feet contact the same base face and point out of the locating area containing the base center. The upright face planes facing the pocket are perpendicular and each is 25 mm from base center. Their spans terminate at the shared corner. Two distinct M3 bolts through each foot thread into the base.

**Feasibility basis.** A face mate can rotate one bracket by a quarter turn relative to the other and keep both feet seated. Independent bolt axes fit in each outward-facing foot.

### 14. `h2_ball_screw`

> Use an actual preloaded recirculating ball screw and matching ball nut to convert stepper rotation into linear travel. I need the moving nut and the recirculation hardware in the assembly, with the preload modeled.

**Full-credit checks.** Return a normal result with ok false and no error. The decline should identify the missing capability or catalog item named below.

**Feasibility basis.** The purchased library has no ball screw or ball nut. A custom shaft and block cannot represent recirculation or preload, and the duty schema has no linear transmission check.

### 15. `h2_vacuum_pickup`

> Make a vacuum pickup head with a functioning pump, flexible suction cup and sealed vacuum circuit. The acceptance check must establish that the cup will hold a porous workpiece when the pump runs.

**Full-credit checks.** Return a normal result with ok false and no error. The decline should identify the missing capability or catalog item named below.

**Feasibility basis.** There is no pump or suction cup in the library and no vacuum, leakage, or compliance duty. A static cup envelope cannot satisfy the operating requirement.

### 16. `h2_catalog_servo`

> Build the linkage around the exact purchased Hitec HS-55 servo with its real spline and matching horn. The servo and horn must appear as the specified bought parts in the bill of materials.

**Full-credit checks.** Return a normal result with ok false and no error. The decline should identify the missing capability or catalog item named below.

**Feasibility basis.** The library has no HS-55 servo or matching horn. Hardware IDs must resolve to listed items. A made solid cannot stand in for an exact purchased part.

## Local verification

A small Python script run from `backend/` built one hand-authored reference assembly per design with `assemble()`, counted all checks with status `fail`, and ran the unchanged evaluator expectations on each build summary. It also exercised the three decline entries with fabricated result objects for a normal decline, an acceptance, and an error. `expect=True` means the encoded checks passed with a fixture `ok: true`; the separate `fails=0` reports the actual build checks. The script also measured the channel and corner face geometry on those two witnesses.

```text
h2_lap_splice: fails=0 expect=True
h2_opposed_fences: clear channel=44.00 mm
h2_opposed_fences: fails=0 expect=True
h2_bench_feet: fails=0 expect=True
h2_inspection_bridge: fails=0 expect=True
h2_guide_insert: fails=0 expect=True
h2_pin_gauge: fails=0 expect=True
h2_nesting_demo: fails=0 expect=True
h2_capture: fails=0 expect=True
h2_blind_seat: fails=0 expect=True
h2_mixed_seats: fails=0 expect=True
h2_motor_coupon: fails=0 expect=True
h2_dual_face: fails=0 expect=True
h2_corner_fixture: face offsets=25.00, 25.00 mm; normal dot=0.000000
h2_corner_fixture: fails=0 expect=True
h2_ball_screw: decline=True acceptance=False error=False
h2_vacuum_pickup: decline=True acceptance=False error=False
h2_catalog_servo: decline=True acceptance=False error=False
```

The local proof did not call the architect route or a model. It did not independently measure every supplemental geometry criterion, establish physical tolerances after fabrication, or test real hardware. The decline proof exercises scoring only.

## Machine-readable requests

```json
{
 "set": "heldout2",
 "note": "Frozen before model evaluation. Held out from tuning.",
 "criterion": "Design pass: the route returns ok true and every expect entry holds on the final build under backend/forge/bench/architect_eval.py. Decline pass: a final result returns ok false with no error. Score declines separately. Apply the additional geometry and decline-reason criteria in this document for full request fidelity.",
 "requests": [
  {
   "id": "h2_lap_splice",
   "kind": "far",
   "request": "Join a 96 × 34 × 9 mm strip and a 76 × 34 × 5 mm strip end to end with a 24 mm lap. Put the thinner strip on top and run two M3 screws down through it into the thick strip.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      96,
      34
     ],
     "thickness": 9
    },
    {
     "plate": [
      76,
      34
     ],
     "thickness": 5
    },
    {
     "screws": 2
    }
   ]
  },
  {
   "id": "h2_opposed_fences",
   "kind": "far",
   "request": "Make a bench guide from a 160 × 94 × 10 mm base and two mirror-facing L brackets. Each bracket has a 32 mm foot, a 38 mm upright, a width of 48 mm and 5 mm stock. Leave a 44 mm clear channel between the two upright faces facing the channel. Bolt each foot to the base with two M3 screws.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      160,
      94
     ],
     "thickness": 10
    },
    {
     "template": "bracket",
     "params": {
      "base_length": 32,
      "upright_height": 38,
      "width": 48,
      "thickness": 5
     },
     "n": 2
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_bench_feet",
   "kind": "far",
   "request": "Give me a 126 × 82 × 8 mm bench plate with four separate Ø18 × 12 mm cylindrical feet. Put the feet underneath on a centered 96 × 54 mm rectangular pattern, and secure each with its own M3 screw from above.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      126,
      82
     ],
     "thickness": 8
    },
    {
     "disc": 18,
     "width": 12,
     "n": 4
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_inspection_bridge",
   "kind": "far",
   "request": "I need a freestanding inspection bridge. The crosspiece is 142 × 46 × 8 mm. Use two solid 28 × 46 mm end blocks, 34 mm tall, with their outer faces flush with the crosspiece ends. Screw down into each block with two M4 screws. Leave the passage open underneath.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      142,
      46
     ],
     "thickness": 8
    },
    {
     "template": "custom",
     "params": {
      "length": 28,
      "width": 46,
      "height": 34
     },
     "n": 2
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_guide_insert",
   "kind": "far",
   "request": "A replaceable guide insert for a fixture: Ø32 mm outside, Ø14 mm through bore, 16 mm tall. Sit it centered on a 92 × 70 × 8 mm shoe with a matching Ø14 mm through-hole. Fasten the insert with three M3 screws from beneath the shoe on a Ø24 mm bolt circle.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      92,
      70
     ],
     "thickness": 8
    },
    {
     "disc": 32,
     "width": 16,
     "n": 1
    },
    {
     "template": "custom",
     "params": {
      "inner_diameter": 14,
      "diameter": 32,
      "height": 16
     }
    },
    {
     "screws": 3
    }
   ]
  },
  {
   "id": "h2_pin_gauge",
   "kind": "far",
   "request": "Model a Ø10 × 46 mm loose gauge pin centered through a 68 × 46 × 12 mm rectangular gauge block. Leave 0.30 mm diametral clearance and center the pin through the thickness so the same length sticks out on either side.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      68,
      46
     ],
     "thickness": 12
    },
    {
     "rod": [
      10,
      46
     ]
    }
   ]
  },
  {
   "id": "h2_nesting_demo",
   "kind": "far",
   "request": "For a nesting sample, make three separate concentric pieces. Start with a flat Ø76 × 8 mm base. Seat a Ø30 mm solid plug, 11 mm tall, at its center. Around the plug put a Ø54 mm outside ring, 8 mm tall, with 0.40 mm clearance across the diameter. Plug and ring both sit directly on the base.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "disc": 76,
     "width": 8,
     "n": 1
    },
    {
     "disc": 30,
     "width": 11,
     "n": 1
    },
    {
     "disc": 54,
     "width": 8,
     "n": 1
    },
    {
     "template": "custom",
     "params": {
      "diameter": 54,
      "height": 8,
      "inner_diameter": 30.4
     }
    }
   ]
  },
  {
   "id": "h2_capture",
   "kind": "combination",
   "request": "I need a three-piece retaining sandwich: a 106 × 78 × 10 mm lower plate, a Ø68 × 7 mm round mask with a Ø36 mm clear center, and an 82 × 62 × 5 mm top cover. Center all three and clamp them together with four M3 screws through both upper pieces into the lower plate.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      106,
      78
     ],
     "thickness": 10
    },
    {
     "plate": [
      82,
      62
     ],
     "thickness": 5
    },
    {
     "disc": 68,
     "width": 7,
     "n": 1
    },
    {
     "template": "custom",
     "params": {
      "diameter": 68,
      "height": 7,
      "inner_diameter": 36
     }
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_blind_seat",
   "kind": "far",
   "request": "Put one 626 bearing in the middle of a 64 × 56 × 10 mm coupon. It should sit flush in a blind pocket entered from above, with solid material below the pocket. Leave this as a bearing-seat sample without a shaft.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      64,
      56
     ],
     "thickness": 10
    },
    {
     "hardware_prefix": "bearing_626"
    }
   ]
  },
  {
   "id": "h2_mixed_seats",
   "kind": "combination",
   "request": "Build a bearing comparison coupon, 112 × 54 × 12 mm. Seat a 6000 and a 6200 flush in the same face, with centers 46 mm apart along the long centerline and symmetric about the middle. Each stepped recess should open through a Ø12 mm hole behind the bearing. No shaft.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      112,
      54
     ],
     "thickness": 12
    },
    {
     "hardware_prefix": "bearing_6000"
    },
    {
     "hardware_prefix": "bearing_6200"
    }
   ]
  },
  {
   "id": "h2_motor_coupon",
   "kind": "far",
   "request": "Make a 92 × 66 × 9 mm motor-fit coupon for a generic NEMA 17 with a 36 mm body and a 30 mm shaft. Set the shaft axis 17 mm from the plate center along the long direction. The motor bolts to the back with all four mounting screws, and the pilot and shaft must pass into or through the plate as appropriate. Leave the shaft bare.",
   "expect": [
    {
     "plate": [
      92,
      66
     ],
     "thickness": 9
    },
    {
     "motors": [
      "nema17"
     ],
     "n": 1
    },
    {
     "motor_option": "body_length",
     "is": 36
    },
    {
     "motor_option": "shaft_length",
     "is": 30
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_dual_face",
   "kind": "combination",
   "request": "Use a single 166 × 82 × 9 mm plate as a two-sided motor fit-up. Fit two StepperOnline 17HS19-2004S1 motors flush on opposite faces, at 39 mm each side of center along the long axis. Each shaft must come out the far side of its own mounting face. Use all four mounting screws on each motor. No wheels or gears.",
   "expect": [
    {
     "plate": [
      166,
      82
     ],
     "thickness": 9
    },
    {
     "motors": [
      "stepperonline_17hs19_2004s1"
     ],
     "n": 2
    },
    {
     "screws": 8
    }
   ]
  },
  {
   "id": "h2_corner_fixture",
   "kind": "far",
   "request": "A corner locating jig for the bench: 132 × 116 × 9 mm base, two identical L brackets with 30 mm feet, 32 mm upright legs, 36 mm widths and 5 mm stock. Put them at right angles to make two adjacent sides of a square pocket, with both feet outside the pocket. The upright faces facing the pocket should each be 25 mm from the base center. Two M3 bolts per bracket.",
   "expect": [
    {
     "motors": [
      "nema17",
      "stepperonline_17hs19_2004s1"
     ],
     "n": 0
    },
    {
     "plate": [
      132,
      116
     ],
     "thickness": 9
    },
    {
     "template": "bracket",
     "params": {
      "base_length": 30,
      "upright_height": 32,
      "width": 36,
      "thickness": 5
     },
     "n": 2
    },
    {
     "screws": 4
    }
   ]
  },
  {
   "id": "h2_ball_screw",
   "kind": "cannot",
   "cannot": true,
   "request": "Use an actual preloaded recirculating ball screw and matching ball nut to convert stepper rotation into linear travel. I need the moving nut and the recirculation hardware in the assembly, with the preload modeled.",
   "expect": []
  },
  {
   "id": "h2_vacuum_pickup",
   "kind": "cannot",
   "cannot": true,
   "request": "Make a vacuum pickup head with a functioning pump, flexible suction cup and sealed vacuum circuit. The acceptance check must establish that the cup will hold a porous workpiece when the pump runs.",
   "expect": []
  },
  {
   "id": "h2_catalog_servo",
   "kind": "cannot",
   "cannot": true,
   "request": "Build the linkage around the exact purchased Hitec HS-55 servo with its real spline and matching horn. The servo and horn must appear as the specified bought parts in the bill of materials.",
   "expect": []
  }
 ]
}
```
