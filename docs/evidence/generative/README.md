# Generative design: evidence

Produced by `backend/scripts/generative_evidence.py`; every number below is copied from `results.json`, which that script wrote from real runs on the machine named at the bottom. Nothing here is hand-edited.

## Textbook MBB beam (solver validation)

Unit modulus, ν = 0.3, unit load: a line load across the width at the top centre; both bottom end edges held vertically and across the width, free to slide along the beam (one node held in x). Volume fraction 0.3, filter radius 1.5 voxels, p = 3, β = 1→2→4→8.

![MBB beam](mbb.png)

| | |
|---|---|
| Grid | 120×20×40 = 96,000 voxels, 312,540 dofs |
| Run | 100 iterations, 139.7 s (mg-cg), stopped at the iteration cap |
| Compliance | 1.675 — 0.061 × the same material spread uniformly, 2.26 × the solid beam |
| Volume fraction | 0.3000 (target 0.3) |
| Mirror symmetry of the density | 1.6e-03 along the beam, 1.5e-03 across it |
| Grey level | 0.018 (0 = black and white) |
| Reconstructed mesh | 187,312 triangles, watertight: True, volume +0.05 % vs voxels |

## L-bracket, free to grow in its bounding box

Bolted to a wall through its two upright holes (fully fixed bore walls); 49.05 N (5 kg) pushing down on the whole shelf. PLA.

Target: 60 % of the original mass; design space: bounding box; minimum member 2.0 mm; 98,838 voxels of 0.80 mm.

![L-bracket, free to grow in its bounding box](bracket_box.png)

| | Original part | Generated |
|---|---|---|
| Mass | 11.08 g | **6.65 g (−40.0 %)** |
| Safety factor (p99 von Mises vs 50 MPa) | 5.34 | **21.60** |
| von Mises, 99th percentile | 9.36 MPa | 2.31 MPa |
| von Mises, peak | 37.6 MPa | 19.8 MPa |
| Max deflection | 1.215 mm | 0.05454 mm |
| Stiffness (same load, max deflection) | 1 | **× 22.3** |

- Verification: independent FEA: gmsh tetrahedra, 10-node quadratic elements; 32,759 elements, 177,705 dofs; reactions balance the load to 2e-13; mapped load area 83 % and fixed area 95 % of the originals.
- The optimiser's own voxel model predicted a max deflection of 0.06208 mm (-12.1 % in the independent FEA).
- Mesh: 82,244 triangles, watertight, 1 shell, volume +0.05 % vs the voxels, thinnest wall 1.29 mm (ray cast), 4 exact bores.
- Run: 105 iterations (iteration cap); 201 s optimise + 3 s mesh + 56 s verify = 260 s.
- Note: The optimiser stopped at its iteration cap (105); the design was still changing slightly (largest density change 0.048).
- Note: New material covers 17 % of a loaded face; the full load is applied to the rest of that face.

Files: `bracket_box.png`, `bracket_box.3mf`, `bracket_box.stl`

## L-bracket, material removed from the part only

Bolted to a wall through its two upright holes (fully fixed bore walls); 49.05 N (5 kg) pushing down on the whole shelf. PLA.

Target: 60 % of the original mass; design space: the part itself; minimum member 2.0 mm; 71,680 voxels of 0.50 mm.

![L-bracket, material removed from the part only](bracket_part.png)

| | Original part | Generated |
|---|---|---|
| Mass | 11.08 g | **6.43 g (−42.0 %)** |
| Safety factor (p99 von Mises vs 50 MPa) | 5.34 | **3.79** |
| von Mises, 99th percentile | 9.36 MPa | 13.20 MPa |
| von Mises, peak | 37.6 MPa | 96.0 MPa |
| Max deflection | 1.215 mm | 1.404 mm |
| Stiffness (same load, max deflection) | 1 | **× 0.865** |

