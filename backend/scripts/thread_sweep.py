"""Build every thread size at many lengths, as every part that carries a real thread, and check
the result: one valid solid each, and for plain threaded rods the exact volume.

    cd forge/backend && .venv/bin/python scripts/thread_sweep.py [--workers 4] [--out FILE]

Why: on 2026-11-28 a held-out request ("M12 nut") found that the kernel returns the twisted thread
extrusion inside out at exactly 8.17 turns, for every size. This sweeps turn counts from 3 to the
52-turn cap (including fractional ones) for rods, bolts, nuts, helical standoffs and tapped holes.

Checks: a threaded rod without end chamfers is a twisted extrusion, so its volume is exactly the
thread section's area × length (Cavalieri), whatever the number of turns. Every other part must
build as one valid solid. Writes a Markdown report (default docs/evidence/features/thread-sweep.md).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

TURNS = (3.0, 5.17, 8.17, 10.0, 12.3, 16.0, 20.25, 25.0, 30.5, 40.0, 51.5)


def _job(job: tuple) -> dict:
    import cadquery as cq

    from forge.engine import DesignError, build_components
    from forge.spec import default_spec
    from forge.templates import TEMPLATES
    from forge.threads import iso, section_wire

    kind, size, turns = job
    t = iso(size)
    d, P = t["d"], t["P"]
    L = round(turns * P, 3)
    t0 = time.perf_counter()
    out = {"kind": kind, "size": size, "turns": turns, "length": L, "ok": False, "why": ""}
    try:
        if kind in ("rod", "bolt", "nut"):
            spec = default_spec("threaded_fastener")
            spec["params"].update(size=size, lead_chamfer=False,
                                  kind={"rod": "threaded_rod", "bolt": "hex_bolt", "nut": "hex_nut"}[kind])
            if kind != "nut":  # a nut's height is the standard's, not a length
                spec["params"]["length"] = L
        elif kind == "standoff":
            spec = default_spec("standoff")
            spec["params"].update(size=size, kind="male_female", threads="helical", length=max(L, 6.0),
                                  stud_length=min(L, 30.0), across=round(1.75 * d + 1.0, 1))
        else:  # tapped hole through a block
            spec = default_spec("custom")
            spec["params"].update(base_shape="box", length=4 * d + 10, width=4 * d + 10, height=L)
            spec["features"] = [{"op": "threaded_hole", "size": size, "depth": 0}]
        _, comps = build_components(spec)
        solid = comps[0].shape
        out["solids"] = len(solid.Solids())
        out["valid"] = solid.isValid()
        out["volume"] = round(solid.Volume(), 4)
        ok = out["solids"] == 1 and out["valid"] and out["volume"] > 0
        if kind == "rod":
            c = TEMPLATES["threaded_fastener"].clearance({**TEMPLATES["threaded_fastener"].defaults(), "size": size})
            want = cq.Face.makeFromWires(section_wire(d, P, -c)).Area() * L
            out["expected"] = round(want, 4)
            out["error_pct"] = round(100 * (out["volume"] / want - 1), 5)
            # the flanks are splines through exact points, so the volume drifts slightly with the
            # number of turns (≤ 0.05 % at the 52-turn cap); an inside-out or split solid is ~100 % off
            ok = ok and abs(out["error_pct"]) < 0.1
        out["ok"] = ok
        if not ok:
            out["why"] = (f"{out['solids']} solids, valid={out['valid']}, volume {out['volume']}"
                          + (f" vs {out.get('expected')}" if kind == "rod" else ""))
    except DesignError as e:
        out["why"] = "refused: " + "; ".join(e.errors)[:200]
        out["refused"] = True
    except Exception as e:  # noqa: BLE001 - a sweep records failures
        out["why"] = f"{type(e).__name__}: {e}"[:200]
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(pathlib.Path(__file__).resolve().parents[2] / "docs" / "evidence" / "features"
                                         / "thread-sweep.md"))
    a = ap.parse_args()
    from forge.threads import MAX_TURNS, SIZES, iso

    jobs = []
    for size in SIZES:
        for turns in TURNS:
            if turns > MAX_TURNS:
                continue
            for kind in ("rod", "bolt"):
                jobs.append((kind, size, turns))
            if not iso(size)["inch"] and "x" not in size and size in ("m3", "m4", "m5", "m6", "m8") and turns <= 20:
                jobs.append(("standoff", size, turns))
            if turns in (5.17, 8.17, 16.0):
                jobs.append(("tapped", size, turns))
        jobs.append(("nut", size, 0.0))
    t0 = time.perf_counter()
    with ProcessPoolExecutor(a.workers) as ex:
        rows = list(ex.map(_job, jobs, chunksize=4))
    wall = time.perf_counter() - t0
    built = [r for r in rows if r["ok"]]
    refused = [r for r in rows if not r["ok"] and r.get("refused")]
    failed = [r for r in rows if not r["ok"] and not r.get("refused")]
    rods = [r for r in rows if r["kind"] == "rod" and "error_pct" in r]
    worst = max((abs(r["error_pct"]) for r in rods), default=0.0)
    md = ["# Thread sweep", "",
          "Generated by `backend/scripts/thread_sweep.py`; do not edit by hand. Every thread size "
          f"({len(SIZES)}) at {len(TURNS)} turn counts from 3 to {TURNS[-1]:g} (the cap is {MAX_TURNS}), as threaded "
          "rods and hex bolts; every size as a nut; M3–M8 as helical male-female standoffs (to 20 turns); every size as a "
          f"tapped hole through a block at 5.17, 8.17 and 16 turns. {len(rows)} builds, {wall:.0f} s wall-clock on "
          f"{a.workers} workers.", "",
          f"- **Built and checked:** {len(built)}. A part passes when it is one valid solid; a threaded rod without end "
          f"chamfers must also have the thread section's area × length as its volume, within 0.1 % (the flanks are "
          f"splines through exact points, so the difference grows slightly with the number of turns; largest here "
          f"{worst:.3f} %; an inside-out or split solid would be about 100 % off).",
          f"- **Refused with a reason a user can act on:** {len(refused)}.",
          f"- **Failed:** {len(failed)}.", ""]
    if refused:
        md += ["## Refused", ""] + [f"- {r['kind']} {r['size']}, {r['turns']:g} turns ({r['length']:g} mm): {r['why']}"
                                    for r in refused] + [""]
    if failed:
        md += ["## Failed", ""] + [f"- {r['kind']} {r['size']}, {r['turns']:g} turns ({r['length']:g} mm): {r['why']}"
                                   for r in failed] + [""]
    pathlib.Path(a.out).write_text("\n".join(md))
    pathlib.Path(a.out).with_suffix(".json").write_text(json.dumps(rows, indent=1) + "\n")
    print("\n".join(md))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
