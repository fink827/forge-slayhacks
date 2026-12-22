"""How a machine works and why its sizes are what they are (forge/systems/explain.py), read over the three examples and every
machine of /made: each number in a sentence is one of the machine's own, and each sentence is one a person would write."""
from __future__ import annotations

import ast
import gzip
import json
import math
import re
from functools import lru_cache

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from forge.api import app
from forge.systems import asked, build_cache, examples, explain, made, view

EXAMPLES = ["robot_chassis", "gear_reduction", "gripper"]
IDS = [*EXAMPLES, *made.index()["ids"]]


@lru_cache(maxsize=None)
def told(mid: str) -> tuple[dict, str | None, dict]:
    """(the finished build, the request, the explanation)"""
    if mid in EXAMPLES:
        build, request = jsonable_encoder(view.build_view(getattr(examples, mid)())), None
    else:
        d = json.loads(gzip.decompress((made.HERE / f"{mid}.json.gz").read_bytes()))
        build, request = d["build"], d["request"]
    return build, request, explain.explain(build, request)


def sentences(out: dict) -> list[str]:
    rows = [r for s in out["sizes"].values() for r in s["rows"]]
    return [*(t for s in out["steps"] for t in s["say"]), *(s["intro"] for s in out["sizes"].values() if s["intro"]), *(w for r in rows for w in r["why"])]


