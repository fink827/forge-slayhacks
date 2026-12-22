"""Speed-ups of 2026-12-11 that must not change any result.

The analysis mesh: `fea._mesh_for` coarsens until a mesh fits its node budget. A size whose surface mesh
alone is over the budget is now skipped without meshing its volume (the volume mesh keeps every surface
node, so it would have been over too). These tests hold the new search to the old one: the same mesh,
array for array, on the shapes the live site analyses, including a part where no size meets the budget."""
from __future__ import annotations

import platform
import sys

import numpy as np
import pytest

from forge import fea
from forge.engine import build_components
from forge.spec import default_spec
from forge.systems import examples, strength
from forge.systems.view import _assemble


def _old_mesh_for(shape, quality, table=None, min_curvature=10, tries=6):
    """`fea._mesh_for` as it was before the speed-ups of 2026-12-11: every size meshed whole."""
    table = table or fea.QUALITY
    scale, curvature, budget = table.get(quality, table["normal"])
    h = fea._target_size(shape, scale)
    best = None
    for _ in range(tries):
        try:
            X, tets, surf = fea._mesh(shape, h, curvature)
        except Exception:
            break
        if best is None or len(X) < len(best[0]):
            best = (X, tets, surf, h)
        if len(X) <= budget * 1.25:
            break
        h *= 1.3
        curvature = max(min_curvature, int(curvature * 0.8))
    return best


def _same(a, b):
    (Xa, Ta, Sa, ha), (Xb, Tb, Sb, hb) = a, b
    assert ha == hb
    assert np.array_equal(Xa, Xb) and np.array_equal(Ta, Tb)
    assert sorted(Sa) == sorted(Sb)
    for k in Sa:
        assert np.array_equal(Sa[k][0], Sb[k][0]) and Sa[k][1] == Sb[k][1] and np.array_equal(Sa[k][2], Sb[k][2])
        assert np.array_equal(Sa.points[k], Sb.points[k])


@pytest.fixture(scope="module")
def deck_shape():
    built = _assemble(examples.robot_chassis())
    return strength.base_case(built, "deck", 2.0)["shape"]


@pytest.fixture(scope="module")
def bracket_shape():
    return build_components(default_spec("bracket"))[1][0].shape


def _count_volume_meshes(monkeypatch):
    """Counts the calls of `_mesh` that went on to mesh the volume."""
    calls = {"volume": 0, "surface_only": 0}
    real = fea._mesh

    def counted(*a, **k):
        try:
            out = real(*a, **k)
        except fea._TooManyNodes:
            calls["surface_only"] += 1
            raise
        calls["volume"] += 1
        return out

    monkeypatch.setattr(fea, "_mesh", counted)
    return calls


@pytest.mark.parametrize("quality", ["normal", "fine"])
def test_deck_mesh_is_the_same_and_oversized_volumes_are_skipped(deck_shape, quality, monkeypatch):
    old = _old_mesh_for(deck_shape, quality)
    calls = _count_volume_meshes(monkeypatch)
    new = fea._mesh_for(deck_shape, quality)
    _same(new, old)
    # both qualities: 4 volume meshes before; the first 2 sizes have too many nodes on the surface alone
    # (normal 12203 and 6850 against 4375; fine 24689 and 16883 against 11250; measured 2026-12-11)
    assert calls == {"volume": 2, "surface_only": 2}


def test_deck_coarse_where_no_size_meets_the_budget_gives_the_same_mesh(deck_shape, monkeypatch):
    """The coarse deck never gets under 2500 nodes in 6 sizes: the smallest of all of them is used."""
    old = _old_mesh_for(deck_shape, "coarse")
    assert len(old[0]) > fea.QUALITY["coarse"][2] * 1.25
    calls = _count_volume_meshes(monkeypatch)
    new = fea._mesh_for(deck_shape, "coarse")
    _same(new, old)
    assert calls["volume"] < 6


@pytest.mark.parametrize("quality", ["coarse", "normal", "fine"])
def test_bracket_mesh_is_the_same(bracket_shape, quality):
    _same(fea._mesh_for(bracket_shape, quality), _old_mesh_for(bracket_shape, quality))


