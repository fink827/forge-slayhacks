# A recorded agent run: Claude designs a shelf bracket with FORGE's MCP tools

**This is a recording** of one real run on 2026-12-03, kept as evidence; nothing in it was edited except
that long tool results are shortened where marked. The model was `claude-sonnet-5-5`, running in Claude Code
(`claude -p`, the Claude subscription, no API key) with **only FORGE's six MCP tools** available (`--tools ""`,
`--strict-mcp-config`). FORGE ran locally at commit `[revision omitted]` plus the MCP endpoint (`backend/forge/routes/mcp.py`).
The run took 45 s and 5 turns. The link it returns points at that local
development server, so it does not open elsewhere.

Every number in the final answer comes from a tool result below: the CAD kernel's exact volume, the
finite-element analysis (the agent chose the fine mesh), FORGE's checks. FORGE itself calls no model.

## The request

> I need a printed PETG wall bracket for a shelf that holds 4 kg. Use the FORGE tools: design it, check it holds 4 kg with a safety factor of at least 2, fix any warnings FORGE can fix, save it and give me the link with the key numbers.

## Tool calls and results

### 1. `describe_part_type`

Arguments:

```json
{
 "part_type": "bracket"
}
```

Result:

```json
{
 "id": "bracket",
 "name": "L-Bracket",
 "description": "L-shaped mounting bracket with an inner bend radius, hole patterns on both legs, an optional triangular gusset and edge fillets/chamfers.",
 "default_material": "petg",
 "example_request": "Create an L-shaped mounting bracket 40 mm by 50 mm, 30 mm wide and 4 mm thick with two M4 holes on each leg and a gusset.",
 "parameters": [
  {
   "name": "base_length",
   "label": "Base leg length",
   "type": "float",
   "default": 40.0,
   "unit": "mm",
   "min": 5,
   "max": 500,
   "description": "Length of the horizontal leg (outside)"
  },
  {
   "name": "upright_height",
   "label": "Upright leg height",
   "type": "float",
   "default": 40.0,
   "unit": "mm",
   "min": 5,
   "max": 500,
   "description": "Height of the vertical leg (outside)"
  },
  {
   "name": "width",
   "label": "Width",
   "type": "float",
   "default": 30.0,
   "unit": "mm",
   "min": 3,
   "max": 500,
   "description": "Bracket width"
  },
  {
   "name": "thickness",
   "label": "Thickness",
   "type": "float",
   "default": 4.0,
   "unit": "mm",
   "min": 0.8,
   "max": 50,
   "description": "Plate thickness"
  },
  {
   "name": "bend_radius",
   "label": "Inner bend radius",
   "type": "float",
   "default": 3.0,
   "unit": "mm",
   "min": 0,
   "max": 50,
   "description": "Fillet on the inside corner (stress relief)"
  },
  {
   "name": "base_holes",
   "label": "Holes in base",
   "type": "int",
   "default": 2,
   "min": 0,
   "max": 20,
   "description": "Number of holes along the base leg"
  },
  {
   "name": "upright_holes",
   "label": "Holes in upright",
   "type": "int",
   "default": 2,
   "min": 0,
   "max": 20,
   "description": "Number of holes along the upright leg"
  },
  {
   "name": "hole_diameter",
   "label": "Hole Ø",
   "type": "float",
   "default": 4.3,
   "unit": "mm",
   "min": 0.5,
   "max": 40,
   "description": "Hole diameter (4.3 mm = M4 clearance)"
  },
  {
   "name": "slotted_holes",
   "label": "Slotted holes",
   "type": "bool",
   "default": false,
   "description": "Make upright holes vertical slots for adjustment"
  },
  {
   "name": "slot_length",
   "label": "Slot length",
   "type": "float",
   "default": 6.0,
   "unit": "mm",
   "min": 0.5,
   "max": 100,
   "description": "Extra travel of each slot"
  },
  {
   "name": "gusset",
   "label": "Gusset",
   "type": "bool",
   "default": false,
   "description": "Triangular stiffening rib in the corner"
  },
  {
   "name": "gusset_thickness",
   "label": "Gusset thickness",
   "type": "float",
   "default": 4.0,
   "unit": "mm",
   "min": 0.8,
   "max": 50,
   "description": "Thickness of the gusset rib"
  },
  {
   "name": "gusset_size",
   "label": "Gusset leg size",
   "type": "float",
   "default": 20.0,
   "unit": "mm",
   "min": 2,
   "max": 400,
   "description": "Length of the gusset legs along each plate"
  },
  {
   "name": "edge_fillet",
   "label": "Outer corner fillet",
   "type": "float",
   "default": 2.0,
   "unit": "mm",
   "min": 0,
   "max": 50,
   "description": "Radius on the free corners of the legs"
  },
  {
   "name": "edge_chamfer",
   "label": "Edge chamfer",
   "type": "float",
   "default": 0.0,
   "unit": "mm",
   "min": 0,
   "max": 10,
   "description": "Chamfer on the outer bend edge"
  }
 ]
}
```

