"""The machine on a table (forge/systems/table.py): what the files say when they are read back, that a wrong one is refused,
the loop, what does not move, and the routes: what is stored, for how long, and one visitor's share of the workers."""
import asyncio
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import api, usdz
from forge.systems import build_cache, examples, motion, store, table
from forge.systems.build import assemble
from forge.systems.gripper import moved

client = TestClient(api.app)
CLEAR = {"status": "clear", "headline": ""}


@pytest.fixture(scope="module")
def machines():
    out = {}
    for name in ("robot_chassis", "gear_reduction", "gripper"):
        b = assemble(getattr(examples, name)())
        got = motion.plan(b)
        f = table.film(got["motion"], b.bbox["size"])
        out[name] = (b, got, table.make(b, got, CLEAR), f)
    return out


def test_the_examples_are_right_in_both_files(machines):
    for b, _, made, f in machines.values():
        for rep in made["reports"].values():
            assert rep["ok"] and rep["differs"] == [] and rep["solids"] == sum(len(p.world) for p in b.parts.values())
            assert np.allclose(rep["size_mm"], b.bbox["size"], atol=2 * rep["tolerance_mm"]) and abs(rep["lowest_mm"]) <= 2e-3
            assert rep["place_error_mm"] < 0.02 and rep["end_to_start_mm"] < 0.02 and rep["volume_error_pct"] < 0.5
        assert made["info"]["bytes"]["usdz"] < 8_000_000 and made["info"]["still"] is None
        assert made["files"]["webp"][8:12] == b"WEBP"
        r = table.read(made["files"]["usdz"])
        ours = {n for g in f.groups for n in g["components"]}
        assert {m["name"] for g in r["groups"] if g["turns"] for m in g["meshes"]} == ours      # the plan's solids go round, and no others


def test_the_colours_are_the_pages(machines):
    b, got, made, _ = machines["robot_chassis"]
    r = table.read(made["files"]["usdz"])
    look = {m["name"]: m["look"] for g in r["groups"] for m in g["meshes"]}
    wheel = next(n for n in got["motion"]["groups"][0]["components"] if n.startswith("wheel"))
    assert np.allclose(look[wheel]["color"], usdz._linear("#f0692d"), atol=1e-4) and look[wheel]["metallic"] < 0.1
    bought = next(c.name for p in b.parts.values() if p.kind == "purchased" for c in p.world)
    assert np.allclose(look[bought]["color"], usdz._linear("#8a8f98"), atol=1e-4) and look[bought]["metallic"] > 0.5


def test_the_wheels_roll_and_the_way_ends_where_it_began(machines):
    """Where a wheel touches the table it stands still: how far the base has gone and how far the wheel has turned agree."""
    b, _, made, f = machines["robot_chassis"]
    frames, way = table.read(made["files"]["usdz"])["drive"]
    assert f.kind == "drives" and np.allclose(way[0], 0) and np.allclose(way[-1], 0) and 0.2 < np.ptp(way[:, 0]) / 1000 < 0.3
    speed = np.linalg.norm(np.diff(way, axis=0), axis=1) * table.FPS
    assert speed.max() < table.DRIVE_MM_S * 1.01
    low = min(float(c.shape.BoundingBox().zmin) for p in b.parts.values() for c in p.world)
    for g in f.groups:
        touch = np.array([*g["origin"][:2], low])
        for k in range(len(frames) - 1):
            a, c = moved(g, f.values[k]), moved(g, f.values[k + 1])
            wheel = np.linalg.inv(a) @ np.append(touch, 1)          # the spot of the wheel that touches at k
            slip = (c @ wheel)[:3] + way[k + 1] - (touch + way[k])
            assert abs(slip[0]) < 0.02                               # a step of under 3°


def test_gears_keep_their_ratio_and_close():
    assert table.loop_turns([1, -0.4]) == 5 and table.loop_turns([1, 1 / 3, -12 / 25]) == 75 and table.loop_turns([1.0, 2 ** -0.5]) is None
    g = [{"part": "a", "motor": "m", "per_unit": 1.0}, {"part": "b", "motor": None, "per_unit": -17 / 61 * 13 / 59}]
    f = table.film({"kind": "turn", "groups": g, "ground": None, "of": "m", "of_label": "Motor", "speeds": []}, [100, 100, 100])
    assert f.seconds == pytest.approx(table.BACK_S) and f.closes == "there and back" and "one way and back" in f.says    # 3599 turns would be four hours
    assert f.values[0] == f.values[-1] == 0 and np.allclose(f.values, f.values[::-1]) and np.allclose(f.degrees(1), f.degrees(0) * g[1]["per_unit"])
    assert np.abs(np.diff(f.values)).max() * table.FPS <= table.WATCH_DEG_S * 1.01


