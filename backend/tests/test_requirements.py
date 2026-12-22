"""forge.requirements.evaluate: each requirement kind passing and failing on parts whose numbers have
a closed form (a plain PLA block: size, volume × density), the boundaries, and every refusal."""
import pytest

from forge import fea
from forge.engine import DesignError
from forge.requirements import derived_number, evaluate, strength_setup
from forge.spec import default_spec

# 40 × 20 × 10 mm PLA block: V = 8000 mm³, ρ = 1.24 g/cm³ → m = 9.92 g exactly
L, W, H, RHO = 40.0, 20.0, 10.0, 1.24
MASS = L * W * H * RHO / 1000


def block(**params):
    s = default_spec("custom")
    s["params"].update({"base_shape": "box", "length": L, "width": W, "height": H, **params})
    s["features"] = []
    return s


@pytest.fixture(scope="module")
def spec():
    return block()


def rows(out):
    return {r["requirement"]: r for r in out["results"]}


def refused(spec, req, *fragments):
    with pytest.raises(DesignError) as e:
        evaluate(spec, req)
    text = " ".join([str(e.value), *e.value.errors])
    for f in fragments:
        assert f in text, text
    return e.value


def test_mass_and_size_against_closed_form(spec):
    out = evaluate(spec, {"max_mass_g": 10.0, "min_mass_g": 9.0, "max_size_mm": [10.5, 40.5, 20.5],
                          "min_size_mm": [9.5, 19.5, 39.5]})
    assert out["ok"] and out["passed"] and out["met"] == out["total"] == 4
    r = rows(out)
    assert r["max_mass_g"]["value"] == pytest.approx(MASS, rel=1e-9)
    assert r["max_mass_g"]["measured"] == "9.92 g" and "volume × density" in r["max_mass_g"]["how"]
    assert r["max_size_mm"]["value"] == pytest.approx([L, W, H], abs=1e-6)  # largest first
    assert "orientation" in r["max_size_mm"]["how"]
    assert out["measured"]["mass_g"] == round(MASS, 2) and out["spec"]["template"] == "custom"

    out = evaluate(spec, {"max_mass_g": 9.0, "max_size_mm": [40, 20, 9.5], "min_size_mm": [41, 1, 1]})
    assert not out["passed"] and out["met"] == 0 and out["total"] == 3
    assert not evaluate(spec, {"min_mass_g": 10.0})["passed"]


def test_boundaries_are_inclusive(spec):
    # exactly the closed-form mass and size pass; a hair less (or more) does not
    out = evaluate(spec, {"max_mass_g": MASS, "min_mass_g": MASS, "max_size_mm": [L, W, H], "min_size_mm": [H, L, W]})
    assert out["passed"], out["results"]
    out = evaluate(spec, {"max_mass_g": MASS - 1e-6, "max_size_mm": [L - 1e-6, W, H]})
    assert out["met"] == 0 and out["total"] == 2
    out = evaluate(spec, {"min_mass_g": MASS + 1e-6, "min_size_mm": [L, W, H + 1e-6]})
    assert out["met"] == 0 and out["total"] == 2


def test_part_type_material_params(spec):
    out = evaluate(spec, {"part_type": "custom", "material": "pla",
                          "params": {"length": {"min": 39.9, "max": 40.1}, "base_shape": {"equals": "box"},
                                     "height": {"equals": 10}}})
    assert out["passed"] and out["total"] == 5
    out = evaluate(spec, {"material": "petg", "params": {"length": {"max": 39.99}, "base_shape": {"equals": "cylinder"}}})
    assert out["met"] == 0 and out["total"] == 3
    # a part of another type fails part_type, and the other type's parameters, without being refused
    out = evaluate(spec, {"part_type": "bracket", "params": {"thickness": {"min": 1}}})
    r = rows(out)
    assert not r["part_type"]["passed"] and not r["params.thickness"]["passed"] and "not a bracket" in r["params.thickness"]["measured"]


