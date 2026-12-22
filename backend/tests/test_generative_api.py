"""The generative-design pipeline and its HTTP API: a streamed run on a tiny grid, mesh
downloads that are re-read before delivery, refusals of ill-posed requests, the one-run-per-
workspace guard and cancellation."""
import base64
import json
import threading

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.engine import build_components, is_watertight, mesh_signed_volume
from forge.routes import generative as gen
from forge.spec import default_spec
from forge.topopt import pipeline
from forge.topopt.reconstruct import read_threemf
from forge.worker import _job


def beam():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=12, height=24)
    s["features"] = []
    s["material"] = "pla"
    s["name"] = "Test beam"
    _, (c, *_) = build_components(s)
    fix = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x + 30) < 1e-6]
    tip = [i for i, f in enumerate(c.shape.Faces()) if abs(f.Center().x - 30) < 1e-6]
    return s, fix, tip


def body(**over):
    s, fix, tip = beam()
    b = {"spec": s, "fixtures": fix, "loads": [{"faces": tip, "force_n": 30, "direction": [0, 0, -1]}],
         "target_fraction": 0.5, "voxels": 2500, "max_iter": 14, "verify_quality": "coarse"}
    b.update(over)
    return b


HEADERS = {"X-Forge-Client": "generative-test-workspace-0001"}


@pytest.fixture(scope="module")
def run():
    with TestClient(app) as client:
        with client.stream("POST", "/api/generative/stream", json=body(), headers=HEADERS) as res:
            assert res.status_code == 200 and res.headers["content-type"].startswith("application/x-ndjson")
            events = [json.loads(line) for line in res.iter_lines() if line]
        yield client, events


def test_stream_reports_phases_iterations_shapes_then_the_result(run):
    _, events = run
    kinds = [e["type"] for e in events]
    assert kinds[-1] == "result", events[-1]
    assert [e["phase"] for e in events if e["type"] == "phase"] == ["voxelise", "optimise", "reconstruct", "verify"]
    # the phases arrive in order, with the optimiser's iterations in between
    order = [kinds.index(k) for k in ("voxelise", "start", "iter", "reconstruct", "verify", "result")]
    assert order == sorted(order)
    iters = [e for e in events if e["type"] == "iter"]
    assert len(iters) == 14 and [e["i"] for e in iters] == list(range(1, 15))
    assert all(e["compliance"] > 0 for e in iters) and iters[-1]["compliance"] < iters[0]["compliance"]
    shapes = [e for e in events if e["type"] == "shape"]
    assert len(shapes) >= 5 and shapes[-1]["final"]
    P = np.frombuffer(base64.b64decode(shapes[-1]["positions"]), np.float32).reshape(-1, 3)
    I = np.frombuffer(base64.b64decode(shapes[-1]["indices"]), np.uint32).reshape(-1, 3)
    assert len(P) == shapes[-1]["vertex_count"] and I.max() < len(P)
    assert P[:, 0].min() > -31.5 and P[:, 0].max() < 31.5 and mesh_signed_volume(P.astype(float), I) > 0
    vox = next(e for e in events if e["type"] == "voxelise")
    assert vox["domain"] == "part" and 1500 < vox["voxels"] < 3500 and vox["material"] == "PLA"


def test_result_is_lighter_checked_and_independently_verified(run):
    _, events = run
    r = events[-1]["data"]
    assert len(r["job"]) == 32
    assert r["checks"]["ok"] and r["checks"]["watertight"] and r["checks"]["shells"] == 1
    assert r["checks"]["exact_boundary"] == "part"
    m = r["mass"]
    assert m["original_g"] == pytest.approx(60 * 12 * 24 * 1.24 / 1000)
    assert 0 < m["generated_g"] < m["original_g"] and m["saved_pct"] == pytest.approx(50, abs=4)
    v = r["verification"]
    assert v["method"] == "p2-tet" and v["mesh"]["element"] == "10-node quadratic tetrahedron"
    assert v["results"]["safety_factor_p99"] > 1 and v["results"]["max_displacement_mm"] > 0
    assert v["results"]["equilibrium_error"] < 1e-8
    assert v["comparison"]["mass_saved_pct"] == pytest.approx(m["saved_pct"], abs=2.0)
    assert v["original"]["max_displacement_mm"] < v["results"]["max_displacement_mm"]  # half the material is softer
    # the optimiser's own prediction is reported next to the verified number. They are only close
    # for a converged run (tests/test_topopt_verify.py: 5 %); these 14 iterations leave the
    # design grey, and SIMP makes grey soft: measured 0.152 mm predicted vs 0.099 mm verified.
    assert len(r["prediction"]["max_displacement_mm"]) == 1 and r["prediction"]["max_displacement_mm"][0] > 0
    assert r["optimisation"]["gray_level"] > 0.2
    assert r["optimisation"]["iterations"] == 14 and len(r["optimisation"]["history"]) == 14
    assert not r["optimisation"]["converged"] and any("iteration cap" in n for n in r["notes"])
    assert any("not B-rep" in x for x in r["limits"]) and any("stress" in x for x in r["limits"])
    assert not any("AI" in x for x in r["limits"] + r["notes"])
    json.dumps(r)  # the whole result is plain JSON