def test_the_gripper_goes_from_open_to_its_object_and_back(machines):
    _, got, made, f = machines["gripper"]
    m = got["motion"]
    assert f.values[0] == f.values[-1] == m["open"] and f.values.max() == pytest.approx(max(m["open"], m["close"])) and f.values.min() == pytest.approx(min(m["open"], m["close"]))
    r = table.read(made["files"]["usdz"])
    assert r["faces"] == 180                      # its fingers reach out of the back of the CAD model: the person sees them
    assert "gives no closing speed" in made["info"]["says"]


def test_what_the_page_stops_stands_still(machines):
    b, got, _, _ = machines["gear_reduction"]
    for check, word in (({"status": "collision", "headline": "The gear meets the post."}, "The gear meets the post."), (None, "not checked")):
        made = table.make(b, got, check)
        r = table.read(made["files"]["usdz"])
        assert word in made["info"]["still"] and made["info"]["moves"] is None and all(x["ok"] for x in made["reports"].values())
        assert not any(g["turns"] for g in r["groups"]) and r["end"] is None and b"timeSamples" not in made["files"]["usdz"]
        assert "animations" not in json.loads(made["files"]["glb"][20:20 + int.from_bytes(made["files"]["glb"][12:16], "little")])


def test_a_file_that_differs_is_refused(machines):
    b, got, made, f = machines["robot_chassis"]
    parts, _ = table.solids(b, f.groups, set())
    size = b.bbox["size"]
    good = table.read(made["files"]["usdz"])
    assert table.verify(good, parts, f, size)["ok"]

    def wrong(change) -> list[str]:
        r = copy.deepcopy(good)
        change(r)
        rep = table.verify(r, parts, f, size)
        assert not rep["ok"]
        return rep["differs"]

    turning = next(i for i, g in enumerate(good["groups"]) if g["turns"])
    still = next(i for i, g in enumerate(good["groups"]) if not g["turns"])

    def shrink(r): r["groups"][still]["meshes"][0]["P"] = r["groups"][still]["meshes"][0]["P"] * 0.99
    def backwards(r): r["groups"][turning]["turns"]["q"][:, 1:] *= -1
    def jump(r): r["groups"][turning]["turns"]["q"][-1] = r["groups"][turning]["turns"]["q"][3]
    def lift(r): r["put"] = r["put"] + [0, 0, 1]
    def gone(r): r["groups"][still]["meshes"].pop()
    def stopped(r): r["groups"][turning]["turns"] = None
    def slides(r): r["drive"] = None
    assert good["groups"][still]["meshes"][0]["name"] in wrong(shrink)
    assert "motion" in wrong(backwards) and "loop" in wrong(jump) and "on the table" in wrong(lift) and "solids" in wrong(gone)
    assert "what moves" in wrong(stopped) and "path" in wrong(slides)


@pytest.mark.skipif(sys.platform != "darwin" or not Path("/usr/bin/usdchecker").exists(), reason="Apple's usdchecker is not installed")
def test_apples_usdchecker_accepts_them(machines, tmp_path):
    for name, (_, _, made, _) in machines.items():
        p = tmp_path / f"{name}.usdz"
        p.write_bytes(made["files"]["usdz"])
        r = subprocess.run(["/usr/bin/usdchecker", "--arkit", str(p)], capture_output=True, text=True)
        assert r.returncode == 0 and "Success" in r.stdout, r.stdout + r.stderr


# ---- the routes
@pytest.fixture
def worker_of(machines, monkeypatch):
    """The workers answer with files made above, at once; `asked` is what they were asked for."""
    asked = []

    async def run(kind, *args, **_):
        asked.append(kind)
        b, _, made, _ = machines["robot_chassis"]
        if kind == "system_motion":
            return {"motion": {}, "check": CLEAR}
        s = b.summary()
        return made | {"spec": args[0] | {"name": args[0].get("name", s["spec"]["name"])}, "summary": store.summary(s)}

    monkeypatch.setattr(build_cache.POOL, "run", run)
    for kept in ("_tables", "_table_examples", "_motion"):
        monkeypatch.setattr(build_cache, kept, type(getattr(build_cache, kept))())
    with store._conn() as c:
        c.execute("DELETE FROM systems WHERE owner LIKE 'phone:%'")
    return asked


def rows():
    with store._conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM systems WHERE owner LIKE 'phone:%'")]


def test_looking_stores_nothing_and_the_files_open_in_ar(worker_of):
    spec = examples.robot_chassis() | {"name": "Mine / yours"}
    a = client.post("/api/systems/table", json={"spec": spec}).json()
    assert a["moves"] == "drives" and "0.3 m/s" in a["says"] and not rows()
    f = client.get(a["files"]["usdz"])
    assert a["files"]["usdz"].startswith("/api/systems/table/") and a["files"]["usdz"].endswith("/Two-wheel-robot-base.usdz")
    assert f.status_code == 200 and f.headers["content-type"] == "model/vnd.usdz+zip" and "content-disposition" not in f.headers
    assert json.loads(f.headers["x-forge-verification"])["ok"] and f.content[:2] == b"PK"
    assert client.head(a["files"]["usdz"]).status_code == 200
    assert client.get(a["files"]["glb"]).headers["content-type"] == "model/gltf-binary" and client.get(a["files"]["webp"]).headers["content-type"] == "image/webp"
    client.post("/api/systems/table", json={"spec": spec})
    assert worker_of.count("system_table") == 1
    gone = client.get("/api/systems/table/0000/x.usdz")
    assert gone.status_code == 404 and "no longer kept" in gone.text


