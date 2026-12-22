"""OpenAI-compatible providers (Gemini, Groq, OpenRouter, a server owner's own endpoint).

Every HTTP call goes to an httpx.MockTransport stub that plays the provider: no network, no real
key. The keys below are obviously fake and only have the right shape. These tests cover FORGE's
own handling: the fixed provider allowlist, key shape checks, structured-output requests and
their fallbacks, the validation and repair loop, provider errors turned into plain sentences,
and the key never reaching a log line, a reply or the database."""
import json
import logging
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from forge import ai, api, db, llm_compat
from forge.llm_compat import CompatInterpreter, parse_action
from forge.templates import TEMPLATES

GROQ_KEY = "gsk_" + "FAKEFAKEFAKE" * 4 + "notarealkey0"
GEMINI_KEY = "AIza" + "F" * 35
OPENROUTER_KEY = "sk-or-v1-" + "0" * 64
A = {"X-Forge-Client": "cccccccc-1111-2222-3333-444444444444"}


def act(**kw):
    base = dict(action="create", template="wheel", name="Wheel", material="", param_updates=[],
                features_json="", explanation="ok", assumptions=[], warnings=[], load_n=0, target_sf=0,
                max_deflection_mm=0)
    base.update(kw)
    return base


def completion(content, finish="stop", **msg):
    return {"choices": [{"message": {"role": "assistant", "content": content, **msg}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50}}


class Stub:
    """A scripted OpenAI-compatible provider. Each script item is a dict (a 200 JSON body), an
    (status, body) tuple, or an exception instance to raise."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body = item if isinstance(item, tuple) else (200, item)
        return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture
def stub(monkeypatch):
    holder = {}

    def install(*script):
        s = Stub(*script)
        monkeypatch.setattr(CompatInterpreter, "transport", httpx.MockTransport(s))
        holder["s"] = s
        return s
    return install


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


def wheel_70():
    return act(param_updates=[{"name": "diameter", "value": 70}], explanation="A 70 mm wheel.")


# ------------------------------------------------------------------ allowlist and key shapes
def test_allowlist_is_fixed_and_https():
    assert set(llm_compat.PROVIDERS) == {"gemini", "groq", "openrouter"}
    for p in llm_compat.PROVIDERS.values():
        assert p.base_url.startswith("https://") and not p.base_url.endswith("/")
        assert p.keys_url.startswith("https://") and p.free_tier


def test_key_shapes_per_provider():
    g, q, o = (llm_compat.PROVIDERS[k] for k in ("gemini", "groq", "openrouter"))
    assert llm_compat.valid_key(g, GEMINI_KEY) and llm_compat.valid_key(g, "AQ." + "Ab_-9" * 10)
    assert llm_compat.valid_key(q, GROQ_KEY) and llm_compat.valid_key(o, OPENROUTER_KEY)
    for p in (g, q, o):
        assert not llm_compat.valid_key(p, "hunter2") and not llm_compat.valid_key(p, None)
    assert not llm_compat.valid_key(q, OPENROUTER_KEY) and not llm_compat.valid_key(o, GROQ_KEY)
    assert not llm_compat.valid_key(g, GROQ_KEY)
    assert not llm_compat.valid_key(o, "sk-or-v1-" + "Z" * 64)  # OpenRouter keys are lowercase hex


def test_wrong_shaped_key_refused_before_any_call(client, stub):
    s = stub()  # an empty script: any HTTP call would fail the test
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"},
                    headers={**A, "X-LLM-Provider": "groq", "X-LLM-Key": "hunter2"})
    assert r.status_code == 400 and "Groq" in r.json()["detail"] and "gsk_" in r.json()["detail"]
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "openrouter", "X-LLM-Key": GROQ_KEY})
    assert r.status_code == 400
    assert s.requests == []


def test_base_url_from_a_request_is_refused(client, stub):
    s = stub()
    for bad in ("https://evil.example/v1", "http://169.254.169.254/latest", "custom", "openai",
                "api.groq.com", "groq/../evil"):
        r = client.post("/api/llm/check", headers={"X-LLM-Provider": bad, "X-LLM-Key": GROQ_KEY})
        assert r.status_code == 400, bad
        assert "does not offer" in r.json()["detail"]
    # a base URL in the body is not a parameter of any route: it is ignored
    r = client.post("/api/interpret", json={"message": "a 70 mm wheel", "base_url": "https://evil.example"},
                    headers={"X-LLM-Provider": "evil", "X-LLM-Key": GROQ_KEY})
    assert r.status_code == 400
    assert s.requests == []


def test_requests_only_reach_the_listed_address(stub):
    s = stub(completion(json.dumps(wheel_70())))
    CompatInterpreter(llm_compat.get("openrouter"), OPENROUTER_KEY).interpret("a 70 mm wheel", None, [])
    assert str(s.requests[0].url) == "https://openrouter.ai/api/v1/chat/completions"


def test_narrowed_provider_list(monkeypatch):
    monkeypatch.setenv("FORGE_LLM_PROVIDERS", "gemini")
    assert set(llm_compat.allowed()) == {"gemini"}
    assert llm_compat.get("groq") is None
    ids = [p["id"] for p in ai.llm_config()["providers"]]
    assert ids == ["anthropic", "gemini"]


def test_model_override_is_a_model_never_an_address(monkeypatch):
    monkeypatch.setenv("FORGE_GROQ_MODEL", "openai/gpt-oss-120b")
    p = llm_compat.get("groq")
    assert p.model == "openai/gpt-oss-120b" and p.base_url == "https://api.groq.com/openai/v1"


# ------------------------------------------------------------------ the interpreter
def test_good_output_builds_a_spec(stub):
    s = stub(completion(json.dumps(wheel_70())))
    res = CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])
    assert res.engine == "llm" and res.provider == "groq" and res.model == "openai/gpt-oss-20b"
    assert res.spec["template"] == "wheel" and res.spec["params"]["diameter"] == 70 and res.attempts == 1
    req = s.requests[0]
    assert str(req.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {GROQ_KEY}"
    body = s.bodies()[0]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["schema"] == ai.action_schema()
    assert body["max_completion_tokens"] == 2048 and "max_tokens" not in body  # Groq's field
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][0]["content"] == ai.SYSTEM_PROMPT + ai.catalog_text(compact=True)


def test_gemini_uses_full_catalog_and_max_tokens(stub):
    s = stub(completion(json.dumps(wheel_70())))
    CompatInterpreter(llm_compat.get("gemini"), GEMINI_KEY).interpret("a 70 mm wheel", None, [])
    body = s.bodies()[0]
    assert body["messages"][0]["content"] == ai.SYSTEM_PROMPT + ai.catalog_text()
    assert "max_tokens" in body and str(s.requests[0].url).startswith(
        "https://generativelanguage.googleapis.com/v1beta/openai/")


def test_openrouter_asks_for_hosts_that_honour_the_schema(stub):
    s = stub(completion(json.dumps(wheel_70())))
    CompatInterpreter(llm_compat.get("openrouter"), OPENROUTER_KEY).interpret("a 70 mm wheel", None, [])
    assert s.bodies()[0]["provider"] == {"require_parameters": True}


def test_compact_catalog_keeps_every_template_and_parameter():
    full, short = ai.catalog_text(), ai.catalog_text(compact=True)
    assert len(short) < 0.6 * len(full)
    for t in TEMPLATES.values():
        assert f"`{t.id}`" in short
        for p in t.params:
            assert p.name in short
    assert ai.catalog_text() == ai.catalog_text(compact=False)  # Claude's catalog is unchanged


def test_malformed_output_then_repair(stub):
    s = stub(completion("Sure! Here is a wheel for you."),
             completion("```json\n" + json.dumps(wheel_70()) + "\n```"))
    res = CompatInterpreter(llm_compat.get("gemini"), GEMINI_KEY).interpret("a 70 mm wheel", None, [])
    assert res.spec["params"]["diameter"] == 70 and res.attempts == 2
    second = s.bodies()[1]["messages"]
    assert second[-2] == {"role": "assistant", "content": "Sure! Here is a wheel for you."}
    assert "could not read that reply" in second[-1]["content"] and "no JSON object" in second[-1]["content"]


def test_schema_mismatch_then_repair(stub):
    bad = act(action="build_it")  # not one of the actions
    s = stub(completion(json.dumps(bad)), completion(json.dumps(wheel_70())))
    res = CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])
    assert res.attempts == 2 and res.spec is not None
    assert "did not match the schema" in s.bodies()[1]["messages"][-1]["content"]


def test_malformed_output_every_time_is_bounded(stub):
    s = stub(*[completion("{not json")] * 3)
    with pytest.raises(ai.LLMError, match="could not read, 3 times"):
        CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])
    assert len(s.requests) == 3


def test_groq_json_validate_failed_is_a_repair_turn(stub):
    s = stub((400, {"error": {"message": "Failed to generate JSON", "code": "json_validate_failed",
                              "failed_generation": "{oops"}}),
             completion(json.dumps(wheel_70())))
    res = CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])
    assert res.attempts == 2 and res.spec["params"]["diameter"] == 70
    assert s.bodies()[1]["messages"][-1]["role"] == "user"


def test_validation_errors_feed_the_same_repair_loop(stub):
    too_big = act(param_updates=[{"name": "diameter", "value": 5000}])
    s = stub(completion(json.dumps(too_big)), completion(json.dumps(wheel_70())))
    res = CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a huge wheel", None, [])
    assert res.attempts == 2 and res.spec["params"]["diameter"] == 70
    assert "FORGE validation rejected that spec" in s.bodies()[1]["messages"][-1]["content"]


def test_unsupported_structured_output_falls_back_to_json_mode_then_prompt(stub):
    s = stub((400, {"error": {"message": "response_format json_schema is not supported for this model"}}),
             (400, {"error": {"message": "response_format json_object is not supported"}}),
             completion(json.dumps(wheel_70())))
    it = CompatInterpreter(llm_compat.get("openrouter"), OPENROUTER_KEY)
    res = it.interpret("a 70 mm wheel", None, [])
    assert res.spec["params"]["diameter"] == 70
    b = s.bodies()
    assert b[0]["response_format"]["type"] == "json_schema"
    assert b[1]["response_format"] == {"type": "json_object"} and "# Reply format" in b[1]["messages"][0]["content"]
    assert "response_format" not in b[2] and json.dumps(ai.action_schema(), separators=(",", ":")) in b[2]["messages"][0]["content"]
    assert it.mode == "none"


def test_truncated_and_refused_replies():
    for kw, msg in (({"finish": "length"}, "truncated"), ({"refusal": "no"}, "declined")):
        s = Stub(completion(json.dumps(wheel_70()), **kw))
        it = CompatInterpreter(llm_compat.get("groq"), GROQ_KEY)
        it.transport = httpx.MockTransport(s)
        with pytest.raises(ai.LLMError, match=msg):
            it.interpret("a 70 mm wheel", None, [])


@pytest.mark.parametrize("pid,key,status,body,expect", [
    ("groq", GROQ_KEY, 401, {"error": {"message": f"Invalid API Key {GROQ_KEY}", "code": "invalid_api_key"}},
     "Groq rejected this key."),
    ("gemini", GEMINI_KEY, 400, [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                                            "status": "INVALID_ARGUMENT"}}], "Google Gemini rejected this key."),
    ("gemini", "AQ." + "x" * 40, 401, {"error": {"status": "UNAUTHENTICATED",
                                                 "details": [{"reason": "ACCESS_TOKEN_TYPE_UNSUPPORTED"}]}},
     "refused this kind of key"),
    ("openrouter", OPENROUTER_KEY, 429, {"error": {"message": "Rate limit exceeded: free-models-per-day"}},
     "rate limit for this key was reached"),
    ("groq", GROQ_KEY, 413, {"error": {"message": "Request too large for model, tokens per minute (TPM): Limit 8000"}},
     "larger than Groq allows"),
    ("openrouter", OPENROUTER_KEY, 404, {"error": {"message": "No endpoints found"}}, "has no model"),
    ("groq", GROQ_KEY, 503, "<html>upstream overloaded</html>", "server error (503)"),
])
def test_provider_errors_become_plain_sentences(stub, pid, key, status, body, expect):
    stub((status, body))
    with pytest.raises(ai.LLMError) as e:
        CompatInterpreter(llm_compat.get(pid), key).interpret("a 70 mm wheel", None, [])
    text = str(e.value)
    assert expect in text
    assert key not in text and "{" not in text and "upstream" not in text and "Limit 8000" not in text


def test_timeout_and_unreachable(stub):
    stub(httpx.ReadTimeout("read timed out"))
    with pytest.raises(ai.LLMError, match="did not answer within 90 s"):
        CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])
    stub(httpx.ConnectError("name resolution failed"))
    with pytest.raises(ai.LLMError, match="Could not reach Groq"):
        CompatInterpreter(llm_compat.get("groq"), GROQ_KEY).interpret("a 70 mm wheel", None, [])


def test_parse_action_tolerates_prose_around_one_object():
    a = parse_action("Here you go:\n" + json.dumps(wheel_70()) + "\nDone.")
    assert a.template == "wheel"
    with pytest.raises(llm_compat.Malformed):
        parse_action("")


# ------------------------------------------------------------------ over HTTP
def test_chat_with_a_free_provider_names_the_model(client, stub):
    s = stub(completion(json.dumps(wheel_70())))
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"},
                    headers={**A, "X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY})
    assert r.status_code == 200
    meta = r.json()["reply"]["meta"]
    assert meta["engine"] == "llm" and meta["provider"] == "groq" and meta["provider_label"] == "Groq"
    assert meta["model"] == "openai/gpt-oss-20b" and meta["key_source"] == "user"
    assert r.json()["build"]["spec"]["params"]["diameter"] == 70
    assert len(s.requests) == 1


def test_provider_failure_falls_back_to_the_parser_and_says_so(client, stub):
    stub((429, {"error": {"message": "slow down"}}))
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"},
                    headers={**A, "X-LLM-Provider": "openrouter", "X-LLM-Key": OPENROUTER_KEY}).json()
    meta = r["reply"]["meta"]
    assert meta["engine"] == "rules" and meta["provider"] is None
    assert any(w.startswith("OpenRouter unavailable via your API key (OpenRouter's rate limit")
               for w in meta["warnings"])


def test_key_check(client, stub):
    stub({"object": "list", "data": [{"id": "openai/gpt-oss-20b"}, {"id": "llama-3.1-8b-instant"}]})
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY}).json()
    assert r == {"ok": True, "model": "openai/gpt-oss-20b", "provider": "groq", "label": "Groq"}
    s = stub({"object": "list", "data": [{"id": "models/gemini-3.5-flash-lite"}]})
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "gemini", "X-LLM-Key": GEMINI_KEY}).json()
    assert r["ok"] and str(s.requests[0].url) == "https://generativelanguage.googleapis.com/v1beta/openai/models"
    stub({"object": "list", "data": [{"id": "some-other-model"}]})
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY}).json()
    assert not r["ok"] and "does not list openai/gpt-oss-20b" in r["error"]
    s = stub({"data": {"label": "sk-or-v1-000…", "is_free_tier": True}})
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "openrouter", "X-LLM-Key": OPENROUTER_KEY}).json()
    assert r["ok"] and str(s.requests[0].url) == "https://openrouter.ai/api/v1/key"  # /models is public
    stub((401, {"error": {"message": "User not found."}}))
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "openrouter", "X-LLM-Key": OPENROUTER_KEY}).json()
    assert r == {"ok": False, "error": "OpenRouter rejected this key."}
    stub(httpx.ReadTimeout("slow"))
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY}).json()
    assert r == {"ok": False, "error": "Groq did not answer within 20 s."}


def test_byok_off_refuses_every_provider_key(client, monkeypatch, stub):
    stub()
    monkeypatch.setenv("FORGE_ALLOW_BYOK", "false")
    r = client.post("/api/llm/check", headers={"X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY})
    assert r.status_code == 403
    assert client.get("/api/health").json()["llm"]["providers"] == []


def test_rate_limit_applies_to_provider_requests(client, monkeypatch, stub):
    stub(*[{"data": [{"id": "openai/gpt-oss-20b"}]}] * 2)
    monkeypatch.setitem(api._RATE, "ai", 2)
    api._hits.clear()
    h = {"X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY, "X-Forwarded-For": "203.0.113.77"}
    codes = [client.post("/api/llm/check", headers=h).status_code for _ in range(3)]
    api._hits.clear()
    assert codes == [200, 200, 429]


def test_health_lists_providers_and_keeps_its_keys(client):
    llm = client.get("/api/health").json()["llm"]
    assert {"configured", "byok", "model", "mode"} <= set(llm)
    assert llm["configured"] is False and llm["mode"] == "byok" and llm["model"] == "claude-opus-5-5"
    assert [p["id"] for p in llm["providers"]] == ["anthropic", "gemini", "groq", "openrouter"]
    assert all(p["free_tier"] and p["key_hint"] for p in llm["providers"])
    assert llm["server_provider"] is None


def test_key_never_reaches_a_log_line_a_reply_or_the_database(client, stub, caplog):
    caplog.set_level(logging.DEBUG)  # every logger, every level (httpx included)
    stub((401, {"error": {"message": f"Incorrect API key provided: {GROQ_KEY}"}}),
         {"data": [{"id": "openai/gpt-oss-20b"}]},
         completion("garbage"), completion(json.dumps(wheel_70())),
         (429, {"error": {"message": f"key {GROQ_KEY} is rate limited"}}))
    h = {**A, "X-LLM-Provider": "groq", "X-LLM-Key": GROQ_KEY}
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    bodies = [client.post("/api/llm/check", headers=h).text,
              client.post("/api/llm/check", headers=h).text,
              client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"}, headers=h).text,
              client.post(f"/api/projects/{pid}/chat", json={"message": "make it 80 mm"}, headers=h).text,
              client.post(f"/api/projects/{pid}/chat", json={"message": "x"},
                          headers={**A, "X-LLM-Provider": "groq", "X-LLM-Key": "bad"}).text]
    assert len(caplog.records) > 0
    every_line = "\n".join(r.getMessage() + repr(r.args) + str(r.exc_info) for r in caplog.records)
    for secret in (GROQ_KEY, GROQ_KEY[4:20]):
        assert secret not in every_line and secret not in caplog.text
        assert all(secret not in b for b in bodies)
    con = sqlite3.connect(db.DB_PATH)
    dump = "\n".join(con.iterdump())
    con.close()
    assert GROQ_KEY not in dump and "gsk_" not in dump


# ------------------------------------------------------------------ the server owner's own endpoint
def test_custom_endpoint_only_from_the_environment(client, monkeypatch, stub):
    monkeypatch.setenv("FORGE_LLM_BASE_URL", "http://127.0.0.1:8081/v1/")
    monkeypatch.setenv("FORGE_LLM_MODEL", "qwen-local")
    s = stub(completion(json.dumps(wheel_70())))
    cfg = ai.llm_config()
    assert cfg["configured"] and cfg["server_provider"] == "custom" and cfg["server_model"] == "qwen-local"
    assert cfg["model"] == "claude-opus-5-5"  # FORGE_LLM_MODEL names the local model here, not Claude's
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"}, headers=A).json()
    assert r["reply"]["meta"]["provider"] == "custom" and r["reply"]["meta"]["model"] == "qwen-local"
    assert r["reply"]["meta"]["key_source"] == "server"
    assert str(s.requests[0].url) == "http://127.0.0.1:8081/v1/chat/completions"
    assert "authorization" not in s.requests[0].headers  # llama-server needs no key
    health = client.get("/api/health").json()
    assert "127.0.0.1:8081" not in json.dumps(health)
    assert health["llm"]["server_provider"] == "custom" and health["llm"]["server_model"] == "qwen-local"


def test_custom_endpoint_must_be_http(monkeypatch):
    monkeypatch.setenv("FORGE_LLM_BASE_URL", "file:///etc/passwd")
    assert llm_compat.custom_provider() is None and "custom" not in llm_compat.allowed()


def test_claude_model_setting_is_unchanged_without_a_base_url(monkeypatch):
    monkeypatch.setenv("FORGE_LLM_MODEL", "claude-sonnet-5-5")
    assert ai.llm_config()["model"] == "claude-sonnet-5-5"
