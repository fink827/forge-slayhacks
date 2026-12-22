"""FEA depth: natural frequencies against Euler–Bernoulli beam theory, and load cases with
their envelope against single-case runs and linear superposition."""
import base64
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.engine import DesignError, build_components
from forge.fea import modal, run_fea
from forge.materials import get_material
from forge.spec import default_spec

PLA = get_material("pla")
E, RHO = float(PLA["e_mpa"]), float(PLA["density"]) * 1e-9  # MPa, t/mm³


def dec(s, k):
    return np.frombuffer(base64.b64decode(s), np.float32).reshape(-1, k)


def box(L, W, H, mat="pla"):
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=L, width=W, height=H)
    s["features"] = []
    s["material"] = mat
    return s


def faces(s, pred):
    _, (c, *_) = build_components(s)
    return [i for i, f in enumerate(c.shape.Faces()) if pred(f.Center())]


def ends(s, L):
    return faces(s, lambda c: abs(c.x + L / 2) < 1e-6), faces(s, lambda c: abs(c.x - L / 2) < 1e-6)


def bending_hz(beta_l_sq: float, L: float, h: float) -> float:
    """Euler–Bernoulli: f = (βL)² / (2π L²) · √(E I / (ρ A)), with I/A = h²/12 for a rectangle."""
    return beta_l_sq / (2 * math.pi * L ** 2) * math.sqrt(E * h ** 2 / (12 * RHO))


L, W, H = 120.0, 6.0, 4.0  # slender: L/h = 30 and 20, where beam theory is good to well under 1 %


@pytest.fixture(scope="module")
def cantilever():
    s = box(L, W, H)
    fix, _ = ends(s, L)
    return modal(s, {"fixtures": fix, "modes": 6})


def test_cantilever_frequencies_match_beam_theory(cantilever):
    f = [m["frequency_hz"] for m in cantilever["modes"]]
    assert f == sorted(f) and len(f) == 6
    # (βL)² = 3.5160 and 22.0345 for a clamped–free beam: first bending about the thin
    # direction, first about the wide one, second about the thin one
    assert f[0] == pytest.approx(bending_hz(3.5160, L, H), rel=0.02)
    assert f[1] == pytest.approx(bending_hz(3.5160, L, W), rel=0.02)
    assert f[2] == pytest.approx(bending_hz(22.0345, L, H), rel=0.02)
    assert f[0] == pytest.approx(75.4, rel=0.02)  # the number itself: about 75 Hz in PLA
    assert max(m["residual"] for m in cantilever["modes"]) < 1e-5
    assert cantilever["rigid_body_modes"] == 0 and cantilever["free"] is False


def test_mode_shapes_directions_and_effective_mass(cantilever):
    m1, m2, m3 = cantilever["modes"][:3]
    assert m1["motion"][2] > 0.99 and m2["motion"][1] > 0.99 and m3["motion"][2] > 0.99
    # effective modal mass of a uniform cantilever's bending modes: 61.3 % and 18.8 % of its mass
    assert m1["effective_mass_fraction"][2] == pytest.approx(0.613, abs=0.01)
    assert m2["effective_mass_fraction"][1] == pytest.approx(0.613, abs=0.01)
    assert m3["effective_mass_fraction"][2] == pytest.approx(0.188, abs=0.01)
    for d in range(3):
        assert sum(m["effective_mass_fraction"][d] for m in cantilever["modes"]) <= 1 + 1e-9
    # the shape: largest at the free end, zero at the clamp, scaled to 1
    P, D = dec(cantilever["surface"]["positions"], 3), dec(m1["displacement"], 3)
    mag = np.linalg.norm(D, axis=1)
    assert mag.max() == pytest.approx(1.0, abs=1e-6)
    assert mag[np.abs(P[:, 0] + L / 2) < 1e-6].max() < 1e-9
    assert np.abs(P[np.argmax(mag), 0] - L / 2) < 1e-6
    assert cantilever["mass_g"] == pytest.approx(L * W * H * PLA["density"] / 1000)


def test_free_free_beam_drops_six_rigid_body_modes():
    r = modal(box(L, W, H), {"fixtures": [], "modes": 4, "quality": "coarse"})
    assert r["free"] is True and r["rigid_body_modes"] == 6
    f = [m["frequency_hz"] for m in r["modes"]]
    # (βL)² = 22.3733 for a free–free beam
    assert f[0] == pytest.approx(bending_hz(22.3733, L, H), rel=0.02)
    assert f[1] == pytest.approx(bending_hz(22.3733, L, W), rel=0.02)
    # a free body's elastic modes carry no net momentum
    assert max(abs(v) for m in r["modes"] for v in m["effective_mass_fraction"]) < 1e-8
    assert any("free in space" in n for n in r["notes"])


