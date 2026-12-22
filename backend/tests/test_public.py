"""Public-hosting guards: per-browser workspaces, bring-your-own-key handling, rate limits."""
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from forge import ai, api, db

A = {"X-Forge-Client": "aaaaaaaa-1111-2222-3333-444444444444"}
B = {"X-Forge-Client": "bbbbbbbb-1111-2222-3333-444444444444"}
FAKE_KEY = "sk-ant-api03-" + "x" * 40


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


def test_workspaces_are_isolated(client):
    pa = client.post("/api/projects", json={"template": "bracket"}, headers=A).json()["project"]
    assert any(p["id"] == pa["id"] for p in client.get("/api/projects", headers=A).json())
    assert all(p["id"] != pa["id"] for p in client.get("/api/projects", headers=B).json())
    assert client.get(f"/api/projects/{pa['id']}", headers=B).status_code == 404
    assert client.post(f"/api/projects/{pa['id']}/chat", json={"message": "thicker"}, headers=B).status_code == 404
    vid = pa["head_version_id"]
    assert client.get(f"/api/projects/{pa['id']}/versions/{vid}/export/stl", headers=B).status_code == 404
    assert client.delete(f"/api/projects/{pa['id']}", headers=B).status_code == 404
    assert client.get(f"/api/projects/{pa['id']}", headers=A).status_code == 200


def test_bad_workspace_id_rejected(client):
    assert client.get("/api/projects", headers={"X-Forge-Client": "../../etc"}).status_code == 400


def test_malformed_user_key_rejected(client):
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "65 mm wheel"},
                    headers={**A, "X-Anthropic-Key": "hunter2"})
    assert r.status_code == 400


def test_user_key_is_used_for_request_and_never_persisted(client, monkeypatch):
    seen = {}

    class FakeLLM:
        def __init__(self, api_key=None):
            seen["key"] = api_key
            self.model = "claude-opus-5-5"

        def interpret(self, message, current, history):
            act = ai.DesignAction(action="create", template="wheel", name="Wheel",
                                  param_updates=[ai.ParamUpdate(name="diameter", value=70)],
                                  explanation="Created a 70 mm wheel.")
            spec, errs = ai.apply_action(act, current)
            return ai.Interpretation(act, spec, errs, "llm", self.model, 1, ai.diff_specs(current, spec))

    monkeypatch.setattr(ai, "LLMInterpreter", FakeLLM)
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"},
                    headers={**A, "X-Anthropic-Key": FAKE_KEY}).json()
    assert seen["key"] == FAKE_KEY
    assert r["build"]["spec"]["params"]["diameter"] == 70
    assert r["reply"]["meta"]["key_source"] == "user"
    # the key must not appear anywhere in the database
    con = sqlite3.connect(db.DB_PATH)
    dump = "\n".join(con.iterdump())
    con.close()
    assert FAKE_KEY not in dump and "sk-ant-" not in dump


def test_no_key_means_rules(client):
    pid = client.post("/api/projects", json={}, headers=A).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "a 70 mm wheel"}, headers=A).json()
    assert r["reply"]["meta"]["engine"] == "rules" and r["reply"]["meta"]["key_source"] is None


def test_byok_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("FORGE_ALLOW_BYOK", "false")
    r = client.post("/api/llm/check", headers={"X-Anthropic-Key": FAKE_KEY})
    assert r.status_code == 403


def test_rate_limit(client, monkeypatch):
    monkeypatch.setitem(api._RATE, "ai", 3)
    api._hits.clear()
    h = {**B, "X-Forwarded-For": "203.0.113.9"}
    pid = client.post("/api/projects", json={}, headers=h).json()["project"]["id"]
    codes = [client.post(f"/api/projects/{pid}/chat", json={"message": "60 mm wheel"}, headers=h).status_code
             for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    # a different visitor is unaffected
    h2 = {**B, "X-Forwarded-For": "203.0.113.10"}
    assert client.post(f"/api/projects/{pid}/chat", json={"message": "70 mm wheel"}, headers=h2).status_code == 200
    # rotating a spoofed left-most X-Forwarded-For entry does not escape the limit: only the
    # hop appended by the trusted proxy (right-most) identifies the client
    spoof = [client.post(f"/api/projects/{pid}/chat", json={"message": "60 mm wheel"},
                         headers={**B, "X-Forwarded-For": f"198.51.100.{i}, 203.0.113.9"}).status_code
             for i in range(2)]
    assert spoof == [429, 429]
    api._hits.clear()


def test_client_ip_trusted_proxy_hops(monkeypatch):
    req = SimpleNamespace(client=SimpleNamespace(host="10.0.0.5"),
                          headers={"x-forwarded-for": "6.6.6.6, 203.0.113.7, 10.0.0.2"})
    monkeypatch.setattr(api, "TRUSTED_PROXIES", 0)
    assert api.client_ip(req) == "10.0.0.5"
    monkeypatch.setattr(api, "TRUSTED_PROXIES", 1)
    assert api.client_ip(req) == "10.0.0.2"
    monkeypatch.setattr(api, "TRUSTED_PROXIES", 2)
    assert api.client_ip(req) == "203.0.113.7"
    monkeypatch.setattr(api, "TRUSTED_PROXIES", 5)
    assert api.client_ip(req) == "6.6.6.6"


def test_health_reports_byok(client):
    h = client.get("/api/health").json()
    assert h["llm"]["byok"] is True and h["llm"]["mode"] in ("byok", "rules", "llm")
