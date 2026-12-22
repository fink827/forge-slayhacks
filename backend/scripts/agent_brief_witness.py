"""Show that every benchmark brief can be solved.

For each brief in backend/scripts/agent_briefs/<set>.json, grade the hand-made design in
agent_briefs/witness/<set>.json with FORGE's requirements checker (the same code that grades a
model's design). Deterministic engineering code; no model is involved.

    cd backend && .venv/bin/python scripts/agent_brief_witness.py dev test

Exits 1 if any witness fails or is refused.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge.requirements import evaluate  # noqa: E402
from forge.routes.mcp import _spec_from  # noqa: E402

HERE = Path(__file__).resolve().parent / "agent_briefs"


def main(sets: list[str]) -> int:
    bad = 0
    for s in sets:
        briefs = json.loads((HERE / f"{s}.json").read_text())["briefs"]
        witness = json.loads((HERE / "witness" / f"{s}.json").read_text())["witness"]
        for b in briefs:
            t0 = time.time()
            try:
                r = evaluate(_spec_from(dict(witness[b["id"]])), b["requirements"])
            except Exception as e:  # noqa: BLE001: a refusal is a result to report
                bad += 1
                print(f"REFUSED {b['id']}: {e} {getattr(e, 'errors', '')}", flush=True)
                continue
            unmet = [f"{x['requirement']}: wanted {x['wanted']}, measured {x['measured']}"
                     for x in r["results"] if not x["passed"]]
            bad += bool(unmet)
            print(("PASS" if not unmet else "FAIL"), b["id"], f"{r['met']}/{r['total']}", f"{time.time() - t0:.0f} s",
                  *unmet, sep=" | ", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["dev", "test"]))
