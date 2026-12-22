# Everyday objects: the hand estimates, checked (2026-12-16)

FORGE's everyday-object recipes (`backend/forge/everyday.py`) put hand estimates in their replies: bending stress in a
hook per kilogram, the strap chosen for a stated load, and the push that tips a stand. This page records an independent
check of those numbers and what was corrected. Everything here is calculation. Nothing was printed or tested.

## Method

1. Each estimate was derived again from statics and beam theory, from the recipe's sizes alone
   (`backend/scripts/everyday_checks.py`, the functions under "by hand"), and compared with the code: formula, section,
   lever arm, units, material value, direction.
2. Tipping was recomputed from the mass and centre of mass of the solid the CAD kernel builds, at the default sizes and
   at awkward ones.
3. FORGE's linear-static finite-element analysis (`fea.run_fea`) was run on every load-bearing recipe with the supports
   and load that `fea.suggest` proposes, with 5 kg (49.05 N), on the normal mesh and, for the hooks, the fine mesh. The
   app's verdict on "will it hold 5 kg?" (`fea.verdict`) was read from the same runs.

To repeat it, from `backend/` with the project's Python environment:

    python scripts/everyday_checks.py tipping
    python scripts/everyday_checks.py fea
    python -m pytest -q tests/test_everyday_physics.py

The first two print one JSON object per case. The finite-element part takes several minutes. Mesh sizes are FORGE's
own "normal" and "fine"; a different gmsh version can move the figures in the last digit or two.

## What the finite-element figures are

"FE" below is the highest von Mises stress away from supports and sharp corners (`smooth_von_mises_mpa`). The peak
stress of every hook run sits on a support, which the analysis holds perfectly rigid; linear elasticity has no reliable
value there and it keeps rising with a finer mesh (wall hook, default: 9.8 MPa normal, 13.0 MPa fine), so it is listed
but not compared. The verdict's safety factor is FORGE's own: by default the listed strength over the 99th-percentile
stress.

## Hooks: estimate against finite elements, 5 kg at the middle of the reach, PLA

Sizes in mm, stresses in MPa. "Estimate" is what the reply now gives, scaled to 5 kg. "Difference" is FE (fine mesh
where run, else normal) against the estimate.

| Recipe | Size | Estimate | Its parts, by hand | FE normal / fine | Peak normal / fine | Difference | Verdict for 5 kg (factor) |
|---|---|---|---|---|---|---|---|
| Wall hook | default: 25 wide, 5 thick, reach 38 | 10.15 | straight strap 8.95 × bend factor 1.13 | 8.39 / 9.05 | 9.79 / 12.97 | −11 % | holds with margin (8.2) |
| Wall hook | 14 wide, 12 thick, reach 38 | 4.46 | 2.77 × 1.61 | 4.36 / 4.51 | 5.70 / 6.75 | +1 % | holds with margin (23.8) |
| Wall hook | 14 wide, 3 thick, reach 120 | 157.57 | 140.14 × 1.12 | 134.93 / 146.55 | 149.56 / 168.79 | −7 % | likely to fail (0.3) |
| Wall hook | as sized for 20 kg: 25 wide, 10 thick | 2.88 | 2.24 × 1.29 | 2.56 / 2.77 | 3.54 / 4.62 | −4 % | holds with margin (30.4) |
| Desk hook | default: 25 wide, 5 thick, reach 45 | 26.13 | beside the screw hole 26.13; whole section there 21.43; bend 19.50 | 17.92 / 21.02 | 59.56 / 64.23 | −20 % | holds with margin (3.9) |
| Desk hook | 14 wide, 12 thick, reach 45 | 9.14 | 9.14; 6.20; bend 7.87 | – / 7.19 | – / 16.86 | −21 % | holds with margin (11.3) |
| Desk hook | as sized for 8 kg: 25 wide, 9.5 thick | 7.40 | 7.40; 6.07; bend 6.21 | – / 6.74 | – / 22.03 | −9 % | holds with margin (12.5) |
| Desk hook | 14 wide, 3 thick, reach 120, drop 60 | 268.48 | 268.48; 182.19; bend 181.21 | 168.74 / – | 341.26 / – | −37 % | likely to fail (0.3) |

Reading it:

