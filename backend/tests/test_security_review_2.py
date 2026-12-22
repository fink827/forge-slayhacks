"""The second independent security review (2026-12-08),
one or more tests per finding. Local only: a scripted model, no real provider."""
import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_agent_bench import StubModel
from test_mcp_systems import call, shelf

from forge import db, llm_compat
from forge.api import app
from forge.routes import mcp_systems
from forge.routes import systems as routes
from forge.systems import architect, package, store
from forge.systems.view import _assemble, bom

BUILD = {"spec": {"name": "x"}, "bbox": {"size": [1, 1, 1]}, "mass": {"made_g": 1}, "parts": [], "checks": [],
         "joints": [], "components": []}
BLOCK = {"kind": "system", "name": "One block", "parts": [{"id": "block", "template": "custom"}]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def until(cond, seconds=20.0):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


# ------------------------------------------------------------------ 1: MCP saves and the space they take
def test_1_an_mcp_save_without_room_is_refused_before_anything_is_built(client, monkeypatch):
    built = []
    monkeypatch.setattr(mcp_systems.POOL, "run", lambda *a, **k: built.append(a))
    monkeypatch.setattr(db, "usage", lambda: {"bytes": 1, "max_bytes": 1, "full": True})
    err, d = call(client, "save_system", {"spec": BLOCK})
    assert err and d["error"] == db.FULL_MSG and not built


def test_1_recent_shares_are_kept_and_new_saves_refused_when_the_mcp_space_is_full(client, monkeypatch):
    monkeypatch.setattr(mcp_systems, "MAX_SYSTEMS", 1)
    err, first = call(client, "save_system", {"spec": BLOCK})
    err2, second = call(client, "save_system", {"spec": BLOCK})
    assert not err and not err2
    for d in (first, second):
        assert client.get("/api/systems/share/" + d["view_url"].split("share=")[1]).status_code == 200
    monkeypatch.setattr(mcp_systems, "MAX_RECENT_SYSTEMS", 1)
    err, d = call(client, "save_system", {"spec": BLOCK})
    assert err and "space for systems saved by assistants is full" in d["error"]


def test_1_only_old_mcp_saves_past_the_newest_are_dropped():
    ids = [store.create(f"mcp-age-{i}", BUILD)["id"] for i in range(3)]
    with store._conn() as c:
        c.execute("UPDATE systems SET created_at=created_at-864000 WHERE id=?", (ids[0],))
    store.prune("mcp-age-", 1, days=5)
    assert [store.get(x, f"mcp-age-{i}") is not None for i, x in enumerate(ids)] == [False, True, True]


# ------------------------------------------------------------------ 2: oversized feature data
def test_2_an_oversized_spec_and_unknown_feature_keys_are_refused(client, monkeypatch):
    monkeypatch.setattr(mcp_systems.POOL, "run", None)     # a build would fail the test
    part = {"id": "block", "template": "custom", "features": [{"op": "hole", "diameter": 5, "review_fixture": "x" * 200_000}]}
    for tool in ("build_system", "save_system"):
        err, d = call(client, tool, {"spec": BLOCK | {"parts": [part]}})
        assert err and "too large" in d["error"]
    part["features"][0]["review_fixture"] = "x"
    err, d = call(client, "build_system", {"spec": BLOCK | {"parts": [part]}})
    assert err and "parts[0].features[0]: unknown key 'review_fixture'" in d["reasons"][0]


# ------------------------------------------------------------------ 3: a stopped architect run and its slot
class Provider:
    label, model = "Stub", "stub-model"

    def __init__(self, url):
        self.base_url = url


def test_3_the_slot_is_held_until_the_abandoned_model_call_has_ended():
    asked, answer, ended = threading.Event(), threading.Event(), threading.Event()
    stub = StubModel([lambda _: (asked.set(), answer.wait(20), {"choices": [{"message": {"content": "{}"}}]})[-1]])

    async def go():
        run = architect.run(Provider(stub.url), "k" * 12, "A stand for a motor", None, ended.set)
        await anext(run)
        await asyncio.to_thread(asked.wait, 20)
        await run.aclose()
        assert asked.is_set() and not ended.is_set()      # the provider is still working on it
        answer.set()
        assert await asyncio.to_thread(ended.wait, 20)
    try:
        asyncio.run(go())
        assert len(stub.requests) == 1
    finally:
        answer.set()
        stub.close()


def test_3_stopping_during_a_build_cancels_the_build():
    stub = StubModel([{"choices": [{"message": {"content": json.dumps({"spec": BLOCK})}}]}])
    ended = threading.Event()

    async def go():
        building, cancelled = asyncio.Event(), asyncio.Event()

        async def build(_):
            building.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        run = architect.run(Provider(stub.url), "k" * 12, "A stand for a motor", build, ended.set)

        async def read():
            async for _ in run:
                pass
        task = asyncio.create_task(read())
        await asyncio.wait_for(building.wait(), 20)
        task.cancel()
        await asyncio.wait_for(cancelled.wait(), 5)
        assert await asyncio.to_thread(ended.wait, 5)
    try:
        asyncio.run(go())
    finally:
        stub.close()


def test_3_the_route_takes_the_slot_at_admission_and_gives_it_back(client, monkeypatch):
    asked, answer = threading.Event(), threading.Event()
    stub = StubModel([lambda _: (asked.set(), answer.wait(20), {"choices": [{"message": {"content": '{"cannot": "no"}'}}]})[-1]])
    monkeypatch.setenv("FORGE_LLM_BASE_URL", stub.url)
    h = {"X-Forge-Client": "c" * 32, "X-LLM-Provider": "custom", "X-LLM-Key": "stub-key-0123456789"}

    def ask():
        return client.post("/api/systems/architect", json={"request": "A stand for a motor"}, headers=h)
    first = []
    t = threading.Thread(target=lambda: first.append(ask()))
    t.start()
    try:
        assert asked.wait(20) and "c" * 32 in routes._designing
        r = ask()
        assert r.status_code == 409 and "still" in r.json()["detail"]
    finally:
        answer.set()
        t.join(20)
        stub.close()
    assert first[0].status_code == 200 and until(lambda: not routes._designing)


def test_3_a_stream_nobody_reads_gives_its_slot_back(monkeypatch):
    monkeypatch.setenv("FORGE_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setattr(routes, "START_S", 0.05)

    async def go():
        body = routes.ArchitectRequest(request="A stand for a motor")
        await routes.architect(body, None, "custom", "stub-key-0123456789", "d" * 32)   # the answer is never read
        assert "d" * 32 in routes._designing
        await asyncio.sleep(0.2)
        assert "d" * 32 not in routes._designing
    asyncio.run(go())


# ------------------------------------------------------------------ 4: the reserved prefix
def test_4_a_browser_workspace_is_never_taken_for_an_mcp_one():
    pid = db.create_project("Mine", "MCP-review-fixture")["id"]
    n = db.count_mcp()
    with db.conn() as c:
        c.execute("UPDATE projects SET created_at=0 WHERE id=?", (pid,))
    db.prune_mcp(0, 60)
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM projects WHERE id=?", (pid,)).fetchone()[0] == 1
    theirs = db.create_project("Theirs", "mcp-" + "0" * 16)["id"]
    assert db.count_mcp() == n + 1
    db.delete_project(theirs)


# ------------------------------------------------------------------ 5: malformed envelopes
@pytest.mark.parametrize("params", [{"name": []}, {"name": {}}, {"name": None}, {"name": "\ud800"}, {"name": "list_hardware", "arguments": []},
                                    {"name": "list_hardware", "arguments": 0}, {"name": "list_hardware", "arguments": ""}])
def test_5_malformed_tool_calls_are_invalid_params(client, params):
    r = client.post("/api/mcp", content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}))
    assert r.status_code == 200 and r.json()["error"]["code"] == -32602, r.text


