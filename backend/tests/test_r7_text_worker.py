"""Regression cases from RC25 review 7."""
import asyncio
import threading
import time
from copy import deepcopy

import pytest

from forge import everyday, everyday_text, worker
from forge.ai import RuleInterpreter

read = RuleInterpreter().interpret


def test_sign_placement():
    coaster = read("a coaster", None).spec
    for message in ('add a name tag "Max" to it', 'a sign "HOT" on top of it', 'a sign "HOT" along the rim'):
        result = read(message, coaster)
        assert result.spec is None and result.action.action == "clarify"
    for words in ("HOT", "ADD IT", "ON TOP OF IT", "IT SAYS HOT"):
        result = read(f'a sign "{words}"', coaster)
        assert result.action.action == "create" and result.spec["features"][-1]["text"] == words


def test_sign_separator_runs():
    for sep in (" " * 900, ",.; " * 225, "\t" * 900):
        start = time.monotonic()
        result = everyday_text.request("a sign saying A" + sep + "1" + sep + "Z", None)
        assert time.monotonic() - start < 1
        if sep.isspace():
            assert result.spec["features"][-1]["text"] == "A 1 Z"


@pytest.mark.parametrize("pair", ["40 x 10 cm", "40×10cm", "400 mm by 10 cm", "40 cm x 100 mm"])
def test_shared_units(pair):
    spec = read(f'a sign "OPEN" {pair}', None).spec
    assert everyday.panel(spec)["values"] == {"width": 400, "height": 100}


@pytest.mark.parametrize("message,reason", [('a name tag "Ann" without a hole', "hole"),
                                             ('a sign "OPEN" with square corners', "square corners"),
                                             ('a sign "OPEN" with a border', "border")])
def test_unsupported_sign_details(message, reason):
    result = read(message, None)
    assert result.spec is None and reason in result.action.explanation


def test_compound_sign():
    sign = read('a sign "OPEN"', None).spec
    for message, width, holes in [('change the text to "CLOSED" and make it 200 mm wide', 200, 0),
                                  ('make it say "CLOSED" and add two holes', 160, 2),
                                  ('make it say CLOSED and add two holes', 160, 2),
                                  ('add two holes and make it 200 mm wide and make it say "CLOSED"', 200, 2)]:
        result = read(message, sign)
        assert result.spec, result.action.explanation
        assert result.spec["features"][-1]["text"] == "CLOSED"
        assert everyday.panel(result.spec)["values"]["width"] == width
        assert sum(f["op"] == "hole" for f in result.spec["features"]) == holes


@pytest.mark.parametrize("part,message,reason", [
    ('a sign "OPEN"', 'make it say "CLOSED" and add a border', "border"),
    ('a sign "OPEN"', 'engrave the letters and add three holes', "three"),
])
def test_atomic_edit(part, message, reason):
    spec = read(part, None).spec
    original = deepcopy(spec)
    result = read(message, spec)
    assert result.spec is None and reason in result.action.explanation
    assert spec == original


@pytest.mark.parametrize("message,reason", [("make it 120 mm wide with no rim", "with no rim"), ("make it 120 mm wide without a rim", "without a rim"),
                                             ("make it 120 mm wide, please, with a lid", "with a lid")])
def test_the_part_of_an_edit_that_was_not_done_is_said(message, reason):
    result = read(message, read("a coaster", None).spec)
    assert everyday.panel(result.spec)["values"]["diameter"] == 120
    assert f"I couldn't do “{reason}”." in result.action.explanation and "please" not in result.action.explanation


@pytest.mark.parametrize("message", ["make it 120 mm wide, please", "ok, make it 120 mm wide, thanks", "hey can you make it 120 mm wide please"])
def test_polite_words_are_not_reported(message):
    result = read(message, read("a coaster", None).spec)
    assert everyday.panel(result.spec)["values"]["diameter"] == 120 and "couldn't" not in result.action.explanation


def test_volume_admission(monkeypatch):
    pool = worker.CadPool(1)
    gate = threading.Event()
    jobs = []

    def run(kind, *args, timeout):
        jobs.append(kind)
        if kind == "solve":
            assert gate.wait(5)
        else:
            assert timeout == 0.01
        return kind

    monkeypatch.setattr(pool, "run_sync", run)
    monkeypatch.setattr(worker, "POOL", pool)

    async def check():
        solve = asyncio.create_task(pool.run("solve", timeout=180))
        queued = asyncio.create_task(asyncio.to_thread(pool.run_blocking, "volumes", timeout=0.01))
        for _ in range(100):
            if pool._waiting:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        assert pool._waiting == 1 and jobs == ["solve"]
        coaster = read("a coaster", None).spec
        spec = {**coaster, "features": [*coaster["features"], {"op": "fillet"}]}
        busy = everyday.check_features(coaster, spec, [])
        assert "server is busy" in busy.action.explanation and jobs == ["solve"]
        gate.set()
        assert await solve == "solve" and await queued == "volumes"
        assert pool.run_blocking("volumes", timeout=0.01) == "volumes"
        assert pool._waiting == pool._running == 0

    try:
        asyncio.run(check())
    finally:
        gate.set()
        pool.shutdown()


def test_volume_never_reuses_a_reserved_slot_or_resets_a_finished_job():
    from concurrent.futures import Future

    pool = worker.CadPool(1)
    try:
        slot = pool._get()  # a direct caller has reserved it but has not yet submitted
        with pytest.raises(worker.CadBusy):
            pool.run_blocking("volumes", timeout=0.01)
        assert pool._pool is slot and pool._running == 0
        finished = Future()
        finished.set_result(None)
        pool._reset(slot, timed_out=True, pending=finished)
        assert pool._pool is slot
    finally:
        pool.shutdown()
