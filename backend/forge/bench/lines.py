"""One readable line per tool call and per tool result, copied or shortened from what was sent.
Used by scripts/agent_run_view.py and by the app's "Design it for me" steps."""
from __future__ import annotations

import json

ARG_MAX = 150          # characters of a tool call's arguments shown
ANSWER_MAX = 340       # characters of the final answer shown


def _num(x) -> str:
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def _short(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _spec_note(spec: dict, last: dict | None) -> str:
    """How a `spec` argument is shown: by what differs from the last design a tool returned."""
    params = spec.get("params") or {}
    if last is None:
        return "‹a design›"
    diff = [f"{k} {_num(v)}" for k, v in sorted(params.items()) if k in last and last[k] != v]
    return "‹the design›" if not diff else "‹the design, with " + ", ".join(diff) + "›"


def call_args(args: dict, last: dict | None) -> str:
    parts = []
    for k, v in args.items():
        if k in ("spec", "spec_a", "spec_b") and isinstance(v, dict):
            parts.append(_spec_note(v, last))
        elif k == "params" and isinstance(v, dict):
            parts.append(", ".join(f"{p} {_num(x)}" for p, x in v.items()))
        elif isinstance(v, (dict, list)):
            parts.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
        else:
            parts.append(f"{k}: {_num(v)}")
    return _short(" · ".join(parts), ARG_MAX) if parts else "(no arguments)"


def result_line(res) -> tuple[str, str]:
    """(kind, text) for one tool result; kind is 'ok', 'bad' or 'plain'."""
    if not isinstance(res, dict):
        return "plain", _short(str(res), 160)
    if res.get("ok") is False or ("error" in res and not res.get("ok", False)):
        why = "; ".join(str(r) for r in res.get("reasons") or [])
        return "bad", _short("Refused: " + str(res.get("error", "")) + (" " + why if why else ""), 220)
    out = []
    if "part_types" in res:
        out.append(f"{len(res['part_types'])} part types, {len(res.get('materials') or [])} materials")
    if "parameters" in res:
        out.append(f"{res.get('name', '')}: {len(res['parameters'])} parameters with their limits")
    ch = res.get("changed")
    if isinstance(ch, dict) and "from" in ch:
        out.append(f"{ch.get('label', ch.get('param'))} {_num(ch['from'])} → {_num(ch['to'])} {ch.get('unit', '')}".strip())
        if isinstance(res.get("after"), dict) and "safety_factor" in res["after"]:
            a = res["after"]
            out.append(f"safety factor {_num(a['safety_factor'])} on the {a.get('mesh', '')} mesh".replace("  ", " "))
        if "fea_runs" in res:
            out.append(f"{res['fea_runs']} FEA runs")
    if "safety_factor" in res:
        out.append(f"safety factor {_num(res['safety_factor'])}" + (f" ({res['verdict']})" if res.get("verdict") else ""))
        if res.get("max_deflection_mm") is not None:
            out.append(f"deflection {_num(res['max_deflection_mm'])} mm")
    if "met" in res and "total" in res:
        out.append(f"meets {res['met']} of {res['total']} requirements it asked about")
    m = res.get("measured")
    if isinstance(m, dict) and "mass_g" in m and "safety_factor" not in res and "changed" not in res:
        size = " × ".join(_num(x) for x in m.get("size_mm") or [])
        out.append(f"{_num(m['mass_g'])} g" + (f", {size} mm" if size else ""))
    if res.get("checks_summary") and not res.get("saved"):
        out.append(f"checks: {res['checks_summary']}")
    if res.get("saved") and res.get("view_url"):
        out.append("saved as a link with a 3D view and STEP/STL downloads")
    if not out:
        out.append(_short(json.dumps(res, ensure_ascii=False), 160))
    return "ok", " · ".join(out)
