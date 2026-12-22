"""The agent loop: a model designs a part from a brief with FORGE's MCP tools.

The loop relays tool calls from the model to FORGE and FORGE's results back to the model, until
the model answers in text or a cap is reached. It decides nothing about the design itself.

Transcripts: one JSON file per (model, brief, attempt), written atomically (a temporary file, then
os.replace) after every step, so a crash or a quota stop loses at most the step in flight. A run
resumes by skipping complete transcripts and continuing incomplete ones from their last step.

Context: the model is sent the whole conversation, except that superseded tool results are
shortened as CONTEXT_POLICY says, to keep requests small on free tiers. The transcript keeps every
result in full (`messages`), and each step records which message indices were shortened in the
request it made (`steps[].request.shortened`).

The app's "Design it for me" (forge/design_agent.py) runs this same loop with `path=None`: nothing is
written to disk, and `on_event` gets each step as it happens.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .briefs import Brief
from .mcp_client import MCPClient, MCPUnavailable, to_model_tools
from .model import ModelClient, ModelError, QuotaExhausted
from .prompt import PROMPT_VERSION, TASK_PROMPT, system_prompt

FORMAT = "forge-agent-bench/1"


@dataclass
class Caps:
    max_turns: int = 30          # model requests in one run
    max_tool_calls: int = 40     # tool calls in one run
    max_wall_s: float = 1200.0   # active time in one run (the model's and FORGE's), excluding pauses between resumes
    max_tokens: int = 300_000    # total tokens the model API reported for the run


# ----------------------------------------------------------------------------- context policy
SHORTEN_GROUPS = {"build_part": "design", "fix_warnings": "design", "check_strength": "strength",
                  "check_requirements": "requirements"}
SHORTEN_MIN_CHARS = 400
KEEP_KEYS = ("ok", "error", "reasons", "saved", "checks_summary", "safety_factor", "verdict", "max_deflection_mm",
             "load", "passed", "met", "total", "changed")
KEEP_MEASURED = ("size_mm", "volume_cm3", "mass_g")

CONTEXT_POLICY = (
    "Tool results are grouped: build_part and fix_warnings (results that carry a design), check_strength, and "
    "check_requirements. In each group the latest result and the latest result without isError are sent to the "
    f"model in full. Every earlier result of a group that is longer than {SHORTEN_MIN_CHARS} characters is sent "
    f"shortened: its JSON keeps only the keys {', '.join(KEEP_KEYS)}, and from `measured` only "
    f"{', '.join(KEEP_MEASURED)}, plus a `_shortened` note saying it was superseded and how long the full result "
    "was (a result that is not JSON is cut to its first 200 characters with the same note). Results of other tools, "
    "and every message that is not a tool result, are always sent in full. Tool-call arguments that are not a JSON "
    "object are sent back in the assistant message as {} (the raw text is kept in steps[].response). The transcript "
    "keeps every message in full in `messages`; steps[].request.shortened lists the indices shortened in each request.")


def _shorten(text: str, name: str) -> str:
    note = f"superseded by a later {name} result; shortened by the benchmark harness from {len(text)} characters"
    try:
        d = json.loads(text)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return text[:200] + f" … [{note}]"
    out: dict[str, Any] = {k: d[k] for k in KEEP_KEYS if k in d}
    if isinstance(d.get("measured"), dict):
        out["measured"] = {k: d["measured"][k] for k in KEEP_MEASURED if k in d["measured"]}
    out["_shortened"] = note
    return json.dumps(out, ensure_ascii=False)


def view_messages(messages: list[dict], tool_meta: dict[int, dict]) -> tuple[list[dict], list[int]]:
    """The messages as sent to the model, and the indices that were shortened (CONTEXT_POLICY)."""
    keep: set[int] = set()
    last: dict[str, int] = {}
    last_ok: dict[str, int] = {}
    for i in sorted(tool_meta):
        g = SHORTEN_GROUPS.get(tool_meta[i]["name"])
        if g:
            last[g] = i
            if not tool_meta[i]["is_error"]:
                last_ok[g] = i
    keep.update(last.values())
    keep.update(last_ok.values())
    out, shortened = [], []
    for i, m in enumerate(messages):
        meta = tool_meta.get(i)
        if (meta and SHORTEN_GROUPS.get(meta["name"]) and i not in keep
                and isinstance(m.get("content"), str) and len(m["content"]) > SHORTEN_MIN_CHARS):
            out.append({**m, "content": _shorten(m["content"], meta["name"])})
            shortened.append(i)
        else:
            out.append(m)
    return out, shortened


# ----------------------------------------------------------------------------- transcripts
def transcript_path(runs_dir: Path, label: str, brief_id: str, attempt: int) -> Path:
    return Path(runs_dir) / label / f"{brief_id}__a{attempt}.json"


def write_atomic(path: Path, obj: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def load_transcript(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def is_complete(t: dict | None) -> bool:
    return bool(t) and t.get("format") == FORMAT and t.get("status") == "complete"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ResumeMismatch(RuntimeError):
    """An incomplete transcript was made with a different model, prompt or tool list."""


class SetupError(RuntimeError):
    """Not the model's doing: a wrong key or model name, or a server that is down. Stop the run."""


