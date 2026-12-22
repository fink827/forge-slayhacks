"""Sliding supports and pins, against closed forms: a confined bar (uniaxial strain), a
fixed–guided beam (static and natural frequency), and supports that don't hold the part."""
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
E, NU = float(PLA["e_mpa"]), float(PLA["nu"])
RHO = float(PLA["density"]) * 1e-9          # t/mm³


def dec(s, k):
    return np.frombuffer(base64.b64decode(s), np.float32).reshape(-1, k)


def box(L, W, H, feats=()):
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=L, width=W, height=H)
    s["features"] = list(feats)
    s["material"] = "pla"
    return s


def faces(s, pred):
    _, (c, *_) = build_components(s)
    return [i for i, f in enumerate(c.shape.Faces()) if pred(f.Center(), f)]


def test_confined_bar_is_in_uniaxial_strain():
    """A bar pushed on one end with every other face on a sliding support cannot spread
    sideways: δ = F·L / (A·M) with the constrained modulus M = E(1−ν) / ((1+ν)(1−2ν)), and the
    side walls carry ν/(1−ν) of the axial stress."""
    L, W, H, F = 40.0, 10.0, 10.0, 1000.0
    s = box(L, W, H)
    pushed = faces(s, lambda c, f: abs(c.x - L / 2) < 1e-6)
    rest = faces(s, lambda c, f: abs(c.x - L / 2) > 1e-6)
    r = run_fea(s, {"sliders": rest, "loads": [{"faces": pushed, "force_n": F, "direction": "normal"}]})
    M = E * (1 - NU) / ((1 + NU) * (1 - 2 * NU))
    assert r["results"]["max_displacement_mm"] == pytest.approx(F * L / (W * H * M), rel=2e-3)
    sx = F / (W * H)
    vm = dec(r["surface"]["von_mises"], 1)[:, 0]
    assert vm == pytest.approx(sx * (1 - 2 * NU) / (1 - NU), rel=5e-3)        # σx − σ_lateral, everywhere
    res = r["results"]
    assert res["equilibrium_error"] < 1e-6 and res["reaction_n"] == pytest.approx([F, 0, 0], abs=1e-3)
    assert any("Sliding supports hold their faces only against moving in or out" in n for n in r["notes"])
    # the same bar merely fixed at the far end is softer: it can bulge sideways
    free = run_fea(s, {"fixtures": faces(s, lambda c, f: abs(c.x + L / 2) < 1e-6),
                       "loads": [{"faces": pushed, "force_n": F, "direction": "normal"}]})
    assert free["results"]["max_displacement_mm"] > 1.3 * r["results"]["max_displacement_mm"]


def test_fixed_guided_beam_under_its_own_weight():
    """One end fixed, the other end face on a sliding support: it can move sideways but not tilt
    (a guided end). Under a uniform load w the tip moves w·L⁴/(24·E·I), a third of a cantilever's
    w·L⁴/(8·E·I); both plus the shear term w·L²/(2·κ·G·A)."""
    L, b, h, g = 100.0, 10.0, 10.0, 200.0
    s = box(L, b, h)
    left = faces(s, lambda c, f: abs(c.x + L / 2) < 1e-6)
    right = faces(s, lambda c, f: abs(c.x - L / 2) < 1e-6)
    grav = {"g": g, "direction": [0, 0, -1]}
    guided = run_fea(s, {"fixtures": left, "sliders": right, "gravity": grav})
    canti = run_fea(s, {"fixtures": left, "gravity": grav})
    w = float(PLA["density"]) * 1e-6 * 9.80665 * g * b * h                  # N/mm
    I, A, G = b * h ** 3 / 12, b * h, E / (2 * (1 + NU))
    shear = w * L ** 2 / (2 * (5 / 6) * G * A)
    assert guided["results"]["max_displacement_mm"] == pytest.approx(w * L ** 4 / (24 * E * I) + shear, rel=0.03)
    assert canti["results"]["max_displacement_mm"] == pytest.approx(w * L ** 4 / (8 * E * I) + shear, rel=0.03)
    assert guided["results"]["equilibrium_error"] < 1e-6
    # the guided end carries no vertical force (it slides freely in z): the fixed end takes the weight
    assert guided["results"]["reaction_n"][2] == pytest.approx(w * L, rel=1e-6)


def test_fixed_guided_beam_frequency():
    """Clamped–guided beam: tan βL + tanh βL = 0, βL = 2.3650, so (βL)² = 5.5933."""
    L, W, H = 120.0, 6.0, 4.0
    s = box(L, W, H)
    left = faces(s, lambda c, f: abs(c.x + L / 2) < 1e-6)
    right = faces(s, lambda c, f: abs(c.x - L / 2) < 1e-6)
    r = modal(s, {"fixtures": left, "sliders": right, "modes": 2})
    f1 = 5.5933 / (2 * math.pi * L ** 2) * math.sqrt(E * H ** 2 / (12 * RHO))
    assert r["modes"][0]["frequency_hz"] == pytest.approx(f1, rel=0.02)
    assert r["modes"][0]["motion"][2] > 0.99 and r["rigid_body_modes"] == 0
    # between a cantilever (3.5160) and a clamped–clamped beam (22.3733)
    canti = modal(s, {"fixtures": left, "modes": 1})["modes"][0]["frequency_hz"]
    assert r["modes"][0]["frequency_hz"] / canti == pytest.approx(5.5933 / 3.5160, rel=0.02)


