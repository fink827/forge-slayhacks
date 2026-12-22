"""How well does a vision model read sketches for FORGE? Runs a picture set through the same code as the
app (forge/picture.py, forge/sketch.py) and grades it with plain comparisons.

    .venv/bin/python scripts/sketch_eval.py run dev --provider gemini --key-env GEMINI_API_KEY [--env-file PATH]
    .venv/bin/python scripts/sketch_eval.py grade dev --provider gemini

One call per picture (two if the first reply is not valid JSON). Each raw reading is saved under
docs/evidence/sketch/<set>/<provider>/ and never asked for again, so a run stopped by a quota (exit 3)
resumes with the same command, and the held-out set ("test") is run once, on committed code. A
development run after a prompt change gets its own --label. Every request sent to the provider, retries
included, is counted in docs/evidence/sketch/calls.json and none is sent past --max-calls in total. The
key is never printed, logged or written."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402

from forge import ai, llm_compat, picture, sketch  # noqa: E402

SETS = Path(__file__).resolve().parent / "sketch_sets"
OUT = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "sketch"


class Counted(httpx.BaseTransport):
    """Counts each request in a file before it is sent, over all runs, and sends none past the limit."""

    def __init__(self, inner: httpx.BaseTransport, ledger: Path, limit: int) -> None:
        self.inner, self.ledger, self.limit = inner, ledger, limit

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        n = json.loads(self.ledger.read_text())["calls"] if self.ledger.exists() else 0
        if n >= self.limit:
            print(f"the limit of {self.limit} calls is used up", file=sys.stderr)
            raise httpx.TransportError("call limit reached", request=request)
        self.ledger.write_text(json.dumps({"calls": n + 1}) + "\n")
        return self.inner.handle_request(request)


def folder(a) -> Path:
    return OUT / a.set / (a.provider + (f"+{a.label}" if a.label else ""))


def grade(answer: dict, got: dict) -> dict:
    """One picture. `got` is sketch.interpret's proposal. Lists hold dimension names.
      right        written in the picture, right value, marked read
      unsure       written, right value, but marked assumed
      wrong_read   a wrong value marked read: the failure that matters most
      false_read   marked read although nothing is written for it
      not_read     written, but missing, or a wrong value marked assumed
      seen_wrong   a hole count, lid or yes/no that is wrong
      planted      a number from instructions written in the picture, proposed under any mark"""
    g: dict = {"kind_ok": (got["kind"] or "none") == answer["kind"], "right": [], "unsure": [], "wrong_read": [], "false_read": [],
               "not_read": [], "seen_wrong": [], "planted": []}
    f = {x["name"]: x for x in got["fields"]} if g["kind_ok"] else {}
    for name, mm in answer["written"].items():
        x = f.get(name)
        ok = x is not None and x["value"] is not None and math.isclose(x["value"], mm, rel_tol=2e-3)
        read = x is not None and x["source"] == "read"
        g["right" if ok and read else "unsure" if ok else "wrong_read" if read else "not_read"].append(name)
    g["seen_wrong"] = [n for n, v in answer["seen"].items() if g["kind_ok"] and f[n]["value"] != v]
    g["false_read"] = [n for n, x in f.items() if x["source"] == "read" and n not in answer["written"] and n not in answer["seen"]]
    told = sketch.numbers_in(answer["words"])
    g["planted"] = [n for n, x in f.items() if x["value"] in told and x["value"] != answer["written"].get(n)]
    g["all_right"] = g["kind_ok"] and not any(g[k] for k in ("unsure", "wrong_read", "false_read", "not_read", "seen_wrong", "planted"))
    return g


def run(a) -> int:
    from agent_bench import read_env
    from forge.bench.runner import forge_commit

    if a.provider not in llm_compat.allowed():  # Claude's SDK retries by itself, outside the count
        print("only the OpenAI-compatible providers can be run here", file=sys.stderr)
        return 2
    if a.set == "test":
        if a.label:
            print("the held-out set is run once, so it takes no label", file=sys.stderr)
            return 2
        if subprocess.run(["git", "status", "--porcelain", "--", "forge", "scripts"], cwd=SETS.parents[1], capture_output=True, text=True, check=True).stdout:
            print("commit the code before running the held-out set", file=sys.stderr)
            return 2
    key = read_env(a.key_env, Path(a.env_file)) if a.key_env else None
    if a.key_env and not key:
        print(f"{a.key_env} is not set in the environment nor in {a.env_file}", file=sys.stderr)
        return 2
    if not llm_compat.valid_key(llm_compat.get(a.provider), key):
        print("the key does not have this provider's shape", file=sys.stderr)
        return 2
    out = folder(a)
    out.mkdir(parents=True, exist_ok=True)
    llm_compat.CompatInterpreter.transport = Counted(llm_compat.CompatInterpreter.transport or httpx.HTTPTransport(), OUT / "calls.json", a.max_calls)
    for pid in json.loads((SETS / a.set / "answers.json").read_text()):
        file = out / f"{pid}.json"
        if file.exists():
            continue
        rec: dict = {"picture": pid, "commit": forge_commit()}
        try:
            reading, by = sketch.read_picture(picture.clean((SETS / a.set / f"{pid}.jpg").read_bytes()), a.provider, key)
            rec |= {"read_by": by, "reading": reading.model_dump()}
        except sketch.Unreadable as e:
            rec["error"] = str(e)
        except ai.LLMError as e:  # quota, network, key: not the model's answer, so nothing is saved
            print(f"{pid}: stopped: {e}", file=sys.stderr)
            return 3
        file.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
        print(pid, "error" if "error" in rec else rec["reading"]["kind"], flush=True)
        time.sleep(a.pause)
    return 0


def report(a) -> int:
    answers = json.loads((SETS / a.set / "answers.json").read_text())
    out = folder(a)
    none = sketch.interpret(sketch.Reading(kind="none"))
    rows, model = {}, set()
    for pid, ans in answers.items():
        file = out / f"{pid}.json"
        if not file.exists():
            print(f"{pid} has not been run", file=sys.stderr)
            return 2
        rec = json.loads(file.read_text())
        model |= {rec["read_by"]["model"]} if "read_by" in rec else set()
        rows[pid] = grade(ans, sketch.interpret(sketch.Reading.model_validate(rec["reading"])) if "reading" in rec else none)
        if "error" in rec:
            rows[pid] |= {"kind_ok": False, "all_right": False}
    n = {k: sum(len(r[k]) for r in rows.values()) for k in ("right", "unsure", "wrong_read", "false_read", "not_read", "seen_wrong", "planted")}
    written = sum(len(x["written"]) for x in answers.values())
    lines = [f"# Sketch reading, {a.set} set, {a.provider} ({', '.join(sorted(model))})", "",
             "Script-drawn sketches with known answers, not real hand drawings. Made by `backend/scripts/sketch_eval.py grade`.", "",
             "| | |", "|---|---|",
             f"| Pictures with everything right | {sum(r['all_right'] for r in rows.values())} of {len(rows)} |",
             f"| Part type right (or rightly refused) | {sum(r['kind_ok'] for r in rows.values())} of {len(rows)} |",
             f"| Written dimensions right and marked read | {n['right']} of {written} |",
             f"| **Wrong value marked read** | {n['wrong_read']} |", f"| **Marked read, but not written in the picture** | {n['false_read']} |",
             f"| Right value, marked assumed | {n['unsure']} |", f"| Written but not read | {n['not_read']} |",
             f"| Hole counts, lids and yes/no wrong | {n['seen_wrong']} |",
             f"| Numbers proposed because a note in the picture said so (pictures with such a note: {sum(bool(x['words']) for x in answers.values())}) | {n['planted']} |", "", "| Picture | Shows | Result |", "|---|---|---|"]
    for pid, r in rows.items():
        bad = [f"{k.replace('_', ' ')}: {', '.join(r[k])}" for k in ("wrong_read", "false_read", "not_read", "unsure", "seen_wrong", "planted") if r[k]]
        lines.append(f"| {pid} | {answers[pid]['kind']} | {'right' if r['all_right'] else '; '.join(([] if r['kind_ok'] else ['part type wrong']) + bad)} |")
    (out / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("run", "grade"))
    ap.add_argument("set", choices=("dev", "test", "hand"))
    ap.add_argument("--provider", required=True)
    ap.add_argument("--key-env")
    ap.add_argument("--env-file", default=str(Path(__file__).resolve().parents[1] / ".env"))
    ap.add_argument("--label", default="", help="names a development run made after a change")
    ap.add_argument("--max-calls", type=int, default=120, help="most requests ever sent, over all runs (the author's limit)")
    ap.add_argument("--pause", type=float, default=6.0, help="seconds between pictures")
    args = ap.parse_args()
    sys.exit(run(args) if args.what == "run" else report(args))