def test_frequency_scales_with_the_material():
    s = box(60, 6, 4)
    fix, _ = ends(s, 60)
    f_pla = modal(s, {"fixtures": fix, "modes": 1, "quality": "coarse"})["modes"][0]["frequency_hz"]
    s["material"] = "al6061"
    al = get_material("al6061")
    f_al = modal(s, {"fixtures": fix, "modes": 1, "quality": "coarse"})["modes"][0]["frequency_hz"]
    want = math.sqrt((al["e_mpa"] / al["density"]) / (PLA["e_mpa"] / PLA["density"]))
    assert f_al / f_pla == pytest.approx(want, rel=0.005)  # ν differs slightly between the two
    assert f_pla == pytest.approx(bending_hz(3.5160, 60, 4), rel=0.02)


def test_bracket_frequencies_do_not_depend_on_the_mesh():
    """The frequency analysis meshes more coarsely than the static one; this is why it may."""
    from forge.fea import suggest

    s = default_spec("bracket")
    g = suggest(s)
    runs = {q: modal(s, {"fixtures": g["fixtures"], "quality": q, "modes": 4}) for q in ("coarse", "normal", "fine")}
    assert runs["coarse"]["mesh"]["dofs"] < runs["normal"]["mesh"]["dofs"] < runs["fine"]["mesh"]["dofs"]
    for a, b, c in zip(*(r["modes"] for r in runs.values())):
        # measured on this bracket: +2.3 % and +2.1 % on the first mode; a coarser mesh is stiffer
        assert a["frequency_hz"] == pytest.approx(c["frequency_hz"], rel=0.04)
        assert b["frequency_hz"] == pytest.approx(c["frequency_hz"], rel=0.03)
        assert a["frequency_hz"] >= b["frequency_hz"] >= c["frequency_hz"] * 0.999
    # an L-bracket bolted through its upright: the shelf flaps first, a few hundred hertz
    assert 200 < runs["normal"]["modes"][0]["frequency_hz"] < 1000


