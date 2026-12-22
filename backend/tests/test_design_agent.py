"""“Design it for me”: the benchmark's loop inside the server, with a scripted stand-in for the model.
No real model is called. The key below is made up; the tests follow where it goes."""
import asyncio
import json
import logging
import pathlib
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_agent_bench import StubModel, answer, call, http, last_tool, save_latest

from forge import db, design_agent
from forge.api import app
from forge.bench.agent import Caps
from forge.routes import design as route
from forge.spec import default_spec

KEY = "stub-SECRET-key-0123456789"
H = {"X-Forge-Client": "design-agent-tests-01", "X-LLM-Provider": "custom", "X-LLM-Key": KEY}


@pytest.fixture
def stub(monkeypatch):
    s = StubModel()
    monkeypatch.setenv("FORGE_LLM_BASE_URL", s.url)
    monkeypatch.setenv("FORGE_LLM_MODEL", "stub-model")
    yield s
    s.close()


@pytest.fixture(scope="module")
def api():
    with TestClient(app) as c:
        yield c


def project(api, req=None) -> str:
    pid = api.post("/api/projects", json={"spec": default_spec("bracket")}, headers=H).json()["project"]["id"]
    assert api.put(f"/api/projects/{pid}/requirements", json={"requirements": req or {"max_mass_g": 12}}, headers=H).status_code == 200
    return pid


def design(api, pid, headers=H, text="") -> list[dict]:
    r = api.post(f"/api/projects/{pid}/design", json={"request": text}, headers=headers)
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.splitlines()]


def good() -> list:
    return [call("build_part", {"part_type": "bracket", "params": {"thickness": 2.5}}), save_latest,
            lambda req: answer(f"It weighs {last_tool(req, 'saved')['measured']['mass_g']} g. It also holds 99.9 kg.")]


def test_the_saved_design_becomes_a_version_judged_by_the_checker(api, stub):
    pid = project(api)
    stub.script = good()
    ev = design(api, pid, text="Make it light")
    steps = [e for e in ev if e["type"] == "step"]
    assert [s["tool"] for s in steps] == ["build_part", "save_design"] and "thickness 2.5" in steps[0]["args"]
    r = ev[-1]["data"]
    assert ev[-1]["type"] == "result" and r["version"]["number"] == 2 and r["project"]["head_version_id"] == r["version"]["id"]
    assert r["check"]["passed"] and r["check"]["version"]["id"] == r["version"]["id"]
    assert [v["source"] for v in r["project"]["versions"] if v["number"] == 2] == ["agent"]
    assert r["unknown_numbers"] == ["99.9 kg"]  # no tool returned it: the app says so
    first = stub.requests[0]
    assert "Make it light" in first["messages"][1]["content"] and '{"max_mass_g": 12' in first["messages"][1]["content"]
    offered = {t["function"]["name"] for t in first["tools"]}
    assert "check_requirements" in offered and not offered & design_agent.LEFT_OUT


def test_a_model_that_claims_success_does_not_get_it(api, stub):
    pid = project(api, {"max_mass_g": 1})
    stub.script = [*good()[:2], answer("Every requirement is met: 0.77 g.")]
    r = design(api, pid)[-1]["data"]
    assert not r["check"]["passed"] and r["check"]["met"] == 0 and r["unknown_numbers"] == ["0.77 g"]


def test_nothing_is_published(api, stub):
    pid = project(api)
    with db.conn() as c:
        before = c.execute("SELECT (SELECT COUNT(*) FROM shares), (SELECT COUNT(*) FROM projects)").fetchone()[:]
    stub.script = good()
    design(api, pid)
    with db.conn() as c:
        assert c.execute("SELECT (SELECT COUNT(*) FROM shares), (SELECT COUNT(*) FROM projects)").fetchone()[:] == before


# ----------------------------------------------------------------------------- the key
def test_the_key_goes_to_the_provider_only(api, stub, caplog, capfd, monkeypatch):
    """Sent as the Authorization header; not stored, not logged, not in a transcript, not in what the
    visitor gets back, not given to the tools, and no file is written."""
    from forge.bench import agent
    from forge.routes import mcp

    caplog.set_level(logging.DEBUG)
    seen, kept = [], []
    handle, episode = mcp.handle, design_agent.Episode

    async def spy(msg, request):
        seen.append((json.dumps(msg), dict(request.headers)))
        return await handle(msg, request)

    class Kept(episode):
        def run(self):
            kept.append(self)
            return super().run()
    monkeypatch.setattr(mcp, "handle", spy)
    monkeypatch.setattr(design_agent, "Episode", Kept)
    monkeypatch.setattr(agent, "write_atomic", lambda *a: pytest.fail("a transcript was written"))
    pid = project(api)
    stub.script = good()
    ev = design(api, pid)
    assert ev[-1]["type"] == "result"
    assert stub.auth == [f"Bearer {KEY}"] * 3
    assert KEY not in json.dumps(stub.requests) and KEY not in json.dumps(ev)
    assert KEY not in json.dumps(kept[0].transcript) and kept[0].path is None
    assert seen and all(KEY not in m and not h for m, h in seen)
    assert KEY not in caplog.text and KEY not in "".join(capfd.readouterr())
    with db.conn() as c:
        assert KEY not in "\n".join(c.iterdump())
    for f in pathlib.Path(db.DB_PATH).parent.glob(pathlib.Path(db.DB_PATH).name + "*"):
        assert KEY.encode() not in f.read_bytes()


