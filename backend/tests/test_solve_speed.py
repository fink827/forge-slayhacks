"""The solver's speed-ups change nothing it answers (2026-12-11): an analysis of the same design, supports
and load is run once inside `fea.search_scope()`, and the analyses there use the strong preconditioner.
Both are checked against the plain run on a small bracket; the development brackets' chosen dimensions
are pinned from docs/evidence/solver/ (recorded before the change, 8 kg and 10 kg briefs d01 and d09)."""
import copy
import json
import os
import time

import pytest

from forge import fea
from forge.requirements import G
from forge.spec import default_spec, resolve


def _setup(v, force=5 * G, quality="coarse"):
    g = fea.suggest(v)
    return {"fixtures": g["fixtures"], "quality": quality,
            "loads": [{"faces": g["load_faces"], "force_n": force, "direction": g["direction"]}]}


def _bracket():
    s = default_spec("bracket")
    s["params"]["thickness"] = 2.5
    return resolve(s).canonical()


def _figures(r):
    return {k: v for k, v in r["results"].items() if isinstance(v, float)}


def test_a_repeated_analysis_is_run_once_and_answers_the_same():
    v = _bracket()
    plain = fea.run_fea(v, _setup(v))
    with fea.search_scope() as sc:
        first = fea.run_fea(v, _setup(v))
        t = time.perf_counter()
        again = fea.run_fea(copy.deepcopy(v), _setup(v))
        repeat_s = time.perf_counter() - t
        assert sc["hits"] == 1
    assert again == first
    assert repeat_s < 0.5 * first["timing_ms"]["total"] / 1000 + 0.5  # a lookup, not an analysis
    # the strong preconditioner: the same answers as the plain run to far below any figure that is read
    a, b = _figures(plain), _figures(first)
    assert a.keys() == b.keys()
    for k in a:
        assert b[k] == pytest.approx(a[k], rel=1e-7, abs=1e-9), k


def test_a_different_load_or_quality_is_not_a_repeat():
    v = _bracket()
    with fea.search_scope() as sc:
        a = fea.run_fea(v, _setup(v, 5 * G))
        b = fea.run_fea(v, _setup(v, 6 * G))
        assert sc["hits"] == 0
        assert b["results"]["p99_von_mises_mpa"] > a["results"]["p99_von_mises_mpa"]
        c = fea.run_fea({**v, "params": {**v["params"], "thickness": 2.6}}, _setup(v, 5 * G))
        assert sc["hits"] == 0 and c["results"]["mass_g"] != a["results"]["mass_g"]


def test_a_result_taken_from_the_scope_can_not_be_changed_by_its_caller():
    v = _bracket()
    with fea.search_scope():
        a = fea.run_fea(v, _setup(v))
        a["results"]["p99_von_mises_mpa"] = -1
        assert fea.run_fea(v, _setup(v))["results"]["p99_von_mises_mpa"] > 0


def test_the_scope_ends_with_the_block():
    with fea.search_scope():
        pass
    assert fea._SCOPE.get() is None


def test_sizing_inside_the_scope_gives_the_same_size_and_safety_factor():
    spec = default_spec("bracket")
    plain = fea.optimize(spec, 49.05, 2.0)
    with fea.search_scope():
        fast = fea.optimize(spec, 49.05, 2.0)
    assert fast["to"] == plain["to"] and fast["spec"] == plain["spec"] and fast["decided_by"] == plain["decided_by"]
    assert fast["final"]["sf"] == pytest.approx(plain["final"]["sf"], rel=1e-7)
    assert len(fast["evaluations"]) == len(plain["evaluations"])


# what the solver chose for the development brackets before the speed-up (docs/evidence/solver/dev.json)
@pytest.mark.skipif(not os.environ.get("FORGE_SLOW_TESTS"), reason="about 3 minutes each: set FORGE_SLOW_TESTS=1")
@pytest.mark.parametrize("brief", ["d01-bracket-light", "d09-gusset-bracket"])
def test_the_development_brackets_are_sized_as_before(brief):
    from forge.ai import RuleInterpreter
    from forge.solve import solve
    from forge.spec import default_spec as dflt

    here = os.path.dirname(os.path.abspath(__file__))
    briefs = json.load(open(os.path.join(here, "..", "scripts", "agent_briefs", "dev.json")))["briefs"]
    b = next(x for x in briefs if x["id"] == brief)
    pinned = json.load(open(os.path.join(here, "solve_speed_pins.json")))[brief]
    req = b["requirements"]
    res = RuleInterpreter().interpret(b["request"], None)
    start = res.spec if res.spec and not res.errors and res.spec["template"] == req["part_type"] else dflt(req["part_type"])
    out = solve(start, req)
    assert out["passed"]
    assert out["spec"]["params"] == pinned["params"]
    assert [s["title"] for s in out["steps"]] == pinned["steps"]


