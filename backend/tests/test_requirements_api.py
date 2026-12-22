"""A project's requirements over HTTP and in the chat, and a database made before they existed."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from forge import db
from forge.api import app
from forge.requirements import evaluate, load_rows
from forge.spec import default_spec, resolve

# 40 × 20 × 10 mm PLA block: 8000 mm³ × 1.24 g/cm³ = 9.92 g
MASS = 9.92


def block(**params):
    s = default_spec("custom")
    s["params"].update({"base_shape": "box", "length": 40.0, "width": 20.0, "height": 10.0, **params})
    s["features"] = []
    return s


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def project(client, spec=None):
    return client.post("/api/projects", json={"spec": spec} if spec else {}).json()["project"]["id"]


def check(client, pid, **body):
    r = client.post(f"/api/projects/{pid}/requirements/check", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_put_get_and_clear(client):
    pid = project(client, block())
    url = f"/api/projects/{pid}/requirements"
    assert client.get(url).json() == {"requirements": None, "text": None, "words": []}
    r = client.put(url, json={"requirements": {"max_mass_g": 10, "material": None}}).json()
    assert r["requirements"] == {"max_mass_g": 10} and r["words"] == ["weigh at most 10 g"]
    assert client.get(url).json() == r
    assert client.get(f"/api/projects/{pid}").json()["requirements"] == {"max_mass_g": 10}
    bad = client.put(url, json={"requirements": {"max_mas_g": 10}})
    assert bad.status_code == 422 and "max_mas_g" in " ".join(bad.json()["errors"])
    assert client.get(url).json()["requirements"] == {"max_mass_g": 10}  # a refused set changes nothing
    assert client.put(url, json={"requirements": {}}).json()["requirements"] is None


def test_another_browser_can_not_read_or_change_them(client):
    pid = project(client, block())
    other = {"X-Forge-Client": "another-browser-0001"}
    url = f"/api/projects/{pid}/requirements"
    assert client.get(url, headers=other).status_code == 404
    assert client.put(url, json={"requirements": {"max_mass_g": 1}}, headers=other).status_code == 404
    assert client.post(url + "/check", json={}, headers=other).status_code == 404
    assert client.post(url + "/text", json={"text": "under 5 g"}, headers=other).status_code == 404


def test_static_rows_follow_every_version(client):
    pid = project(client, block())
    client.put(f"/api/projects/{pid}/requirements", json={"requirements": {"max_mass_g": 10, "max_size_mm": [40, 20, 10]}})
    c = check(client, pid)
    assert c["passed"] and (c["met"], c["total"], c["unchecked"]) == (2, 2, 0) and c["version"]["number"] == 1
    assert next(r for r in c["results"] if r["requirement"] == "max_mass_g")["value"] == pytest.approx(MASS)
    client.post(f"/api/projects/{pid}/versions", json={"spec": block(height=11.0)})
    c = check(client, pid)
    assert not c["passed"] and c["met"] == 0 and c["version"]["number"] == 2
    assert next(r for r in c["results"] if r["requirement"] == "max_mass_g")["value"] == pytest.approx(MASS * 1.1)


def test_load_is_unchecked_until_asked_and_never_stale(client):
    pid = project(client, block())
    client.put(f"/api/projects/{pid}/requirements", json={"requirements": {
        "max_mass_g": 11, "load": {"force_n": 20, "min_safety_factor": 2}}})
    c = check(client, pid)
    row = next(r for r in c["results"] if r["requirement"] == "load.min_safety_factor")
    assert row["passed"] is None and row["measured"] is None and c["unchecked"] == 1 and not c["passed"]

    c = check(client, pid, run_load=True)
    row = next(r for r in c["results"] if r["requirement"] == "load.min_safety_factor")
    # the same number as the checker gives in one go
    whole = evaluate(block(), {"load": {"force_n": 20, "min_safety_factor": 2}})["results"][0]
    assert row["value"] == pytest.approx(whole["value"], rel=1e-6) and row["passed"] is whole["passed"] is True and c["passed"]
    assert check(client, pid)["passed"]  # stored with this design

    client.post(f"/api/projects/{pid}/versions", json={"spec": block(height=9.0)})
    c = check(client, pid)
    assert c["unchecked"] == 1 and not c["passed"] and c["strength"] is None
    assert c["earlier"]["version"] == 1 and c["earlier"]["rows"][0]["value"] == row["value"]  # named as v1's
    # another load is another question: the old answer is not offered for it
    client.put(f"/api/projects/{pid}/requirements", json={"requirements": {"load": {"force_n": 30, "min_safety_factor": 2}}})
    c = check(client, pid)
    assert c["unchecked"] == 1 and c["earlier"] is None


def test_the_split_gives_the_rows_of_the_whole():
    spec = resolve(block()).canonical()
    req = {"max_mass_g": 10, "load": {"force_n": 20, "min_safety_factor": 2, "max_deflection_mm": 1}}
    whole = evaluate(spec, req)
    static = evaluate(spec, req, run_load=False)
    assert [r["requirement"] for r in static["results"]] == ["max_mass_g"] and not static["passed"]
    load = load_rows(spec, req["load"])
    assert [r["requirement"] for r in static["results"] + load["rows"]] == [r["requirement"] for r in whole["results"]]
    assert [r["passed"] for r in static["results"] + load["rows"]] == [r["passed"] for r in whole["results"]]


def test_requirements_the_new_part_can_not_answer_are_said(client):
    pid = project(client, block())
    client.put(f"/api/projects/{pid}/requirements", json={"requirements": {"params": {"height": {"max": 12}}}})
    assert check(client, pid)["passed"]
    client.post(f"/api/projects/{pid}/versions", json={"spec": default_spec("wheel")})
    c = check(client, pid)
    assert not c["passed"] and c["results"] == [] and "height" in " ".join(c["errors"])


def test_a_check_the_part_does_not_have_is_not_met(client):
    pid = project(client, default_spec("sheet_metal_bracket"))  # bent sheet isn't printed: no orientation check
    r = client.post(f"/api/projects/{pid}/requirements/text", json={"text": "prints without supports"}).json()
    assert r["added"] == {"checks_pass": ["orientation"]} and r["notes"]
    c = check(client, pid)
    assert c["error"] is None and c["results"][0]["passed"] is False and "no such check" in c["results"][0]["measured"]


def test_sentences_in_the_tab(client):
    pid = project(client, block())
    url = f"/api/projects/{pid}/requirements/text"
    r = client.post(url, json={"text": "hold 8 kg, under 15 g and waterproof"}).json()
    assert r["requirements"] == {"load": {"load_kg": 8, "min_safety_factor": 2}, "max_mass_g": 15}
    assert r["unread"] == ["waterproof"] and r["notes"] and r["text"] == "hold 8 kg, under 15 g and waterproof"
    r = client.post(url, json={"text": "safety factor 3"}).json()
    assert r["requirements"]["load"] == {"load_kg": 8, "min_safety_factor": 3}
    r = client.post(url, json={"text": "pretty"}).json()
    assert r["added"] == {} and r["unread"] == ["pretty"] and r["requirements"]["max_mass_g"] == 15


def test_chat_sets_checks_and_removes(client):
    pid = project(client, block())
    say = lambda t: client.post(f"/api/projects/{pid}/chat", json={"message": t}).json()  # noqa: E731
    r = say("it must hold 2 kg and weigh under 9 g, and look nice")
    text = r["reply"]["content"]
    assert r["version"] is None and r["build"] is None and len(r["project"]["versions"]) == 1  # nothing was edited
    assert r["reply"]["meta"]["engine"] == "requirements"
    assert r["project"]["requirements"] == {"load": {"load_kg": 2, "min_safety_factor": 2}, "max_mass_g": 9}
    assert "0 of 2 met, 1 not checked yet" in text and "mass is 9.92 g, wanted ≤ 9 g" in text
    assert "No safety factor was given" in text and "“look nice”" in text
    r = say("remove the weight limit")
    assert r["project"]["requirements"] == {"load": {"load_kg": 2, "min_safety_factor": 2}}
    # an edit still edits, and keeps them
    r = say("make it 12 mm high")
    assert r["version"] is not None and r["project"]["requirements"] is not None
    r = say("clear the requirements")
    assert r["project"]["requirements"] is None


def test_chat_before_there_is_a_design(client):
    pid = project(client)
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "it must weigh under 20 g"}).json()
    assert r["project"]["requirements"] == {"max_mass_g": 20} and "as soon as there is a design" in r["reply"]["content"]
    assert client.post(f"/api/projects/{pid}/requirements/check", json={}).json()["version"] is None


def test_a_database_from_before_requirements_opens_and_keeps_its_designs(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:  # the tables as main [revision omitted] makes them
        c.executescript("""
          CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
            head_version_id TEXT, owner TEXT NOT NULL DEFAULT 'local');
          CREATE TABLE versions (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            parent_id TEXT, number INTEGER NOT NULL, spec_json TEXT NOT NULL, summary_json TEXT, message TEXT,
            source TEXT NOT NULL, created_at REAL NOT NULL);
          INSERT INTO projects VALUES ('p1', 'Old bracket', 1, 2, 'v1', 'someone');
          INSERT INTO versions VALUES ('v1', 'p1', NULL, 1, '{"template": "bracket"}', NULL, 'made', 'rules', 1);""")
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init()
    db.init()  # a second start changes nothing
    p = db.get_project("p1")
    assert (p["name"], p["owner"], p["requirements"]) == ("Old bracket", "someone", None)
    assert p["versions"][0]["spec"] == {"template": "bracket"}
    db.set_requirements("p1", {"max_mass_g": 5}, "under 5 g")
    db.add_load_check("p1", "v1", "h", {"force_n": 1}, {"rows": [], "strength": None})
    assert db.get_project("p1")["requirements"] == {"max_mass_g": 5} and db.load_check("p1", {"force_n": 1})["version"] == 1
    assert db.create_project("New", "someone")["requirements"] is None
    db.delete_project("p1")
    assert db.load_check("p1", {"force_n": 1}) is None  # gone with its project


def test_solve_streams_steps_and_saves_nothing_until_kept(client):
    import json

    from forge.routes import requirements as routes

    pid = project(client, block())
    url = f"/api/projects/{pid}/requirements"
    assert client.post(url + "/solve").status_code == 400  # nothing to meet yet
    client.put(url, json={"requirements": {"max_mass_g": 7, "load": {"force_n": 20, "min_safety_factor": 2}}})
    events = [json.loads(x) for x in client.post(url + "/solve").text.splitlines()]
    assert events[-1]["type"] == "result" and any(e["type"] == "step" for e in events)
    out = events[-1]["data"]
    assert out["passed"] and len(client.get(f"/api/projects/{pid}").json()["versions"]) == 1 and not routes._solving
    c = check(client, pid)
    assert c["unchecked"] == 1 and c["earlier"] is None  # an unkept result is no version's
    v = client.post(f"/api/projects/{pid}/versions", json={"spec": out["spec"], "message": "met", "source": "solver"}).json()["version"]
    assert v["source"] == "solver"
    assert check(client, pid)["passed"]  # the solver's fine-mesh result belongs to this design: no second run

    routes._solving.add("someone-else")
    try:
        r = client.post(url + "/solve")
        assert r.status_code == 503 and "try again" in r.json()["detail"]
    finally:
        routes._solving.discard("someone-else")
