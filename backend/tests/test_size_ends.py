"""Check each independent recipe endpoint with the other sizes at their defaults."""
from collections import OrderedDict

import pytest

from forge import ai, engine, everyday as E
from forge.engine import build_design, export_bytes


OBJECTS = """
bee boat candy_cane candy_cane_charm chess_rook chicken curtain_hook dinosaur drawer_handle
eye eye_charm hose_adapter
kite kite_charm mountain mountain_charm mustache mustache_charm ninja pineapple poop_swirl puzzle_piece
puzzle_piece_charm pyramid skull snake storage_bin unicorn wave wave_charm whale witch_hat
""".split()


@pytest.mark.parametrize("rid,name,end", [
    (rid, size.name, end)
    for rid in OBJECTS
    for size in E.RECIPES[rid].sizes
    for end in ("lo", "hi")
])
def test_size_end(rid, name, end):
    recipe = E.RECIPES[rid]
    sizes = recipe.defaults()
    sizes[name] = getattr(recipe.size(name), end)
    # These raw combinations cannot be built. The interpreter adjusts or refuses them.
    if (rid, name, end) in {("drawer_handle", "thickness", "hi"), ("hose_adapter", "wall", "hi")}:
        assert recipe.limits(sizes)
        return
    _, spec = E._spec(recipe, sizes, "pla")
    analysis = build_design(spec)["analysis"]
    assert not [c for c in analysis["checks"] if c["status"] == "fail"], analysis["wall_thickness"]


@pytest.mark.parametrize("words", ["wall", "walls", "wall thickness", "thickness"])
def test_hose_adapter_wall_edit(words):
    reader = ai.RuleInterpreter()
    opened = reader.interpret(E.HOSE_ADAPTER.example, None).spec
    edited = reader.interpret(f"set the {words} to 3 mm", opened)
    assert E.recipe_of(edited.spec)[1] == {"a": 19, "b": 13, "wall": 3}
    refused = reader.interpret(f"set the {words} to 8 mm", opened)
    assert refused.spec is None
    assert any("8 mm walls" in error and "maximum wall for a 13 mm end is 5 mm" in error for error in refused.errors)


@pytest.mark.parametrize("candle", [8, E.RECIPES["menorah"].size("candle").hi])
def test_menorah_stl(candle, monkeypatch):
    # Meshing changes cached OCC bounding boxes. Keep this export local to the test.
    monkeypatch.setattr(engine, "_CACHE", OrderedDict())
    spec = ai.RuleInterpreter().interpret(f"a menorah for {candle:g} mm candles", None).spec
    assert E.recipe_of(spec)[1] == {"candle": candle}
    analysis = build_design(spec)["analysis"]
    assert not [c for c in analysis["checks"] if c["status"] == "fail"]
    assert export_bytes(spec, "stl")[1]["watertight"]
