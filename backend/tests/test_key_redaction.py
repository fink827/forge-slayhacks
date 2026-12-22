"""A visitor's key that comes back from a provider (in an error, in a reply, escaped, in a header)
must not reach a log line, an API result, a saved chat or a benchmark transcript. Everything a provider
sends goes through forge/outbound.py, which takes the key out. The keys here are made up; no network."""
import json
import logging

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient

from forge import ai, api, db, outbound
from forge.bench.model import ModelClient, ModelError
from forge.llm_compat import CompatInterpreter

ANT = "sk-ant-" + "dummyKEY_-" * 4
GROQ = "gsk_" + "Dummy0Key1" * 4
W = {"X-Forge-Client": "key-redaction-tests-01"}
ACTION = dict(action="create", template="wheel", name="Wheel", material="", param_updates=[], features_json="",
              explanation="ok", assumptions=[], warnings=[])


def escaped(key: str) -> str:
    """The key as JSON may also write it: every character as a \\u escape."""
    return "".join(f"\\u{ord(c):04x}" for c in key)


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def everything_logged(caplog):
    caplog.set_level(logging.DEBUG)
    return caplog


def anthropic_answers(monkeypatch, handler):
    """Answer the Anthropic SDK's real client below its HTTP layer."""
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda self, request: handler(request))


def stored() -> str:
    with db.conn() as c:
        return "\n".join(c.iterdump())


def test_anthropic_error_text_never_reaches_a_log_or_the_result(client, monkeypatch, everything_logged):
    seen = []

    def refuse(request):
        seen.append(request.headers.get("authorization"))
        return httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": f"bad request for {ANT}"}})

    anthropic_answers(monkeypatch, refuse)
    r = client.post("/api/interpret", json={"message": "a 70 mm wheel"}, headers={"X-Anthropic-Key": ANT})
    assert seen and set(seen) == {f"Bearer {ANT}"}  # the key did go out
    assert r.status_code == 200 and r.json()["engine"] == "rules"  # the second refusal is handled too, not a 500
    assert ANT not in r.text and ANT not in everything_logged.text


def test_anthropic_reply_with_the_key_is_redacted_before_it_is_saved(client, monkeypatch, everything_logged):
    inner = json.dumps({**ACTION, "explanation": f"Your key is {ANT}", "warnings": ["W"]}).replace('"W"', f'"{escaped(ANT)}"')

    def reply(request):
        return httpx2.Response(200, headers={"request-id": ANT}, json={
            "id": "m", "type": "message", "role": "assistant", "model": "x", "stop_reason": "end_turn", "stop_sequence": None,
            "content": [{"type": "text", "text": inner}], "usage": {"input_tokens": 1, "output_tokens": 1}})

    anthropic_answers(monkeypatch, reply)
    pid = client.post("/api/projects", json={}, headers=W).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel please"}, headers={**W, "X-Anthropic-Key": ANT})
    assert r.status_code == 200 and r.json()["reply"]["content"] == "Your key is [key]"
    assert r.json()["reply"]["meta"]["warnings"] == ["[key]"]
    assert ANT not in r.text and ANT not in stored() and ANT not in everything_logged.text


@pytest.mark.parametrize("status", [200, 400, 401, 429, 500])
def test_compatible_provider_replies_are_redacted(client, monkeypatch, everything_logged, status):
    content = json.dumps({**ACTION, "explanation": f"Your key is {GROQ}", "name": "N"}).replace('"N"', f'"{escaped(GROQ)}"')
    body = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]} if status == 200 else {"error": {"message": GROQ}}
    monkeypatch.setattr(CompatInterpreter, "transport", httpx.MockTransport(lambda q: httpx.Response(status, json=body)))
    pid = client.post("/api/projects", json={}, headers=W).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel please"},
                    headers={**W, "X-LLM-Provider": "groq", "X-LLM-Key": GROQ})
    assert r.status_code == 200
    if status == 200:
        assert r.json()["reply"]["content"] == "Your key is [key]"
    assert GROQ not in r.text and GROQ not in stored() and GROQ not in everything_logged.text


def test_the_agent_client_redacts_replies_errors_and_headers():
    """What the design agent, the Systems architect and the benchmark's evidence files are made from."""
    msg = {"role": "assistant", "content": GROQ, "tool_calls": [{"id": "1", "type": "function", "function": {
        "name": "save_design", "arguments": '{"name": "' + escaped(GROQ) + '"}'}}]}
    answers = [httpx.Response(429, headers={"retry-after": GROQ}, text=GROQ),
               httpx.Response(200, json={"id": GROQ, "model": GROQ, "choices": [{"message": msg}]})]
    m = ModelClient("https://x.example", "m", GROQ, sleep=lambda s: None, transport=httpx.MockTransport(lambda q: answers.pop(0)))
    got, info = m.chat([], [])
    assert got["content"] == "[key]" and json.loads(got["tool_calls"][0]["function"]["arguments"]) == {"name": "[key]"}
    assert info["retries"] and GROQ not in json.dumps([got, info])
    m = ModelClient("https://x.example", "m", GROQ, transport=httpx.MockTransport(lambda q: httpx.Response(400, text=GROQ)))
    with pytest.raises(ModelError) as e:
        m.chat([], [])
    assert e.value.body == "[key]"


def test_where_a_visitors_key_may_go(client, monkeypatch):
    """The SDK's address can't be moved by the environment for a visitor's key; a public server
    ignores proxy settings and takes no visitor key for a plain-http endpoint."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://elsewhere.example")
    assert str(ai.LLMInterpreter(ANT).client.base_url).startswith("https://api.anthropic.com")
    monkeypatch.setattr(outbound, "PUBLIC", True)
    assert outbound.client(GROQ).trust_env is False
    monkeypatch.setenv("FORGE_LLM_BASE_URL", "http://model.example/v1")
    monkeypatch.setattr(CompatInterpreter, "transport", httpx.MockTransport(lambda q: pytest.fail("the key was sent over http")))
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "custom", "X-LLM-Key": "dummy-token-123"})
    assert r.status_code == 400 and "https" in r.json()["detail"]
