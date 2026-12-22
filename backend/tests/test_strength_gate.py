"""The review of the strength gate (2026-12-08): one
verdict, the same for every reader and for every way of writing the same load."""
from __future__ import annotations

import asyncio
import io
from unittest.mock import patch

import numpy as np
import pytest
from skfem import MeshTet

from forge import fea, report, requirements
from forge.engine import build_components, build_design
from forge.materials import get_material
from forge.routes import mcp
from forge.spec import default_spec
from forge.topopt import pipeline

STRENGTH = 100.0


def numbers(p99, smooth=None, section=None, force=100.0):
    """A solver result at `force`, from safety factors at 100 N (the analysis is linear)."""
    k = 100.0 / force
    s = {"safety_factor_p99": p99 * k, "safety_factor": (smooth or p99) * k, "safety_factor_smooth": smooth and smooth * k,
         "safety_factor_section": section and section * k}
    mpa = {"p99_von_mises_mpa": STRENGTH / s["safety_factor_p99"], "max_von_mises_mpa": STRENGTH / s["safety_factor"],
           "smooth_von_mises_mpa": smooth and STRENGTH / s["safety_factor_smooth"],
           "section_von_mises_mpa": section and STRENGTH / s["safety_factor_section"]}
    return {**s, **mpa, "peak_at": "smooth", "max_displacement_mm": 0.1, "equilibrium_error": 0.0, "mass_g": 1.0, "volume_mm3": 1.0}


def solved(r):
    return {"component": "x", "results": r, "verdict": fea.verdict([("", r)]), "notes": [],
            "material": {"name": "Steel", "strength_mpa": STRENGTH, "strength_kind": "yield", "e_mpa": 2e5, "nu": 0.3},
            "mesh": {"elements": 1, "dofs": 1, "element": "tet", "size_mm": 1.0}}


# ----------------------------------------------------------------------------- 1 and 2: every reader, every case
def test_the_verdict_covers_every_load_case():
    v = fea.verdict([("down", numbers(2.5)), ("side", numbers(5.0, smooth=0.8))])
    assert v["safety_factor"] == pytest.approx(0.8) and v["case"] == "side" and v["text"] == "likely to fail"
    ver = {"results": numbers(2.5), "material": {"strength_mpa": STRENGTH}, "verdict": v}
    out, notes = pipeline.stress_check(ver, 1.0)
    assert not out["ok"] and any("side" in n and "0.80" in n for n in notes)


def test_a_hot_spot_near_the_strength_takes_the_margin_out_of_the_words_and_leaves_the_number():
    """Q8, option (c). The plate with a hole of the Dec 14 audit: 2.63 on the 99th percentile, 1.05 at the hole by hand."""
    hot = "holds, but a hot spot is close to the material's strength"
    v = fea.verdict([("", numbers(2.63, smooth=1.07))])
    assert v["safety_factor"] == pytest.approx(2.63) and v["text"] == hot
    assert fea.verdict([("", numbers(2.63, smooth=1.2))])["text"] == "holds with margin"
    assert fea.verdict([("", numbers(2.63))])["text"] == "holds with margin"
    assert fea.verdict([("", numbers(1.5, smooth=1.1))])["text"] == "holds, but the margin is thin"
    assert fea.verdict([("a", numbers(2.5)), ("b", numbers(4.0, smooth=1.1))])["text"] == hot     # in any of the cases
    assert fea.verdict([("", numbers(2.63, smooth=0.9))])["text"] == "likely to fail"              # over the strength: as before


def test_generative_verification_hands_on_the_worst_case_by_the_gate():
    """The real `verify` on two load cases, with the second one's result made to fail only at a smooth spot."""
    from forge.topopt.problem import problem_from_part
    from forge.topopt.reconstruct import reconstruct
    from forge.topopt.verify import verify

    s = default_spec("custom")
    s["params"].update(base_shape="box", length=60, width=12, height=24)
    s["features"] = []
    faces = build_components(s)[1][0].shape.Faces()
    ends = [[i for i, f in enumerate(faces) if abs(f.Center().x - x) < 1e-6] for x in (-30, 30)]
    load = {"faces": ends[1], "force_n": 30, "direction": [0, 0, -1]}
    pp = problem_from_part(s, {"fixtures": ends[0], "load_cases": [{"loads": [load]}, {"loads": [{**load, "direction": [0, 1, 0]}]}]},
                           {"target": {"mass_fraction": 0.5}, "voxels": 6000})
    mesh = reconstruct(pp.problem, np.ones(pp.problem.shape), pp.holes, pp.boundary())
    real, n = fea._analyse_mesh, iter((numbers(2.5), numbers(5.0, smooth=0.8)))

    def stub(*a, **k):
        out = real(*a, **k)
        if "cg_maxiter" not in k:  # the original part, for comparison
            return out
        r = next(n)
        return {**out, "results": {**out["results"], **{x: r[x] for x in r if x.startswith("safety") or x.endswith("mpa")}}}

    with patch.object(fea, "_analyse_mesh", stub):
        v = verify(pp, mesh, quality="coarse", case=None)
    assert v["results"]["safety_factor_p99"] == pytest.approx(2.5)        # the headline stays the lowest percentile factor
    assert v["verdict"]["safety_factor"] == pytest.approx(0.8) and v["verdict"]["case"] == "load case 2"


