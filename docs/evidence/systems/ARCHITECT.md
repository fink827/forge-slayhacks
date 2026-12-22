# The Systems Architect, measured (2026-12-08)

One model, `gemini-3.5-flash-lite` on a free key, through `POST /api/systems/architect`. Each request was sent once.

| set | passed | designs asked for | impossible request declined |
|---|---|---|---|
| **held-out** (written before any change, run once on commit `[revision omitted]`) | **8 of 12** | **7 of 11** | 1 of 1 |
| development (the code was changed until these passed, so this is not a success rate) | 8 of 8 | 7 of 7 | 1 of 1 |
| development, with the code as it was before | 2 of 8 | 1 of 7 (one of the six failures was a Gemini server error) | 1 of 1 (by running out of proposals) |

A pass needs two things, fixed in `architect_runs/requests_*.json` and `backend/forge/bench/architect_eval.py` before the first
run: the route returns ok (built, no failed check), and the numbers the request states are in the final spec.

How far the held-out number reaches: 12 requests, one model, no repeats. The same person (Claude) wrote both sets and then the
changes, and the "far" requests of the two sets are related on purpose (two plates and three plates, an arm and an arm). It says
nothing about requests unlike either set.

Rule for the held-out set, written before it was run: a run that the model provider cuts off says nothing about the
architect, so it is kept as `<id>.cut_off_N.json` and the request is sent again; any run that ended by itself counts and is never
repeated. No held-out run was cut off.

## Held-out set

| request | kind | result | proposals | tokens | seconds | why not |
|---|---|---|---|---|---|---|
| `held_stand_50` | near | pass | 1 | 10,414 | 6 |  |
| `held_base_150` | near | pass | 1 | 13,105 | 24 |  |
| `held_base_generic` | combination | **fail** | 6 | 89,892 | 105 | no proposal passed FORGE's checks |
| `held_gears_5` | near | pass | 2 | 30,284 | 105 |  |
| `held_gears_608` | combination | pass | 1 | 14,149 | 61 |  |
| `held_gripper_120` | near | **fail** | 6 | 118,933 | 294 | no proposal passed FORGE's checks |
| `held_three_plates` | far | **fail** | 6 | 103,814 | 232 | gaps between plates [47.0, 47.0], wanted 2 of 35 mm |
| `held_gripper_arm` | far | pass | 2 | 24,149 | 21 |  |
| `held_wheel_bearing` | far | **fail** | 6 | 71,035 | 47 | no proposal passed FORGE's checks |
| `held_two_motors` | far | pass | 2 | 25,092 | 36 |  |
| `held_turntable` | far | pass | 2 | 15,860 | 26 |  |
| `held_cannot_engine` | cannot | pass | 0 | 9,566 | 3 | declined, as it should |

526,293 tokens in all.

### What failed and why

- `held_base_generic`: the generic NEMA 17 has no flat on record, so FORGE's torque check refuses a wheel on it. The model kept
  a duty nobody asked for and swung between the two motors. The same base without a duty passes FORGE's checks.
- `held_gripper_120`: the first proposal ran into the CAD time limit, and the repairs took the mechanism apart. The worked
  example with only the stated numbers changed passes, so the request was feasible.
- `held_three_plates`: screws from above and below meet on one axis in the middle plate. FORGE's advice offered raising the plate,
  the model did so three times, and the plates ended 47 mm apart instead of 35, 12 mm clear of the spacers. **FORGE accepted
  that design**, with a warning ("12.00 mm gap under plate_middle"); only the stated-number check failed it. A visitor would have
  seen an accepted system with a warning.
- `held_wheel_bearing`: FORGE's advice was wrong. It told the model to widen the wheel that had to move away, which the model did
  four times.

### What a pass does not mean

Most passing designs carry warnings. `held_base_150` has 2 mm of thread in its skids; in `held_gears_608` only friction
holds the gear on its shaft; the wheels and the turntable's disc can slide off their motor shafts. `held_turntable` and
`held_gripper_arm` have no duty, so nothing checked that the shaft can turn the disc or the arm.

### Changed after the held-out run, not measured again

The two wrong pieces of advice above are corrected (never a size of the part that has to move; never a number that lifts a plate off
its spacers), with a test. The held-out set was not run again and the figures above are for the code before this correction.

## Development set, last run

| request | kind | result | proposals | tokens | seconds | why not |
|---|---|---|---|---|---|---|
| `dev_stand_80` | near | pass | 2 | 22,994 | 51 |  |
| `dev_base_200` | near | pass | 1 | 12,116 | 24 |  |
| `dev_gears_4` | near | pass | 3 | 46,508 | 86 |  |
| `dev_gripper_100` | near | pass | 1 | 14,473 | 61 |  |
| `dev_two_plates` | far | pass | 2 | 25,948 | 39 |  |
| `dev_shaft_bearings` | far | pass | 4 | 51,188 | 102 |  |
| `dev_arm_90` | far | pass | 1 | 10,389 | 62 |  |
| `dev_cannot_pneumatic` | cannot | pass | 0 | 6,972 | 1 | declined, as it should |