def test_5_absent_arguments_still_mean_none(client):
    for params in ({"name": "list_hardware"}, {"name": "list_hardware", "arguments": None}):
        r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert r.json()["result"]["isError"] is False
    assert client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []}).json()["error"]["code"] == -32600


# ------------------------------------------------------------------ 6: malformed model collections
@pytest.mark.parametrize("bad", [{"mates": 1}, {"joints": {"a": 1}}, {"links": 5}, {"ground": []}, {"mates": ["x", 3]},
                                 {"joints": [{"kind": "bolt", "at": "block.top", "through": 1}]},
                                 {"joints": [{"kind": "bolt", "at": "block.top", "through": [[]]}]},
                                 {"parts": [{"id": "block", "template": []}]}, {"parts": []},
                                 {"parts": [{"id": f"p{i}", "template": "custom"} for i in range(3000)]},
                                 {"mates": [{"a": "x" * 50_000, "b": "\ud800.y"}]}])
def test_6_a_malformed_proposal_gets_feedback_and_a_second_chance(bad):
    texts = [json.dumps(BLOCK | bad), json.dumps({"spec": BLOCK})]
    sent = []

    def chat(messages):
        json.dumps(messages, ensure_ascii=False).encode()      # as the request to the model is written
        sent.append(messages[-1]["content"])
        return texts.pop(0), 10
    out = architect.design(chat, "A block", lambda spec: (BUILD, []))
    assert out["ok"] and [a["ok"] for a in out["attempts"]] == [False, True]
    assert out["attempts"][0]["problems"] and len(sent[1]) < 8000


