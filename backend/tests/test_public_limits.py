"""Limits that keep the public server up unattended (independent audits, 2026-12-08): every route
that uses a CAD worker is rate-limited, storage has a byte budget, a time-out stops one job only,
a report carries only its own design's analysis, and logs don't hold share tokens."""
import asyncio
import inspect
import json
import logging
import os
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from forge import api, db, worker
from forge.routes import common, generative, mcp
from forge.spec import default_spec

W = {"X-Forge-Client": "public-limits-tests-01"}


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


def project(client, spec=None) -> tuple[str, str]:
    r = client.post("/api/projects", json={"spec": spec or default_spec("bracket")}, headers=W)
    assert r.status_code == 200, r.text
    return r.json()["project"]["id"], r.json()["project"]["head_version_id"]


# ------------------------------------------------------------------ requests
def test_systems_requests_that_build_are_limited():
    for method, path in (("GET", "/api/systems/saved/abc"), ("PUT", "/api/systems/saved/abc"),
                         ("GET", "/api/systems/share/tok"), ("GET", "/api/systems/share/tok/package.zip"),
                         ("PUT", "/api/projects/p/requirements"), ("PATCH", "/api/projects/p"), ("DELETE", "/api/projects/p")):
        assert api._bucket(method, path) == "cad" and api._counts_inflight(method, path), (method, path)
    for path in ("/api/systems/saved", "/api/systems/library", "/api/systems/examples", "/api/projects/p", "/api/health"):
        assert api._bucket("GET", path) is None, path


def test_every_route_that_uses_a_worker_is_limited():
    """Read from the handlers themselves, so a new route that submits a job can't be forgotten."""
    uses = ("POOL", "_build(", "check_version(", "_export_response(", "_thumbnail(", "check_project(")
    checked = 0

    def walk(routes):
        for r in routes:
            if hasattr(r, "endpoint") and getattr(r, "methods", None):
                yield r
            inner = getattr(r, "original_router", None) or getattr(r, "router", None)
            if inner is not None:
                yield from walk(inner.routes)

    for r in walk(api.app.routes):
        if r.endpoint.__name__ == "health" or not any(u in inspect.getsource(r.endpoint) for u in uses):
            continue
        path = r.path.replace("{", "").replace("}", "").replace(":path", "")
        for m in r.methods:
            assert api._bucket(m, path), (m, r.path)
            checked += 1
    assert checked > 25


def test_a_chunked_body_is_counted(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_BODY", 1000)

    def chunks():
        yield b'{"spec": {"a": "'
        for _ in range(50):
            yield b"x" * 100
        yield b'"}}'

    r = client.post("/api/validate", content=chunks(), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_generative_overrides_stay_inside_the_offered_presets(client, monkeypatch):
    monkeypatch.setattr(generative, "RESOLUTIONS", ("draft", "fast"))
    s = default_spec("bracket")
    base = {"spec": s, "fixtures": [0], "loads": [{"faces": [1], "force_n": 5}], "resolution": "draft"}
    for over in ({"voxels": 30_001}, {"max_iter": 106}):
        r = client.post("/api/generative/stream", json={**base, **over}, headers=W)
        assert r.status_code == 422 and "this server" in r.json()["error"]


# ------------------------------------------------------------------ storage
def test_a_full_database_refuses_saves_and_keeps_reads(client, monkeypatch):
    pid, vid = project(client)
    used = db.usage()["bytes"]
    monkeypatch.setattr(db, "MAX_BYTES", used)  # full
    for method, url, body in (("POST", "/api/projects", {"template": "bracket"}),
                              ("POST", f"/api/projects/{pid}/notes", {"content": "x"}),
                              ("POST", f"/api/projects/{pid}/versions", {"spec": default_spec("bracket")}),
                              ("POST", "/api/components", {"name": "c", "spec": default_spec("bracket")}),
                              ("POST", f"/api/projects/{pid}/chat", {"message": "a wheel"}),
                              ("POST", "/api/systems/saved", {"spec": {}})):
        r = client.request(method, url, json=body, headers=W)
        assert r.status_code == 507 and "storage is full" in r.json()["error"], (url, r.text)
    assert client.get(f"/api/projects/{pid}", headers=W).status_code == 200
    assert client.post("/api/thumbnail", json={"spec": default_spec("wheel")}).status_code == 200
    h = client.get("/api/health").json()
    assert h["storage"]["full"] is True and h["status"] == "degraded" and h["cad"] == "ok"
    assert client.delete(f"/api/projects/{pid}", headers=W).status_code == 200  # deleting still works


def test_sqlite_itself_stops_at_the_budget(tmp_path, monkeypatch):
    """The backstop under the early check: whatever writes, the file can't outgrow the budget."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "small.db"))
    monkeypatch.setattr(db, "MAX_BYTES", 400_000)
    db.init()
    p = db.create_project("x")
    with pytest.raises(sqlite3.OperationalError, match="full"):
        for _ in range(100):
            db.add_message(p["id"], "user", "x" * 50_000)
    assert os.path.getsize(db.DB_PATH) <= 400_000 and db.get_project(p["id"])


def test_low_disk_space_counts_as_full(monkeypatch):
    monkeypatch.setattr(db, "MIN_FREE_BYTES", 10 ** 18)
    with pytest.raises(db.StorageFull):
        db.require_room()


def test_one_project_and_one_spec_are_bounded(client, monkeypatch):
    pid, _ = project(client)
    junk = {"template": "custom", "features": [{"op": "hole", "diameter": 3, "note": "x" * 300_000}]}
    r = client.post(f"/api/projects/{pid}/versions", json={"spec": junk}, headers=W)
    assert r.status_code == 422 and "too large" in r.json()["error"]
    monkeypatch.setattr(db, "MAX_PROJECT_BYTES", 100)
    r = client.post(f"/api/projects/{pid}/notes", json={"content": "x"}, headers=W)
    assert r.status_code == 507 and "project" in r.json()["error"]


def test_thumbnails_are_a_bounded_cache(monkeypatch):
    monkeypatch.setattr(db, "MAX_THUMBNAILS", 3)
    for i in range(6):
        db.put_thumbnail(f"limit-test-{i}", "<svg/>")
    assert db.get_thumbnail("limit-test-5") and not db.get_thumbnail("limit-test-0")
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM thumbnails").fetchone()[0] == 3


def test_mcp_saves_do_not_evict_recent_links(client, monkeypatch):
    """One caller could push every other assistant's share link out of the pool of 500."""
    def save():
        r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                          "params": {"name": "save_design", "arguments": {"spec": default_spec("bracket")}}})
        return json.loads(r.json()["result"]["content"][0]["text"])

    monkeypatch.setattr(mcp, "MAX_DESIGNS", 1)
    first = save()
    token = first["view_url"].rsplit("/", 1)[1]
    assert save()["ok"] and client.get(f"/api/share/{token}").status_code == 200  # recent: kept past the cap
    with db.conn() as c:
        c.execute("UPDATE projects SET created_at = created_at - 100 * 86400 WHERE id = "
                  "(SELECT project_id FROM shares WHERE token = ?)", (token,))
    assert save()["ok"] and client.get(f"/api/share/{token}").status_code == 404  # old and over the cap: gone
    monkeypatch.setattr(mcp, "MAX_RECENT_DESIGNS", 1)
    full = save()
    assert full["ok"] is False and "full" in full["error"]
    # a browser workspace can't take the prefix the pruning looks for
    assert client.get("/api/projects", headers={"X-Forge-Client": "mcp-aaaaaaaaaaaaaaaa"}).status_code == 400