def test_mesh_downloads_are_verified_and_private_to_the_workspace(run):
    client, events = run
    r = events[-1]["data"]
    job = r["job"]
    stl = client.get(f"/api/generative/{job}/export.stl", headers=HEADERS)
    assert stl.status_code == 200 and stl.headers["content-type"] == "model/stl"
    assert "test_beam_generative.stl" in stl.headers["content-disposition"]
    rep = json.loads(stl.headers["x-forge-verification"])
    assert rep["ok"] and rep["watertight"] and rep["kind"] == "triangle mesh (not B-rep)"
    assert rep["triangles"] == r["mesh"]["triangle_count"] and len(stl.content) == 84 + 50 * rep["triangles"]
    assert b"not B-rep" in stl.content[:80]
    assert rep["mesh_volume_mm3"] == pytest.approx(r["checks"]["volume_mm3"], rel=1e-3)
    m3 = client.get(f"/api/generative/{job}/export.3mf", headers=HEADERS)
    assert m3.status_code == 200
    V, T = read_threemf(m3.content)
    assert is_watertight(T) and mesh_signed_volume(V, T) == pytest.approx(r["checks"]["volume_mm3"], rel=1e-3)
    # STEP is a faceted solid made from the mesh (tests/test_generative_step.py checks it in depth)
    step = client.get(f"/api/generative/{job}/export.step", headers=HEADERS)
    assert step.status_code == 200 and "faceted solid" in json.loads(step.headers["x-forge-verification"])["kind"]
    assert client.get(f"/api/generative/{job}/export.obj", headers=HEADERS).status_code == 400
    assert client.get(f"/api/generative/{'0' * 32}/export.stl", headers=HEADERS).status_code == 404
    # a restart empties the process's memory: the download is read back from its copy on disk,
    # still for its own workspace only, and only for ids FORGE made (audit A8)
    from forge.routes import generative as gen
    gen._jobs.clear()
    again = client.get(f"/api/generative/{job}/export.stl", headers=HEADERS)
    assert again.status_code == 200 and again.content == stl.content
    gen._jobs.clear()
    assert client.get(f"/api/generative/{job}/export.stl",
                      headers={"X-Forge-Client": "another-workspace-00000002"}).status_code == 404
    assert client.get(f"/api/generative/{'z' * 32}/export.stl", headers=HEADERS).status_code == 404
    other = client.get(f"/api/generative/{job}/export.stl", headers={"X-Forge-Client": "another-workspace-00000002"})
    assert other.status_code == 404  # someone else's result


def test_a_finished_result_can_be_read_again_after_a_reload(run):
    """Judge-pass log #58: reloading the page lost the result from the panel. The same result
    comes back by its id (mesh included, bit for bit), from memory or its copy on disk, for its
    own workspace only."""
    client, events = run
    r = events[-1]["data"]
    got = client.get(f"/api/generative/{r['job']}", headers=HEADERS)
    assert got.status_code == 200 and got.json() == json.loads(json.dumps(r))
    gen._jobs.clear()  # as after a restart
    assert client.get(f"/api/generative/{r['job']}", headers=HEADERS).json() == got.json()
    gen._jobs.clear()
    assert client.get(f"/api/generative/{r['job']}", headers={"X-Forge-Client": "another-workspace-00000002"}).status_code == 404
    assert client.get(f"/api/generative/{'0' * 32}", headers=HEADERS).status_code == 404
    assert client.get("/api/generative/not-a-job", headers=HEADERS).status_code == 404


