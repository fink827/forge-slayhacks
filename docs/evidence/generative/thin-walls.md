# Thin walls in generative results: before and after

Written by `backend/scripts/thin_wall_evidence.py`; every number is in `thin-walls.json` beside this file.
Running it again needs a checkout whose history still has the version from before the repair, named in `FORGE_BASE_REV`.
Run on 2026-12-01 on Darwin arm64, 8 cores (Python 3.14.3, NumPy 2.5.4), at commit `[revision omitted]` of the branch it was developed on (the same change has other hashes once it is on `main`); *before* is the code at `[revision omitted]`.

## What was wrong

Judge-pass log #42: on thin-walled parts the result said "Thinnest measured wall: 0.03 mm". Where the
optimiser keeps a single voxel layer of a wall, the blurred density there peaks only a little above the
iso level that preserves the volume, and marching cubes turns a whole voxel layer into a sheet a few
hundredths of a millimetre thick.

## What changed

- **Repair before meshing** (`reconstruct._repair_sheets`): the field is measured along all three grid
  axes; where a sheet is thinner than 0.8 mm and the optimiser's voxel is solid, the sample is set to
  solid, so the sheet has the thickness of its voxels and the part's exact faces bound it. Nothing is
  raised where the voxel is not solid, and nothing grows past the original part.
- **Measurement of every triangle** (`reconstruct.thin_sheets`): a wall is two sides within 30° of
  parallel, closer than 0.8 mm. A sharp edge is not a wall, and a wall the original part already had
  is counted apart. The result states the area under the limit and the thinnest reading.
- **Smoothing** is undone on a thin wall's vertices where that makes the wall thicker.
- **Second attempt**: a mesh that still cuts through itself with every vertex back where marching cubes
  put it is rebuilt once with no field sample closer than 0.02 to the iso level.
- **Verification** (`verify.py`): when a coarser tetrahedral mesh fails after a finer one worked, a size
  in between is tried before that route is given up.
- **STEP** (`to_step.py`): the one retry at the same size no longer uses up one of the three sizes, and it
  also leaves alone the places where the simplified surface cut through itself.

Every mesh below is measured by the same function, as delivered (32-bit coordinates). *Walls under
0.8 mm* is the design's own thin wall: area, share of the surface, thinnest reading. *Under 0.4 mm*
is the part of it thinner than one nozzle line. *Sampled min* is the 400-ray reading the result used to
show; it also picks up sharp edges, which is why it can be far below the thinnest wall.

## The judge's cases (whole runs: optimise, mesh, verify)

