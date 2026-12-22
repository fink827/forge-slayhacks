"""Snap-fit clip: the beam formulas, their agreement with the finite-element model of the same
part, and the checks that depend on the material."""
import base64
import math

import numpy as np
import pytest

from forge.engine import build_components, build_design
from forge.fea import run_fea
from forge.materials import get_material
from forge.spec import default_spec, resolve
from forge.templates.snap_fit import snap_math


def dec(b, k):
    return np.frombuffer(base64.b64decode(b), np.float32).reshape(-1, k)


def sf(material="petg", **over):
    s = default_spec("snap_fit")
    s["material"] = material
    s["params"].update(over)
    return s


def test_formulas_worked_example():
    """L = 20, h = 2, b = 8, y = 1.5 in PETG (E = 2100 MPa), μ = 0.3, 30° lead-in."""
    m = snap_math(2.0, 8.0, 20.0, 1.5, 2100.0, 0.3, 30.0, 90.0)
    assert m["strain"] == pytest.approx(1.5 * 2.0 * 1.5 / 400)            # 1.125 %
    P = 2100 * 8 * 8 * 1.5 / (4 * 8000)                                    # E·b·h³·y / (4·L³) = 6.3 N
    assert m["deflection_force_n"] == pytest.approx(P) and P == pytest.approx(6.3)
    # the same force from the strain form b·h²·E·ε / (6·L)
    assert m["deflection_force_n"] == pytest.approx(8 * 4 * 2100 * m["strain"] / (6 * 20))
    t = math.tan(math.radians(30))
    assert m["mating_force_n"] == pytest.approx(P * (0.3 + t) / (1 - 0.3 * t))
    assert math.isinf(m["separation_force_n"])                             # a 90° catch face locks
    # a 45° return face releases; friction 1.0 at 45° locks (μ·tan β = 1)
    assert snap_math(2, 8, 20, 1.5, 2100, 0.3, 30, 45)["separation_force_n"] == pytest.approx(P * 1.3 / 0.7)
    assert math.isinf(snap_math(2, 8, 20, 1.5, 2100, 1.0, 30, 45)["separation_force_n"])


def test_fea_agrees_with_the_beam_formula():
    """Push the hook sideways with the formula's deflection force: the finite-element model of
    the built clip must deflect by about the undercut. The load sits on the hook's land, a
    little above the catch face, and the root is a filleted block, not an ideal clamp."""
    s = sf(root_fillet=0.0)
    p = resolve(s).params
    E = float(get_material("petg")["e_mpa"])
    m = snap_math(p["thickness"], p["width"], p["length"], p["undercut"], E, p["friction"], p["lead_angle"], p["return_angle"])
    _, (c,) = build_components(s)
    faces = c.shape.Faces()
    x_land = p["thickness"] + p["undercut"]
    land = [i for i, f in enumerate(faces) if abs(f.Center().x - x_land) < 1e-6 and f.Center().z > 0]  # the hook's outer land
    zmin = min(f.Center().z for f in faces)
    bottom = [i for i, f in enumerate(faces) if abs(f.Center().z - zmin) < 1e-6]
    assert len(land) == 1 and len(bottom) == 1
    r = run_fea(s, {"fixtures": bottom, "loads": [{"faces": land, "force_n": m["deflection_force_n"], "direction": [-1, 0, 0]}],
                    "quality": "fine"})
    # beam theory with the load at the land's mid-height: y′ = P·a²·(3·Ltip − a) / (6·E·I) at the tip
    a = p["length"] + 0.4 * p["undercut"] / 2
    I = p["width"] * p["thickness"] ** 3 / 12
    tip = a + (resolve(s).template._hook(p)["top"] - a)
    want = m["deflection_force_n"] * a ** 2 * (3 * tip - a) / (6 * E * I)
    assert r["results"]["max_displacement_mm"] == pytest.approx(want, rel=0.10)
    # and at the catch height that is the undercut, within the same margin
    assert want * (p["length"] / a) ** 2 * (3 * a - p["length"]) / (3 * tip - a) == pytest.approx(p["undercut"], rel=0.05)
    # bending stress on the beam's back face, 4 mm above the root (clear of the corner): σ = M·c / I
    P3, vm = dec(r["surface"]["positions"], 3), dec(r["surface"]["von_mises"], 1)[:, 0]
    band = (np.abs(P3[:, 0]) < 1e-4) & (np.abs(P3[:, 2] - 4.0) < 0.6) & (np.abs(P3[:, 1]) < 2.5)
    sigma = m["deflection_force_n"] * (a - 4.0) * (p["thickness"] / 2) / I
    assert band.sum() >= 3 and vm[band].mean() == pytest.approx(sigma, rel=0.05)
    # which is the formula's root strain scaled back along the beam: E·ε·(a − z)/L at z = 4
    assert sigma == pytest.approx(E * m["strain"] * (a - 4.0) / p["length"], rel=1e-9)


def test_clip_volume_is_base_plus_beam_plus_hook():
    s = sf(root_fillet=0.0)
    p = resolve(s).params
    _, (c,) = build_components(s)
    y, L, h, b = p["undercut"], p["length"], p["thickness"], p["width"]
    land, rise = 0.4 * y, y / math.tan(math.radians(30))
    hook = (y * land + 0.5 * y * rise) * b                      # 90° catch: a rectangle and a triangle
    want = p["base_length"] * b * p["base_height"] + h * (L + land + rise) * b + hook
    assert c.shape.Volume() == pytest.approx(want, rel=1e-9)


def test_strain_check_depends_on_the_material():
    def strain_check(material, **over):
        b = build_design(sf(material, **over))
        return next(c for c in b["analysis"]["checks"] if c["id"] == "snap_strain")

    petg = strain_check("petg")
    assert petg["status"] == "pass" and "1.12 %" in petg["detail"] and "2.38 %" in petg["detail"]  # 50 / 2100
    pla = strain_check("pla", undercut=2.5)           # 1.875 % against PLA's 50 / 3500 = 1.43 %
    assert pla["status"] == "warn" and "1.43 %" in pla["detail"] and "longer or thinner" in pla["detail"]
    assert strain_check("pla", undercut=3.5, length=18)["status"] == "fail"
    forces = next(c for c in build_design(sf())["analysis"]["checks"] if c["id"] == "snap_force")
    assert "P = 6.30 N" in forces["detail"]


def test_validation_and_release_text():
    assert any("more than half the beam length" in e for e in resolve(sf(undercut=11)).errors)
    assert any("root fillet is too large" in e for e in resolve(sf(root_fillet=2.0)).errors)
    b = build_design(sf(return_angle=45))
    rel = next(c for c in b["analysis"]["checks"] if c["id"] == "snap_release")
    assert "Pulls apart at about" in rel["detail"]
    assert "can't be pulled apart" in next(c for c in build_design(sf())["analysis"]["checks"] if c["id"] == "snap_release")["detail"]


def test_fea_preset_pushes_the_hook_sideways():
    from forge.fea import suggest

    g = suggest(sf())
    assert g["direction"] == [-1.0, 0.0, 0.0] and len(g["load_faces"]) == 1 and "pushed sideways" in g["description"]
