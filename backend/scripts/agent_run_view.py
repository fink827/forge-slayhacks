#!/usr/bin/env python3
"""One benchmark run as a page a person can read: the brief, every tool call the model made
with the key numbers of FORGE's answer, the model's final answer, and FORGE's grade of the
saved design.

    python scripts/agent_run_view.py <transcript.json> [-o out.html]

Nothing is added to the run: every line is copied or shortened from the transcript and its
`.grade.json` (written by `agent_bench.py grade`). Shortened text ends in "…"; a tool result is
shown by a fixed list of its fields (below), and the transcript has the whole of it. The page
loads nothing from the network, so it can be opened from disk and photographed.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forge.bench.lines import ANSWER_MAX, _num, _short, call_args, result_line  # noqa: E402


def steps(messages: list[dict]) -> list[dict]:
    by_id, rows, last = {}, [], None
    for m in messages:
        if m.get("role") == "tool":
            by_id[m.get("tool_call_id")] = m.get("content")
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            raw = by_id.get(tc.get("id"))
            try:
                res = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                res = raw
            kind, text = result_line(res)
            rows.append({"tool": fn.get("name", "?"), "args": call_args(args if isinstance(args, dict) else {}, last),
                         "kind": kind, "text": text})
            if isinstance(res, dict) and isinstance(res.get("spec"), dict):
                last = res["spec"].get("params") or last
    return rows


CSS = """
*{box-sizing:border-box}html,body{margin:0;background:#161513;color:#dedad4;
font:14px/1.5 "Libre Franklin",ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1360px;margin:0 auto;padding:28px 36px 36px}
.tag{display:inline-block;font-size:12px;color:#f5a077;border:1px solid rgba(240,105,45,.4);border-radius:5px;padding:1px 8px}
h1{font-size:22px;font-weight:600;color:#f6f4f0;margin:10px 0 4px;letter-spacing:-.01em}
.sub{color:#979389;font-size:13px}
.cols{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:28px;margin-top:20px}
h2{font-size:12px;font-weight:600;color:#aca8a0;text-transform:uppercase;letter-spacing:.06em;margin:0 0 8px}
.brief{background:#1c1b19;border:1px solid rgba(255,255,255,.07);border-radius:8px;padding:12px 14px;font-size:16px;color:#f6f4f0}
ol{list-style:none;margin:18px 0 0;padding:0}
li{display:grid;grid-template-columns:26px 168px minmax(0,1fr);gap:0 10px;padding:8px 0;border-top:1px solid rgba(255,255,255,.06)}
.n{color:#8e8a83;font:12px/22px ui-monospace,SFMono-Regular,Menlo,monospace}
.tool{font:13px/22px ui-monospace,SFMono-Regular,Menlo,monospace;color:#f5a077}
.args{color:#aca8a0;font-size:13px;overflow-wrap:anywhere}
.res{grid-column:3;font-size:13.5px;color:#edeae5}
.res.bad{color:#f0a39a}.res i{font-style:normal;color:#8e8a83}
.card{background:#1c1b19;border:1px solid rgba(255,255,255,.07);border-radius:8px;padding:14px 16px;margin-bottom:16px}
.verdict{font-size:20px;font-weight:600;margin:0 0 10px}.pass{color:#6ee7a8}.fail{color:#f0a39a}
table{border-collapse:collapse;width:100%;font-size:13px}
td{padding:6px 0;border-top:1px solid rgba(255,255,255,.06);vertical-align:top}
td.k{color:#aca8a0;padding-right:10px}td.m{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;color:#f6f4f0;white-space:nowrap;text-align:right}
.how{color:#8e8a83;font-size:12px}
.answer{white-space:pre-wrap;font-size:13px;color:#c8c4bd}
.foot{margin-top:18px;color:#8e8a83;font-size:12px}
code{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:#aca8a0}
"""


def page(t: dict, grade: dict | None, source: str) -> str:
    e = html.escape
    rows = steps(t.get("messages") or [])
    model, counts, usage = t.get("model") or {}, t.get("counts") or {}, t.get("usage") or {}
    day = ((t.get("sessions") or [{}])[0].get("started_at") or "")[:10]
    where = model.get("endpoint_host", "")
    li = "".join(
        f'<li><span class="n">{i}</span><span class="tool">{e(r["tool"])}</span><span class="args">{e(r["args"])}</span>'
        f'<span class="res {"bad" if r["kind"] == "bad" else ""}"><i>FORGE → </i>{e(r["text"])}</span></li>'
        for i, r in enumerate(rows, 1))
    if grade and grade.get("check"):
        c = grade["check"]
        ok = grade.get("outcome") == "passed"
        trs = "".join(
            f'<tr><td class="k">{e(str(r.get("wanted", "")))}<div class="how">{e(_short(str(r.get("how", "")), 120))}</div></td>'
            f'<td class="m">{e(str(r.get("measured", "")))} {"✓" if r.get("passed") else "✗"}</td></tr>'
            for r in c.get("results") or [])
        graded = (f'<div class="card"><h2>FORGE\'s grade of the saved design</h2>'
                  f'<p class="verdict {"pass" if ok else "fail"}">{"Passed" if ok else "Not passed"}: {c.get("met")} of {c.get("total")} requirements</p>'
                  f'<table>{trs}</table><p class="how" style="margin:10px 0 0">Graded by deterministic code from the brief\'s '
                  f'requirements, on the design the model saved; nothing the model wrote is used.</p></div>')
    elif grade:
        graded = (f'<div class="card"><h2>FORGE\'s grade</h2><p class="verdict fail">Not passed: {e(str(grade.get("outcome", "")).replace("_", " "))}</p>'
                  f'<p class="how" style="margin:0">{e(str(grade.get("reason", "")))}</p></div>')
    else:
        graded = '<div class="card"><h2>FORGE\'s grade</h2><p class="how">This run has not been graded.</p></div>'
    answer = t.get("final_answer") or ""
    facts = (f'{counts.get("turns", "?")} turns · {counts.get("tool_calls", "?")} tool calls '
             f'({counts.get("tool_errors", 0)} refused) · {usage.get("total_tokens", 0):,} tokens · temperature {_num(model.get("temperature", "?"))}')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e((t.get("brief") or {}).get("id", "run"))} · FORGE benchmark run</title>
<style>{CSS}</style></head><body><div class="wrap">
<span class="tag">Recorded run · {e(day)} · unedited transcript</span>
<h1>An AI model designs a part with FORGE's tools</h1>
<div class="sub">{e(model.get("model", ""))} ({e(where)}) · brief <code>{e((t.get("brief") or {}).get("id", ""))}</code>, attempt {t.get("attempt", 1)} · {e(facts)}</div>
<div class="cols"><div>
<h2>The brief the model was given</h2><div class="brief">{e((t.get("brief") or {}).get("request", ""))}</div>
<ol>{li}</ol></div>
<div>{graded}
<div class="card"><h2>The model's final answer{" (start)" if len(" ".join(answer.split())) > ANSWER_MAX else ""}</h2><div class="answer">{e((answer if len(answer) <= ANSWER_MAX else answer[:ANSWER_MAX].rstrip() + "…") if answer else "None. The run ended without one (" + str(t.get("stop_reason", "")).replace("_", " ") + ").")}</div></div>
</div></div>
<p class="foot">The model is the only AI here: the CAD kernel, the measurements, the finite-element analysis and the grader are engineering code.
Each tool result is shown by its key numbers; the whole of it is in <code>{e(source)}</code>.</p>
</div></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("transcript")
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)
    with open(a.transcript, encoding="utf-8") as f:
        t = json.load(f)
    gpath = a.transcript[:-5] + ".grade.json"
    grade = None
    if os.path.exists(gpath):
        with open(gpath, encoding="utf-8") as f:
            grade = json.load(f)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    source = os.path.relpath(os.path.abspath(a.transcript), root)
    out = a.out or a.transcript[:-5] + ".html"
    with open(out, "w", encoding="utf-8") as f:
        f.write(page(t, grade, source))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
