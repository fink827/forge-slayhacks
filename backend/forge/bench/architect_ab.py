"""Run the development set against two local servers, one request at a time, alternating between them:
old rules on one port, new rules on the other. Same pass criterion as architect_eval (its `run_one`).

    python -m forge.bench.architect_ab --env <path to .env> --old http://127.0.0.1:8050 --new http://127.0.0.1:8051 --out DIR

The key is read from the env file and sent only in a header (architect_eval.run_one). A run that the provider
cut off (a server error, not the quota) is kept as <id>.cut_off_N.json and sent again, at most twice; a run that
ended by itself counts and is never repeated. When the quota is used up, the run stops.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .architect_eval import RUNS, read_key, run_one


def cut_off(rec: dict) -> bool:
    e = (rec.get("error") or "")
    return rec.get("route_ok") is None and not rec.get("attempts") and "quota" not in e and bool(e)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--env", type=Path, required=True)
    a.add_argument("--old", required=True)
    a.add_argument("--new", required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--only", default="")
    o = a.parse_args()
    key = read_key(o.env)
    entries = json.loads((RUNS / "requests_development.json").read_text())["requests"]
    only = [x for x in o.only.split(",") if x]
    score = {"old": [0, 0], "new": [0, 0]}
    for i, e in enumerate(entries):
        if only and e["id"] not in only:
            continue
        # alternate which side goes first, so neither always meets the provider fresher
        for side in (("old", "new") if i % 2 == 0 else ("new", "old")):
            url = o.old if side == "old" else o.new
            d = o.out / side
            d.mkdir(parents=True, exist_ok=True)
            if (d / f"{e['id']}.json").exists():
                continue
            for n in range(3):
                rec, stop = run_one(e, url, key)
                rec["rules"] = side
                text = json.dumps(rec, indent=1, ensure_ascii=False)
                assert key not in text, "the key is in the record: not saved"
                final = not cut_off(rec) or stop or n == 2
                (d / (f"{e['id']}.json" if final else f"{e['id']}.cut_off_{n + 1}.json")).write_text(text + "\n")
                print(f"{side:3}  {'PASS' if rec['pass'] else 'FAIL'}  {e['id']}  proposals {len(rec['attempts'])}  tokens {rec['tokens']}  "
                      f"{rec['seconds']} s  {rec['declined'] or rec['error'] or '; '.join(rec['missed'])}" + ("" if final else "  (cut off: sent again)"),
                      flush=True)
                if final:
                    break
            score[side][0] += rec["pass"]
            score[side][1] += 1
            if stop:
                print("The quota is used up: stopped.", score)
                return
    print("old", score["old"], "new", score["new"])


if __name__ == "__main__":
    main()