Passes per run while the code was being changed: 2, 6, 4, 6, 6, 8 of 8 (the first is the old code). Three runs were
cut off by Gemini server errors in runs 2 and 3, and one in the first; they are counted as failures here. All attempts are in
`architect_runs/development_history.json`.

## What changed in the architect

- Structural mistakes are named all at once before the build: parts nothing places, interfaces and parts that don't exist, and
  fields FORGE does not read (a motor's `options` were dropped in silence, and the 60 mm body with them).
- A failed build goes back with the number to change, measured on the built parts (`backend/forge/systems/repair.py`).
- The rules have a section on laying parts out and four tested patterns: plates on spacers, a motor under a plate, a part across a
  shaft, a bearing in a seat.
- Six proposals instead of four; only the last one is sent back, so a round costs about the same each time.
- The model may answer that FORGE has no parts for a request.
- A request with no keyword of an example gets the example that shares the most words with it.

## Held-out set 2 (2026-12-09, run once on commit [revision omitted])

The set is `docs/evidence/systems/architect_runs/heldout2/ARCHITECT_HELDOUT_2.md`, written by OpenAI Codex and frozen on 2026-12-08
before any model saw it. It has 13 designs and 3 requests that should be declined. It was run once through
`backend/forge/bench/architect_heldout2.py`, which was committed before the first request was sent ([revision omitted]). The runner reads
the file's requests and `expect` entries unchanged and grades them with `architect_eval.judge`. The model was
`gemini-3.5-flash-lite` on the free key, sent only in a header. No request was sent again: none was cut off without an answer.
There were three rate-limit waits, all recorded in the run files: `h2_nesting_demo.json` has one (2 s) and `h2_pin_gauge.json` has two (2 s and 4 s). No run record shows the quota running out. In all, 404,456 tokens.

**Designs: 11 of 13 pass the machine score. Declines: 3 of 3**, each an explicit `{"cannot"}` that names the missing item.
Full credit for a design also needs the file's geometry checks (placement, contact, bolt rows). The runner does not make them,
so the run-time records say "unverified". The 11 of 13 is what was known when the run ended. The geometry grader
(`backend/forge/bench/heldout2_fullcredit.py`) was written after the run, from the file's text and after the saved specs had been seen;
the 5 of 13 below comes from it and is a different, later figure. The requests were held out; this grader was not, so the 5 of 13 is not a held-out score. Do not quote it without saying so.

**Full credit, graded afterwards on the saved specs; the grader was written after the run** (`architect_runs/heldout2/FULL_CREDIT.md`): designs 5 of 13, declines 3 of 3 (the decline rule was fixed before the run). Not a held-out score: the grader for the geometry checks was written after the outputs were seen. On held-out set 2, run once on commit [revision omitted] with gemini-3.5-flash-lite on a free key, the Systems Architect produced designs that passed FORGE's checks and the machine-scored subset of the requested numbers (part counts, listed sizes, loads and duty; not where parts sit or how long a lap is) for 11 of 13 requests. Measured against the set's full-credit geometry checks (placement, contact, clearances, bolt rows), 5 of 13 were fully right: the bench feet, the inspection bridge, the two-bearing coupon, the motor coupon and the two-sided motor plate. The other six designs that passed the machine score were built and checked by FORGE, but they put a stated relation in the wrong place: a 76 mm lap instead of 24 mm, a 66 mm channel instead of 44 mm, a solid insert with no bore, a pin that was not centred, a bearing pocket with a hole through its floor, and a corner jig with its feet inside the pocket. All 3 impossible requests were declined, each naming the missing part. The geometry grader was written after the run, and the saved specs were graded by deterministic CAD measurement (code, not an AI); no model was called again, and no rule, prompt or saved output was changed.

| request | kind | machine | full credit at run time (final grades: `architect_runs/heldout2/FULL_CREDIT.md`) | proposals | tokens | decline reason / why not |
|---|---|---|---|---|---|---|
| `h2_lap_splice` | far | pass | unverified | 4 | 47,315 |  |
| `h2_opposed_fences` | far | pass | unverified | 1 | 12,505 |  |
| `h2_bench_feet` | far | pass | unverified | 2 | 27,175 |  |
| `h2_inspection_bridge` | far | pass | unverified | 3 | 40,253 |  |
| `h2_guide_insert` | far | pass | unverified | 4 | 47,928 |  |
| `h2_pin_gauge` | far | pass | unverified | 1 | 7,705 |  |
| `h2_nesting_demo` | far | **fail** | False | 2 | 22,315 | 0 of 1 wheels or discs of 76 mm, 8 mm wide |
| `h2_capture` | combination | **fail** | False | 6 | 75,915 | no proposal passed FORGE's checks |
| `h2_blind_seat` | far | pass | unverified | 2 | 22,433 |  |
| `h2_mixed_seats` | combination | pass | unverified | 2 | 24,347 |  |
| `h2_motor_coupon` | far | pass | unverified | 1 | 11,168 |  |
| `h2_dual_face` | combination | pass | unverified | 1 | 14,286 |  |
| `h2_corner_fixture` | far | pass | unverified | 2 | 25,891 |  |
| `h2_ball_screw` | cannot | pass | True | 0 | 10,471 | the conclusion that FORGE has no parts for this (recirculating ball screws and preloaded ball nuts are not available in the standard hardware library) |
| `h2_vacuum_pickup` | cannot | pass | True | 0 | 7,368 | the conclusion that FORGE has no parts for this (vacuum pump hardware and flexible suction cup components are not available in the library) |
| `h2_catalog_servo` | cannot | pass | True | 0 | 7,381 | the conclusion that FORGE has no parts for this (The Hitec HS-55 servo and its horn are not available in the library of purchased hardware) |

- `h2_nesting_demo`: the system was built and FORGE's checks passed, but the base is a 76 × 76 mm square plate with 20 mm
  corner radii, not a Ø76 mm disc, so the stated-shape check failed.
- `h2_capture`: in all six proposals the screws missed the Ø68 mask or the cover, or found no plate material to thread into.
  No proposal built.

## Rules rewrite, old against new (2026-12-09, development set only)

OpenAI Codex drafted a rewrite of the rules and of four repair messages, from an older base ([revision omitted]). Claude checked every
changed rule against `backend/forge/systems/` and kept what is true: mates may come in any order (placement runs to a fixed
point from the ground part, either side of a mate), `dx`/`dy`/`reverse` on joints, a bolt's z points to its head and its thread
starts at the origin, a tapped hole of hardware gives the size, `clearance` is diametral with a default of 0.4 mm, `opening` 0 leaves
the seat closed, retention warns after 2 mm of travel and counts only flat faces and set screws, the flat_depth link written in
ASCII, a `set_screw` joint and its fields. Repair: a set screw pressing on a part that does not exist is named before the build,
and a screw that misses the shaft or the hub gets advice.

What the draft got wrong or dropped, and was corrected: its D-bore wheel recipe described the old wheel (centred web,
`along` = web/2 + 2, no `access`), not tonight's (flush web, lead-in, 0.3 mm clearance, set screw at web/2 with a way in through
the rim); it was dropped, because the robot base example, shown for every request with "wheel" in it, carries the real one. It
dropped "do not type hole positions", "a joint never places a part", "never invent hardware or its dimensions", the example of
a purchased part's option set in "params", and the layout rule that two boxes may touch but never share space: restored. It
narrowed the bearing pattern to 625 and 608 bearings without a reason in the code: kept general. Old text "written after the
mate that places the part it attaches to" was false and is gone.