def test_surface_first_then_volume_is_the_same_mesh_as_one_call(bracket_shape):
    a = fea._mesh(bracket_shape, 3.0, 18)
    b = fea._mesh(bracket_shape, 3.0, 18, max_nodes=10 ** 9)
    _same((*a, 3.0), (*b, 3.0))
    with pytest.raises(fea._TooManyNodes) as e:
        fea._mesh(bracket_shape, 3.0, 18, max_nodes=10)
    assert 10 < e.value.nodes <= len(a[0])


# ----------------------------------------------------------------------------- load cases solved at once
def test_load_cases_solved_at_once_give_exactly_the_one_at_a_time_result(monkeypatch):
    """The deck of the robot base: three load cases on one mesh. With the cases solved at the same time
    (one thread each) every number is the one a single thread computes, bit for bit."""
    built = _assemble(examples.robot_chassis())
    seen = []
    real = fea._solve_all

    def spy(solve, fs):
        seen.append((len(fs), min(len(fs), fea._threads())))
        return real(solve, fs)

    monkeypatch.setattr(fea, "_solve_all", spy)
    monkeypatch.setattr(fea, "_threads", lambda: 3)
    together = strength.check(built, "deck", 2.0, quality="coarse")
    monkeypatch.setattr(fea, "_threads", lambda: 1)
    alone = strength.check(built, "deck", 2.0, quality="coarse")
    assert seen == [(3, 3), (3, 1)]
    assert together["results"] == alone["results"] and together["detail"] == alone["detail"]
    assert together["status"] == alone["status"] == "pass"


# ----------------------------------------------------------------------------- the numbers stay those from before the speed-ups
# Recorded on 2026-12-11 by the version before these changes, strength.check(..., load factor 2, target 2).
# A single load case is solved exactly as before (bit for bit). Several cases on one mesh now use a stronger
# preconditioner (fea._solver `many`): it changes no test the solution must meet, so the numbers agree to
# rounding of the 1e-10 solver tolerance; 1e-7 is asked here.
# The records are from an Apple Silicon Mac. gmsh meshes the same part slightly differently on x86-64 Linux, and not
# the same on two Linux machines either (the deck: 2,928 vertices here, 2,690 on the website's server, 2,705 on
# GitHub's), so the recorded figures are checked only on the kind of machine that made them. Every machine runs the
# old code path and the new one and asks for the same numbers (test from pull request 19).
RECORDED_HERE = sys.platform == "darwin" and platform.machine() == "arm64"
BEFORE = {
    ("robot_chassis", "deck", "coarse"): (5.862009393871713, 1.1652621181082876, 0.3544634656467997, 2928),
    ("robot_chassis", "bracket_l", "coarse"): (9.465201668405532, 3.53092588890417, 1.1901365565521562, 1936),
    ("gear_reduction", "front", "coarse"): (0.8817423972022489, 0.2630946332909254, 0.0062110183897692685, 2291),
}


def _numbers(c):
    r = c["results"]
    return r["max_von_mises_mpa"], r["p99_von_mises_mpa"], r["max_displacement_mm"], r["mesh"]["vertices"]


def _the_same_numbers(c, before, exact):
    peak, p99, moved, vertices = before
    r = c["results"]
    assert c["status"] == "pass" and r["mesh"]["vertices"] == vertices
    rel = 0 if exact else 1e-7
    assert r["max_von_mises_mpa"] == pytest.approx(peak, rel=rel, abs=0)
    assert r["p99_von_mises_mpa"] == pytest.approx(p99, rel=rel, abs=0)
    assert r["max_displacement_mm"] == pytest.approx(moved, rel=rel, abs=0)