| Case | Voxel |  | Walls under 0.8 mm | under 0.4 mm | Sampled min | Mesh checks | Mass saved | Checked by | STEP |
|---|---|---|---|---|---|---|---|---|---|
| Enclosure (2 mm walls), Part domain, Draft | 1.51 mm | before | 561 mm² (2.39 %), thinnest 0.002 mm | 428 mm² | 0.038 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 4.2 mm elements: safety factor 81.0, deflection 0.053 mm (median 0.0029) | delivered, 12,000 facets |
|  |  | after | 5.9 mm² (0.03 %), thinnest 0.588 mm | none | 0.858 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 3.6 mm elements: safety factor 52.6, deflection 1.219 mm (median 0.0024) | delivered, 6,000 facets |
| Enclosure (2 mm walls), Part domain, Fast | 1.01 mm | before | 1.0 mm² (0.00 %), thinnest 0.024 mm | 0.4 mm² | 0.052 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | voxel model (no tet mesh) | delivered, 24,000 facets |
|  |  | after | 0.2 mm² (0.00 %), thinnest 0.473 mm | none | 1.156 mm | pass, 1 shell, 0.000 mm outside the part, second attempt | 40.0 % | voxel model (no tet mesh) | delivered, 24,000 facets |
| Enclosure (2 mm walls), Box domain, Draft | | | not run: The mass target (25.4 g) is below what must stay: the shells around the supports, loaded faces and holes already weigh 21.3 g at this resolution. Raise the target above 69 % of the original, pick smaller load faces, or use a finer resolution (the shells are at least 1.5 voxels thick). | | | | | | |
| Enclosure (2 mm walls), Box domain, Fast | 1.96 mm | before | none | none | 0.740 mm | pass, 1 shell | 40.0 % | tetrahedral FEA on 3.6 mm elements: safety factor 104.7, deflection 0.017 mm (median 0.0039) | delivered, 6,000 facets |
|  |  | after | none | none | 1.157 mm | pass, 1 shell | 40.1 % | tetrahedral FEA on 3.6 mm elements: safety factor 101.0, deflection 0.023 mm (median 0.0045) | delivered, 6,000 facets |
| Spur gear, Part domain, Draft | 1.01 mm | before | 9.2 mm² (0.18 %), thinnest 0.230 mm | 6.6 mm² | 0.054 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 1.0 mm elements: safety factor 83.8, deflection 0.004 mm (median 0.0006) | delivered, 6,000 facets |
|  |  | after | 14 mm² (0.26 %), thinnest 0.450 mm | none | 0.105 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.9 mm elements: safety factor 81.0, deflection 0.005 mm (median 0.0010) | delivered, 6,000 facets |
| Spur gear, Part domain, Fast | 0.66 mm | before | 11 mm² (0.20 %), thinnest 0.153 mm | 9.0 mm² | 0.169 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.8 mm elements: safety factor 82.5, deflection 0.004 mm (median 0.0008) | delivered, 12,000 facets |
|  |  | after | 11 mm² (0.21 %), thinnest 0.358 mm | 0.2 mm² | 0.569 mm | pass, 1 shell, 0.000 mm outside the part | 40.1 % | tetrahedral FEA on 1.9 mm elements: safety factor 84.6, deflection 0.004 mm (median 0.0006) | delivered, 24,000 facets |
| L-bracket (control), Part domain, Draft | 0.98 mm | before | none | none | 1.553 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.6 mm elements: safety factor 3.8, deflection 2.394 mm (median 0.8327) | delivered, 6,000 facets |
|  |  | after | none | none | 1.553 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.8 mm elements: safety factor 4.0, deflection 2.303 mm (median 0.5441) | delivered, 6,000 facets |
| L-bracket (control), Part domain, Fast | 0.67 mm | before | 2.6 mm² (0.07 %), thinnest 0.626 mm | none | 0.726 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.2 mm elements: safety factor 3.9, deflection 2.326 mm (median 0.5183) | delivered, 6,000 facets |
|  |  | after | 3.5 mm² (0.10 %), thinnest 0.664 mm | none | 0.930 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.5 mm elements: safety factor 3.9, deflection 2.320 mm (median 0.6322) | delivered, 6,000 facets |

![Enclosure (2 mm walls), Part domain, Draft: before and after](thin-walls-enclosure.png)

*Enclosure (2 mm walls), Part domain, Draft: the same optimised design meshed by the old and the new reconstruction. Red: the triangles of walls under 0.8 mm.*

Old and new mesh differ (the repair set field samples to solid, so the level that preserves the volume moved a little too): Enclosure (2 mm walls), Part domain, Draft (2,798 samples); Enclosure (2 mm walls), Part domain, Fast (926 samples); Enclosure (2 mm walls), Box domain, Fast (157 samples); Spur gear, Part domain, Draft (466 samples); Spur gear, Part domain, Fast (2,192 samples); L-bracket (control), Part domain, Draft (47 samples); L-bracket (control), Part domain, Fast (241 samples).

Meshing the same density a second time gave the same mesh, vertex for vertex, in every case.

What the delivered result's notes say about its walls (a note is written from 1 mm² up; the panel's checks line always has the figures):

- Enclosure (2 mm walls), Part domain, Draft: "5.9 mm² of the surface (0.03 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.59 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."
- Enclosure (2 mm walls), Part domain, Fast: "The first reconstruction cut through itself where a detail of the part is thinner than a cell of the mesh grid. It was built again with no sample of the field closer than 0.02 to the surface level, and that mesh was tested again: no self-intersections."
- Spur gear, Part domain, Draft: "14 mm² of the surface (0.26 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.45 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."
- Spur gear, Part domain, Fast: "11 mm² of the surface (0.21 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.36 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."
- L-bracket (control), Part domain, Fast: "3.5 mm² of the surface (0.10 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.66 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."

The runs took 30 to 337 s each (load average 3 to 6).

## Every part type at Draft, Part domain (whole runs)

