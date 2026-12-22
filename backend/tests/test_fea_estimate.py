"""A first estimate on the coarse mesh (`fea.estimate`, POST /api/fea/estimate): one coarse solve and nothing
after it. It carries no field a result is drawn or stored from, is stored with no version, and no
requirements check, MCP tool, report or export reads it. The expected time sent with it is measured on
this server or absent."""
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from forge import db, fea, worker
from forge.api import app
from forge.engine import DesignError
from forge.routes import fea as route
from forge.spec import default_spec

H = {"X-Forge-Client": "est55555-1111-2222-3333-444444444444"}


@pytest.fixture(scope="module")
def bracket():
    """The default bracket under 5 kg on its suggested set-up: the job as the worker runs it (here, in the main
    thread), asked for the fine mesh, and the plain coarse run it has to agree with."""
    spec = default_spec("bracket")
    g = fea.suggest(spec)
    setup = {"fixtures": g["fixtures"], "quality": "fine",
             "loads": [{"faces": g["load_faces"], "force_n": 49.05, "direction": g["direction"]}]}
    status, data = worker._job("fea_estimate", (spec, setup))
    assert status == "ok", data
    return {"setup": setup, "data": data, "coarse": fea.run_fea(spec, {**setup, "quality": "coarse"})}


def test_the_estimate_is_the_coarse_run_whatever_mesh_is_named(bracket):
    data = bracket["data"]
    for k in ("component", "material", "mesh", "results", "verdict"):
        assert data[k] == bracket["coarse"][k], k
    assert data["verdict"]["text"] == "holds with margin" and data["timing_ms"]["total"] > 0
    assert bracket["setup"]["quality"] == "fine"                  # the caller's set-up is left as it was


def test_an_estimate_has_nothing_a_result_is_drawn_or_stored_from(bracket):
    data = bracket["data"]
    assert set(data) == set(fea.ESTIMATE_KEYS) == {"component", "material", "mesh", "results", "verdict", "timing_ms"}
    assert not {"surface", "deform_scale", "notes", "cases", "envelope"} & set(data)
    assert len(json.dumps(data)) < 5000                           # figures only: a run's surface fields are megabytes


def test_one_coarse_solve_and_none_after_it(monkeypatch):
    """Review R5, 15: the job went on to solve the mesh asked for, and a listener that left on receipt of the
    estimate could not stop that second solve (its one look at the cancel flag came before the flag was set).
    There is no second solve to stop now."""
    calls = []

    def run(spec, setup):
        calls.append(setup.get("quality", "normal"))
        return {**{k: calls[-1] for k in fea.ESTIMATE_KEYS}, "surface": "drawn"}

    monkeypatch.setattr(fea, "run_fea", run)
    for quality in ("fine", "normal", "coarse", None):
        setup = {"fixtures": [1], **({"quality": quality} if quality else {})}
        assert fea.estimate({}, setup) == {k: "coarse" for k in fea.ESTIMATE_KEYS}
    assert calls == ["coarse"] * 4
    calls.clear()
    assert worker._job("fea_estimate", ({}, {"quality": "fine"})) == ("ok", {k: "coarse" for k in fea.ESTIMATE_KEYS})
    assert calls == ["coarse"]


def test_a_coarse_mesh_that_fails_says_so(monkeypatch):
    def run(spec, setup):
        raise DesignError("The mesher couldn't mesh this part for analysis.")

    monkeypatch.setattr(fea, "run_fea", run)
    assert worker._job("fea_estimate", ({}, {}))[0] == "design_error"


# ------------------------------------------------------------------ the route
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(route, "_COARSE_MS", {})
    monkeypatch.setattr(route, "_FINE_RATIOS", type(route._FINE_RATIOS)(maxlen=route._FINE_RATIOS.maxlen))
    with TestClient(app) as c:
        yield c


def _pool(monkeypatch, coarse_ms=4000.0, fine_ms=18000.0):
    """The pool without a solve: what was asked of it, and answers with these job times."""
    asked = []
    real = route.POOL.run

    async def run(kind, *args, **kw):
        if kind not in ("fea", "fea_estimate"):                    # a project's first build
            return await real(kind, *args, **kw)
        asked.append((kind, args[1]["quality"], kw))
        if kind == "fea_estimate":
            return {"verdict": {"text": "holds with margin", "safety_factor": 5.37}, "timing_ms": {"total": coarse_ms}}
        return {"timing_ms": {"total": fine_ms}}

    monkeypatch.setattr(route.POOL, "run", run)

    def stream(*a, **k):                                           # R5, 15: no streamed job with a second solve in it
        raise AssertionError("the estimate is one plain job")

    monkeypatch.setattr(route.POOL, "stream", stream)
    return asked


def _body(**more):
    return {"spec": default_spec("bracket"), "fixtures": [3], "quality": "normal",
            "loads": [{"faces": [7], "force_n": 49.05, "direction": [0, 0, -1]}], **more}


