"""The volume FORGE reports for GT2 pulleys.

OpenCascade's `Volume()` reads the spline grooves of a GT2 pulley up to 0.4 % high.
`engine.volume(shape, adaptive=True)` integrates such a part with OpenCascade's adaptive
Gauss–Kronrod rule instead. Checked here against two independent references:

- `engine.nurbs_volume`: the shape converted to NURBS and integrated by a different routine
  (agreement asked: 1e-5 relative);
- a mesh at 0.01 mm chord height, eight times finer than the app's, no shortcuts
  (agreement asked: 1e-3 relative, which is the mesh's own accuracy).

Every other part type must come out exactly as before.
"""
import importlib.util
import os

import pytest

from forge.engine import analyse, build_components, mesh_signed_volume, nurbs_volume, tessellate, volume
from forge.materials import get_material
from forge.spec import default_spec

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sweep_templates.py")
_spec = importlib.util.spec_from_file_location("sweep_templates_for_volume", _PATH)
sw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sw)

BIG_BELT = {"profile": "gt2", "driver_teeth": 138, "driven_teeth": 280, "belt_width": 44.51, "centre_distance": 380.15,
            "driver_bore": 69.77, "driven_bore": 51.84, "base_plate": True, "plate_thickness": 3.04}
SWEEP_SEED, SWEEP_N = 20261111, 30  # the older-template sweep of 2026-11-11


def fine_mesh_volume(shape, chord: float = 0.01) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.GProp import GProp_GProps

    BRepTools.Clean_s(shape.wrapped)
    BRepMesh_IncrementalMesh(shape.wrapped, chord, False, 0.12, True)
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g, False, False, True)
    BRepTools.Clean_s(shape.wrapped)
    return g.Mass()


def build(tid: str, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return build_components(s)


def gt2_pulleys(tid: str, **params):
    _, comps = build(tid, **params)
    return [c for c in comps if c.adaptive_volume]


def named_cases():
    yield "default timing pulley", gt2_pulleys("timing_pulley")[0]
    for c in gt2_pulleys("belt_drive"):
        yield "default belt drive, " + c.name, c
    yield "138-tooth driver pulley", gt2_pulleys("belt_drive", **BIG_BELT)[0]


def test_named_gt2_pulleys_agree_with_the_nurbs_volume_and_a_fine_mesh():
    seen = 0
    for name, c in named_cases():
        v, plain = volume(c.shape, True), c.shape.Volume()
        ref = nurbs_volume(c.shape)
        assert v == pytest.approx(ref, rel=1e-5), name  # measured: 4e-8 to 7e-7
        assert v == pytest.approx(fine_mesh_volume(c.shape), rel=1e-3), name
        # why it is needed: the plain rule is 4e-4 to 4e-3 high on these four
        assert (plain - ref) / ref > 2e-4, name
        assert volume(c.shape) == plain  # without the flag nothing changes
        seen += 1
    assert seen == 4


def test_every_gt2_pulley_the_older_sweep_accepted_agrees_with_both_references():
    """The same parameter sets as `sweep_templates.py --older --n 30 --seed 20261111`, re-drawn."""
    checked = 0
    for tid in ("timing_pulley", "belt_drive"):
        for p in sw.cases(tid, SWEEP_N, SWEEP_SEED):
            if p.get("profile") != "gt2":
                continue
            try:
                pulleys = gt2_pulleys(tid, **p)
            except Exception:  # noqa: BLE001 — a refused set; the sweep test covers those
                continue
            for c in pulleys:
                v = volume(c.shape, True)
                assert v == pytest.approx(nurbs_volume(c.shape), rel=1e-5), (tid, c.name, p)  # measured: ≤ 1.9e-6
                assert v == pytest.approx(fine_mesh_volume(c.shape), rel=1e-3), (tid, c.name, p)
                checked += 1
    assert checked == 10, checked  # 2026-11-12: 2 single pulleys + 4 belt drives × 2


def test_only_gt2_pulleys_are_flagged_and_every_other_part_is_unchanged():
    from forge.templates import TEMPLATES

    flagged = {}
    for tid in TEMPLATES:
        _, comps = build(tid)
        for c in comps:
            flagged[(tid, c.name)] = c.adaptive_volume
            if not c.adaptive_volume:
                assert volume(c.shape, c.adaptive_volume) == c.shape.Volume()  # bit for bit
    assert {k for k, on in flagged.items() if on} == {("timing_pulley", "Pulley"), ("belt_drive", "Driver pulley"),
                                                       ("belt_drive", "Driven pulley")}
    for profile in ("htd3m", "htd5m"):  # circular grooves: cylinders, which the plain rule integrates exactly
        _, (c, *_) = build("timing_pulley", profile=profile)
        assert not c.adaptive_volume
        assert c.shape.Volume() == pytest.approx(nurbs_volume(c.shape), rel=1e-4)


def test_reported_volume_and_mass_use_the_exact_value():
    rd, comps = build("belt_drive")
    meshes = [tessellate(c.shape, c.shape.BoundingBox().DiagonalLength) for c in comps]
    a = analyse(rd, comps, meshes)
    for c, out in zip(comps, a["components"]):
        want = volume(c.shape, c.adaptive_volume)
        assert out["volume_mm3"] == pytest.approx(want, rel=1e-12)
        if c.adaptive_volume:
            assert out["volume_mm3"] == pytest.approx(nurbs_volume(c.shape), rel=1e-5)
            dens = get_material(c.material or rd.spec.material)["density"]
            assert out["mass_g"] == pytest.approx(want * dens / 1000, rel=1e-12)
            # the app's own mesh now agrees with the reported volume to well inside its 0.25 % check
            m = meshes[comps.index(c)]
            assert mesh_signed_volume(m["_P"], m["_I"]) == pytest.approx(want, rel=2.5e-3)
    assert sum(c.adaptive_volume for c in comps) == 2


def test_a_step_export_of_a_gt2_pulley_is_read_back_with_the_same_integrator():
    from forge.engine import export_bytes

    _, rep = export_bytes(default_spec("timing_pulley"), "step")
    _, (c, *_) = build("timing_pulley")
    assert rep["expected_volume_mm3"] == pytest.approx(volume(c.shape, True), rel=1e-12)
    assert rep["volume_error_pct"] < 1e-4  # measured 1e-11
