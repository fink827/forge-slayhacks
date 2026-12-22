"""Feature-tree → face attribution (build-history snapshots + exact point classification)."""
from collections import Counter

import pytest

from forge.engine import build_design
from forge.spec import default_spec
from forge.templates import TEMPLATES


def spec(tid, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return s


def faces_by_feature(build, comp=0):
    out: dict[str, list[dict]] = {}
    for f in build["components"][comp]["mesh"]["faces"]:
        out.setdefault(f.get("feature"), []).append(f)
    return out


@pytest.mark.parametrize("tid", list(TEMPLATES))
def test_every_face_maps_to_a_feature_node(tid):
    s = default_spec(tid)
    if tid == "custom":
        s["features"] = [{"op": "hole", "diameter": 8}]
    b = build_design(s)
    names = {n["name"] for n in b["feature_tree"]}
    for c in b["components"]:
        tags = Counter(f.get("feature") for f in c["mesh"]["faces"])
        assert None not in tags, f"{c['name']} has unattributed faces"
        assert set(tags) <= names, f"{c['name']} faces reference unknown nodes {set(tags) - names}"


def test_wheel_pattern_faces_are_exactly_the_holes():
    b = build_design(spec("wheel", mounting_holes=6, mounting_hole_diameter=3.2, mounting_hole_pcd=22,
                          traction_grooves=0))
    groups = faces_by_feature(b)
    holes = groups["Mounting holes"]
    assert len(holes) == 6
    assert all(f["type"] == "CYLINDER" and f["radius"] == pytest.approx(1.6, abs=1e-6) for f in holes)
    # the D-shaft bore is its own feature: one flat + one cylindrical face
    bore = groups["D-shaft bore"]
    assert sorted(f["type"] for f in bore) == ["CYLINDER", "PLANE"]


def test_custom_feature_order_and_edge_ops():
    s = default_spec("custom")
    s["features"] = [{"op": "hole", "diameter": 10},
                     {"op": "fillet", "edges": "vertical", "size": 3}]
    groups = faces_by_feature(build_design(s))
    assert [f["radius"] for f in groups["1. hole"]] == [pytest.approx(5.0)]
    fil = groups["2. fillet"]
    assert len(fil) == 4 and all(f["radius"] == pytest.approx(3.0) for f in fil)
    assert len(groups["Base box"]) == 6  # 4 trimmed sides + top + bottom


def test_assembly_components_map_to_their_nodes():
    b = build_design(default_spec("gear_pair"))
    for c in b["components"]:
        assert {f["feature"] for f in c["mesh"]["faces"]} == {c["name"]}
