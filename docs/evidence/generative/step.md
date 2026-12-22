# Generative design: STEP export — measured

Regenerate with `cd backend && .venv/bin/python scripts/generative_step_evidence.py` (this file is its output).

A generative result is a triangle mesh. `GET /api/generative/{job}/export.step` turns it into a STEP file holding one solid body. **The solid is faceted**: planar faces that approximate the generated surface, not smooth NURBS. It is made by deterministic geometry code (`backend/forge/topopt/to_step.py`), not by AI:

1. the mesh's flat faces are found (exactly coplanar, connected triangles) and their planes kept;
2. the mesh is simplified by quadric-error edge collapse to about 6,000 triangles — closed and manifold throughout (link condition), no flipped triangles, and vertices of a flat face never leave its plane;
3. an OpenCascade solid is built on shared vertices and straight edges (no sewing): one planar face per triangle, and one planar face, with its holes, per flat face;
4. the STEP file is written, read back, and delivered only if every check below passes.

## Checks before delivery

| Check | Limit | Why this limit |
| --- | --- | --- |
| Solids in the re-read file | exactly 1, valid (BRepCheck), closed shell | it has to open as one body |
| Volume, re-read STEP vs the simplified mesh | < 0.001 % | the same polyhedron: both volumes are exact, so only round-off separates them |
| Volume, re-read STEP vs the result's `volume_mm3` | < 0.5 % | the faceting allowance FORGE's STL export of a B-rep part also uses |
| Distance between the faceted surface and the generated mesh, both ways | ≤ 0.5 × the mesh's median edge length | the median edge is half a voxel, which is how well a new free-form surface is known at all; the faceting stays within half of that |
| Facets passing through other facets | 0 | a solid may not cut through itself |