def numbers(x, out: set[float]) -> set[float]:
    """Every number the build's answer holds, its texts and its solids left out."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k not in ("components", "transform", "explode"):
                numbers(v, out)
    elif isinstance(x, list):
        for v in x:
            numbers(v, out)
    elif isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        out.add(abs(float(x)))
    return out


@pytest.mark.parametrize("mid", IDS)
def test_three_to_seven_steps_about_parts_that_are_there(mid):
    build, _, out = told(mid)
    here = {p["id"] for p in build["parts"]}
    steps = out["steps"]
    assert 3 <= len(steps) <= 7
    assert len({s["id"] for s in steps}) == len({s["title"] for s in steps}) == len(steps)
    for s in steps:
        assert s["title"] and s["say"] and s["parts"], s
        assert set(s["parts"]) <= here
        assert len(s["say"]) <= 4
    known = [w["word"] for s in steps for w in s["words"]]
    assert len(known) == len(set(known)), "a word is explained once"
    if any(s["move"] for s in steps):
        assert build["run"]["motion"] or out["hand"]
    for pid, s in out["sizes"].items():
        assert pid in here and s["rows"], pid
        for r in s["rows"]:
            assert r["label"] and r["value"] and r["why"], (pid, r)
            assert r["kind"] in {"asked", "unsure", "differs", "linked", "default", "design", "fit", "bought"}
            assert set(r["parts"]) <= here and bool(r["follow"]) == bool(r["parts"])


SINGULAR = r"(screw|gear|plate|wheel|motor|bearing|part|size|leg|post|spacer|disc|arm|shaft|bracket|support|tooth|rod)"


@pytest.mark.parametrize("mid", IDS)
def test_the_sentences_are_sentences(mid):
    for t in (re.sub(r"“[^”]*”", "“…”", x) for x in sentences(told(mid)[2])):
        assert re.match(r"[A-Z0-9“(]", t) and t[-1] in ".”", t
        assert not re.search(r"None|nan|\binf\b|  |\{|\}|_| ,| \.|\.\.|,,|\(\)", t.replace("…", "")), t
        assert not re.search(r"\b(\w+) \1\b", t), t                                              # the the
        assert not re.search(r"(?<![\d.] )(?<![\d.])\b1 (screws|gears|plates|wheels|motors|bearings|parts|legs|posts|spacers|teeth|sizes)\b", t), t
        assert not re.search(rf"\b([2-9]|[1-9]\d+) {SINGULAR}\b(?!['’]| \w+s\b)", t), t
        assert not re.search(r"\b(both|the \d+) [a-z ]*s (is|has|turns|sits|holds)\b", t), t
        assert not re.search(r"\b(a) [aeio]\w", t) and not re.search(r"\ban [bcdfgjklmnpqrstvwxyz]\w", t), t
        assert " AI" not in t


def shown(text: str) -> list[tuple[float, int]]:
    """The numbers written in a sentence with their decimals. Names ("gear 2", "M3") and quoted words are not numbers."""
    text = re.sub(r"“[^”]*”", "", text)
    text = re.sub(r"\bM\d+(\.\d+)?|\b[a-z]+ \d+(?='s|’s)|\b(gear|shaft|bearing|motor|disc|wheel|arm|post|leg|shelf|support|bracket|spacer|hub|screw|plate|rod|plate shaft|standoff [a-z]) \d+(?! (mm|screws|teeth|and the))", "", text)
    return [(float(x), len(x.partition(".")[2])) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)]


@pytest.mark.parametrize("mid", IDS)
def test_every_number_is_the_machines_own(mid):
    build, request, out = told(mid)
    own = numbers(build, set())
    teeth = [v for p in build["spec"]["parts"] for k, v in {**p.get("params", {}), **{r.split(".")[1]: d["value"] for r, d in build["driven"].items() if r.startswith(p["id"] + ".")}}.items() if k == "teeth"]
    own |= {a / b for a in teeth for b in teeth if b}
    own |= {math.pi * d for d in own if d < 1000} | {x / 9.80665 for x in own if x < 500}       # once round a wheel; N·cm as kg at 1 cm
    counts = set(range(1, len(build["parts"]) + 1))
    f = explain.Facts(build)
    own |= {float(v) for vals in f.values.values() for v in vals.values() if isinstance(v, (int, float))}
    gaps = {abs(a - b) for a in list(own) for b in (2.5, 3, 3.4, 4, 5, 8, 10, 12, 16, 19, 22, 28, 35, 42.3) if abs(a - b) < 60}   # "0.2 mm wider"
    for s in out["steps"]:
        for t in s["say"]:
            for x, places in shown(t):
                assert x in counts or any(abs(round(v, places) - x) < 1e-9 or abs(float(f"{v:.1g}") - x) < 1e-9 or abs(float(f"{v:.3g}") - x) < 1e-9 for v in own), (x, t)
    for size in out["sizes"].values():
        for r in size["rows"]:
            for t in r["why"]:
                if " = " in t:
                    continue                                                                     # a sum: worked out in its own test
                for x, places in shown(t):
                    assert x in counts or any(abs(round(v, max(places, 2)) - x) < 6e-3 for v in own | gaps), (x, t)


@pytest.mark.parametrize("mid", IDS)
def test_sizes_are_the_resolved_ones_and_sums_add_up(mid):
    build, _, out = told(mid)
    f = explain.Facts(build)
    sums = 0
    for pid, size in out["sizes"].items():
        for r in size["rows"]:
            have = f.values.get(pid, {}).get(r["param"]) if r["param"] else None
            if isinstance(have, (int, float)) and not isinstance(have, bool) and (m := re.match(r"(?:\d+ × )?(-?[\d.]+)", r["value"])):
                assert float(m[1]) == pytest.approx(have + (f.values[pid].get("bore_clearance") or 0) * (r["param"] == "bore_diameter"), abs=0.006), (pid, r)
            for t in r["why"]:
                if m := re.search(r": ([\d.()+−×÷ ]+) = ([\d.]+)\.$", t):
                    sums += 1
                    tree = ast.parse(m[1].replace("−", "-").replace("×", "*").replace("÷", "/"), mode="eval")
                    assert all(isinstance(n, (ast.Expression, ast.BinOp, ast.Constant, ast.operator)) for n in ast.walk(tree))
                    assert eval(compile(tree, "sum", "eval")) == pytest.approx(float(m[2]), abs=0.011), t      # noqa: S307 -- numbers only, checked above
    if mid in EXAMPLES:
        assert sums >= 3


@pytest.mark.parametrize("mid", made.index()["ids"])
def test_what_was_asked_is_read_as_the_check_reads_it(mid):
    """The reader here works on meshes; it must give every row of the comparison that asked.py made on the solids."""
    d = json.loads(gzip.decompress((made.HERE / f"{mid}.json.gz").read_bytes()))
    rows = explain._Reader(d["request"], explain.Facts(d["build"])).run()
    key = ("start", "end", "thing", "status", "measured")
    assert [[r[k] for k in key] for r in rows] == [[r[k] for k in key] for r in d["asked"]["rows"]]


def test_screws_are_counted_right():
    for mid in IDS:
        build, _, out = told(mid)
        bolts = explain.Facts(build).bolts
        for s in out["steps"]:
            for t in s["say"]:
                if m := re.match(r"In all there are (\d+) screws", t):
                    assert int(m[1]) == len(bolts), (mid, t)


def test_the_examples_in_words():
    robot, gears, grip = (told(m)[2] for m in EXAMPLES)
    assert [s["id"] for s in gears["steps"]] == ["motor", "direct", "mesh1", "output", "result", "holds"]
    mesh = gears["steps"][2]
    assert "The pinion has 18 teeth and the output gear has 45, so the pinion has to turn 2.5 times for the output gear to turn once." in mesh["say"][0]
    assert mesh["say"][1] == "The output gear turns the other way round, 2.5 times slower and 2.5 times stronger (before losses)."
    assert {"pinion", "gear"} <= set(mesh["parts"])
    assert "One turn of a wheel rolls the robot 283 mm" in robot["steps"][2]["say"][0]
    assert "Both have 31 teeth, so they turn equally fast, but in opposite directions." in grip["steps"][2]["say"][0]
    bore = next(r for r in robot["sizes"]["wheel_l"]["rows"] if r["label"] == "Hole for the shaft")
    assert bore["value"] == "5.3 mm" and bore["why"][0].startswith("The shaft of the left motor is 5 mm thick. The hole is 0.3 mm wider")
    wheel = next(r for r in robot["sizes"]["wheel_l"]["rows"] if r["param"] == "diameter")
    assert "wheel_r" in wheel["parts"] and "the right wheel's diameter" in wheel["follow"]
    assert all(r["kind"] != "asked" for s in robot["sizes"].values() for r in s["rows"]), "nobody asked for anything"


def test_nothing_is_guessed_about_parts_that_only_stand_there():
    """One part is no machine; and where the design has neither a screw nor a seat, it isn't said that the parts hold each other."""
    plate = {"id": "plate", "name": "Plate", "template": "mounting_plate", "params": {"length": 80, "width": 50, "thickness": 5}}
    build = jsonable_encoder(view.build_view({"name": "Plate", "parts": [plate], "ground": "plate"}))
    out = explain.explain(build)
    assert out["steps"] == [] and {r["label"] for r in out["sizes"]["plate"]["rows"]} >= {"Length", "Width", "Thickness"}
    block = {"id": "block", "name": "Block", "template": "custom", "params": {"base_shape": "box", "length": 20, "width": 20, "height": 20}}
    build = jsonable_encoder(view.build_view({"name": "Two", "parts": [plate, block], "ground": "plate", "mates": [{"a": "plate.top", "b": "block.bottom"}]}))
    steps = explain.explain(build)["steps"]
    assert steps[-1]["say"] == ["There are no screws in this machine. The design says where each part goes, but not yet what keeps it there."]


