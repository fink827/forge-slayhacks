"""A change of colour is answered from the build the API already holds (systems/recolour.py, build_cache.recoloured): the same
bytes a real build gives, and nothing but a colour is ever answered that way."""
import gzip
import json

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from forge.api import app
from forge.systems import build_cache, examples, made, view
from forge.systems.recolour import colourless, recolour, same_solids

H = {"X-Forge-Client": "systems-recolour-tests-01"}


def plain(x):
    return json.loads(json.dumps(jsonable_encoder(x)))


def painted(spec, colours):
    return spec | {"parts": [p | ({"color": colours[p["id"]]} if colours.get(p["id"]) else {}) for p in colourless(spec)["parts"]]}


def sets(spec):
    ids = [p["id"] for p in spec["parts"] if not p.get("hardware") and (p.get("material") or "pla") in view.PRINTED]
    return [{ids[0]: "red"}, {i: c for i, c in zip(ids, ["blue", "pink", "white", "blue", "orange", "pink"])}]


@pytest.mark.parametrize("make", [examples.robot_chassis, examples.gear_reduction, examples.gripper])
def test_it_is_the_answer_a_build_gives(make):
    base = plain(view.build_view(make()))
    groups = same_solids(base)
    assert groups
    for colours in sets(base["spec"]):
        spec = painted(base["spec"], colours)
        got = plain(view.view(view._assemble(spec)))
        assert json.dumps(recolour(base, got["spec"], groups)) == json.dumps(got), colours
        # and from a coloured answer to another one, with what the plain one said about equal solids
        assert json.dumps(recolour(got, base["spec"], groups)) == json.dumps(base)


def test_numbered_parts_split_and_join_again():
    machine = next(m for m in (json.loads(gzip.decompress(made.packed(i))) for i in made.index()["ids"]) if any(r["qty"] >= 4 and r["process"] == "3D print" for r in m["build"]["bom"]))
    base = plain(view.build_view(machine["build"]["spec"]))
    row = next(r for r in base["bom"] if r["qty"] >= 4 and r["process"] == "3D print")
    for colours in ({row["ids"][1]: "red"}, {row["ids"][0]: "red", row["ids"][2]: "red"}, {i: "blue" for i in row["ids"]}):
        got = plain(view.view(view._assemble(painted(base["spec"], colours))))
        assert json.dumps(recolour(base, got["spec"], same_solids(base))) == json.dumps(got), colours


def test_colours_that_hide_whether_two_lines_are_one_solid():
    base = plain(view.build_view(painted(view.build_view(examples.robot_chassis())["spec"], {"wheel_l": "red", "wheel_r": "blue"})))
    assert same_solids(base) is None


def test_the_route_builds_nothing_for_a_colour_and_builds_for_everything_else(monkeypatch):
    c = TestClient(app)
    shown = c.post("/api/systems/build", json={"spec": examples.robot_chassis()}, headers=H).json()
    jobs, run = [], build_cache.POOL.run

    async def counted(kind, *a, **k):
        jobs.append(kind)
        return await run(kind, *a, **k)
    monkeypatch.setattr(build_cache.POOL, "run", counted)
    ask = {"spec": shown["spec"], "edits": [{"part": "wheel_l", "color": "green"}, {"part": "wheel_r", "color": "green"}]}
    quick = c.post("/api/systems/change", json=ask, headers=H).json()
    assert quick["ok"] and jobs == []
    assert [x["after"] for x in quick["changed"]] == ["green", "green"]

    async def nothing(*_):
        return None
    monkeypatch.setattr(build_cache, "recoloured", nothing)
    slow = c.post("/api/systems/change", json=ask, headers=H).json()
    assert jobs == ["system_change"] and slow == quick
    monkeypatch.undo()
    monkeypatch.setattr(build_cache.POOL, "run", counted)
    jobs.clear()
    again = c.post("/api/systems/change", json={"spec": quick["spec"], "edits": [{"part": "wheel_l", "color": "default"}]}, headers=H).json()      # the coloured one is held too
    assert again["ok"] and jobs == [] and "color" not in next(p for p in again["spec"]["parts"] if p["id"] == "wheel_l")
    refused = c.post("/api/systems/change", json={"spec": shown["spec"], "edits": [{"part": "motor_l", "color": "green"}]}, headers=H).json()
    assert not refused["ok"] and refused["errors"]
    c.post("/api/systems/change", json={"spec": shown["spec"], "edits": [{"part": "wheel_l", "color": "red"}, {"part": "wheel_l", "param": "diameter", "value": 92}]}, headers=H)
    assert "system_change" in jobs
