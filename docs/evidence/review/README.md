# Design review: evidence

Regenerate with `cd backend && .venv/bin/python scripts/review_evidence.py` (about 7 min on the development Mac with 17.5 load average; numbers below are from that run; `results.json` has the summary, every scenario's checks before and after, and the parameters of any design that showed a problem).

The design review (`backend/forge/review.py`) is deterministic engineering code: a table of which dimension cures which check, and a search for the smallest change that passes. It is not AI. A fix is kept only if, on the rebuilt part, its check reads as promised and no other check is worse than before.

The remedy tables name 87 ways to cure 54 checks across 16 part types (56 of them change how the part fits others and are decisions), plus two rules for measured checks on any part type: a thinnest measured wall that equals a thickness parameter, and a round feature under Ø2 mm.

## Scenarios

| Design | Warnings and failures before | Fixes kept by “fix all” | After | Left |
|---|---|---|---|---|
| Wheel as first built (centred web) | 1 | Web position center → flush | 0 | nothing |
| Wheel with an 11 mm bore and a 1.5 mm web | 3 | Hub diameter 14 → 15.1 mm; Web thickness 1.5 → 2 mm; Web position center → flush | 0 | nothing |
| Enclosure with 1.2 mm walls and a 1 mm floor | 3 | Wall thickness 1.2 → 1.6 mm; Floor thickness 1 → 1.2 mm | 0 | nothing |
| Bracket 1.5 mm thick with a sharp inside corner | 2 | Thickness 1.5 → 2 mm; Inner bend radius 0 → 1 mm | 0 | nothing |
| Shaft coupler as first built | 1 | Length 25 → 25.2 mm | 0 | nothing |
| Bearing housing with a 2 mm wall and no lip | 2 | Radial wall 2 → 3 mm; Lip thickness 0 → 1.5 mm | 0 | nothing |
| Snap-fit clip with a sharp root | 2 | Root fillet 0 → 1 mm | 1 | wall_raycast (no automatic fix) |
| Mounting plate 1.5 mm thick | 1 | Thickness 1.5 → 2 mm | 0 | nothing |
| Motor mount with a 5 mm motor screw | 1 | Motor screw length: the ISO 4762 length that fits this plate | 0 | nothing |
| Sheet-metal bracket with a 1 mm inside radius | 1 | Inside bend radius 1 → 2 mm | 0 | nothing |
| Standoff as first built | 1 | none | 1 | engagement (your decision); taken one at a time, kept: Length 10 → 10.2 mm, Hole depth 4 → 4.5 mm |
| Timing pulley as first built (GT2, 20 teeth) | 3 | none | 3 | land (no automatic fix), wall_raycast (no automatic fix), orientation (your decision); taken one at a time, kept: Flanges on → off |
| Bearing housing with a 0.9 mm lip | 1 | Lip thickness 0.9 → 1.2 mm | 0 | nothing |
| Bracket with a 0.9 mm gusset | 1 | Gusset thickness 0.9 → 1.2 mm | 0 | nothing |

## Sweep

Seed 20261201: 30 random parameter sets near the defaults for each of 16 part types (480 drawn; the threaded fastener and helical-thread standoffs are left out, see the script). 225 were valid designs, 225 built, and 148 of those had at least one warning or failure (263 in all).

| | |
|---|---|
| Fixes kept by “fix all” | 63 (19 of them for measured checks) |
| Fixes tried and not kept (the rebuilt part did not pass, or another check got worse) | 4 |
| Checks that went from warn/fail to pass | 75 |
| Warnings and failures before → after “fix all” | 263 → 188 |
| Designs with none left after “fix all” | 27 of 148 |
| Left because the fix needs a decision | 80 |
| Left with a fix that “fix all” tried and did not keep | 4 |
| Left with no automatic fix | 104 |
| **Kept fixes whose check does not pass on the rebuilt part** | **0** |
| **Designs with any check worse after “fix all”** | **0** |
| Those decisions, each taken on its own afterwards | 80: 68 kept, 12 not kept |
| Decisions kept whose check does not pass, or with an unannounced check worse | 0, 0 |
| Crashes | 0 |
| Time for “fix all” on one design (median, longest) | 2.12 s, 11.91 s |

Per part type:

| Part type | Valid | With issues | Issues before → after | Fixes kept | Not kept | Decisions tried → kept |
|---|---|---|---|---|---|---|
| wheel | 6 | 3 | 4 → 1 | 3 | 0 | 1 → 1 |
| bracket | 7 | 1 | 1 → 1 | 0 | 0 | 1 → 1 |
| enclosure | 17 | 11 | 19 → 10 | 6 | 0 | 3 → 1 |
| spur_gear | 15 | 3 | 3 → 3 | 0 | 0 | 0 → 0 |
| shaft_coupler | 10 | 5 | 8 → 3 | 4 | 0 | 3 → 2 |
| mounting_plate | 8 | 3 | 4 → 4 | 0 | 0 | 4 → 4 |
| gear_pair | 16 | 6 | 8 → 8 | 0 | 0 | 2 → 2 |
| timing_pulley | 22 | 22 | 56 → 46 | 10 | 3 | 21 → 19 |
| belt_drive | 21 | 21 | 49 → 49 | 0 | 0 | 6 → 4 |
| bearing_housing | 15 | 11 | 15 → 4 | 11 | 1 | 1 → 1 |
| motor_mount | 8 | 3 | 3 → 0 | 3 | 0 | 0 → 0 |
| sheet_metal_bracket | 19 | 13 | 17 → 8 | 9 | 0 | 7 → 6 |
| snap_fit | 26 | 23 | 43 → 25 | 12 | 0 | 11 → 11 |
| hinge | 16 | 16 | 22 → 22 | 0 | 0 | 17 → 14 |
| standoff | 9 | 7 | 11 → 4 | 5 | 0 | 3 → 2 |
| custom | 10 | 0 | 0 → 0 | 0 | 0 | 0 → 0 |

Fixes that were tried and not kept, by check and by what the rebuilt part said:

- `hinge.knuckle_bearing (decision): worse` × 3
- `enclosure.min_radius (decision): warn` × 2
- `timing_pulley.min_radius (decision): warn` × 2
- `shaft_coupler.min_radius (decision): warn` × 1
- `timing_pulley.wall_raycast: fail` × 1
- `timing_pulley.hub_wall: worse` × 1
- `timing_pulley.wall_raycast: warn` × 1
- `belt_drive.teeth_mesh (decision): worse` × 1
- `belt_drive.small (decision): worse` × 1
- `bearing_housing.wall_raycast: warn` × 1
- `sheet_metal_bracket.hole_bend_end (decision): worse` × 1
- `standoff.wall_raycast (decision): warn` × 1

What was left after “fix all”, by check (the ten most frequent):

- `belt_drive.orientation (none)` × 21
- `hinge.knuckle_bearing (decision)` × 15
- `belt_drive.wall_raycast (none)` × 13
- `timing_pulley.orientation (decision)` × 12
- `timing_pulley.wall_raycast (none)` × 11
- `snap_fit.snap_strain (decision)` × 11
- `snap_fit.wall_raycast (none)` × 10
- `belt_drive.min_radius (none)` × 9
- `enclosure.min_radius (none)` × 7
- `timing_pulley.min_radius (none)` × 7

## Limits

- One dimension per fix (the standoff's hole depth takes the length with it when a web must stay). A check that needs two dimensions changed together is reported as having no automatic fix.
- The search assumes a check gets better steadily as its dimension moves; the result is still confirmed by the check itself, so a wrong assumption costs a missed fix, never a wrong one.
- “Fix all” never changes a dimension that other parts depend on (bores, tooth counts, outside sizes, hole positions): those are offered as decisions.
- The checks are design-for-printing and rule-of-thumb checks. Passing them is not a strength guarantee; the FEA tab answers load questions.
