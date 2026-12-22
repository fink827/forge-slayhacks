"""Thin walls in generative results, before and after the repair (judge-pass log #42).

    .venv/bin/python scripts/thin_wall_evidence.py                 # the judge's cases, whole runs
    .venv/bin/python scripts/thin_wall_evidence.py --demos         # also the demos of docs/evidence/generative
    .venv/bin/python scripts/thin_wall_evidence.py --only enclosure_part_draft --step
    .venv/bin/python scripts/thin_wall_evidence.py --docs-only     # rewrite thin-walls.md from thin-walls.json

For every case the optimiser runs **once**. Its density field is then meshed twice:

- *before*: with `forge/topopt/reconstruct.py` exactly as it was at commit BASE (read from git, the last
  commit before the repair);
- *after*: with the code in this checkout.

Both meshes are measured with the same function (`reconstruct.thin_sheets`: every triangle), so the
two columns differ only in how the surface was made.

The judge's cases (the app's own defaults: Suggest, 50 N, 60 % of the mass, 2 mm minimum member) are
whole runs, with the independent verification of the delivered mesh; the old mesh is verified too,
with `verify.py` as it was at BASE, so the table can say which solver checked each. `--sweep` does
the same for every part type at Draft in the Part domain. The demos (`--demos`, the seven part demos
of `generative_evidence.py` at the resolution their evidence was made with) are optimised and meshed
only. `--step` also converts both meshes of each judge and sweep case to STEP (with `to_step.py` as
it was at BASE for the old one) and says whether the file passes its checks.

Writes docs/evidence/generative/thin-walls.json (every number), thin-walls.md (the tables) and
thin-walls-enclosure.png (the Draft enclosure's two meshes; needs matplotlib, a development-only extra).
Numbers quoted anywhere else must come from that JSON file.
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
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from forge.engine import DesignError  # noqa: E402
from forge.fea import suggest  # noqa: E402
from forge.spec import default_spec  # noqa: E402
from forge.topopt import optimize, pipeline  # noqa: E402
from forge.topopt import reconstruct as new_reconstruct  # noqa: E402
from forge.topopt.problem import problem_from_part  # noqa: E402

BASE = os.environ.get("FORGE_BASE_REV") or sys.exit("Set FORGE_BASE_REV to the revision just before the thin-wall repair. " + "This script replays revisions of the development repository's history, which this one-commit copy does not contain. Pass revisions of your own history to use it.")
OUT = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "generative")
LIMIT = new_reconstruct.MIN_SHEET_MM
PAPER = 0.5 * LIMIT  # one nozzle line: under this a wall is not printable at all

JUDGE = {  # name: (part type, design domain, resolution)
    "enclosure_part_draft": ("enclosure", "part", "draft"),
    "enclosure_part_fast": ("enclosure", "part", "fast"),
    "enclosure_box_draft": ("enclosure", "bbox", "draft"),
    "enclosure_box_fast": ("enclosure", "bbox", "fast"),
    "gear_part_draft": ("spur_gear", "part", "draft"),
    "gear_part_fast": ("spur_gear", "part", "fast"),
    "bracket_part_draft": ("bracket", "part", "draft"),
    "bracket_part_fast": ("bracket", "part", "fast"),
}
TITLES = {"enclosure": "Enclosure (2 mm walls)", "spur_gear": "Spur gear", "bracket": "L-bracket (control)"}


def load_before(name: str = "reconstruct", package=None):
    """A module of `forge.topopt` as it was at BASE, loaded beside the current one. `package`: modules
    already loaded this way, which the old module's own imports of them then get (old verify → old reconstruct)."""
    repo = os.path.dirname(ROOT)
    src = subprocess.run(["git", "show", f"{BASE}:backend/forge/topopt/{name}.py"], cwd=repo,
                         capture_output=True, text=True, check=True).stdout
    mod = types.ModuleType(f"forge.topopt._{name}_before")
    mod.__package__ = "forge.topopt"
    mod.__file__ = os.path.join(ROOT, "forge", "topopt", f"{name}.py")  # for paths built from it (the gmsh worker script)
    exec(compile(src, f"{name}.py@{BASE}", "exec"), mod.__dict__)  # noqa: S102 — our own source file, from our own repository
    for other in (package or {}).values():  # names it imported from the current versions of those modules
        for k, v in list(mod.__dict__.items()):
            cur = getattr(sys.modules.get(f"forge.topopt.{other['name']}"), k, None)
            if cur is not None and v is cur and hasattr(other["module"], k):
                mod.__dict__[k] = getattr(other["module"], k)
    return mod