@pytest.mark.parametrize("change,status,needle", [
    (dict(fixtures=[]), 422, "fixed face"),
    (dict(loads=[]), 422, "Add a load"),
    (dict(target_fraction=0.99), 422, "less than or equal to 0.95"),
    (dict(target_fraction=0.01), 422, "greater than or equal to 0.05"),
    (dict(target_fraction=0.5, target_mass_g=5.0), 422, "not both"),
    (dict(min_member_mm=0.1), 422, "greater than or equal to 0.8"),
    (dict(resolution="ultra"), 422, "fast"),
    (dict(domain="sphere"), 422, "part"),
    (dict(keep_outs=[{"type": "box", "min": [0, 0, 0]}]), 422, "min and max"),
    (dict(voxels=10), 422, "greater than or equal to 500"),
])
def test_bad_requests_are_refused_before_any_work(change, status, needle):
    with TestClient(app) as client:
        r = client.post("/api/generative/stream", json=body(**change), headers=HEADERS)
    assert r.status_code == status, r.text
    assert needle in r.text


def test_a_face_cannot_be_both_fixed_and_loaded():
    b = body()
    b["fixtures"] = b["fixtures"] + b["loads"][0]["faces"]
    with TestClient(app) as client:
        r = client.post("/api/generative/stream", json=b, headers=HEADERS)
    assert r.status_code == 422 and "both fixed and loaded" in r.json()["error"]


def test_problems_found_inside_the_run_arrive_as_an_error_event():
    # a mass target below what the keep shells weigh can only be found after voxelising
    with TestClient(app) as client:
        with client.stream("POST", "/api/generative/stream", json=body(target_fraction=None, target_mass_g=0.5),
                           headers=HEADERS) as res:
            events = [json.loads(line) for line in res.iter_lines() if line]
    assert events[-1]["type"] == "error" and "below what must stay" in events[-1]["message"]
    assert "result" not in [e["type"] for e in events]
    assert not gen._running  # the workspace's slot was released


def test_one_run_per_workspace_and_a_free_worker_for_everything_else():
    gen._running.clear()
    try:
        assert gen.claim("ws-a", now=100.0) is None
        assert "already in progress" in gen.claim("ws-a", now=101.0)
        # with the default two workers only one generative run fits; the other worker stays free
        assert gen.MAX_GLOBAL == 1 and "busy" in gen.claim("ws-b", now=102.0)
        gen.release("ws-a")
        assert gen.claim("ws-b", now=103.0) is None
        # a slot that was never released expires after the run timeout
        assert gen.claim("ws-c", now=103.0 + gen.TIMEOUT_S + 31) is None
        assert list(gen._running) == ["ws-c"]
    finally:
        gen._running.clear()


def test_a_second_run_in_the_same_workspace_gets_429():
    gen._running.clear()
    gen._running["generative-test-workspace-0001"] = __import__("time").monotonic()
    try:
        with TestClient(app) as client:
            r = client.post("/api/generative/stream", json=body(), headers=HEADERS)
        assert r.status_code == 429 and "already in progress" in r.json()["error"]
    finally:
        gen._running.clear()


def test_cancel_flag_stops_the_run_between_iterations():
    s, fix, tip = beam()
    setup = {"fixtures": fix, "loads": [{"faces": tip, "force_n": 30, "direction": [0, 0, -1]}]}
    options = {"target": {"mass_fraction": 0.5}, "voxels": 2500, "max_iter": 200}
    flag = threading.Event()
    seen = []

    class Progress:
        def put(self, ev):
            seen.append(ev["type"])
            if seen.count("iter") == 3:
                flag.set()  # what the API does when the client disconnects

    status, payload = _job("generative", (s, setup, options), Progress(), flag)
    assert status == "design_error" and payload[0] == ["cancelled"]
    assert seen.count("iter") == 3 and "reconstruct" not in seen


def test_pipeline_refuses_what_the_problem_builder_refuses():
    from forge.engine import DesignError

    s, fix, tip = beam()
    with pytest.raises(DesignError, match="Self-weight"):
        pipeline.run(s, {"fixtures": fix, "loads": [{"faces": tip, "force_n": 30}], "gravity": {"g": 1}})


