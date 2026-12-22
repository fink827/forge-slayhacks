"""Run held-out set 2 (docs/evidence/systems/architect_runs/heldout2/ARCHITECT_HELDOUT_2.md) once, through the local route.

    python -m forge.bench.architect_heldout2 --env <path to .env> --url http://127.0.0.1:8052

The requests and `expect` entries are read from the file's machine-readable JSON block, unchanged, and graded by
architect_eval.judge (the machine score). Written before any request was sent:
- Each request is sent once. A run that got no answer because of the infrastructure (a provider server error, a
  rate limit that ran out, a timeout, the route returning no result) is kept as <id>.cut_off_N.json and sent
  again, at most twice. A run that ended by itself counts and is never repeated.
- When the daily quota is used up the run stops; started again, it skips the requests that have a record.
- Decline full credit (the file's own criterion: an explicit decline naming the unsupported item): the model
  answered {"cannot": ...} (`declined` is set) and the reason contains one of DECLINE_WORDS for that request.
- Design full credit needs geometry checks this script does not make: recorded as "unverified".
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import httpx

from .architect_eval import RUNS, read_key, run_one

SOURCE = Path(__file__).resolve().parents[3] / "docs" / "evidence" / "systems" / "architect_runs" / "heldout2" / "ARCHITECT_HELDOUT_2.md"
DECLINE_WORDS = {"h2_ball_screw": ("ball screw", "ball nut", "recirculat", "preload"),
                 "h2_vacuum_pickup": ("pump", "suction", "vacuum"),
                 "h2_catalog_servo": ("hs-55", "hs55", "servo", "horn", "spline")}


def requests() -> list[dict]:
    block = re.search(r"## Machine-readable requests\s*```json\n(.*?)\n```", SOURCE.read_text(), re.S)[1]
    return json.loads(block)["requests"]


def infra(rec: dict) -> bool:
    e = rec.get("error") or ""
    return rec.get("route_ok") is None and not rec.get("attempts") and "quota" not in e


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--env", type=Path, required=True)
    a.add_argument("--url", default="http://127.0.0.1:8052")
    a.add_argument("--out", type=Path, default=RUNS / "heldout2")
    o = a.parse_args()
    key = read_key(o.env)
    entries = requests()
    o.out.mkdir(parents=True, exist_ok=True)
    (o.out / "requests_heldout2.json").write_text(json.dumps({"source": str(SOURCE.relative_to(SOURCE.parents[5])), "requests": entries},
                                                             indent=1, ensure_ascii=False) + "\n")
    for e in entries:
        if (o.out / f"{e['id']}.json").exists():
            continue
        for n in range(3):
            try:
                rec, stop = run_one(e, o.url, key)
            except httpx.HTTPError as x:      # a timeout or a dropped connection: no answer at all
                rec, stop = {"id": e["id"], "kind": e["kind"], "request": e["request"], "pass": False, "missed": ["no answer"],
                             "route_ok": None, "attempts": [], "error": f"{type(x).__name__}"}, False
            if e.get("cannot"):
                why = (rec.get("declined") or "").lower()
                rec["decline_full_credit"] = bool(rec["pass"] and why and any(w in why for w in DECLINE_WORDS[e["id"]]))
            else:
                rec["full_credit"] = "unverified" if rec["pass"] else False
            text = json.dumps(rec, indent=1, ensure_ascii=False)
            assert key not in text, "the key is in the record: not saved"
            final = not infra(rec) or stop or n == 2
            (o.out / (f"{e['id']}.json" if final else f"{e['id']}.cut_off_{n + 1}.json")).write_text(text + "\n")
            print(f"{'PASS' if rec['pass'] else 'FAIL'}  {e['id']}  proposals {len(rec['attempts'])}  tokens {rec.get('tokens')}  "
                  f"{rec.get('seconds')} s  {rec.get('declined') or rec.get('error') or '; '.join(rec['missed'])}"
                  + ("" if final else "  (no answer: sent again)"), flush=True)
            if final:
                break
        if stop:
            print("The quota is used up: stopped.")
            return
    print("done")


if __name__ == "__main__":
    main()
