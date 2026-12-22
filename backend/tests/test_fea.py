"""Finite-element analysis validated against closed-form solutions.

Cantilever (Euler–Bernoulli + Timoshenko shear), uniform tension (σ = F/A, δ = FL/EA) and the
stress concentration at a hole in a wide plate (Peterson Kt_g = 3.03 for d/W = 0.1), plus
equilibrium of reactions, error handling and the HTTP endpoint."""
import base64

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.engine import DesignError, build_components
from forge.fea import run_fea
from forge.materials import get_material
from forge.spec import default_spec

E = 3500.0  # PLA


def dec(s, k):
    return np.frombuffer(base64.b64decode(s), np.float32).reshape(-1, k)


def box(L, W, H, feats=(), mat="pla"):
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=L, width=W, height=H)
    s["features"] = list(feats)
    s["material"] = mat
    return s


def faces(s, pred):
    _, (c, *_) = build_components(s)
    return [i for i, f in enumerate(c.shape.Faces()) if pred(f.Center())]


def ends(s, L):
    return faces(s, lambda c: abs(c.x + L / 2) < 1e-6), faces(s, lambda c: abs(c.x - L / 2) < 1e-6)


def test_cantilever_matches_beam_theory():
    s = box(100, 10, 10)
    fix, tip = ends(s, 100)
    r = run_fea(s, {"fixtures": fix, "loads": [{"faces": tip, "force_n": 100, "direction": [0, 0, -1]}]})
    I = 10 * 10 ** 3 / 12
    G = E / (2 * 1.36)
    timoshenko = 100 * 100 ** 3 / (3 * E * I) + 100 * 100 / (5 / 6 * 100 * G)
    assert r["results"]["max_displacement_mm"] == pytest.approx(timoshenko, rel=0.015)  # clamped end stiffens slightly
    P, vm = dec(r["surface"]["positions"], 3), dec(r["surface"]["von_mises"], 1)[:, 0]
    top_mid = (np.abs(P[:, 0]) < 4) & (np.abs(P[:, 2] - 10) < 1e-4)
    assert vm[top_mid].mean() == pytest.approx(100 * 50 * 5 / I, rel=0.01)  # σ = M·c/I = 30 MPa
    res = r["results"]
    assert res["equilibrium_error"] < 1e-8
    assert res["applied_n"] == pytest.approx([0, 0, -100], abs=1e-9)
    assert res["safety_factor"] == pytest.approx(50 / res["max_von_mises_mpa"])
    assert r["mesh"]["element"] == "10-node quadratic tetrahedron"


def test_uniform_tension_stress_and_elongation():
    s = box(100, 10, 10)
    fix, end = ends(s, 100)
    r = run_fea(s, {"fixtures": fix, "loads": [{"faces": end, "force_n": 1000, "direction": [1, 0, 0]}]})
    P, vm, D = (dec(r["surface"]["positions"], 3), dec(r["surface"]["von_mises"], 1)[:, 0],
                dec(r["surface"]["displacement"], 3))
    mid = np.abs(P[:, 0]) < 10
    assert vm[mid] == pytest.approx(10.0, rel=1e-4)  # σ = F/A
    tip = np.abs(P[:, 0] - 50) < 1e-4
    assert D[tip, 0].mean() == pytest.approx(1000 * 100 / (E * 100), rel=0.01)  # δ = FL/EA


def test_hole_stress_concentration_matches_peterson():
    s = box(200, 100, 4, [{"op": "hole", "diameter": 10}])
    fix, end = ends(s, 200)
    r = run_fea(s, {"fixtures": fix, "loads": [{"faces": end, "force_n": 4000, "direction": [1, 0, 0]}]})
    kt = r["results"]["max_von_mises_mpa"] / (4000 / (100 * 4))
    assert kt == pytest.approx(3.03, rel=0.03)


def test_normal_pressure_and_metal_yield():
    s = box(60, 20, 5, mat="al6061")
    fix = faces(s, lambda c: abs(c.z) < 1e-6)  # bottom face on the table
    top = faces(s, lambda c: abs(c.z - 5) < 1e-6)
    r = run_fea(s, {"fixtures": fix, "loads": [{"faces": top, "force_n": 1200, "direction": "normal"}]})
    assert r["results"]["applied_n"] == pytest.approx([0, 0, -1200], abs=1e-6)
    assert r["results"]["reaction_n"] == pytest.approx([0, 0, 1200], abs=1e-6)
    assert r["material"]["strength_kind"] == "yield" and r["material"]["strength_mpa"] == get_material("al6061")["yield_mpa"]
    assert not any("FDM" in n for n in r["notes"])


