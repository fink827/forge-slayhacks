"""Hero demos for generative design: runs, numbers, pictures and print files.

    .venv/bin/python scripts/generative_evidence.py                 # all demos, high resolution
    .venv/bin/python scripts/generative_evidence.py --only bracket_box --resolution fast

Everything lands in docs/evidence/generative/:

- results.json   every number of every run (inputs, optimiser history, mesh checks, the
                 independent FEA of the result and of the original part, timings, machine)
- README.md      a table per demo, regenerated from results.json
- <demo>.png     original and generated part, and the verification stress map
- <demo>.3mf     the generated mesh (plus .stl for the bracket, for the print test)

The numbers quoted anywhere else (Devpost, README) must come from this file's results.json.
Needs matplotlib (development-only extra) for the pictures.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import subprocess
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge.engine import build_components, fast_diag, tessellate  # noqa: E402
from forge.fea import suggest  # noqa: E402
from forge.spec import default_spec  # noqa: E402
from forge.topopt import analyse, optimize, pipeline  # noqa: E402
from forge.topopt.benchmarks import mbb  # noqa: E402
from forge.topopt.reconstruct import reconstruct, stl_bytes, threemf_bytes  # noqa: E402

OUT = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "generative")
ORANGE, GREY = np.array([1.0, 0.48, 0.24]), np.array([0.72, 0.76, 0.80])


# ----------------------------------------------------------------------------- pictures
def _turbo(t: np.ndarray) -> np.ndarray:
    x = np.clip(t, 0, 1)
    r = 0.13572138 + x * (4.6153926 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))
    g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))
    b = 0.1066733 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))
    return np.clip(np.stack([r, g, b], axis=-1), 0, 1)


def _panel(ax, P, I, lo, hi, elev, azim, color=None, vertex_values=None, title=""):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    tri = P[I]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-20
    e, a = np.radians(elev), np.radians(azim - 35)
    light = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e) + 0.6])
    shade = 0.38 + 0.62 * np.clip(n @ (light / np.linalg.norm(light)), 0, 1)
    base = _turbo(vertex_values[I].mean(axis=1)) if vertex_values is not None else np.tile(color, (len(I), 1))
    ax.add_collection3d(Poly3DCollection(tri, facecolors=np.c_[base * shade[:, None], np.ones(len(I))], edgecolor="none"))
    ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])  # noqa: E702
    ax.set_box_aspect(np.maximum(hi - lo, 1e-6))
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    ax.set_title(title, fontsize=10)


def render(path: str, title: str, original, generated, stress=None, view=(24, -58)) -> None:
    """original / generated: (P, I). stress: (P, I, von Mises per vertex, p99)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    panels = [("original (exact B-rep, tessellated)", original, GREY, None)] if original is not None else []
    panels.append(("generated mesh", generated, ORANGE, None))
    if stress is not None:
        panels.append((f"verification FEA: von Mises, scale 0 – {stress[3]:.3g} MPa (p99)", stress[:2], None, stress[2] / stress[3]))
    allp = np.concatenate([p[1][0] for p in panels])
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    fig = plt.figure(figsize=(6.2 * len(panels), 5.6), dpi=130)
    for k, (name, (P, I), color, vals) in enumerate(panels):
        _panel(fig.add_subplot(1, len(panels), k + 1, projection="3d"), P, I, lo, hi, view[0], view[1], color, vals, name)
    fig.suptitle(title, fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _dec(mesh: dict):
    P = np.frombuffer(base64.b64decode(mesh["positions"]), np.float32).reshape(-1, 3).astype(np.float64)
    I = np.frombuffer(base64.b64decode(mesh["indices"]), np.uint32).reshape(-1, 3).astype(np.int64)
    return P, I


# ----------------------------------------------------------------------------- part demos
def bracket_spec() -> dict:
    s = default_spec("bracket")
    s["material"] = "pla"
    s["name"] = "L-bracket (default)"
    return s


def plate_spec() -> dict:
    s = default_spec("mounting_plate")
    s["material"] = "pla"
    s["name"] = "NEMA 17 motor-mount plate"
    s["params"].update(length=80, width=60, thickness=5, corner_radius=4, corner_holes=True, corner_hole_diameter=4.3,
                       corner_hole_inset=6, pattern="grid", grid_rows=2, grid_cols=2, grid_spacing_x=31,
                       grid_spacing_y=31, pattern_hole_diameter=3.4, center_hole_diameter=22)
    return s


def _holes(spec: dict, pred) -> list[int]:
    from forge.fea import _faces_info

    _, (c, *_) = build_components(spec)
    return [f["id"] for f in _faces_info(c.shape) if f.get("hole") and pred(f)]


def demo_bracket(domain: str, load: str = "shelf"):
    s = bracket_spec()
    g = suggest(s)
    if load == "shelf":
        faces, what = g["load_faces"], "49.05 N (5 kg) pushing down on the whole shelf"
    else:  # the small end face of the shelf, the far tip of the bracket
        _, (c, *_) = build_components(s)
        faces = [i for i, f in enumerate(c.shape.Faces()) if f.geomType() == "PLANE" and abs(f.Center().x - 40) < 1e-6]
        what = "49.05 N (5 kg) pulling down on the end face of the shelf (the tip)"
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": faces, "force_n": 49.05, "direction": [0, 0, -1]}]}
    desc = f"Bolted to a wall through its two upright holes (fully fixed bore walls); {what}. PLA."
    return s, setup, {"target": {"mass_fraction": 0.6}, "domain": domain, "min_member_mm": 2.0}, desc


def demo_plate():
    s = plate_spec()
    corners = _holes(s, lambda f: abs(f["radius"] - 2.15) < 1e-6)
    motor = _holes(s, lambda f: abs(f["radius"] - 1.7) < 1e-6)
    assert len(corners) == 4 and len(motor) == 4, (corners, motor)
    setup = {"fixtures": corners,
             "loads": [{"faces": motor, "force_n": 60.0, "direction": [1, 0, 0]},  # belt tension, in the plate's plane
                       {"faces": motor, "force_n": 3.5, "direction": [0, 0, -1]}]}  # the motor's weight (≈ 0.36 kg)
    desc = ("80 × 60 × 5 mm plate, 22 mm pilot hole and a 31 mm NEMA 17 pattern. Bolted at its four M4 corner holes; "
            "on the four M3 motor holes a 60 N side load in the plate's plane (belt tension) plus the motor's 3.5 N "
            "weight normal to the plate. PLA.")
    return s, setup, {"target": {"mass_fraction": 0.5}, "domain": "part", "min_member_mm": 2.0}, desc


def demo_print(enforce: bool):
    """The bounding-box bracket again, printed with its wall face on the bed (layers stack along +x):
    once with the overhang rule in the optimisation, once only measured against it."""
    s, setup, options, desc = demo_bracket("bbox")
    options = {**options, **({"overhang": "+x"} if enforce else {"overhang_report": "+x"})}
    desc += (" Print direction +x (the wall face on the bed): "
             + ("the 45° overhang rule is part of the optimisation." if enforce else "measured only, not enforced."))
    return s, setup, options, desc


def demo_stress():
    """The part-only bracket again with "Limit stress" on, aiming for a safety factor of 5."""
    s, setup, options, desc = demo_bracket("part")
    return s, setup, {**options, "target_sf": 5.0}, desc + " Limit stress: aim for a safety factor of 5."


def percentile_floor(spec: dict, setup: dict, options: dict) -> dict:
    """Why a percentile safety factor falls when material is removed, from the solid part's own
    voxel stresses (the optimiser's grid and solver, every voxel solid): if a design keeps a
    fraction f of the voxels and the part's hottest voxels stay exactly as they are, its 99th
    percentile is the stress of the solid part's (1 % · f · N)-th hottest voxel."""
    from forge.topopt.problem import problem_from_part
    from forge.topopt.solver import Simp

    pp = problem_from_part(spec, setup, options)
    sim = Simp(pp.problem)
    sig = np.sort(sim.solid_stress(sim.solve(np.ones(sim.n), rtol=1e-9)).max(axis=1))[::-1]
    strength = float(pp.material.get("yield_mpa") or pp.material["tensile_mpa"])
    return {"voxels": int(sim.n), "strength_mpa": strength,
            "rows": [{"mass_fraction": f, "p99_mpa": float(sig[int(round(0.01 * f * sim.n))]),
                      "safety_factor": strength / float(sig[int(round(0.01 * f * sim.n))])}
                     for f in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5)]}


