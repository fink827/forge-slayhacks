"""The link preview of a shared machine (forge/systems/share_card.py, forge/routes/systems_card.py)."""
import io
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from forge.api import _bucket, app
from forge.routes import systems_card
from forge.systems import share_card

client = TestClient(app)
A = {"X-Forge-Client": "share-card-test-workspace-a"}
ROOT = Path(__file__).resolve().parents[2]


def _facts(**more):
    return {"name": "Two-wheel robot base", "request": None, "parts": 25, "size_mm": [170.0, 160.0, 90.0],
            "checks": {"pass": 8, "warn": 1, "fail": 0, "unknown": 0}, "warnings": ["Torque through the flats"], "failing": []} | more


def test_what_does_not_pass_is_counted_and_named():
    assert share_card.verdict(_facts()) == ("8 of 9 checks pass", "1 warns: torque through the flats")
    assert share_card.verdict(_facts(checks={"pass": 9, "warn": 0, "fail": 0, "unknown": 0})) == ("All 9 checks pass", "")
    head, rest = share_card.verdict(_facts(checks={"pass": 6, "warn": 2, "fail": 1, "unknown": 1}, failing=["Fit"], warnings=[]))
    assert head == "6 of 10 checks pass"
    assert rest == "1 fails: fit · 2 warn · 1 without a result"      # counted even when the titles are not known


def test_any_name_and_sentence_fit_the_picture():
    facts = _facts(name="Robot \U0001F916 " + "w" * 200, request="make it " * 90)
    assert share_card.card(None, facts, share_card.SHARED_BY).size == (1200, 630)
    assert share_card.clean("A \U0001F916 base\x00\n of  170 × 90 mm") == "A base of 170 × 90 mm"
    f = share_card.font(30)
    lines = share_card.wrap("word " * 200, f, 300, 3)
    assert len(lines) == 3 and lines[-1].endswith("…") and all(f.getlength(x) <= 300 for x in lines)


def test_the_figures_are_read_without_a_rate_limit_and_the_picture_counts_as_a_build():
    assert _bucket("GET", "/api/systems/share/abc/about") is None
    assert _bucket("GET", "/api/systems/share/abc/preview") == "cad"


def test_every_ready_made_picture_is_there_at_the_right_size():
    made = json.loads((ROOT / "frontend/src/data/made-machines.json").read_text())["machines"]
    names = [f"made-{m['id']}" for m in made] + ["robot_chassis", "gear_reduction", "gripper", "made", "how-it-learned", "machine"]
    for name in names:
        with Image.open(ROOT / "frontend/public/og" / f"{name}.jpg") as im:
            assert im.size == (1200, 630), name
    with Image.open(ROOT / "frontend/src/app/opengraph-image.png") as im:
        assert im.size == (1200, 630)


@pytest.fixture(scope="module")
def shared():
    spec = client.get("/api/systems/examples").json()["examples"][0]["spec"]
    r = client.post("/api/systems/saved", json={"spec": spec}, headers=A).json()
    sid = r["system"]["id"]
    token = client.post(f"/api/systems/saved/{sid}/share", headers=A).json()["token"]
    systems_card._making.clear()      # each request of this client has an event loop of its own: one begun by the share is gone
    yield sid, token, r["build"]
    client.delete(f"/api/systems/saved/{sid}", headers=A)


def test_a_shared_machine_has_a_picture_of_its_own_solids(shared, monkeypatch):
    sid, token, build = shared
    systems_card._cards.clear()
    before = client.get(f"/api/systems/share/{token}/about").json()
    assert before["name"] == build["spec"]["name"] and before["parts"] == len(build["parts"])
    assert sum(before["checks"].values()) == len(build["checks"]) and before["checks"]["warn"] == 1 and before["v"] > 0
    assert set(before) == {"name", "parts", "size_mm", "checks", "warnings", "failing", "v"}     # nothing about who saved it

    monkeypatch.setattr(systems_card, "WAIT_S", 300)
    r = client.get(f"/api/systems/share/{token}/preview", follow_redirects=False)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.size == (1200, 630)
        # the made parts that move are drawn in the page's orange, on the right of the picture
        right = im.convert("RGB").crop((600, 0, 1200, 630))
        orange = sum(n for n, (cr, cg, cb) in right.getcolors(600 * 630) if cr > 150 and 40 < cg < 150 and cb < 80)
        assert orange > 3000
    assert client.head(f"/api/systems/share/{token}/preview").status_code == 200
    after = client.get(f"/api/systems/share/{token}/about").json()
    assert after["warnings"] == [c["title"] for c in build["checks"] if c["status"] == "warn"]


def test_the_machines_own_figures_stand_in_when_the_server_is_busy(shared, monkeypatch):
    _, token, _ = shared
    systems_card._cards.clear()
    monkeypatch.setattr(systems_card, "start", lambda spec: None)
    r = client.get(f"/api/systems/share/{token}/preview", follow_redirects=False)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["cache-control"] == "no-store"
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.size == (1200, 630)
    assert not systems_card._cards      # nothing kept: the next one who asks gets the drawing
    # with no figures kept there is nothing true to write, and the site's own picture is sent instead
    monkeypatch.setattr(systems_card, "_stored", lambda s: {"checks": None})
    r = client.get(f"/api/systems/share/{token}/preview", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/og/machine.jpg" and r.headers["cache-control"] == "no-store"
    assert (ROOT / "frontend/public/og/machine.jpg").is_file()


def test_a_link_that_never_was_or_was_withdrawn_shows_nothing(shared):
    sid, token, _ = shared
    for what in ("about", "preview"):
        assert client.get(f"/api/systems/share/nothing-of-this-name/{what}").status_code == 404
    assert client.delete(f"/api/systems/saved/{sid}/share", headers=A).status_code == 200
    for what in ("about", "preview"):
        assert client.get(f"/api/systems/share/{token}/{what}").status_code == 404


def test_one_command_rebuilds_the_wall_in_order():
    sys.path.insert(0, str(ROOT / "backend/scripts"))
    import wall

    names = lambda options: [Path(command[1]).name for command, _ in wall.steps(options)]
    assert names([]) == ["share_cards.py", "wall-loop.mjs"]
    given = ["--model", "a model", "--date", "2026-12-23"]
    assert names(given) == ["made_machines.py", "share_cards.py", "wall-loop.mjs"]
    assert wall.steps(given)[0][0][2:] == given
    assert names([*given, "--sheet"]) == ["made_machines.py"]      # only choosing: nothing of the site changes
    assert all((folder / command[1]).is_file() for command, folder in wall.steps(given))