If the distance or self-intersection check fails, the simplification is redone (up to 3 tries in all), then the export is refused. A result that is only off in a few small places (a thin fin, which quadrics can't see) is redone once at the same size with those places left untouched; otherwise with twice the triangles. The distance is exact point-to-triangle distance: from every vertex of the generated mesh to the faceted surface, and from the faceted surface's vertices and a grid of points on its facets back to the generated mesh.

## The four bracket results at the default setting (6,000 triangles)

| Mesh | Triangles in | Triangles out | Faces in the STEP | of them whole flat faces | Max distance (mm) | Mean distance (mm) | Limit (mm) | Volume vs result | STEP vs simplified mesh | File | Time (wall / CPU) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bracket_box` | 82,244 | 6,000 | 5,914 | 7 (93 triangles) | 0.131 | 0.0107 | 0.199 | 0.038 % | 7.7e-12 % | 6.29 MB | 11.3 s / 9.8 s |
| `bracket_part` | 130,140 | 6,000 | 5,440 | 23 (583 triangles) | 0.039 | 0.0010 | 0.125 | 0.006 % | 3.5e-12 % | 5.81 MB | 13.8 s / 12.8 s |
| `bracket_part_stress` | 147,796 | 6,000 | 5,525 | 20 (495 triangles) | 0.050 | 0.0018 | 0.125 | 0.010 % | 8.9e-13 % | 5.92 MB | 12.3 s / 12.1 s |
| `bracket_tip` | 83,156 | 6,000 | 5,870 | 3 (133 triangles) | 0.131 | 0.0135 | 0.197 | 0.110 % | 3.2e-12 % | 6.24 MB | 7.6 s / 7.5 s |

Every row: 1 solid, valid, closed shell, 0 self-intersections, delivered at the first attempt: yes.

"Max distance" is the larger of the two directions; "mean" is over the generated mesh's vertices. "Volume vs result" compares the re-read STEP with `checks.volume_mm3` of the run in `results.json`.

Where the time goes (seconds):

| Mesh | Find flat faces | Simplify | Measure distance | Self-intersection | Build solid | Write STEP | Read back and check |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bracket_box` | 0.19 | 2.84 | 2.48 | 0.59 | 0.20 | 1.05 | 3.27 |
| `bracket_part` | 0.15 | 4.63 | 3.71 | 0.77 | 0.15 | 0.74 | 3.09 |
| `bracket_part_stress` | 0.16 | 4.36 | 3.13 | 0.46 | 0.11 | 0.57 | 3.01 |
| `bracket_tip` | 0.10 | 1.99 | 1.60 | 0.33 | 0.14 | 0.64 | 2.62 |

## Read by a second program

The same files read by gmsh, which ships its own build of the OpenCascade kernel (not the one that wrote them):

| Mesh | Volumes found | Faces | Volume (mm³) | vs FORGE's re-read |
| --- | --- | --- | --- | --- |
| `bracket_box` | 1 | 5,914 | 5359.459 | 0.0e+00 % |
| `bracket_part` | 1 | 5,440 | 5181.863 | 0.0e+00 % |
| `bracket_part_stress` | 1 | 5,525 | 5216.664 | 5.6e-14 % |
| `bracket_tip` | 1 | 5,870 | 5359.937 | 0.0e+00 % |

gmsh 4.15.2. Both readers are OpenCascade; no other CAD kernel has read these files (see Limits).

## Why 6,000 triangles

The same four meshes at other targets (max distance in mm, both ways / file size / CPU time):

| Target | `bracket_box` | `bracket_part` | `bracket_part_stress` | `bracket_tip` |
| --- | --- | --- | --- | --- |
| 3,000 | 0.131 / 6.3 MB / 11 s (2 tries, 6,000 triangles) | 0.071 / 2.8 MB / 9 s | 0.080 / 2.9 MB / 10 s | 0.131 / 6.2 MB / 12 s (2 tries, 6,000 triangles) |
| 6,000 | 0.131 / 6.3 MB / 10 s | 0.039 / 5.8 MB / 13 s | 0.050 / 5.9 MB / 12 s | 0.131 / 6.2 MB / 8 s |
| 12,000 | 0.068 / 12.8 MB / 14 s | 0.018 / 11.9 MB / 16 s | 0.022 / 12.2 MB / 18 s | 0.074 / 12.8 MB / 12 s |
| 24,000 | 0.025 / 25.7 MB / 19 s | 0.004 / 23.6 MB / 23 s | 0.010 / 24.2 MB / 23 s | 0.030 / 25.7 MB / 22 s |

The file grows by about 1 MB per 1,000 faces (each face is written as a plane, a loop and its lines). 6,000 keeps every one of these within its limit at the first try with a 6 MB file; below that a result can exceed the limit and is redone (the number of tries is shown).

## Limits, stated plainly

- **Faceted, not smooth.** Every face is a plane. Curved surfaces, including the round bores, are polygons in the STEP file; a CAD tool will not recognise a bore as a cylinder. Flat faces of the original part are single planar faces, with holes as inner loops.
- **Deviation.** The faceted surface is within the distances in the table of the generated mesh, which itself follows the voxels to about half a voxel. The STEP file is not more accurate than the mesh.
- **Size.** About 6 MB at the default; large for a part of this size, because a faceted solid has thousands of faces. FORGE's own STEP import (12 MB, 6,000 faces) is at its limit with these files.
- **Time.** The conversion runs on one core, so CPU time is the guide (wall time is longer when the machine is busy with other work, as it was here: 1-minute load average 76.1 on 8 cores). On the 2-vCPU server expect roughly two to three times the CPU times above; that is an estimate, not a measurement.
- **Readers.** The files were written by OpenCascade and read back by OpenCascade (FORGE's kernel, and gmsh's own build). They have not been opened in SolidWorks, Fusion, Onshape, NX or FreeCAD here. They use only the most common STEP entities (AP214 advanced B-rep: planes, lines, vertex points).
- **Not parametric.** It is a solid to measure, mate, section or cut in CAD, not a model to edit by parameters.

## Machine

```json
{
 "platform": "macOS-15.6.1-arm64-arm-64bit-Mach-O",
 "machine": "arm64",
 "python": "3.14.3",
 "cpus": 8,
 "load_average_1m": 76.1,
 "ocp": "7.9.3.1"
}
```
