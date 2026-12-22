"""The evidence for a set: `README.md` and `results.json`, from the transcripts and their grades.

Deterministic: the same transcripts and grades give the same bytes (sorted keys and rows, dates
taken from the transcripts, never from the clock). Holds no key: a transcript names the model and
the endpoint's host only.
"""
from __future__ import annotations

import json
import os
import statistics
from pathlib import Path
from typing import Any

from .agent import CONTEXT_POLICY, FORMAT, is_complete, load_transcript, write_atomic
from .grade import NUMBER_RULE
from .prompt import TASK_PROMPT

OUTCOMES = ("passed", "failed", "no_design", "error")


def grade_path(transcript_path: Path) -> Path:
    p = Path(transcript_path)
    return p.with_name(p.name[:-len(".json")] + ".grade.json")


def transcripts(runs_dir: Path) -> list[Path]:
    """Every transcript under runs_dir/<label>/, sorted (grade files and temporary files excluded)."""
    runs_dir = Path(runs_dir)
    if not runs_dir.is_dir():
        return []
    return sorted(p for p in runs_dir.glob("*/*.json")
                  if not p.name.endswith(".grade.json") and not p.name.startswith(".") and ".discarded" not in p.name)


def _median(xs: list[float]) -> float | None:
    return round(float(statistics.median(xs)), 3) if xs else None


def _unmet_text(u: dict) -> str:
    parts = [u.get("requirement", "?")]
    if u.get("wanted") is not None or u.get("measured") is not None:
        parts.append(f"wanted {u.get('wanted')}, measured {u.get('measured')}")
    return ": ".join(parts)


def collect(runs_dir: Path, out_dir: Path) -> dict:
    by_label: dict[str, dict] = {}
    set_names: set[str] = set()
    for p in transcripts(runs_dir):
        t = load_transcript(p)
        if not t or t.get("format") != FORMAT:
            continue
        set_names.add(t.get("set", ""))
        label = t["label"]
        m = by_label.setdefault(label, {"label": label, "model": t["model"]["model"],
                                        "endpoint_host": t["model"]["endpoint_host"], "runs": [], "incomplete": [],
                                        "commits": set(), "dates": set(), "temperature": t["model"].get("temperature"),
                                        "caps": json.dumps(t.get("caps"), sort_keys=True)})
        for s in t.get("sessions", []):
            for k in ("started_at", "ended_at"):
                if s.get(k):
                    m["dates"].add(s[k][:10])
        commit = (t.get("forge") or {}).get("commit")
        if commit:
            m["commits"].add(commit + (" (with uncommitted changes)" if (t.get("forge") or {}).get("commit_dirty") else ""))
        rel = os.path.relpath(p, out_dir)
        if not is_complete(t):
            m["incomplete"].append({"brief_id": t["brief"]["id"], "attempt": t["attempt"], "status": t.get("status"),
                                    "transcript": rel})
            continue
        g = load_transcript(grade_path(p))
        row: dict[str, Any] = {
            "brief_id": t["brief"]["id"], "attempt": t["attempt"], "transcript": rel,
            "outcome": g["outcome"] if g else "not_graded", "stop_reason": t.get("stop_reason"),
            "turns": t["counts"]["turns"], "tool_calls": t["counts"]["tool_calls"],
            "harness_corrections": t["counts"].get("harness_corrections", 0),
            "total_tokens": t["usage"]["total_tokens"] if t["usage"]["calls_reported"] else None,
            "tokens_unreported_calls": t["usage"]["calls_unreported"], "active_s": t["active_s"],
        }
        if g:
            row["view_url"] = g.get("view_url")
            if g["outcome"] == "failed":
                row["unmet"] = [_unmet_text(u) for u in g.get("unmet", [])]
            if g["outcome"] == "error":
                row["reason"] = g.get("reason")
            n = g.get("numbers") or {}
            row["numbers"] = {"stated": n.get("stated", 0), "found_in_tool_results": n.get("found_in_tool_results", 0),
                              "from_brief": n.get("from_brief", 0),
                              "not_found": [{"text": x["text"], "context": x["context"]} for x in n.get("not_found", [])]}
        m["runs"].append(row)

    models = []
    for label in sorted(by_label):
        m = by_label[label]
        runs = sorted(m["runs"], key=lambda r: (r["brief_id"], r["attempt"]))
        graded = [r for r in runs if r["outcome"] in OUTCOMES]
        counts = {k: sum(r["outcome"] == k for r in graded) for k in OUTCOMES}
        stops: dict[str, int] = {}
        for r in runs:
            stops[r["stop_reason"] or "none"] = stops.get(r["stop_reason"] or "none", 0) + 1
        nums = [r["numbers"] for r in graded if "numbers" in r]
        unfound = [{"brief_id": r["brief_id"], "attempt": r["attempt"], "not_found": r["numbers"]["not_found"]}
                   for r in graded if r.get("numbers", {}).get("not_found")]
        stated = sum(n["stated"] for n in nums)
        correct = sum(n["found_in_tool_results"] + n["from_brief"] for n in nums)
        models.append({
            "label": label, "model": m["model"], "endpoint_host": m["endpoint_host"], "temperature": m["temperature"],
            "caps": json.loads(m["caps"]) if m["caps"] != "null" else None,
            "forge_commits": sorted(m["commits"]), "dates": sorted(m["dates"]),
            "runs_complete": len(runs), "graded": len(graded), **counts,
            "not_graded": len(runs) - len(graded),
            "pass_rate": round(counts["passed"] / len(graded), 3) if graded else None,
            "median": {"turns": _median([r["turns"] for r in runs]), "tool_calls": _median([r["tool_calls"] for r in runs]),
                       "total_tokens": _median([r["total_tokens"] for r in runs if r["total_tokens"] is not None]),
                       "active_s": _median([r["active_s"] for r in runs])},
            "runs_without_token_counts": sum(1 for r in runs if r["total_tokens"] is None),
            "stop_reasons": dict(sorted(stops.items())),
            "numbers": {"answers": len(nums), "stated": stated, "correct": correct,
                        "found_in_tool_results": sum(n["found_in_tool_results"] for n in nums),
                        "from_brief": sum(n["from_brief"] for n in nums), "not_found": stated - correct,
                        "answers_with_numbers_not_found": unfound},
            "incomplete": sorted(m["incomplete"], key=lambda r: (r["brief_id"], r["attempt"])),
            "runs": runs,
        })
    return {"set": sorted(set_names)[0] if len(set_names) == 1 else sorted(set_names), "format": FORMAT,
            "graded_by": "FORGE's check_requirements tool (deterministic engineering code) on the design saved by "
                         "the run's last successful save_design; the model's own text is not used for the outcome",
            "pass_rate_is": "passed ÷ graded runs; failed, no_design and error all count as not passed",
            "task_prompt": TASK_PROMPT, "context_policy": CONTEXT_POLICY, "number_rule": NUMBER_RULE, "models": models}


