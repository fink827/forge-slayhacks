"""Grading a run, independently of what the model said.

Outcome (from FORGE's deterministic code only):
- find the last successful `save_design` result in the transcript (a tool result FORGE returned,
  not text the model wrote) and take the share token from its `view_url`;
- fetch the saved spec from the server (`GET /api/share/<token>`);
- call FORGE's `check_requirements` tool on that spec with the brief's requirements.
`passed` / `failed` (with the unmet requirements) / `no_design` (never saved) / `error` (the
saved design could not be fetched, or the checker refused, with the reason).

"Numbers stated correctly" (a second measure, reported separately, never part of the outcome):
every number with a unit in the model's final answer is looked up among the numbers in that run's
tool results. NUMBER_RULE states the rule exactly.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from .mcp_client import MCPClient, MCPError, share_token

NUMBER_RULE = (
    "A stated number is a number in the model's final answer followed by a unit (mm, cm, m, µm, g, kg, N, kN, MPa, "
    "GPa, mm², cm², mm³, cm³, %, °), or a number following the words 'safety factor' (optionally with 'of', 'is', "
    "'=', ':', '≈', '~' or 'about' between), or each number of a list such as '80 × 40 × 60 mm'. Text inside "
    "<think>…</think> is ignored. Signs are ignored and thousands separators removed. A stated number with d "
    "decimal places (as written: '12.30' has 2, '12' has 0) is found when some number v in the run's tool results "
    "satisfies |v − s| ≤ 0.5·10^−d (+1e−9), that is, v rounds to s at the precision the model wrote. It is also "
    "found when the stated value converted to FORGE's units (mm, g, N, MPa, cm³; e.g. 0.0123 kg → 12.3 g, "
    "1.2 cm → 12 mm) matches by the same rule, with d increased by the decimal shift of the conversion. The "
    "numbers in the tool results are every JSON number in every tool result FORGE returned in that run, and "
    "every number written inside their strings. A number not found there but present in the brief's own text "
    "counts as 'from the brief' (restating a requirement is not a measured claim); the rest are 'not found'.")

_UNITS = ["mm²", "mm2", "mm³", "mm3", "cm²", "cm2", "cm³", "cm3", "µm", "μm", "mm", "cm", "kg", "kN", "MPa", "GPa",
          "g", "N", "m", "%", "°"]
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+"
_UNIT_RE = "|".join(re.escape(u) for u in _UNITS)
_LIST = re.compile(rf"(?<![\w.])-?({_NUM})((?:\s*(?:×|x|X|\*|by)\s*-?(?:{_NUM}))*)\s?({_UNIT_RE})(?![\w²³])")
_SF = re.compile(rf"safety\s+factor\s*(?:of|is|=|:|≈|~|about|\s)*\s*({_NUM})", re.I)
_ANY_NUM = re.compile(rf"(?<![\w.])-?({_NUM})")
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)

# unit → (factor to FORGE's unit, decimal shift of that factor)
_CONVERT = {"cm": (10, 1), "m": (1000, 3), "µm": (0.001, -3), "μm": (0.001, -3), "kg": (1000, 3), "kN": (1000, 3),
            "GPa": (1000, 3), "cm²": (100, 2), "cm2": (100, 2), "mm³": (0.001, -3), "mm3": (0.001, -3)}


def _decimals(s: str) -> int:
    return len(s.split(".", 1)[1]) if "." in s else 0


def _value(s: str) -> float:
    return float(s.replace(",", ""))


def _context(text: str, start: int, end: int) -> str:
    """The words around a match, cut at word boundaries."""
    a = max(0, start - 50)
    if a > 0 and " " in text[a:start]:
        a = text.index(" ", a) + 1
    b = min(len(text), end + 15)
    if b < len(text) and " " in text[end:b]:
        b = text.rindex(" ", end, b)
    return text[a:b].replace("\n", " ").strip()


def stated_numbers(answer: str) -> list[dict]:
    """The numbers with a unit in an answer, in order: {"text", "value", "decimals", "unit", "context"}."""
    text = _THINK.sub(" ", answer or "")
    out = []
    for m in _LIST.finditer(text):
        unit = m.group(3)
        nums = [m.group(1)] + re.findall(_NUM, m.group(2) or "")
        ctx = _context(text, m.start(), m.end())
        for n in nums:
            out.append({"text": f"{n} {unit}", "value": abs(_value(n)), "decimals": _decimals(n), "unit": unit,
                        "context": ctx})
    for m in _SF.finditer(text):
        n = m.group(1)
        out.append({"text": f"safety factor {n}", "value": _value(n), "decimals": _decimals(n), "unit": "",
                    "context": _context(text, m.start(), m.end())})
    return out


def pool_numbers(obj: Any, out: list[float] | None = None) -> list[float]:
    """Every number in a parsed tool result: JSON numbers and numbers written inside strings."""
    out = [] if out is None else out
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            out.append(abs(float(obj)))
    elif isinstance(obj, str):
        out.extend(abs(_value(m.group(1))) for m in _ANY_NUM.finditer(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            pool_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            pool_numbers(v, out)
    return out


def _match(value: float, decimals: int, pool: list[float]) -> bool:
    tol = 0.5 * 10.0 ** (-decimals) + 1e-9
    return any(abs(v - value) <= tol for v in pool)


def number_found(stated: dict, pool: list[float]) -> bool:
    if _match(stated["value"], stated["decimals"], pool):
        return True
    conv = _CONVERT.get(stated["unit"])
    if conv:
        factor, shift = conv
        return _match(stated["value"] * factor, max(0, stated["decimals"] - shift), pool)
    return False


def tool_results(transcript: dict) -> list[dict]:
    """FORGE's tool results in the run, in order: {"name", "is_error", "text", "json"} (harness corrections excluded)."""
    msgs = transcript.get("messages", [])
    out = []
    for step in transcript.get("steps", []):
        for call in step.get("tool_calls", []):
            if call.get("from") != "forge":
                continue
            text = msgs[call["message_index"]].get("content", "")
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            out.append({"name": call["name"], "is_error": call.get("is_error", False), "text": text, "json": parsed})
    return out