def _est(r):
    assert r.status_code == 200, r.text
    return r.json()


def test_the_route_answers_with_the_estimate_and_stores_nothing(client, monkeypatch):
    p = client.post("/api/projects", json={"template": "bracket"}, headers=H).json()["project"]
    vid = p["head_version_id"]
    asked = _pool(monkeypatch)
    est = _est(client.post("/api/fea/estimate", json=_body(quality="fine", project_id=p["id"], version_id=vid, description="Bolted"), headers=H))
    assert set(est) == {"quality", "data", "expected"}
    assert est["quality"] == "coarse" and est["data"]["verdict"]["safety_factor"] == 5.37
    assert est["expected"] is None                                 # no fine check has been timed here: no figure is made up
    assert db.latest_fea_run(vid) is None
    assert [(k, kw) for k, _, kw in asked] == [("fea_estimate", {"timeout": worker.FEA_TIMEOUT_S})]   # one long job, one run's limit


def test_the_expected_time_is_this_servers_own_measurement(client, monkeypatch):
    _pool(monkeypatch, coarse_ms=4000, fine_ms=18000)
    assert _est(client.post("/api/fea/estimate", json=_body(), headers=H))["expected"] is None
    assert client.post("/api/fea", json=_body(quality="normal"), headers=H).status_code == 200
    assert not route._FINE_RATIOS                                   # a normal-mesh run says nothing about the fine one
    assert client.post("/api/fea", json=_body(quality="fine"), headers=H).status_code == 200
    assert list(route._FINE_RATIOS) == [4.5]                        # 18 s of fine check after 4 s of coarse estimate
    _pool(monkeypatch, coarse_ms=10000)                             # another part, a slower moment
    other = {**default_spec("bracket"), "params": {**default_spec("bracket")["params"], "thickness": 6}}
    again = _est(client.post("/api/fea/estimate", json=_body(spec=other), headers=H))
    assert again["expected"] == {"fine_s": 45.0, "runs": 1}        # its own coarse time × the measured ratio


def test_only_a_fine_run_of_the_same_part_and_set_up_is_paired(client, monkeypatch):
    _pool(monkeypatch)
    client.post("/api/fea/estimate", json=_body(), headers=H)
    moved = _body(quality="fine")
    moved["loads"][0]["force_n"] = 60
    assert client.post("/api/fea", json=moved, headers=H).status_code == 200
    thicker = {**default_spec("bracket"), "params": {**default_spec("bracket")["params"], "thickness": 6}}
    assert client.post("/api/fea", json=_body(quality="fine", spec=thicker), headers=H).status_code == 200
    assert not route._FINE_RATIOS
    monkeypatch.setattr(route, "_PAIR_WITHIN_S", -1.0)             # the estimate is from too long ago
    assert client.post("/api/fea", json=_body(quality="fine"), headers=H).status_code == 200
    assert not route._FINE_RATIOS and not route._COARSE_MS
    renamed = {**default_spec("bracket"), "name": "Shelf bracket"}  # a name changes nothing an analysis measures
    monkeypatch.setattr(route, "_PAIR_WITHIN_S", 600.0)
    client.post("/api/fea/estimate", json=_body(), headers=H)
    assert client.post("/api/fea", json=_body(quality="fine", spec=renamed), headers=H).status_code == 200
    assert list(route._FINE_RATIOS) == [4.5]


def test_the_memory_of_timings_is_bounded(client, monkeypatch):
    for k in range(80):
        route._estimate_timed({"template": "bracket", "params": {"k": k}}, {"quality": "normal"}, 1000.0)
    assert len(route._COARSE_MS) == 64
    for k in range(20):
        route._FINE_RATIOS.append(float(k))
    assert len(route._FINE_RATIOS) == 9 and route._estimate_timed({}, {}, 2000.0) == {"fine_s": 30.0, "runs": 9}   # the median, 15


def test_a_bad_request_is_refused_before_any_job(client, monkeypatch):
    asked = _pool(monkeypatch)
    assert client.post("/api/fea/estimate", json=_body(quality="finest"), headers=H).status_code == 422
    bad = _body()
    bad["loads"][0]["direction"] = "sideways"
    assert client.post("/api/fea/estimate", json=bad, headers=H).status_code == 422
    assert asked == []


def test_nothing_that_grades_stores_or_exports_reads_an_estimate():
    """Requirements checks, the MCP tools, reports, exports and the systems code call `run_fea` (or the pool's
    "fea" job) themselves. The estimate job is named in three files: where it is made, the worker's job table
    and the one route that answers with it."""
    root = pathlib.Path(fea.__file__).parent
    named = {p.relative_to(root).as_posix() for p in root.rglob("*.py")
             if any(w in p.read_text() for w in ("fea.estimate(", "fea_estimate", "ESTIMATE_KEYS"))}
    assert named == {"fea.py", "worker.py", "routes/fea.py"}
    assert "add_fea_run" not in route.fea_estimate.__code__.co_names