def test_supports_that_do_not_hold_the_part_are_refused_by_name():
    s = box(40, 10, 10)
    bottom = faces(s, lambda c, f: abs(c.z) < 1e-6)
    side = faces(s, lambda c, f: abs(c.y + 5) < 1e-6)
    end = faces(s, lambda c, f: abs(c.x + 20) < 1e-6)
    top = faces(s, lambda c, f: abs(c.z - 10) < 1e-6)
    load = [{"faces": top, "force_n": 50, "direction": [0, 0, -1]}]
    with pytest.raises(DesignError, match="free to (slide along [XY]|turn about an axis along Z)"):
        run_fea(s, {"sliders": bottom, "loads": load})                       # a block resting on a table can slide and spin
    with pytest.raises(DesignError, match="free to slide along X"):
        run_fea(s, {"sliders": bottom + side, "loads": load})                # a fence along one side still lets it slide
    r = run_fea(s, {"sliders": bottom + side + end, "loads": load})          # table, fence and end stop: held
    assert r["results"]["equilibrium_error"] < 1e-6
    # plain compression, free to spread away from the fence and the stop: ε = σ/E downwards, ν·ε sideways,
    # so the far top corner moves ε·√(H² + (ν·L)² + (ν·W)²)
    eps = 50 / (40 * 10) / E
    assert r["results"]["max_displacement_mm"] == pytest.approx(eps * math.sqrt(10 ** 2 + (NU * 40) ** 2 + (NU * 10) ** 2), rel=5e-3)


def test_a_bore_on_a_sliding_support_is_a_pin():
    """A link with a hole near one end. On the pin alone it can turn about the pin and slide
    along it; resting on a table as well it can still turn; a fence along one side holds it."""
    hole = {"op": "hole", "x": -20, "y": 0, "diameter": 8}
    s = box(60, 20, 10, [hole])
    bore = faces(s, lambda c, f: f.geomType() == "CYLINDER")
    bottom = faces(s, lambda c, f: abs(c.z) < 1e-6 and f.geomType() == "PLANE")
    side = faces(s, lambda c, f: abs(c.y + 10) < 1e-6)
    tip = faces(s, lambda c, f: abs(c.x - 30) < 1e-6)
    assert len(bore) == 1
    load = [{"faces": tip, "force_n": 100, "direction": [0, -1, 0]}]
    with pytest.raises(DesignError, match="free to"):
        run_fea(s, {"sliders": bore, "loads": load})
    with pytest.raises(DesignError, match="free to turn about an axis along Z"):
        run_fea(s, {"sliders": bore + bottom, "loads": load})                # exactly free: the pin's normal is the true radial one
    r = run_fea(s, {"sliders": bore + bottom + side, "loads": load})
    res = r["results"]
    assert res["equilibrium_error"] < 1e-6
    assert res["reaction_n"] == pytest.approx([0, 100, 0], abs=1e-2)         # the pin and the fence share the push
    assert res["max_displacement_mm"] < 0.5                                   # it bends; it doesn't spin away


def test_validation_and_endpoint():
    s = box(40, 10, 10)
    bottom = faces(s, lambda c, f: abs(c.z) < 1e-6)
    top = faces(s, lambda c, f: abs(c.z - 10) < 1e-6)
    with pytest.raises(DesignError, match="both fixed and on a sliding support"):
        run_fea(s, {"fixtures": bottom, "sliders": bottom, "loads": [{"faces": top, "force_n": 1, "direction": [0, 0, -1]}]})
    with pytest.raises(DesignError, match="both on a sliding support and loaded"):
        run_fea(s, {"fixtures": bottom, "sliders": top, "loads": [{"faces": top, "force_n": 1, "direction": [0, 0, -1]}]})
    with pytest.raises(DesignError, match="Pick at least one fixed face"):
        run_fea(s, {"loads": [{"faces": top, "force_n": 1, "direction": [0, 0, -1]}]})
    gear = default_spec("spur_gear")                      # tooth flanks are neither flat nor round
    flank = faces(gear, lambda c, f: f.geomType() == "EXTRUSION")[:1]
    bore = faces(gear, lambda c, f: f.geomType() == "CYLINDER" and math.hypot(c.x, c.y) < 1e-6)
    with pytest.raises(DesignError, match="flat faces and on round bores"):
        run_fea(gear, {"fixtures": bore, "sliders": flank, "gravity": {"g": 1}, "quality": "coarse"})
    side = faces(s, lambda c, f: abs(c.y + 5) < 1e-6)
    end = faces(s, lambda c, f: abs(c.x + 20) < 1e-6)
    with TestClient(app) as c:
        body = {"spec": s, "sliders": bottom + side + end, "quality": "coarse",
                "loads": [{"faces": top, "force_n": 50, "direction": [0, 0, -1]}]}
        r = c.post("/api/fea", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["results"]["reaction_n"][2] == pytest.approx(50, abs=1e-3)
        r = c.post("/api/fea", json={**body, "sliders": bottom})
        assert r.status_code == 422 and "free to" in r.text
        r = c.post("/api/fea/modal", json={"spec": s, "sliders": bottom, "modes": 2, "quality": "coarse"})
        assert r.status_code == 200 and r.json()["rigid_body_modes"] == 3      # slide in x and y, spin about z
