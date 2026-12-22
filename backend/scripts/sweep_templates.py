"""Random parameter sweep of the part types (by default the 2026-11-10 ones; --older for the rest): find specs that are accepted but break.

    .venv/bin/python scripts/sweep_templates.py                    # 60 sets per template, 4 workers
    .venv/bin/python scripts/sweep_templates.py --n 12 --only hinge --seed 7
    .venv/bin/python scripts/sweep_templates.py --older --n 30 --seed 20261111   # the earlier part types
    .venv/bin/python scripts/sweep_templates.py --older --near --n 30 --seed 20261111   # near the defaults

For each template, draw seeded random parameter sets inside every Param's min/max (enums and
booleans at random; for the threaded fastener every size × kind once, the rest at random). Each
set is either

- refused by `resolve` — fine, if every message is a sentence a user can act on (not empty, no
  Python exception text);
- accepted and good — `build_design` works, every component is one valid solid, an assembly has
  no overlaps and every mate holds, a STEP export passes its verification, and the build takes
  less than the app's 45 s CAD timeout;
- accepted and flagged — built, with a problem the app itself reports (the motor mount's
  hand-set screw length running into the motor: the documented clash demo);
- or a failure, recorded with its parameters and the reason.

Writes docs/evidence/features/sweep.md (tally plus every failure). The sweep is deterministic
code testing deterministic code; nothing here is AI.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TEMPLATES_SWEPT = ("motor_mount", "sheet_metal_bracket", "snap_fit", "hinge", "standoff", "threaded_fastener")
TEMPLATES_OLDER = ("bracket", "mounting_plate", "enclosure", "spur_gear", "gear_pair", "timing_pulley", "belt_drive",
                   "shaft_coupler", "bearing_housing", "wheel", "custom")   # swept 2026-11-11 (--older)
APP_TIMEOUT_S = 45.0          # forge/worker.py: FORGE_CAD_TIMEOUT default
STEP_SKIP_THREADS = True      # real helical threads: STEP export re-tessellates the helix; see --step-threads
BAD_TEXT = re.compile(r"Traceback|Exception|Standard_Failure|NoneType|object has no attribute|KeyError|"
                      r"ValueError|TypeError|invalid literal|could not convert|\bnan\b|\binf\b", re.I)


def draw(tid: str, rng: random.Random, fixed: dict | None = None, near: bool = False) -> dict:
    """near=True: every number between half and twice its default (log-uniform, clipped to the Param's range;
    a default of 0 stays 0 half the time, otherwise the lowest fifth of the range), so most sets are buildable."""
    from forge.templates import TEMPLATES

    out = {}
    for p in TEMPLATES[tid].params:
        if near and p.kind in ("int", "float") and not (fixed and p.name in fixed):
            lo, hi = float(p.min), float(p.max)
            if p.default:
                x = min(hi, max(lo, float(p.default) * 2 ** rng.uniform(-1, 1)))
            else:
                x = 0.0 if rng.random() < 0.5 else rng.uniform(lo, lo + 0.2 * (hi - lo))
            out[p.name] = int(round(x)) if p.kind == "int" else round(x, 2)
            continue
        if fixed and p.name in fixed:
            out[p.name] = fixed[p.name]
        elif p.kind == "bool":
            out[p.name] = rng.random() < 0.5
        elif p.kind == "enum":
            out[p.name] = rng.choice(p.options)
        elif p.min == 0 and p.default == 0 and rng.random() < 0.5:
            out[p.name] = 0.0 if p.kind == "float" else 0   # 0 means "automatic" (screw length, thread length)
        elif p.kind == "int":
            out[p.name] = rng.randint(int(p.min), int(p.max))
        else:
            out[p.name] = round(rng.uniform(float(p.min), float(p.max)), 2)
    return out


def cases(tid: str, n: int, seed: int, near: bool = False) -> list[dict]:
    from forge.templates import TEMPLATES

    rng = random.Random(f"{seed}:{tid}" + (":near" if near else ""))
    if tid == "threaded_fastener":
        tpl = TEMPLATES[tid]
        sizes, kinds = tpl.param("size").options, tpl.param("kind").options
        combos = [(s, k) for s in sizes for k in kinds]
        if n < len(combos):          # a short run still covers every size and every kind
            rng.shuffle(combos)
            picked, seen_s, seen_k = [], set(), set()
            for s, k in combos:
                if s not in seen_s or k not in seen_k:
                    picked.append((s, k))
                    seen_s.add(s)
                    seen_k.add(k)
            combos = picked + [c for c in combos if c not in picked][: max(0, n - len(picked))]
        return [draw(tid, rng, {"size": s, "kind": k}, near) for s, k in combos]
    return [draw(tid, rng, near=near) for _ in range(n)]


def real_threads(tid: str, p: dict) -> bool:
    return tid == "threaded_fastener" or (tid == "standoff" and p.get("threads") == "helical")


def check(job: tuple[str, dict, bool]) -> dict:
    """One parameter set → {status: refused|ok|failed, reason, seconds}."""
    tid, params, step_threads = job
    from forge.engine import DesignError, build_components, build_design, export_bytes
    from forge.spec import default_spec, resolve

    s = default_spec(tid)
    s["params"].update(params)
    t0 = time.time()
    out = {"template": tid, "params": params}
    try:
        rd = resolve(s)
        if not rd.ok:
            bad = [m for m in rd.errors if not str(m).strip() or BAD_TEXT.search(str(m))]
            return {**out, "status": "failed" if bad else "refused", "messages": rd.errors,
                    **({"reason": "refusal message is not a sentence a user can act on: " + "; ".join(map(str, bad))} if bad else {})}
        b = build_design(s)
        _, comps = build_components(s)
        for c in comps:
            if not c.shape.isValid() or len(c.shape.Solids()) != 1:
                return {**out, "status": "failed", "reason": f"{c.name} is not one valid solid"}
        asm = b.get("assembly")
        chk = {c["id"]: c["status"] for c in b["analysis"]["checks"]}
        flagged = None
        if asm:              # every assembly: motor mount, hinge, gear pair, belt drive, enclosure
            # a screw length set by hand that runs into the motor is the documented, deliberate clash:
            # the overlap is drawn red and both the interference and the screw-length checks fail
            if (asm["clashes"] and tid == "motor_mount" and params.get("screw_length") and chk.get("screw") == "fail"
                    and chk.get("interference") == "fail" and all({k["a"], k["b"]} <= {"Motor", *(f"Screw {i}" for i in range(1, 5))}
                                                                  for k in asm["clashes"])):
                flagged = ("hand-set screw length runs into the motor; reported as an overlap and a failed screw check: "
                           + "; ".join(f"{k['a']}/{k['b']} {k['volume_mm3']:.3f} mm³" for k in asm["clashes"]))
            elif asm["clashes"]:
                return {**out, "status": "failed", "reason": "overlap: " + "; ".join(
                    f"{k['a']}/{k['b']} {k['volume_mm3']:.3f} mm³" for k in asm["clashes"])}
            if asm.get("unverified"):
                return {**out, "status": "failed", "reason": "overlap could not be checked: " + "; ".join(
                    f"{k['a']}/{k['b']}" for k in asm["unverified"])}
            bad = [m for m in asm["mates"] if not m["ok"]]
            if bad:
                return {**out, "status": "failed", "reason": "mate does not hold: " + "; ".join(
                    f"{m['title']} ({m.get('detail')})" for m in bad)}
        t_build = time.time() - t0
        step = "skipped (real threads)"
        if step_threads or not real_threads(tid, params):
            _, rep = export_bytes(s, "step")
            if not rep.get("ok"):
                return {**out, "status": "failed", "reason": f"STEP export failed verification: {rep}"}
            step = "ok"
        secs = time.time() - t0
        if t_build > APP_TIMEOUT_S:
            return {**out, "status": "failed", "seconds": round(secs, 1), "slow": True, "build_seconds": round(t_build, 1),
                    "reason": f"build took {t_build:.0f} s, over the app's {APP_TIMEOUT_S:.0f} s CAD timeout"}
        if flagged:
            return {**out, "status": "flagged", "seconds": round(secs, 1), "reason": flagged, "build_seconds": round(t_build, 1)}
        return {**out, "status": "ok", "seconds": round(secs, 1), "step": step, "build_seconds": round(t_build, 1)}
    except DesignError as e:
        return {**out, "status": "failed", "seconds": round(time.time() - t0, 1),
                "reason": f"accepted, then the build failed: {e}" + (f" {e.errors}" if getattr(e, "errors", None) else "")}
    except Exception as e:  # noqa: BLE001 — a crash is the finding
        return {**out, "status": "failed", "seconds": round(time.time() - t0, 1), "reason": f"crash: {type(e).__name__}: {e}"}


def run(templates, n: int, seed: int, workers: int = 4, step_threads: bool = False, near: bool = False) -> list[dict]:
    jobs = [(tid, p, step_threads) for tid in templates for p in cases(tid, n, seed, near)]
    if workers <= 1:
        return [check(j) for j in jobs]
    ctx = mp.get_context("spawn")
    with ctx.Pool(workers, maxtasksperchild=40) as pool:
        res = list(pool.imap(check, jobs, chunksize=1))
    # a build can look slow only because the workers share the CPU: time those again, alone
    for i, r in enumerate(res):
        if r.get("slow"):
            with ctx.Pool(1) as solo:
                again = solo.apply(check, ((r["template"], r["params"], step_threads),))
            again["retimed_alone"] = True
            res[i] = again
    return res


def report(results: list[dict], n: int, seed: int, seconds: float, step_threads: bool, near: bool = False) -> str:
    L = ["# Template sweep" + (" near the defaults" if near else ""), "",
         "Generated by `backend/scripts/sweep_templates.py`; do not edit by hand. "
         f"Seed {seed}, {n} random parameter sets per template (the threaded fastener: every size × kind once), "
         f"{seconds:.0f} s.", ""]
    if near:
        L += ["`--near`: every number is drawn between half and twice its default (log-uniform, clipped to its "
              "range; a default of 0 is kept half the time, otherwise drawn from the lowest fifth of the range); "
              "enums and booleans at random. A full-range sweep mostly finds refusals; this one exercises the "
              "build path.", ""]
    L += [
         "A set is **refused** when `resolve` rejects it with messages a user can act on, **ok** when it builds into "
         "valid single solids, an assembly has no overlaps and all mates hold, the STEP export verifies, and the "
         f"build takes under the app's {APP_TIMEOUT_S:.0f} s CAD timeout; anything else is a **failure**.", ""]
    if not step_threads:
        L += ["STEP export is skipped for parts with real helical threads (every threaded fastener, helical "
              "standoffs): exporting re-tessellates the helix and takes long enough to dominate the run. Their "
              "STEP export is covered by `tests/test_threads_helical.py`.", ""]
    L += ["**Flagged** means accepted and built, with a problem the app reports itself: a motor-mount screw "
          "length set by hand that runs into the motor (the documented clash demo: the overlap is drawn red and "
          "the screw-length check fails). Sets where 0 means \"automatic\" (screw length, thread length) draw 0 half "
          "the time. A build that took longer than the timeout while the workers shared the CPU is timed again alone.", ""]
    L += ["| Template | Sets | Refused | OK | Flagged | Failed |", "|---|---|---|---|---|---|"]
    for tid in dict.fromkeys(r["template"] for r in results):
        rs = [r for r in results if r["template"] == tid]
        L.append(f"| {tid} | {len(rs)} | {sum(r['status'] == 'refused' for r in rs)} | {sum(r['status'] == 'ok' for r in rs)} "
                 f"| {sum(r['status'] == 'flagged' for r in rs)} | {sum(r['status'] == 'failed' for r in rs)} |")
    fails = [r for r in results if r["status"] == "failed"]
    L += ["", f"## Failures ({len(fails)})", ""]
    if not fails:
        L.append("None.")
    for r in fails:
        L += [f"- **{r['template']}**: {r['reason']}", f"  `{json.dumps(r['params'], ensure_ascii=False)}`"]
    ok = [r for r in results if r["status"] in ("ok", "flagged")]
    if ok:
        slow = max(ok, key=lambda r: r.get("build_seconds", 0))
        L += ["", f"Slowest accepted build: {slow['template']}, {slow['build_seconds']} s"
              + (" (timed alone)" if slow.get("retimed_alone") else " (with the workers sharing the CPU)")
              + f": `{json.dumps(slow['params'], ensure_ascii=False)}`", ""]
    msgs = {}
    for r in results:
        for m in r.get("messages", []):
            msgs.setdefault(r["template"], {}).setdefault(m.split(":")[0][:80], m)
    L += ["## Refusal messages seen (one example of each kind)", ""]
    for tid, ms in msgs.items():
        L.append(f"- **{tid}**")
        L += [f"  - {m}" for m in list(ms.values())[:12]]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261110)
    ap.add_argument("--only", nargs="*", choices=TEMPLATES_SWEPT + TEMPLATES_OLDER)
    ap.add_argument("--older", action="store_true", help="sweep the part types from before 2026-11-10 instead "
                    "(writes sweep-older.md unless --out is given)")
    ap.add_argument("--near", action="store_true", help="draw numbers between half and twice their default "
                    "(writes sweep-near.md unless --out is given)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--step-threads", action="store_true", help="also export STEP for real-thread parts (slow)")
    ap.add_argument("--out")
    ap.add_argument("--json", help="also write every result to this JSON file")
    a = ap.parse_args()
    t = time.time()
    a.out = a.out or os.path.join(os.path.dirname(ROOT), "docs", "evidence", "features",
                                  "sweep-near.md" if a.near else "sweep-older.md" if a.older else "sweep.md")
    res = run(a.only or (TEMPLATES_OLDER if a.older else TEMPLATES_SWEPT), a.n, a.seed, a.workers, a.step_threads,
              a.near)
    secs = time.time() - t
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        f.write(report(res, a.n, a.seed, secs, a.step_threads, a.near))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
    fails = [r for r in res if r["status"] == "failed"]
    print(f"{len(res)} sets, {sum(r['status'] == 'refused' for r in res)} refused, "
          f"{sum(r['status'] == 'ok' for r in res)} ok, {sum(r['status'] == 'flagged' for r in res)} flagged, "
          f"{len(fails)} failed, {secs:.0f} s → {a.out}")
    for r in fails:
        print(" ", r["template"], r["reason"][:200], json.dumps(r["params"]))


if __name__ == "__main__":
    main()