def test_generative_leftovers_are_swept(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "x.db"))
    d = tmp_path / "generative"
    d.mkdir()
    old = time.time() - 7200
    for name in (".a.tmp", "b.step.tmp", "orphan.step", "orphan.step.json", "kept.npz", "kept.step", "big.npz"):
        (d / name).write_bytes(b"x" * 1000)
        os.utime(d / name, (old, old))
    os.utime(d / "big.npz", (old - 10, old - 10))
    (d / ".now.tmp").write_bytes(b"x")  # being written
    monkeypatch.setattr(generative, "MAX_SAVED_BYTES", 2500)
    generative._sweep(str(d))
    assert sorted(p.name for p in d.iterdir()) == [".now.tmp", "kept.npz", "kept.step"]


# ------------------------------------------------------------------ the analysis in a report
def test_an_analysis_is_stored_only_with_the_design_it_analysed(client, monkeypatch):
    spec = default_spec("bracket")
    pid, vid = project(client, spec)
    res = {"component": "c", "material": "m", "mesh": {}, "notes": [], "results": {"safety_factor_p99": 9.0}, "verdict": {}}
    real = worker.POOL.run

    async def run(kind, *a, **k):
        return res if kind == "fea" else await real(kind, *a, **k)

    monkeypatch.setattr(worker.POOL, "run", run)
    thicker = {**spec, "params": {**spec["params"], "thickness": spec["params"]["thickness"] + 2}}
    body = {"fixtures": [0], "loads": [{"faces": [1], "force_n": 5}], "project_id": pid, "version_id": vid}
    assert client.post("/api/fea", json={**body, "spec": thicker}, headers=W).status_code == 200
    assert db.latest_fea_run(vid) is None
    assert client.post("/api/fea", json={**body, "spec": {**spec, "name": "Renamed"}}, headers=W).status_code == 200
    assert db.latest_fea_run(vid)["spec_hash"]


# ------------------------------------------------------------------ the worker pool
def _pids(pool) -> set[int]:
    return {p for ex in pool._slots if ex is not None for p in (ex._processes or {})}


def test_a_timeout_stops_only_its_own_worker():
    pool = worker.CadPool(2)
    pool.warm()
    before = _pids(pool)

    async def go():
        good = asyncio.create_task(pool.run("build", default_spec("gear_pair"), timeout=120))
        await asyncio.sleep(0.05)
        with pytest.raises(worker.CadTimeout):
            await pool.run("build", default_spec("gear_pair"), timeout=0.01)
        return await good

    try:
        assert asyncio.run(go())["analysis"]
        assert len(before & _pids(pool)) == 1  # the other worker is the same process as before
    finally:
        pool.shutdown()


