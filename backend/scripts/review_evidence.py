"""Evidence for the design review (forge/review.py): does a fix do what it says, on the rebuilt part?

    .venv/bin/python scripts/review_evidence.py                 # scenarios + sweep (30 designs per part type)
    .venv/bin/python scripts/review_evidence.py --n 8 --workers 2 --no-write

Two parts, both with the real CAD kernel and no shortcuts:

1. **Scenarios**: the designs the docs talk about (a wheel as first built, a thin-walled
   enclosure, …). Each is built, "fix all" is run, and every check is recorded before and after.
2. **Sweep**: seeded random parameter sets near each part type's defaults (the same generator
   as scripts/sweep_templates.py). Every accepted design with a warning or failure goes through
   "fix all"; then each remaining fix that needs a decision is tried on its own.

For every fix that was kept the script re-reads the final build's checks itself and counts
  - kept fixes whose check does not read as promised on the rebuilt part   (must be 0)
  - designs where any check is worse after "fix all" than before            (must be 0)
A fix that is tried and not kept is not an error: it is the rule working (the design is left
as it was, and the reason is recorded). Parts with real helical threads are left out of the
sweep (2 to 20 s per build; they have no dimension fix anyway: the thread's pitch is the size).

Writes docs/evidence/review/results.json and README.md. Deterministic code checking deterministic
code; nothing here is AI.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "review")

SCENARIOS: list[tuple[str, str, dict]] = [
    ("Wheel as first built (centred web)", "wheel", {}),
    ("Wheel with an 11 mm bore and a 1.5 mm web", "wheel", {"bore_diameter": 11.0, "bore_type": "round", "web_thickness": 1.5}),
    ("Enclosure with 1.2 mm walls and a 1 mm floor", "enclosure", {"wall": 1.2, "floor": 1.0}),
    ("Bracket 1.5 mm thick with a sharp inside corner", "bracket", {"thickness": 1.5, "bend_radius": 0.0}),
    ("Shaft coupler as first built", "shaft_coupler", {}),
    ("Bearing housing with a 2 mm wall and no lip", "bearing_housing", {"wall": 2.0, "lip_thickness": 0.0}),
    ("Snap-fit clip with a sharp root", "snap_fit", {"root_fillet": 0.0}),
    ("Mounting plate 1.5 mm thick", "mounting_plate", {"thickness": 1.5}),
    ("Motor mount with a 5 mm motor screw", "motor_mount", {"screw_length": 5.0}),
    ("Sheet-metal bracket with a 1 mm inside radius", "sheet_metal_bracket", {"bend_radius": 1.0}),
    ("Standoff as first built", "standoff", {}),
    ("Timing pulley as first built (GT2, 20 teeth)", "timing_pulley", {}),
    ("Bearing housing with a 0.9 mm lip", "bearing_housing", {"lip_thickness": 0.9}),
    ("Bracket with a 0.9 mm gusset", "bracket", {"gusset": True, "gusset_thickness": 0.9}),
]


def _sweep_module():
    spec = importlib.util.spec_from_file_location("sweep_templates", os.path.join(ROOT, "scripts", "sweep_templates.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _counts(table: list[dict]) -> dict:
    return {k: sum(1 for r in table if r["outcome"] == k) for k in ("fixed", "improved", "open", "worse")}


def fix_one(job: tuple[str, dict, bool]) -> dict:
    """Build a design, run "fix all", then try each remaining decision on its own."""
    tid, params, decisions = job
    from forge import review
    from forge.engine import DesignError
    from forge.spec import default_spec

    spec = default_spec(tid)
    spec["params"] = {**spec["params"], **params}
    t0 = time.perf_counter()
    try:
        out = review.run(spec)
    except DesignError as e:
        return {"template": tid, "params": params, "status": "refused", "reason": "; ".join(e.errors)[:200]}
    except Exception as e:  # noqa: BLE001 — a crash is a finding
        return {"template": tid, "params": params, "status": "crashed", "reason": f"{type(e).__name__}: {e}"[:300]}
    after = {c["id"]: c["status"] for c in out["build"]["analysis"]["checks"]}
    rank = review.RANK
    broken = [s["id"] for s in out["steps"] if rank[after.get(s["id"], "pass")] > rank[s["reaches"]]]
    worse = [r["id"] for r in out["table"] if r["outcome"] == "worse"]
    res = {"template": tid, "params": params, "status": "ok", "seconds": round(time.perf_counter() - t0, 2),
           "issues_before": out["counts"]["before"]["warn"] + out["counts"]["before"]["fail"],
           "issues_after": out["counts"]["after"]["warn"] + out["counts"]["after"]["fail"],
           "counts": out["counts"], "outcomes": _counts(out["table"]),
           "steps": [{"id": s["id"], "text": s["text"], "verify": s["verify"]} for s in out["steps"]],
           "rejected": [{"id": r["id"], "text": r["text"], "result": r["result"]} for r in out["rejected"]],
           "table": [{"id": r["id"], "title": r["title"], "before": r["before"] and r["before"]["status"],
                      "after": r["after"] and r["after"]["status"], "outcome": r["outcome"]} for r in out["table"]],
           "broken_promises": broken, "worse": worse,
           "left": [{"id": i["id"], "status": i["status"], "kind": ("decision" if i["options"] else "follows" if i.get("follows") else "none")}
                    for i in out["remaining"]["items"]],
           "decisions": []}
    if decisions:
        for item in out["remaining"]["items"]:
            if not item["options"] or item["auto"]:   # no fix, or one "fix all" has just tried and not kept
                continue
            try:
                one = review.run(out["spec"], [item["id"]], 0)
            except Exception as e:  # noqa: BLE001
                res["decisions"].append({"id": item["id"], "text": item["options"][0]["text"], "kept": False, "crashed": f"{type(e).__name__}: {e}"[:200]})
                continue
            a1 = {c["id"]: c["status"] for c in one["build"]["analysis"]["checks"]}
            announced = {x["id"] for x in item["options"][0]["side_effects"]}
            res["decisions"].append({
                "id": item["id"], "text": one["steps"][0]["text"] if one["steps"] else item["options"][0]["text"],
                "kept": one["applied"],
                "broken": bool(one["applied"] and rank[a1.get(item["id"], "pass")] > rank[item["options"][0]["reaches"]]),
                "worse": [r["id"] for r in one["table"] if r["outcome"] == "worse" and r["id"] not in announced] if one["applied"] else [],
                "why_not": one["rejected"][0]["result"] if one["rejected"] else None})
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30, help="random designs drawn per part type")
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--readme-only", action="store_true", help="rewrite README.md from the existing results.json (no builds)")
    args = ap.parse_args()
    if args.readme_only:
        with open(os.path.join(OUT, "results.json")) as f:
            d = json.load(f)
        with open(os.path.join(OUT, "README.md"), "w") as f:
            f.write(readme(d["summary"], d["per_template"], d["scenarios"], d["not_kept"], d["left"]))
        print("wrote", os.path.join(OUT, "README.md"))
        return

    from forge.spec import default_spec, resolve
    from forge.templates import TEMPLATES

    sw = _sweep_module()
    jobs: list[tuple[str, dict, bool]] = []
    drawn: dict[str, int] = {}
    accepted: dict[str, int] = {}
    for tid in TEMPLATES:
        if args.only and tid != args.only:
            continue
        if tid == "threaded_fastener":
            continue
        drawn[tid] = accepted[tid] = 0
        for p in sw.cases(tid, args.n, seed=args.seed, near=True):
            drawn[tid] += 1
            if p.get("threads") == "helical":
                continue
            spec = default_spec(tid)
            spec["params"] = p
            try:
                if not resolve(spec).ok:
                    continue
            except Exception:  # noqa: BLE001
                continue
            accepted[tid] += 1
            jobs.append((tid, p, True))
    scen = [(tid, p, True) for _, tid, p in SCENARIOS if not args.only or tid == args.only]
    t0 = time.time()
    with mp.get_context("spawn").Pool(args.workers, maxtasksperchild=40) as pool:
        scen_res = pool.map(fix_one, scen, chunksize=1)
        res = pool.map(fix_one, jobs, chunksize=2)
    wall = time.time() - t0

    ok = [r for r in res if r["status"] == "ok"]
    with_issues = [r for r in ok if r["issues_before"]]
    steps = [s for r in ok for s in r["steps"]]
    rejected = [s for r in ok for s in r["rejected"]]
    dec = [d for r in ok for d in r["decisions"]]
    summary = {
        "seed": args.seed, "n_per_template": args.n, "templates": len(drawn), "drawn": sum(drawn.values()),
        "accepted": sum(accepted.values()), "built": len(ok),
        "refused_by_kernel": sum(1 for r in res if r["status"] == "refused"),
        "crashed": sum(1 for r in res if r["status"] == "crashed"),
        "designs_with_issues": len(with_issues),
        "issues_before": sum(r["issues_before"] for r in with_issues),
        "issues_after_fix_all": sum(r["issues_after"] for r in with_issues),
        "designs_clean_after_fix_all": sum(1 for r in with_issues if r["issues_after"] == 0),
        "fixes_kept": len(steps), "fixes_kept_measured": sum(1 for s in steps if s["verify"] != "checked"),
        "fixes_tried_not_kept": len(rejected),
        "checks_fixed": sum(r["outcomes"]["fixed"] for r in with_issues),
        "kept_fix_whose_check_does_not_pass": sum(len(r["broken_promises"]) for r in ok),
        "designs_with_a_check_worse_after_fix_all": sum(1 for r in ok if r["worse"]),
        "left_decision": sum(1 for r in with_issues for i in r["left"] if i["kind"] == "decision"),
        "left_no_fix": sum(1 for r in with_issues for i in r["left"] if i["kind"] != "decision"),
        "decisions_tried": len(dec), "decisions_kept": sum(1 for d in dec if d["kept"]),
        "decisions_not_kept": sum(1 for d in dec if not d["kept"]),
        "decisions_kept_but_check_not_passing": sum(1 for d in dec if d.get("broken")),
        "decisions_kept_with_an_unannounced_check_worse": sum(1 for d in dec if d.get("worse")),
        "decisions_crashed": sum(1 for d in dec if d.get("crashed")),
        "median_fix_all_seconds": sorted(r["seconds"] for r in with_issues)[len(with_issues) // 2] if with_issues else None,
        "max_fix_all_seconds": max((r["seconds"] for r in with_issues), default=None),
        "wall_seconds": round(wall, 1), "load_average": [round(x, 1) for x in os.getloadavg()],
    }
    per = {}
    for tid in drawn:
        rs = [r for r in ok if r["template"] == tid]
        wi = [r for r in rs if r["issues_before"]]
        per[tid] = {"drawn": drawn[tid], "accepted": accepted[tid], "built": len(rs), "with_issues": len(wi),
                    "issues_before": sum(r["issues_before"] for r in wi), "issues_after": sum(r["issues_after"] for r in wi),
                    "fixes_kept": sum(len(r["steps"]) for r in wi), "not_kept": sum(len(r["rejected"]) for r in wi),
                    "decisions_tried": sum(len(r["decisions"]) for r in rs),
                    "decisions_kept": sum(1 for r in rs for d in r["decisions"] if d["kept"])}
    bad = [r for r in res if r["status"] == "crashed" or (r["status"] == "ok" and (r["broken_promises"] or r["worse"]
           or any(d.get("broken") or d.get("worse") or d.get("crashed") for d in r["decisions"])))]
    print(json.dumps(summary, indent=1))
    for tid, v in per.items():
        print(f"{tid:22s} {v}")
    print("PROBLEMS", len(bad))
    for r in bad[:30]:
        print(json.dumps({k: r.get(k) for k in ("template", "params", "status", "reason", "broken_promises", "worse", "steps", "decisions")})[:1500])
    kinds: dict[str, int] = {}
    for r in ok:
        for s in r["rejected"]:
            kinds[f"{r['template']}.{s['id']}: {s['result']}"] = kinds.get(f"{r['template']}.{s['id']}: {s['result']}", 0) + 1
        for d in r["decisions"]:
            if not d["kept"]:
                kinds[f"{r['template']}.{d['id']} (decision): {d.get('why_not')}"] = kinds.get(f"{r['template']}.{d['id']} (decision): {d.get('why_not')}", 0) + 1
    print("NOT KEPT, by check:", json.dumps(kinds, indent=1))
    left: dict[str, int] = {}
    for r in with_issues:
        for i in r["left"]:
            k = f"{r['template']}.{i['id']} ({i['kind']})"
            left[k] = left.get(k, 0) + 1
    print("LEFT after fix all:", json.dumps(dict(sorted(left.items(), key=lambda kv: -kv[1])), indent=1))
    if args.no_write:
        return
    os.makedirs(OUT, exist_ok=True)
    scen_out = [{"name": name, **r} for (name, _, _), r in zip([s for s in SCENARIOS if not args.only or s[1] == args.only], scen_res)]
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump({"summary": summary, "per_template": per, "not_kept": kinds, "left": left, "scenarios": scen_out,
                   "problems": bad}, f, indent=1, default=str)
    with open(os.path.join(OUT, "README.md"), "w") as f:
        f.write(readme(summary, per, scen_out, kinds, left))
    print("wrote", OUT)


def readme(s: dict, per: dict, scen: list[dict], kinds: dict, left_by: dict) -> str:
    from forge import review as rv

    n_checks = sum(len(v) for v in rv.REMEDIES.values()) + sum(len(v) for v in rv.MEASURED_REMEDIES.values())
    n_moves = (sum(len(m) for v in rv.REMEDIES.values() for m in v.values())
               + sum(len(m) for v in rv.MEASURED_REMEDIES.values() for m in v.values()))
    n_ask = sum(1 for t in (rv.REMEDIES, rv.MEASURED_REMEDIES) for v in t.values() for m in v.values() for x in m if x.ask)
    L = ["# Design review: evidence", "",
         "Regenerate with `cd backend && .venv/bin/python scripts/review_evidence.py` (about "
         f"{max(1, round(s['wall_seconds'] / 60))} min on the development Mac with {s['load_average'][0]:g} load average; "
         "numbers below are from that run; `results.json` has the summary, every scenario's checks before and after, and "
         "the parameters of any design that showed a problem).", "",
         "The design review (`backend/forge/review.py`) is deterministic engineering code: a table of which dimension "
         "cures which check, and a search for the smallest change that passes. It is not AI. A fix is kept only if, on "
         "the rebuilt part, its check reads as promised and no other check is worse than before.", "",
         f"The remedy tables name {n_moves} ways to cure {n_checks} checks across {len(rv.REMEDIES)} part types "
         f"({n_ask} of them change how the part fits others and are decisions), plus two rules for measured checks on "
         "any part type: a thinnest measured wall that equals a thickness parameter, and a round feature under Ø2 mm.", "",
         "## Scenarios", "",
         "| Design | Warnings and failures before | Fixes kept by “fix all” | After | Left |", "|---|---|---|---|---|"]
    for r in scen:
        if r["status"] != "ok":
            L.append(f"| {r['name']} | — | — | {r['status']}: {r.get('reason', '')} | |")
            continue
        left = ", ".join(f"{i['id']} ({'your decision' if i['kind'] == 'decision' else 'no automatic fix'})" for i in r["left"]) or "nothing"
        kept_dec = [d for d in r["decisions"] if d["kept"]]
        if kept_dec:
            left += "; taken one at a time, kept: " + "; ".join(d["text"] for d in kept_dec)
        L.append(f"| {r['name']} | {r['issues_before']} | {'; '.join(x['text'] for x in r['steps']) or 'none'} | "
                 f"{r['issues_after']} | {left} |")
    L += ["", "## Sweep", "",
          f"Seed {s['seed']}: {s['n_per_template']} random parameter sets near the defaults for each of {s['templates']} part types "
          f"({s['drawn']} drawn; the threaded fastener and helical-thread standoffs are left out, see the script). "
          f"{s['accepted']} were valid designs, {s['built']} built, and {s['designs_with_issues']} of those had at least one "
          f"warning or failure ({s['issues_before']} in all).", "",
          "| | |", "|---|---|",
          f"| Fixes kept by “fix all” | {s['fixes_kept']} ({s['fixes_kept_measured']} of them for measured checks) |",
          f"| Fixes tried and not kept (the rebuilt part did not pass, or another check got worse) | {s['fixes_tried_not_kept']} |",
          f"| Checks that went from warn/fail to pass | {s['checks_fixed']} |",
          f"| Warnings and failures before → after “fix all” | {s['issues_before']} → {s['issues_after_fix_all']} |",
          f"| Designs with none left after “fix all” | {s['designs_clean_after_fix_all']} of {s['designs_with_issues']} |",
          f"| Left because the fix needs a decision | {s['decisions_tried']} |",
          f"| Left with a fix that “fix all” tried and did not keep | {s['left_decision'] - s['decisions_tried']} |",
          f"| Left with no automatic fix | {s['left_no_fix']} |",
          f"| **Kept fixes whose check does not pass on the rebuilt part** | **{s['kept_fix_whose_check_does_not_pass']}** |",
          f"| **Designs with any check worse after “fix all”** | **{s['designs_with_a_check_worse_after_fix_all']}** |",
          f"| Those decisions, each taken on its own afterwards | {s['decisions_tried']}: {s['decisions_kept']} kept, {s['decisions_not_kept']} not kept |",
          f"| Decisions kept whose check does not pass, or with an unannounced check worse | {s['decisions_kept_but_check_not_passing']}, {s['decisions_kept_with_an_unannounced_check_worse']} |",
          f"| Crashes | {s['crashed'] + s['decisions_crashed']} |",
          f"| Time for “fix all” on one design (median, longest) | {s['median_fix_all_seconds']} s, {s['max_fix_all_seconds']} s |",
          "", "Per part type:", "",
          "| Part type | Valid | With issues | Issues before → after | Fixes kept | Not kept | Decisions tried → kept |", "|---|---|---|---|---|---|---|"]
    for tid, v in per.items():
        L.append(f"| {tid} | {v['accepted']} | {v['with_issues']} | {v['issues_before']} → {v['issues_after']} | {v['fixes_kept']} | "
                 f"{v['not_kept']} | {v['decisions_tried']} → {v['decisions_kept']} |")
    if kinds:
        L += ["", "Fixes that were tried and not kept, by check and by what the rebuilt part said:", ""]
        L += [f"- `{k}` × {n}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])]
    if left_by:
        L += ["", "What was left after “fix all”, by check (the ten most frequent):", ""]
        L += [f"- `{k}` × {n}" for k, n in sorted(left_by.items(), key=lambda kv: -kv[1])[:10]]
    L += ["", "## Limits", "",
          "- One dimension per fix (the standoff's hole depth takes the length with it when a web must stay). A check "
          "that needs two dimensions changed together is reported as having no automatic fix.",
          "- The search assumes a check gets better steadily as its dimension moves; the result is still confirmed by "
          "the check itself, so a wrong assumption costs a missed fix, never a wrong one.",
          "- “Fix all” never changes a dimension that other parts depend on (bores, tooth counts, outside sizes, hole "
          "positions): those are offered as decisions.",
          "- The checks are design-for-printing and rule-of-thumb checks. Passing them is not a strength guarantee; "
          "the Strength tab answers load questions.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    main()
