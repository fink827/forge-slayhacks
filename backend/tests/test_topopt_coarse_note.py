"""The 'voxels are coarse for these walls' note says only what is true on THIS server (M1/M2 of the 2026-12-14
judge pass, and Codex's reviews of [revision omitted] and [revision omitted]): presets are named only where fitting the grid for that
preset really gives smaller voxels; the host's own presets are told from the desktop app's; no promise otherwise."""
from forge.fea import suggest
from forge.spec import default_spec
from forge.topopt.problem import coarse_walls_note, problem_from_part


def test_note_names_only_the_presets_it_was_given_and_marks_the_desktop_ones():
    n = coarse_walls_note(1.93, 4.0, [("fast", 1.29, True), ("high", 0.81, False)])
    assert "only 2.1 voxels fit across them" in n
    assert "Fast would give 1.29 mm" in n and "High would give 0.81 mm (desktop app)" in n
    assert "meaningful" not in n and "resolves" not in n


def test_note_without_a_finer_preset_says_nothing_about_presets():
    n = coarse_walls_note(4.8, 4.0, [])
    assert n.endswith("fit across them.") and "preset" not in n and "Fast" not in n and "High" not in n


def _coarse(**opts):
    spec = default_spec("bracket")
    g = suggest(spec)
    setup = {"fixtures": g["fixtures"], "loads": [{"faces": g["load_faces"], "force_n": 49.0, "direction": g["direction"]}]}
    pp = problem_from_part(spec, setup, {"target": {"mass_fraction": 0.94}, **opts})
    return pp, [n for n in pp.notes if "coarse for this part's walls" in n]


def test_in_the_problem_a_preset_is_named_only_if_it_really_gives_smaller_voxels(monkeypatch):
    monkeypatch.setenv("FORGE_GENERATIVE_RESOLUTIONS", "draft,fast")
    pp, (n,) = _coarse(resolution="draft", voxels=500)           # an explicit budget, coarse
    assert "Draft would give" in n and "Fast would give" in n and "High would give" in n and "(desktop app)" in n
    for word in n.split("would give ")[1:]:
        assert float(word.split(" mm")[0]) < pp.problem.h        # every promised spacing is finer than this run's
    _, (n,) = _coarse(resolution="fast", min_member_mm=20)      # the member size sets the grid: no preset helps
    assert "would give" not in n and "preset" not in n
    pp, notes = _coarse(resolution="fast")
    assert notes == []                                           # the default grid resolves this bracket's walls
