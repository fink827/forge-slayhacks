"""What somebody who watches a machine being designed is told: the model's text, the solids before they are checked, and each
check once it is final. None of it may change the machine or its checks."""
import asyncio
import base64
import gzip
import json
import struct

import test_systems_own as own_tests
from test_systems_own import ASK, GOOD, events

from forge.systems import examples, own, solids, view
from forge.worker import POOL

api, stand_in = own_tests.api, own_tests.stand_in      # the fixtures of that file, for the tests here


def test_a_watched_build_is_the_same_build_and_every_check_is_told_once():
    said = []
    seen = view.build_view(examples.robot_chassis(), said.append)
    alone = view.build_view(examples.robot_chassis())
    assert json.dumps(seen, sort_keys=True, default=str) == json.dumps(alone, sort_keys=True, default=str)
    checks = [e for e in said if e["type"] == "check"]
    assert sorted((e["id"], e["status"], e["title"]) for e in checks) == sorted((c["id"], c["status"], c["title"]) for c in alone["checks"])
    first, = (e for e in said if e["type"] == "solids")
    assert said[0] is first and first["parts"] == len(alone["parts"])
    raw = gzip.decompress(base64.b64decode(first["file"]))
    head = json.loads(raw[4:4 + struct.unpack("<I", raw[:4])[0]])
    assert [p["name"] for p in head["parts"]] == [c["name"] for c in alone["components"]]
    assert all(abs(a - b) < 0.2 for a, b in zip(head["bbox"]["size"], alone["bbox"]["size"]))      # a loose box: it only frames the picture
    assert head["motion"]["groups"][0]["components"] == ["wheel_l", "wheel_r"]


def test_a_picture_that_fails_does_not_stop_the_build(monkeypatch):
    monkeypatch.setattr(solids, "early", lambda *_: 1 / 0)
    said = []
    assert view.build_view(examples.motor_stand(), said.append)["checks"]
    assert {e["type"] for e in said} == {"check"}


def test_the_worker_pool_passes_on_what_a_build_says():
    async def go():
        said = []
        out = await POOL.run("system_build", examples.motor_stand(), on_event=said.append)
        return said, out
    said, out = asyncio.run(go())
    assert said[0]["type"] == "solids" and len(said) == 1 + len(out["checks"])


def test_the_comparison_is_made_with_the_build_and_found_again(api, stand_in, monkeypatch):  # noqa: F811
    from forge.systems import asked, build_cache
    request = "A motor on a bracket with a 60 mm wheel on its shaft"
    stand_in.script = ["from motor_stand\nwheel: diameter=60"]
    kinds, real = [], POOL.run
    monkeypatch.setattr(POOL, "run", lambda kind, *a, **k: kinds.append(kind) or real(kind, *a, **k))
    build_cache._asked.clear()
    r = events(api.post("/api/systems/own", json={"request": request}, headers={"X-Forge-Client": "own-model-tests-0002"}))
    build = r[-1]["data"]["build"]
    assert r[-1]["data"]["ok"] and "asked" not in build
    page = json.loads(json.dumps(build["spec"]), parse_float=lambda t: int(float(t)) if float(t).is_integer() else float(t))    # as JavaScript writes it
    got = api.post("/api/systems/asked", json={"spec": page, "request": request}, headers={"X-Forge-Client": "own-model-tests-0002"}).json()
    assert kinds == ["system_build"]                                      # one build for all of it
    from forge.systems import kind
    said = asked.asked_view(page, request) | {"kind": kind.compare(request, page)}   # the route adds what kind of thing it is
    assert got == json.loads(json.dumps(said)) and got["summary"]["matches"] >= 1


def test_the_text_comes_as_it_is_written_and_only_as_plain_text(stand_in, monkeypatch):  # noqa: F811
    monkeypatch.setattr(own, "TELL_S", 0.0)
    stand_in.script = ["from motor_stand\n\x1b[31mbase: \u202ewidth=90"]
    stand_in.delay = 0.01

    async def build(spec, seconds, say):
        say({"type": "check", "id": "fit", "title": "Fit", "status": "pass", "text": "It fits."})
        return GOOD

    async def collect():
        return [ev async for ev in own.run(ASK, build)]
    got = asyncio.run(collect())
    texts = [e["text"] for e in got if e["type"] == "text" and e["n"] == 1]
    assert len(texts) > 2 and all(b.startswith(a) for a, b in zip(texts, texts[1:]))
    assert texts[-1] == "from motor_stand\n[31mbase: width=90"
    assert {e["n"] for e in got if e["type"] == "text"} == {1, 2}       # FORGE can't read that one; the next proposal says its own number


def test_closing_while_the_model_writes_or_forge_builds_stops_it(stand_in):  # noqa: F811
    stopped = []

    async def build(spec, seconds, say):
        say({"type": "check", "id": "fit", "title": "Fit", "status": "pass", "text": "It fits."})
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            stopped.append("build")
            raise

    async def until(kind):
        run = own.run(ASK, build)
        async for ev in run:
            if ev["type"] == kind:
                break
        await run.aclose()
    asyncio.run(until("check"))
    assert stopped == ["build"]
    stand_in.delay = 0.2
    asyncio.run(until("text"))
    assert stand_in.left.wait(5)
