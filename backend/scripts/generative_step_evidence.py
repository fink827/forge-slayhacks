"""Evidence for the STEP export of generative results (forge/topopt/to_step.py).

    .venv/bin/python scripts/generative_step_evidence.py                  # writes docs/evidence/generative/step.md
    .venv/bin/python scripts/generative_step_evidence.py --keep /tmp/step  # also keep the STEP files
    .venv/bin/python scripts/generative_step_evidence.py --no-sweep        # only the default setting

Converts the four generated bracket meshes in docs/evidence/generative/ (bracket_box, bracket_part,
bracket_part_stress, bracket_tip: the STL files written by generative_evidence.py) into faceted
STEP solids exactly as the server does (`to_step.mesh_to_step`, checked against each run's
`checks.volume_mm3` in results.json), and records: triangles before and after, faces, how far the
faceted surface is from the mesh, the volume error, the file size and the time. Each file is then
read once more by a second program: gmsh, which ships its own build of the OpenCascade kernel.

Nothing here is AI: it is deterministic geometry code, and the solids are faceted (planar faces
approximating the generated surface), not smooth NURBS.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge.engine import is_watertight, mesh_signed_volume, read_stl  # noqa: E402
from forge.topopt import to_step  # noqa: E402

DIR = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "generative")
MESHES = ["bracket_box", "bracket_part", "bracket_part_stress", "bracket_tip"]
SWEEP = [3000, 6000, 12000, 24000]

GMSH_READ = """
import json, sys
import gmsh
gmsh.initialize(interruptible=False)
gmsh.option.setNumber("General.Terminal", 0)
gmsh.model.add("check")
tags = gmsh.model.occ.importShapes(sys.argv[1])
gmsh.model.occ.synchronize()
vols = [t for d, t in gmsh.model.getEntities(3)]
print(json.dumps({"volumes": len(vols), "faces": len(gmsh.model.getEntities(2)),
                  "volume_mm3": sum(gmsh.model.occ.getMass(3, t) for t in vols), "gmsh": gmsh.__version__}))
gmsh.finalize()
"""


def gmsh_read(data: bytes) -> dict | None:
    """Volume and face count of a STEP file according to gmsh (its own OpenCascade), in a
    separate process. None if gmsh isn't installed here."""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "g.step")
        with open(path, "wb") as fh:
            fh.write(data)
        try:
            out = subprocess.run([sys.executable, "-c", GMSH_READ, path], capture_output=True, text=True, timeout=600)
            return json.loads(out.stdout.strip().splitlines()[-1])
        except Exception as e:  # noqa: BLE001 — a missing second reader is reported, not fatal
            return {"error": f"{type(e).__name__}: {e}"}


def convert(name: str, expected: float, target: int, keep: str | None = None, second_reader: bool = False) -> dict:
    P, I = read_stl(os.path.join(DIR, f"{name}.stl"))
    assert is_watertight(I)
    wall, cpu = time.perf_counter(), time.process_time()
    data, rep = to_step.mesh_to_step(P, I, name, expected_volume_mm3=expected, target_triangles=target)
    rep["wall_s"], rep["cpu_s"] = time.perf_counter() - wall, time.process_time() - cpu
    rep["stl_volume_mm3"] = mesh_signed_volume(P, I)
    if second_reader and data:
        rep["gmsh"] = gmsh_read(data)
    if keep and data:
        os.makedirs(keep, exist_ok=True)
        with open(os.path.join(keep, f"{name}_generative.step"), "wb") as fh:
            fh.write(data)
    return rep


def machine() -> dict:
    out = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
           "cpus": os.cpu_count()}
    try:
        out["load_average_1m"] = round(os.getloadavg()[0], 1)
    except OSError:
        pass
    try:
        import OCP

        out["ocp"] = getattr(OCP, "__version__", "?")
    except Exception:  # noqa: BLE001
        pass
    return out