def test_health_reports_generative_availability():
    with TestClient(app) as client:
        h = client.get("/api/health").json()
    assert h["generative"] is True and h["fea"] is True


def test_stress_check_reads_the_verification_and_only_reports():
    """Stretch 3: a result whose verified safety factor is low says so and says what to change."""
    P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], np.float32)
    I = np.array([[0, 1, 2], [1, 3, 2]], np.uint32)
    enc = lambda a: base64.b64encode(a.tobytes()).decode()  # noqa: E731

    def ver(p99, peak, vm):
        return {"material": {"strength_mpa": 50.0},
                "results": {"safety_factor_p99": 50.0 / p99, "p99_von_mises_mpa": p99, "max_von_mises_mpa": peak},
                "surface": {"positions": enc(P), "indices": enc(I), "von_mises": enc(np.array(vm, np.float32))}}

    ok, notes = pipeline.stress_check(ver(10.0, 30.0, [5, 10, 30, 8]), 2.0)
    assert ok["ok"] and ok["safety_factor_p99"] == 5.0 and notes == []
    assert ok["hotspot"] == {"position": [0.0, 1.0, 0.0], "von_mises_mpa": 30.0} and ok["surface_over_strength_pct"] == 0.0
    low, notes = pipeline.stress_check(ver(40.0, 45.0, [40, 40, 45, 40]), 2.0)
    assert not low["ok"] and len(notes) == 1 and "below the usual target of 2" in notes[0] and "about 3 mm instead of 2 mm" in notes[0]
    fail, notes = pipeline.stress_check(ver(60.0, 90.0, [60, 70, 90, 80]), 2.0)
    assert "Predicted to fail" in notes[0] and fail["surface_over_strength_pct"] == 100.0 and fail["peak_over_strength"] == 1.8
    conc, notes = pipeline.stress_check(ver(10.0, 120.0, [5, 100, 120, 8]), 2.0)  # strong overall, one hot triangle
    assert conc["ok"] and any("stress concentration" in n for n in notes)


def test_several_load_cases_are_optimised_together_and_each_is_verified():
    """Stretch 4: the beam must carry 30 N downwards and, separately, 12 N sideways."""
    with TestClient(app) as client:
        with client.stream("POST", "/api/generative/stream", headers=HEADERS,
                           json=body(extra_cases=[{"force_n": 12, "direction": [0, 1, 0]}], max_iter=20)) as res:
            events = [json.loads(line) for line in res.iter_lines() if line]
        bad = client.post("/api/generative/stream", headers=HEADERS, json=body(extra_cases=[{"force_n": 0}]))
    assert events[-1]["type"] == "result", events[-1]
    r = events[-1]["data"]
    assert r["problem"]["load_cases"] == 2 and len(r["prediction"]["max_displacement_mm"]) == 2
    v = r["verification"]
    assert len(v["cases"]) == 2 and v["worst_case"] in (0, 1)
    down, side = v["cases"]
    assert down["results"]["applied_n"] == pytest.approx([0, 0, -30], abs=1e-6)
    assert side["results"]["applied_n"] == pytest.approx([0, 12, 0], abs=1e-6)
    assert side["original"]["max_displacement_mm"] != down["original"]["max_displacement_mm"]  # each has its own baseline
    worst = v["cases"][v["worst_case"]]["results"]
    assert v["results"]["safety_factor_p99"] == worst["safety_factor_p99"] == min(c["results"]["safety_factor_p99"] for c in v["cases"])
    assert bad.status_code == 422 and "needs a force" in bad.json()["error"]