def test_a_run_sends_its_verdict_to_the_page():
    s = default_spec("bracket")
    g = fea.suggest(s)
    r = fea.run_fea(s, requirements.strength_setup(g, 50.0, "coarse"))
    assert r["verdict"] == fea.verdict([("", r["results"])])
    ld = requirements.strength_setup(g, 50.0, "coarse")
    two = fea.run_fea(s, {**ld, "loads": [], "cases": [{"name": "a", "loads": ld["loads"]},
                                                      {"name": "b", "loads": [{**ld["loads"][0], "force_n": 70.0}]}]})
    assert two["verdict"]["safety_factor"] == pytest.approx(two["envelope"]["safety_factor_p99"])   # as the page judged before


def test_the_pdf_report_states_the_same_verdict():
    import pypdfium2

    b = build_design(default_spec("bracket"))
    from forge.engine import drawing_views

    run = {**solved(numbers(5.0, smooth=0.8)), "load_n": 100, "setup": "held", "quality": "fine"}
    pdf = pypdfium2.PdfDocument(io.BytesIO(report.pdf_report(b, drawing_views(b["spec"]), fea=run)))
    text = " ".join("".join(p.get_textpage().get_text_range() for p in pdf).split())
    assert "likely to fail" in text and "holds with margin" not in text


# ----------------------------------------------------------------------------- 3: grouping
def cube(n=3):
    m = MeshTet.init_tensor(*[np.linspace(0, 1, n + 1)] * 3)
    F = m.facets[:, m.boundary_facets()].T
    on = lambda x: F[np.all(np.abs(m.p[0][F] - x) < 1e-9, axis=1)]  # noqa: E731
    return m, on(0.0), on(1.0)


def test_the_section_figure_does_not_depend_on_how_the_load_is_written():
    m, fix, end = cube()
    loc = fea._LocalStress(m, [fix])
    a = end[0]
    b = next(t for t in end[1:] if len(set(t) & set(a)) == 2)             # the two touch: one loaded spot
    far = next(t for t in end if not set(t) & (set(a) | set(b)))
    vm = np.full(m.nelements, 10.0)
    vm[loc.owner[tuple(sorted(a))]] = 200.0
    v, q = np.full(m.nvertices, 10.0), np.full((m.nelements, 1), 10.0)

    def section(*loads):
        return loc.read([(np.array(x), float(len(x))) for x in loads], vm, v, q)["section_von_mises_mpa"]

    assert section([a, b]) == section([a], [b]) == 10.0                   # the load has an easy way in beside the hot element
    assert section([a, far]) == section([a], [far]) == 200.0              # two spots: the one at `a` has no other way


# ----------------------------------------------------------------------------- 4: scaling and the floor
def test_the_load_that_reaches_the_strength_does_not_depend_on_the_load_tried():
    async def at(force):
        res = solved(numbers(5.0, smooth=0.8, force=force))

        async def run(kind, *a, **k):
            return {"description": "held", "component": "x", "fixtures": [0], "load_faces": [1], "direction": [0, 0, -1]} if kind == "fea_suggest" else res

        with patch.object(mcp.POOL, "run", run), patch.object(mcp, "_need_spec", lambda a: {}), patch.object(mcp, "_force", lambda a: force):
            return await mcp._check_strength({}, None)

    got = [asyncio.run(at(f))["reaches_strength_at_n"] for f in (40.0, 79.0, 81.0, 100.0)]
    assert got == pytest.approx([80.0] * 4, abs=0.11)


def graded(r, target):
    setup = {"component": "x", "fixtures": [0], "load_faces": [1], "direction": [1, 0, 0], "description": "held"}
    with patch.object(fea, "suggest", return_value=setup), patch.object(fea, "run_fea", return_value=solved(r)):
        return requirements.load_rows({}, {"force_n": 100, "min_safety_factor": target})["rows"][0]