### 2. `build_part`

Arguments:

```json
{
 "part_type": "bracket",
 "name": "Shelf bracket 4kg PETG",
 "params": {
  "base_length": 100,
  "upright_height": 100,
  "width": 40,
  "thickness": 6,
  "bend_radius": 8,
  "hole_diameter": 5.5,
  "gusset": true,
  "gusset_thickness": 6,
  "gusset_size": 70
 }
}
```

Result:

```json
{
 "ok": true,
 "spec": {
  "spec_version": 1,
  "template": "bracket",
  "name": "Shelf bracket 4kg PETG",
  "material": "petg",
  "units": "mm",
  "params": {
   "base_length": 100.0,
   "upright_height": 100.0,
   "width": 40.0,
   "thickness": 6.0,
   "bend_radius": 8.0,
   "base_holes": 2,
   "upright_holes": 2,
   "hole_diameter": 5.5,
   "slotted_holes": false,
   "slot_length": 6.0,
   "gusset": true,
   "gusset_thickness": 6.0,
   "gusset_size": 70.0,
   "edge_fillet": 2.0,
   "edge_chamfer": 0.0
  },
  "features": []
 },
 "measured": {
  "size_mm": [
   100.0,
   40.0,
   100.0
  ],
  "volume_cm3": 61.133,
  "mass_g": 77.64,
  "material": "PETG (1.27 g/cm³)",
  "surface_area_cm2": 231.92,
  "thinnest_wall_mm": 6.0,
  "print_estimate": {
   "filament_m": 14.34,
   "filament_g": 43.8,
   "assumes": "3 perimeters ≈ 1.2 mm shell, 20 % infill, 1.75 mm filament (an estimate, not a slicer result)"
  },
  "derived": {
   "Inside clear height": "94.0 mm",
   "Inside clear length": "94.0 mm"
  },
  "how": "size (X × Y × Z bounding box), volume and area are exact, from the CAD solid; mass = volume × density; the thinnest wall is ray-cast at sampled points of the surface"
 },
 "checks_summary": "7 pass, 0 warn, 0 fail",
 "checks": [
  {
   "id": "thickness",
   "status": "pass",
   "title": "Plate thickness",
   "detail": "6.00 mm"
  },
  {
   "id": "edge_dist",
   "status": "pass",
   "title": "Hole-to-side-edge distance",
   "detail": "17.25 mm (rule of thumb ≥ 1.5·d from centre = 8.25 mm → edge 5.50 mm)"
  },
  {
   "id": "bend",
   "status": "pass",
   "title": "Inner corner stress relief",
   "detail": "R/t = 1.33 (≥ 0.5 reduces stress concentration at the corner)"
  },
  {
   "id": "stiffness",
   "status": "info",
   "title": "Upright section modulus",
   "detail": "I = 720.0 mm⁴, Z = 240.0 mm³ (per leg, ignoring holes and gusset). Simplified beam estimate — not FEA."
  },
  {
   "id": "wall_raycast",
   "status": "pass",
   "title": "Measured minimum wall (ray-cast)",
   "detail": "min 6.00 mm, 5th pct 6.00 mm, median 9.05 mm over 400 surface samples. FDM with a 0.4 mm nozzle needs ≥ 0.8 mm (≥ 1.2 mm recommended)."
  },
  {
   "id": "min_radius",
   "status": "pass",
   "title": "Smallest cylindrical feature",
   "detail": "Ø4.00 mm — features under Ø2 mm print undersized; drill or ream critical holes."
  },
  {
   "id": "orientation",
   "status": "pass",
   "title": "Print orientation",
   "detail": "Best: +X up — 84 mm² of >45° overhang, 3951 mm² bed contact."
  },
  {
   "id": "mesh",
   "status": "pass",
   "title": "Tessellation fidelity",
   "detail": "Viewer/STL mesh volume differs from exact B-rep volume by 0.002 %."
  }
 ],
 "fixes": [],
 "saved": false
}
```