def judge_case(name: str):
    tpl, domain, res = JUDGE[name]
    spec = default_spec(tpl)
    g = suggest(spec)
    setup = {"component": g["component"], "fixtures": g["fixtures"],
             "loads": [{"faces": g["load_faces"], "force_n": 50.0, "direction": g["direction"]}]}
    options = {"target": {"mass_fraction": 0.6}, "min_member_mm": 2.0, "resolution": res, "domain": domain}
    return spec, setup, options, f"{TITLES[tpl]}, {'Part' if domain == 'part' else 'Box'} domain, {res.capitalize()}"


def sweep_case(tpl: str):
    """Any part type as the app would set it up: Suggest, 50 N, 60 % of the mass, Draft, Part domain."""
    from forge.templates import TEMPLATES

    spec = default_spec(tpl)
    g = suggest(spec)  # DesignError where the part type has no FEA (real threads)
    setup = {"component": g["component"], "fixtures": g["fixtures"],
             "loads": [{"faces": g["load_faces"], "force_n": 50.0, "direction": g["direction"]}]}
    options = {"target": {"mass_fraction": 0.6}, "min_member_mm": 2.0, "resolution": "draft", "domain": "part"}
    return spec, setup, options, f"{TEMPLATES[tpl].name}, Part domain, Draft"


def measure(mesh: dict, part, density: float, original_g: float) -> dict:
    """The same measurements of either mesh: its checks, and every triangle's wall."""
    c = mesh["checks"]
    P = mesh["P"].astype(np.float32).astype(np.float64)  # as delivered
    scan = new_reconstruct.thin_sheets(P, mesh["I"], LIMIT, part=part)
    paper = new_reconstruct.thin_sheets(P, mesh["I"], PAPER, part=part)
    mass = c["volume_mm3"] * density / 1000
    return {
        "ok": bool(c["ok"]), "watertight": bool(c["watertight"]), "shells": int(c["shells"]),
        "self_intersections": int(c["self_intersections"]), "self_intersections_before": int(c["self_intersections_before"]),
        "unsmoothed_vertices": int(c["unsmoothed_vertices"]),
        "volume_error_pct": float(c["volume_error_pct"]), "outside_part_mm": c.get("outside_part_mm"),
        "iso_level": float(c["iso_level"]), "cell_mm": float(c["cell_mm"]), "triangles": int(mesh["triangles"]),
        "sampled_min_wall_mm": c["min_wall_mm"], "wall_p05_mm": c["wall_p05_mm"],
        "thin_walls": scan, "under_half_limit": {k: paper[k] for k in ("limit_mm", "area_mm2", "min_mm", "triangles")},
        "sheet_samples": c.get("sheet_samples"), "level_guard": c.get("level_guard"),
        "sheet_vertices_unsmoothed": c.get("sheet_vertices_unsmoothed"),
        "mass_g": float(mass), "mass_saved_pct": float(100 * (1 - mass / original_g)),
    }


def compare(before: dict, after: dict) -> dict:
    same = before["P"].shape == after["P"].shape and before["I"].shape == after["I"].shape \
        and np.array_equal(before["I"], after["I"])
    if same:
        d = np.linalg.norm(after["P"] - before["P"], axis=1)
        return {"identical": bool((d == 0).all()), "same_triangles": True, "vertices_moved": int((d > 0).sum()),
                "largest_move_mm": float(d.max())}
    return {"identical": False, "same_triangles": False, "vertices_moved": None, "largest_move_mm": None}


def step_report(mesh: dict, name: str, to_step) -> dict:
    t = time.perf_counter()
    try:
        _, rep = to_step.mesh_to_step(mesh["P"].astype(np.float32).astype(np.float64), mesh["I"], name,
                              float(mesh["checks"]["volume_mm3"]))
    except Exception as e:  # noqa: BLE001 — whatever stops the conversion is the finding
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "seconds": round(time.perf_counter() - t, 1)}
    keep = ("ok", "failed", "triangles", "self_intersections", "deviation_max_mm", "deviation_back_max_mm",
            "deviation_limit_mm", "volume_error_pct", "attempts")
    return {**{k: rep.get(k) for k in keep if k in rep}, "seconds": round(time.perf_counter() - t, 1)}