def test_a_graded_row_carries_the_factor_it_was_decided_on_and_never_passes_a_yielding_part():
    row = graded(numbers(5.0, smooth=0.8), 2)
    assert not row["passed"] and row["value"] == pytest.approx(0.8)
    assert not graded(numbers(5.0, smooth=0.8), 0.75)["passed"] and not graded(numbers(0.9), 0.75)["passed"]
    assert graded(numbers(1.1), 0.75)["passed"]


# ----------------------------------------------------------------------------- 5: where the peak is
@pytest.mark.parametrize("layers, where", [(0, "support"), (2, "support"), (3, "support"), (4, "smooth")])
def test_the_peak_is_named_by_the_region_the_gate_leaves_out(layers, where):
    m, fix, end = cube(8)
    loc = fea._LocalStress(m, [fix])
    ring = np.zeros(m.nvertices, bool)
    ring[fix.ravel()] = True
    for _ in range(layers):
        before, ring = ring, loc._grow(ring)
    spot = int(np.flatnonzero(ring & ~before if layers else ring)[0])
    v = np.full(m.nvertices, 10.0)
    v[spot] = 200.0
    r = loc.read([(end, 1.0)], np.full(m.nelements, 10.0), v, np.full((m.nelements, 1), 10.0))
    assert r["peak_at"] == where and r["smooth_von_mises_mpa"] == (200.0 if where == "smooth" else 10.0)


# ----------------------------------------------------------------------------- 6: deflection
@pytest.mark.parametrize("c", [17 / 12, 1.5, 1.37, 1.6180339])
def test_the_largest_deflection_is_found_off_the_search_grid(c):
    """u = 0.04 x (c − x) peaks at x = c/2 with 0.01 c²."""
    X = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])

    def prescribed(_K, _fixed, x, *_a):
        return lambda _f: np.array([0.04 * x[0] * (c - x[0]), 0 * x[0], 0 * x[0]]).T.ravel()

    with patch.object(fea, "_solver", side_effect=prescribed):
        r = fea._analyse_mesh(X, np.array([[0, 1, 2, 3]]), np.empty((0, 3), int), [], get_material("steel1018"))["results"]
    # the maximum is a whole plane here, so the search stops at its size limit and gives the upper bound
    assert 1 - 1e-6 <= r["max_displacement_mm"] / (0.01 * c * c) <= 1 + 1e-5


# ----------------------------------------------------------------------------- sizing
def test_sizing_says_at_what_load_the_stress_first_reaches_the_strength():
    """Sizing reaches the target at the hot spot too (the author, U1, 2026-12-09), not only by the 99th percentile.
    Here the stress goes with 1/t²: at 147 N and 4 mm the factors are 1.7 and 1.1 (solver stubbed)."""
    def run(spec, _setup):
        k = (spec["params"]["thickness"] / 4) ** 2
        return solved({**numbers(1.7 * k, smooth=1.1 * k), "mass_g": spec["params"]["thickness"]})

    setup = {"fixtures": [0], "load_faces": [1], "direction": [0, 0, -1], "description": "held"}
    with patch.object(fea, "run_fea", run), patch.object(fea, "suggest", return_value=setup):
        res = fea.optimize(default_spec("bracket"), 147.0, 2.0)
    t = res["to"]
    assert t == 5.4  # 4·√(2/1.1) = 5.39; by the percentile alone it was 4.4
    assert 2 <= res["final"]["sf"] == pytest.approx(1.1 * (t / 4) ** 2) and res["final"]["basis"] == "smooth"
    assert res["final"]["load_factor"] == pytest.approx(1.1 * (t / 4) ** 2)

    async def pool(*_a, **_k):
        return res

    with patch.object(mcp.POOL, "run", pool):
        d = asyncio.run(mcp._size_for_load({"spec": default_spec("bracket"), "force_n": 147.0}, None))
    assert d["after"]["reaches_strength_at_n"] == pytest.approx(147 * 1.1 * (t / 4) ** 2, abs=0.06)
    assert d["before"]["reaches_strength_at_n"] == pytest.approx(147 * 1.1, abs=0.06) and "sharp corners" in d["reaches_strength_is"]
    assert d["sized_by"] == "the hot spot away from the supports and sharp corners" and d["note"] == res["note"]