def test_a_link_holds_the_machine_and_nothing_about_who_made_it(worker_of):
    spec = examples.robot_chassis() | {"name": "For my phone"}
    ask = lambda: client.post("/api/systems/table/link", json={"spec": spec}, headers={"X-Forge-Client": "somebody-0123456789"}).json()  # noqa: E731
    token = ask()["token"]
    with store._conn() as c:
        c.execute("UPDATE systems SET created_at=created_at-1000 WHERE owner LIKE 'phone:%'")
    old = rows()[0]["created_at"]
    assert ask()["token"] == token and len(rows()) == 1 and rows()[0]["created_at"] > old + 900      # the same link, and its time starts again
    assert "somebody" not in json.dumps(rows()) and "testclient" not in json.dumps(rows())
    info = client.get(f"/api/systems/share/{token}/table").json()
    assert client.get(info["files"]["usdz"]).content[:2] == b"PK"
    assert client.get("/api/systems/saved", headers={"X-Forge-Client": "somebody-0123456789"}).json()["systems"] == []     # not among anyone's saved machines
    with store._conn() as c:
        c.execute("DELETE FROM systems WHERE owner LIKE 'phone:%'")
    assert client.get(info["files"]["usdz"]).status_code == 404       # a link that ended gives no file, kept or not


def test_links_have_a_limit_and_an_end(worker_of, monkeypatch):
    from forge.routes import systems_table as r

    monkeypatch.setattr(r, "MAX_SYSTEMS", 1)
    make = lambda n: client.post("/api/systems/table/link", json={"spec": examples.robot_chassis() | {"name": n}})  # noqa: E731
    assert make("a").status_code == make("b").status_code == 200 and len(rows()) == 2
    with store._conn() as c:
        c.execute("UPDATE systems SET created_at=? WHERE owner LIKE 'phone:%'", (time.time() - (r.KEEP_DAYS + 1) * 86400,))
    assert make("c").status_code == 200 and len(rows()) <= 2            # the old ones past the limit went
    monkeypatch.setattr(r, "MAX_RECENT_SYSTEMS", 1)      # "c", which is too young to go
    full = make("d")
    assert full.status_code == 503 and "no link was made" in full.text


def test_a_file_that_failed_its_comparison_is_not_given_out(worker_of, machines, monkeypatch):
    bad = copy.deepcopy(machines["robot_chassis"][2]["reports"])
    bad["usdz"] |= {"ok": False, "differs": ["motion"]}
    run = build_cache.POOL.run

    async def wrong(kind, *a, **k):
        out = await run(kind, *a, **k)
        return out | {"reports": bad} if kind == "system_table" else out

    monkeypatch.setattr(build_cache.POOL, "run", wrong)
    r = client.post("/api/systems/table", json={"spec": examples.robot_chassis() | {"name": "bad"}})
    assert r.status_code == 422 and "not given out" in r.text


def test_one_visitor_has_one_machine_in_the_making(monkeypatch):
    """Five machines of one visitor and one of another: at no moment two of the first visitor's, and the other does not wait."""
    busy, most, done = [], [], []

    async def run(kind, spec, *_a, **_k):
        if kind == "system_motion":
            return {"check": None}
        busy.append(spec["who"])
        most.append(busy.count("one"))
        await asyncio.sleep(0.02)
        busy.remove(spec["who"])
        done.append(spec["who"])
        return {"files": {"usdz": b""}}

    monkeypatch.setattr(build_cache.POOL, "run", run)
    monkeypatch.setattr(build_cache, "_tables", type(build_cache._tables)())

    async def all_():
        await asyncio.gather(*(build_cache.table({"who": "one", "n": i}, "one") for i in range(5)), build_cache.table({"who": "two"}, "two"))

    asyncio.run(all_())
    assert max(most) == 1 and done.index("two") <= 1 and not build_cache._table_lines
    assert len(build_cache._tables) <= build_cache.KEEP_TABLES


def test_the_example_is_the_one_the_page_shows(worker_of):
    """Its files come under its own name, with no link and nothing stored."""
    async def built(spec):
        return {"spec": spec}

    import forge.routes.systems_table as r
    old, r.build_cache.built = r.build_cache.built, built
    try:
        a = client.get("/api/systems/table/example/robot_chassis").json()
        assert client.get(a["files"]["usdz"]).status_code == 200 and not rows()
    finally:
        r.build_cache.built = old
    assert client.get("/api/systems/table/example/nothing").status_code == 404