PICTURES = {"enclosure_part_draft": "thin-walls-enclosure.png"}  # case: picture of its two meshes


def picture(path: str, before: tuple, after: tuple, title: str, view=(18, 62)) -> None:
    """Both meshes from the same side, the triangles of walls under LIMIT in red. Needs matplotlib
    (a development-only extra, as for generative_evidence.py)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    allp = np.concatenate([before[0], after[0]])
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    fig = plt.figure(figsize=(13.0, 5.4), dpi=130)
    for k, (name, (P, I)) in enumerate((("before", before), ("after", after))):
        P = P.astype(np.float32).astype(np.float64)
        scan = new_reconstruct.thin_sheets(P, I, LIMIT, mask=True)
        tri = P[I]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-20
        e, a = np.radians(view[0]), np.radians(view[1] - 35)
        light = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e) + 0.6])
        shade = 0.38 + 0.62 * np.clip(n @ (light / np.linalg.norm(light)), 0, 1)
        base = np.where(scan["mask"][:, None], np.array([0.86, 0.10, 0.10]), np.array([0.72, 0.76, 0.80]))
        ax = fig.add_subplot(1, 2, k + 1, projection="3d")
        ax.add_collection3d(Poly3DCollection(tri, facecolors=np.c_[base * shade[:, None], np.ones(len(I))], edgecolor="none"))
        ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])  # noqa: E702
        ax.set_box_aspect(np.maximum(hi - lo, 1e-6))
        ax.view_init(elev=view[0], azim=view[1])
        ax.set_axis_off()
        what = "none" if not scan["triangles"] else f"{_area(scan['area_mm2'])} mm², thinnest {scan['min_mm']:.3f} mm"
        ax.set_title(f"{name}: walls under {LIMIT:g} mm (red): {what}", fontsize=10)
    fig.suptitle(title, fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def moved(v: dict) -> dict:
    """How far the surface of the verified mesh moves under the load: the largest value (the result's
    headline), and the median and 99th percentile over its vertices (one loose flap sets the first only)."""
    out = {"max_displacement_mm": float(v["results"]["max_displacement_mm"])}
    s = v.get("surface") or {}
    if s.get("displacement"):
        u = np.linalg.norm(np.frombuffer(base64.b64decode(s["displacement"]), np.float32).reshape(-1, 3), axis=1)
        out.update(surface_median_mm=float(np.median(u)), surface_p99_mm=float(np.percentile(u, 99)))
    return out


def verification(verify_mod, recon_mod, pp, mesh: dict, seen: dict, quality: str) -> dict:
    """Which solver checks this mesh: the tetrahedral FEA, or the voxel fallback when no tet mesh can be made."""
    t = time.perf_counter()
    try:
        v = verify_mod.verify(pp, mesh, quality=quality, case=None,
                              coarse_mesh=lambda k: recon_mod.reconstruct(seen["problem"], seen["rho"], seen["holes"], pp.boundary(1),
                                                                         upsample=1, coarsen=k, wall_samples=50))
        out = {"method": v["method"], "safety_factor_p99": float(v["results"]["safety_factor_p99"]), **moved(v),
               "size_mm": (v.get("mesh") or {}).get("size_mm"), "vertices": (v.get("mesh") or {}).get("vertices")}
    except DesignError as e:  # MeshingFailed: the run then falls back to the voxel check
        out = {"method": "voxel" if type(e).__name__ == "MeshingFailed" else "failed", "reason": str(e)[:200]}
    out["seconds"] = round(time.perf_counter() - t, 1)
    return out


def run_case(name: str, spec: dict, setup: dict, options: dict, title: str, old: dict, whole: bool, step: bool) -> dict:
    out = {"title": title, "options": {k: options[k] for k in ("target", "min_member_mm", "resolution", "domain") if k in options},
           "load_average_start": [round(v, 1) for v in os.getloadavg()]}
    t0 = time.perf_counter()
    seen: dict = {}
    real = new_reconstruct.reconstruct

    def spy(problem, rho, holes=None, boundary=None, **kw):
        m = real(problem, rho, holes, boundary, **kw)
        if not kw and "mesh" not in seen:  # the delivered mesh (the verification's coarse meshes pass options)
            seen.update(problem=problem, rho=np.array(rho), holes=holes, boundary=boundary, mesh=m)
        return m

    try:
        if whole:
            pipeline.reconstruct = spy
            try:
                res = pipeline.run(spec, setup, options)
            finally:
                pipeline.reconstruct = real
            pp = problem_from_part(spec, setup, options)  # for the original part's surface and mass (deterministic)
            v = res["verification"]
            out["run"] = {
                "voxels": res["problem"]["voxels"], "h_mm": res["problem"]["voxel_mm"], "iterations": res["optimisation"]["iterations"],
                "verification": {"method": v["method"], "safety_factor_p99": v["results"]["safety_factor_p99"], **moved(v),
                                 "size_mm": (v.get("mesh") or {}).get("size_mm"), "vertices": (v.get("mesh") or {}).get("vertices"),
                                 "fallback_reason": v.get("fallback_reason")},
                "mass": res["mass"], "notes": res["notes"], "timing_s": res["timing_s"],
            }
        else:
            pp = problem_from_part(spec, setup, options)
            solved = pp.half or pp.problem
            opt = optimize(solved)
            rho = opt["density"]
            if pp.half is not None:
                ax = "xyz".index(pp.symmetry)
                rho = np.concatenate([rho, np.flip(rho, ax)], axis=ax)
            seen.update(problem=pp.problem, rho=rho, holes=pp.holes, boundary=pp.boundary(),
                        mesh=real(pp.problem, rho, pp.holes, pp.boundary()))
            s = pp.summary()
            out["run"] = {"voxels": s["voxels"], "h_mm": s["voxel_mm"], "iterations": opt["iterations"]}
    except DesignError as e:
        out["refused"] = str(e)
        out["seconds"] = round(time.perf_counter() - t0, 1)
        return out
    part = pp.tess[:2] if options.get("domain", "part") == "part" else None
    density, original = float(pp.material["density"]), float(pp.original_mass_g)
    t = time.perf_counter()
    try:
        before = old["reconstruct"].reconstruct(seen["problem"], seen["rho"], seen["holes"], seen["boundary"])
        out["before"] = measure(before, part, density, original)
        out["before"]["reconstruct_s"] = round(time.perf_counter() - t, 1)
    except DesignError as e:
        before = None
        out["before"] = {"refused": str(e)}
    t = time.perf_counter()
    again = new_reconstruct.reconstruct(seen["problem"], seen["rho"], seen["holes"], seen["boundary"])
    out["after"] = measure(seen["mesh"], part, density, original)
    out["after"]["reconstruct_s"] = round(time.perf_counter() - t, 1)
    out["after"]["repeatable"] = bool(np.array_equal(again["P"], seen["mesh"]["P"]) and np.array_equal(again["I"], seen["mesh"]["I"]))
    if before is not None:
        out["change"] = compare(before, seen["mesh"])
        if name in PICTURES:
            try:
                picture(os.path.join(OUT, PICTURES[name]), (before["P"], before["I"]), (seen["mesh"]["P"], seen["mesh"]["I"]),
                        f"{title}: the same optimised design, meshed before and after the repair")
                out["picture"] = PICTURES[name]
            except ImportError:
                pass  # no matplotlib here: the numbers don't depend on it
    if whole and before is not None and before["checks"]["ok"]:
        quality = options.get("verify_quality") or ("coarse" if options.get("resolution") == "draft" else "normal")
        out["before"]["verification"] = verification(old["verify"], old["reconstruct"], pp, before, seen, quality)
    if step:
        if before is not None:
            out["before"]["step"] = step_report(before, name, old["to_step"])
        from forge.topopt import to_step

        out["after"]["step"] = step_report(seen["mesh"], name, to_step)
    out["seconds"] = round(time.perf_counter() - t0, 1)
    out["load_average_end"] = [round(v, 1) for v in os.getloadavg()]
    return out


# ----------------------------------------------------------------------------- the document
def _area(a: float) -> str:
    return "0" if a == 0 else (f"{a:.0f}" if a >= 10 else f"{a:.1f}" if a >= 0.05 else f"{a:.2f}")


def _thin(m: dict) -> str:
    s = m["thin_walls"]
    if not s["triangles"]:
        return "none"
    return f"{_area(s['area_mm2'])} mm² ({100 * s['area_mm2'] / s['surface_mm2']:.2f} %), thinnest {s['min_mm']:.3f} mm"


def _paper(m: dict) -> str:
    s = m["under_half_limit"]
    return "none" if not s["triangles"] else f"{_area(s['area_mm2'])} mm²"


def _step(m: dict) -> str:
    s = m.get("step")
    if s is None:
        return "–"
    if s.get("error"):
        return "failed: " + s["error"]
    if s.get("ok"):
        return f"delivered, {s['triangles']:,} facets"
    return f"refused ({', '.join(x.replace('_', ' ') for x in s.get('failed') or [])})"


def _solver(v: dict | None) -> str:
    if not v:
        return "–"
    if v["method"] == "p2-tet":
        u = f", deflection {v['max_displacement_mm']:.3f} mm" + (f" (median {v['surface_median_mm']:.4f})" if "surface_median_mm" in v else "")
        return f"tetrahedral FEA on {v['size_mm']:.1f} mm elements: safety factor {v['safety_factor_p99']:.1f}{u}"
    return "voxel model (no tet mesh)" if v["method"] == "voxel" else "failed: " + v.get("reason", "")


def _checks(x: dict) -> str:
    out = ("pass" if x["ok"] else "**fail**") + f", {x['shells']} shell"
    if x.get("outside_part_mm") is not None:
        out += f", {x['outside_part_mm']:.3f} mm outside the part"
    if x.get("level_guard"):
        out += ", second attempt"
    return out


def _table(runs: dict, whole: bool, step: bool) -> list[str]:
    head = ["Case", "Voxel", "", f"Walls under {LIMIT:g} mm", f"under {PAPER:g} mm", "Sampled min", "Mesh checks", "Mass saved"]
    if whole:
        head.append("Checked by")
    if step:
        head.append("STEP")
    L = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in runs.values():
        if "refused" in r:
            L.append(f"| {r['title']} | | | not run: {r['refused']} |" + " |" * (len(head) - 4))
            continue
        for tag in ("before", "after"):
            x = r[tag]
            first = [r["title"] if tag == "before" else "", f"{r['run']['h_mm']:.2f} mm" if tag == "before" else "", tag]
            if "refused" in x:
                L.append("| " + " | ".join(first + ["refused: " + x["refused"]]) + " |" + " |" * (len(head) - 4))
                continue
            row = first + [_thin(x), _paper(x), f"{x['sampled_min_wall_mm']:.3f} mm", _checks(x), f"{x['mass_saved_pct']:.1f} %"]
            if whole:
                row.append(_solver(x.get("verification") if tag == "before" else r["run"].get("verification")))
            if step:
                row.append(_step(x))
            L.append("| " + " | ".join(row) + " |")
    return L + [""]


def _changes(runs: dict) -> list[str]:
    same = [r["title"] for r in runs.values() if r.get("change", {}).get("identical")]
    diff = [r for r in runs.values() if "change" in r and not r["change"]["identical"]]
    L = []
    if same:
        L += ["Old and new mesh identical, vertex for vertex: " + "; ".join(same) + ".", ""]
    if diff:
        L += ["Old and new mesh differ (the repair set field samples to solid, so the level that preserves the volume moved a little too): "
              + "; ".join(f"{r['title']} ({r['after']['sheet_samples']:,} samples)" for r in diff) + ".", ""]
    odd = [r["title"] for r in runs.values() if "after" in r and not r["after"].get("repeatable", True)]
    L += ["Meshing the same density a second time gave the same mesh, vertex for vertex, in "
          + ("every case." if not odd else "every case except: " + "; ".join(odd) + "."), ""]
    return L


def document(doc: dict) -> str:
    m = doc["machine"]
    L = ["# Thin walls in generative results: before and after",
         "",
         "Written by `backend/scripts/thin_wall_evidence.py`; every number is in `thin-walls.json` beside this file.",
         "Running it again needs a checkout whose history still has the version from before the repair, named in `FORGE_BASE_REV`.",
         f"Run on {m['date']} on {m['machine']} ({m['python']}), at commit `{m['commit']}` of the branch it was "
         f"developed on{' with uncommitted changes' if m['dirty'] else ''} (the same change has other hashes once it is "
         f"on `main`); *before* is the code at `{doc['base']}`.",
         "",
         "## What was wrong",
         "",
         "Judge-pass log #42: on thin-walled parts the result said \"Thinnest measured wall: 0.03 mm\". Where the",
         "optimiser keeps a single voxel layer of a wall, the blurred density there peaks only a little above the",
         "iso level that preserves the volume, and marching cubes turns a whole voxel layer into a sheet a few",
         "hundredths of a millimetre thick.",
         "",
         "## What changed",
         "",
         "- **Repair before meshing** (`reconstruct._repair_sheets`): the field is measured along all three grid",
         f"  axes; where a sheet is thinner than {LIMIT:g} mm and the optimiser's voxel is solid, the sample is set to",
         "  solid, so the sheet has the thickness of its voxels and the part's exact faces bound it. Nothing is",
         "  raised where the voxel is not solid, and nothing grows past the original part.",
         "- **Measurement of every triangle** (`reconstruct.thin_sheets`): a wall is two sides within 30° of",
         f"  parallel, closer than {LIMIT:g} mm. A sharp edge is not a wall, and a wall the original part already had",
         "  is counted apart. The result states the area under the limit and the thinnest reading.",
         "- **Smoothing** is undone on a thin wall's vertices where that makes the wall thicker.",
         "- **Second attempt**: a mesh that still cuts through itself with every vertex back where marching cubes",
         f"  put it is rebuilt once with no field sample closer than {new_reconstruct.LEVEL_GUARD:g} to the iso level.",
         "- **Verification** (`verify.py`): when a coarser tetrahedral mesh fails after a finer one worked, a size",
         "  in between is tried before that route is given up.",
         "- **STEP** (`to_step.py`): the one retry at the same size no longer uses up one of the three sizes, and it",
         "  also leaves alone the places where the simplified surface cut through itself.",
         "",
         "Every mesh below is measured by the same function, as delivered (32-bit coordinates). *Walls under",
         f"{LIMIT:g} mm* is the design's own thin wall: area, share of the surface, thinnest reading. *Under {PAPER:g} mm*",
         "is the part of it thinner than one nozzle line. *Sampled min* is the 400-ray reading the result used to",
         "show; it also picks up sharp edges, which is why it can be far below the thinnest wall.",
         ""]
    groups = (("judge", "The judge's cases (whole runs: optimise, mesh, verify)", True),
              ("sweep", "Every part type at Draft, Part domain (whole runs)", True),
              ("demos", "The demos of this folder (optimised and meshed; the settings of their evidence)", False))
    for group, title, whole in groups:
        runs = {k: v for k, v in doc["runs"].items() if v.get("group") == group}
        if not runs:
            continue
        step = any("step" in r.get("after", {}) for r in runs.values())
        L += [f"## {title}", ""] + _table(runs, whole, step)
        for r in runs.values():
            if r.get("picture"):
                L += [f"![{r['title']}: before and after]({r['picture']})", "",
                      f"*{r['title']}: the same optimised design meshed by the old and the new reconstruction. Red: the "
                      f"triangles of walls under {LIMIT:g} mm.*", ""]
        L += _changes(runs)
        if whole:
            notes = []
            for r in runs.values():
                if "refused" in r:
                    continue
                # what the result's notes say, from the delivered mesh's own checks (the same function the run uses)
                walls = pipeline.wall_notes({"thin_walls": r["after"]["thin_walls"], "level_guard": r["after"]["level_guard"]})
                if walls:
                    notes.append(f"- {r['title']}: " + " ".join(f"\"{n}\"" for n in walls))
            L += ["What the delivered result's notes say about its walls (a note is written from "
                  f"{pipeline.WALL_NOTE_MM2:g} mm² up; the panel's checks line always has the figures)"
                  + (":" if notes else ": nothing, in every case."), ""] + notes + ([""] if notes else [])
            took = [r["run"]["timing_s"]["total"] for r in runs.values() if "refused" not in r]
            load = [x for r in runs.values() if "refused" not in r for x in (r["load_average_start"][0], r["load_average_end"][0])]
            if took:
                L += [f"The runs took {min(took):.0f} to {max(took):.0f} s each (load average {min(load):.0f} to {max(load):.0f}).", ""]
    L += ["## Limits",
          "",
          "- The repair only sets samples to solid where the optimiser's voxel is solid. A sheet in the grey fringe",
          f"  (density under 0.5) is left as it is, and so is one whose voxels, cut by the part's faces, are under {LIMIT:g} mm",
          "  themselves. Both are measured and stated in the result: the rows above that are not \"none\".",
          "- A single voxel layer can be given at most its own thickness. On a part whose walls are one or two voxels",
          "  thick the design is still crude; the run says so before it starts (\"voxels are coarse for this part's",
          "  walls\"), and a higher resolution is the remedy.",
          "- \"Wall\" means two sides within 30° of parallel. A feather edge sharper than that counts as a wall; an",
          "  ordinary edge does not, however thin the solid reads right beside it.",
          "- Which solver verifies a thin-walled result, and whether its STEP converts, still depends on the mesh:",
          "  the tetrahedral mesher and the STEP simplification both have shapes they give up on, and the result",
          "  says which check it got and why a STEP file is refused. The columns above show both, before and after.",
          ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--sweep", action="store_true", help="also every part type at Draft in the Part domain")
    ap.add_argument("--demos", action="store_true", help="also the part demos of generative_evidence.py (high resolution: slow)")
    ap.add_argument("--demo-resolution", default="high", choices=["draft", "fast", "high"])
    ap.add_argument("--step", action="store_true", help="also convert both meshes of the judge cases to STEP")
    ap.add_argument("--docs-only", action="store_true")
    args = ap.parse_args()
    path = os.path.join(OUT, "thin-walls.json")
    doc = json.load(open(path)) if os.path.exists(path) else {"runs": {}}
    if not args.docs_only:
        rec = load_before("reconstruct")
        # the old verify and to_step, wired to the old reconstruct where they use it
        known = {"reconstruct": {"name": "reconstruct", "module": rec}}
        old = {"reconstruct": rec, "to_step": load_before("to_step", known), "verify": load_before("verify", known)}
        repo = os.path.dirname(ROOT)
        git = lambda *a: subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True).stdout.strip()  # noqa: E731
        doc["base"] = BASE
        doc["limit_mm"] = LIMIT
        doc["machine"] = {"date": time.strftime("%Y-%m-%d"), "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} cores",
                          "python": f"Python {platform.python_version()}, NumPy {np.__version__}",
                          "commit": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}
        cases = [(n, "judge") for n in JUDGE]
        if args.sweep:
            from forge.templates import TEMPLATES

            cases += [(f"sweep_{t}", "sweep") for t in TEMPLATES]
        if args.demos:
            from generative_evidence import PART_DEMOS

            cases += [(n, "demos") for n in PART_DEMOS]
        for name, group in cases:
            if args.only and name not in args.only:
                continue
            if group == "judge":
                spec, setup, options, title = judge_case(name)
            elif group == "sweep":
                try:
                    spec, setup, options, title = sweep_case(name[len("sweep_"):])
                except DesignError as e:
                    doc["runs"][name] = {"group": group, "title": TEMPLATES[name[len("sweep_"):]].name, "refused": str(e)}
                    print(f"{name}: refused before the run: {str(e)[:100]}", flush=True)
                    continue
            else:
                title, make, _ = PART_DEMOS[name]
                spec, setup, options, _ = make()
                options = {**options, "resolution": args.demo_resolution}
                title = f"{title} ({args.demo_resolution})"
            print(f"{name} …", flush=True)
            r = run_case(name, spec, setup, options, title, old, whole=group != "demos", step=args.step and group != "demos")
            r["group"] = group
            doc["runs"][name] = r
            if "refused" in r:
                print(f"  refused: {r['refused'][:120]}", flush=True)
            else:
                b = r["before"]
                print(f"  before: {_thin(b) if 'thin_walls' in b else b} | {_solver(b.get('verification'))} | STEP {_step(b)}", flush=True)
                print(f"  after:  {_thin(r['after'])} | {_solver(r['run'].get('verification'))} | STEP {_step(r['after'])} | "
                      f"ok={r['after']['ok']} ({r['seconds']:.0f} s)", flush=True)
            with open(path, "w") as fh:
                json.dump(doc, fh, indent=1)
    with open(os.path.join(OUT, "thin-walls.md"), "w") as fh:
        fh.write(document(doc))
    print("wrote", os.path.join(OUT, "thin-walls.md"))


if __name__ == "__main__":
    main()
