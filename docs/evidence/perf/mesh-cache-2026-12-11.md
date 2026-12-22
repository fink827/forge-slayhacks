# Mesh cache: is meshing a real share of an analysis? (2026-12-11)

**Verdict: no. Meshing is 4–18 % of an analysis (gripper fingers 4 %), the solve is the rest. No cache was built; this file is the whole change.**

## Method
`fea._mesh` and `fea._analyse_mesh` were wrapped with timers (script kept outside the repo; the timing is wall-clock inside one process, `.venv` Python, base [revision omitted]). Each case was run twice in the same process; mesh time is the sum of every gmsh call the analysis made (`mesh_calls`; the bracket's `_mesh_for` search meshes twice), solve time is `_analyse_mesh`. Parts: `suggest()` presets at 200 N; gripper finger = `systems.strength.check(assemble(examples.gripper()), pid)`.

Machine: 8-core Mac, shared with other sessions. `uptime` before the run: load averages 13.16 (1 min) / 5.47 (5 min) / 3.25 (15 min). The 5-min figure was under the 10 limit; the 1-min spike means absolute seconds are noisy, but run 1 and run 2 agree within about 10 %.

## Timings (seconds)
| case | total | mesh | mesh calls | solve | mesh share |
|---|---|---|---|---|---|
| bracket, coarse #1 | 3.12 | 0.40 | 2 | 2.08 | 13 % |
| bracket, coarse #2 | 2.22 | 0.36 | 2 | 1.85 | 16 % |
| bracket, normal #1 | 5.03 | 0.38 | 2 | 4.64 | 8 % |
| bracket, normal #2 | 4.85 | 0.42 | 2 | 4.42 | 9 % |
| mounting plate, normal #1 | 6.59 | 0.36 | 1 | 6.22 | 6 % |
| mounting plate, normal #2 | 5.86 | 0.42 | 1 | 5.44 | 7 % |
| bearing housing, normal #1 | 5.33 | 0.30 | 1 | 5.03 | 6 % |
| bearing housing, normal #2 | 5.15 | 0.29 | 1 | 4.86 | 6 % |
| gripper finger A #1 | 5.78 | 0.21 | 1 | 5.41 | 4 % |
| gripper finger A #2 | 5.36 | 0.24 | 1 | 4.95 | 5 % |
| gripper finger B #1 | 4.74 | 0.21 | 1 | 4.37 | 4 % |
| gripper finger B #2 | 4.73 | 0.21 | 1 | 4.38 | 4 % |

Results were identical between run 1 and run 2 for every case (safety factor, max von Mises, max displacement equal to all printed digits), e.g. finger A safety factor 4.725518239368281, finger B 4.856617218954455.

## Why this stops here
- Best case for a cache (a repeat of the same shape and quality) saves 0.2–0.4 s of 2–6 s locally. The 33 s live gripper-finger check on 2 vCPU is the solve; scaling the 4 % share gives roughly 1–2 s, and only on a repeat of the identical shape.
- A repeat of the identical design, supports, load and quality inside a sizing search is already replayed whole by `search_scope()`, so a mesh cache would add nothing there.
- A cache has a cost: gmsh state is process-global and `_mesh` is not locked, so a cache would need its own concurrency design to be safe for 0.3 s.

Faster live checks need to come from the solve (`_solver` hierarchy, `solver-speed` session), not the mesh.