- **Wall hook.** The stress is highest in the bend below the back. With the curved-beam factor the estimate is within
  11 % of the run at every size, and on the safe side or level. Without it (the reply before this check) the thick,
  narrow strap read 2.77 MPa where the run gives 4.51: 63 % over the estimate.
- **Desk hook.** The run holds the two screw holes, so the stress at the hole's edge is on a support and is left out of
  "FE". Next to the hole the run agrees with the whole section's 6·F·a / (w·t²) (21.02 against 21.43 at the default,
  fine mesh). The estimate uses only the width beside the hole so the run is 9 to 37 % below it. It is a nominal
  net-section stress; the concentration at the hole's edge is in neither figure.
- **Mesh.** Normal to fine moves "FE" by 3 to 9 % on the wall hook and 17 % on the default desk hook. No verdict changes
  with the mesh in these runs.

## Other load-bearing parts, 5 kg, normal mesh

No reply gives a stress for these; the by-hand range is a plausibility check on the run.

| Recipe | Size | By hand | FE | Peak | Verdict for 5 kg (factor) | Supports and load FORGE suggests |
|---|---|---|---|---|---|---|
| Drawer handle | default: screws 96 apart, bar 12 × 10 | 1.96 (ends built in) to 2.94 (ends free to turn) | 2.92 | 2.95 | holds with margin (34.5) | held at its two feet; pull on the underside of the bar |
| Drawer handle | screws 320 apart | 6.54 to 9.81 | 10.69 | 10.69 | holds with margin (11.4) | same |
| Drawer handle | 200 apart, bar 8 × 8, 60 high | 9.58 to 14.37 | 14.97 | 14.97 | holds with margin (8.3) | same |
| Cup holder | default: 85 inside, 70 high, wall 3 | floor as a round plate: 1.30 to 2.19 | 0.89 | 2.45 | holds with margin (59.4) | back face held; load on the cup's floor |
| Cup holder | 130 inside, 150 high, wall 2 | 1.30 to 2.19 | 0.32 | 1.55 | holds with margin (105.3) | same |
| Cup holder | 50 inside, 40 high | 1.30 to 2.19 | 1.14 | 3.11 | holds with margin (47.6) | same |
| Headphone stand | default: 240 high, post 24 | – | 0.57 | 1.07 | holds with margin (95.0) | stands on its bottom; load on the top of one rail |
| Headphone stand | 300 high, post 16, top 140, band 90 | – | 3.92 | 4.13 | holds with margin (16.9) | same |
| Phone stand | default | – | 0.97 | 4.85 | holds with margin (57.6) | stands on its base; load square on the back |
| Phone stand | tablet sizes, 2.4 thick | – | 3.27 | 9.11 | holds with margin (22.4) | same |
| Furniture foot | 40 across, 20 high | – | 0.06 | 0.19 | holds with margin (713.3) | stands on its bottom; load on its top |

The handle's run is at or just above the "ends free to turn" bound (up to 9 % over at the longest): the legs flex, and
the bar is the weakest place. The cup holder's floor is stiffer than a flat plate because the wall and the back plate
hold it.

## Tipping, against the CAD solid

Mass and centre of mass from the kernel's solid; the device a uniform slab leaning in the corner between base and
back; moments about the rear edge of the base (phone stand) or one edge of the square base (headphone stand).

| Recipe | Size and load | Mass, CAD / code (g) | Push that tips it, CAD / code (N) | Push that slides it at friction 0.2 / 0.4 (N) |
|---|---|---|---|---|
| Phone stand | default, 160 mm 230 g phone | 90.36 / 90.52 | 1.880 / 1.881 | 0.76 / 1.71 |
| Phone stand | tablet default, 250 mm 500 g | 252.92 / 253.11 | 2.857 / 2.858 | 1.80 / 4.01 |
| Phone stand | 150 high at 80°, base 60 deep, 2.4 thick, phone | 54.15 / 54.24 | 0.619 / 0.620 | 0.59 / 1.22 |
| Phone stand | tablet, 250 high at 60°, base 230 deep | 495.84 / 496.03 | 9.130 / 9.132 | 2.55 / 5.87 |
| Phone stand | 40 wide, 2.4 thick, 2 kg device | 40.65 / 40.74 | 12.692 / 12.692 | 4.87 / 10.86 |
| Phone stand | base 300 deep at 45°, phone | 188.83 / 188.98 | none: the push's line passes inside the rear edge (arm −36.6 mm) | 1.45 / 3.87 |
| Headphone stand | default, 300 g | 364.19 / 364.19 | 1.900 / 1.900 | 1.30 / 2.61 |
| Headphone stand | 300 high, top 140, band 90, post 16, 2 kg | 757.46 / 757.46 | 6.312 / 6.312 | 5.41 / 10.82 |
| Headphone stand | 150 high, base 220, post 50, 300 g | 815.37 / 815.37 | 8.024 / 8.024 | 2.19 / 4.38 |
| Headphone stand | 300 high on an 80 base, top 30 | refused by FORGE: under 1 N would tip it | | |