### 3. `check_strength`

Arguments:

```json
{
 "spec": {
  "spec_version": 1,
  "template": "bracket",
  "name": "Shelf bracket 4kg PETG",
  "material": "petg",
  "units": "mm",
  "params": {
   "base_length": 100,
   "upright_height": 100,
   "width": 40,
   "thickness": 6,
   "bend_radius": 8,
   "base_holes": 2,
   "upright_holes": 2,
   "hole_diameter": 5.5,
   "slotted_holes": false,
   "slot_length": 6,
   "gusset": true,
   "gusset_thickness": 6,
   "gusset_size": 70,
   "edge_fillet": 2,
   "edge_chamfer": 0
  },
  "features": []
 },
 "load_kg": 4,
 "quality": "fine"
}
```

Result:

```json
{
 "ok": true,
 "load": "39.2 N (≈ 4.00 kg)",
 "how_it_is_held": "Bolted to a wall through its 2 upright holes; the load pushes down on the shelf.",
 "component": "Bracket",
 "safety_factor": 49.6,
 "verdict": "holds with margin",
 "safety_factor_is": "tensile strength of PETG (50 MPa) ÷ the 99th-percentile von Mises stress; 2 or more counts as 'with margin', under 1.2 as 'likely to fail'",
 "stress_p99_mpa": 1.01,
 "stress_peak_mpa": 9.4,
 "max_deflection_mm": 0.17,
 "reaches_strength_at_n": 1945.6,
 "mesh": "37,115 10-node quadratic tetrahedrons, 2.9 mm, quality 'fine'",
 "equilibrium_error": 2.7e-13,
 "notes": [
  "Linear-static, small-displacement, isotropic material.",
  "FDM parts are anisotropic: strength across layers is often 50–70 % of the in-plane value — orient the print so the highest stress runs along the layers.",
  "The peak stress sits on sharp re-entrant corners or support edges, where linear elasticity predicts infinite stress; the 99th percentile is the robust figure."
 ]
}
```

**Claude:** Checks show no fixable warnings. Saving.

### 4. `save_design`

Arguments:

```json
{
 "spec": {
  "spec_version": 1,
  "template": "bracket",
  "name": "Shelf bracket 4kg PETG",
  "material": "petg",
  "units": "mm",
  "params": {
   "base_length": 100,
   "upright_height": 100,
   "width": 40,
   "thickness": 6,
   "bend_radius": 8,
   "base_holes": 2,
   "upright_holes": 2,
   "hole_diameter": 5.5,
   "slotted_holes": false,
   "slot_length": 6,
   "gusset": true,
   "gusset_thickness": 6,
   "gusset_size": 70,
   "edge_fillet": 2,
   "edge_chamfer": 0
  },
  "features": []
 },
 "name": "Shelf bracket 4kg PETG"
}
```

Result:

```json
{
 "ok": true,
 "saved": true,
 "view_url": "http://localhost:3000/s/Wue-GTf0yIDvAxtTHj-Igg",
 "name": "Shelf bracket 4kg PETG",
 "measured": {
  "size_mm": [
   100.0,
   40.0,
   100.0
  ],
  "volume_cm3": 61.133,
  "mass_g": 77.64,
  "material": "PETG (1.27 g/cm³)"
 },
 "checks_summary": "7 pass, 0 warn, 0 fail",
 "note": "Anyone with the link can view this design in 3D and download STEP and STL files from the page; it is read-only, and it is this exact version."
}
```

