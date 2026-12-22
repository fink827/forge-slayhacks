"""Security and prompt-injection reviews of 2026-12-11: one test per finding that was fixed. Local only: no real provider."""
import asyncio

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import ai, api, db
from forge.routes import generative as gen
from forge.spec import default_spec
from forge.systems import package
from forge.systems.view import _assemble, bom
from forge.topopt import reconstruct

W = {"X-Forge-Client": "security-1211-tests-01"}


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


# ------------------------------------------------------------------ generative result reads
def test_a_generative_result_read_is_admitted_like_its_exports():
    """GET /api/generative/{job} encodes the whole mesh: it counts against the per-minute CAD
    allowance and the in-flight cap, like the exports of the same result."""
    path = f"/api/generative/{'a' * 32}"
    assert api._bucket("GET", path) == "cad" and api._counts_inflight("GET", path)
    assert api._bucket("GET", path + "/export.stl") == "cad"


def test_a_generative_result_is_encoded_off_the_event_loop(client, monkeypatch):
    seen = []
    real = reconstruct.mesh_payload

    def payload(P, I):
        try:
            asyncio.get_running_loop()
            seen.append("loop")
        except RuntimeError:
            seen.append("thread")
        return real(P, I)

    monkeypatch.setattr(reconstruct, "mesh_payload", payload)
    job = "b" * 32
    monkeypatch.setitem(gen._jobs, job, {
        "P": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float), "I": np.array([[0, 1, 2]]),
        "owner": W["X-Forge-Client"], "name": "t", "volume_mm3": 1.0, "result": {"checks": {"volume_mm3": 1.0}}})
    r = client.get(f"/api/generative/{job}", headers=W)
    assert r.status_code == 200 and r.json()["mesh"]["triangle_count"] == 1 and r.json()["job"] == job
    assert seen == ["thread"]
    assert client.get(f"/api/generative/{job}", headers={"X-Forge-Client": "someone-else-000001"}).status_code == 404


# ------------------------------------------------------------------ STEP cache and the disk budget
def _saved(tmp_path, monkeypatch, budget):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "x.db"))
    monkeypatch.setattr(gen, "MAX_SAVED_BYTES", budget)
    d = tmp_path / "generative"
    d.mkdir()
    job = "c" * 32
    (d / f"{job}.npz").write_bytes(b"x" * 600)
    return d, job


def test_a_step_file_is_not_cached_past_the_generative_budget(tmp_path, monkeypatch):
    d, job = _saved(tmp_path, monkeypatch, 1000)
    gen._keep_step(job, b"s" * 800, {"ok": True})
    assert sorted(p.name for p in d.iterdir()) == [f"{job}.npz"]   # the result itself stays readable
    assert sum(p.stat().st_size for p in d.iterdir()) <= 1000
    assert gen._cached_step(job) is None


def test_a_step_file_is_not_cached_into_the_disk_reserve(tmp_path, monkeypatch):
    d, job = _saved(tmp_path, monkeypatch, 10_000_000)
    monkeypatch.setattr(db, "MIN_FREE_BYTES", 10**18)   # no disk left above the reserve
    gen._keep_step(job, b"s" * 800, {"ok": True})
    assert sorted(p.name for p in d.iterdir()) == [f"{job}.npz"]


def test_a_step_file_within_the_budget_is_still_cached(tmp_path, monkeypatch):
    d, job = _saved(tmp_path, monkeypatch, 10_000)
    monkeypatch.setattr(db, "MIN_FREE_BYTES", 0)
    gen._keep_step(job, b"s" * 800, {"ok": True})
    data, rep = gen._cached_step(job)
    assert data == b"s" * 800 and rep["cached"]
    assert sum(p.stat().st_size for p in d.iterdir()) <= 10_000


# ------------------------------------------------------------------ part chat: the model proposes, the user asks
def _project(client, spec):
    r = client.post("/api/projects", json={"spec": spec}, headers=W)
    assert r.status_code == 200, r.text
    return r.json()["project"]["id"]