_TOOL_PARSE_FAIL = ("tool_use_failed", "failed_generation", "Failed to parse tool call", "Failed to call a function",
                    "MALFORMED_FUNCTION_CALL", "parse tool call")


def _text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content)


def _harness_error(message: str) -> str:
    return json.dumps({"ok": False, "error": message, "from": "benchmark harness (FORGE was not called)"},
                      ensure_ascii=False)


# ----------------------------------------------------------------------------- the loop
class Episode:
    """One (model, brief, attempt). `run()` returns the finished transcript; it raises QuotaExhausted
    or SetupError after saving an incomplete one, which a later `run()` continues."""

    def __init__(self, model: ModelClient, mcp: MCPClient, brief: Brief, attempt: int, path: Path | None, *,
                 label: str, set_name: str, caps: Caps | None = None, compact: bool = True,
                 forge_meta: dict | None = None, log: Callable[[str], None] = lambda s: None,
                 clock: Callable[[], float] = time.monotonic, only_tools: list[str] | None = None,
                 on_event: Callable[[dict], None] = lambda e: None):
        self.model, self.mcp, self.brief, self.attempt = model, mcp, brief, attempt
        self.path = Path(path) if path is not None else None
        self.on_event = on_event
        self.transcript: dict = {}
        self.label, self.set_name = label, set_name
        self.caps = caps or Caps()
        self.compact = compact
        self.forge_meta = forge_meta or {}
        self.log, self.clock = log, clock
        self.tools = to_model_tools(mcp.tools)
        if only_tools:  # offer the model a subset of FORGE's tools (recorded in the transcript's `tools`)
            unknown = set(only_tools) - {t["function"]["name"] for t in self.tools}
            if unknown:
                raise ValueError(f"FORGE has no tool(s) {sorted(unknown)}")
            self.tools = [t for t in self.tools if t["function"]["name"] in only_tools]
        self.tool_names = {t["function"]["name"] for t in self.tools}
        self.system = system_prompt(mcp.instructions)

    # -- transcript state
    def _fresh(self) -> dict:
        return {
            "format": FORMAT, "status": "running", "stop_reason": None,
            "set": self.set_name, "label": self.label, "attempt": self.attempt, "brief": self.brief.as_dict(),
            "model": self.model.describe(),
            "forge": {"mcp_url": self.mcp.base_url + "/api/mcp", "server_info": self.mcp.server_info,
                      "protocol": self.mcp.protocol, **self.forge_meta},
            "prompt": {"version": PROMPT_VERSION, "task_prompt": TASK_PROMPT, "instructions": self.mcp.instructions,
                       "system_prompt": self.system},
            "tools": self.tools,
            "caps": asdict(self.caps),
            "context_policy": CONTEXT_POLICY if self.compact else "none: every message is sent in full",
            "sessions": [],
            "messages": [{"role": "system", "content": self.system}, {"role": "user", "content": self.brief.request}],
            "tool_messages": {},   # message index (as a string) → {"name", "is_error", "from"}
            "steps": [],
            "counts": {"turns": 0, "tool_calls": 0, "tool_errors": 0, "harness_corrections": 0},
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls_reported": 0,
                      "calls_unreported": 0},
            "active_s": 0.0,
            "final_answer": None,
            "errors": [],
        }

    def _check_resume(self, t: dict) -> None:
        mine = self.model.describe()
        if t.get("model", {}).get("model") != mine["model"] or t.get("model", {}).get("endpoint_host") != mine["endpoint_host"]:
            raise ResumeMismatch(f"{self.path.name} was made with model {t.get('model', {}).get('model')!r} at "
                                 f"{t.get('model', {}).get('endpoint_host')!r}, not {mine['model']!r} at {mine['endpoint_host']!r}")
        if t.get("prompt", {}).get("system_prompt") != self.system:
            raise ResumeMismatch(f"{self.path.name}: the system prompt changed since it was started (FORGE's MCP "
                                 "instructions or the harness prompt differ)")
        if [x["function"]["name"] for x in t.get("tools", [])] != [x["function"]["name"] for x in self.tools]:
            raise ResumeMismatch(f"{self.path.name}: FORGE's tool list changed since it was started")

    def _save(self, t: dict) -> None:
        if self.path is not None:
            write_atomic(self.path, t)

    # -- running
    def run(self) -> dict:
        t = load_transcript(self.path) if self.path is not None else None
        if is_complete(t):
            return t
        if t is None or t.get("format") != FORMAT:
            t = self._fresh()
        else:
            self._check_resume(t)
            self.log(f"  resuming {self.path.name} after {t['counts']['turns']} turns")
        self.transcript = t
        session = {"started_at": _now(), "ended_at": None, "active_s": 0.0, "ended_by": None}
        t["sessions"].append(session)
        t["status"] = "running"
        start = self.clock()
        base_active = float(t["active_s"])

        def active() -> float:
            return base_active + (self.clock() - start)

        def close(status: str, ended_by: str, stop_reason: str | None = None) -> None:
            session["active_s"] = round(self.clock() - start, 3)
            session["ended_at"], session["ended_by"] = _now(), ended_by
            t["active_s"] = round(active(), 3)
            t["status"] = status
            if stop_reason:
                t["stop_reason"] = stop_reason
            self._save(t)

        self._save(t)
        meta = {int(k): v for k, v in t["tool_messages"].items()}
        parse_failures = 0
        try:
            while True:
                c, u = t["counts"], t["usage"]
                if c["turns"] >= self.caps.max_turns:
                    close("complete", "cap", "max_turns")
                    return t
                if u["total_tokens"] >= self.caps.max_tokens:
                    close("complete", "cap", "max_tokens")
                    return t
                if active() >= self.caps.max_wall_s:
                    close("complete", "cap", "max_wall_s")
                    return t

                if self.compact:
                    view, shortened = view_messages(t["messages"], meta)
                else:
                    view, shortened = t["messages"], []
                step: dict[str, Any] = {"turn": c["turns"] + 1, "started_at": _now(),
                                        "request": {"messages": len(view), "chars": len(json.dumps(view, ensure_ascii=False)),
                                                    "shortened": shortened}}
                self.on_event({"type": "model", "turn": step["turn"]})
                try:
                    msg, info = self.model.chat(view, self.tools)
                except ModelError as e:
                    body = e.body or ""
                    t["errors"].append({"turn": step["turn"], "kind": "model_error", "status": e.status,
                                        "message": str(e), "body": body[:2000]})
                    if e.status in (401, 403, 404) or e.status is None or (e.status and e.status >= 500):
                        close("interrupted", "setup_error")
                        raise SetupError(f"{e} — {body[:300]}") from None
                    if any(s in body for s in _TOOL_PARSE_FAIL) and parse_failures < 3:
                        parse_failures += 1
                        c["turns"] += 1
                        c["harness_corrections"] += 1
                        note = ("[benchmark harness] The model API could not read your last reply as a tool call "
                                f"(it said: {body[:300]}). Call one tool with a JSON object of arguments, or give "
                                "your final answer as text.")
                        t["messages"].append({"role": "user", "content": note})
                        step.update({"model_error": {"status": e.status, "body": body[:2000]},
                                     "harness_message_index": len(t["messages"]) - 1})
                        t["steps"].append(step)
                        self._save(t)
                        continue
                    c["turns"] += 1
                    t["steps"].append({**step, "model_error": {"status": e.status, "body": body[:2000]}})
                    close("complete", "stop", "model_error")
                    return t
                except QuotaExhausted as e:
                    t["errors"].append({"turn": step["turn"], "kind": "quota", "message": str(e)})
                    close("interrupted", "quota")
                    raise
                parse_failures = 0
                c["turns"] += 1
                usage = info.get("usage") or None
                if usage:
                    pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
                    u["prompt_tokens"] += pt
                    u["completion_tokens"] += ct
                    u["total_tokens"] += int(usage.get("total_tokens") or (pt + ct))
                    u["calls_reported"] += 1
                else:
                    u["calls_unreported"] += 1
                step.update({"elapsed_s": info["elapsed_s"], "retries": info["retries"], "usage": usage,
                             "finish_reason": info.get("finish_reason"), "response_id": info.get("response_id"),
                             "response_model": info.get("response_model"), "response": msg, "tool_calls": []})
                content = _text(msg.get("content"))
                calls = msg.get("tool_calls") or []
                if not calls:
                    t["messages"].append({"role": "assistant", "content": content})
                    t["final_answer"] = content
                    t["steps"].append(step)
                    close("complete", "answer", "answered" if content.strip() else "empty_answer")
                    return t

                # The assistant message as it goes back into the conversation.
                n_before = len(t["messages"])
                counts_before = {**c, "turns": c["turns"] - 1}
                prepared = []
                for k, call in enumerate(calls):
                    fn = (call or {}).get("function") or {}
                    name = fn.get("name") if isinstance(fn.get("name"), str) else ""
                    raw = fn.get("arguments")
                    cid = (call or {}).get("id") or f"call_{step['turn']}_{k}"
                    args, problem = None, None
                    if isinstance(raw, dict):
                        args = raw
                    elif raw is None or (isinstance(raw, str) and not raw.strip()):
                        args = {}
                    elif isinstance(raw, str):
                        try:
                            args = json.loads(raw)
                        except ValueError as e:
                            problem = (f"The arguments for {name or 'this tool call'} were not valid JSON ({e}). "
                                       "Send the arguments as one JSON object.")
                    else:
                        problem = "The arguments must be one JSON object."
                    if problem is None and not isinstance(args, dict):
                        problem = f"The arguments for {name} must be a JSON object, not {type(args).__name__}."
                        args = None
                    if problem is None and name not in self.tool_names:
                        problem = (f"FORGE has no tool named {name!r}. Its tools are: "
                                   f"{', '.join(sorted(self.tool_names))}.")
                    prepared.append((cid, name, raw, args, problem))
                # Fields a provider adds to a tool call beside id / type / function go back to it
                # unchanged: Gemini's thinking models refuse the next request (HTTP 400) unless each
                # call returns its `extra_content` (the thought signature).
                extras = [{k: v for k, v in (call or {}).items() if k not in ("id", "type", "function")}
                          if isinstance(call, dict) else {} for call in calls]
                t["messages"].append({"role": "assistant", "content": content or None, "tool_calls": [
                    {**extra, "id": cid, "type": "function",
                     "function": {"name": name, "arguments": json.dumps(args if isinstance(args, dict) else {}, ensure_ascii=False)}}
                    for (cid, name, raw, args, problem), extra in zip(prepared, extras)]})
                for cid, name, raw, args, problem in prepared:
                    if c["tool_calls"] >= self.caps.max_tool_calls:
                        t["steps"].append(step)
                        close("complete", "cap", "max_tool_calls")
                        return t
                    if active() >= self.caps.max_wall_s:
                        t["steps"].append(step)
                        close("complete", "cap", "max_wall_s")
                        return t
                    c["tool_calls"] += 1
                    rec: dict[str, Any] = {"id": cid, "name": name, "arguments_raw": raw}
                    self.on_event({"type": "call", "name": name, "args": args or {}})
                    if problem:
                        text, is_error, source, elapsed = _harness_error(problem), True, "harness", 0.0
                        c["harness_corrections"] += 1
                    else:
                        try:
                            res = self.mcp.call_tool(name, args)
                        except MCPUnavailable as e:
                            # Undo this step (its tokens stay counted: they were spent) so a resume redoes it.
                            t["errors"].append({"turn": step["turn"], "kind": "forge_unavailable", "message": str(e)[:500],
                                                "discarded_step": step})
                            for i in range(n_before, len(t["messages"])):
                                meta.pop(i, None)
                                t["tool_messages"].pop(str(i), None)
                            del t["messages"][n_before:]
                            t["counts"] = counts_before
                            close("interrupted", "forge_unavailable")
                            raise SetupError(str(e)) from None
                        text, is_error, source, elapsed = res["text"], res["is_error"], "forge", res["elapsed_s"]
                    if is_error:
                        c["tool_errors"] += 1
                    t["messages"].append({"role": "tool", "tool_call_id": cid, "content": text})
                    idx = len(t["messages"]) - 1
                    meta[idx] = {"name": name, "is_error": is_error, "from": source}
                    t["tool_messages"][str(idx)] = meta[idx]
                    rec.update({"from": source, "is_error": is_error, "elapsed_s": elapsed, "message_index": idx})
                    if problem:
                        rec["problem"] = problem
                    step["tool_calls"].append(rec)
                    self.on_event({"type": "tool", "name": name, "args": args or {}, "text": text, "is_error": is_error})
                    self.log(f"    {self.brief.id} turn {step['turn']}: {name or '?'} "
                             f"{'error' if is_error else 'ok'} ({elapsed:.1f} s)")
                t["steps"].append(step)
                t["active_s"] = round(active(), 3)
                self._save(t)
        except (QuotaExhausted, SetupError):
            raise
        except BaseException as e:  # KeyboardInterrupt, an MCP failure: keep what is done, resumable
            t["errors"].append({"kind": "interrupted", "message": f"{type(e).__name__}: {e}"[:500]})
            close("interrupted", "exception")
            raise
