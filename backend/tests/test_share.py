"""Read-only share links: only the owner can make one, the link shows exactly one version, and
nothing else of the workspace is reachable through it."""
import pytest
from fastapi.testclient import TestClient

from forge.api import app

ALICE = {"X-Forge-Client": "alice-0123456789abcdef"}
BOB = {"X-Forge-Client": "bob-0123456789abcdef00"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def make(c, headers=ALICE, template="standoff"):
    r = c.post("/api/projects", json={"template": template}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["project"]


def test_share_view_and_revoke(client):
    p = make(client)
    r = client.post(f"/api/projects/{p['id']}/share", headers=ALICE)
    assert r.status_code == 200, r.text
    link = r.json()
    assert link["version"] == 1 and len(link["token"]) >= 20
    # anyone can read it, with no workspace id at all
    s = client.get(f"/api/share/{link['token']}")
    assert s.status_code == 200
    body = s.json()
    assert body["name"] == p["name"] and body["version"] == 1 and body["spec"]["template"] == "standoff"
    assert set(body) == {"name", "version", "spec", "shared_at"}      # no ids, no owner, no chat, not what the owner typed
    assert client.post("/api/build", json={"spec": body["spec"]}).status_code == 200
    # sharing the same version again gives the same link
    assert client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()["token"] == link["token"]
    assert [x["token"] for x in client.get(f"/api/projects/{p['id']}/share", headers=ALICE).json()["shares"]] == [link["token"]]
    # revoke: the link stops working
    assert client.delete(f"/api/projects/{p['id']}/share", headers=ALICE).json() == {"revoked": 1}
    gone = client.get(f"/api/share/{link['token']}")
    assert gone.status_code == 404 and "not shared any more" in gone.text


def test_a_link_shows_the_version_it_was_made_for(client):
    p = make(client)
    first = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    spec = client.get(f"/api/share/{first['token']}").json()["spec"]
    edited = {**spec, "params": {**spec["params"], "length": 25.0}}
    r = client.post(f"/api/projects/{p['id']}/versions", json={"spec": edited, "message": "longer"}, headers=ALICE)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/share/{first['token']}").json()["spec"]["params"]["length"] == spec["params"]["length"]
    second = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    assert second["token"] != first["token"] and second["version"] == 2
    assert client.get(f"/api/share/{second['token']}").json()["spec"]["params"]["length"] == 25.0
    assert client.delete(f"/api/projects/{p['id']}/share", headers=ALICE).json() == {"revoked": 2}


def test_only_the_owner_can_share_or_revoke(client):
    p = make(client)
    assert client.post(f"/api/projects/{p['id']}/share", headers=BOB).status_code == 404
    assert client.get(f"/api/projects/{p['id']}/share", headers=BOB).status_code == 404
    link = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    assert client.delete(f"/api/projects/{p['id']}/share", headers=BOB).status_code == 404
    assert client.get(f"/api/share/{link['token']}").status_code == 200           # still shared
    # the link gives no way into the workspace: Bob still can't open the project
    assert client.get(f"/api/projects/{p['id']}", headers=BOB).status_code == 404
    assert all(x["id"] != p["id"] for x in client.get("/api/projects", headers=BOB).json())


def test_bad_tokens_and_deleted_projects(client):
    for token in ("nope", "a" * 22, "../../etc/passwd", "x" * 200):
        assert client.get(f"/api/share/{token}").status_code == 404
    p = make(client)
    link = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    assert client.delete(f"/api/projects/{p['id']}", headers=ALICE).status_code == 200
    assert client.get(f"/api/share/{link['token']}").status_code == 404           # the share goes with the project
    empty = client.post("/api/projects", json={}, headers=ALICE).json()["project"]
    r = client.post(f"/api/projects/{empty['id']}/share", headers=ALICE)
    assert r.status_code == 400 and "nothing to share" in r.text