@pytest.mark.parametrize("setup,needle", [
    ({"fixtures": [], "loads": [{"faces": [1], "force_n": 10}]}, "fixed face"),
    ({"fixtures": [3], "loads": []}, "Add a load"),
    ({"fixtures": [3], "loads": [{"faces": [3], "force_n": 10, "direction": [0, 0, 1]}]}, "both fixed and loaded"),
    ({"fixtures": [99], "loads": [{"faces": [1], "force_n": 10, "direction": [0, 0, 1]}]}, "doesn't exist"),
])
def test_fea_setup_errors(setup, needle):
    with pytest.raises(DesignError) as e:
        run_fea(box(50, 10, 10), setup)
    assert needle in str(e.value)


def test_threaded_parts_refused_honestly():
    with pytest.raises(DesignError) as e:
        run_fea(default_spec("threaded_fastener"), {"fixtures": [0], "loads": [{"faces": [1], "force_n": 10}]})
    assert "threads" in str(e.value)


def test_fea_endpoint_on_a_bracket():
    s = default_spec("bracket")
    _, (c, *_) = build_components(s)
    fs = c.shape.Faces()
    zmin = min(f.Center().z for f in fs)
    zmax = max(f.Center().z for f in fs)
    fix = [i for i, f in enumerate(fs) if f.geomType() == "PLANE" and abs(f.Center().z - zmin) < 1e-6]
    top = [i for i, f in enumerate(fs) if f.geomType() == "PLANE" and abs(f.Center().z - zmax) < 1e-6]
    client = TestClient(app)
    r = client.post("/api/fea", json={"spec": s, "fixtures": fix,
                                       "loads": [{"faces": top, "force_n": 50, "direction": [1, 0, 0]}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"]["equilibrium_error"] < 1e-8
    assert body["results"]["max_von_mises_mpa"] > 0 and body["surface"]["count"] > 100
    bad = client.post("/api/fea", json={"spec": s, "fixtures": fix,
                                         "loads": [{"faces": top, "force_n": 50, "direction": "sideways"}]})
    assert bad.status_code == 422


@pytest.mark.parametrize("msg,load", [("Will it hold 5 kg?", 49.05), ("run a stress test with 200 N", 200.0),
                                      ("is it strong enough for 20 lb?", 88.96), ("how much load can this take", 50.0)])
def test_parser_simulate_intent(msg, load):
    from forge.ai import RuleInterpreter
    a = RuleInterpreter().interpret(msg, default_spec("bracket")).action
    assert a.action == "simulate" and a.load_n == pytest.approx(load)


def test_simulate_chat_and_note_endpoint():
    with TestClient(app) as client:
        _chat_and_note(client)


def _chat_and_note(client):
    h = {"X-Forge-Client": "fea00000-1111-2222-3333-444444444444"}
    p = client.post("/api/projects", json={"template": "bracket"}, headers=h).json()["project"]
    r = client.post(f"/api/projects/{p['id']}/chat", json={"message": "will it hold 5 kg?"}, headers=h).json()
    assert r["reply"]["meta"]["action"] == "simulate" and r["reply"]["meta"]["load_n"] == pytest.approx(49.05)
    assert r["build"] is None and r["version"] is None  # a load check never creates a version
    n = client.post(f"/api/projects/{p['id']}/notes", json={"content": "Holds with margin", "kind": "fea"}, headers=h)
    assert n.status_code == 200 and n.json()["reply"]["meta"]["engine"] == "fea"
    other = client.post(f"/api/projects/{p['id']}/notes", json={"content": "x"}, headers={"X-Forge-Client": "fea11111-1111-2222-3333-444444444444"})
    assert other.status_code == 404  # workspace isolation


# ----------------------------------------------------------------------------- presets & sizing
from forge.fea import optimize, suggest  # noqa: E402


def test_presets_use_holes_and_pockets():
    g = suggest(default_spec("bracket"))
    _, (c, *_) = build_components(default_spec("bracket"))
    fs = c.shape.Faces()
    assert all(fs[i].geomType() == "CYLINDER" for i in g["fixtures"])  # the wall bolt holes
    assert "upright holes" in g["description"] and g["direction"] == [0.0, 0.0, -1.0]
    hb = default_spec("bearing_housing")
    g = suggest(hb)
    _, (c, *_) = build_components(hb)
    pocket = c.shape.Faces()[g["load_faces"][0]]
    assert pocket.geomType() == "CYLINDER" and "pocket" in g["description"]
    g = suggest(default_spec("mounting_plate"))
    assert len(g["fixtures"]) == 4 and "outermost holes" in g["description"]


def test_optimizer_finds_lightest_passing_thickness():
    r = optimize(default_spec("bracket"), 49.05, 2.0)
    assert r["param"] == "thickness" and r["to"] < r["from"]
    assert r["final"]["quality"] == "fine" and r["final"]["sf"] >= 2.0  # the fine mesh has the last word
    # sized by the hot spot too since 2026-12-09: 4 → 3.3 mm, −16.6 % (by the 99th percentile alone 2.5 mm, −36 %)
    assert r["to"] == 3.3 and r["final"]["basis"] == "smooth" and r["mass_change_pct"] < -16
    # minimal to the 0.1 mm grid: a size less than 0.2 mm thinner already failed, on the coarse mesh
    # (the search) or on the fine one (which can push the answer up in 0.1 mm steps)
    coarse = {e["value"]: e["sf"] for e in r["evaluations"] if e.get("valid") and e["quality"] == "coarse"}
    deciding = [e for e in r["evaluations"] if e.get("valid") and e["quality"] in ("coarse", "fine")]
    assert any(e["sf"] < 2.0 and e["value"] > r["to"] - 0.2 for e in deciding)
    sfs = [coarse[v] for v in sorted(coarse)]
    assert sfs == sorted(sfs)  # stress falls monotonically with thickness


def test_optimizer_reports_impossible_loads():
    with pytest.raises(DesignError) as e:
        optimize(default_spec("bracket"), 20000, 2.0)
    assert "stays below" in str(e.value)
    with pytest.raises(DesignError):
        optimize(default_spec("spur_gear"), 50, 2.0)


def test_parser_optimize_intent():
    from forge.ai import RuleInterpreter
    a = RuleInterpreter().interpret("Make it as light as possible while still holding 5 kg with a safety factor of 2.5",
                                    default_spec("bracket")).action
    assert (a.action, a.load_n, a.target_sf) == ("optimize", pytest.approx(49.05), 2.5)


def test_fea_run_stored_with_version_and_in_pdf():
    from forge.fea import suggest as _suggest
    with TestClient(app) as client:
        h = {"X-Forge-Client": "fea22222-1111-2222-3333-444444444444"}
        other = {"X-Forge-Client": "fea33333-1111-2222-3333-444444444444"}
        p = client.post("/api/projects", json={"template": "bracket"}, headers=h).json()["project"]
        vid = p["head_version_id"]
        spec = default_spec("bracket")
        g = _suggest(spec)
        body = {"spec": spec, "fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 49.05,
                "direction": g["direction"]}], "quality": "coarse", "project_id": p["id"], "version_id": vid,
                "description": g["description"]}
        assert client.post("/api/fea", json=body, headers=other).status_code == 200  # another browser: not stored
        from forge import db
        assert db.latest_fea_run(vid) is None
        assert client.post("/api/fea", json=body, headers=h).status_code == 200
        run = db.latest_fea_run(vid)
        assert run["load_n"] == pytest.approx(49.05) and "upright holes" in run["setup"]
        pdf = client.get(f"/api/projects/{p['id']}/versions/{vid}/export/pdf", headers=h)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        import io
        import pypdfium2 as pdfium
        text = "".join(pg.get_textpage().get_text_range() for pg in pdfium.PdfDocument(io.BytesIO(pdf.content)))
        assert "Structural check" in text and "Safety factor" in text


def test_optimizer_respects_a_stiffness_limit_and_warns_on_large_deflection():
    r = optimize(default_spec("bracket"), 49.05, 2.0, None, None, 1.0)
    assert r["final"]["max_disp_mm"] <= 1.0 and r["final"]["sf"] >= 2.0
    assert r["to"] > r["from"]  # stiffness, not strength, governs this bracket: it gets thicker
    s = default_spec("bracket")
    s["params"]["thickness"] = 2.0
    g = suggest(s)
    res = run_fea(s, {"fixtures": g["fixtures"], "quality": "coarse",
                      "loads": [{"faces": g["load_faces"], "force_n": 49.05, "direction": g["direction"]}]})
    assert any(n.startswith("Large deflection") for n in res["notes"])
    from forge.ai import RuleInterpreter
    a = RuleInterpreter().interpret("lightest bracket that holds 5 kg with safety factor 2 and deflects less than 1 mm",
                                    default_spec("bracket")).action
    assert (a.action, a.max_deflection_mm) == ("optimize", 1.0)


def test_optimizer_streams_each_fea_run_then_the_result():
    import json as _json
    with TestClient(app) as client:
        with client.stream("POST", "/api/optimize/stream",
                           json={"spec": default_spec("bracket"), "load_n": 49.05, "target_sf": 2.0}) as res:
            assert res.status_code == 200 and res.headers["content-type"].startswith("application/x-ndjson")
            events = [_json.loads(line) for line in res.iter_lines() if line]
    assert events[0]["type"] == "start" and events[0]["param"] == "thickness" and events[0]["unit"] == "mm"
    evals = [e for e in events if e["type"] == "eval"]
    assert events[-1]["type"] == "result"
    r = events[-1]["data"]
    # one live event per FEA run, in the order they ran, ending with the fine-mesh confirmation
    assert [e["value"] for e in evals] == [e["value"] for e in r["evaluations"]]
    assert [e["phase"] for e in evals][0] == "bracket" and evals[-1]["phase"] == "confirm"
    assert evals[-1]["quality"] == "fine" and evals[-1]["ok"] and r["to"] == evals[-1]["value"]
    assert all(e["quality"] == "fine" for e in evals if e["phase"] == "confirm")  # the fine mesh decides
    with TestClient(app) as client:
        with client.stream("POST", "/api/optimize/stream",
                           json={"spec": default_spec("bracket"), "load_n": 20000, "target_sf": 2.0}) as res:
            last = [_json.loads(line) for line in res.iter_lines() if line][-1]
    assert last["type"] == "error" and "stays below" in last["message"]


def test_self_weight_cantilever_matches_beam_theory():
    """Uniform load q = ρ·g·a·A: tip δ = qL⁴/8EI + qL²/(2κAG), σ(x) = q·s²/2 · c/I. 1000 g so the
    numbers are not tiny (the analysis is linear, so this is the same check as at 1 g)."""
    from forge.materials import get_material
    m = get_material("pla")
    s = box(100, 10, 10)
    fix, _ = ends(s, 100)
    r = run_fea(s, {"fixtures": fix, "loads": [], "gravity": {"g": 1000, "direction": [0, 0, -1]}})
    A, I = 100, 10 * 10 ** 3 / 12
    q = m["density"] * 1e-6 * 9.80665 * 1000 * A  # N/mm
    G = m["e_mpa"] / (2 * (1 + m["nu"]))
    tip = q * 100 ** 4 / (8 * m["e_mpa"] * I) + q * 100 ** 2 / (2 * 5 / 6 * A * G)
    res = r["results"]
    assert res["body_force_n"] == pytest.approx(q * 100, rel=1e-9)
    assert res["applied_n"] == pytest.approx([0, 0, -q * 100], rel=1e-9)
    assert res["equilibrium_error"] < 1e-8 and res["gravity_g"] == 1000
    assert res["max_displacement_mm"] == pytest.approx(tip, rel=0.02)  # clamped end stiffens slightly
    P, vm = dec(r["surface"]["positions"], 3), dec(r["surface"]["von_mises"], 1)[:, 0]
    top_mid = (np.abs(P[:, 0]) < 4) & (np.abs(P[:, 2] - 10) < 1e-4)
    assert vm[top_mid].mean() == pytest.approx(q * 50 ** 2 / 2 * 5 / I, rel=0.01)
    assert any("own weight" in n for n in r["notes"])
    # gravity adds to a point load (linear superposition)
    _, end = ends(s, 100)
    pl = {"faces": end, "force_n": 50, "direction": [0, 0, -1]}
    a = run_fea(s, {"fixtures": fix, "loads": [pl]})["results"]["max_displacement_mm"]
    both = run_fea(s, {"fixtures": fix, "loads": [pl], "gravity": {"g": 1000}})["results"]["max_displacement_mm"]
    assert both == pytest.approx(a + res["max_displacement_mm"], rel=0.005)
    with pytest.raises(DesignError):
        run_fea(s, {"fixtures": fix, "loads": [], "gravity": {"g": 0}})


def test_mesh_convergence_streams_three_meshes_and_settles():
    import json as _json
    s = box(100, 10, 10)
    fix, tip = ends(s, 100)
    body = {"spec": s, "fixtures": fix, "loads": [{"faces": tip, "force_n": 100, "direction": [0, 0, -1]}]}
    with TestClient(app) as client:
        with client.stream("POST", "/api/fea/convergence", json=body) as res:
            assert res.status_code == 200
            ev = [_json.loads(line) for line in res.iter_lines() if line]
    rows = [e for e in ev if e["type"] == "row"]
    assert [r["quality"] for r in rows] == ["coarse", "normal", "fine"]
    assert rows[0]["dofs"] < rows[1]["dofs"] < rows[2]["dofs"]
    out = ev[-1]
    assert out["type"] == "result" and out["data"]["verdict"] == "converged"
    assert out["data"]["change_disp"] < 0.01 and out["data"]["change_stress"] < 0.05
    assert "Normal → fine" in out["data"]["text"]
