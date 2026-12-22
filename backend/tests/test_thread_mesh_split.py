"""Long threads are cut into strips before meshing (Component.mesh_splits, engine.split_for_mesh).

One long helical face made OpenCascade's mesher slow (an M8 x 50 bolt: 22-30 s for 711,000
triangles, over the 45 s build limit on a slower host once the checks were added). The cut copy is
the same surfaces, so the mesh must read back as the same faces with the same features, and its
area, volume and print overhang must agree with the exact solid and with a finer reference mesh."""
import cadquery as cq
import numpy as np
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy

from forge.engine import (_split_faces, _tri_geometry, build_components, build_design, export_bytes, fast_diag,
                          mesh_signed_volume, print_orientations, split_for_mesh, tessellate)
from forge.spec import default_spec
from forge.threads import iso, mesh_splits


def fs(**params):
    s = default_spec("threaded_fastener")
    s["params"].update(params)
    return s


def copy(shape: cq.Shape) -> cq.Shape:
    return cq.Shape.cast(BRepBuilderAPI_Copy(shape.wrapped).Shape())


def test_split_count_follows_the_turns():
    assert mesh_splits(11.9) == 0 and mesh_splits(12) == 6 and mesh_splits(40) == 20 and mesh_splits(52) == 26
    _, (bolt,) = build_components(fs(kind="hex_bolt", size="m8", length=50))
    assert bolt.mesh_splits == 20  # 50 mm / 1.25 mm pitch = 40 turns
    _, (nut,) = build_components(fs(kind="hex_nut", size="m8"))
    assert nut.mesh_splits == 0  # 6.5 mm / 1.25 = 5 turns: meshes in a fraction of a second whole
    _, (rod,) = build_components(fs(kind="threaded_rod", size="m8", length=30, lead_chamfer=False))
    assert rod.mesh_splits == 12


def test_cut_mesh_reads_back_as_the_same_faces_and_features():
    rd, (c,) = build_components(fs(kind="hex_bolt", size="m8", length=30))
    split = split_for_mesh(c)
    assert split is not None and len(split[0].Faces()) > len(c.shape.Faces())
    diag = fast_diag(c.shape)
    whole = copy(c.shape)
    a = tessellate(whole, diag, c.history, None, c.mesh_scale)
    b = tessellate(c.shape, diag, c.history, None, c.mesh_scale, split)
    keys = ("id", "type", "area", "center", "feature")
    assert [{k: f.get(k) for k in keys} for f in a["faces"]] == [{k: f.get(k) for k in keys} for f in b["faces"]]
    assert {f["feature"] for f in b["faces"]} == {"Hex head", "Thread"}
    assert all(n > 0 for _, n in b["face_ranges"])
    assert sum(n for _, n in b["face_ranges"]) == b["triangle_count"]
    exact_v, exact_a = c.shape.Volume(), c.shape.Area()
    assert abs(mesh_signed_volume(b["_P"], b["_I"]) - exact_v) / exact_v < 0.005
    # The coarse thread mesh (mesh_scale 3) is wrinkled, so its area reads high; uncut it read
    # 13 % high here (+28 % on a 1/4-20 x 1", +67 % on an M10 x 30), cut 8 % (4 %, 8 %), a 4x
    # finer mesh 3 % (2 %, 3 %). Measured 2026-11-30.
    err_a = _tri_geometry(a["_P"], a["_I"])[4].sum() / exact_a - 1
    err_b = _tri_geometry(b["_P"], b["_I"])[4].sum() / exact_a - 1
    assert 0 <= err_b < 0.10 and err_b < err_a


def test_cut_mesh_agrees_with_a_finer_reference_mesh():
    """The overhang a printer would see, from the viewer's mesh and from a mesh 4x finer: the
    whole (uncut) mesh of this bolt counted 440 mm2 standing up; the cut and the fine mesh 290."""
    _, (c,) = build_components(fs(kind="hex_bolt", size="1/4_20_unc", length=25.4))
    diag = fast_diag(c.shape)
    m = tessellate(c.shape, diag, None, "x", c.mesh_scale, split_for_mesh(c))
    fine_shape = copy(c.shape)
    ref = tessellate(fine_shape, diag, None, "x", c.mesh_scale / 4, _split_faces(fine_shape, 40))
    got = {r["orientation"]: r for r in print_orientations(m["_P"], m["_I"])}
    want = {r["orientation"]: r for r in print_orientations(ref["_P"], ref["_I"])}
    for k, r in want.items():
        assert got[k]["overhang_area"] == pytest.approx(r["overhang_area"], rel=0.15, abs=10), k
        assert got[k]["stable"] == r["stable"], k


def test_long_bolt_builds_and_exports_from_the_cut_copy():
    s = fs(kind="hex_bolt", size="m8", length=50)
    b = build_design(s)
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    assert checks["mesh"]["status"] == "pass"  # 0.49 % (the whole mesh read 0.58 %)
    assert b["components"][0]["mesh"]["triangle_count"] < 400_000  # 711,000 uncut
    _, stl = export_bytes(s, "stl")
    assert stl["ok"] and stl["watertight"] and stl["volume_error_pct"] < 0.5, stl
    _, mf = export_bytes(s, "3mf")
    assert mf["ok"], mf
    data, step = export_bytes(s, "step")  # the STEP is the solid itself, never the cut copy
    assert step["ok"], step
    _, (c,) = build_components(s)
    assert data.count(b"ADVANCED_FACE") == len(c.shape.Faces())


def test_tapped_holes_in_a_custom_part_are_cut_too():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=30, width=30, height=20)
    s["features"] = [{"op": "threaded_hole", "size": "m4", "depth": 0}]
    _, (c,) = build_components(s)
    P = iso("m4")["P"]
    assert c.mesh_splits == mesh_splits((20 + P + P) / P)  # through: the tap runs a pitch past each face
    b = build_design(s)
    tags = {f["feature"] for f in b["components"][0]["mesh"]["faces"]}
    assert "1. threaded hole" in tags
    assert np.isfinite(b["analysis"]["components"][0]["mesh_volume_error_pct"])