- Verification: independent FEA: gmsh tetrahedra, 10-node quadratic elements; 46,308 elements, 230,307 dofs; reactions balance the load to 6e-12; mapped load area 99 % and fixed area 48 % of the originals.
- The optimiser's own voxel model predicted a max deflection of 1.437 mm (-2.3 % in the independent FEA).
- Mesh: 130,140 triangles, watertight, 1 shell, volume -0.15 % vs the voxels, thinnest wall 0.80 mm (ray cast), 3 exact bores.
- Run: 102 iterations (iteration cap); 176 s optimise + 10 s mesh + 36 s verify = 223 s.
- Note: 1 unconnected piece of the optimised design (0.20 g) carried no load and was removed.
- Note: 1 of the part's 4 holes is no longer in the design: the optimiser left the material around it unconnected. Raise the mass target if that hole is needed.
- Note: The optimiser ran its full 102 iterations. The design had settled by then: over the last 10 iterations the stiffness measure (compliance) changed by 0.08 % and at most 230 of 71,680 voxels (0.32 %) were still changing by more than 0.01 per iteration (largest change in the last one: 0.033).

Files: `bracket_part.png`, `bracket_part.3mf`, `bracket_part.stl` (the STL is over 5 MB: where it is not in this repository, the 3MF holds the same mesh)

## L-bracket, load on the tip, bounding box

Bolted to a wall through its two upright holes (fully fixed bore walls); 49.05 N (5 kg) pulling down on the end face of the shelf (the tip). PLA.

Target: 60 % of the original mass; design space: bounding box; minimum member 2.0 mm; 98,838 voxels of 0.80 mm.

![L-bracket, load on the tip, bounding box](bracket_tip.png)

| | Original part | Generated |
|---|---|---|
| Mass | 11.08 g | **6.65 g (−39.9 %)** |
| Safety factor (p99 von Mises vs 50 MPa) | 2.93 | **14.97** |
| von Mises, 99th percentile | 17.05 MPa | 3.34 MPa |
| von Mises, peak | 67.1 MPa | 55.6 MPa |
| Max deflection | 2.551 mm | 0.08138 mm |
| Stiffness (same load, max deflection) | 1 | **× 31.3** |

- Verification: independent FEA: gmsh tetrahedra, 10-node quadratic elements; 35,013 elements, 189,267 dofs; reactions balance the load to 5e-13; mapped load area 94 % and fixed area 96 % of the originals.
- The optimiser's own voxel model predicted a max deflection of 0.08949 mm (-9.1 % in the independent FEA).
- Mesh: 83,156 triangles, watertight, 1 shell, volume +0.13 % vs the voxels, thinnest wall 1.10 mm (ray cast), 4 exact bores.
- Run: 105 iterations (iteration cap); 387 s optimise + 3 s mesh + 54 s verify = 445 s.
- Note: The optimiser ran its full 105 iterations. The design had settled by then: over the last 10 iterations the stiffness measure (compliance) changed by 0.29 % and at most 249 of 98,838 voxels (0.25 %) were still changing by more than 0.01 per iteration (largest change in the last one: 0.038).

Files: `bracket_tip.png`, `bracket_tip.3mf`, `bracket_tip.stl`

## NEMA 17 motor-mount plate

80 × 60 × 5 mm plate, 22 mm pilot hole and a 31 mm NEMA 17 pattern. Bolted at its four M4 corner holes; on the four M3 motor holes a 60 N side load in the plate's plane (belt tension) plus the motor's 3.5 N weight normal to the plate. PLA.

Target: 50 % of the original mass; design space: the part itself; minimum member 2.0 mm; 127,764 voxels of 0.55 mm.

![NEMA 17 motor-mount plate](plate.png)

| | Original part | Generated |
|---|---|---|
| Mass | 26.73 g | **13.36 g (−50.0 %)** |
| Safety factor (p99 von Mises vs 50 MPa) | 144.40 | **114.45** |
| von Mises, 99th percentile | 0.35 MPa | 0.44 MPa |
| von Mises, peak | 0.9 MPa | 1.5 MPa |
| Max deflection | 0.003317 mm | 0.004728 mm |
| Stiffness (same load, max deflection) | 1 | **× 0.702** |

