"""Benchmarks and pictures for the topology optimiser (validation gates 6 and 7).

    .venv/bin/python scripts/topopt_bench.py            # 12k and 64k cantilevers
    .venv/bin/python scripts/topopt_bench.py --only 12k

Writes docs/evidence/generative/benchmarks.json (timings measured on this machine, compliance
against the same material spread uniformly) and one PNG per run: the density seen from the side
(mean through the width) and a 3D view of the voxels above ρ = 0.5. The pictures are for a human
to judge — the tests assert numbers, not images.

Needs matplotlib, which is a development-only extra (not in requirements.txt).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from forge.topopt import analyse, optimize  # noqa: E402
from forge.topopt.benchmarks import cantilever  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                   "docs", "evidence", "generative")

# (x, y = width, z = vertical): the "top3d" cantilever boxes 60×20×10 and 80×40×20
RUNS = {"12k": (60, 10, 20), "64k": (80, 20, 40)}


def render(rho: np.ndarray, title: str, path: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nx, ny, nz = rho.shape
    fig = plt.figure(figsize=(13, 4.6), dpi=140)
    ax = fig.add_subplot(1, 2, 1)
    ax.imshow(rho.mean(axis=1).T, origin="lower", cmap="gray_r", vmin=0, vmax=1, extent=(0, nx, 0, nz))
    ax.set_title("side view: mean density through the width")
    ax.set_xlabel("x (voxels) — clamped at x = 0, load at the free end's bottom edge")
    ax.set_ylabel("z")
    ax3 = fig.add_subplot(1, 2, 2, projection="3d")
    step = 1 if rho.size <= 20_000 else 2  # block-average large grids so the 3D view stays light
    g = rho
    if step > 1:
        s = [d - d % step for d in g.shape]
        g = g[:s[0], :s[1], :s[2]].reshape(s[0] // step, step, s[1] // step, step, s[2] // step, step).mean(axis=(1, 3, 5))
    ax3.voxels(g > 0.5, facecolors="#ff8a50", edgecolor="#7a3410", linewidth=0.15)
    ax3.set_box_aspect(g.shape)
    ax3.view_init(elev=22, azim=-62)
    ax3.set_title(f"voxels with ρ > 0.5{' (2×2×2 block mean)' if step > 1 else ''}")
    ax3.set_axis_off()
    fig.suptitle(title, fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def compare_updates() -> None:
    """OC against MMA on the MBB beam (72×12×24, 30 % volume): same problem, same continuation,
    only the update rule differs. Writes docs/evidence/generative/mma-vs-oc.md."""
    from forge.topopt.benchmarks import mbb

    rows = []
    for update in ("oc", "mma"):
        p = mbb(72, 12, 24, volfrac=0.3, rmin=1.5, update=update)
        t = time.perf_counter()
        r = optimize(p)
        seconds = time.perf_counter() - t
        uniform = analyse(p, np.full(p.shape, p.volfrac))["compliances"][0]
        rho = r["density"]
        rows.append((update, r, seconds, uniform, float(np.abs(rho - rho[::-1]).max())))
    names = {"oc": "Optimality criteria (default)", "mma": "Method of moving asymptotes"}
    L = ["# OC against MMA on the MBB beam", "",
         "Written by `backend/scripts/topopt_bench.py --mma`. The same 72×12×24 MBB beam (20,736 voxels, 30 % volume, "
         "filter radius 1.5 voxels, β = 1→2→4→8, the same iteration caps); only the design update differs. OC enforces "
         "the volume on the projected densities exactly in every iteration; MMA enforces a convex approximation of it, "
         "so its volume approaches the target instead.", "",
         "| | " + " | ".join(names[u] for u, *_ in rows) + " |", "|---|---|---|",
         "| Final compliance | " + " | ".join(f"{r['compliance']:.4f}" for _, r, *_ in rows) + " |",
         "| … relative to the same material spread uniformly | " + " | ".join(f"{r['compliance'] / un:.4f}" for _, r, _, un, _ in rows) + " |",
         "| Final volume fraction (target 0.3) | " + " | ".join(f"{r['volume_fraction']:.5f}" for _, r, *_ in rows) + " |",
         "| Iterations | " + " | ".join(f"{r['iterations']}{' (converged)' if r['converged'] else ' (cap)'}" for _, r, *_ in rows) + " |",
         "| Run time | " + " | ".join(f"{sec:.1f} s" for _, _, sec, _, _ in rows) + " |",
         "| Grey level (0 = black and white) | " + " | ".join(f"{r['gray_level']:.3f}" for _, r, *_ in rows) + " |",
         "| Mirror-symmetry error of the density | " + " | ".join(f"{sym:.1e}" for *_, sym in rows) + " |", "",
         "OC stays the default: it meets the volume exactly at every step, which the mass target shown in the UI "
         "relies on. MMA is available as `Problem(update=\"mma\")`.", ""]
    with open(os.path.join(OUT, "mma-vs-oc.md"), "w") as fh:
        fh.write("\n".join(L))
    print("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(RUNS))
    ap.add_argument("--mma", action="store_true", help="compare the OC and MMA updates on the MBB beam")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if args.mma:
        compare_updates()
        return
    path = os.path.join(OUT, "benchmarks.json")
    doc = json.load(open(path)) if os.path.exists(path) else {}
    doc["machine"] = {"platform": platform.platform(), "processor": platform.processor(), "cpus": os.cpu_count(),
                      "python": platform.python_version()}
    doc.setdefault("runs", {})
    for name, shape in RUNS.items():
        if args.only and name != args.only:
            continue
        p = cantilever(*shape, volfrac=0.3, rmin=1.5)
        t = time.perf_counter()
        r = optimize(p)
        seconds = time.perf_counter() - t
        uniform = analyse(p, np.full(p.shape, p.volfrac))["compliances"][0]
        solid = analyse(p)["compliances"][0]
        rho = r["density"]
        doc["runs"][name] = {
            "problem": "cantilever, face x=0 clamped, line load on the free end's bottom edge, volume fraction 0.3, "
                       "filter radius 1.5 voxels, p = 3, β = 1→2→4→8",
            "shape_xyz": list(shape), "voxels": int(np.prod(shape)), "dofs": r["dofs"], "solver": r["solver"],
            "iterations": r["iterations"], "converged": r["converged"], "seconds": round(seconds, 2),
            "timing": r["timing"], "compliance": r["compliance"], "volume_fraction": r["volume_fraction"],
            "gray_level": r["gray_level"],
            "compliance_uniform_same_volume": uniform, "compliance_solid": solid,
            "ratio_vs_uniform": r["compliance"] / uniform, "ratio_vs_solid": r["compliance"] / solid,
            "width_symmetry_error": float(np.abs(rho - rho[:, ::-1]).max()),
        }
        render(rho, f"SIMP cantilever {shape[0]}×{shape[1]}×{shape[2]} ({np.prod(shape) // 1000}k voxels), "
                    f"30 % volume — {r['iterations']} iterations, {seconds:.0f} s", os.path.join(OUT, f"cantilever-{name}.png"))
        print(name, json.dumps(doc["runs"][name], indent=1))
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")


if __name__ == "__main__":
    main()