def test_a_request_is_quoted_and_a_difference_said():
    build, _, _ = told("robot_chassis")
    rows = {r["param"]: r for r in explain.explain(build, "a robot base with 90 mm wheels and a deck 200 mm long")["sizes"]["wheel_l"]["rows"]}
    assert rows["diameter"]["kind"] == "asked" and "90 mm" in rows["diameter"]["why"][0]
    rows = {r["param"]: r for r in explain.explain(build, "a robot base with 70 mm wheels")["sizes"]["wheel_l"]["rows"]}
    assert rows["diameter"]["kind"] == "differs" and "This machine has 90 mm" in rows["diameter"]["why"][0]


def test_the_route_answers_from_the_held_machine_and_keeps_the_answer(monkeypatch):
    build, request, out = told("p04")
    with TestClient(app) as client:
        async def no(*a, **k):
            raise AssertionError("a held machine needs no worker")
        monkeypatch.setattr(build_cache.POOL, "run", no)
        build_cache._explained.clear()
        ask = {"spec": build["spec"], "request": request}
        r = client.post("/api/systems/explain", json=ask)
        assert r.status_code == 200 and r.json() == json.loads(json.dumps(out))
        assert len(build_cache._explained) == 1
        assert client.post("/api/systems/explain", json=ask).content == r.content
        assert client.post("/api/systems/explain", json={"spec": build["spec"], "request": "x" * 2001}).status_code == 422
    assert "systems/explain.py" in made.OUTSIDE
    assert asked.MATCH in explain.RANK