# --- review of 2026-12-11 (docs/evidence/solver/remeasured-2026-12-11-speed.md) ---------------------------------
def _gravity_setup(v, direction):
    g = fea.suggest(v)
    return {"fixtures": g["fixtures"], "quality": "coarse", "gravity": {"g": 1.0, "direction": direction}, "loads": []}


def test_gravity_directions_that_print_alike_are_not_one_case():
    import numpy as np

    v = _bracket()
    with fea.search_scope() as sc, np.printoptions(precision=0):
        a = fea.run_fea(v, _gravity_setup(v, np.array([0.1, 0.0, -1.0])))
        b = fea.run_fea(v, _gravity_setup(v, np.array([0.4, 0.0, -1.0])))
        assert sc["hits"] == 0
    assert a["results"]["reaction_n"] != b["results"]["reaction_n"] if "reaction_n" in a["results"] else a != b


def test_a_value_the_key_can_not_encode_is_not_cached():
    import numpy as np

    v = _bracket()
    with fea.search_scope() as sc:
        fea.run_fea(v, _gravity_setup(v, np.array([0.0, 0.0, -1.0])))
        with pytest.raises((ValueError, TypeError)):  # as outside the scope: the string is not a direction
            fea.run_fea(v, _gravity_setup(v, "[ 0.  0. -1.]"))
        assert sc["hits"] == 0


def test_quality_is_part_of_the_case():
    v = _bracket()
    with fea.search_scope() as sc:
        a = fea.run_fea(v, _setup(v, quality="coarse"))
        b = fea.run_fea(v, _setup(v, quality="normal"))
        assert sc["hits"] == 0 and a["mesh"]["elements"] != b["mesh"]["elements"]


def test_solve_itself_opens_the_scope_and_uses_the_strong_preconditioner(monkeypatch):
    """Through the public entry point: every analysis `solve()` runs asks for the strong preconditioner,
    and none is run twice (a plain solver, or no scope, fails this)."""
    from forge.solve import solve

    modes, seen = [], []
    real_solver, real_run = fea._solver, fea.run_fea

    def spy_solver(*a, **k):
        modes.append(k.get("many", False))
        return real_solver(*a, **k)

    def spy_run(spec, setup):
        seen.append((spec["params"].get("thickness"), setup.get("quality")))
        return real_run(spec, setup)

    monkeypatch.setattr(fea, "_solver", spy_solver)
    monkeypatch.setattr(fea, "run_fea", spy_run)
    s = default_spec("bracket")
    s["params"]["thickness"] = 2.0
    out = solve(resolve(s).canonical(), {"load": {"load_kg": 5, "min_safety_factor": 2}})
    assert out["passed"]
    assert modes and all(modes)
    assert len(seen) > len(modes)  # the repeats were asked for and answered from the scope (the confirmation and the final check)
    # outside solve(): the plain solver, exactly as before
    modes.clear()
    v = _bracket()
    real_run(v, _setup(v))
    assert modes == [False]


def test_a_case_label_that_prints_differently_is_not_replayed():
    """The key sorts mapping keys, but the label is `str()` of the name, which keeps their order."""
    v = _bracket()
    g = fea.suggest(v)
    loads = [{"faces": g["load_faces"], "force_n": 10, "direction": g["direction"]}]

    def setup(name):
        return {"fixtures": g["fixtures"], "quality": "coarse", "cases": [{"name": name, "loads": loads}]}

    a, b = {"x": 1, "y": 2}, {"y": 2, "x": 1}
    with fea.search_scope() as sc:
        first = fea.run_fea(v, setup(a))
        second = fea.run_fea(v, setup(b))
        assert sc["hits"] == 0
    assert first["cases"][0]["name"] == str(a) and second["cases"][0]["name"] == str(b)
