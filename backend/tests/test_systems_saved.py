"""Saved systems when something is wrong: a write that starts from an old version, a damaged row,
a name that a spreadsheet would run."""
import csv
import io
import secrets

import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.systems import store
from forge.systems.package import _bom_csv

client = TestClient(app, raise_server_exceptions=False)
BLOCK = {"kind": "system", "name": "One block", "parts": [{"id": "block", "template": "custom"}]}


@pytest.fixture
def me():
    return {"X-Forge-Client": secrets.token_hex(16)}   # a workspace of its own for each test


def save(me, name="One block"):
    r = client.post("/api/systems/saved", json={"spec": BLOCK | {"name": name}}, headers=me)
    assert r.status_code == 200, r.text
    return r.json()["system"]["id"]


def put(me, sid, name, **more):
    return client.put(f"/api/systems/saved/{sid}", json={"spec": BLOCK | {"name": name}, **more}, headers=me)


def change(me, sid, **more):
    return client.post("/api/systems/change", headers=me, json={
        "spec": BLOCK, "system_id": sid, "edits": [{"part": "block", "param": "length", "value": 70}], **more})


def damage(sid, column, text, table="systems", key="id"):
    with store._conn() as c:
        assert c.execute(f"UPDATE {table} SET {column}=? WHERE {key}=?", (text, sid)).rowcount


# ------------------------------------------------------------------ bom.csv
def test_names_in_the_parts_list_are_text_not_formulas():
    row = {"item": 1, "qty": 2, "part": '=HYPERLINK("http://x","y")', "process": "3D print", "material": "+PLA",
           "mass_g": 1.5, "source": "@SUM(A1)", "ids": ["a", "b"]}
    cells = list(csv.reader(io.StringIO(_bom_csv([row, row | {"part": "Deck", "material": "PLA", "source": None}]))))
    assert cells[1] == ["1", "2", '\'=HYPERLINK("http://x","y")', "3D print", "'+PLA", "1.50", "'@SUM(A1)", "a b"]
    assert cells[2] == ["1", "2", "Deck", "3D print", "PLA", "1.50", "", "a b"]


# ------------------------------------------------------------------ base_version
def test_a_write_that_starts_from_an_old_version_is_refused(me):
    sid = save(me)
    assert put(me, sid, "Second", base_version=1).json()["system"]["version"] == 2
    for r in (put(me, sid, "Too late", base_version=1), change(me, sid, base_version=1), put(me, sid, "Ahead", base_version=9)):
        assert r.status_code == 409, r.text
        assert "version 2" in r.json()["detail"] and "Nothing was saved" in r.json()["detail"]
    now = client.get(f"/api/systems/saved/{sid}", headers=me).json()["system"]
    assert (now["version"], now["name"], len(now["versions"])) == (2, "Second", 2)
    assert change(me, sid, base_version=2).json()["system"]["version"] == 3
    # a client that does not send it works as before
    assert put(me, sid, "Old client").json()["system"]["version"] == 4
    assert change(me, sid).json()["system"]["version"] == 5


def test_a_write_overtaken_or_deleted_while_it_was_built_is_refused(me, monkeypatch):
    """The first check passes; the other write lands during the rebuild. The store decides."""
    from forge.routes import systems as routes

    sid, owner, run = save(me), me["X-Forge-Client"], routes.POOL.run

    def meanwhile(act):
        async def slow(*a, **k):
            out = await run(*a, **k)
            act(out["build"] if "build" in out else out)
            return out
        monkeypatch.setattr(routes.POOL, "run", slow)

    meanwhile(lambda b: store.add_version(sid, owner, b, "The other tab"))
    assert put(me, sid, "Mine", base_version=1).status_code == 409
    assert change(me, sid, base_version=2).status_code == 409
    assert store.get(sid, owner)["version"] == 3
    meanwhile(lambda b: store.delete(sid, owner))
    assert change(me, sid).status_code == 404


