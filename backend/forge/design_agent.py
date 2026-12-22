"""“Design it for me”: a language model designs a part for a project's requirements with FORGE's tools.

The model is the visitor's, through their own key. Everything else is FORGE's: the tools are the MCP
tools, called in this process, and the loop is the benchmark's (forge/bench/agent.py), so
docs/evidence/agent/ measures the code that runs here.

The key lives in one ModelClient for one run. It goes into the Authorization header of requests to
the provider's fixed address (forge/llm_compat.py) and nowhere else: the run writes no file, the
tools get a request without headers, and provider errors reach the visitor as FORGE's own sentences.

Claude keys are not offered here yet: Anthropic's API needs an adapter of its own for this loop."""
from __future__ import annotations

import asyncio
import copy
import json
import os
import threading
import time
from typing import Any, AsyncIterator, Callable

from starlette.requests import Request

from . import llm_compat, req_text
from .bench.agent import Caps, Episode, SetupError
from .bench.briefs import Brief
from .bench.grade import numbers_check
from .bench.lines import call_args, result_line
from .bench.mcp_client import MCPClient, MCPError
from .bench.model import ModelClient, QuotaExhausted
from .engine import DesignError

# Lower than the benchmark's 30 / 40 / 300,000 / 1200 s; its median run took 7 turns and 55,000 tokens.
CAPS = Caps(max_turns=int(os.environ.get("FORGE_DESIGN_TURNS", "20")), max_tool_calls=int(os.environ.get("FORGE_DESIGN_CALLS", "25")),
            max_tokens=int(os.environ.get("FORGE_DESIGN_TOKENS", "150000")), max_wall_s=float(os.environ.get("FORGE_DESIGN_SECONDS", "900")))
# Generative design runs for many minutes and its result is a mesh, not a version of the project.
LEFT_OUT = {"start_generative", "generative_status"}
STOPPED = {"max_turns": "its limit of model replies", "max_tool_calls": "its limit of tool calls",
           "max_tokens": "its token limit", "max_wall_s": "its time limit"}


class Stopped(BaseException):
    """The visitor stopped the run or left."""


class OutOfTime(Exception):
    """The time limit passed while waiting for the provider's rate limit."""


class LocalTools(MCPClient):
    """FORGE's MCP tools called in this process, from the loop's thread. `save_design` keeps the design
    for the project instead of publishing a link to it."""

    def __init__(self, loop: asyncio.AbstractEventLoop, stop: threading.Event):
        super().__init__("", http=_NoHttp())
        self._loop, self._stop = loop, stop
        self.saved: dict | None = None

    def _await(self, coro: Any) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        while True:
            if self._stop.is_set():
                fut.cancel()
                raise Stopped()
            try:
                return fut.result(timeout=0.25)
            except TimeoutError:
                if fut.done():
                    raise

    def rpc(self, method: str, params: dict | None = None) -> dict:
        from .routes import mcp

        self._id += 1
        blank = Request({"type": "http", "method": "POST", "path": "/api/mcp", "headers": [], "query_string": b""})
        if method == "tools/call" and (params or {}).get("name") == "save_design":
            return self._await(self._save((params or {}).get("arguments") or {}))
        r = self._await(mcp.handle({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}}, blank))
        if "error" in r:
            raise MCPError(r["error"]["message"])
        if method == "initialize":  # this model designs one part: it is not told about, or offered, the systems tools
            return {**r["result"], "instructions": mcp.PART_INSTRUCTIONS}
        if method == "tools/list":  # the project already has its requirements, and FORGE checks them itself
            r = copy.deepcopy(r)
            r["result"]["tools"] = [t for t in r["result"]["tools"] if t["name"] not in mcp.systems.FUNCS]
            for t in r["result"]["tools"]:
                if t["name"] == "save_design":
                    t["description"] = t["description"].split(" With `requirements`")[0]
                    t["inputSchema"]["properties"].pop("requirements")
        return r["result"]

    async def _save(self, args: dict) -> dict:
        from .routes import mcp

        try:
            spec = mcp._need_spec(args)
            if args.get("name"):
                spec = mcp._spec_from({"spec": spec, "name": args["name"]})
            b = await mcp._build(spec)
        except DesignError as e:
            return mcp._result({"ok": False, "error": str(e), "reasons": e.errors}, True)
        self.saved = b
        m = mcp._measured(b)
        return mcp._result({"ok": True, "saved": True, "name": b["spec"]["name"],
                            "measured": {k: m[k] for k in ("size_mm", "volume_cm3", "mass_g", "material")},
                            "checks_summary": mcp._checks(b)[1],
                            "note": "Saved in the user's project as a new version. There is no link to give."})


class _NoHttp:
    """Nothing in LocalTools goes over HTTP."""

    def post(self, *a: Any, **k: Any) -> None:
        return None

    def close(self) -> None:
        return None