@pytest.mark.parametrize("key", list(BEFORE))
def test_strength_numbers_are_those_before_the_speed_ups(key, monkeypatch):
    """The check as it is now against the check as it was before the speed-ups (every mesh
    size meshed whole, one case at a time, the weaker preconditioner for every case), both run on this machine."""
    example, pid, quality = key
    exact = pid == "bracket_l"   # one load case: the same solver as before
    now = strength.check(_assemble(getattr(examples, example)()), pid, 2.0, 2.0, quality)
    if RECORDED_HERE:
        _the_same_numbers(now, BEFORE[key], exact)
    real_solver, used = fea._solver, []

    def solver_before(*a, many=False, **k):
        used.append(many)
        return real_solver(*a, **k)

    monkeypatch.setattr(fea, "_mesh_for", _old_mesh_for)
    monkeypatch.setattr(fea, "_solver", solver_before)
    monkeypatch.setattr(fea, "_threads", lambda: 1)
    before = strength.check(_assemble(getattr(examples, example)()), pid, 2.0, 2.0, quality)
    assert used, "the old path did not run: a stored result was returned"
    _the_same_numbers(now, _numbers(before), exact)


# ----------------------------------------------------------------------------- review fixes (Codex, 2026-12-11)
def test_load_cases_really_are_in_the_solver_at_the_same_time_and_come_back_in_order(monkeypatch):
    """A stub solver that waits at a barrier until all three cases are inside it: a one-at-a-time
    `_solve_all` never gets past the first case (the barrier times out instead of hanging). The cases
    leave in the opposite order to the one they were given; the results must still be in input order."""
    import threading
    import time

    barrier = threading.Barrier(3, timeout=10)
    prepared = []

    def solve(f):
        barrier.wait()                    # raises BrokenBarrierError unless 3 cases are in here at once
        time.sleep(0.05 * (3 - f[0]))     # the first case finishes last
        return f * 2

    solve.prepare = lambda: prepared.append(1)
    monkeypatch.setattr(fea, "_threads", lambda: 3)
    fs = [np.array([float(i), 10.0 + i]) for i in range(3)]
    out = fea._solve_all(solve, fs)
    assert [u.tolist() for u, _ in out] == [(f * 2).tolist() for f in fs]
    assert all(s >= 0 for _, s in out)
    assert prepared == [1]                # the shared preconditioner is built once, before the cases start


def _box_cases():
    import cadquery as cq
    from forge.materials import get_material

    shape = cq.Workplane("XY").box(40, 10, 10).val()
    X, tets, surf = fea._mesh(shape, 5.0, 12)
    faces = shape.Faces()
    fix = next(i for i, f in enumerate(faces) if f.Center().x < -20 + 1e-6)
    load = next(i for i, f in enumerate(faces) if f.Center().x > 20 - 1e-6)
    m = fea._match_faces(shape, surf, [fix, load])
    cases = [{"name": n, "loads": [{"tri": surf[m[load]][2], "force_n": F, "direction": d}], "gravity": None}
             for n, F, d in (("pull", 100.0, [1, 0, 0]), ("push", 50.0, [0, 0, -1]))]
    return X, tets, surf[m[fix]][2], cases, get_material("steel1018")


def test_several_cases_report_the_wall_time_of_the_solve_stage(monkeypatch):
    """Two cases that run fully overlapped for 5 s each, after 3 s of building the shared preconditioner:
    the solve stage took 8 s of wall time, and that is the one solve figure reported (not 5 + 5)."""
    import types

    X, tets, fix, cases, mat = _box_cases()
    clock = [0.0]
    monkeypatch.setattr(fea, "time", types.SimpleNamespace(perf_counter=lambda: clock[0]))

    def fake_solve_all(solve, fs):
        clock[0] += 3.0                   # the shared preparation
        out = [(solve(f), 5.0) for f in fs]
        clock[0] += 5.0                   # both cases, overlapping
        return out

    monkeypatch.setattr(fea, "_solve_all", fake_solve_all)
    a = fea._analyse_mesh(X, tets, fix, [], mat, cases=cases)
    assert a["solve_s"] == pytest.approx(8.0)


def _fake_meshes(monkeypatch, plan):
    """`fea._mesh` replaced: `plan` maps each call (in order) to a node count, `("surface", n)` for a
    candidate rejected on its surface alone, or an exception to raise. Returns the call log and, before
    each call, how many node arrays returned earlier are still alive."""
    import gc
    import weakref

    calls, alive, refs = [], [], []

    def fake(shape, h, curvature, max_nodes=None):
        gc.collect()
        alive.append(sum(r() is not None for r in refs))
        step = plan[len(calls)]
        calls.append((round(h, 6), max_nodes is not None))
        if isinstance(step, Exception):
            raise step
        if isinstance(step, tuple):
            if max_nodes is not None and step[1] > max_nodes:
                raise fea._TooManyNodes(step[1])
            step = step[1]
        X = np.zeros((step, 3))
        refs.append(weakref.ref(X))
        return X, np.zeros((1, 4), int), {}

    monkeypatch.setattr(fea, "_mesh", fake)
    monkeypatch.setattr(fea, "_target_size", lambda shape, scale: 1.0)
    return calls, alive