The tipping formulas are right: the closed forms agree with the CAD solid within 0.2 % in mass and 0.1 % in the push.
On a smooth table most of these stands slide before they tip. The replies did not say so; they now do.

## What was right

- Both tipping calculations (lever arms, direction of the push, mass, centre of mass, units).
- The hooks' lever arms and the moment at the first screw of the desk hook (the plate is pressed on the desk behind the
  screw, so the moment does peak there).
- The strength value used, the material's listed tensile strength, and the caution that printed layers are weaker.

## What was corrected

1. **Desk hook, screw hole.** The stress at the first screw was worked on the full width although a hole is drilled
   there. It now uses the width beside the hole, σ = 6·F·a / ((w − d)·t²), for the stress shown, the strap chosen for a
   load and the refusal below a factor of 2. Example: 16 kg on a 25 × 8.5 mm strap read a factor of 2.1 and was built;
   it is 1.7 and is refused.
2. **Bends.** The inside of a bend is stressed more than a straight strap. The wall hook's estimate now carries the
   curved-beam factor (Winkler–Bach, rectangular section: 1.13 for the default strap, up to 1.6 for a 12 mm strap), and
   the desk hook is judged in its bend when that is worse than at the screw. A wall hook for 20 kg was given an 8.5 mm
   strap for a factor of 4; with the bend that strap has 3.2, and 10 mm is now chosen.
3. **Where the load is.** The replies now say the load is taken at the middle of the reach. Hung at the tip it bends
   the default wall hook 1.87 times as much and the default desk hook 1.44 times as much at the judged section.
4. **Desk hook's strength check.** `fea.suggest` held the whole top of the plate rigid, as if glued to the desk, so
   nothing bent at the screw. It now holds the two screw holes. On the default hook with 5 kg (fine mesh) the stress away
   from supports goes from 14.42 to 21.02 MPa and the verdict's factor from 4.7 to 3.9.
5. **Knob.** A round shaft's set screw was drilled at the middle of the stem even where the shaft hole did not reach
   that far. It is now drilled in the part of the stem the shaft is in, and a shaft hole under 6 mm deep is refused.
6. **Screws.** A screw size is named only for a hole that takes it (4.3 to 4.8 mm for a 4 mm screw, ISO 273; a
   tap-drill size for the handle).
7. **Wording.** A stand that a push on the screen cannot tip back said "inf N"; it now says why there is no such push.
   Tipping notes add "unless it slides first (friction is not calculated)".

## Limits and open points

- Linear static analysis of an isotropic material. A printed part is weaker across its layers, and PLA creeps under a
  load that stays on. Nothing was printed or tested.
- Screws, their pull-out, and the wall or desk are not checked. The hooks' supports are rigid in the run; real screws
  and wood give.
- The stress concentration at the desk hook's screw hole is not in the estimate, and the run cannot give it because the
  hole is a support there.
- The app's verdict and the beam estimate can disagree. For the default desk hook and 5 kg the verdict says "holds with
  margin" (factor 3.9, from the 99th-percentile stress of 12.91 MPa) while the beam estimate gives 50 / 26.13 = 1.9 and
  FORGE would choose a thicker strap for that load. The verdict rule was not changed here.
- The wall hook's back is held rigid over its whole face. Its screw holes are above the judged section and were not
  analysed as a section of their own.
- The headphone stand's suggested load sits on one rail, not on the top between the rails where a headband lies. That
  bends the post more than real use does, so it errs on the safe side.
- The desk hook's load is spread over the flat of the arm, centred at the middle of the reach; a load at the tip was
  worked by hand only.
