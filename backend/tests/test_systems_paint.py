"""The colour of a printed part (systems/paint.py): in the spec, in every file and picture of the machine, and nowhere else."""
import copy
import json

import pytest

from forge.systems import examples, graph, paint, view
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

BASE = examples.robot_chassis()


def painted(**colours):
    spec = copy.deepcopy(BASE)
    for p in spec["parts"]:
        if p["id"] in colours:
            p["color"] = colours[p["id"]]
    return spec


def test_a_spec_without_colours_is_written_exactly_as_it_was():
    for make in (examples.robot_chassis, examples.gear_reduction, examples.gripper):
        spec = make()
        assert "color" not in json.dumps(spec)
        out = SystemSpec.model_validate(spec)
        assert all("color" not in p for p in out.model_dump()["parts"]) and "color" not in out.model_dump_json()
        assert out.model_dump() == SystemSpec.model_validate(out.model_dump()).model_dump()


def test_the_palette_is_ten_colours_that_read_on_the_dark_page():
    assert list(paint.PALETTE) == ["orange", "red", "yellow", "green", "blue", "purple", "pink", "white", "grey", "black"]
    for hexa in paint.PALETTE.values():
        r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))
        assert 0.12 < 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.98, hexa


def test_only_a_printed_made_part_can_have_a_colour_and_only_one_of_the_palette():
    assert SystemSpec.model_validate(painted(deck="green")).part("deck").color == "green"
    for spec, why in ((painted(deck="teal"), "not a colour FORGE has"), (painted(motor_l="red"), "bought or not printed")):
        with pytest.raises(ValueError, match=why):
            SystemSpec.model_validate(spec)
    metal = painted(deck="red")
    metal["parts"][0]["material"] = "al6061"
    with pytest.raises(ValueError, match="not printed"):
        SystemSpec.model_validate(metal)


def test_an_edit_sets_and_clears_a_colour_as_one_transaction():
    ch = graph.apply_change(BASE, [{"part": "wheel_l", "color": "green"}, {"part": "wheel_r", "color": "green"}])
    assert ch.ok and [c for c in ch.changed if c["ref"].endswith(".color")] == [
        {"ref": "wheel_r.color", "before": "default", "after": "green", "via": None}, {"ref": "wheel_l.color", "before": "default", "after": "green", "via": None}]
    back = graph.apply_change(ch.spec, [{"part": "wheel_l", "color": None}])
    assert back.ok and "color" not in next(p for p in back.spec["parts"] if p["id"] == "wheel_l")
    assert not graph.apply_change(BASE, [{"part": "motor_l", "color": "red"}]).ok
    assert not graph.apply_change(BASE, [{"part": "deck", "color": "gold"}]).ok


def test_a_colour_is_what_every_file_and_picture_of_the_machine_shows():
    built = assemble(SystemSpec.model_validate(painted(wheel_l="green", deck="black")))
    comps = view.view(built)["components"]
    wheel = [c for c in comps if c["part"] == "wheel_l"]
    assert wheel[0]["color"] == paint.PALETTE["green"] and wheel[0]["painted"] is True      # the part's own solid
    assert all("painted" not in c or c["part"] in ("wheel_l", "deck") for c in comps)
    assert next(c for c in comps if c["part"] == "wheel_r")["color"] != paint.PALETTE["green"]
    rows = {r["ids"][0]: r for r in view.bom(built) if r["process"] != "Purchased"}
    assert rows["deck"]["color"] == "black" and "color" not in rows["wheel_r"]
    from forge.systems import package, printing, table
    assert package._bom_csv(list(rows.values())).count("PETG, black") == 1
    solids, _ = table.solids(built, [], set())
    assert {s.name: s.color for s in solids}["deck"] == paint.PALETTE["black"]
    from forge.systems.export import assembly_step
    data, rep = assembly_step(built)
    assert rep["ok"]
    text = data.decode("latin-1")
    assert "COLOUR_RGB" in text and "0.2" in text      # the STEP file names the colours it was given
    groups = printing.groups(built)
    assert not any({"wheel_l", "wheel_r"} <= {p.id for p in g} for g in groups)       # two colours are two prints


def test_changing_only_a_colour_builds_nothing_again_and_says_the_same_otherwise(monkeypatch):
    first = view.build_view(BASE)
    again = {"n": 0}
    real = view.assemble

    def counted(*a, **k):
        again["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(view, "assemble", counted)
    monkeypatch.setattr(view, "check_for_change", lambda res: (_ for _ in ()).throw(AssertionError("a build")))
    out = view.change_view(first["spec"], [{"part": "wheel_l", "color": "green"}])
    assert out["ok"] and again["n"] == 0
    colourless = lambda b: json.dumps({k: v for k, v in b.items() if k not in ("spec", "components", "bom")}, sort_keys=True)      # noqa: E731
    assert colourless(out["build"]) == colourless(first)
    assert [r["part"] for r in out["build"]["bom"]].count("Wheel") == 2      # a green wheel and a plain one are two lines to print
    assert [c["mesh"] for c in out["build"]["components"]] == [c["mesh"] for c in first["components"]]
    assert next(c for c in out["build"]["components"] if c["part"] == "wheel_l")["color"] == paint.PALETTE["green"]
    assert out["build"]["spec"]["parts"][5]["color"] == "green"
    # anything else about the machine is built again, and the colour stays
    monkeypatch.undo()
    other = view.change_view(out["spec"], [{"part": "wheel_l", "param": "diameter", "value": 100}])
    assert other["ok"] and next(c for c in other["build"]["components"] if c["part"] == "wheel_l")["color"] == paint.PALETTE["green"]


def test_the_page_lists_the_same_colours_with_the_same_values():
    import re
    from pathlib import Path

    ts = (Path(__file__).resolve().parents[2] / "frontend/src/lib/systems.ts").read_text()
    listed = re.findall(r'\{ id: "(\w+)", name: "\w+", hex: "(#[0-9a-f]{6})" \}', ts)
    assert dict(listed) == paint.PALETTE and [k for k, _ in listed] == list(paint.PALETTE)
    assert re.search(r'isPrinted = .*\["pla", "petg", "abs", "asa", "nylon", "tpu", "pc"\]', ts)
    assert all(paint.printed(m) for m in ("pla", "petg", "abs", "asa", "nylon", "tpu", "pc")) and not any(paint.printed(m) for m in ("al6061", "pom", "brass", "steel1018"))