After the first pass the model, given the new set-screw rule, put a set screw on a flat arm's face (`arm.bottom`) in
`dev_arm_90` and passed by dropping the 90 mm arm. The rule now says `at` is a bore interface. Pass 2 uses that wording.

Method: `backend/forge/bench/architect_ab.py`, two local servers (old code [revision omitted] on one port, the new rules and repair on the
other), the same pass criterion as `architect_eval.py`, one request at a time, alternating which side goes first. Gemini
`gemini-3.5-flash-lite`, free key, sent only in a header. No run was cut off; two rate-limit waits; the quota was not reached.
The held-out sets were not opened or run.

| pass | old rules | new rules | tokens old | tokens new |
|---|---|---|---|---|
| 1 (new: first wording) | 6 of 8 | 7 of 8 | 280,351 | 266,042 |
| 2 (new: as committed) | 6 of 8 | 7 of 8 | 309,055 | 319,061 |

Per request (pass 1 / pass 2): old failed `dev_gears_4` / `dev_shaft_bearings` and `dev_arm_90`; new failed `dev_arm_90` (arm
not 90 mm) / `dev_shaft_bearings`. Everything else passed on both sides. Sixteen runs a side is not enough to call one point a
difference: what it says is that the new rules did no worse here. RULES grew from 8,389 to 9,511 bytes (+1,122, about +280 tokens
at four bytes a token; provider tokenisation not measured), against a whole first message of 21 to 29 kB with the catalogue
and examples. Records: `architect_runs/rules_2026-12-09/pass{1,2}/{old,new}/`, also as runs 6 to 9 of `development_history.json`.

## The six earlier runs (2026-12-07, `architect_*.json`)

4 of 6 passed, all four close to a worked example. The two failures were told that parts overlap and by how many mm³, and neither
which way nor how far to move them; one also left a gear without a mate.