def test_a_size_skipped_on_its_surface_does_not_stop_the_search_when_a_later_size_fits(monkeypatch):
    """Deliberate (kept from an earlier version): the first size is over budget on its surface alone, so its volume is
    never meshed; the next, coarser size fits and is used. The old search meshed the first size whole and,
    had gmsh failed on that volume, stopped there with "couldn't mesh". The new one never meets that failure,
    and a later valid mesh is accepted."""
    table = {"normal": (1.0, 18, 80)}            # budget 80, so up to 100 nodes is accepted
    calls, _ = _fake_meshes(monkeypatch, [("surface", 130), 100])
    X, _, _, h = fea._mesh_for(None, "normal", table)
    assert len(X) == 100 and h == pytest.approx(1.3)
    assert calls == [(1.0, True), (1.3, True)]   # no whole mesh of the skipped size


def test_an_over_budget_part_is_refused_with_what_was_too_big_and_what_to_change(monkeypatch):
    """Codex's review of the agentic-web merge (2026-12-14, item 3): every size is over budget on its surface alone,
    so no volume is ever meshed. The refusal says so (what is too big, what to change), not "couldn't mesh"."""
    table = {"normal": (1.0, 18, 100)}           # budget 100: 125 nodes accepted, a surface of 301 rules every size out
    _fake_meshes(monkeypatch, [("surface", 301)] * 6)
    with pytest.raises(fea.DesignError) as e:
        fea._mesh_for(None, "normal", table)
    msg = str(e.value)
    assert "too many elements for an interactive analysis" in msg and "couldn't mesh" not in msg
    assert "at least 301 mesh nodes against about 125 allowed" in msg
    assert "coarse mesh" in msg and "simpler variant" in msg


def test_a_size_too_big_and_a_size_that_failed_are_not_called_too_many_elements(monkeypatch):
    """Codex's review of rc24 (2026-12-15): 150 nodes is under the limit of 300, so the part was not shown to be too big."""
    _fake_meshes(monkeypatch, [fea._TooManyNodes(150), RuntimeError("mesh"), RuntimeError("mesh")])
    with pytest.raises(fea.DesignError) as e:
        fea._mesh_for(None, "normal", {"normal": (1.0, 18, 100)})
    msg = str(e.value)
    assert "couldn't mesh this part" in msg and "meshing failed at others" in msg
    assert "too many elements" not in msg and "at least 150" not in msg


def test_a_failure_of_the_mesher_itself_is_still_called_that(monkeypatch):
    _fake_meshes(monkeypatch, [RuntimeError("gmsh failed")])
    with pytest.raises(fea.DesignError, match="couldn't mesh this part"):
        fea._mesh_for(None, "normal", {"normal": (1.0, 18, 100)})


def test_a_whole_mesh_over_three_times_the_budget_names_its_size(monkeypatch):
    _fake_meshes(monkeypatch, [450] * 6)
    with pytest.raises(fea.DesignError, match=r"450 mesh nodes against about 125 allowed"):
        fea._mesh_for(None, "normal", {"normal": (1.0, 18, 100)})


def test_the_search_keeps_only_the_best_mesh_and_the_one_being_made(monkeypatch):
    """Six sizes, all over budget: the smallest is chosen as before, and a rejected mesh is dropped as soon
    as a better one is found instead of being held to the end."""
    table = {"normal": (1.0, 18, 80)}
    calls, alive = _fake_meshes(monkeypatch, [205, 204, 203, 202, 201, 200])
    X, _, _, h = fea._mesh_for(None, "normal", table, strict=False)
    assert len(X) == 200 and h == pytest.approx(1.3 ** 5)
    assert max(alive) <= 1, alive                # before each new mesh: only the best so far