def test_a_killed_worker_leaves_no_scratch_files():
    pool = worker.CadPool(1)
    pool.warm()
    scratch = pool._slots[0].scratch
    assert os.path.isdir(scratch)
    pool.shutdown()
    assert not os.path.exists(scratch)


def test_health_reports_a_pool_where_nothing_finishes(client, monkeypatch):
    monkeypatch.setattr(worker.POOL, "_running", worker.POOL.workers)
    assert client.get("/api/health").json()["cad"] == "ok"  # busy is not broken
    monkeypatch.setattr(worker.POOL, "_moved", time.monotonic() - 5000)
    h = client.get("/api/health").json()
    assert h["status"] == "degraded" and "error" in h["cad"]


def test_container_check_restarts_only_for_a_dead_backend(tmp_path):
    from forge import healthcheck as hc

    f = str(tmp_path / "n")
    ok = {"status": "ok", "cad": "ok", "db": "ok"}
    assert hc.judge(ok) == (True, True)
    assert hc.judge({**ok, "status": "degraded", "db": "error: readonly"}) == (False, True)  # a restart won't cure it
    assert hc.judge({**ok, "status": "degraded", "cad": "error: x"}) == (False, False)
    assert hc.judge(None) == (False, False)
    assert [hc.count(f, alive=False, limit=3) for _ in range(3)] == [False, False, True]
    assert hc.count(f, alive=False, limit=3) is False  # starts over after a restart
    hc.count(f, alive=True, limit=3)
    assert [hc.count(f, alive=False, limit=3) for _ in range(2)] == [False, False]


# ------------------------------------------------------------------ streams and logs
def test_a_silent_stream_sends_heartbeats_and_closes_its_source(monkeypatch):
    monkeypatch.setattr(common, "HEARTBEAT_S", 0.05)
    closed = []

    async def slow():
        try:
            yield {"n": 1}
            await asyncio.sleep(0.2)
            yield {"n": 2}
            await asyncio.sleep(30)
        finally:
            closed.append(True)

    async def go():
        it = common.ndjson(slow()).body_iterator
        got = []
        async for line in it:
            got.append(line)
            if '"n": 2' in line:
                break
        await it.aclose()
        await asyncio.sleep(0.05)
        return got

    got = asyncio.run(go())
    assert [json.loads(x) for x in got if x.strip()] == [{"n": 1}, {"n": 2}] and "\n" in got
    assert closed == [True]


def test_access_log_lines_do_not_hold_share_tokens():
    f = api.HideTokens()
    for path, want in (("/api/share/SECRETtoken123456/part.step?x=1", "/api/share/…/part.step"),
                       ("/api/systems/share/SECRETtoken123456", "/api/systems/share/…"),
                       ("/api/generative/0123456789abcdef0123456789abcdef/export.stl", "/api/generative/…/export.stl"),
                       ("/api/systems/table/SECRETid0123456789abcdef/SECRET-Prosthetic.usdz", "/api/systems/table/…/….usdz"),
                       ("/api/systems/share/SECRETtoken123456/SECRET-Prosthetic.glb", "/api/systems/share/…/….glb"),
                       ("/api/systems/table/example/gripper/FORGE-gripper.usdz", "/api/systems/table/example/gripper/FORGE-gripper.usdz"),
                       ("/api/systems/table/link", "/api/systems/table/link"),
                       ("/api/health", "/api/health")):
        rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4:5", "GET", path, "1.1", 200), None)
        assert f.filter(rec) and want in rec.getMessage() and "SECRET" not in rec.getMessage()


def test_bom_cells_are_text_not_formulas():
    from forge.report import csv_cell

    for bad in ("=1+1", "+1", "-1+2", "@SUM(A1)", " =1", "\t=1"):
        assert csv_cell(bad) == "'" + bad
    assert csv_cell("Plate 3") == "Plate 3" and csv_cell(-1.5) == -1.5


def test_the_mesher_stops_when_its_worker_is_killed():
    """gmsh runs in a helper process whose time limit the CAD worker keeps. A killed worker can't."""
    import subprocess
    import sys

    from forge import topopt

    d = os.path.dirname(os.path.abspath(topopt.__file__))
    helper = f"import sys, time; sys.path.insert(0, {d!r}); import _gmsh_worker as g; g._end_with_parent(); print('up', flush=True); time.sleep(60)"
    middle = f"import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', {helper!r}]); print(p.pid, flush=True); time.sleep(60)"
    m = subprocess.Popen([sys.executable, "-c", middle], stdout=subprocess.PIPE, text=True)
    lines = [m.stdout.readline().strip(), m.stdout.readline().strip()]
    pid = int(next(x for x in lines if x != "up"))
    m.kill()
    m.wait()
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(pid, 9)
    pytest.fail("the helper outlived its worker")