def test_checks(spec):
    out = evaluate(spec, {"no_failed_checks": True, "no_warnings": True, "checks_pass": ["orientation", "mesh"]})
    assert out["passed"] and out["total"] == 4
    # a block too thin for FDM: the custom part's height check fails (0.5 mm < its minimum wall)
    thin = block(height=0.5)
    out = evaluate(thin, {"no_failed_checks": True, "no_warnings": True, "checks_pass": ["wall_raycast"]})
    r = rows(out)
    assert not r["no_failed_checks"]["passed"] and "wall_raycast" in r["no_failed_checks"]["measured"]
    assert not r["no_warnings"]["passed"] and not r["checks_pass.wall_raycast"]["passed"]
    # false means "not required": no row
    assert evaluate(spec, {"no_failed_checks": False, "max_mass_g": 100})["total"] == 1


def test_derived_values():
    # spur gear defaults: module 1.5? the pitch diameter is m·z, the template's own closed form
    s = default_spec("spur_gear")
    p = s["params"]
    pitch = p["module"] * p["teeth"]
    out = evaluate(s, {"derived": {"Pitch diameter": {"min": pitch - 0.001, "max": pitch + 0.001}}})
    assert out["passed"] and rows(out)["derived.Pitch diameter"]["value"] == pytest.approx(pitch)
    out = evaluate(s, {"derived": {"Pitch diameter": {"min": pitch + 0.01}}})
    assert not out["passed"]
    pair = default_spec("gear_pair")
    out = evaluate(pair, {"derived": {"Ratio": {"min": 2.95, "max": 3.05}}})
    assert out["passed"]  # 'Ratio': '3.0000 : 1'
    out = evaluate(pair, {"derived": {"Ratio": {"equals": 3}}})
    assert out["passed"]


def test_derived_number():
    assert derived_number("36.0 mm") == 36.0 and derived_number("Ø3.4 mm") == 3.4 and derived_number("3.0000 : 1") == 3.0
    assert derived_number("1.12 %") == 1.12 and derived_number(2.5) == 2.5
    assert derived_number("66.52 × 50 mm") is None and derived_number("M8×1.25 (ISO coarse)") is None


def test_load_on_the_fine_mesh_matches_check_strength(spec):
    force = 100.0
    out = evaluate(spec, {"load": {"force_n": force, "min_safety_factor": 2.0, "max_deflection_mm": 1.0}})
    assert out["passed"] and out["total"] == 2
    r = rows(out)
    sf = r["load.min_safety_factor"]["value"]
    # the same analysis check_strength runs, on the fine mesh
    g = fea.suggest(out["spec"])
    ref = fea.run_fea(out["spec"], strength_setup(g, force, "fine"))
    assert sf == ref["results"]["safety_factor_p99"]
    assert r["load.max_deflection_mm"]["value"] == ref["results"]["max_displacement_mm"]
    assert "quality 'fine'" in out["strength"]["mesh"] and "fine mesh" in r["load.min_safety_factor"]["how"]
    # independent bound: uniform compression σ = F / A = 0.125 MPa → SF = 50 / 0.125 = 400; the fixed
    # base and the 99th percentile can only raise the stress (Poisson restraint), never far
    assert 0.7 * 400 < sf <= 1.01 * 400
    # the same load fails a target above what was measured, and a deflection limit below it
    out = evaluate(spec, {"load": {"load_kg": force / 9.80665, "min_safety_factor": sf * 1.01,
                                   "max_deflection_mm": r["load.max_deflection_mm"]["value"] * 0.99}})
    assert out["met"] == 0 and out["total"] == 2


def test_load_on_a_part_without_fea_fails_with_the_reason():
    s = default_spec("threaded_fastener")
    out = evaluate(s, {"load": {"force_n": 100, "min_safety_factor": 2}})
    r = rows(out)["load.min_safety_factor"]
    assert not r["passed"] and r["measured"].startswith("not analysable")