def brief_text(request: str, requirements: dict, spec: dict | None) -> str:
    """The model's user message."""
    out = [request.strip() or "Design a part that meets these requirements.",
           "The part must " + "; ".join(req_text.describe(requirements)) + ".",
           "The same requirements as check_requirements takes them: " + json.dumps(requirements)]
    if spec:
        out.append("The project's current design, to change or replace: " + json.dumps(spec))
    return "\n\n".join(out)


def provider_error(p: llm_compat.Provider, status: int | None, body: str) -> str:
    """What went wrong at the provider, in FORGE's words (never the provider's text)."""
    low = (body or "").lower()
    kind = llm_compat._key_kind_refused(p, low)
    if kind:
        return kind
    if status is None:
        return f"Could not reach {p.label} from the FORGE server."
    if llm_compat._key_rejected(status, low):
        return f"{p.label} rejected this key."
    return str(llm_compat.CompatInterpreter(p)._status_error(status))


def _run(p: llm_compat.Provider, key: str, text: str, requirements: dict, tools: LocalTools, stop: threading.Event,
         emit: Callable[[dict], None]) -> dict:
    """The whole run, in a thread: {saved, answer, unknown_numbers, stopped_by, error, counts, tokens}."""
    deadline = time.monotonic() + CAPS.max_wall_s
    last: dict = {"params": None}

    def sleep(s: float) -> None:
        emit({"type": "working", "text": f"Waiting {s:.0f} s for {p.label}'s rate limit"})
        if stop.wait(min(s, max(0.0, deadline - time.monotonic()))):
            raise Stopped()
        if time.monotonic() >= deadline:
            raise OutOfTime()

    def on_event(e: dict) -> None:
        if stop.is_set():
            raise Stopped()
        if e["type"] == "model":
            emit({"type": "working", "text": f"Waiting for {p.model}"})
        elif e["type"] == "call":
            emit({"type": "working", "text": f"FORGE is running {e['name'] or 'a tool'}"})
        else:
            try:
                res = json.loads(e["text"])
            except ValueError:
                res = e["text"]
            kind, line = result_line(res)
            if e["name"] == "save_design" and not e["is_error"]:
                line = "saved in this project"
            emit({"type": "step", "tool": e["name"] or "?", "args": call_args(e["args"], last["params"]), "kind": kind, "text": line})
            if isinstance(res, dict) and isinstance(res.get("spec"), dict):
                last["params"] = res["spec"].get("params") or last["params"]

    model = ModelClient(p.base_url, p.model, key, timeout_s=90.0, max_retries=4, max_wait_s=65.0, sleep=sleep)
    error, ep = None, None
    try:
        tools.initialize()
        names = [n for n in tools.tool_names() if n not in LEFT_OUT]
        ep = Episode(model, tools, Brief("app", text, requirements), 1, None, label="app", set_name="app", caps=CAPS,
                     only_tools=names, on_event=on_event)
        ep.run()
    except QuotaExhausted:
        error = f"{p.label}'s quota for this key is used up for now. Try again later, or use Meet the requirements, which needs no key."
    except OutOfTime:
        error = f"The time limit passed while waiting for {p.label}'s rate limit."
    except SetupError:
        pass  # said below, from the recorded status
    finally:
        model.close()
    t = ep.transcript if ep else {}
    errs = [e for e in t.get("errors", []) if e.get("kind") == "model_error"]
    if error is None and t.get("stop_reason") not in STOPPED and t.get("final_answer") is None:
        error = provider_error(p, errs[-1]["status"], errs[-1]["body"]) if errs else "The run ended early. Try again."
    return {"saved": tools.saved, "answer": model.scrub(t.get("final_answer") or ""), "error": error,
            "unknown_numbers": [n["text"] for n in numbers_check(t)["not_found"]] if t.get("final_answer") else [],
            "stopped_by": STOPPED.get(t.get("stop_reason") or ""), "counts": t.get("counts", {}),
            "tokens": t.get("usage", {}).get("total_tokens", 0)}


async def run(p: llm_compat.Provider, key: str, text: str, requirements: dict) -> AsyncIterator[dict]:
    """`working` and `step` events, then one `{"type": "done", ...}` with what `_run` returns. Closing
    the iterator stops the run."""
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()
    tools = LocalTools(loop, stop)

    def emit(ev: dict) -> None:
        loop.call_soon_threadsafe(q.put_nowait, ev)

    def work() -> None:
        try:
            out = {"type": "done", **_run(p, key, text, requirements, tools, stop, emit)}
        except Stopped:
            return
        except BaseException as e:  # noqa: BLE001: only the error's type is told, its text could hold anything
            out = {"type": "done", "saved": tools.saved, "answer": "", "unknown_numbers": [], "stopped_by": None, "counts": {},
                   "tokens": 0, "error": f"FORGE hit an internal error ({type(e).__name__}). Try again."}
        try:
            emit(out)
        except RuntimeError:  # the server is shutting down
            pass

    threading.Thread(target=work, name="design-agent", daemon=True).start()
    try:
        while True:
            ev = await q.get()
            yield ev
            if ev["type"] == "done":
                return
    finally:
        stop.set()