def test_an_old_version_comes_with_its_own_number_not_the_newest(me):
    """Paired with the newest number, a change made to the old design would pass the check and overwrite."""
    sid = save(me, "First")
    put(me, sid, "Second", base_version=1)
    old = client.get(f"/api/systems/saved/{sid}?version=1", headers=me).json()
    assert old["build"]["spec"]["name"] == "First" and (old["system"]["version"], old["system"]["current_version"]) == (1, 2)
    assert change(me, sid, spec=old["build"]["spec"], base_version=old["system"]["version"]).status_code == 409
    now = client.get(f"/api/systems/saved/{sid}", headers=me).json()["system"]
    assert (now["version"], now["current_version"]) == (2, 2)


def test_a_version_says_which_request_made_it(me):
    sid = save(me)
    put(me, sid, "Second", base_version=1, op="mine")
    assert change(me, sid, base_version=2, op="other").json()["system"]["versions"][0]["op"] == "other"
    put(me, sid, "Old client")
    assert [v["op"] for v in client.get(f"/api/systems/saved/{sid}", headers=me).json()["system"]["versions"]] == [None, "other", "mine", None]


# ------------------------------------------------------------------ damaged rows
@pytest.mark.parametrize("text", ["{not json", "[1]", '{"mass_g": NaN}', '{"mass_g": 1e999}', '{"a": "\\ud800"}', "[" * 100_000])
def test_a_damaged_summary_hides_nothing(me, text):
    good, bad = save(me, "Good"), save(me, "Bad")
    damage(bad, "summary_json", text)
    r = client.get("/api/systems/saved", headers=me)
    assert r.status_code == 200, r.text
    rows = {s["id"]: s for s in r.json()["systems"]}
    assert rows[good]["summary"]["parts"] == 1 and rows[bad]["summary"] is None and rows[bad]["name"] == "Bad"
    assert rows[good]["readable"] and rows[bad]["readable"]        # the design itself is whole, so it opens
    assert client.get(f"/api/systems/saved/{bad}", headers=me).json()["build"]["spec"]["name"] == "Bad"
    for sid in (good, bad):
        client.delete(f"/api/systems/saved/{sid}", headers=me)


@pytest.mark.parametrize("text", ["{not json", "[1]", "null", "", "[" * 100_000])
def test_a_damaged_design_is_listed_and_opening_it_says_what_is_wrong(me, text):
    good, bad = save(me, "Good"), save(me, "Bad")
    put(me, bad, "Bad")
    token = client.post(f"/api/systems/saved/{bad}/share", headers=me).json()["token"]
    damage(bad, "spec_json", text)
    rows = {s["id"]: s for s in client.get("/api/systems/saved", headers=me).json()["systems"]}
    assert rows[good]["readable"] is True and rows[bad]["readable"] is False
    for url in (f"/api/systems/saved/{bad}", f"/api/systems/share/{token}", f"/api/systems/share/{token}/package.zip"):
        r = client.get(url, headers=me)
        assert r.status_code == 500 and "“Bad” cannot be opened: its saved data is damaged" in r.json()["detail"]
    # an earlier version that is whole still opens; a damaged one says so
    assert client.get(f"/api/systems/saved/{bad}?version=1", headers=me).status_code == 200
    damage(bad, "spec_json", text, "system_versions", "system_id")
    assert "damaged" in client.get(f"/api/systems/saved/{bad}?version=1", headers=me).json()["detail"]
    assert client.get(f"/api/systems/saved/{bad}?version=7", headers=me).status_code == 404
    # a page that still holds the design can save it again, which repairs it
    assert put(me, bad, "Bad", base_version=2).json()["system"]["version"] == 3
    assert client.get(f"/api/systems/saved/{bad}", headers=me).status_code == 200
    for sid in (good, bad):
        assert client.delete(f"/api/systems/saved/{sid}", headers=me).status_code == 200
