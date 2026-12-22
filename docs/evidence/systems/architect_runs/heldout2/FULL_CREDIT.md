# Held-out set 2: full-credit grading of the saved run

**Summary (quotable).** The requests were held out; the geometry grader was not (it was written after the outputs were seen), so 5 of 13 is not a held-out score. On held-out set 2, run once on commit [revision omitted] with gemini-3.5-flash-lite on a free key, the Systems Architect produced designs that passed FORGE's checks and the machine-scored subset of the requested numbers (part counts, listed sizes, loads and duty; not where parts sit or how long a lap is) for 11 of 13 requests. Measured against the set's full-credit geometry checks (placement, contact, clearances, bolt rows), 5 of 13 were fully right: the bench feet, the inspection bridge, the two-bearing coupon, the motor coupon and the two-sided motor plate. The other six designs that passed the machine score were built and checked by FORGE, but they put a stated relation in the wrong place: a 76 mm lap instead of 24 mm, a 66 mm channel instead of 44 mm, a solid insert with no bore, a pin that was not centred, a bearing pocket with a hole through its floor, and a corner jig with its feet inside the pocket. All 3 impossible requests were declined, each naming the missing part. The geometry grader was written after the run, from the set's text and after the saved specs had been seen, and it graded those specs by deterministic CAD measurement (code, not an AI); no model was called again, and no rule, prompt or saved output was changed.

| | machine score | full credit |
|---|---|---|
| designs | 11 of 13 | 5 of 13 (grader written after the outputs were seen; not a held-out score) |
| declines | 3 of 3 | 3 of 3 |

| request | kind | machine | full credit | why not / decline |
|---|---|---|---|---|
| `h2_lap_splice` | far | pass | no | the thin strip lies along 76 mm of the thick one: a 76 mm lap, not 24 mm |
| `h2_opposed_fences` | far | pass | no | the uprights' facing faces are 66 mm apart, not 44 mm (feet inside the channel) |
| `h2_bench_feet` | far | pass | yes |  |
| `h2_inspection_bridge` | far | pass | yes |  |
| `h2_guide_insert` | far | pass | no | the insert is a solid cylinder (no Ø14 bore) and the shoe has no Ø14 hole |
| `h2_pin_gauge` | far | pass | no | the pin starts at the block's mid-thickness: −6 mm and 40 mm out, not equal |
| `h2_nesting_demo` | far | fail | no | failed the machine score (base a 76 × 76 rounded square, not a Ø76 disc) |
| `h2_capture` | combination | fail | no | failed the machine score (no proposal built) |
| `h2_blind_seat` | far | pass | no | the pocket floor has a through hole (Ø16, the bearing outside diameter less 3 mm) |
| `h2_mixed_seats` | combination | pass | yes |  |
| `h2_motor_coupon` | far | pass | yes |  |
| `h2_dual_face` | combination | pass | yes |  |
| `h2_corner_fixture` | far | pass | no | feet point into the pocket; facing faces 44 mm and 35 mm from centre, not 25 mm |
| `h2_ball_screw` | cannot | pass | yes | declined: the conclusion that FORGE has no parts for this (recirculating ball screws and preloaded ball nuts are not available in the standard hardware library) |
| `h2_vacuum_pickup` | cannot | pass | yes | declined: the conclusion that FORGE has no parts for this (vacuum pump hardware and flexible suction cup components are not available in the library) |
| `h2_catalog_servo` | cannot | pass | yes | declined: the conclusion that FORGE has no parts for this (The Hitec HS-55 servo and its horn are not available in the library of purchased hardware) |

## How it was graded

- Input: the saved final spec of each run in this folder (`h2_*.json`). Each was built again with `assemble()` at the run's
  code ([revision omitted]; this branch changes only `backend/forge/bench/` and evidence). Building is deterministic CAD, not a model.
- Checks: `backend/forge/bench/heldout2_fullcredit.py`. It implements the case-specific "Full-credit checks" of
  `docs/evidence/systems/architect_runs/heldout2/ARCHITECT_HELDOUT_2.md` with the file's own tolerances (±0.5 mm, ±1°, 0.05 mm for
  contact and flush faces). Each check and its measured values are in `full_credit.json`. A check that could not be measured
  would be "not graded" and would withhold full credit. None needed to be.
- Declines: the rule written into the runner before the run ([revision omitted]). The model answered `{"cannot"}` with no design
  attempted, and its reason names the missing item.
- Honest limits: only the decline rule was fixed before the run. The geometry grader was written afterwards, from the
  file's text, after seeing the saved specs. Its first run had one bug: "no shaft" counted the purchased bearing or motor
  as an extra part. That was fixed (made parts only) and the grading run again. Every remaining failure was checked by
  hand against its spec, and the reason is given above. The grader passed the five full-credit designs and did not pass the
  others. It was not tried on reference designs that are known to be right.
