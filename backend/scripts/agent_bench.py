#!/usr/bin/env python
"""The design-agent benchmark: a language model designs parts from written briefs with FORGE's MCP
tools, and FORGE's deterministic code grades the saved designs. See forge/bench/__init__.py.

Start a FORGE server for the run first (no rate limit, its own port and database), e.g.
    cd backend && FORGE_RATE_CAD=0 FORGE_RATE_AI=0 FORGE_DB=$PWD/data/bench.db \\
        .venv/bin/python -m uvicorn forge.api:app --port 8200

Commands (run from backend/):
    python scripts/agent_bench.py run      --set SET --model MODEL --base-url URL [--key-env NAME] ...
    python scripts/agent_bench.py status   --set SET
    python scripts/agent_bench.py grade    --set SET [--forge URL]
    python scripts/agent_bench.py evidence --set SET [--out DIR]

The key is read from the environment variable named by --key-env, or from that line of
backend/.env; its value is never printed, logged or written.

Exit codes: 0 done; 2 bad arguments or brief set; 3 stopped on a daily quota (run the same command
again later to resume); 4 setup problem (key, model name, FORGE not reachable).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge.bench import evidence as ev  # noqa: E402
from forge.bench.agent import Caps, ResumeMismatch, SetupError, load_transcript  # noqa: E402
from forge.bench.briefs import BriefError, load_set, set_name  # noqa: E402
from forge.bench.mcp_client import MCPClient, MCPError  # noqa: E402
from forge.bench.model import ModelClient, QuotaExhausted  # noqa: E402
from forge.bench.runner import REPO, default_label, forge_commit, grade_runs, run_set  # noqa: E402

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def read_env(name: str, env_file: Path = ENV_FILE) -> str | None:
    """The value of `name` from the environment, else from env_file (`NAME=value` or `export NAME=value`)."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        lines = Path(env_file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == name:
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            return v or None
    return None


def _runs_dir(args) -> Path:
    return Path(args.runs_dir) if args.runs_dir else REPO / "docs" / "evidence" / "agent" / set_name(args.set) / "transcripts"