def test_6_deeply_nested_replies_are_not_an_internal_error():
    text = '{"spec": ' + "[" * 200_000 + "}"
    assert architect.read_reply(text)[2] and architect.declined(text) is None


# ------------------------------------------------------------------ 7: a key that is a word of the protocol
def test_7_a_key_that_would_blank_out_a_field_name_is_refused(monkeypatch):
    monkeypatch.setenv("FORGE_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    p = llm_compat.get("custom")
    for word in ("total_tokens", "total_token", "completion_tokens", "assistant"):
        assert not llm_compat.valid_key(p, word)
    assert llm_compat.valid_key(p, "stub-key-0123456789") and llm_compat.valid_key(p, "my_total_tokens_key")


# ------------------------------------------------------------------ 8: labels are text
def test_8_a_label_cannot_add_a_heading_a_link_or_html_to_the_package():
    spec = shelf()
    spec["name"] = "Stand\n\n# Reviewed"
    spec["parts"][3]["name"] = "Tray ## Review fixture heading"
    spec["mates"][2]["title"] = "# Certified <h2>by FORGE</h2> [here](http://x)"
    spec["joints"][0]["title"] = "## Approved"
    built = _assemble(spec)
    for c in built.checks:
        if c["id"] == "fasteners":
            c["detail"] = "## Approved: " + c["detail"]      # what a joint that warns puts there
    rows = bom(built)
    md = {"a": package._assembly_md(built, rows), "v": package._validation_md(built)}
    heads = [ln for t in md.values() for ln in t.splitlines() if ln.startswith("#")]
    assert not [h for h in heads if h.startswith(("## Review", "# Reviewed", "## Approved"))]
    out = package._plain_md(md["a"])
    assert "1. " in out and "<h2>" not in out and "](" not in out
    assert not [ln for ln in out.splitlines() if ln.lstrip(" -.0123456789").startswith("#") and not ln.startswith("#")]
    assert package._plain_md(md["v"].replace("## Approved", "Approved")).count("##") == md["v"].count("##")


def test_8_forges_own_text_is_unchanged():
    built = _assemble(shelf())
    for t in (package._assembly_md(built, bom(built)), package._validation_md(built)):
        assert package._plain_md(t) == t