def test_modal_errors_and_endpoint():
    s = box(60, 6, 4)
    with pytest.raises(DesignError, match="between 1 and 12"):
        modal(s, {"modes": 40})
    with pytest.raises(DesignError, match="doesn't exist"):
        modal(s, {"fixtures": [99]})
    bolt = default_spec("threaded_fastener")
    with pytest.raises(DesignError, match="real threads"):
        modal(bolt, {})
    fix, _ = ends(s, 60)
    with TestClient(app) as c:
        r = c.post("/api/fea/modal", json={"spec": s, "fixtures": fix, "modes": 3, "quality": "coarse"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["modes"]) == 3 and body["modes"][0]["frequency_hz"] > 0
        assert c.post("/api/fea/modal", json={"spec": s, "modes": 13}).status_code == 422


# ----------------------------------------------------------------------------- load cases
BL, BW, BH = 100.0, 10.0, 8.0
DOWN = {"force_n": 100, "direction": [0, 0, -1]}
SIDE = {"force_n": 100, "direction": [0, 1, 0]}


@pytest.fixture(scope="module")
def beam():
    s = box(BL, BW, BH)
    fix, tip = ends(s, BL)
    return s, fix, tip


@pytest.fixture(scope="module")
def envelope(beam):
    s, fix, tip = beam
    return run_fea(s, {"fixtures": fix, "cases": [
        {"name": "Sideways", "loads": [{"faces": tip, **SIDE}]},
        {"name": "Down", "loads": [{"faces": tip, **DOWN}]},
        {"name": "Half down", "loads": [{"faces": tip, **DOWN, "force_n": 50}]}]})


def test_each_case_equals_its_own_single_run(beam, envelope):
    s, fix, tip = beam
    assert [c["name"] for c in envelope["cases"]] == ["Sideways", "Down", "Half down"]
    for case, ld in zip(envelope["cases"], (SIDE, DOWN, {**DOWN, "force_n": 50})):
        single = run_fea(s, {"fixtures": fix, "loads": [{"faces": tip, **ld}]})
        for k in ("max_von_mises_mpa", "p99_von_mises_mpa", "max_displacement_mm", "safety_factor_p99"):
            assert case["results"][k] == pytest.approx(single["results"][k], rel=1e-6), (case["name"], k)
        assert np.allclose(dec(case["displacement"], 3), dec(single["surface"]["displacement"], 3), rtol=1e-4, atol=1e-7)
        assert case["results"]["equilibrium_error"] < 1e-8
    # bending about the thin (8 mm) direction is the weaker one: σ = 6 F L / (b h²)
    down = envelope["cases"][1]["results"]
    assert down["max_displacement_mm"] > envelope["cases"][0]["results"]["max_displacement_mm"]
    half = envelope["cases"][2]["results"]
    assert half["p99_von_mises_mpa"] == pytest.approx(down["p99_von_mises_mpa"] / 2, rel=1e-6)  # linear


def test_envelope_is_the_worst_of_the_cases(envelope):
    env, cases = envelope["envelope"], envelope["cases"]
    assert env["governing"] == "Down" and env["governing_index"] == 1
    assert envelope["results"]["case"] == "Down"
    for k in ("safety_factor_p99", "p99_von_mises_mpa", "max_displacement_mm", "reaction_n"):
        assert envelope["results"][k] == cases[1]["results"][k]
    assert envelope["surface"]["von_mises"] == cases[1]["von_mises"]
    fields = np.stack([dec(c["von_mises"], 1)[:, 0] for c in cases])
    assert np.array_equal(dec(env["von_mises"], 1)[:, 0], fields.max(axis=0))
    # at every point the envelope is at least each case, so its safety factor is at most theirs
    assert env["safety_factor_p99"] <= min(c["results"]["safety_factor_p99"] for c in cases) + 1e-12
    assert env["p99_von_mises_mpa"] >= max(c["results"]["p99_von_mises_mpa"] for c in cases) - 1e-12
    assert env["max_von_mises_mpa"] == max(c["results"]["max_von_mises_mpa"] for c in cases)
    assert env["max_displacement_mm"] == max(c["results"]["max_displacement_mm"] for c in cases)
    assert env["governing_displacement"] == "Down"
    assert any("3 load cases" in n and "'Down'" in n for n in envelope["notes"])


def test_each_case_carries_its_own_verdict(beam, envelope):
    """The page shows one case at a time beside its own p99 factor, so each case has its own verdict: the run's
    verdict is the lowest of them, which for "Half down" would be the 100 N case's factor, half its own (linear)."""
    s, fix, tip = beam
    from forge.fea import verdict
    own = [c["verdict"] for c in envelope["cases"]]
    for c, v in zip(envelope["cases"], own):
        assert v == verdict([(c["name"], c["results"])])
        assert v["load_factor"] <= c["results"]["safety_factor_p99"] + 1e-12
    single = run_fea(s, {"fixtures": fix, "loads": [{"faces": tip, **DOWN, "force_n": 50}]})["verdict"]
    assert own[2]["load_factor"] == pytest.approx(single["load_factor"], rel=1e-6) and own[2]["load_basis"] == single["load_basis"]
    assert own[2]["load_factor"] == pytest.approx(2 * own[1]["load_factor"], rel=1e-6)
    assert envelope["verdict"]["load_factor"] == min(v["load_factor"] for v in own) == own[1]["load_factor"]


def test_superposition_of_two_cases(beam, envelope):
    """Linear analysis: both loads at once displace every point by the sum of the two cases."""
    s, fix, tip = beam
    both = run_fea(s, {"fixtures": fix, "loads": [{"faces": tip, **SIDE}, {"faces": tip, **DOWN}]})
    total = dec(envelope["cases"][0]["displacement"], 3) + dec(envelope["cases"][1]["displacement"], 3)
    got = dec(both["surface"]["displacement"], 3)
    assert np.abs(got - total).max() < 1e-4 * np.abs(got).max()


def test_case_errors(beam):
    s, fix, tip = beam
    ok = {"loads": [{"faces": tip, **DOWN}]}
    with pytest.raises(DesignError, match="At most 8"):
        run_fea(s, {"fixtures": fix, "cases": [{"name": f"c{i}", **ok} for i in range(9)]})
    with pytest.raises(DesignError, match="different names"):
        run_fea(s, {"fixtures": fix, "cases": [{"name": "a", **ok}, {"name": "a", **ok}]})
    with pytest.raises(DesignError, match="Empty: Add a load"):
        run_fea(s, {"fixtures": fix, "cases": [{"name": "a", **ok}, {"name": "Empty", "loads": []}]})
    with pytest.raises(DesignError, match="both fixed and loaded"):
        run_fea(s, {"fixtures": fix, "cases": [{"name": "a", "loads": [{"faces": fix, **DOWN}]}]})


def test_cases_with_self_weight_and_the_endpoint(beam):
    s, fix, tip = beam
    body = {"spec": s, "fixtures": fix, "quality": "coarse", "cases": [
        {"name": "Load", "loads": [{"faces": tip, **DOWN}]},
        {"name": "Weight only", "gravity": {"g": 1}}]}
    with TestClient(app) as c:
        r = c.post("/api/fea", json=body)
        assert r.status_code == 200, r.text
        out = r.json()
        assert [x["name"] for x in out["cases"]] == ["Load", "Weight only"]
        weight = out["cases"][1]["results"]
        assert weight["gravity_g"] == 1
        assert weight["body_force_n"] == pytest.approx(BL * BW * BH * PLA["density"] * 1e-6 * 9.80665, rel=1e-6)
        assert out["envelope"]["governing"] == "Load"
        # a single analysis without cases keeps its old shape
        single = c.post("/api/fea", json={"spec": s, "fixtures": fix, "quality": "coarse",
                                          "loads": [{"faces": tip, **DOWN}]}).json()
        assert "cases" not in single and "envelope" not in single and "case" not in single["results"]
