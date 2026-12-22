"""Is the iteration cap the right place to stop a generative run?

    .venv/bin/python scripts/convergence_evidence.py                     # the four part demos + MBB, high resolution
    .venv/bin/python scripts/convergence_evidence.py --resolution draft --only bracket_part

Every demo of generative_evidence.py is run twice through the whole pipeline (optimise, mesh,
independent FEA): once as the app runs it (105 iterations at most) and once with the last β
stage allowed to go on until the largest density change of an iteration is below the solver's
tolerance (or 300 iterations in all). The two results are compared on what a user reads:
verified mass, safety factor, deflection. The MBB beam is compared on compliance.

Writes docs/evidence/generative/convergence.json and convergence.md (every number in the .md
is copied from the .json).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from generative_evidence import PART_DEMOS  # noqa: E402

from forge.topopt import optimize, pipeline  # noqa: E402
from forge.topopt.benchmarks import mbb  # noqa: E402

OUT = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "generative")
CASES = ("bracket_box", "bracket_part", "bracket_tip", "plate")
LONG = (25, 20, 20, 235)  # the app's schedule with the last stage extended: 300 iterations at most
MBB_GRID = {"draft": (48, 4, 12), "fast": (60, 10, 20), "high": (120, 20, 40)}


def _opt(o: dict) -> dict:
    return {"iterations": o["iterations"], "converged": o["converged"], "change": o["change"], "compliance": o["compliance"],
            "gray_level": o["gray_level"], "settle": o["settle"],
            "tail": [{k: h[k] for k in ("i", "compliance", "change", "moving")} for h in o["history"][-12:]]}


def run_part(name: str, resolution: str, verify: str) -> dict:
    title, make, _ = PART_DEMOS[name]
    spec, setup, options, _ = make()
    out = {"title": title, "resolution": resolution, "verify_quality": verify}
    for key, extra in (("cap", {}), ("long", {"stage_iters": LONG})):
        r = pipeline.run(spec, setup, {**options, "resolution": resolution, "verify_quality": verify, **extra})
        v = r["verification"]["results"]
        out[key] = {**_opt(r["optimisation"]), "voxels": r["problem"]["voxels"], "mass_g": r["mass"]["generated_g"],
                    "safety_factor_p99": v["safety_factor_p99"], "p99_von_mises_mpa": v["p99_von_mises_mpa"],
                    "max_displacement_mm": v["max_displacement_mm"], "method": r["verification"]["method"],
                    "optimise_s": r["timing_s"]["optimise"],
                    "notes": [n for n in r["notes"] if "iteration" in n]}
    return out


def run_mbb(resolution: str) -> dict:
    shape = MBB_GRID[resolution]
    out = {"title": "Textbook MBB beam", "shape": list(shape)}
    for key, caps in (("cap", (25, 25, 25, 25)), ("long", (25, 25, 25, 225))):
        t = time.perf_counter()
        o = optimize(mbb(*shape, volfrac=0.3, rmin=1.5, stage_iters=caps, max_iter=sum(caps)))
        out[key] = {**_opt(o), "voxels": o["elements"], "optimise_s": round(time.perf_counter() - t, 1)}
    return out


def pct(a: float, b: float) -> str:
    return f"{100 * (b / a - 1):+.2f} %"


def readme(doc: dict) -> str:
    runs = doc["runs"]
    L = ["# Generative design: is the iteration cap the right place to stop?", "",
         "Produced by `backend/scripts/convergence_evidence.py`; every number is copied from `convergence.json`.", "",
         "A generative run ends when the largest density change of an iteration falls below 0.01, or after 105 "
         "iterations. The demo runs end at the cap. Here each one is run twice through the whole pipeline: as the app "
         "runs it, and with the last stage allowed to continue until that tolerance is met (300 iterations at most). "
         "\"Settled\" is what the app reports for a capped run: over the last 10 iterations the compliance changed by "
         "less than 0.5 % and fewer than 0.5 % of the voxels changed by more than 0.01 in any one of them.", ""]
    parts = [n for n in CASES if n in runs]
    if parts:
        L += ["| Demo | Stopped at the cap | Run on | Verified mass | Verified safety factor (p99) | Verified max deflection | Optimiser time |",
              "|---|---|---|---|---|---|---|"]
        for n in parts:
            r = runs[n]
            a, b = r["cap"], r["long"]
            sa = a["settle"]
            L.append(
                f"| {r['title']} ({a['voxels']:,} voxels) | {a['iterations']} iterations; settled: {'yes' if sa['settled'] else 'no'} "
                f"(compliance {100 * sa['compliance_change']:.2f} % over the last {sa['window']}, at most {sa['moving']:,} voxels "
                f"= {100 * sa['moving_share']:.2f} % moving) | {b['iterations']} iterations, "
                f"{'tolerance met' if b['converged'] else 'tolerance still not met'} | {a['mass_g']:.2f} g → {b['mass_g']:.2f} g "
                f"({pct(a['mass_g'], b['mass_g'])}) | {a['safety_factor_p99']:.2f} → {b['safety_factor_p99']:.2f} "
                f"({pct(a['safety_factor_p99'], b['safety_factor_p99'])}) | {a['max_displacement_mm']:.4g} mm → "
                f"{b['max_displacement_mm']:.4g} mm ({pct(a['max_displacement_mm'], b['max_displacement_mm'])}) | "
                f"{a['optimise_s']:.0f} s → {b['optimise_s']:.0f} s |")
        L += ["", "Compliance in the optimiser's own model, cap → run on: "
              + "; ".join(f"{runs[n]['title']}: {pct(runs[n]['cap']['compliance'], runs[n]['long']['compliance'])}" for n in parts) + ".", ""]
    if "mbb" in runs:
        m = runs["mbb"]
        a, b = m["cap"], m["long"]
        L += [f"MBB beam, {m['shape'][0]}×{m['shape'][1]}×{m['shape'][2]}: {a['iterations']} iterations at the cap (settled: "
              f"{'yes' if a['settle']['settled'] else 'no'}; compliance {100 * a['settle']['compliance_change']:.2f} % over the last "
              f"{a['settle']['window']}, at most {a['settle']['moving']:,} voxels moving), {b['iterations']} when run on "
              f"({'tolerance met' if b['converged'] else 'tolerance still not met'}); compliance {a['compliance']:.4g} → "
              f"{b['compliance']:.4g} ({pct(a['compliance'], b['compliance'])}); {a['optimise_s']:.0f} s → {b['optimise_s']:.0f} s.", ""]
    mc = doc["machine"]
    L += [f"Resolution: {mc['resolution']}; verification mesh: {mc['verify']}. Machine: {mc['platform']}, {mc['cpus']} cores, "
          f"Python {mc['python']}; commit `{mc['commit']}`; written {mc['written']}. Times are from runs made one after "
          "another on a machine that was also doing other work: read them as rough.", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=["mbb", *CASES])
    ap.add_argument("--resolution", default="high", choices=["draft", "fast", "high"])
    ap.add_argument("--verify", default="fine", choices=["coarse", "normal", "fine"])
    ap.add_argument("--out", default="convergence")
    args = ap.parse_args()
    path = os.path.join(OUT, args.out + ".json")
    doc = json.load(open(path)) if os.path.exists(path) else {"runs": {}}
    for name in args.only or [*CASES, "mbb"]:
        t = time.perf_counter()
        doc["runs"][name] = run_mbb(args.resolution) if name == "mbb" else run_part(name, args.resolution, args.verify)
        print(f"{name}: done in {time.perf_counter() - t:.0f} s", flush=True)
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
        doc["machine"] = {"platform": platform.platform(), "cpus": os.cpu_count(), "python": platform.python_version(),
                          "commit": commit or "?", "written": time.strftime("%Y-%m-%d %H:%M"), "resolution": args.resolution,
                          "verify": args.verify}
        with open(path, "w") as fh:
            json.dump(doc, fh, indent=1, default=float)
            fh.write("\n")
        with open(os.path.join(OUT, args.out + ".md"), "w") as fh:
            fh.write(readme(doc))


if __name__ == "__main__":
    main()