# demos added after the first evidence set: they carry their own machine stamp, so running one
# doesn't re-date the earlier runs
LATER_DEMOS = ("bracket_part_stress",)

PART_DEMOS = {
    "bracket_part_stress": ("L-bracket, material removed from the part only, with the stress limit", demo_stress, (22, -58)),
    "bracket_box": ("L-bracket, free to grow in its bounding box", lambda: demo_bracket("bbox"), (22, -58)),
    "bracket_part": ("L-bracket, material removed from the part only", lambda: demo_bracket("part"), (22, -58)),
    "bracket_tip": ("L-bracket, load on the tip, bounding box", lambda: demo_bracket("bbox", "tip"), (22, -58)),
    "plate": ("NEMA 17 motor-mount plate", demo_plate, (52, -64)),
    "print_free": ("L-bracket in its bounding box, no print rule (overhangs measured along +x)", lambda: demo_print(False), (22, -58)),
    "print_ready": ("L-bracket in its bounding box, designed to print along +x without supports", lambda: demo_print(True), (22, -58)),
}


def run_part(name: str, resolution: str, verify_quality: str) -> dict:
    title, make, view = PART_DEMOS[name]
    spec, setup, options, desc = make()
    options = {**options, "resolution": resolution, "verify_quality": verify_quality}
    events = {"iters": 0}
    t = time.perf_counter()
    r = pipeline.run(spec, setup, options, lambda e: events.__setitem__("iters", events["iters"] + (e["type"] == "iter")))
    seconds = time.perf_counter() - t
    _, (c, *_) = build_components(spec)
    tess = tessellate(c.shape, fast_diag(c.shape))
    P, I = _dec(r["mesh"])
    v = r["verification"]
    stress = None
    if v.get("surface"):
        sp, si = _dec(v["surface"])
        vm = np.frombuffer(base64.b64decode(v["surface"]["von_mises"]), np.float32).astype(np.float64)
        stress = (sp, si, vm, v["results"]["p99_von_mises_mpa"])
    m = r["mass"]
    render(os.path.join(OUT, f"{name}.png"),
           f"{title}: {m['original_g']:.2f} g → {m['generated_g']:.2f} g (−{m['saved_pct']:.1f} %), verified safety factor "
           f"{v['results']['safety_factor_p99']:.2f} (original {v['original']['safety_factor_p99']:.2f})",
           (tess["_P"].astype(np.float64), tess["_I"].astype(np.int64)), (P, I), stress, view)
    with open(os.path.join(OUT, f"{name}.3mf"), "wb") as fh:
        fh.write(threemf_bytes(P, I, f"FORGE generative mesh (not B-rep): {spec['name']}"))
    if name.startswith("bracket"):
        with open(os.path.join(OUT, f"{name}.stl"), "wb") as fh:
            fh.write(stl_bytes(P, I, f"FORGE generative mesh (not B-rep): {spec['name']}"))
    out = {k: r[k] for k in ("problem", "material", "optimisation", "prediction", "checks", "report", "mass", "notes", "timing_s")}
    out["verification"] = {k: v[k] for k in v if k != "surface"}
    out["overhang"] = r.get("overhang")
    if r.get("stress_limit"):
        out["stress_limit"] = r["stress_limit"]
        out["percentile_floor"] = percentile_floor(spec, setup, options)
    out.update(title=title, description=desc, spec=spec, setup=setup,
               options={k: options[k] for k in ("target", "domain", "min_member_mm", "resolution", "verify_quality",
                                                 "overhang", "overhang_report", "target_sf") if k in options},
               triangles=r["mesh"]["triangle_count"], wall_seconds=round(seconds, 1),
               files=[f"{name}.png", f"{name}.3mf"] + ([f"{name}.stl"] if name.startswith("bracket") else []))
    return out