| Case | Voxel |  | Walls under 0.8 mm | under 0.4 mm | Sampled min | Mesh checks | Mass saved | Checked by | STEP |
|---|---|---|---|---|---|---|---|---|---|
| Motor Wheel, Part domain, Draft | 1.36 mm | before | none | none | 2.447 mm | pass, 1 shell, 0.000 mm outside the part | 43.0 % | tetrahedral FEA on 2.8 mm elements: safety factor 339.3, deflection 0.001 mm (median 0.0001) | delivered, 6,000 facets |
|  |  | after | none | none | 2.607 mm | pass, 1 shell, 0.000 mm outside the part | 43.0 % | tetrahedral FEA on 2.6 mm elements: safety factor 313.1, deflection 0.001 mm (median 0.0001) | delivered, 6,000 facets |
| L-Bracket, Part domain, Draft | 0.98 mm | before | none | none | 1.553 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.6 mm elements: safety factor 3.8, deflection 2.394 mm (median 0.8327) | delivered, 6,000 facets |
|  |  | after | none | none | 1.553 mm | pass, 1 shell, 0.000 mm outside the part | 41.8 % | tetrahedral FEA on 1.8 mm elements: safety factor 4.0, deflection 2.303 mm (median 0.5441) | delivered, 6,000 facets |
| Electronics Enclosure, Part domain, Draft | 1.51 mm | before | 561 mm² (2.39 %), thinnest 0.002 mm | 428 mm² | 0.038 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 4.2 mm elements: safety factor 81.0, deflection 0.053 mm (median 0.0029) | delivered, 12,000 facets |
|  |  | after | 5.9 mm² (0.03 %), thinnest 0.588 mm | none | 0.858 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 3.6 mm elements: safety factor 52.6, deflection 1.219 mm (median 0.0024) | delivered, 6,000 facets |
| Spur / Helical Gear, Part domain, Draft | 1.01 mm | before | 9.2 mm² (0.18 %), thinnest 0.230 mm | 6.6 mm² | 0.054 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 1.0 mm elements: safety factor 83.8, deflection 0.004 mm (median 0.0006) | delivered, 6,000 facets |
|  |  | after | 14 mm² (0.26 %), thinnest 0.450 mm | none | 0.105 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.9 mm elements: safety factor 81.0, deflection 0.005 mm (median 0.0010) | delivered, 6,000 facets |
| Shaft Coupler, Part domain, Draft | 0.92 mm | before | none | none | 1.376 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 1.7 mm elements: safety factor 93.4, deflection 0.006 mm (median 0.0025) | delivered, 6,000 facets |
|  |  | after | none | none | 1.160 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.5 mm elements: safety factor 92.4, deflection 0.006 mm (median 0.0021) | delivered, 6,000 facets |
| Mounting Plate, Part domain, Draft | | | not run: The mass target (17.7 g) is below what must stay: the shells around the supports, loaded faces and holes already weigh 20.3 g at this resolution. Raise the target above 71 % of the original, pick smaller load faces, or use a finer resolution (the shells are at least 1.5 voxels thick). | | | | | | |
| Gear Pair (assembly), Part domain, Draft | 0.79 mm | before | none | none | 1.648 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 1.8 mm elements: safety factor 27.6, deflection 0.054 mm (median 0.0020) | delivered, 6,000 facets |
|  |  | after | none | none | 1.620 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.2 mm elements: safety factor 27.7, deflection 0.054 mm (median 0.0007) | delivered, 6,000 facets |
| Timing Belt Pulley, Part domain, Draft | | | not run: The mass target (1.7 g) is below what must stay: the shells around the supports, loaded faces and holes already weigh 1.7 g at this resolution. Raise the target above 62 % of the original, pick smaller load faces, or use a finer resolution (the shells are at least 1.5 voxels thick). | | | | | | |
| Belt Drive (assembly), Part domain, Draft | | | not run: The mass target (1.2 g) is below what must stay: the shells around the supports, loaded faces and holes already weigh 1.3 g at this resolution. Raise the target above 66 % of the original, pick smaller load faces, or use a finer resolution (the shells are at least 1.5 voxels thick). | | | | | | |
| Bearing Housing, Part domain, Draft | 1.07 mm | before | none | none | 1.473 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 2.0 mm elements: safety factor 134.5, deflection 0.002 mm (median 0.0009) | delivered, 6,000 facets |
|  |  | after | none | none | 1.432 mm | pass, 1 shell, 0.000 mm outside the part | 39.9 % | tetrahedral FEA on 2.1 mm elements: safety factor 134.4, deflection 0.002 mm (median 0.0010) | delivered, 6,000 facets |
| Threaded Fastener (bolt / rod / nut) | | | not run: FEA isn't available for parts with real threads: resolving the thread teeth would need around a million elements. Analyse an unthreaded variant. | | | | | | |
| Motor Mount (assembly), Part domain, Draft | 1.58 mm | before | 3.3 mm² (0.03 %), thinnest 0.003 mm | 0.1 mm² | 0.695 mm | pass, 1 shell, 0.000 mm outside the part | 39.7 % | tetrahedral FEA on 1.6 mm elements: safety factor 9.0, deflection 0.719 mm (median 0.2581) | delivered, 6,000 facets |
|  |  | after | 0.1 mm² (0.00 %), thinnest 0.003 mm | 0.1 mm² | 0.955 mm | pass, 1 shell, 0.000 mm outside the part | 39.7 % | tetrahedral FEA on 4.2 mm elements: safety factor 7.9, deflection 0.825 mm (median 0.4493) | delivered, 6,000 facets |
| Sheet-Metal Bracket, Part domain, Draft | 1.01 mm | before | none | none | 1.003 mm | pass, 1 shell, 0.000 mm outside the part | 39.8 % | tetrahedral FEA on 2.1 mm elements: safety factor 8.8, deflection 0.278 mm (median 0.0799) | delivered, 6,000 facets |
|  |  | after | none | none | 0.884 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 2.1 mm elements: safety factor 8.8, deflection 0.281 mm (median 0.1025) | delivered, 6,000 facets |
| Snap-Fit Clip, Part domain, Draft | 0.50 mm | before | 9.2 mm² (1.21 %), thinnest 0.434 mm | none | 0.499 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 0.8 mm elements: safety factor 0.4, deflection 19.972 mm (median 0.7383) | delivered, 6,000 facets |
|  |  | after | 9.4 mm² (1.23 %), thinnest 0.530 mm | none | 0.566 mm | pass, 1 shell, 0.000 mm outside the part | 40.1 % | tetrahedral FEA on 0.8 mm elements: safety factor 0.4, deflection 20.703 mm (median 0.4424) | delivered, 6,000 facets |
| Butt Hinge (assembly), Part domain, Draft | | | not run: Nothing is left to optimise: the keep and keep-out regions cover the whole part. | | | | | | |
| Standoff / Spacer, Part domain, Draft | 0.47 mm | before | none | none | 0.435 mm | pass, 1 shell, 0.000 mm outside the part | 40.1 % | tetrahedral FEA on 0.6 mm elements: safety factor 5.3, deflection 0.038 mm (median 0.0199) | delivered, 6,000 facets |
|  |  | after | none | none | 0.747 mm | pass, 1 shell, 0.000 mm outside the part | 40.0 % | tetrahedral FEA on 0.5 mm elements: safety factor 5.2, deflection 0.041 mm (median 0.0187) | delivered, 6,000 facets |
| Custom Part (feature-based), Part domain, Draft | 1.84 mm | before | none | none | 1.828 mm | pass, 1 shell, 0.000 mm outside the part | 19.2 % | tetrahedral FEA on 3.0 mm elements: safety factor 1051.3, deflection 0.000 mm (median 0.0001) | delivered, 6,000 facets |
|  |  | after | none | none | 1.828 mm | pass, 1 shell, 0.000 mm outside the part | 19.2 % | tetrahedral FEA on 3.0 mm elements: safety factor 1051.3, deflection 0.000 mm (median 0.0001) | delivered, 6,000 facets |

