"""“Meet the requirements” (forge/solve.py; no AI): each step on a part where it decides, a set that
can't be met and says so, and solved values against a closed form or an independent analysis."""
import pytest

from forge import fea, solve as solve_mod
from forge.ai import RuleInterpreter
from forge.requirements import G, evaluate
from forge.solve import Cancelled, solve
from forge.spec import default_spec, resolve


def block(**params):
    s = default_spec("custom")
    s["params"].update({"base_shape": "box", "length": 40.0, "width": 20.0, "height": 10.0, **params})
    s["features"] = []
    return resolve(s).canonical()


def titles(out):
    return [s["title"] for s in out["steps"]]


def changed(out):
    return {c["param"]: c["to"] for c in out["changes"]}


def test_a_part_that_meets_everything_is_left_alone():
    out = solve(block(), {"max_mass_g": 10, "max_size_mm": [40, 20, 10]})
    assert out["passed"] and not out["changed"] and out["steps"] == [] and out["why"] == []


def test_mass_against_the_closed_form():
    # PLA block, 40 × 20 mm: m = 40 · 20 · h · 1.24 / 1000 ≤ 7 g  →  h ≤ 7.0565 mm
    out = solve(block(), {"max_mass_g": 7})
    h = 7 * 1000 / (40 * 20 * 1.24)
    assert out["passed"] and set(changed(out)) == {"height"} and h - 0.05 <= changed(out)["height"] <= h
    out = solve(block(), {"min_mass_g": 12})  # ≥ 12 g → h ≥ 12.097 mm
    h = 12 * 1000 / (40 * 20 * 1.24)
    assert out["passed"] and h <= changed(out)["height"] <= h + 0.05


def test_size_moves_only_the_dimension_that_is_over():
    out = solve(default_spec("mounting_plate"), {"max_size_mm": [90, 60, 4]})  # 100 × 60 × 4 mm
    assert out["passed"] and changed(out) == {"length": 90.0}
    out = solve(block(), {"min_size_mm": [50, 20, 10], "max_size_mm": [50, 20, 10]})
    assert out["passed"] and changed(out) == {"length": 50.0}


def test_material_and_required_parameters():
    out = solve(default_spec("bracket"), {"material": "nylon", "params": {"width": {"equals": 35}, "thickness": {"min": 5}}})
    assert out["passed"] and changed(out) == {"width": 35, "thickness": 5, "material": "nylon"}


def test_failed_check_is_fixed_by_the_design_review():
    s = default_spec("enclosure")
    s["params"]["wall"] = 1.0
    assert not evaluate(s, {"no_failed_checks": True})["passed"]
    out = solve(s, {"no_failed_checks": True})
    assert out["passed"] and titles(out) == ["Design review"] and changed(out)["wall"] > 1.0


def test_a_required_parameter_is_never_given_up():
    s = default_spec("enclosure")
    s["params"]["wall"] = 1.0
    out = solve(s, {"no_failed_checks": True, "params": {"wall": {"equals": 1.0}}})
    assert not out["passed"] and out["spec"]["params"]["wall"] == 1.0 and out["why"]


def test_load_is_sized_and_an_independent_analysis_agrees():
    s = default_spec("bracket")
    s["params"]["thickness"] = 2.0
    s = resolve(s).canonical()
    req = {"load": {"load_kg": 5, "min_safety_factor": 2}}
    out = solve(s, req)
    assert out["passed"] and set(changed(out)) == {"thickness"}

    def sf(t):  # set up here, not through the solver or the checker
        v = {**s, "params": {**s["params"], "thickness": t}}
        g = fea.suggest(v)
        r = fea.run_fea(v, {"fixtures": g["fixtures"], "quality": "fine",
                            "loads": [{"faces": g["load_faces"], "force_n": 5 * G, "direction": [0, 0, -1]}]})["results"]
        # sizing reaches the target by every figure, the hot spot's too (2026-12-09): the lowest of them
        return min(r[k] for k in ("safety_factor_p99", "safety_factor_section", "safety_factor_smooth") if r.get(k) is not None)

    t = changed(out)["thickness"]
    assert sf(t) >= 2 > sf(round(t - 0.3, 2))  # it holds, and not much less would


