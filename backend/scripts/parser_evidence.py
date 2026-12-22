"""How well the offline parser reads everyday requests, before and after a change.

    cd forge/backend && .venv/bin/python scripts/parser_evidence.py [--before [revision omitted] --before …] [--show-test] [--note TEXT]

Scores the rule-based parser (no key, the one every keyless visitor gets) with the grading of
scripts/eval_claude.py on three sets: the built-in cases, scripts/eval_sets/dev.json and dev2.json
(whose failures are looked at and fixed) and scripts/eval_sets/test.json (only its score is looked at
while fixing, so the number isn't tuned to it). "Before" runs the parser as it was at the given
commit (`git archive` of backend/forge into a temporary folder), "after" the working tree; both
are graded by the same script, and every accepted spec is built with the kernel. Several
--before commits give one column each, oldest first. Writes
docs/evidence/parser/README.md and results.json. --show-test also lists the test set's
remaining failures: use it only for the final report, after the last fix.
With four --before commits (oldest first: before the parser work, then after rounds 2, 3 and 4) the columns are
headed by stage and date, and each held-out set's last blind score is marked; see STAGES below.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime

BACKEND = pathlib.Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
OUT = ROOT / "docs" / "evidence" / "parser"
SETS = ("built-in", "dev", "dev2", "test", "test2", "test3")

# Runs in a child process with the parser to score first on sys.path.
CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])          # the forge package to score
from forge import ai                     # imported first: eval_claude puts the working tree on sys.path
assert ai.__file__.startswith(sys.argv[1]), ai.__file__
sys.path.insert(1, sys.argv[2])          # scripts/ (eval_claude's grading)
import eval_claude
out = {}
for name in ("built-in", "dev", "dev2", "test", "test2", "test3"):
    try:
        cases = eval_claude.CASES if name == "built-in" else json.load(open(f"{sys.argv[2]}/eval_sets/{name}.json"))["cases"]
    except FileNotFoundError:
        continue
    r = eval_claude.run(ai.RuleInterpreter(), "rules", cases, build=True, quiet=True)
    out[name] = {"passed": r["passed"], "total": r["total"],
                 "failures": [{"request": x["request"], "why": x["why"]} for x in r["rows"] if not x["pass"]]}
print("@@RESULT@@" + json.dumps(out))
"""


def score(forge_parent: pathlib.Path) -> dict:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-c", CHILD, str(forge_parent), str(BACKEND / "scripts")],
                       capture_output=True, text=True, env=env, cwd=BACKEND)
    line = next((x for x in r.stdout.splitlines() if x.startswith("@@RESULT@@")), None)
    if line is None:
        sys.exit(f"scoring failed:\n{r.stderr[-3000:]}")
    return json.loads(line[len("@@RESULT@@"):])