def row(cells: list) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def render(runs: dict, sweep: dict, mach: dict) -> str:
    L = ["# Generative design: STEP export — measured",
         "",
         "Regenerate with `cd backend && .venv/bin/python scripts/generative_step_evidence.py` (this file is its output).",
         "",
         "A generative result is a triangle mesh. `GET /api/generative/{job}/export.step` turns it into a STEP file "
         "holding one solid body. **The solid is faceted**: planar faces that approximate the generated surface, "
         "not smooth NURBS. It is made by deterministic geometry code (`backend/forge/topopt/to_step.py`), not by AI:",
         "",
         "1. the mesh's flat faces are found (exactly coplanar, connected triangles) and their planes kept;",
         "2. the mesh is simplified by quadric-error edge collapse to about "
         f"{to_step.TARGET_TRIANGLES:,} triangles — closed and manifold throughout (link condition), no flipped "
         "triangles, and vertices of a flat face never leave its plane;",
         "3. an OpenCascade solid is built on shared vertices and straight edges (no sewing): one planar face per "
         "triangle, and one planar face, with its holes, per flat face;",
         "4. the STEP file is written, read back, and delivered only if every check below passes.",
         "",
         "## Checks before delivery",
         "",
         row(["Check", "Limit", "Why this limit"]), row(["---"] * 3),
         row(["Solids in the re-read file", "exactly 1, valid (BRepCheck), closed shell", "it has to open as one body"]),
         row(["Volume, re-read STEP vs the simplified mesh", f"< {to_step.STEP_VOLUME_TOL * 100:g} %",
              "the same polyhedron: both volumes are exact, so only round-off separates them"]),
         row(["Volume, re-read STEP vs the result's `volume_mm3`", f"< {to_step.RESULT_VOLUME_TOL * 100:g} %",
              "the faceting allowance FORGE's STL export of a B-rep part also uses"]),
         row(["Distance between the faceted surface and the generated mesh, both ways",
              f"≤ {to_step.DEVIATION_EDGES:g} × the mesh's median edge length",
              "the median edge is half a voxel, which is how well a new free-form surface is known at all; the "
              "faceting stays within half of that"]),
         row(["Facets passing through other facets", "0", "a solid may not cut through itself"]),
         "",
         f"If the distance or self-intersection check fails, the simplification is redone with twice the "
         f"triangles (up to {to_step.MAX_ATTEMPTS} sizes in all), then the export is refused. A result that is "
         "only off in a few small places (a thin fin, which quadrics can't see), or cuts through itself in a "
         "few, is first redone once at the same size with those places left untouched. The distance is exact "
         "point-to-triangle distance: from every vertex of the generated mesh to the faceted surface, and from "
         "the faceted surface's vertices and a grid of points on its facets back to the generated mesh.",
         "",
         f"## The four bracket results at the default setting ({to_step.TARGET_TRIANGLES:,} triangles)",
         "",
         row(["Mesh", "Triangles in", "Triangles out", "Faces in the STEP", "of them whole flat faces",
              "Max distance (mm)", "Mean distance (mm)", "Limit (mm)", "Volume vs result", "STEP vs simplified mesh",
              "File", "Time (wall / CPU)"]),
         row(["---"] * 12)]
    for name, r in runs.items():
        far = max(r["deviation_max_mm"], r["deviation_back_max_mm"])
        L.append(row([f"`{name}`", f"{r['triangles_in']:,}", f"{r['triangles']:,}", f"{r['faces']:,}",
                      f"{r['flat_faces']} ({r['triangles_in_flat_faces']} triangles)", f"{far:.3f}",
                      f"{r['deviation_mean_mm']:.4f}", f"{r['deviation_limit_mm']:.3f}",
                      f"{r['volume_error_pct']:.3f} %", f"{r['step_vs_simplified_pct']:.1e} %",
                      f"{r['bytes'] / 1e6:.2f} MB", f"{r['wall_s']:.1f} s / {r['cpu_s']:.1f} s"]))
    L += ["",
          "Every row: 1 solid, valid, closed shell, 0 self-intersections, delivered at the first attempt: "
          + ("yes" if all(r["ok"] and len(r["attempts"]) == 1 and r["reimported_solids"] == 1 and r["all_valid"]
                          and r["closed"] and r["self_intersections"] == 0 for r in runs.values()) else "**NO — see below**")
          + ".",
          "",
          "\"Max distance\" is the larger of the two directions; \"mean\" is over the generated mesh's vertices. "
          "\"Volume vs result\" compares the re-read STEP with `checks.volume_mm3` of the run in `results.json`.",
          "",
          "Where the time goes (seconds):",
          "",
          row(["Mesh", "Find flat faces", "Simplify", "Measure distance", "Self-intersection", "Build solid",
               "Write STEP", "Read back and check"]),
          row(["---"] * 8)]
    for name, r in runs.items():
        s = r["seconds"]
        L.append(row([f"`{name}`"] + [f"{s.get(k, 0):.2f}" for k in ("flat_faces", "simplify", "measure",
                                                                    "self_intersection", "solid", "write", "read_back")]))
    if any("gmsh" in r for r in runs.values()):
        L += ["",
              "## Read by a second program",
              "",
              "The same files read by gmsh, which ships its own build of the OpenCascade kernel (not the one that "
              "wrote them):",
              "",
              row(["Mesh", "Volumes found", "Faces", "Volume (mm³)", "vs FORGE's re-read"]), row(["---"] * 5)]
        for name, r in runs.items():
            g = r.get("gmsh") or {}
            if "error" in g or not g:
                L.append(row([f"`{name}`", "not read: " + g.get("error", "gmsh missing"), "", "", ""]))
            else:
                L.append(row([f"`{name}`", g["volumes"], f"{g['faces']:,}", f"{g['volume_mm3']:.3f}",
                              f"{abs(g['volume_mm3'] / r['reimported_volume_mm3'] - 1) * 100:.1e} %"]))
        ver = next((r["gmsh"].get("gmsh") for r in runs.values() if r.get("gmsh") and "gmsh" in r["gmsh"]), None)
        if ver:
            L += ["", f"gmsh {ver}. Both readers are OpenCascade; no other CAD kernel has read these files (see Limits)."]
    if sweep:
        L += ["",
              "## Why 6,000 triangles",
              "",
              "The same four meshes at other targets (max distance in mm, both ways / file size / CPU time):",
              "",
              row(["Target"] + [f"`{n}`" for n in runs]), row(["---"] * (1 + len(runs)))]
        for t in sorted(sweep):
            cells = []
            for name in runs:
                r = sweep[t][name]
                far = max(r["deviation_max_mm"], r["deviation_back_max_mm"])
                note = "" if r["ok"] and len(r["attempts"]) == 1 else \
                    (f" ({len(r['attempts'])} tries, {r['triangles']:,} triangles)" if r["ok"] else " (**refused**)")
                cells.append(f"{far:.3f} / {r['bytes'] / 1e6:.1f} MB / {r['cpu_s']:.0f} s{note}")
            L.append(row([f"{t:,}"] + cells))
        L += ["",
              "The file grows by about 1 MB per 1,000 faces (each face is written as a plane, a loop and its "
              "lines). 6,000 keeps every one of these within its limit at the first try with a 6 MB file; "
              "below that a result can exceed the limit and is redone (the number of tries is shown)."]
    L += ["",
          "## Limits, stated plainly",
          "",
          "- **Faceted, not smooth.** Every face is a plane. Curved surfaces, including the round bores, are "
          "polygons in the STEP file; a CAD tool will not recognise a bore as a cylinder. Flat faces of the "
          "original part are single planar faces, with holes as inner loops.",
          "- **Deviation.** The faceted surface is within the distances in the table of the generated mesh, which "
          "itself follows the voxels to about half a voxel. The STEP file is not more accurate than the mesh.",
          "- **Size.** About 6 MB at the default; large for a part of this size, because a faceted solid has "
          "thousands of faces. FORGE's own STEP import (12 MB, 6,000 faces) is at its limit with these files.",
          "- **Time.** The conversion runs on one core, so CPU time is the guide (wall time is longer when the "
          "machine is busy with other work" + (f", as it was here: 1-minute load average {mach['load_average_1m']} on "
                                              f"{mach['cpus']} cores" if mach.get("load_average_1m", 0) > 0.5 * (mach.get("cpus") or 1) else "")
          + "). On the 2-vCPU server expect roughly two to three times the CPU times above; that is an estimate, "
          "not a measurement.",
          "- **Readers.** The files were written by OpenCascade and read back by OpenCascade (FORGE's kernel, and "
          "gmsh's own build). They have not been opened in SolidWorks, Fusion, Onshape, NX or FreeCAD here. They "
          "use only the most common STEP entities (AP214 advanced B-rep: planes, lines, vertex points).",
          "- **Not parametric.** It is a solid to measure, mate, section or cut in CAD, not a model to edit by "
          "parameters.",
          "",
          "## Machine",
          "",
          "```json", json.dumps(mach, indent=1), "```",
          ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(DIR, "step.md"))
    ap.add_argument("--json", default=None, help="also write every number as JSON here")
    ap.add_argument("--keep", default=None, help="directory to keep the STEP files in (not kept by default)")
    ap.add_argument("--no-sweep", action="store_true", help="skip the other triangle targets")
    args = ap.parse_args()
    missing = [m for m in MESHES if not os.path.exists(os.path.join(DIR, f"{m}.stl"))]
    if missing:
        sys.exit("missing input mesh(es): " + ", ".join(m + ".stl" for m in missing) + " in docs/evidence/generative/. "
                 "bracket_part.stl and bracket_part_stress.stl are over 5 MB and are not in the public copy. "
                 "Regenerate them with `cd backend && .venv/bin/python scripts/generative_evidence.py` "
                 "(a long run: it writes docs/evidence/generative/*.stl), then run this script again.")
    with open(os.path.join(DIR, "results.json")) as fh:
        results = json.load(fh)["runs"]
    mach = machine()
    runs, sweep = {}, {}
    for name in MESHES:
        expected = float(results[name]["checks"]["volume_mm3"])
        runs[name] = convert(name, expected, to_step.TARGET_TRIANGLES, keep=args.keep, second_reader=True)
        r = runs[name]
        print(f"{name}: {r['triangles_in']:,} -> {r['triangles']:,} triangles, {r.get('faces', 0):,} faces, "
              f"{r['bytes'] / 1e6:.2f} MB, max {max(r['deviation_max_mm'], r['deviation_back_max_mm']):.3f} mm, "
              f"volume {r.get('volume_error_pct', float('nan')):.3f} %, {r['wall_s']:.1f} s, ok={r['ok']} {r['failed']}",
              flush=True)
    if not args.no_sweep:
        for t in SWEEP:
            sweep[t] = {}
            for name in MESHES:
                sweep[t][name] = runs[name] if t == to_step.TARGET_TRIANGLES else \
                    convert(name, float(results[name]["checks"]["volume_mm3"]), t)
                print(f"  sweep {t}: {name} ok={sweep[t][name]['ok']} {sweep[t][name]['wall_s']:.1f} s", flush=True)
    with open(args.out, "w") as fh:
        fh.write(render(runs, sweep, mach))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"runs": runs, "sweep": sweep, "machine": mach}, fh, indent=1, default=float)
    print("wrote", args.out)
    if not all(r["ok"] for r in runs.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
