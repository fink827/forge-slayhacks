# Generative design: is the iteration cap the right place to stop?

Produced by `backend/scripts/convergence_evidence.py`; every number is copied from `convergence.json`.

A generative run ends when the largest density change of an iteration falls below 0.01, or after 105 iterations. The demo runs end at the cap. Here each one is run twice through the whole pipeline: as the app runs it, and with the last stage allowed to continue until that tolerance is met (300 iterations at most). "Settled" is what the app reports for a capped run: over the last 10 iterations the compliance changed by less than 0.5 % and fewer than 0.5 % of the voxels changed by more than 0.01 in any one of them.

| Demo | Stopped at the cap | Run on | Verified mass | Verified safety factor (p99) | Verified max deflection | Optimiser time |
|---|---|---|---|---|---|---|
| L-bracket, free to grow in its bounding box (98,838 voxels) | 105 iterations; settled: no (compliance 0.71 % over the last 10, at most 438 voxels = 0.44 % moving) | 300 iterations, tolerance still not met | 6.65 g → 6.65 g (+0.09 %) | 21.60 → 23.65 (+9.48 %) | 0.05454 mm → 0.05008 mm (-8.18 %) | 515 s → 911 s |
| L-bracket, material removed from the part only (71,680 voxels) | 102 iterations; settled: yes (compliance 0.08 % over the last 10, at most 230 voxels = 0.32 % moving) | 158 iterations, tolerance met | 6.43 g → 6.44 g (+0.21 %) | 3.79 → 3.77 (-0.44 %) | 1.404 mm → 1.402 mm (-0.16 %) | 183 s → 356 s |
| L-bracket, load on the tip, bounding box (98,838 voxels) | 105 iterations; settled: yes (compliance 0.29 % over the last 10, at most 249 voxels = 0.25 % moving) | 300 iterations, tolerance still not met | 6.65 g → 6.65 g (-0.06 %) | 14.97 → 14.85 (-0.83 %) | 0.08138 mm → 0.078 mm (-4.16 %) | 357 s → 671 s |
| NEMA 17 motor-mount plate (127,764 voxels) | 105 iterations; settled: yes (compliance 0.05 % over the last 10, at most 531 voxels = 0.42 % moving) | 225 iterations, tolerance met | 13.36 g → 13.35 g (-0.06 %) | 114.45 → 115.67 (+1.07 %) | 0.004728 mm → 0.004496 mm (-4.91 %) | 263 s → 814 s |

Compliance in the optimiser's own model, cap → run on: L-bracket, free to grow in its bounding box: -4.25 %; L-bracket, material removed from the part only: -0.18 %; L-bracket, load on the tip, bounding box: -2.10 %; NEMA 17 motor-mount plate: -0.19 %.

MBB beam, 120×20×40: 100 iterations at the cap (settled: yes; compliance 0.02 % over the last 10, at most 20 voxels moving), 150 when run on (tolerance met); compliance 1.675 → 1.674 (-0.05 %); 342 s → 393 s.

Resolution: high; verification mesh: fine. Machine: macOS-15.6.1-arm64-arm-64bit-Mach-O, 8 cores, Python 3.14.3; commit `[revision omitted]`; written 2026-11-29 23:19. Times are from runs made one after another on a machine that was also doing other work: read them as rough.