def test_a_redirect_does_not_carry_the_key_elsewhere(api, stub):
    other = StubModel([answer("hello")])
    try:
        stub.script = [http(307, "", {"Location": other.url + "/chat/completions"})]
        assert design(api, project(api))[-1]["type"] == "error"
        assert other.auth == []
    finally:
        other.close()


@pytest.mark.parametrize("status,said", [(401, "rejected this key"), (400, "refused the request"), (404, "has no model"), (402, "quota")])
def test_provider_errors_are_told_without_the_key_or_the_providers_text(api, stub, caplog, status, said):
    stub.script = [http(status, {"error": f"RAW-PROVIDER-TEXT {KEY}"})]
    last = design(api, project(api))[-1]
    assert last["type"] == "error" and said in last["message"]
    assert KEY not in json.dumps(last) and "RAW-PROVIDER" not in json.dumps(last) and KEY not in caplog.text


def test_no_key_a_claude_key_and_a_strangers_project_are_refused(api, stub):
    pid = project(api)
    me = {"X-Forge-Client": H["X-Forge-Client"]}
    r = api.post(f"/api/projects/{pid}/design", json={}, headers=me)
    assert r.status_code == 400 and "your own key" in r.text
    r = api.post(f"/api/projects/{pid}/design", json={}, headers={**me, "X-Anthropic-Key": "sk-ant-" + "a" * 60})
    assert r.status_code == 400 and "Claude key" in r.text
    assert api.post(f"/api/projects/{pid}/design", json={}, headers={**H, "X-Forge-Client": "somebody-else-0001"}).status_code == 404
    assert stub.requests == []


# ----------------------------------------------------------------------------- caps
def test_caps_end_a_run_that_saves_nothing(api, stub, monkeypatch):
    monkeypatch.setattr(design_agent, "CAPS", Caps(max_turns=3, max_tool_calls=9, max_wall_s=60, max_tokens=9999))
    stub.script = [call("list_part_types") for _ in range(9)]
    pid = project(api)
    last = design(api, pid)[-1]
    assert last["type"] == "error" and "limit of model replies" in last["message"] and len(stub.requests) == 3
    assert len(db.get_project(pid)["versions"]) == 1


def test_one_run_per_client_and_a_limit_for_everybody(api, stub, monkeypatch):
    pid = project(api)
    monkeypatch.setattr(route, "_running", {"x1", "x2"})
    assert api.post(f"/api/projects/{pid}/design", json={}, headers=H).status_code == 503
    monkeypatch.setattr(route, "_running", {H["X-Forge-Client"]})
    assert api.post(f"/api/projects/{pid}/design", json={}, headers=H).status_code == 409
    from forge.api import _bucket
    assert _bucket("POST", f"/api/projects/{pid}/design") == "ai"


def test_stopping_ends_the_run_and_frees_its_place(stub):
    gate = threading.Event()
    stub.script = [call("list_part_types"), lambda req: (gate.wait(10), call("list_part_types"))[1], answer("no")]

    async def go():
        from forge import llm_compat
        run = design_agent.run(llm_compat.get("custom"), KEY, "x", {"max_mass_g": 12})
        async for ev in run:
            if ev["type"] == "step":
                break
        await run.aclose()
    asyncio.run(go())
    gate.set()
    end = time.monotonic() + 10
    while any(t.name == "design-agent" for t in threading.enumerate()) and time.monotonic() < end:
        time.sleep(0.05)
    assert not any(t.name == "design-agent" for t in threading.enumerate()) and len(stub.requests) <= 2


def test_the_users_newer_version_stays_current(api, stub):
    pid = project(api)

    def meanwhile(req):
        p = db.get_project(pid)
        v = p["versions"][0]
        db.add_version(pid, v["spec"], None, "mine", "manual", v["id"])
        return save_latest(req)
    stub.script = [good()[0], meanwhile, answer("Done.")]
    r = design(api, pid)[-1]["data"]
    assert r["kept_current"] and r["version"]["number"] == 3 and r["check"] is None
    head = next(v for v in r["project"]["versions"] if v["id"] == r["project"]["head_version_id"])
    assert head["message"] == "mine"