- Verification: independent FEA: gmsh tetrahedra, 10-node quadratic elements; 37,978 elements, 203,049 dofs; reactions balance the load to 2e-13; mapped load area 97 % and fixed area 96 % of the originals.
- The optimiser's own voxel model predicted a max deflection of 0.004524 mm (+4.5 % in the independent FEA).
- Mesh: 245,916 triangles, watertight, 1 shell, volume -0.04 % vs the voxels, thinnest wall 0.82 mm (ray cast), 9 exact bores.
- Run: 105 iterations (iteration cap); 389 s optimise + 17 s mesh + 53 s verify = 462 s.
- Note: The optimiser ran its full 105 iterations. The design had settled by then: over the last 10 iterations the stiffness measure (compliance) changed by 0.05 % and at most 531 of 127,764 voxels (0.42 %) were still changing by more than 0.01 per iteration (largest change in the last one: 0.032).

Files: `plate.png`, `plate.3mf`

## Designed for the printer: the overhang rule

The same bracket and load as above (bounding-box design space, 60 % mass), printed with its wall face on the bed so the layers stack along +x. Left: no print rule, overhangs only measured. Right: the 45° overhang rule (Langelaar's additive-manufacturing filter) is part of the optimisation, so every voxel has to rest on material in the layer below. The material kept around supports, loads and holes is exempt from the rule.

| No print rule | With the overhang rule |
|---|---|
| ![no print rule](print_free.png) | ![with the overhang rule](print_ready.png) |

| | No print rule | With the overhang rule |
|---|---|---|
| Solid voxels with nothing below them (kept regions excluded) | 83 of 10,551 | **0 of 10,485** |
| Kept (exempt) voxels with nothing below them | 79 | 79 |
| Mesh area facing down within 40° of horizontal, off the bed | 180 mm² (3.5 % of the surface) | **114 mm² (2.2 %)** |
| Bed contact | 75 mm² | 69 mm² |
| Mass | 6.65 g | 6.64 g |
| Verified max deflection | 0.05454 mm | 0.05691 mm |
| Verified safety factor (p99) | 21.60 | 20.98 |
| Stiffness vs the original part | × 22.3 | × 21.3 |
| Optimiser run | 318 s | 311 s |

The voxel rule is exact on the optimised voxels. The mesh figure is measured on the smoothed, exported surface with a 5° margin, so it also counts the exempt kept regions and faces that sit right at the limit.

## Limit stress: the part-only bracket again

The same bracket, load, design space and mass target as "material removed from the part only" above, with "Limit stress" on and a safety-factor target of 5 (99th-percentile von Mises ≤ 10.0 MPa). The first two stages of the run are the same stiffness-only optimisation; from iteration 43 the optimiser also holds down a p-norm (p = 8) of its voxel stresses, rescaled every iteration to their 99th percentile. Both results are checked by the same independent FEA.

![L-bracket, material removed from the part only, with the stress limit](bracket_part_stress.png)

| | Original part | Stiffness only | With the stress limit |
|---|---|---|---|
| Mass | 11.08 g | 6.43 g | 6.47 g |
| Verified safety factor (p99) | 5.34 | 3.79 | **3.95** |
| von Mises, 99th percentile | 9.36 MPa | 13.20 MPa | 12.67 MPa |
| von Mises, peak | 37.6 MPa | 96.0 MPa | **57.9 MPa** |
| Max deflection | 1.215 mm | 1.404 mm | 1.848 mm |
| Compliance in the optimiser's voxel model | | 34.76 N·mm | 46.5 N·mm |
| Optimiser run | | 176 s | 216 s |

- **The target of 5 was not reached**: verified 3.95. The optimiser's own voxel model reads 3.56 (14.05 MPa against the 10.0 MPa limit).
- What the limit cost: max deflection +32 %, voxel-model compliance +34 %, optimiser time 176 s → 216 s. Mass: 6.47 g against a target of 6.65 g.
- Verification: independent FEA: gmsh tetrahedra, 10-node quadratic elements; 37,069 elements, 190,854 dofs; mapped load area 99 % and fixed area 48 % of the originals.
- Mesh: 147,796 triangles, watertight, 1 shell, thinnest wall 0.95 mm (ray cast). Run: 102 iterations (iteration cap).
- Note: The verified safety factor (3.95) is below the target you set of 5. Raise the mass target and generate again: the stress limit was on, and this is as far as it got at this mass.
- Note: 1 unconnected piece of the optimised design (0.20 g) carried no load and was removed.
- Note: 1 of the part's 4 holes is no longer in the design: the optimiser left the material around it unconnected. Raise the mass target if that hole is needed.
- Note: 1 sealed internal void(s) were filled (+0.01 g).
- Note: The optimiser stopped at its iteration cap (102); the design was still changing slightly (largest density change 0.043).

### Why a percentile safety factor falls when material is removed

The safety factor uses the 99th percentile of the stress over the material that is left. The bracket's highest stress is at the root of its upright wall, and in the part-only design space the optimiser cannot add material there. Take away lightly stressed material and the same hot region is a larger share of what remains, so the percentile rises even if no stress anywhere goes up. From the solid part's own voxel stresses (71,680 voxels, the optimiser's grid and solver), leaving its hottest voxels exactly as they are:

| Mass kept | 99th-percentile stress | Safety factor |
|---|---|---|
| 100 % | 10.15 MPa | 4.92 |
| 90 % | 10.39 MPa | 4.81 |
| 80 % | 10.68 MPa | 4.68 |
| 70 % | 10.99 MPa | 4.55 |
| 60 % | 11.37 MPa | 4.40 |
| 50 % | 11.94 MPa | 4.19 |

So at 60 % mass a safety factor of about 4.4 is the most this voxel model allows without lowering the stress at the wall root itself, which removing material cannot do. The voxel model and the independent FEA don't read exactly the same stress, so compare the trend, not the digits.

What the limit does and doesn't constrain: a smooth aggregate (p-norm) of the voxel model's stresses, scaled to their 99th percentile. It approximates the limit and does not guarantee it; the peak stress at sharp corners and supports is not limited.

Files: `bracket_part_stress.png`, `bracket_part_stress.3mf`, `bracket_part_stress.stl` (the STL is over 5 MB: where it is not in this repository, the 3MF holds the same mesh)

This section's run: commit `[revision omitted]`, written 2026-11-29 21:16, macOS-15.6.1-arm64-arm-64bit-Mach-O.

## Solver benchmarks

`benchmarks.json`, `cantilever-12k.png` and `cantilever-64k.png` come from `backend/scripts/topopt_bench.py`: the run times of the optimiser alone on the two reference grids.

## Stopping at the iteration cap

The part runs above end at the optimiser's iteration cap, not at its tolerance. `convergence.md` (from `backend/scripts/convergence_evidence.py`) runs each of them on until the tolerance is met or 300 iterations, and compares the verified mass, safety factor and deflection of the two.

## Thin walls

Thin walls: `thin-walls.md` compares the old and the new reconstruction on the judge's cases, every part type at Draft and the seven demos of this folder (`scripts/thin_wall_evidence.py`; running it again needs a checkout whose history still has the version from before the repair, named in `FORGE_BASE_REV`). The meshes and numbers above were made by the reconstruction as it was before 2026-12-01; the current code gives each of them a slightly different mesh (see the last table there).

## Where these numbers come from

Machine: macOS-15.6.1-arm64-arm-64bit-Mach-O, 8 cores, Python 3.14.3; commit `[revision omitted]`; written 2026-11-29 21:29.

Limits that apply to every result: linear-elastic isotropic material, small deflections, ideal fixed supports, stiffness-driven optimisation (no stress constraint, except in the "Limit stress" section, where a percentile of the voxel model's stress is limited approximately), triangle-mesh output (the STEP download is a faceted solid made from the mesh: planar faces, not smooth NURBS; measured in step.md), print orientation and layer direction not considered.