def cmd_run(args) -> int:
    briefs = load_set(args.set)
    if args.briefs:
        wanted = args.briefs.split(",")
        unknown = set(wanted) - {b.id for b in briefs}
        if unknown:
            print(f"unknown brief id(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        briefs = [b for b in briefs if b.id in wanted]
    base = args.base_url or (read_env(args.base_url_env, Path(args.env_file)) if args.base_url_env else None)
    model_name = args.model or (read_env(args.model_env, Path(args.env_file)) if args.model_env else None)
    if not base or not model_name:
        print("give the model's base URL (--base-url or --base-url-env) and its name (--model or --model-env)", file=sys.stderr)
        return 2
    key = None
    if args.key_env:
        key = read_env(args.key_env, Path(args.env_file))
        if not key:
            print(f"{args.key_env} is not set in the environment nor in {args.env_file}", file=sys.stderr)
            return 4
    label = args.label or default_label(model_name, base)
    model = ModelClient(base, model_name, key, temperature=args.temperature, max_completion_tokens=args.max_completion_tokens,
                        min_interval_s=args.min_interval, max_wait_s=args.max_wait)
    mcp = MCPClient(args.forge)
    try:
        mcp.initialize()
    except MCPError as e:
        print(f"FORGE is not reachable at {args.forge}: {e}", file=sys.stderr)
        return 4
    caps = Caps(max_turns=args.max_turns, max_tool_calls=args.max_tool_calls, max_wall_s=args.max_wall,
                max_tokens=args.max_tokens)
    runs = _runs_dir(args)
    if args.restart_incomplete:
        for b in briefs:
            for a in range(1, args.attempts + 1):
                p = runs / label / f"{b.id}__a{a}.json"
                t = load_transcript(p)
                if t and t.get("status") != "complete":
                    n = 1
                    while p.with_name(f"{p.stem}.discarded-{n}.json").exists():
                        n += 1
                    p.rename(p.with_name(f"{p.stem}.discarded-{n}.json"))
                    print(f"kept the incomplete {p.name} as {p.stem}.discarded-{n}.json; starting it again")
    print(f"model {model_name} at {model.describe()['endpoint_host']} (label {label}); FORGE {args.forge}; "
          f"{len(briefs)} briefs × {args.attempts} attempt(s); transcripts in {runs}")
    try:
        r = run_set(briefs, set_name(args.set), model, mcp, runs, label, attempts=args.attempts, caps=caps,
                    compact=not args.no_compact, forge_meta=forge_commit(),
                    only_tools=args.tools.split(",") if args.tools else None)
    except QuotaExhausted as e:
        print(f"\nStopped: {e}\nEvery finished transcript is saved and the one in flight is saved up to its last "
              "step. To resume (for a daily quota, once it has reset), run the same command again: finished "
              "briefs are skipped and the unfinished one continues where it stopped.", file=sys.stderr)
        return 3
    except ValueError as e:  # --tools names a tool FORGE does not have
        print(f"\n{e}", file=sys.stderr)
        return 2
    except (SetupError, ResumeMismatch) as e:
        print(f"\nStopped: {e}\nFix this and run the same command again to resume"
              + (" (or add --restart-incomplete)." if isinstance(e, ResumeMismatch) else "."), file=sys.stderr)
        return 4
    finally:
        model.close()
        mcp.close()
    print(f"done: {r['ran']} run(s), {r['skipped_complete']} already complete")
    return 0


def cmd_status(args) -> int:
    briefs = load_set(args.set)
    runs = _runs_dir(args)
    labels = sorted(p.name for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []
    if not labels:
        print(f"no runs yet in {runs}")
    for label in labels:
        rows = {"complete": 0, "graded": 0, "incomplete": [], "missing": 0}
        for p in sorted((runs / label).glob("*__a*.json")):
            if p.name.endswith(".grade.json") or ".discarded" in p.name:
                continue
            t = load_transcript(p)
            if t and t.get("status") == "complete":
                rows["complete"] += 1
                rows["graded"] += ev.grade_path(p).exists()
            else:
                rows["incomplete"].append(p.stem)
        print(f"{label}: {rows['complete']} complete ({rows['graded']} graded) of {len(briefs)} briefs per attempt; "
              f"incomplete: {', '.join(rows['incomplete']) or 'none'}")
    return 0


def cmd_grade(args) -> int:
    mcp = MCPClient(args.forge)
    try:
        mcp.initialize()
        counts = grade_runs(_runs_dir(args), mcp, labels=args.label or None, regrade=args.regrade)
    except MCPError as e:
        print(f"Cannot grade: {e}", file=sys.stderr)
        return 4
    finally:
        mcp.close()
    print("graded: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing new"))
    return 0


def cmd_evidence(args) -> int:
    out = Path(args.out) if args.out else REPO / "docs" / "evidence" / "agent" / set_name(args.set)
    res = ev.write_evidence(_runs_dir(args), out)
    for m in res["models"]:
        print(f"{m['label']}: {m['passed']} of {m['graded']} passed; numbers stated correctly "
              f"{m['numbers']['correct']} of {m['numbers']['stated']}")
    print(f"wrote {out / 'README.md'} and {out / 'results.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--set", required=True, help="brief set name (backend/scripts/agent_briefs/<set>.json) or a path")
        p.add_argument("--runs-dir", help="where transcripts go (default docs/evidence/agent/<set>/transcripts)")

    r = sub.add_parser("run", help="run a model on a brief set (resumes; complete transcripts are skipped)")
    common(r)
    r.add_argument("--model", help="the model id the API expects, e.g. gemini-2.5-flash")
    r.add_argument("--model-env", help="or: the environment variable holding the model id")
    r.add_argument("--base-url", help="OpenAI-compatible base URL, e.g. https://api.groq.com/openai/v1")
    r.add_argument("--base-url-env", help="or: the environment variable holding the base URL")
    r.add_argument("--key-env", help="the environment variable (or backend/.env line) holding the API key; omit for a local server")
    r.add_argument("--env-file", default=str(ENV_FILE), help="file read for the variables above when not in the environment")
    r.add_argument("--label", help="folder name for this model's transcripts (default <model>@<host>)")
    r.add_argument("--forge", default="http://127.0.0.1:8200", help="the FORGE server under test")
    r.add_argument("--briefs", help="comma-separated brief ids (default: all)")
    r.add_argument("--attempts", type=int, default=1)
    r.add_argument("--max-turns", type=int, default=Caps.max_turns)
    r.add_argument("--max-tool-calls", type=int, default=Caps.max_tool_calls)
    r.add_argument("--max-wall", type=float, default=Caps.max_wall_s, help="seconds of active time per run")
    r.add_argument("--max-tokens", type=int, default=Caps.max_tokens, help="reported tokens per run")
    r.add_argument("--max-completion-tokens", type=int, default=2048, help="max_tokens of each model request")
    r.add_argument("--temperature", type=float, default=0.0)
    r.add_argument("--min-interval", type=float, default=0.0, help="seconds between model requests (e.g. 6 for 10 per minute)")
    r.add_argument("--max-wait", type=float, default=120.0, help="longest rate-limit wait; a longer one stops the run as a quota")
    r.add_argument("--tools", help="comma-separated subset of FORGE's tools to offer (default: all that tools/list returns); "
                                   "the same subset should be used for every model of a set")
    r.add_argument("--no-compact", action="store_true", help="send every tool result in full")
    r.add_argument("--restart-incomplete", action="store_true",
                   help="keep incomplete transcripts aside (*.discarded-N.json) and start those runs again")
    r.set_defaults(fn=cmd_run)

    s = sub.add_parser("status", help="what is complete, graded and incomplete")
    common(s)
    s.set_defaults(fn=cmd_status)

    g = sub.add_parser("grade", help="grade complete transcripts with FORGE's check_requirements")
    common(g)
    g.add_argument("--forge", default="http://127.0.0.1:8200", help="the FORGE server the designs were saved on")
    g.add_argument("--label", action="append", help="only this label (repeatable)")
    g.add_argument("--regrade", action="store_true", help="grade again runs that already have a grade")
    g.set_defaults(fn=cmd_grade)

    e = sub.add_parser("evidence", help="write README.md and results.json from transcripts and grades")
    common(e)
    e.add_argument("--out", help="default docs/evidence/agent/<set>")
    e.set_defaults(fn=cmd_evidence)

    args = ap.parse_args(argv)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no per-request lines
    try:
        return args.fn(args)
    except BriefError as e:
        print(f"brief set: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
