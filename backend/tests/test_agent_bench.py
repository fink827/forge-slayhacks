"""The design-agent benchmark harness (forge/bench, scripts/agent_bench.py), without a network model.

A scripted stub model, served by a local in-process HTTP server that speaks the OpenAI-compatible
chat-completions API, plays fixed tool-call sequences against FORGE's real MCP endpoint (through
FastAPI's TestClient). Nothing here calls a real model or needs a key.

INTEGRATION NOTE: FORGE's `check_requirements` tool is being written in parallel (brief 07 phase 1).
Until it exists, the grader is tested with `FakeCheckMCP`, a small stand-in for that one tool that
follows the result shape of section 3.2. `test_grader_with_the_real_check_requirements` runs the
same grading against the real tool and is skipped while the server has no such tool: at
integration it must run and pass (it must not be skipped), and the fake-based tests stay as tests
of the grader's own logic.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.bench import agent as ag
from forge.bench.briefs import BriefError, load_set, parse_set, validate_requirements
from forge.bench.evidence import grade_path, write_evidence
from forge.bench.grade import grade, number_found, numbers_check, pool_numbers, stated_numbers
from forge.bench.mcp_client import MCPClient, MCPError, clean_schema, share_token, to_model_tools
from forge.bench.model import ModelClient, QuotaExhausted, retry_after_seconds
from forge.bench.prompt import TASK_PROMPT
from forge.bench.runner import grade_runs, run_set
from forge.engine import build_design

KEY = 'fake-test-key-not-a-real-credential-000'  # a made-up value: the tests check it never reaches a file or the output
BRIEFS = {b.id: b for b in load_set("example")}

spec_cli = importlib.util.spec_from_file_location(
    "agent_bench", pathlib.Path(__file__).parents[1] / "scripts" / "agent_bench.py")
cli = importlib.util.module_from_spec(spec_cli)
spec_cli.loader.exec_module(cli)


# ----------------------------------------------------------------------------- the stub model
def _body(message: dict, finish: str, usage: dict | None = None) -> dict:
    out = {"id": "stub-1", "model": "stub-model", "object": "chat.completion",
           "choices": [{"index": 0, "message": {"role": "assistant", **message}, "finish_reason": finish}]}
    if usage is not False:
        out["usage"] = usage or {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    return out


def call(name: str, args=None, *, raw: str | None = None, content: str | None = None, cid: str | None = None) -> dict:
    return _body({"content": content, "tool_calls": [
        {"id": cid or f"c-{name}", "type": "function",
         "function": {"name": name, "arguments": raw if raw is not None else json.dumps(args or {})}}]}, "tool_calls")


def answer(text: str) -> dict:
    return _body({"content": text}, "stop")


def http(status: int, body: dict | str, headers: dict | None = None) -> dict:
    return {"__http__": status, "body": body, "headers": headers or {}}


def last_tool(req: dict, name_has: str = "") -> dict:
    for m in reversed(req["messages"]):
        if m["role"] == "tool" and name_has in m["content"]:
            return json.loads(m["content"])
    raise AssertionError("no tool result")


def save_latest(req: dict) -> dict:
    for m in reversed(req["messages"]):
        if m["role"] == "tool":
            d = json.loads(m["content"])
            if isinstance(d, dict) and "spec" in d:
                return call("save_design", {"spec": d["spec"]})
    raise AssertionError("no design to save")


class StubModel:
    """Serves POST /v1/chat/completions from a script: each entry is a response body, an http(...)
    error, or a function of the request body. Records every request and its Authorization header."""

    def __init__(self, script: list | None = None):
        self.script = list(script or [])
        self.requests: list[dict] = []
        self.auth: list[str | None] = []
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # quiet
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(body)
                stub.auth.append(self.headers.get("Authorization"))
                if self.path != "/v1/chat/completions":
                    return self._send(404, {"error": "not found"}, {})
                if not stub.script:
                    return self._send(500, {"error": "stub script exhausted"}, {})
                item = stub.script.pop(0)
                if callable(item):
                    item = item(body)
                if isinstance(item, dict) and "__http__" in item:
                    return self._send(item["__http__"], item["body"], item["headers"])
                return self._send(200, item, {})

            def _send(self, status, body, headers):
                data = (body if isinstance(body, str) else json.dumps(body)).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub():
    s = StubModel()
    yield s
    s.close()


@pytest.fixture(scope="module")
def forge():
    with TestClient(app) as c:
        yield c


def mcp_for(forge) -> MCPClient:
    m = MCPClient("http://testserver", http=forge)
    m.initialize()
    return m


def model_for(stub, sleeps: list | None = None, **kw) -> ModelClient:
    return ModelClient(stub.url, "stub-model", KEY, sleep=(sleeps.append if sleeps is not None else lambda s: None), **kw)


# ----------------------------------------------------------------------------- the stand-in checker
class FakeCheckMCP(MCPClient):
    """FORGE's real MCP endpoint, plus a stand-in `check_requirements` for the grader (section 3.2
    shape) until the real tool lands. It checks part_type, material, max_mass_g, max/min_size_mm and
    params with FORGE's own build_design; any other requirement key is refused, as the real tool
    refuses what it does not know."""

    KNOWN = {"part_type", "material", "max_mass_g", "max_size_mm", "min_size_mm", "params", "no_failed_checks"}

    def tool_names(self):
        return [*super().tool_names(), "check_requirements"]

    def call_tool(self, name, arguments):
        if name != "check_requirements":
            return super().call_tool(name, arguments)
        spec, req = arguments["spec"], arguments["requirements"]
        unknown = set(req) - self.KNOWN
        if unknown:
            d = {"ok": False, "error": f"the stand-in checker does not know {sorted(unknown)}"}
            return {"text": json.dumps(d), "is_error": True, "json": d, "elapsed_s": 0.0}
        b = build_design(spec)
        t = b["analysis"]["totals"]
        size = sorted(t["bbox_size"], reverse=True)
        rows = []
        if "part_type" in req:
            rows.append({"requirement": "part_type", "wanted": req["part_type"], "measured": spec["template"],
                         "passed": spec["template"] == req["part_type"], "how": "the saved spec's template"})
        if "material" in req:
            rows.append({"requirement": "material", "wanted": req["material"], "measured": spec["material"],
                         "passed": spec["material"] == req["material"], "how": "the saved spec's material"})
        if "max_mass_g" in req:
            rows.append({"requirement": "max_mass_g", "wanted": f"≤ {req['max_mass_g']} g", "measured": f"{t['mass_g']:.2f} g",
                         "passed": t["mass_g"] <= req["max_mass_g"], "how": "volume × density, exact solid"})
        for k, ok in (("max_size_mm", lambda a, b: a <= b), ("min_size_mm", lambda a, b: a >= b)):
            if k in req:
                want = sorted(req[k], reverse=True)
                rows.append({"requirement": k, "wanted": want, "measured": [round(x, 2) for x in size],
                             "passed": all(ok(a, w) for a, w in zip(size, want)), "how": "bounding box, sorted"})
        for p, r in (req.get("params") or {}).items():
            v = spec["params"].get(p)
            good = v is not None and r.get("min", -1e18) <= v <= r.get("max", 1e18)
            rows.append({"requirement": f"params.{p}", "wanted": r, "measured": v, "passed": good, "how": "the spec"})
        if req.get("no_failed_checks"):
            fails = [c["id"] for c in b["analysis"]["checks"] if c["status"] == "fail"]
            rows.append({"requirement": "no_failed_checks", "wanted": "none", "measured": fails, "passed": not fails,
                         "how": "FORGE's checks"})
        met = sum(r["passed"] for r in rows)
        d = {"ok": True, "passed": met == len(rows), "met": met, "total": len(rows), "results": rows, "measured": {}}
        return {"text": json.dumps(d), "is_error": False, "json": d, "elapsed_s": 0.0}


class NoCheckMCP(MCPClient):
    """A FORGE without check_requirements (as before phase 1)."""

    def tool_names(self):
        return [n for n in super().tool_names() if n != "check_requirements"]


def good_script() -> list:
    def final(req):
        s = last_tool(req, "view_url")
        m = s["measured"]
        a, b, c = m["size_mm"]
        return answer(f"Saved: {s['view_url']}. It weighs {m['mass_g']} g (under the 15 g asked), "
                      f"size {a} × {b} × {c} mm. Volume {m['volume_cm3']} cm³. It also weighs 99.9 g.")
    return [call("list_part_types"),
            call("build_part", {"part_type": "bracket", "params": {"thickness": 3.5}}),
            lambda req: call("build_part", {"spec": last_tool(req, '"spec"')["spec"], "params": {"thickness": 3.0}}),
            save_latest,
            final]


# ----------------------------------------------------------------------------- briefs
def test_example_set_loads_and_bad_shapes_are_refused():
    assert list(BRIEFS) == ["bracket-light", "wheel-70", "plate-holes", "bracket-strong"]
    ok = {"id": "x1", "request": "Design a bracket please.", "requirements": {"max_mass_g": 10}}
    assert parse_set([ok])[0].tags == []
    bad = [
        ({**ok, "requirements": {"max_mass": 10}}, "unknown key"),  # a typo must not pass silently
        ({**ok, "requirements": {"max_mass_g": "10"}}, "number"),
        ({**ok, "requirements": {"max_size_mm": [80, 40]}}, "three"),
        ({**ok, "requirements": {"load": {"load_kg": 2}}}, "min_safety_factor"),
        ({**ok, "requirements": {"load": {"load_kg": 2, "force_n": 9, "min_safety_factor": 2}}}, "exactly one"),
        ({**ok, "requirements": {"params": {"t": {"min": 3, "max": 2}}}}, "greater than max"),
        ({**ok, "requirements": {"params": {"t": {"low": 3}}}}, "unknown key"),
        ({**ok, "requirements": {"checks_pass": "orientation"}}, "list"),
        ({**ok, "requirements": {}}, "checks nothing"),
        ({**ok, "id": "Bad Id"}, "lowercase"),
        ({**ok, "extra": 1}, "unknown key"),
        ({k: v for k, v in ok.items() if k != "requirements"}, "missing"),
    ]
    for b, why in bad:
        with pytest.raises(BriefError, match=why):
            parse_set([b])
    with pytest.raises(BriefError, match="duplicate"):
        parse_set([ok, ok])
    with pytest.raises(BriefError, match="no brief set"):
        load_set("no-such-set")
    validate_requirements({"no_warnings": True, "derived": {"ratio": {"equals": 3}}})


# ----------------------------------------------------------------------------- clients
def test_tool_schema_conversion_and_share_tokens(forge):
    m = mcp_for(forge)
    tools = to_model_tools(m.tools)
    assert [t["function"]["name"] for t in tools] == m.tool_names()  # whatever the server lists, in its order
    assert all(t["type"] == "function" and t["function"]["parameters"]["type"] == "object" for t in tools)
    assert "additionalProperties" not in json.dumps(tools)
    assert clean_schema({"type": ["number", "null"], "title": "x"}) == {"type": "number"}
    assert share_token("http://localhost:3000/s/AbCdEfGh12345678_-") == "AbCdEfGh12345678_-"
    assert share_token("http://x/s/short") is None and share_token("") is None


def test_retry_after_parsing():
    assert retry_after_seconds("3") == 3.0
    assert retry_after_seconds(None) is None and retry_after_seconds("soon") is None
    assert abs(retry_after_seconds("Wed, 21 Oct 2015 07:28:10 GMT", now=1445412480.0) - 10.0) < 1e-6


# ----------------------------------------------------------------------------- the loop + grader
def test_good_run_is_graded_from_forge_not_from_the_answer(stub, forge, tmp_path, capsys):
    stub.script = good_script()
    mcp = mcp_for(forge)
    path = ag.transcript_path(tmp_path, "stub", "bracket-light", 1)
    t = ag.Episode(model_for(stub), mcp, BRIEFS["bracket-light"], 1, path, label="stub", set_name="example").run()
    assert t["status"] == "complete" and t["stop_reason"] == "answered"
    assert t["counts"] == {"turns": 5, "tool_calls": 4, "tool_errors": 0, "harness_corrections": 0}
    assert t["usage"]["total_tokens"] == 5 * 120 and t["usage"]["calls_reported"] == 5
    assert all(a == f"Bearer {KEY}" for a in stub.auth)  # the key is sent to the model API ...
    # ... and the system prompt is FORGE's instructions plus the fixed paragraph, recorded
    assert t["prompt"]["system_prompt"] == mcp.instructions + "\n\n" + TASK_PROMPT
    assert stub.requests[0]["messages"][0]["content"] == t["prompt"]["system_prompt"]
    assert stub.requests[0]["messages"][1] == {"role": "user", "content": BRIEFS["bracket-light"].request}
    assert [x["function"]["name"] for x in stub.requests[0]["tools"]] == mcp.tool_names()

    # Context: in the 4th request the first build_part result (superseded by the second) is shortened;
    # the transcript keeps it in full.
    first_build = t["steps"][1]["tool_calls"][0]["message_index"]
    assert t["steps"][3]["request"]["shortened"] == [first_build]
    sent = stub.requests[3]["messages"][first_build]["content"]
    full = t["messages"][first_build]["content"]
    assert "_shortened" in sent and len(sent) < len(full) and "_shortened" not in full
    assert json.loads(sent)["measured"]["mass_g"] == json.loads(full)["measured"]["mass_g"]
    assert t["steps"][2]["request"]["shortened"] == []  # nothing superseded yet

    # Grading uses the saved design, fetched from FORGE, checked by the (stand-in) checker.
    g = grade(t, _fake(forge))
    assert g["outcome"] == "passed", g
    assert g["saved_spec"]["params"]["thickness"] == 3.0  # the second design, the one saved
    n = g["numbers"]
    texts = {x["text"]: x["found"] for x in n["numbers"]}
    assert texts["99.9 g"] == "not_found" and texts["15 g"] == "brief"
    assert n["not_found"] == [x for x in n["numbers"] if x["text"] == "99.9 g"]
    assert n["found_in_tool_results"] == n["stated"] - 2
    # the key reached no file and no output
    assert KEY not in path.read_text() and KEY not in capsys.readouterr().out


def _fake(forge) -> FakeCheckMCP:
    m = FakeCheckMCP("http://testserver", http=forge)
    m.initialize()
    return m


def test_grade_ignores_claims_and_reports_failures(stub, forge, tmp_path):
    # The model claims success without saving: no_design, whatever it says.
    stub.script = [answer("Done! Saved at http://localhost:3000/s/AAAAAAAAAAAAAAAAAAAA, 70 mm wheel, 12 g.")]
    mcp = _fake(forge)
    t = ag.Episode(model_for(stub), mcp, BRIEFS["wheel-70"], 1, ag.transcript_path(tmp_path, "s", "wheel-70", 1),
                   label="s", set_name="example").run()
    g = grade(t, mcp)
    assert g["outcome"] == "no_design" and g["view_url"] is None
    # A saved design that misses the brief: failed, with the unmet requirement FORGE measured.
    stub.script = [call("build_part", {"part_type": "wheel", "params": {"diameter": 60}}), save_latest, answer("Saved.")]
    t = ag.Episode(model_for(stub), mcp, BRIEFS["wheel-70"], 2, ag.transcript_path(tmp_path, "s", "wheel-70", 2),
                   label="s", set_name="example").run()
    g = grade(t, mcp)
    assert g["outcome"] == "failed" and [u["requirement"] for u in g["unmet"]] == ["min_size_mm"]
    # A requirement the checker refuses is an error with the reason, never a pass.
    t2 = {**t, "brief": {**t["brief"], "requirements": {"load": {"load_kg": 1, "min_safety_factor": 2}}}}
    g = grade(t2, mcp)
    assert g["outcome"] == "error" and "does not know" in g["reason"]
    # A checker that says "passed" having checked nothing is an error, never a pass.
    class Vacuous(FakeCheckMCP):
        def call_tool(self, name, arguments):
            if name != "check_requirements":
                return super().call_tool(name, arguments)
            d = {"ok": True, "passed": True, "met": 0, "total": 0, "results": []}
            return {"text": json.dumps(d), "is_error": False, "json": d, "elapsed_s": 0.0}
    v = Vacuous("http://testserver", http=forge)
    v.initialize()
    g = grade(t, v)
    assert g["outcome"] == "error" and "checked nothing" in g["reason"]
    # A link that is not on this server: error.
    t3 = json.loads(json.dumps(t))
    for m in t3["messages"]:
        if m["role"] == "tool" and "view_url" in m["content"]:
            d = json.loads(m["content"])
            d["view_url"] = "http://localhost:3000/s/ZZZZZZZZZZZZZZZZZZZZ"
            m["content"] = json.dumps(d)
    assert grade(t3, mcp)["outcome"] == "error"


def test_grader_with_the_real_check_requirements(stub, forge, tmp_path):
    """INTEGRATION: runs once FORGE's own check_requirements exists (brief 07 phase 1); must not be
    skipped after integration."""
    mcp = mcp_for(forge)
    if "check_requirements" not in mcp.tool_names():
        pytest.skip("FORGE has no check_requirements tool yet (phase 1): switch on at integration")
    stub.script = good_script()
    t = ag.Episode(model_for(stub), mcp, BRIEFS["bracket-light"], 1, ag.transcript_path(tmp_path, "s", "b", 1),
                   label="s", set_name="example").run()
    g = grade(t, mcp)
    assert g["outcome"] == "passed", g
    assert g["check"]["met"] == g["check"]["total"] >= 4


def test_malformed_tool_calls_become_tool_results(stub, forge, tmp_path):
    stub.script = [
        _body({"content": "Let me build it.", "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "build_part", "arguments": "{\"part_type\": \"bracket\""}},
            {"id": "b", "type": "function", "function": {"name": "make_part", "arguments": "{}"}},
            {"type": "function", "function": {"name": "build_part", "arguments": "[1, 2]"}}]}, "tool_calls"),
        # a provider that could not parse the model's tool call answers 400 (Groq's tool_use_failed)
        http(400, {"error": {"message": "Failed to call a function.", "code": "tool_use_failed",
                             "failed_generation": "<function=build_part{...}"}}),
        call("build_part", {"part_type": "bracket"}, content="Text and a tool call together."),
        answer("I could not save it."),
    ]
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["bracket-light"], 1,
                   ag.transcript_path(tmp_path, "s", "m", 1), label="s", set_name="example").run()
    assert t["status"] == "complete" and t["stop_reason"] == "answered"
    calls = t["steps"][0]["tool_calls"]
    assert [c["from"] for c in calls] == ["harness"] * 3
    assert "not valid JSON" in calls[0]["problem"] and "no tool named 'make_part'" in calls[1]["problem"]
    assert "must be a JSON object" in calls[2]["problem"] and calls[2]["id"] == "call_1_2"
    # what went back to the model: the bad arguments as {}, and a tool result per call explaining it
    req2 = stub.requests[1]["messages"]
    assert [c["function"]["arguments"] for c in req2[2]["tool_calls"]] == ["{}", "{}", "{}"]
    assert req2[2]["content"] == "Let me build it."
    assert [m["role"] for m in req2[3:6]] == ["tool"] * 3 and "FORGE was not called" in req2[3]["content"]
    # the 400 became a note to the model, and the run went on
    assert "could not read your last reply as a tool call" in stub.requests[2]["messages"][-1]["content"]
    assert t["steps"][1]["model_error"]["status"] == 400
    # text alongside a tool call: the call ran, the text stayed, and it was not taken as the answer
    assert t["steps"][2]["tool_calls"][0]["from"] == "forge" and not t["steps"][2]["tool_calls"][0]["is_error"]
    assert t["final_answer"] == "I could not save it."
    assert t["counts"]["harness_corrections"] == 4 and t["counts"]["turns"] == 4


def test_provider_fields_on_a_tool_call_go_back_unchanged(stub, forge, tmp_path):
    """Gemini's thinking models answer 400 ("missing a thought_signature") on the next request unless
    each tool call returns the `extra_content` it came with (first real run, 2026-12-05)."""
    sig = {"google": {"thought_signature": "c2lnbmF0dXJl"}}
    stub.script = [
        _body({"content": None, "tool_calls": [
            {"id": "x1", "type": "function", "extra_content": sig,
             "function": {"name": "list_part_types", "arguments": "{}"}}]}, "tool_calls"),
        answer("Done."),
    ]
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["bracket-light"], 1,
                   ag.transcript_path(tmp_path, "s", "m", 1), label="s", set_name="example").run()
    sent = stub.requests[1]["messages"][2]["tool_calls"][0]
    assert sent["extra_content"] == sig and sent["id"] == "x1" and sent["function"]["name"] == "list_part_types"
    assert t["messages"][2]["tool_calls"][0]["extra_content"] == sig  # and it is in the transcript


def test_rate_limit_backoff_honours_retry_after(stub, forge, tmp_path):
    sleeps: list[float] = []
    stub.script = [http(429, {"error": "slow down: requests per minute"}, {"Retry-After": "3"}),
                   http(503, {"error": "overloaded"}),
                   answer("No design.")]
    t = ag.Episode(model_for(stub, sleeps), mcp_for(forge), BRIEFS["wheel-70"], 1,
                   ag.transcript_path(tmp_path, "s", "r", 1), label="s", set_name="example").run()
    assert sleeps == [3.0, 4.0]  # Retry-After honoured; then the backoff's second wait (2 ** 2)
    assert [r["status"] for r in t["steps"][0]["retries"]] == [429, 503]
    assert t["stop_reason"] == "answered" and len(stub.requests) == 3


def test_caps_stop_a_run(stub, forge, tmp_path):
    stub.script = [call("list_part_types")] * 5
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 1, ag.transcript_path(tmp_path, "s", "c", 1),
                   label="s", set_name="example", caps=ag.Caps(max_turns=2)).run()
    assert t["status"] == "complete" and t["stop_reason"] == "max_turns" and t["counts"]["turns"] == 2
    stub.script = [call("list_part_types")] * 5
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 2, ag.transcript_path(tmp_path, "s", "c", 2),
                   label="s", set_name="example", caps=ag.Caps(max_tool_calls=1)).run()
    assert t["stop_reason"] == "max_tool_calls" and t["counts"]["tool_calls"] == 1
    stub.script = [_body({"content": None, "tool_calls": [{"id": "x", "type": "function",
                                                           "function": {"name": "list_part_types", "arguments": "{}"}}]},
                         "tool_calls", {"prompt_tokens": 900, "completion_tokens": 200, "total_tokens": 1100})] * 3
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 3, ag.transcript_path(tmp_path, "s", "c", 3),
                   label="s", set_name="example", caps=ag.Caps(max_tokens=2000)).run()
    assert t["stop_reason"] == "max_tokens" and t["usage"]["total_tokens"] == 2200
    clock = iter([0.0, 0.0, 0.0, 5000.0, 5000.0, 5000.0, 5000.0, 5000.0])
    stub.script = [call("list_part_types")] * 3
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 4, ag.transcript_path(tmp_path, "s", "c", 4),
                   label="s", set_name="example", clock=lambda: next(clock)).run()
    assert t["stop_reason"] == "max_wall_s"


def test_a_tool_subset_is_offered_and_recorded(stub, forge, tmp_path):
    stub.script = [answer("No.")]
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 1, ag.transcript_path(tmp_path, "s", "o", 1),
                   label="s", set_name="example", only_tools=["build_part", "save_design"]).run()
    assert [x["function"]["name"] for x in stub.requests[0]["tools"]] == ["build_part", "save_design"]
    assert [x["function"]["name"] for x in t["tools"]] == ["build_part", "save_design"]
    with pytest.raises(ValueError, match="no tool"):
        ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 1, tmp_path / "x.json", label="s",
                   set_name="example", only_tools=["nope"])


def test_usage_not_reported_is_counted_as_such(stub, forge, tmp_path):
    stub.script = [_body({"content": "No."}, "stop", False)]
    t = ag.Episode(model_for(stub), mcp_for(forge), BRIEFS["wheel-70"], 1, ag.transcript_path(tmp_path, "s", "u", 1),
                   label="s", set_name="example").run()
    assert t["usage"]["calls_unreported"] == 1 and t["usage"]["total_tokens"] == 0


def test_daily_quota_stops_cleanly_then_resumes(stub, forge, tmp_path, monkeypatch, capsys):
    """Through the CLI: a daily quota stops the run with exit code 3 and says how to resume; the same
    command later continues the unfinished brief from its last step and skips finished ones."""
    monkeypatch.setattr(cli, "MCPClient", lambda url: MCPClient("http://testserver", http=forge))
    monkeypatch.setenv("BENCH_TEST_KEY", KEY)
    argv = ["run", "--set", "example", "--briefs", "wheel-70,bracket-light", "--model", "stub-model",
            "--base-url", stub.url, "--key-env", "BENCH_TEST_KEY", "--label", "stub", "--runs-dir", str(tmp_path)]
    stub.script = [call("list_part_types"),  # bracket-light (first in the set file): one step done ...
                   http(429, {"error": {"message": "Rate limit reached on tokens per day (TPD): Limit 100000"}})]
    assert cli.main(argv) == 3
    err = capsys.readouterr().err
    assert "run the same command again" in err and KEY not in err
    br = ag.load_transcript(tmp_path / "stub" / "bracket-light__a1.json")
    assert br["status"] == "interrupted" and br["counts"]["turns"] == 1
    assert br["errors"][-1]["kind"] == "quota" and br["sessions"][0]["ended_by"] == "quota"
    assert not (tmp_path / "stub" / "wheel-70__a1.json").exists()  # nothing after the stop was started

    n = len(stub.requests)
    stub.script = [answer("Not saved."), answer("A wheel.")]
    assert cli.main(argv) == 0
    resumed = stub.requests[n:]
    assert len(resumed) == 2
    # bracket-light continued from its last step (the list_part_types result), not restarted
    assert resumed[0]["messages"][-1]["role"] == "tool" and "part_types" in resumed[0]["messages"][-1]["content"]
    assert len(resumed[0]["messages"]) == 4
    br = ag.load_transcript(tmp_path / "stub" / "bracket-light__a1.json")
    assert br["status"] == "complete" and len(br["sessions"]) == 2 and br["counts"]["turns"] == 2
    assert ag.load_transcript(tmp_path / "stub" / "wheel-70__a1.json")["status"] == "complete"
    assert cli.main(argv) == 0 and len(stub.requests) == n + 2  # everything complete: no request at all
    out = capsys.readouterr().out
    assert "0 run(s), 2 already complete" in out and KEY not in out
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert KEY not in p.read_text()


def test_a_bad_key_is_a_setup_error_not_a_model_outcome(stub, forge, tmp_path):
    stub.script = [http(401, {"error": "invalid api key"})]
    with pytest.raises(ag.SetupError):
        run_set([BRIEFS["wheel-70"]], "example", model_for(stub), mcp_for(forge), tmp_path, "s", log=lambda s: None)
    assert ag.load_transcript(tmp_path / "s" / "wheel-70__a1.json")["status"] == "interrupted"


def test_resume_refuses_a_different_model(stub, forge, tmp_path):
    stub.script = [http(429, {"error": "requests per day exceeded"})]
    with pytest.raises(QuotaExhausted):
        run_set([BRIEFS["wheel-70"]], "example", model_for(stub), mcp_for(forge), tmp_path, "s", log=lambda s: None)
    other = ModelClient(stub.url, "another-model", None)
    with pytest.raises(ag.ResumeMismatch):
        run_set([BRIEFS["wheel-70"]], "example", other, mcp_for(forge), tmp_path, "s", log=lambda s: None)


def test_view_messages_shortens_only_superseded_results():
    big = json.dumps({"ok": True, "spec": {"x": "y" * 500}, "measured": {"mass_g": 1.5, "size_mm": [1, 2, 3],
                                                                         "how": "z" * 100}, "checks_summary": "1 pass"})
    err = json.dumps({"ok": False, "error": "refused " + "r" * 500})
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "tool", "content": big}, {"role": "tool", "content": big}, {"role": "tool", "content": err},
            {"role": "tool", "content": "L" * 1000}, {"role": "tool", "content": big}]
    meta = {2: {"name": "build_part", "is_error": False}, 3: {"name": "fix_warnings", "is_error": False},
            4: {"name": "build_part", "is_error": True}, 5: {"name": "list_part_types", "is_error": False},
            6: {"name": "check_strength", "is_error": False}}
    view, short = ag.view_messages(msgs, meta)
    # 2 is superseded; 3 is the latest good design (kept); 4 the latest design result (kept);
    # list_part_types is never shortened; 6 is the only strength result
    assert short == [2]
    d = json.loads(view[2]["content"])
    assert d == {"ok": True, "checks_summary": "1 pass", "measured": {"size_mm": [1, 2, 3], "mass_g": 1.5},
                 "_shortened": d["_shortened"]} and str(len(big)) in d["_shortened"]
    assert msgs[2]["content"] == big  # the input is not changed


# ----------------------------------------------------------------------------- numbers stated correctly
def test_number_rule_on_hand_made_cases():
    pool = pool_numbers({"mass_g": 12.34, "size_mm": [80.0, 40.0, 60.25], "load": "78.5 N (≈ 8.00 kg)",
                         "safety_factor": 2.41, "volume_cm3": 9.712, "flag": True})
    assert sorted(pool) == sorted([12.34, 80.0, 40.0, 60.25, 78.5, 8.0, 2.41, 9.712])

    def found(text):
        return [(s["text"], number_found(s, pool)) for s in stated_numbers(text)]

    assert found("It weighs 12.3 g.") == [("12.3 g", True)]  # 12.34 rounds to 12.3
    assert found("It weighs 12.34 g.") == [("12.34 g", True)]
    assert found("It weighs 12.35 g.") == [("12.35 g", False)]  # more precise than the tool and wrong
    assert found("It weighs 12 g.") == [("12 g", True)]
    assert found("It weighs 13 g.") == [("13 g", False)]
    assert found("It weighs 0.0123 kg.") == [("0.0123 kg", True)]  # converted to g
    assert found("Size 80 × 40 × 60.3 mm") == [("80 mm", True), ("40 mm", True), ("60.3 mm", True)]
    assert found("Size 80x40x61 mm") == [("80 mm", True), ("40 mm", True), ("61 mm", False)]
    assert found("8.0 cm long") == [("8.0 cm", True)]  # 80 mm
    assert found("a safety factor of 2.4 under 78.5 N") == [("78.5 N", True), ("safety factor 2.4", True)]
    assert found("safety factor: 2.5") == [("safety factor 2.5", False)]
    assert found("M4 holes, 4x screws, 1,000 N") == [("1,000 N", False)]
    assert found("<think>maybe 99 g</think>It is 12.3 g") == [("12.3 g", True)]
    assert found("12.3 grams and 5 mmHg") == []  # not a unit this rule knows


def test_numbers_check_counts_brief_and_tool_numbers():
    t = {"brief": {"request": "under 15 g please"}, "final_answer": "Mass 12.3 g, limit 15 g, guess 7 g.",
         "messages": [{"role": "tool", "content": json.dumps({"mass_g": 12.34})},
                      {"role": "tool", "content": json.dumps({"ok": False, "error": "x", "mass_g": 7})}],
         "steps": [{"tool_calls": [{"from": "forge", "name": "build_part", "message_index": 0},
                                   {"from": "harness", "name": "nope", "message_index": 1}]}]}
    n = numbers_check(t)
    assert (n["stated"], n["found_in_tool_results"], n["from_brief"]) == (3, 1, 1)
    assert [x["text"] for x in n["not_found"]] == ["7 g"]  # a harness message is not a FORGE result


# ----------------------------------------------------------------------------- evidence
def test_evidence_is_deterministic_and_keyless(stub, forge, tmp_path):
    runs, out = tmp_path / "runs", tmp_path / "out"
    stub.script = good_script() + [answer("A 70 mm wheel, done.")]
    mcp = _fake(forge)
    r = run_set([BRIEFS["bracket-light"], BRIEFS["wheel-70"]], "example", model_for(stub), mcp, runs, "stub-model@x",
                forge_meta={"commit": "abc123", "commit_dirty": False}, log=lambda s: None)
    assert r == {"ran": 2, "skipped_complete": 0}
    lines: list[str] = []
    assert grade_runs(runs, mcp, log=lines.append) == {"passed": 1, "no_design": 1}
    passed = [ln for ln in lines if ": passed" in ln]  # a graded design's line ends with its link
    assert len(passed) == 1 and "/s/" in passed[0].rsplit(" — ", 1)[-1]
    assert not any("/s/" in ln for ln in lines if "no_design" in ln)
    assert grade_runs(runs, mcp, log=lambda s: None) == {}  # graded runs are not graded again
    with pytest.raises(MCPError, match="no check_requirements"):  # no run is marked an error for a missing tool
        grade_runs(runs, NoCheckMCP("http://testserver", http=forge), regrade=True, log=lambda s: None)
    gp = grade_path(runs / "stub-model@x" / "wheel-70__a1.json")
    keep = gp.read_bytes()
    gp.write_text(json.dumps({"outcome": "error", "reason": "FORGE was down"}))
    assert grade_runs(runs, mcp, log=lambda s: None) == {"no_design": 1}  # an error grade is graded again
    assert gp.read_bytes() == keep
    assert grade_path(runs / "stub-model@x" / "wheel-70__a1.json").exists()
    res = write_evidence(runs, out)
    first = ((out / "README.md").read_bytes(), (out / "results.json").read_bytes())
    write_evidence(runs, out)
    assert ((out / "README.md").read_bytes(), (out / "results.json").read_bytes()) == first
    m = res["models"][0]
    assert (m["passed"], m["graded"], m["no_design"], m["pass_rate"]) == (1, 2, 1, 0.5)
    assert m["model"] == "stub-model" and m["endpoint_host"] == "127.0.0.1" and m["forge_commits"] == ["abc123"]
    assert m["numbers"]["not_found"] == 1 and m["numbers"]["answers_with_numbers_not_found"][0]["brief_id"] == "bracket-light"
    assert m["median"]["turns"] == 3.0  # runs of 5 and 1 turns
    readme = (out / "README.md").read_text()
    assert "| `stub-model` | 127.0.0.1 | 1 of 2 | 50 % |" in readme and "**99.9 g**" in readme
    assert "no design (answered)" in readme
    assert m["runs"][0]["transcript"] == "../runs/stub-model@x/bracket-light__a1.json"
    assert KEY not in readme and KEY not in (out / "results.json").read_text()
    # the CLI writes the same thing
    assert cli.main(["evidence", "--set", "example", "--runs-dir", str(runs), "--out", str(tmp_path / "out2")]) == 0
    assert json.loads((tmp_path / "out2" / "results.json").read_text())["models"][0]["passed"] == 1


def test_two_labels_of_one_model_are_told_apart_in_the_table(stub, forge, tmp_path):
    """A later run of the same model is kept under its own label; the page must say which row is which."""
    runs, out = tmp_path / "runs", tmp_path / "out"
    mcp = _fake(forge)
    for label in ("stub-model@x", "stub-model@x+after-fix"):
        stub.script = good_script()
        run_set([BRIEFS["bracket-light"]], "example", model_for(stub), mcp, runs, label,
                forge_meta={"commit": "abc123", "commit_dirty": False}, log=lambda s: None)
    grade_runs(runs, mcp, log=lambda s: None)
    write_evidence(runs, out)
    readme = (out / "README.md").read_text()
    assert "| `stub-model` (label `stub-model@x`) | 127.0.0.1 | 1 of 1 |" in readme
    assert "| `stub-model` (label `stub-model@x+after-fix`) | 127.0.0.1 | 1 of 1 |" in readme
    assert "### `stub-model` (127.0.0.1) (label `stub-model@x+after-fix`)" in readme


def test_cli_reads_the_key_from_env_file_and_never_prints_it(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text(f"# comment\nOTHER=1\nexport GROQ_API_KEY=\"{KEY}\"\n")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert cli.read_env("GROQ_API_KEY", env) == KEY
    assert cli.read_env("MISSING", env) is None
    assert cli.main(["run", "--set", "example", "--model", "m", "--base-url", "http://127.0.0.1:9/v1",
                     "--key-env", "MISSING_KEY", "--env-file", str(env), "--runs-dir", str(tmp_path)]) == 4
    assert cli.main(["run", "--set", "example", "--briefs", "nope", "--model", "m", "--base-url", "http://x/v1"]) == 2
    out = capsys.readouterr()
    assert KEY not in out.out + out.err
