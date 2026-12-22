"""The machines of the page /made: what is shipped is what the model wrote and what FORGE finds on it today."""
import asyncio
import gzip
import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient

from forge import api
from forge.systems import architect, made, own

ROOT = Path(__file__).resolve().parents[2]
PAGE = json.loads((ROOT / "frontend/src/data/made-machines.json").read_text())
IDS = made.index()["ids"]
client = TestClient(api.app)
_spec = importlib.util.spec_from_file_location("made_machines", ROOT / "backend/scripts/made_machines.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


def one(mid):
    return json.loads(gzip.decompress((made.HERE / f"{mid}.json.gz").read_bytes()))


def test_the_page_the_files_and_the_server_have_the_same_machines():
    assert 20 <= len(IDS) <= 30 and len(set(IDS)) == len(IDS)
    assert [m["id"] for m in PAGE["machines"]] == IDS
    assert sorted(p.name for p in made.HERE.iterdir()) == sorted(["index.json", *(f"{i}.json.gz" for i in IDS)])
    assert sorted(p.name for p in script.PUBLIC.iterdir()) == sorted(f"{i}.{x}" for i in IDS for x in ("bin", "webp"))


def test_every_machine_is_the_models_answer_unedited_and_right():
    for mid, row in zip(IDS, PAGE["machines"]):
        m = one(mid)
        spec, declined, problems = own.read(m["answer"])
        assert (spec, declined, problems) == (m["spec"], None, []), mid
        assert architect.judge(m["build"]) == [] and own.differences(m["asked"]) == [], mid
        assert not m["motion"]["check"] or m["motion"]["check"]["status"] != "collision", mid
        assert (m["model"], m["date"], m["request"]) == (PAGE["model"], PAGE["date"], row["request"]), mid
        # the page says what the build says, its warnings with it
        assert row == script.entry({"id": mid, "request": m["request"], "from": row["from"]}, m) | {"look": row["look"]}, mid


def test_one_built_again_today_is_its_file():
    """The quickest of them; the script builds all of them again."""
    mid = min(IDS, key=lambda i: (made.HERE / f"{i}.json.gz").stat().st_size)
    m = one(mid)
    got = json.loads(json.dumps(made.machine(m["spec"], m["request"])))
    assert got["asked"] == m["asked"]
    assert {k: v for k, v in got["build"].items() if k != "components"} == {k: v for k, v in m["build"].items() if k != "components"}
    assert got["motion"]["motion"] == m["motion"]["motion"]
    assert [(c["name"], c["mesh"]["triangle_count"]) for c in got["build"]["components"]] == [(c["name"], c["mesh"]["triangle_count"]) for c in m["build"]["components"]]


def test_the_route_gives_the_kept_file_and_nothing_else():
    r = client.get(f"/api/systems/made/{IDS[0]}")
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip" and r.json() == one(IDS[0])
    for name in ("nothing", "index", "..%2Fmade", "%2e%2e%2fexamples"):
        assert client.get(f"/api/systems/made/{name}").status_code == 404


def test_files_of_another_version_are_built_again(monkeypatch):
    """One is enough to see it: the new answer is given, with the sentence and the model's text as they were."""
    from forge import worker

    asked = []

    def run_sync(self, kind, *args, **_):
        asked.append((kind, *args))
        return {"build": {"new": True}, "asked": None, "motion": None}

    monkeypatch.setattr(worker.CadPool, "run_sync", run_sync)
    monkeypatch.setattr(made, "_again", {})
    monkeypatch.setattr(made, "index", lambda: {"code": made.code(), "ids": IDS[:1]})
    asyncio.run(made.catch_up())
    assert asked == []                                   # they are of this code: no work at a start
    monkeypatch.setattr(made, "index", lambda: {"code": "another", "ids": IDS[:1]})
    asyncio.run(made.catch_up())
    old = one(IDS[0])
    assert asked == [("low_priority",), ("system_made", old["spec"], old["request"])]
    assert json.loads(gzip.decompress(made.packed(IDS[0]))) == old | {"build": {"new": True}, "asked": None, "motion": None}
    assert made.stale() == []


# ------------------------------------------------------------------------------------------ the script
def test_only_right_first_answers_are_candidates(tmp_path):
    exam = json.loads(script.PRACTICE.read_text())["requests"]
    said = {r["id"]: r["request"] for r in exam}
    for mid, passed, proposals, declined in (("p01", True, 1, False), ("p02", True, 2, False), ("p03", False, 1, False), ("p33", True, 1, True)):
        (tmp_path / f"{mid}.json").write_text(json.dumps({"id": mid, "pass": passed, "proposals": proposals, "declined": declined}))
        (tmp_path / f"{mid}.attempt1.json").write_text(json.dumps({"answer": f"answer {mid}"}))
    assert [(r["id"], r["request"], r["answer"]) for r in script.from_exam(tmp_path)] == [("p01", said["p01"], "answer p01")]
    (tmp_path / "right.jsonl").write_text("\n".join(json.dumps({"key": k, "request": f"request {k}"}) for k in (1, 2, 3, 4)))
    (tmp_path / "ask.judged.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"key": [1, 0.0], "answer": "a", "problems": []}, {"key": [1, 0.8], "answer": "warm", "problems": []},
        {"key": [2, 0.0], "answer": "b", "problems": ["no"]}, {"key": [3, 0.0], "answer": "c", "problems": None},
        {"key": [4, 0.0], "answer": "cannot do it", "problems": []})))
    assert [(r["id"], r["request"], r["answer"]) for r in script.from_mined(tmp_path)] == [("m1", "request 1", "a")]


def test_a_request_from_its_lessons_is_found(tmp_path):
    f = tmp_path / "lessons.jsonl"
    f.write_text(json.dumps({"messages": [{"role": "user", "content": "known by heart "}, {"role": "assistant", "content": "x"}]}) + "\n\n")
    assert script.learned([f], {"known by heart", "new to it"}) == {"known by heart"}


def test_twins_are_left_out_and_picks_come_first():
    rows = [{"id": i, "request": one(i)["request"], "f": script.features(one(i)["spec"])} for i in IDS]
    rows += [rows[0] | {"id": "twin"}]
    out = [r["id"] for r in script.order(rows, [IDS[-1]], len(rows), {IDS[1]})]
    assert out[0] == IDS[-1] and IDS[1] not in out
    assert len({"twin", IDS[0]} & set(out)) == 1


def test_an_answer_that_no_longer_passes_is_refused(tmp_path):
    m = one(min(IDS, key=lambda i: (made.HERE / f"{i}.json.gz").stat().st_size))
    assert "line 1" in script.make({"request": m["request"], "answer": "no such line at all"}, str(tmp_path))["why"].lower()
    # the same machine, asked for with another number than it has
    quote = next(r["quote"] for r in m["asked"]["rows"] if r["status"] == "matches" and any(c.isdigit() for c in r["quote"]))
    other = script.re.sub(r"\d+", lambda x: str(int(x[0]) + 7), quote, count=1)
    got = script.make({"request": m["request"].replace(quote, other, 1), "answer": m["answer"]}, str(tmp_path))
    assert "The request says" in got["why"]
    assert not list(tmp_path.iterdir())