# ----------------------------------------------------------------------------- bit-for-bit reproducible solves
# 2026-12-11: the release-candidate suite saw the deck's three cases solved at once differ from one at a time
# in the last digits (p99 ...70921994 against ...70958803). The cause was not the threads: pyamg estimates
# spectral radii from a random start vector drawn from numpy's global generator, so two builds of the
# hierarchy for the same matrix now and again differ in the last bits, and so do the answers (~1e-10).
# The solver now builds the hierarchy from a fixed seed (fea._seeded). Measured while finding it: over 24
# threaded solves of the three cases on one hierarchy, under load, every answer was the serial one bit for
# bit; every mismatch came with a hierarchy that differed.
@pytest.fixture(scope="module")
def deck_system():
    """(the arguments of `fea._solver`, the three load vectors) of the robot base's deck, coarse."""
    got = {}
    real_solver, real_all = fea._solver, fea._solve_all

    def spy_solver(*a, **k):
        got["args"] = (a, k)
        return real_solver(*a, **k)

    def spy_all(solve, fs):
        got["fs"] = fs
        return real_all(solve, fs)

    mp = pytest.MonkeyPatch()
    mp.setattr(fea, "_solver", spy_solver)
    mp.setattr(fea, "_solve_all", spy_all)
    mp.setattr(fea, "_threads", lambda: 1)
    try:
        strength.check(_assemble(examples.robot_chassis()), "deck", 2.0, quality="coarse")
    finally:
        mp.undo()
    a, k = got["args"]
    assert k.get("many") and len(got["fs"]) == 3
    return a, k, got["fs"]


@pytest.mark.parametrize("many", [True, False])
def test_the_hierarchy_does_not_depend_on_numpys_global_random_numbers(deck_system, many):
    """Failed before the fix: with `many`, seeds 12345 and 99 gave answers 5.7e-11 off those of seeds 1, 2
    and 7 (the very difference the release-candidate suite saw), and pyamg drew from the caller's stream."""
    a, k, fs = deck_system
    k = k | {"many": many}
    out, untouched = [], []
    for seed in (1, 2, 12345, 7, 99):
        np.random.seed(seed)
        before = np.random.get_state()[1].copy()
        out.append(fea._solver(*a, **k)(fs[0]))
        untouched.append(np.array_equal(np.random.get_state()[1], before))
    assert [float(np.max(np.abs(u - out[0]))) for u in out] == [0.0] * len(out)
    assert all(np.array_equal(u, out[0]) for u in out)
    assert all(untouched)      # the caller's random numbers are left as they were


def test_the_load_cases_solved_at_once_are_bit_for_bit_the_serial_ones_under_contention(deck_system, monkeypatch):
    """Five times: a fresh solver (numpy's global generator in a different state each time, the heap
    shuffled by left-over arrays), the three cases solved at once while eight busy threads compete for the
    processors and for BLAS. Every answer must be the serial one, bit for bit."""
    import threading

    a, k, fs = deck_system
    monkeypatch.setattr(fea, "_threads", lambda: 1)
    np.random.seed(0)
    reference = [u for u, _ in fea._solve_all(fea._solver(*a, **k), fs)]

    stop = threading.Event()

    def busy():
        rng = np.random.default_rng()
        x = rng.standard_normal(200_000)
        M = rng.standard_normal((300, 300))
        while not stop.is_set():
            float(np.dot(x, x))
            M @ M

    noise = [threading.Thread(target=busy, daemon=True) for _ in range(8)]
    for t in noise:
        t.start()
    rng = np.random.default_rng(3)
    junk = []
    try:
        monkeypatch.setattr(fea, "_threads", lambda: 3)
        for i in range(5):
            np.random.seed(100 + i)
            junk += [np.empty(int(rng.integers(1, 30_000))) for _ in range(40)]
            together = [u for u, _ in fea._solve_all(fea._solver(*a, **k), fs)]
            for u, r in zip(together, reference):
                assert np.array_equal(u, r), (i, float(np.max(np.abs(u - r))))
    finally:
        stop.set()
        for t in noise:
            t.join()