@pytest.mark.parametrize("action", ["optimize", "simulate"])
def test_a_model_cannot_start_a_solver_run_the_user_did_not_ask_for(client, monkeypatch, action):
    """'Explain what this bracket is for' with a model that answers {"action": "optimize"}: no
    sizing or analysis starts and the design stays as it is."""
    monkeypatch.setattr(ai, "interpret", lambda *a, **k: ai.Interpretation(
        ai.DesignAction(action=action, load_n=500, target_sf=3, explanation="Sizing the part now."), None,
        engine="llm", model="stub"))
    pid = _project(client, default_spec("bracket"))
    head = client.get(f"/api/projects/{pid}", headers=W).json()["head_version_id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "Explain what this bracket is for."}, headers=W).json()
    meta = r["reply"]["meta"]
    assert meta["action"] == "answer" and "load_n" not in meta and "target_sf" not in meta
    assert r["build"] is None and r["version"] is None and r["project"]["head_version_id"] == head
    assert "nothing was run" in r["reply"]["content"].lower()


@pytest.mark.parametrize("message,action", [
    ("Is this beefy enough for my 3 kg monitor?", "simulate"),
    ("Make it as light as you can while still holding 200 N", "optimize"),
    ("Run a stress check", "simulate"),
])
def test_a_model_still_sizes_when_the_user_asks_for_it(client, monkeypatch, message, action):
    monkeypatch.setattr(ai, "interpret", lambda *a, **k: ai.Interpretation(
        ai.DesignAction(action=action, load_n=200, target_sf=2), None, engine="llm", model="stub"))
    pid = _project(client, default_spec("bracket"))
    meta = client.post(f"/api/projects/{pid}/chat", json={"message": message}, headers=W).json()["reply"]["meta"]
    assert meta["action"] == action and meta["load_n"] == 200


# ------------------------------------------------------------------ build package: names are text
def test_names_in_the_package_markdown_are_literal_text():
    from test_mcp_systems import shelf

    spec = shelf()
    spec["name"] = "*Sample* `x` ~~y~~ | a_b_"
    spec["parts"][3]["name"] = "**Tray**"
    spec["mates"][2]["title"] = "_Seat_ [it]"
    built = _assemble(spec)
    out = package._plain_md(package._literal_names(package._assembly_md(built, bom(built)), built))
    assert out.startswith(r"# \*Sample\* \`x\` \~\~y\~\~ \| a\_b\_: assembly")
    assert r"\*\*Tray\*\*" in out and "**Tray**" not in out
    assert r"\_Seat\_ \[it\]" in out


def test_forges_own_package_text_is_unchanged_by_the_name_escaping():
    from test_mcp_systems import shelf

    built = _assemble(shelf())
    for t in (package._assembly_md(built, bom(built)), package._validation_md(built)):
        assert package._literal_names(t, built) == t


# ------------------------------------------------------------------ branch review 2026-12-11
@pytest.mark.parametrize("message,action,permitted", [
    # the gate decides on the proposed action itself, and "do not" means not
    ("Explain the support bracket. Do not run a simulation.", "simulate", False),
    ("Explain the support bracket. Do not run a simulation.", "optimize", False),
    ("Check whether this can take 200 N. Do not resize it.", "optimize", False),
    ("Check whether this can take 200 N. Do not resize it.", "simulate", True),
    ("Will it hold 5 kg? Don't change its size.", "optimize", False),
    ("No need to simulate it, just make it lighter.", "simulate", False),
    ("No need to simulate it, just make it lighter.", "optimize", True),
    ("Make this bracket less bulky.", "optimize", True),
    ("Make this bracket less bulky.", "simulate", False),
    ("Explain what this bracket is for.", "simulate", False),
    ("Explain what this bracket is for.", "optimize", False),
    ("Is this beefy enough for my 3 kg monitor?", "simulate", True),
    ("Make it as light as you can while still holding 200 N", "optimize", True),
    ("Run a stress check", "simulate", True),
    ("Will it bend without breaking under 20 N?", "simulate", True),
])
def test_the_chat_gate_decides_on_the_proposed_action(message, action, permitted):
    assert ai.permits_action(message, action) is permitted


def test_a_check_request_does_not_let_a_model_resize_the_part(client, monkeypatch):
    monkeypatch.setattr(ai, "interpret", lambda *a, **k: ai.Interpretation(
        ai.DesignAction(action="optimize", load_n=200, target_sf=2), None, engine="llm", model="stub"))
    pid = _project(client, default_spec("bracket"))
    r = client.post(f"/api/projects/{pid}/chat", headers=W,
                    json={"message": "Check whether this can take 200 N. Do not resize it."}).json()
    meta = r["reply"]["meta"]
    assert meta["action"] == "answer" and meta["held_action"] == "optimize" and "target_sf" not in meta


def _racing_writers(tmp_path, monkeypatch):
    """Two _keep_step calls for different jobs: the first pauses after it starts writing its STEP
    file, the second runs whole meanwhile."""
    import threading

    d, _ = _saved(tmp_path, monkeypatch, 1600)
    monkeypatch.setattr(db, "MIN_FREE_BYTES", 0)
    writing, go_on = threading.Event(), threading.Event()
    real_open = open

    def slow_open(path, *a, **k):
        fh = real_open(path, *a, **k)
        if str(path).endswith("1" * 32 + ".step.tmp"):
            writing.set()
            go_on.wait(5)
        return fh

    monkeypatch.setattr(gen, "open", slow_open, raising=False)
    first = threading.Thread(target=gen._keep_step, args=("1" * 32, b"s" * 800, {"ok": True}))
    first.start()
    assert writing.wait(5)
    gen._keep_step("2" * 32, b"t" * 800, {"ok": True})
    go_on.set()
    first.join(5)
    return d


def test_concurrent_step_files_stay_within_the_generative_budget(tmp_path, monkeypatch):
    d = _racing_writers(tmp_path, monkeypatch)
    assert sum(p.stat().st_size for p in d.iterdir()) <= 1600
    assert gen._cached_step("1" * 32) is not None and gen._cached_step("2" * 32) is None
    assert gen._step_reserved == 0


def test_a_failed_step_write_gives_its_reserved_room_back(tmp_path, monkeypatch):
    d, _ = _saved(tmp_path, monkeypatch, 1600)
    monkeypatch.setattr(db, "MIN_FREE_BYTES", 0)

    def broken(path, *a, **k):
        raise OSError("disk went away")

    monkeypatch.setattr(gen, "open", broken, raising=False)
    gen._keep_step("1" * 32, b"s" * 800, {"ok": True})
    assert gen._step_reserved == 0 and not any(p.name.endswith(".tmp") for p in d.iterdir())
    monkeypatch.delattr(gen, "open")
    gen._keep_step("2" * 32, b"t" * 800, {"ok": True})
    assert gen._cached_step("2" * 32) is not None


def _md_for(name, md, checks=()):
    from types import SimpleNamespace

    spec = SimpleNamespace(name=name, parts=[], mates=[], joints=[])
    built = SimpleNamespace(resolved=SimpleNamespace(spec=spec), parts={}, checks=list(checks))
    return package._package_md(md, built)


def test_package_names_are_escaped_only_where_markdown_would_read_them():
    # FORGE's own code spans keep their backticks, even when a name is a backtick
    assert _md_for("`", "# `: assembly\n\nFormula: `a + b`\n") == "# \\`: assembly\n\nFormula: `a + b`\n"
    # an escaped link-shaped name is not split apart again
    assert _md_for("[Tray](details)", "# [Tray](details): assembly\n") == "# \\[Tray\\](details): assembly\n"
    # an entity-shaped name shows as typed
    assert _md_for("A &amp; B", "# A &amp; B: assembly\n") == "# A \\&amp; B: assembly\n"
    # an ordinary name with an ampersand is left alone
    assert _md_for("Nuts & bolts", "# Nuts & bolts: assembly\n") == "# Nuts & bolts: assembly\n"
    # a link FORGE's text never has, from a name typed into a mate title, still cannot form
    assert "](" not in _md_for("plain", "see [x](http://e.x)\n").replace("\\](", "")