**Claude:** The bracket holds 4 kg with a safety factor of 49.6 in FORGE's fine-mesh FEA, well above your target of 2. Link (3D view, STEP and STL downloads): http://localhost:3000/s/Wue-GTf0yIDvAxtTHj-Igg

**Design:** PETG L-bracket with a triangular gusset.
- Size: 100 × 40 × 100 mm (base 100 mm, upright 100 mm, width 40 mm).
- Plate thickness: 6 mm.
- Inner bend radius: 8 mm.
- Gusset: 6 mm thick, 70 mm legs.
- Holes: 2 in the base and 2 in the upright, each 5.5 mm in diameter.
- Volume: 61.1 cm³ (exact, from the CAD solid).
- Mass: 77.6 g.
- Filament estimate: about 43.8 g. This assumes 3 perimeters and 20% infill. It is an estimate, not a slicer result.

**Strength at 4 kg (39.2 N):** The bracket is bolted to the wall through its 2 upright holes, and the load pushes down on the shelf.
- Stress: the 99th-percentile von Mises stress is 1.01 MPa, against 50 MPa tensile strength for PETG. The peak stress is 9.4 MPa, on sharp inside corners where linear FEA overstates stress.
- Deflection: 0.17 mm maximum.
- Failure load: FORGE puts the load at which it reaches the material's strength at about 1,946 N.

**Checks and fixes:** All 7 checks passed, with no warnings or failures, so there was nothing for FORGE to fix. The best print orientation is with the X axis up, which puts 84 mm² of the part in >45° overhang and 3,951 mm² on the bed.

**Layer strength:** The FEA treats the material as isotropic, but printed PETG is weaker across its layers, often 50–70% of its in-plane strength. Even at that reduced strength the margin is still large. Print it with the layers running along the bend, so the load doesn't pull the layers apart at the corner.

**Fasteners:** The 5.5 mm holes suit M5 screws. Use wall anchors rated for your wall type. FORGE did not check the anchors or the shelf attachment.

## The answer

The bracket holds 4 kg with a safety factor of 49.6 in FORGE's fine-mesh FEA, well above your target of 2. Link (3D view, STEP and STL downloads): http://localhost:3000/s/Wue-GTf0yIDvAxtTHj-Igg

**Design:** PETG L-bracket with a triangular gusset.
- Size: 100 × 40 × 100 mm (base 100 mm, upright 100 mm, width 40 mm).
- Plate thickness: 6 mm.
- Inner bend radius: 8 mm.
- Gusset: 6 mm thick, 70 mm legs.
- Holes: 2 in the base and 2 in the upright, each 5.5 mm in diameter.
- Volume: 61.1 cm³ (exact, from the CAD solid).
- Mass: 77.6 g.
- Filament estimate: about 43.8 g. This assumes 3 perimeters and 20% infill. It is an estimate, not a slicer result.

**Strength at 4 kg (39.2 N):** The bracket is bolted to the wall through its 2 upright holes, and the load pushes down on the shelf.
- Stress: the 99th-percentile von Mises stress is 1.01 MPa, against 50 MPa tensile strength for PETG. The peak stress is 9.4 MPa, on sharp inside corners where linear FEA overstates stress.
- Deflection: 0.17 mm maximum.
- Failure load: FORGE puts the load at which it reaches the material's strength at about 1,946 N.

**Checks and fixes:** All 7 checks passed, with no warnings or failures, so there was nothing for FORGE to fix. The best print orientation is with the X axis up, which puts 84 mm² of the part in >45° overhang and 3,951 mm² on the bed.

**Layer strength:** The FEA treats the material as isotropic, but printed PETG is weaker across its layers, often 50–70% of its in-plane strength. Even at that reduced strength the margin is still large. Print it with the layers running along the bend, so the load doesn't pull the layers apart at the corner.

**Fasteners:** The 5.5 mm holes suit M5 screws. Use wall anchors rated for your wall type. FORGE did not check the anchors or the shelf attachment.