Old and new mesh identical, vertex for vertex: Custom Part (feature-based), Part domain, Draft.

Old and new mesh differ (the repair set field samples to solid, so the level that preserves the volume moved a little too): Motor Wheel, Part domain, Draft (23 samples); L-Bracket, Part domain, Draft (47 samples); Electronics Enclosure, Part domain, Draft (2,798 samples); Spur / Helical Gear, Part domain, Draft (466 samples); Shaft Coupler, Part domain, Draft (274 samples); Gear Pair (assembly), Part domain, Draft (633 samples); Bearing Housing, Part domain, Draft (63 samples); Motor Mount (assembly), Part domain, Draft (117 samples); Sheet-Metal Bracket, Part domain, Draft (177 samples); Snap-Fit Clip, Part domain, Draft (869 samples); Standoff / Spacer, Part domain, Draft (1,015 samples).

Meshing the same density a second time gave the same mesh, vertex for vertex, in every case.

What the delivered result's notes say about its walls (a note is written from 1 mm² up; the panel's checks line always has the figures):

- Electronics Enclosure, Part domain, Draft: "5.9 mm² of the surface (0.03 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.59 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."
- Spur / Helical Gear, Part domain, Draft: "14 mm² of the surface (0.26 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.45 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."
- Snap-Fit Clip, Part domain, Draft: "9.4 mm² of the surface (1.2 %) is wall thinner than 0.8 mm (two 0.4 mm nozzle lines); the thinnest is 0.53 mm, measured on every triangle of the mesh. A finer resolution or a larger minimum member size usually removes such walls."