def test_sizing_names_the_figure_and_the_mesh_it_moves_with():
    """The fine mesh reads the hot spot lower than the search mesh (1.1 against 1.3 at 4 mm): the fine one decides, and
    the answer gives both. A part with no hot-spot figure is sized by the percentile and section, and says so."""
    def run(spec, setup):
        k = (spec["params"]["thickness"] / 4) ** 2
        return solved({**numbers(1.7 * k, smooth=(1.1 if setup["quality"] == "fine" else 1.3) * k), "mass_g": 1.0})

    setup = {"fixtures": [0], "load_faces": [1], "direction": [0, 0, -1], "description": "held"}
    with patch.object(fea, "run_fea", run), patch.object(fea, "suggest", return_value=setup):
        res = fea.optimize(default_spec("bracket"), 147.0, 2.0)
    assert res["to"] == 5.4 and res["final"]["quality"] == "fine"          # the search alone stops at 4·√(2/1.3) → 5.0
    assert not [e for e in res["evaluations"] if e["quality"] == "fine" and e["value"] == 5.3 and e["ok"]]
    assert res["evaluations"][-1]["quality"] == "fine" and res["evaluations"][-1]["value"] == 5.4  # the confirmation is last
    assert res["decided_by"] == "the hot spot away from the supports and sharp corners"
    assert ("at 5 mm, the size the search chose, it reads 2.03 on the search mesh and 1.72 on the fine mesh, which "
            "decides; the fine mesh's answer is 5.4 mm.") in res["note"]
    assert "99th percentile 3.10" in res["note"] and "hot spot 2.00" in res["note"]

    def bare(spec, _setup):
        return solved(numbers(1.7 * (spec["params"]["thickness"] / 4) ** 2))

    with patch.object(fea, "run_fea", bare), patch.object(fea, "suggest", return_value=setup):
        res = fea.optimize(default_spec("bracket"), 147.0, 2.0)
    assert res["to"] == 4.4 and res["final"]["basis"] == "p99" and res["decided_by"] == "the 99th-percentile stress"
    assert "rests on the 99th-percentile and section figures only" in res["note"] and "search mesh" not in res["note"]

    def stiff(spec, _setup):  # strong enough at 4.7 mm, but deflects 1 mm at 4 and goes with 1/t³
        t = spec["params"]["thickness"]
        return solved({**numbers(1.7 * (t / 4) ** 2, smooth=1.5 * (t / 4) ** 2), "max_displacement_mm": (4 / t) ** 3})

    with patch.object(fea, "run_fea", stiff), patch.object(fea, "suggest", return_value=setup):
        res = fea.optimize(default_spec("bracket"), 147.0, 2.0, None, None, 0.5)
    assert res["to"] == 5.1 and res["decided_by"] == "the deflection limit"  # 4·2^(1/3) = 5.04
    assert res["note"].startswith("Sized by the deflection limit (safety factors on the fine mesh:") and "decides" not in res["note"]

    def strong(spec, _setup):
        return solved(numbers(100 * (spec["params"]["thickness"] / 4) ** 2, smooth=80 * (spec["params"]["thickness"] / 4) ** 2))

    with patch.object(fea, "run_fea", strong), patch.object(fea, "suggest", return_value=setup):
        res = fea.optimize(default_spec("bracket"), 147.0, 2.0)
    assert not [e for e in res["evaluations"] if not e["ok"]] and res["decided_by"].startswith("the dimension's lower limit")


def test_the_first_yield_load_says_which_stress_it_comes_from():
    """REL3_REVIEW finding 5: the lowest of three factors is not always the smooth region's. Here the whole part's
    99th percentile (supports included) reaches the strength at 200 N, the stress away from them at 400 N."""
    v = fea.verdict([("", {**numbers(2.0, smooth=4.0), "peak_at": "support"})])
    assert v["load_factor"] == 2.0 and v["load_basis"] == "p99"
    assert "supports" in v["load_is"] and "away from" not in v["load_is"]
    assert fea.verdict([("", numbers(2.0, smooth=1.5))])["load_basis"] == "smooth"
    assert fea.verdict([("", numbers(2.0, smooth=1.5, section=1.2))])["load_basis"] == "section"

    async def pool(job, *_a, **_k):
        return {"component": None, "fixtures": [0], "load_faces": [1], "direction": [0, 0, -1], "description": "held"} \
            if job == "fea_suggest" else solved({**numbers(2.0, smooth=4.0), "peak_at": "support"})

    with patch.object(mcp.POOL, "run", pool):
        d = asyncio.run(mcp._check_strength({"spec": default_spec("bracket"), "force_n": 100.0}, None))
    assert d["reaches_strength_at_n"] == 200.0 and d["reaches_strength_where"] == v["load_is"]