# ----------------------------------------------------------------------------- the textbook MBB beam
def run_mbb(resolution: str) -> dict:
    shape = {"high": (120, 20, 40), "fast": (72, 12, 24), "draft": (48, 8, 16)}[resolution]
    p = mbb(*shape, volfrac=0.3, rmin=1.5, roller=True)
    t = time.perf_counter()
    r = optimize(p)
    seconds = time.perf_counter() - t
    uniform = analyse(p, np.full(p.shape, p.volfrac))["compliances"][0]
    solid = analyse(p)["compliances"][0]
    rho = r["density"]
    hi = (np.array(p.shape) * p.h).tolist()
    m = reconstruct(p, rho, boundary={"kind": "box", "min": [0, 0, 0], "max": hi})
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(14, 4.8), dpi=130)
    ax = fig.add_subplot(1, 2, 1)
    ax.imshow(rho.mean(axis=1).T, origin="lower", cmap="gray_r", vmin=0, vmax=1, extent=(0, p.shape[0], 0, p.shape[2]))
    ax.set_title("side view: mean density through the width")
    ax.set_xlabel("x (voxels): line load at the top centre, bottom end edges held vertically, free to slide in x")
    _panel(fig.add_subplot(1, 2, 2, projection="3d"), m["P"], m["I"], m["P"].min(axis=0), m["P"].max(axis=0), 20, -62, ORANGE,
           None, "reconstructed mesh")
    fig.suptitle(f"MBB beam {shape[0]}×{shape[1]}×{shape[2]} ({int(np.prod(shape)) // 1000}k voxels), 30 % volume: "
                 f"{r['iterations']} iterations, {seconds:.0f} s; compliance {r['compliance'] / uniform:.3f} × the "
                 "same material spread uniformly", fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "mbb.png"))
    plt.close(fig)
    with open(os.path.join(OUT, "mbb.3mf"), "wb") as fh:
        fh.write(threemf_bytes(m["P"], m["I"], "FORGE generative mesh (not B-rep): MBB beam"))
    return {
        "title": "Textbook MBB beam (solver validation)",
        "description": "Unit modulus, ν = 0.3, unit load: a line load across the width at the top centre; both bottom end "
                       "edges held vertically and across the width, free to slide along the beam (one node held in x). "
                       "Volume fraction 0.3, filter radius 1.5 voxels, p = 3, β = 1→2→4→8.",
        "shape_xyz": list(shape), "voxels": int(np.prod(shape)), "dofs": r["dofs"], "solver": r["solver"],
        "iterations": r["iterations"], "converged": r["converged"], "wall_seconds": round(seconds, 1),
        "timing": r["timing"], "compliance": r["compliance"], "volume_fraction": r["volume_fraction"],
        "gray_level": r["gray_level"], "compliance_uniform_same_volume": uniform, "compliance_solid": solid,
        "ratio_vs_uniform": r["compliance"] / uniform, "ratio_vs_solid": r["compliance"] / solid,
        "mirror_symmetry_error_x": float(np.abs(rho - rho[::-1]).max()),
        "mirror_symmetry_error_y": float(np.abs(rho - rho[:, ::-1]).max()),
        "history": r["history"], "mesh_checks": m["checks"], "triangles": m["triangles"],
        "files": ["mbb.png", "mbb.3mf"],
    }