def test_what_can_not_be_met_is_said_with_the_lightest_part_found(monkeypatch):
    # no bracket of this kind holds 8 kg at 2 g; the variants are cut to one to keep the test short
    monkeypatch.setitem(solve_mod.VARIANTS, "bracket", lambda p: [("width 22.5 mm", {"width": 22.5})])
    events = []
    out = solve(default_spec("bracket"), {"max_mass_g": 2, "load": {"load_kg": 8, "min_safety_factor": 2}}, on_event=events.append)
    assert not out["passed"] and out["verdict"]["met"] == 1
    rows = {r["requirement"]: r for r in out["verdict"]["results"]}
    assert rows["load.min_safety_factor"]["passed"] and not rows["max_mass_g"]["passed"]
    assert "can't both be met" in out["why"][0] and f"{rows['max_mass_g']['value']:.1f} g" in out["why"][0]
    assert any(e["type"] == "working" for e in events) and [e for e in events if e["type"] == "step"] == out["steps"]


def test_parts_it_can_not_size_or_change_say_so():
    out = solve(default_spec("wheel"), {"part_type": "bracket"})
    assert not out["passed"] and not out["changed"] and "new design" in out["why"][0]


def test_stopping_ends_it():
    n = [0]

    def cancel():
        n[0] += 1
        return n[0] > 4
    s = default_spec("bracket")
    s["params"]["thickness"] = 1.5
    with pytest.raises(Cancelled):
        solve(s, {"load": {"load_kg": 8, "min_safety_factor": 2}}, cancel=cancel)
    assert n[0] == 5  # at the first look after the stop


def test_the_bore_of_a_tube_is_its_inside():  # development brief d10
    for m in ("a tube 30 mm outside diameter with a 12 mm bore, 10 mm tall", "a ring 30 mm in diameter, 10 mm tall with a 12 mm hole"):
        s = RuleInterpreter().interpret(m, None).spec
        assert (s["params"]["base_shape"], s["params"]["inner_diameter"], s["params"]["diameter"], s["features"]) == ("tube", 12, 30, []), m


def test_a_wheel_too_heavy_is_thinned_and_still_checked_under_its_load():
    """The sizing search doesn't cover a wheel; its mass can still come down."""
    s = RuleInterpreter().interpret("Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaft", None).spec
    req = {"max_mass_g": 25, "load": {"load_kg": 5, "min_safety_factor": 2}}
    assert not evaluate(s, {"max_mass_g": 25})["passed"]
    out = solve(s, req)
    assert out["passed"] and evaluate(out["spec"], req)["passed"], out["why"]


def test_a_wheel_thinned_too_far_for_its_load_is_put_back(monkeypatch):
    s = RuleInterpreter().interpret("Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaft", None).spec
    monkeypatch.setattr(solve_mod.reqs, "load_rows", lambda *a: {"rows": [{"passed": False}]})
    sv = solve_mod._Solver(resolve(s).canonical(), {"max_mass_g": 25, "load": {"load_kg": 5, "min_safety_factor": 2}}, lambda e: None, lambda: False, 60)
    before = sv.cur
    sv.carry_load()
    assert sv.cur == before and any("put back" in w for w in sv.why) and len(sv.steps) == 2


@pytest.mark.parametrize("msg,dims,material", [
    ("mounting plate 100 x 80 mm in PLA", (100, 80), "pla"),
    ("mounting plate 100x80 in PLA", (100, 80), "pla"),
    ("mounting plate 100x80 in black PETG", (100, 80), "petg"),
    ("mounting plate 100x80 mm in black", (100, 80), "pla"),
    ("mounting plate 100x80 in aluminum with 4 holes", (100, 80), "al6061"),
    ("mounting plate 5 x 3 in", (127, 76.2), "pla"),
    ("mounting plate 5 x 3 in in PLA", (127, 76.2), "pla"),
    ("a 5 x 3 in PLA mounting plate", (127, 76.2), "pla"),
    ("a 5 x 3 in PLA plate", (127, 76.2), "pla"),
])
def test_in_before_a_material_is_not_inches(msg, dims, material):
    s = RuleInterpreter().interpret(msg, None).spec
    assert (s["params"]["length"], s["params"]["width"], s["material"]) == (pytest.approx(dims[0]), pytest.approx(dims[1]), material)
