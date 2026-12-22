"""Run “Meet the requirements” (forge/solve.py, no AI) on a brief set and report the checker's verdicts.

    python scripts/solver_eval.py dev  --out ../docs/evidence/solver/dev.json
    python scripts/solver_eval.py test --out ../docs/evidence/solver/test.json     (once, at the end)

The starting design is what the offline parser makes of the brief's sentence (the part type's default
when it makes another part type or none). The solver then gets the brief's requirements as an object.
The language model in docs/evidence/agent/ had the sentence only, so the two numbers measure
different tasks."""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forge.ai import RuleInterpreter  # noqa: E402
from forge.engine import DesignError  # noqa: E402
from forge.requirements import evaluate  # noqa: E402
from forge.solve import solve  # noqa: E402
from forge.spec import default_spec  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("set", choices=("dev", "test"))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    briefs = json.load(open(os.path.join(here, "agent_briefs", f"{a.set}.json")))["briefs"]
    rows = []
    for b in briefs:
        req, t0 = b["requirements"], time.monotonic()
        res = RuleInterpreter().interpret(b["request"], None)
        start, source = res.spec, "offline parser"
        if not start or res.errors or (req.get("part_type") and start["template"] != req["part_type"]):
            start, source = default_spec(req["part_type"]), "part type's default"
        row = {"id": b["id"], "start": source}
        try:
            row["before"] = evaluate(start, req)["passed"]
            out = solve(start, req)
            row.update(passed=out["passed"], met=out["verdict"]["met"], total=out["verdict"]["total"], why=out["why"],
                       steps=[s["title"] for s in out["steps"]], changes=out["changes"],
                       not_met=[f"{r['requirement']}: {r['measured']}, wanted {r['wanted']}" for r in out["verdict"]["results"] if not r["passed"]])
        except DesignError as e:
            row.update(passed=False, error="; ".join([str(e), *e.errors]))
        row["seconds"] = round(time.monotonic() - t0, 1)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    out = {"set": a.set, "passed": sum(r["passed"] for r in rows), "total": len(rows),
           "passed_before_solving": sum(bool(r.get("before")) for r in rows), "results": rows}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, "w"), indent=1, ensure_ascii=False)
    print(f"{out['passed']} of {out['total']} met every requirement ({out['passed_before_solving']} did before solving)")


if __name__ == "__main__":
    main()