# ----------------------------------------------------------------------------- README
def readme(doc: dict) -> str:
    L = ["# Generative design: evidence", "",
         "Produced by `backend/scripts/generative_evidence.py`; every number below is copied from `results.json`, "
         "which that script wrote from real runs on the machine named at the bottom. Nothing here is hand-edited.", ""]
    runs = doc["runs"]
    if "mbb" in runs:
        m = runs["mbb"]
        L += [f"## {m['title']}", "", m["description"], "", "![MBB beam](mbb.png)", "",
              "| | |", "|---|---|",
              f"| Grid | {m['shape_xyz'][0]}×{m['shape_xyz'][1]}×{m['shape_xyz'][2]} = {m['voxels']:,} voxels, {m['dofs']:,} dofs |",
              f"| Run | {m['iterations']} iterations, {m['wall_seconds']} s ({m['solver']}){', converged' if m['converged'] else ', stopped at the iteration cap'} |",
              f"| Compliance | {m['compliance']:.4g} — {m['ratio_vs_uniform']:.3f} × the same material spread uniformly, {m['ratio_vs_solid']:.2f} × the solid beam |",
              f"| Volume fraction | {m['volume_fraction']:.4f} (target 0.3) |",
              f"| Mirror symmetry of the density | {m['mirror_symmetry_error_x']:.1e} along the beam, {m['mirror_symmetry_error_y']:.1e} across it |",
              f"| Grey level | {m['gray_level']:.3f} (0 = black and white) |",
              f"| Reconstructed mesh | {m['triangles']:,} triangles, watertight: {m['mesh_checks']['watertight']}, volume {m['mesh_checks']['volume_error_pct']:+.2f} % vs voxels |", ""]
    for name in ("bracket_box", "bracket_part", "bracket_tip", "plate"):
        if name not in runs:
            continue
        r = runs[name]
        v, m, c, o = r["verification"], r["mass"], r["checks"], r["optimisation"]
        res, org, cmp_ = v["results"], v["original"], v["comparison"]
        L += [f"## {r['title']}", "", r["description"], "",
              f"Target: {100 * r['options']['target']['mass_fraction']:.0f} % of the original mass; design space: "
              f"{'bounding box' if r['options']['domain'] == 'bbox' else 'the part itself'}; minimum member {r['options']['min_member_mm']} mm; "
              f"{r['problem']['voxels']:,} voxels of {r['problem']['voxel_mm']:.2f} mm.", "", f"![{r['title']}]({name}.png)", "",
              "| | Original part | Generated |", "|---|---|---|",
              f"| Mass | {m['original_g']:.2f} g | **{m['generated_g']:.2f} g (−{m['saved_pct']:.1f} %)** |",
              f"| Safety factor (p99 von Mises vs {v['material']['strength_mpa']:.0f} MPa) | {org['safety_factor_p99']:.2f} | **{res['safety_factor_p99']:.2f}** |",
              f"| von Mises, 99th percentile | {org['p99_von_mises_mpa']:.2f} MPa | {res['p99_von_mises_mpa']:.2f} MPa |",
              f"| von Mises, peak | {org['max_von_mises_mpa']:.1f} MPa | {res['max_von_mises_mpa']:.1f} MPa |",
              f"| Max deflection | {org['max_displacement_mm']:.4g} mm | {res['max_displacement_mm']:.4g} mm |",
              f"| Stiffness (same load, max deflection) | 1 | **× {cmp_['stiffness_ratio']:.3g}** |", "",
              f"- Verification: {v['label']}; {v['mesh']['elements']:,} elements, {v['mesh']['dofs']:,} dofs; "
              f"reactions balance the load to {res.get('equilibrium_error', float('nan')):.0e}; mapped load area "
              f"{100 * v['mapping']['load_area_ratio']:.0f} % and fixed area {100 * v['mapping']['fixed_area_ratio']:.0f} % of the originals.",
              f"- The optimiser's own voxel model predicted a max deflection of {r['prediction']['max_displacement_mm'][0]:.4g} mm "
              f"({100 * (res['max_displacement_mm'] / r['prediction']['max_displacement_mm'][0] - 1):+.1f} % in the independent FEA).",
              f"- Mesh: {r['triangles']:,} triangles, watertight, {c['shells']} shell, volume {c['volume_error_pct']:+.2f} % vs the voxels, "
              f"thinnest wall {c['min_wall_mm']:.2f} mm (ray cast), {c['exact_holes']} exact bores.",
              f"- Run: {o['iterations']} iterations{' (converged)' if o['converged'] else ' (iteration cap)'}; "
              f"{r['timing_s']['optimise']:.0f} s optimise + {r['timing_s']['reconstruct']:.0f} s mesh + {r['timing_s']['verify']:.0f} s verify "
              f"= {r['timing_s']['total']:.0f} s."]
        L += [f"- Note: {n}" for n in r["notes"] + [n for n in v["notes"] if "covers" in n]]
        L += ["", "Files: " + ", ".join(f"`{f}`" for f in r["files"]), ""]
    if "print_free" in runs and "print_ready" in runs:
        a, b = runs["print_free"], runs["print_ready"]
        oa, ob = a["overhang"], b["overhang"]
        va, vb = a["verification"], b["verification"]
        L += ["## Designed for the printer: the overhang rule", "",
              "The same bracket and load as above (bounding-box design space, 60 % mass), printed with its wall face on "
              "the bed so the layers stack along +x. Left: no print rule, overhangs only measured. Right: the 45° overhang "
              "rule (Langelaar's additive-manufacturing filter) is part of the optimisation, so every voxel has to rest on "
              "material in the layer below. The material kept around supports, loads and holes is exempt from the rule.", "",
              "| No print rule | With the overhang rule |", "|---|---|",
              "| ![no print rule](print_free.png) | ![with the overhang rule](print_ready.png) |", "",
              "| | No print rule | With the overhang rule |", "|---|---|---|",
              f"| Solid voxels with nothing below them (kept regions excluded) | {oa['unsupported_voxels']:,} of {oa['solid_voxels']:,} | **{ob['unsupported_voxels']:,} of {ob['solid_voxels']:,}** |",
              f"| Kept (exempt) voxels with nothing below them | {oa['unsupported_kept_voxels']:,} | {ob['unsupported_kept_voxels']:,} |",
              f"| Mesh area facing down within {ob['limit_deg']:.0f}° of horizontal, off the bed | {oa['overhang_area_mm2']:.0f} mm² ({100 * oa['overhang_area_mm2'] / oa['surface_area_mm2']:.1f} % of the surface) | **{ob['overhang_area_mm2']:.0f} mm² ({100 * ob['overhang_area_mm2'] / ob['surface_area_mm2']:.1f} %)** |",
              f"| Bed contact | {oa['plate_contact_mm2']:.0f} mm² | {ob['plate_contact_mm2']:.0f} mm² |",
              f"| Mass | {a['mass']['generated_g']:.2f} g | {b['mass']['generated_g']:.2f} g |",
              f"| Verified max deflection | {va['results']['max_displacement_mm']:.4g} mm | {vb['results']['max_displacement_mm']:.4g} mm |",
              f"| Verified safety factor (p99) | {va['results']['safety_factor_p99']:.2f} | {vb['results']['safety_factor_p99']:.2f} |",
              f"| Stiffness vs the original part | × {va['comparison']['stiffness_ratio']:.3g} | × {vb['comparison']['stiffness_ratio']:.3g} |",
              f"| Optimiser run | {a['timing_s']['optimise']:.0f} s | {b['timing_s']['optimise']:.0f} s |", "",
              "The voxel rule is exact on the optimised voxels. The mesh figure is measured on the smoothed, exported "
              "surface with a 5° margin, so it also counts the exempt kept regions and faces that sit right at the limit.", ""]
    if "bracket_part_stress" in runs and "bracket_part" in runs:
        a, b = runs["bracket_part"], runs["bracket_part_stress"]
        va, vb, sl, fl = a["verification"], b["verification"], b["stress_limit"], b["percentile_floor"]
        ra, rb, org = va["results"], vb["results"], vb["original"]
        row60 = next(r for r in fl["rows"] if abs(r["mass_fraction"] - b["options"]["target"]["mass_fraction"]) < 1e-9)
        L += ["## Limit stress: the part-only bracket again", "",
              "The same bracket, load, design space and mass target as \"material removed from the part only\" above, "
              f"with \"Limit stress\" on and a safety-factor target of {sl['target_sf']:g} (99th-percentile von Mises ≤ "
              f"{sl['limit_mpa']:.1f} MPa). The first two stages of the run are the same stiffness-only optimisation; from "
              f"iteration {sl['from_iteration']} the optimiser also holds down a p-norm (p = {sl['p']:g}) of its voxel "
              "stresses, rescaled every iteration to their 99th percentile. Both results are checked by the same "
              "independent FEA.", "", f"![{b['title']}](bracket_part_stress.png)", "",
              "| | Original part | Stiffness only | With the stress limit |", "|---|---|---|---|",
              f"| Mass | {a['mass']['original_g']:.2f} g | {a['mass']['generated_g']:.2f} g | {b['mass']['generated_g']:.2f} g |",
              f"| Verified safety factor (p99) | {org['safety_factor_p99']:.2f} | {ra['safety_factor_p99']:.2f} | **{rb['safety_factor_p99']:.2f}** |",
              f"| von Mises, 99th percentile | {org['p99_von_mises_mpa']:.2f} MPa | {ra['p99_von_mises_mpa']:.2f} MPa | {rb['p99_von_mises_mpa']:.2f} MPa |",
              f"| von Mises, peak | {org['max_von_mises_mpa']:.1f} MPa | {ra['max_von_mises_mpa']:.1f} MPa | **{rb['max_von_mises_mpa']:.1f} MPa** |",
              f"| Max deflection | {org['max_displacement_mm']:.4g} mm | {ra['max_displacement_mm']:.4g} mm | {rb['max_displacement_mm']:.4g} mm |",
              f"| Compliance in the optimiser's voxel model | | {a['optimisation']['compliance']:.4g} N·mm | {b['optimisation']['compliance']:.4g} N·mm |",
              f"| Optimiser run | | {a['timing_s']['optimise']:.0f} s | {b['timing_s']['optimise']:.0f} s |", "",
              f"- **The target of {sl['target_sf']:g} was {'reached' if sl['reached'] else 'not reached'}**: verified "
              f"{sl['verified_sf']:.2f}. The optimiser's own voxel model reads {sl['optimiser_sf']:.2f} "
              f"({sl['optimiser_mpa']:.2f} MPa against the {sl['limit_mpa']:.1f} MPa limit).",
              f"- What the limit cost: max deflection {100 * (rb['max_displacement_mm'] / ra['max_displacement_mm'] - 1):+.0f} %, "
              f"voxel-model compliance {100 * (b['optimisation']['compliance'] / a['optimisation']['compliance'] - 1):+.0f} %, "
              f"optimiser time {a['timing_s']['optimise']:.0f} s → {b['timing_s']['optimise']:.0f} s. Mass: "
              f"{b['mass']['generated_g']:.2f} g against a target of {b['mass']['target_g']:.2f} g.",
              f"- Verification: {vb['label']}; {vb['mesh']['elements']:,} elements, {vb['mesh']['dofs']:,} dofs; mapped load "
              f"area {100 * vb['mapping']['load_area_ratio']:.0f} % and fixed area {100 * vb['mapping']['fixed_area_ratio']:.0f} % of the originals.",
              f"- Mesh: {b['triangles']:,} triangles, watertight, {b['checks']['shells']} shell, thinnest wall "
              f"{b['checks']['min_wall_mm']:.2f} mm (ray cast). Run: {b['optimisation']['iterations']} iterations"
              f"{' (converged)' if b['optimisation']['converged'] else ' (iteration cap)'}."]
        L += [f"- Note: {n}" for n in b["notes"]]
        L += ["", "### Why a percentile safety factor falls when material is removed", "",
              "The safety factor uses the 99th percentile of the stress over the material that is left. The bracket's "
              "highest stress is at the root of its upright wall, and in the part-only design space the optimiser cannot "
              "add material there. Take away lightly stressed material and the same hot region is a larger share of what "
              "remains, so the percentile rises even if no stress anywhere goes up. From the solid part's own voxel "
              f"stresses ({fl['voxels']:,} voxels, the optimiser's grid and solver), leaving its hottest voxels exactly as they are:", "",
              "| Mass kept | 99th-percentile stress | Safety factor |", "|---|---|---|",
              *[f"| {100 * r['mass_fraction']:.0f} % | {r['p99_mpa']:.2f} MPa | {r['safety_factor']:.2f} |" for r in fl["rows"]], "",
              f"So at {100 * row60['mass_fraction']:.0f} % mass a safety factor of about {row60['safety_factor']:.1f} is the most "
              "this voxel model allows without lowering the stress at the wall root itself, which removing material "
              "cannot do. The voxel model and the independent FEA don't read exactly the same stress, so compare the "
              "trend, not the digits.", "",
              "What the limit does and doesn't constrain: a smooth aggregate (p-norm) of the voxel model's stresses, "
              "scaled to their 99th percentile. It approximates the limit and does not guarantee it; the peak stress "
              "at sharp corners and supports is not limited.", "",
              "Files: " + ", ".join(f"`{f}`" for f in b["files"]), "",
              f"This section's run: commit `{b['machine'].get('commit', '?')}`, written {b['machine']['written']}, "
              f"{b['machine']['platform']}.", ""]
    mc = doc["machine"]
    L += ["## Solver benchmarks", "",
          "`benchmarks.json`, `cantilever-12k.png` and `cantilever-64k.png` come from `backend/scripts/topopt_bench.py`: "
          "the run times of the optimiser alone on the two reference grids.", "",
          "## Stopping at the iteration cap", "",
          "The part runs above end at the optimiser's iteration cap, not at its tolerance. `convergence.md` "
          "(from `backend/scripts/convergence_evidence.py`) runs each of them on until the tolerance is met or 300 "
          "iterations, and compares the verified mass, safety factor and deflection of the two.", "",
          "## Thin walls", "",
          "Thin walls: `thin-walls.md` compares the old and the new reconstruction on the judge's cases, every part type at Draft and the seven demos of this folder (`scripts/thin_wall_evidence.py`). The meshes and numbers above were made by the reconstruction as it was before 2026-12-01; the current code gives each of them a slightly different mesh (see the last table there).", "",
          "## Where these numbers come from", "",
          f"Machine: {mc['platform']}, {mc['cpus']} cores, Python {mc['python']}; commit `{mc.get('commit', '?')}`; "
          f"written {mc['written']}.", "",
          "Limits that apply to every result: linear-elastic isotropic material, small deflections, ideal fixed "
          "supports, stiffness-driven optimisation (no stress constraint, except in the \"Limit stress\" section, "
          "where a percentile of the voxel model's stress is limited approximately), triangle-mesh output (the STEP "
          "download is a faceted solid made from the mesh: planar faces, not smooth NURBS; measured in step.md), "
          "print orientation and layer direction not considered.", ""]
    return "\n".join(L)