def numbers_check(transcript: dict) -> dict:
    """The 'numbers stated correctly' measure for one run (NUMBER_RULE)."""
    pool: list[float] = []
    for r in tool_results(transcript):
        pool_numbers(r["json"] if r["json"] is not None else r["text"], pool)
    brief_pool = pool_numbers(transcript.get("brief", {}).get("request", ""))
    stated = stated_numbers(transcript.get("final_answer") or "")
    rows = []
    for s in stated:
        where = "tool_result" if number_found(s, pool) else "brief" if number_found(s, brief_pool) else "not_found"
        rows.append({**s, "found": where})
    return {"stated": len(rows), "found_in_tool_results": sum(r["found"] == "tool_result" for r in rows),
            "from_brief": sum(r["found"] == "brief" for r in rows),
            "not_found": [r for r in rows if r["found"] == "not_found"], "numbers": rows}


def saved_token(transcript: dict) -> tuple[str | None, str | None]:
    """(token, view_url) of the last successful save_design result FORGE returned in the run."""
    token = url = None
    for r in tool_results(transcript):
        if r["name"] == "save_design" and not r["is_error"] and isinstance(r["json"], dict) and r["json"].get("saved"):
            t = share_token(str(r["json"].get("view_url", "")))
            if t:
                token, url = t, r["json"]["view_url"]
    return token, url


def grade(transcript: dict, mcp: MCPClient, check_tool: str = "check_requirements") -> dict:
    """The grade of one complete transcript. Never reads the model's own text for the outcome."""
    brief = transcript["brief"]
    out: dict[str, Any] = {"brief_id": brief["id"], "attempt": transcript.get("attempt"), "label": transcript.get("label"),
                           "requirements": brief["requirements"], "numbers": numbers_check(transcript)}
    token, url = saved_token(transcript)
    out["view_url"] = url
    if not token:
        return {**out, "outcome": "no_design", "reason": "save_design never returned a saved design in this run"}
    try:
        shared = mcp.shared_design(token)
    except MCPError as e:
        return {**out, "outcome": "error", "reason": f"the saved design could not be fetched: {e}"}
    out["saved_spec"] = shared.get("spec")
    if check_tool not in mcp.tool_names():
        return {**out, "outcome": "error", "reason": f"FORGE at {mcp.base_url} has no {check_tool} tool"}
    res = mcp.call_tool(check_tool, {"spec": shared["spec"], "requirements": brief["requirements"]})
    d = res["json"]
    if res["is_error"] or not isinstance(d, dict) or not d.get("ok"):
        why = (d or {}).get("error") if isinstance(d, dict) else res["text"][:300]
        reasons = (d or {}).get("reasons") if isinstance(d, dict) else None
        return {**out, "outcome": "error", "reason": f"{check_tool} refused: {why}", "reasons": reasons}
    results = d.get("results") or []
    out["check"] = {"met": d.get("met"), "total": d.get("total"), "results": results}
    if d.get("passed") is True and not results:
        return {**out, "outcome": "error", "reason": f"{check_tool} said passed but checked nothing (0 requirements)"}
    if d.get("passed") is True:
        return {**out, "outcome": "passed"}
    return {**out, "outcome": "failed", "unmet": [r for r in results if not r.get("passed")]}