# What the earlier columns are, by stage and date, so the page does not rely on commit ids (an id means nothing
# in a copy without this history). Used when exactly four --before commits are given, oldest first: the build
# before the parser work and the builds after rounds 2, 3 and 4. The current build is round 5. With any other
# number of columns the commit ids are the headings and no cell is marked.
STAGES = ["before the parser work, 27 Nov", "after round 2, 28 Nov", "after round 3, 28 Nov", "after round 4, 28 Nov"]
NOW_STAGE = "round 5, 28 Nov"
# the column holding each held-out set's last blind score (before its failures were seen) (index into STAGES)
HELD_OUT_COLUMN = {"test": 1, "test2": 2, "test3": 3}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--before", action="append", help="commit(s) to score as earlier columns (required: a revision of the development history, which is not in this copy)")
    ap.add_argument("--note", default="", help="a paragraph for the page (e.g. when the test failures were first looked at)")
    ap.add_argument("--show-test", action="store_true", help="also list the test set's failures (final report only)")
    a = ap.parse_args()
    t0 = time.perf_counter()
    commits = a.before or sys.exit("--before is required: " + "This script replays revisions of the development repository's history, which this one-commit copy does not contain. Pass revisions of your own history to use it.")
    earlier = []
    for commit in commits:
        with tempfile.TemporaryDirectory() as td:
            archive = subprocess.run(["git", "archive", commit, "backend/forge"], cwd=ROOT, capture_output=True,
                                     check=True).stdout
            subprocess.run(["tar", "-x", "-C", td], input=archive, check=True)
            earlier.append({"commit": commit, **score(pathlib.Path(td) / "backend")})
    after = score(BACKEND)
    head = git("rev-parse", "--short", "HEAD")
    dirty = bool(git("status", "--porcelain", "backend/forge"))
    sizes = {n: len(json.loads((BACKEND / "scripts" / "eval_sets" / f"{n}.json").read_text())["cases"])
             for n in ("dev", "dev2", "test", "test2", "test3")}
    result = {"when": datetime.now().isoformat(timespec="minutes"), "machine": platform.platform(),
              "earlier": earlier, "after": {"commit": head + ("+changes" if dirty else ""), **after},
              "seconds": round(time.perf_counter() - t0, 1), "test_failures_shown": a.show_test}
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.show_test:  # keep the test set's individual results unseen until the final report
        for col in result["earlier"] + [result["after"]]:
            for name in ("test", "test2", "test3"):
                col[name]["failures"] = []
    (OUT / "results.json").write_text(json.dumps(result, indent=1) + "\n")

    def pct(x: dict) -> str:
        return f"{x['passed']}/{x['total']} ({100 * x['passed'] / x['total']:.0f} %)"

    staged = len(earlier) == len(STAGES)
    heads = STAGES if staged else [f"`{c['commit']}`" for c in earlier]
    now_head = NOW_STAGE if staged else f"`{result['after']['commit']}`"

    def cells(name: str) -> list:
        """The earlier columns of one held-out set; its last blind score is marked."""
        return [pct(c[name]) + (" (held out)" if staged and i == HELD_OUT_COLUMN[name] else "") for i, c in enumerate(earlier)]

    md = ["# Offline parser: how well it reads everyday requests", "",
          "Generated by `backend/scripts/parser_evidence.py` from [`results.json`](results.json); do not edit by hand. "
          f"Run {result['when']} on {result['machine']}, {result['seconds']} s.", "",
          "Without an API key every request is read by FORGE's offline, rule-based parser (not AI). This page scores "
          "it on requests written as a user might type them. A request passes when the parser picks the right part "
          "type (or rightly refuses), sets every value the request states (numbers within 1 %), and the resulting "
          "design validates and builds in the CAD kernel. Values a request doesn't state are not graded.", "",
          "| Set | What it is | " + " | ".join(heads) + f" | now ({now_head}) |",
          "|---|---|" + "---|" * (len(earlier) + 1),
          f"| test3 | {sizes['test3']} new requests written after round 3 and committed before round 4's fixes"
          "; held out until the round 4 build (the marked score), then round 5 fixed its failures | "
          + " | ".join(cells("test3")) + f" | {pct(after['test3'])} |",
          f"| test2 | {sizes['test2']} new requests written after round 2 and committed before round 3's fixes"
          "; held out until the round 3 build (the marked score), then round 4 fixed its failures | "
          + " | ".join(cells("test2")) + f" | {pct(after['test2'])} |",
          f"| test | {sizes['test']} new requests, written with the dev set before any change; held out until the round 2 build (the marked score), "
          "then its failures were seen and round 3 fixed them | " + " | ".join(cells("test"))
          + f" | {pct(after['test'])} |",
          f"| dev | {sizes['dev']} new requests whose failures were looked at and fixed (round 1) | "
          + " | ".join(pct(c["dev"]) for c in earlier) + f" | {pct(after['dev'])} |",
          f"| dev2 | {sizes['dev2']} more, other phrasing styles, written after round 1 and fixed in round 2 | "
          + " | ".join(pct(c["dev2"]) for c in earlier) + f" | {pct(after['dev2'])} |",
          "| built-in | the cases in `scripts/eval_claude.py` (written earlier, partly tuned to) | "
          + " | ".join(pct(c["built-in"]) for c in earlier) + f" | {pct(after['built-in'])} |", "",
          "**Read the held-out scores:** test in the round 2 column, test2 in the round 3 column and test3 in the "
          "round 4 column (each marked \"held out\" in the table), each taken before that set's failures were seen. The dev sets were used to find what to fix, so their scores are flattered. All sets were written by the same author (a Claude Code session) on the same day, who "
          "therefore knew the test requests; the fixes are general rules (phrasings, word orders, synonyms), not "
          "special cases, but that is a limit of this measurement. A request that states no value beyond the part "
          "type passes on the part type alone.", "",
          "Since this change the parser also says which numbers it could not place (\"Not used: 3 mm — …\") instead "
          "of dropping them silently.", ""] + ([a.note, ""] if a.note else [])
    for name in ("dev", "dev2"):
        fails = result["after"][name]["failures"]
        md += [f"## {name} failures (after)", ""] + ([f"- {f['request']} — {'; '.join(f['why'])}" for f in fails] or ["None."]) + [""]
    if a.show_test:
        for name in ("test3", "test2", "test"):
            md += [f"## {name} failures (now; listed for the final report)", ""]
            md += [f"- {f['request']} — {'; '.join(f['why'])}" for f in after[name]["failures"]] or ["None."]
            md += [""]
    (OUT / "README.md").write_text("\n".join(md))
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