def print_plan(doc: dict) -> str | None:
    """Physical-test plan for the bracket (docs/evidence/generative/print-test-plan.md). Every
    predicted number is computed here from results.json."""
    runs = doc["runs"]
    if "bracket_box" not in runs:
        return None
    G = 9.80665

    def row(name: str, label: str) -> list[str]:
        r = runs[name]
        v = r["verification"]
        load = sum(abs(ld["force_n"]) for ld in r["setup"]["loads"])
        out = []
        for who, res, mass in (("original", v["original"], r["mass"]["original_g"]), (label, v["results"], r["mass"]["generated_g"])):
            k = load / res["max_displacement_mm"]  # N/mm at the point of largest deflection
            out.append(f"| {who} | {mass:.2f} g | {res['max_displacement_mm']:.3f} mm | {k:.0f} N/mm | "
                       f"{res['max_displacement_mm'] / 5:.4f} mm | {load * res['safety_factor_p99']:.0f} N "
                       f"({load * res['safety_factor_p99'] / G:.1f} kg) | {load * res['safety_factor']:.0f} N "
                       f"({load * res['safety_factor'] / G:.1f} kg) |")
        return out

    b = runs["bracket_box"]
    vb = b["verification"]
    ratio_k = vb["comparison"]["stiffness_ratio"]
    ratio_p99 = vb["results"]["safety_factor_p99"] / vb["original"]["safety_factor_p99"]
    ratio_peak = vb["results"]["safety_factor"] / vb["original"]["safety_factor"]
    rows = row("bracket_box", "generated, bounding box (`bracket_box.stl`)")
    if "bracket_part" in runs:
        rows += row("bracket_part", "generated, part only (`bracket_part.stl`)")[1:]
    L = [
        "# Print-test plan: does the generated bracket do what FORGE says?", "",
        "Written by `backend/scripts/generative_evidence.py` from `results.json`. Nothing below has been "
        "measured on a real part yet: the tables hold **predictions** from FORGE's linear FEA, and blank columns "
        "for the author to fill in. This is roadmap item A7.", "",
        "## What to print", "",
        "1. The **original** default L-bracket (40 × 40 × 30 mm, 4 mm thick, PLA): in FORGE, Templates → L-Bracket → "
        "Export → STL.",
        "2. The **generated** bracket: `docs/evidence/generative/bracket_box.stl` (the same bracket, 60 % mass target, "
        "free to grow in its bounding box).",
        "3. Optional: `bracket_part.stl` (material only removed from the original shape).", "",
        "Print all of them with the **same** settings, on the same printer, from the same spool:", "",
        "- PLA, 0.4 mm nozzle, 0.2 mm layers, **100 % infill** (the FEA assumes solid material), 4 perimeters.",
        "- Same orientation for all: wall face (the upright's back) on the bed, so the layers run along the "
        "tie struts and the shelf's bending direction. Supports as the slicer needs; note where they were.",
        "- Weigh each part on a 0.01 g scale before testing. The printed mass against the predicted mass is the first check "
        "(a part printed at 100 % infill usually comes out a few percent light).", "",
        "## Set-up (match the model)", "",
        "- Bolt the bracket to a rigid vertical plate (steel or ≥ 18 mm plywood clamped to a bench) with two M4 bolts and "
        "washers through the two upright holes. The model holds the walls of those two holes rigidly and has **no wall "
        "behind the bracket**; a real wall also props the upright, which helps the original more than the generated part "
        "(see \"Why the numbers may differ\").",
        "- Load: the model presses on the whole shelf. Put a flat, stiff pad (about 30 × 30 mm) on the shelf and hang the "
        "weights from it with a strap or wire, so the load is spread and its centre is at the middle of the shelf.",
        "- Deflection: a dial indicator under the shelf's free edge, or a phone on a tripod photographing a steel rule "
        "next to the edge (read the edge's position in pixels; 0.05 mm is realistic with a macro shot).", "",
        "## Test 1: stiffness (non-destructive, do this first)", "",
        "Load 1, 2, 3, 4, 5 kg, read the deflection at each step, unload and check it returns. Plot load against "
        "deflection; the slope is the stiffness.", "",
        "| Part | Predicted mass | Predicted deflection at 5 kg (49.05 N) | Predicted stiffness | Predicted deflection per kg | "
        "Predicted first-yield load, p99 stress | Predicted first-yield load, peak stress |",
        "|---|---|---|---|---|---|---|", *rows, "",
        f"The headline prediction is a **ratio**: the generated bracket should be about **{ratio_k:.0f}× stiffer** than the "
        f"original at {b['mass']['saved_pct']:.0f} % less mass. Ratios are much more trustworthy than the absolute numbers, "
        "because the unknown properties of the printed PLA cancel.", "",
        "| Load | Original: deflection | Generated: deflection |", "|---|---|---|",
        *[f"| {k} kg | | |" for k in (1, 2, 3, 4, 5)], "| Measured stiffness (N/mm) | | |", "| Measured mass (g) | | |", "",
        "## Test 2: failure (destructive)", "",
        "Add weight in 0.5 kg steps (1 kg steps above 10 kg), hold each step for 30 s, until the part cracks, a bolt hole "
        "tears out, or the deflection keeps growing under a constant load. Record the last load held and photograph "
        "where it failed. Wear eye protection and keep feet clear of the weights.", "",
        f"Predicted: the generated bracket's first-yield load is **{ratio_p99:.1f}×** the original's by the 99th-percentile "
        f"stress and **{ratio_peak:.1f}×** by the peak stress. The peak sits at sharp corners and support edges, where linear "
        "elasticity over-predicts stress, so the real ratio should lie between the two. The absolute loads in the table "
        f"use the material table's {vb['material']['strength_mpa']:.0f} MPa for PLA.", "",
        "| | Original | Generated |", "|---|---|---|", "| Last load held (kg) | | |", "| Where it failed | | |",
        "| Highest-stress region in the FEA (write it down *before* testing: Strength tab for the original, "
        "`bracket_box.png` or the stress view for the generated part) | | |", "",
        "## Why the numbers may differ (decide before testing what counts as agreement)", "",
        "- **Supports.** The FEA fixes the bore walls completely and has no wall contact. Bolted against a real wall the "
        "original's upright is propped and will be stiffer and stronger than predicted; the generated part has little "
        "upright left, so it changes less. Expect the measured stiffness ratio to be **lower** than predicted. To get "
        "closer to the model, put a 2 mm washer between the bracket and the wall at each bolt so the upright stands clear.",
        "- **Material.** Printed PLA is typically 2.3–3.5 GPa in stiffness and weaker across layers (often 50–70 % of the "
        f"in-plane strength); FORGE uses E = {vb['material']['e_mpa']:.0f} MPa and {vb['material']['strength_mpa']:.0f} MPa, isotropic.",
        "- **Linearity.** The original is predicted to deflect "
        f"{vb['original']['max_displacement_mm']:.2f} mm at 5 kg; near its failure load that is several millimetres, beyond "
        "small-deflection theory. PLA also creeps under a held load.",
        "- **The optimiser maximised stiffness, not strength.** Its strength is a by-product that the verification FEA "
        "reports; nothing constrained it.", "",
        "A reasonable bar: the generated part is clearly stiffer (at least several times, in the predicted direction), "
        "holds at least as much as the original before failing, and weighs within 5 % of its predicted mass. If it "
        "fails *earlier* than the original, that is a real finding: record it and the failure location in "
        "your own notes, and do not quote the strength prediction publicly.", "",
    ]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=["mbb", *PART_DEMOS])
    ap.add_argument("--resolution", default="high", choices=["draft", "fast", "high"])
    ap.add_argument("--verify", default="fine", choices=["coarse", "normal", "fine"])
    ap.add_argument("--docs-only", action="store_true", help="rewrite README.md and print-test-plan.md from results.json")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "results.json")
    doc = json.load(open(path)) if os.path.exists(path) else {"runs": {}}
    if args.docs_only:
        write_docs(doc)
        return
    for name in args.only or ["mbb", "bracket_box", "bracket_part", "bracket_tip", "plate"]:
        t = time.perf_counter()
        doc["runs"][name] = run_mbb(args.resolution) if name == "mbb" else run_part(name, args.resolution, args.verify)
        print(f"{name}: done in {time.perf_counter() - t:.0f} s", flush=True)
        try:
            commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
        except Exception:  # noqa: BLE001
            commit = "?"
        stamp = {"platform": platform.platform(), "cpus": os.cpu_count(), "python": platform.python_version(),
                 "commit": commit, "written": time.strftime("%Y-%m-%d %H:%M")}
        if name in LATER_DEMOS:
            doc["runs"][name]["machine"] = stamp
        else:
            doc["machine"] = stamp
        with open(path, "w") as fh:
            json.dump(doc, fh, indent=1, default=float)
            fh.write("\n")
        write_docs(doc)


def write_docs(doc: dict) -> None:
    with open(os.path.join(OUT, "README.md"), "w") as fh:
        fh.write(readme(doc))
    plan = print_plan(doc)
    if plan:
        with open(os.path.join(OUT, "print-test-plan.md"), "w") as fh:
            fh.write(plan)


if __name__ == "__main__":
    main()