def _fmt(x: Any, unit: str = "") -> str:
    if x is None:
        return "—"
    if isinstance(x, float) and x.is_integer() and unit != " s":
        x = int(x)
    if isinstance(x, float):
        x = f"{x:.1f}" if abs(x) >= 10 or unit == " s" else f"{x:g}"
    return f"{x}{unit}"


def _outcome_cell(r: dict) -> str:
    o = r["outcome"]
    if o == "failed" and r.get("unmet"):
        return "failed (" + "; ".join(u.split(":", 1)[0] for u in r["unmet"]) + ")"
    if o == "error":
        return "error"
    if o == "no_design":
        return f"no design ({r['stop_reason']})"
    return o.replace("_", " ")


def render_readme(res: dict) -> str:
    L: list[str] = []
    name = res["set"] if isinstance(res["set"], str) else ", ".join(res["set"])
    L.append(f"# Design-agent benchmark: set `{name}`\n")
    L.append("A language model gets each written brief and FORGE's MCP tools, designs the part and saves it. "
             "FORGE's deterministic code then grades the saved design against the brief's requirements "
             "(`check_requirements`), independently of anything the model said. The model is the only AI here; "
             "the CAD kernel, measurements, FEA and the grader are engineering code. Every transcript is kept "
             "unedited next to this file. Generated by `backend/scripts/agent_bench.py evidence` from the "
             "transcripts; do not edit by hand.\n")
    L.append("## Results per model\n")
    L.append("| Model | Endpoint | Passed | Pass rate | Failed | No design | Error | Median turns | Median tool calls "
             "| Median tokens | Median time | Numbers stated correctly |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    # Two labels can hold the same model at the same endpoint (a later run kept apart from an earlier one):
    # then the label is what tells the rows apart, so it is shown.
    seen = [(m["model"], m["endpoint_host"]) for m in res["models"]]
    shared = {k for k in seen if seen.count(k) > 1}

    def tag(m: dict) -> str:
        return f" (label `{m['label']}`)" if (m["model"], m["endpoint_host"]) in shared else ""

    for m in res["models"]:
        n = m["numbers"]
        rate = f"{100 * m['pass_rate']:.0f} %" if m["pass_rate"] is not None else "—"
        L.append(f"| `{m['model']}`{tag(m)} | {m['endpoint_host']} | {m['passed']} of {m['graded']} | {rate} | {m['failed']} | "
                 f"{m['no_design']} | {m['error']} | {_fmt(m['median']['turns'])} | {_fmt(m['median']['tool_calls'])} | "
                 f"{_fmt(m['median']['total_tokens'])} | {_fmt(m['median']['active_s'], ' s')} | "
                 f"{n['correct']} of {n['stated']} |")
    L.append("")
    for m in res["models"]:
        L.append(f"### `{m['model']}` ({m['endpoint_host']}){tag(m)}\n")
        L.append(f"- Label: `{m['label']}`; temperature {_fmt(m['temperature'])}; caps {json.dumps(m['caps'], sort_keys=True)}")
        L.append(f"- FORGE commit: {', '.join(f'`{c}`' for c in m['forge_commits']) or 'not recorded'}")
        L.append(f"- Run dates (UTC): {', '.join(m['dates']) or '—'}")
        L.append(f"- How runs ended: {', '.join(f'{k} {v}' for k, v in m['stop_reasons'].items())}")
        if m["runs_without_token_counts"]:
            L.append(f"- Runs where the API reported no token counts: {m['runs_without_token_counts']}")
        if m["not_graded"]:
            L.append(f"- Complete but not graded yet: {m['not_graded']}")
        if m["incomplete"]:
            L.append(f"- Not finished (not counted): {', '.join(f'{r['brief_id']} attempt {r['attempt']}' for r in m['incomplete'])}")
        L.append("")
        L.append("| Brief | Attempt | Outcome | Turns | Tool calls | Tokens | Time | Numbers correct | Transcript |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for r in m["runs"]:
            nm = r.get("numbers")
            nc = f"{nm['found_in_tool_results'] + nm['from_brief']} of {nm['stated']}" if nm else "—"
            L.append(f"| {r['brief_id']} | {r['attempt']} | {_outcome_cell(r)} | {r['turns']} | {r['tool_calls']} | "
                     f"{_fmt(r['total_tokens'])} | {_fmt(r['active_s'], ' s')} | {nc} | [json]({r['transcript']}) |")
        L.append("")
        fails = [r for r in m["runs"] if r["outcome"] in ("failed", "error")]
        if fails:
            L.append("Unmet requirements and errors, as FORGE's checker reported them:\n")
            for r in fails:
                why = "; ".join(r["unmet"]) if r["outcome"] == "failed" else r.get("reason", "")
                L.append(f"- {r['brief_id']} (attempt {r['attempt']}): {why}")
            L.append("")
        if m["numbers"]["answers_with_numbers_not_found"]:
            L.append("Numbers in the final answer not found in that run's tool results nor in the brief:\n")
            for a in m["numbers"]["answers_with_numbers_not_found"]:
                for x in a["not_found"]:
                    L.append(f"- {a['brief_id']} (attempt {a['attempt']}): **{x['text']}** in “{x['context']}”")
            L.append("")
    L.append("## Method\n")
    L.append(f"- Graded by: {res['graded_by']}.")
    L.append(f"- Pass rate: {res['pass_rate_is']}.")
    L.append(f"- The prompt every model gets: FORGE's MCP `instructions`, then this fixed paragraph (also in every "
             f"transcript):\n\n  > {res['task_prompt']}\n")
    L.append(f"- Context kept small: {res['context_policy']}")
    L.append(f"- Numbers stated correctly: {res['number_rule']}")
    L.append("")
    return "\n".join(L)


def write_evidence(runs_dir: Path, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    res = collect(Path(runs_dir), out_dir)
    write_atomic(out_dir / "results.json", res)
    readme = render_readme(res)
    tmp = out_dir / ".README.md.tmp"
    tmp.write_text(readme, encoding="utf-8")
    os.replace(tmp, out_dir / "README.md")
    return res