def test_refusals(spec):
    refused(spec, {"max_mass": 10}, "Unknown requirement key", "'max_mass'")
    refused(spec, {}, "nothing to check")
    refused(spec, {"max_mass_g": None}, "nothing to check")
    refused(spec, [1, 2], "JSON object")
    refused(spec, {"max_mass_g": "10"}, "max_mass_g")
    refused(spec, {"max_mass_g": True}, "max_mass_g")
    refused(spec, {"max_mass_g": float("nan")}, "max_mass_g")
    refused(spec, {"min_mass_g": 5, "max_mass_g": 4}, "min_mass_g is larger")
    refused(spec, {"max_size_mm": [80, 40]}, "max_size_mm")
    refused(spec, {"min_size_mm": [80, 40, -1]}, "min_size_mm")
    refused(spec, {"part_type": "spaceship"}, "unknown part type")
    refused(spec, {"material": "unobtainium"}, "unknown material")
    refused(spec, {"load": 5}, "load: must be an object")
    refused(spec, {"load": {"load_kg": 1, "force_n": 9, "min_safety_factor": 2}}, "exactly one")
    refused(spec, {"load": {"min_safety_factor": 2}}, "exactly one")
    refused(spec, {"load": {"load_kg": 1}}, "min_safety_factor and/or max_deflection_mm")
    refused(spec, {"load": {"load_kg": -1, "min_safety_factor": 2}}, "positive")
    refused(spec, {"load": {"force_n": 2e6, "min_safety_factor": 2}}, "at most")
    refused(spec, {"load": {"force_n": 10, "min_sf": 2}}, "unknown key", "'min_sf'")
    refused(spec, {"no_warnings": "yes"}, "true or false")
    refused(spec, {"checks_pass": "orientation"}, "checks_pass")
    refused(spec, {"checks_pass": []}, "checks_pass")
    refused(spec, {"checks_pass": ["print_orientation"]}, "no check 'print_orientation'", "orientation")
    # another part type's check ids are judged against that part type
    refused(spec, {"part_type": "bracket", "checks_pass": ["nope"]}, "no check 'nope'")
    out = evaluate(spec, {"part_type": "bracket", "checks_pass": ["edge_dist"]})
    assert not rows(out)["checks_pass.edge_dist"]["passed"]
    refused(spec, {"params": {"hole_diameter": {"min": 4}}}, "no parameter 'hole_diameter'", "length")
    refused(spec, {"params": {"length": {"low": 4}}}, "unknown key")
    refused(spec, {"params": {"length": {"min": 5, "max": 4}}}, "larger than")
    refused(spec, {"params": {"length": {"min": 4, "equals": 4}}}, "not both")
    refused(spec, {"params": {"length": {}}}, "params.length")
    refused(spec, {"params": {"base_shape": {"min": 1}}}, "only 'equals'")
    refused(spec, {"params": []}, "params")
    refused(spec, {"derived": {"ratio": {"min": 1}}}, "no derived value", "no derived values")
    refused(default_spec("enclosure"), {"derived": {"Internal L × W × H": {"min": 1}}}, "only 'equals'")
    refused(default_spec("gear_pair"), {"derived": {"ratio": {"min": 1}}}, "'Ratio'")
    # every problem is named at once
    e = refused(spec, {"max_mass_g": "x", "material": "steel?"})
    assert len(e.errors) == 2
    # an invalid spec is refused too
    refused({"template": "custom", "params": {"length": -5}}, {"max_mass_g": 1}, "")


def test_requirements_that_check_nothing_are_refused(spec):
    """{"no_warnings": false} grades nothing; "0 of 0 met" must never read as passed (review, 2026-12-05)."""
    from forge.requirements import _equals
    refused(spec, {"no_warnings": False}, "check nothing")
    refused(spec, {"no_failed_checks": False, "no_warnings": False, "max_mass_g": None}, "check nothing")
    refused(spec, {}, "nothing to check")  # as before
    assert evaluate(spec, {"no_warnings": False, "no_failed_checks": True})["total"] == 1
    # a yes/no value is not the number 1
    assert not _equals(True, 1) and not _equals(1, True) and not _equals(0, False)
    assert _equals(True, True) and _equals(2, 2.0) and _equals("a", "a")
