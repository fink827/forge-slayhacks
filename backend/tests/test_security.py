"""Hardening of the public deployment and the desktop app (security audit, 2026-12-03): request
size limit, host-name allow-list (DNS rebinding), required workspace id, one MCP tool call per
request, and the rate-limit table's cleanup. No CAD is built here: every request is refused or
cheap, so the tests are fast and platform-independent."""
import pytest
from fastapi.testclient import TestClient

from forge import api
from forge.routes import common

A = {"X-Forge-Client": "aaaaaaaa-1111-2222-3333-444444444444"}


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


def test_oversized_body_is_refused_before_it_is_read(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_BODY", 1000)
    r = client.post("/api/validate", content=b"{" + b" " * 2000 + b"}", headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and "larger than" in r.json()["error"]
    # a body under the limit goes through as before
    assert client.post("/api/validate", json={"spec": {}}).status_code == 200


def test_default_body_limit_admits_the_largest_step_import():
    # the STEP import accepts 17 000 000 characters of base64 (routes/parts.py): the limit must leave room
    assert api.MAX_BODY >= 17_500_000


def test_malformed_content_length_is_refused(client):
    r = client.post("/api/validate", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": "-5"})
    assert r.status_code == 400


def test_host_allow_list(client, monkeypatch):
    # off by default (the website): any host name
    assert client.get("/api/materials", headers={"Host": "rebind.attacker.example"}).status_code == 200
    monkeypatch.setattr(api, "ALLOWED_HOSTS", {"127.0.0.1", "localhost", "::1"})
    assert client.get("/api/materials", headers={"Host": "rebind.attacker.example:47800"}).status_code == 421
    assert client.get("/api/materials", headers={"Host": "127.0.0.1.attacker.example"}).status_code == 421
    for ok in ("127.0.0.1:47800", "localhost:47800", "[::1]:47800", "LOCALHOST", "127.0.0.1"):
        assert client.get("/api/materials", headers={"Host": ok}).status_code == 200, ok


def test_public_server_requires_a_workspace_id(client, monkeypatch):
    assert client.get("/api/projects").status_code == 200  # development default: the shared 'local' space
    monkeypatch.setattr(common, "REQUIRE_WORKSPACE", True)
    r = client.get("/api/projects")
    assert r.status_code == 400 and "workspace" in r.json()["detail"].lower()
    assert client.get("/api/projects", headers=A).status_code == 200
    # stateless endpoints (the MCP endpoint, health, the catalogue) don't need one
    assert client.get("/api/templates").status_code == 200


def test_desktop_single_workspace_never_requires_the_header(client, monkeypatch):
    monkeypatch.setattr(common, "REQUIRE_WORKSPACE", False)
    monkeypatch.setattr(common, "SINGLE_WORKSPACE", True)
    assert client.get("/api/projects").status_code == 200


def test_mcp_batch_carries_at_most_one_tool_call(client):
    call = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "list_part_types", "arguments": {}}}
    r = client.post("/api/mcp", json=[{**call, "id": 1}, {**call, "id": 2}])
    assert r.status_code == 400 and "one tools/call" in r.json()["error"]["message"]
    # one tool call plus cheap messages is still a valid batch
    ok = client.post("/api/mcp", json=[{**call, "id": 1}, {"jsonrpc": "2.0", "id": 2, "method": "ping"}])
    assert ok.status_code == 200 and len(ok.json()) == 2


def test_rate_limit_table_forgets_idle_clients(monkeypatch):
    monkeypatch.setattr(api, "_hits", type(api._hits)(api._hits.default_factory))
    api._hits[("cad", "198.51.100.1")].append(0.0)      # idle for a long time
    api._hits[("cad", "198.51.100.2")].append(1000.0)   # active a moment ago
    api._prune_hits(1030.0)
    assert list(api._hits) == [("cad", "198.51.100.2")]


def test_one_address_cannot_hold_more_than_a_few_requests_in_progress(monkeypatch):
    """The per-minute limit does not bound how many slow requests one address has running at once
    (review, 2026-12-05). The cap counts a request until its response has ended, per address, and
    does not count thumbnails."""
    import asyncio

    from forge import api

    assert api._counts_inflight("POST", "/api/mcp") and api._counts_inflight("GET", "/api/share/t/part.step")
    assert not api._counts_inflight("GET", "/api/projects/p/thumbnail") and not api._counts_inflight("GET", "/api/health")
    monkeypatch.setattr(api, "MAX_INFLIGHT", 2)
    monkeypatch.setitem(api._RATE, "cad", 120)
    monkeypatch.setattr(api, "_inflight", type(api._inflight)(int))
    started, release, statuses = [], asyncio.Event(), []

    async def slow_app(scope, receive, send):
        started.append(scope["client"][0])
        await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    cap = api.InFlightCap(slow_app)

    def scope(ip, path="/api/mcp", method="POST"):
        return {"type": "http", "method": method, "path": path, "headers": [], "client": (ip, 1), "query_string": b""}

    async def call(ip, **kw):
        async def send(msg):
            if msg["type"] == "http.response.start":
                statuses.append((ip, msg["status"]))
        await cap(scope(ip, **kw), None, send)

    async def go():
        monkeypatch.setattr(api, "TRUSTED_PROXIES", 0)
        first = [asyncio.create_task(call("203.0.113.1")) for _ in range(2)]
        await asyncio.sleep(0.05)
        await call("203.0.113.1")                       # a third at once: refused, never reaches the app
        assert statuses == [("203.0.113.1", 429)] and len(started) == 2
        other = asyncio.create_task(call("203.0.113.2"))  # another address is not affected
        thumb = asyncio.create_task(call("203.0.113.1", path="/api/projects/p/thumbnail", method="GET"))
        await asyncio.sleep(0.05)
        assert len(started) == 4 and api._inflight == {"203.0.113.1": 2, "203.0.113.2": 1}
        release.set()
        await asyncio.gather(*first, other, thumb)
        assert api._inflight == {}                       # every one is given back
        await call("203.0.113.1")                       # and the address may go on
        assert statuses[-1] == ("203.0.113.1", 200)

    asyncio.run(go())