def test_limit_stress_run_reports_target_optimiser_figure_and_verified_outcome():
    """"Limit stress" through the API: the constraint switches on for the last two β stages, the
    result says what was aimed for, what the optimiser's voxel model reached and what the
    independent check found, and the limits text describes what is and isn't constrained."""
    with TestClient(app) as client:
        with client.stream("POST", "/api/generative/stream", headers=HEADERS,
                           json=body(target_sf=20.0, max_iter=70)) as res:
            events = [json.loads(line) for line in res.iter_lines() if line]
        too_low = client.post("/api/generative/stream", headers=HEADERS, json=body(target_sf=0.5))
        too_high = client.post("/api/generative/stream", headers=HEADERS, json=body(target_sf=80))
    assert too_low.status_code == 422 and too_high.status_code == 422
    assert events[-1]["type"] == "result", events[-1]
    r = events[-1]["data"]
    sl, ver, opt = r["stress_limit"], r["verification"], r["optimisation"]
    assert sl["target_sf"] == 20.0 and sl["strength_mpa"] == 50.0 and sl["limit_mpa"] == pytest.approx(2.5)
    assert sl["quantile"] == 0.99 and sl["method"] == ver["method"]
    assert sl["verified_sf"] == ver["results"]["safety_factor_p99"]
    assert sl["reached"] == (sl["verified_sf"] >= 20.0)
    assert sl["optimiser_sf"] == pytest.approx(50.0 / sl["optimiser_mpa"])
    assert opt["stress"]["measured_mpa"] == sl["optimiser_mpa"] and opt["stress"]["limit_mpa"] == sl["limit_mpa"]
    # stiffness-only iterations first, then every iteration reports the stress it measured
    first = sl["from_iteration"]
    assert first is not None and 1 < first <= 46
    iters = [e for e in events if e["type"] == "iter"]
    assert all("stress" not in e for e in iters[:first - 1]) and all(e["stress"] > 0 for e in iters[first - 1:])
    assert ver["stress_check"]["target_sf"] == 20.0
    # the mass target still holds (the same tolerance as the run without the limit)
    assert r["mass"]["generated_g"] == pytest.approx(r["mass"]["target_g"], rel=0.08)
    assert r["checks"]["ok"]
    assert any("Limit stress" in t and "approximation, not a guarantee" in t for t in r["limits"])
    assert not any("it does not constrain stress" in t for t in r["limits"])
    if sl["reached"]:
        assert any("Stress limit reached" in n for n in r["notes"])
    else:
        assert any("below the target you set of 20" in n and "stress limit was on" in n for n in r["notes"])


def test_without_limit_stress_the_result_says_stress_is_not_constrained(run):
    _, events = run
    r = events[-1]["data"]
    assert r["stress_limit"] is None and r["optimisation"]["stress"] is None
    assert any("Unless \"Limit stress\" is on it does not constrain stress" in t for t in r["limits"])
    assert all("stress" not in e for e in events if e["type"] == "iter")


def test_stress_check_wording_follows_whether_the_limit_was_on():
    ver = {"material": {"strength_mpa": 50.0},
           "results": {"safety_factor_p99": 4.0, "p99_von_mises_mpa": 12.5, "max_von_mises_mpa": 30.0}}
    out, notes = pipeline.stress_check(ver, 2.0, 5.0, limited=True)
    assert not out["ok"] and out["target_sf"] == 5.0
    assert "below the target you set of 5" in notes[0] and "Raise the mass target" in notes[0]
    assert "minimum member" not in notes[0]
    out, notes = pipeline.stress_check(ver, 2.0, 5.0)
    assert "below the usual target of 5" in notes[0] and "Turn on \"Limit stress\"" in notes[0]
    assert pipeline.stress_check(ver, 2.0, 4.0, limited=True)[1] == []


def test_problem_builder_sets_the_stress_limit_from_strength_and_safety_factor():
    from forge.engine import DesignError
    from forge.topopt.problem import problem_from_part

    s, fix, tip = beam()
    setup = {"fixtures": fix, "loads": [{"faces": tip, "force_n": 30, "direction": [0, 0, -1]}]}
    base = {"target": {"mass_fraction": 0.5}, "voxels": 2500}
    off = problem_from_part(s, setup, base).problem
    assert off.stress_limit is None
    on = problem_from_part(s, setup, {**base, "target_sf": 4.0}).problem
    assert on.stress_limit == pytest.approx(12.5) and on.stress_quantile == 0.99 and on.stress_stage == -2
    half = problem_from_part(s, setup, {**base, "target_sf": 4.0, "symmetry": "y"}).half
    assert half.stress_limit == pytest.approx(12.5)
    with pytest.raises(DesignError, match="between 1 and 50"):
        problem_from_part(s, setup, {**base, "target_sf": 0.2})
