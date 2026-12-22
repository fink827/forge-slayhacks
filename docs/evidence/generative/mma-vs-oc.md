# OC against MMA on the MBB beam

Written by `backend/scripts/topopt_bench.py --mma`. The same 72×12×24 MBB beam (20,736 voxels, 30 % volume, filter radius 1.5 voxels, β = 1→2→4→8, the same iteration caps); only the design update differs. OC enforces the volume on the projected densities exactly in every iteration; MMA enforces a convex approximation of it, so its volume approaches the target instead.

| | Optimality criteria (default) | Method of moving asymptotes |
|---|---|---|
| Final compliance | 2.8045 | 2.7616 |
| … relative to the same material spread uniformly | 0.0649 | 0.0639 |
| Final volume fraction (target 0.3) | 0.30000 | 0.30000 |
| Iterations | 99 (converged) | 86 (converged) |
| Run time | 43.0 s | 40.9 s |
| Grey level (0 = black and white) | 0.029 | 0.027 |
| Mirror-symmetry error of the density | 8.4e-05 | 8.6e-05 |

OC stays the default: it meets the volume exactly at every step, which the mass target shown in the UI relies on. MMA is available as `Problem(update="mma")`.