The runs took 15 to 248 s each (load average 3 to 14).

## The demos of this folder (optimised and meshed; the settings of their evidence)

| Case | Voxel |  | Walls under 0.8 mm | under 0.4 mm | Sampled min | Mesh checks | Mass saved |
|---|---|---|---|---|---|---|---|
| L-bracket, material removed from the part only, with the stress limit (high) | 0.50 mm | before | none | none | 0.952 mm | pass, 1 shell, 0.000 mm outside the part | 41.6 % |
|  |  | after | 0.05 mm² (0.00 %), thinnest 0.617 mm | none | 1.206 mm | pass, 1 shell, 0.000 mm outside the part | 41.7 % |
| L-bracket, free to grow in its bounding box (high) | 0.80 mm | before | none | none | 1.289 mm | pass, 1 shell | 40.0 % |
|  |  | after | none | none | 1.044 mm | pass, 1 shell | 40.0 % |
| L-bracket, material removed from the part only (high) | 0.50 mm | before | 2.4 mm² (0.06 %), thinnest 0.532 mm | none | 0.801 mm | pass, 1 shell, 0.000 mm outside the part | 42.0 % |
|  |  | after | 3.0 mm² (0.08 %), thinnest 0.550 mm | none | 0.690 mm | pass, 1 shell, 0.000 mm outside the part | 42.0 % |
| L-bracket, load on the tip, bounding box (high) | 0.80 mm | before | none | none | 1.103 mm | pass, 1 shell | 39.9 % |
|  |  | after | none | none | 1.199 mm | pass, 1 shell | 39.9 % |
| NEMA 17 motor-mount plate (high) | 0.55 mm | before | 43 mm² (0.54 %), thinnest 0.347 mm | 1.5 mm² | 0.819 mm | pass, 1 shell, 0.000 mm outside the part | 50.0 % |
|  |  | after | 45 mm² (0.56 %), thinnest 0.598 mm | none | 0.639 mm | pass, 1 shell, 0.000 mm outside the part | 49.9 % |
| L-bracket in its bounding box, no print rule (overhangs measured along +x) (high) | 0.80 mm | before | none | none | 1.289 mm | pass, 1 shell | 40.0 % |
|  |  | after | none | none | 1.044 mm | pass, 1 shell | 40.0 % |
| L-bracket in its bounding box, designed to print along +x without supports (high) | 0.80 mm | before | none | none | 1.243 mm | pass, 1 shell | 40.1 % |
|  |  | after | none | none | 1.046 mm | pass, 1 shell | 39.9 % |

Old and new mesh differ (the repair set field samples to solid, so the level that preserves the volume moved a little too): L-bracket, material removed from the part only, with the stress limit (high) (650 samples); L-bracket, free to grow in its bounding box (high) (282 samples); L-bracket, material removed from the part only (high) (496 samples); L-bracket, load on the tip, bounding box (high) (303 samples); NEMA 17 motor-mount plate (high) (2,796 samples); L-bracket in its bounding box, no print rule (overhangs measured along +x) (high) (282 samples); L-bracket in its bounding box, designed to print along +x without supports (high) (250 samples).

Meshing the same density a second time gave the same mesh, vertex for vertex, in every case.

## Limits

- The repair only sets samples to solid where the optimiser's voxel is solid. A sheet in the grey fringe
  (density under 0.5) is left as it is, and so is one whose voxels, cut by the part's faces, are under 0.8 mm
  themselves. Both are measured and stated in the result: the rows above that are not "none".
- A single voxel layer can be given at most its own thickness. On a part whose walls are one or two voxels
  thick the design is still crude; the run says so before it starts ("voxels are coarse for this part's
  walls"), and a higher resolution is the remedy.
- "Wall" means two sides within 30° of parallel. A feather edge sharper than that counts as a wall; an
  ordinary edge does not, however thin the solid reads right beside it.
- Which solver verifies a thin-walled result, and whether its STEP converts, still depends on the mesh:
  the tetrahedral mesher and the STEP simplification both have shapes they give up on, and the result
  says which check it got and why a STEP file is refused. The columns above show both, before and after.
