"""Project thumbnails: kernel HLR isometric SVG, cached by spec hash, private per workspace."""
import re

import pytest
from fastapi.testclient import TestClient

from forge import api, db
from forge.engine import thumbnail_svg
from forge.spec import default_spec, resolve, spec_hash

A = {"X-Forge-Client": "aaaaaaaa-9999-2222-3333-444444444444"}
B = {"X-Forge-Client": "bbbbbbbb-9999-2222-3333-444444444444"}


@pytest.fixture(scope="module")
def client():
    with TestClient(api.app) as c:
        yield c


def test_thumbnail_is_compact_fitted_svg():
    svg = thumbnail_svg(default_spec("wheel"))
    assert svg.startswith("<svg") and 'viewBox="0 0 96 96"' in svg
    nums = [float(x) for x in re.findall(r"-?\d+\.\d", svg.split(' d="')[1])]
    assert nums and min(nums) >= 0 and max(nums) <= 96
    assert len(svg) < 60_000


def test_project_thumbnail_endpoint_caches_and_isolates(client):
    p = client.post("/api/projects", json={"template": "timing_pulley"}, headers=A).json()["project"]
    r = client.get(f"/api/projects/{p['id']}/thumbnail", headers=A)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    head = next(v for v in p["versions"] if v["id"] == p["head_version_id"])
    key = spec_hash(resolve(head["spec"]).canonical())
    assert db.get_thumbnail(key) == r.text
    assert r.headers["etag"] == f'"{key}"'
    assert client.get(f"/api/projects/{p['id']}/thumbnail", headers=B).status_code == 404
    r2 = client.get(f"/api/projects/{p['id']}/thumbnail?version_id={p['head_version_id']}", headers=A)
    assert r2.text == r.text
    assert client.get(f"/api/projects/{p['id']}/thumbnail?version_id=nope", headers=A).status_code == 404
    empty = client.post("/api/projects", json={}, headers=A).json()["project"]
    assert client.get(f"/api/projects/{empty['id']}/thumbnail", headers=A).status_code == 404


def test_spec_thumbnail_validates(client):
    assert client.post("/api/thumbnail", json={"spec": default_spec("bearing_housing")}).status_code == 200
    bad = default_spec("spur_gear")
    bad["params"]["teeth"] = 5
    assert client.post("/api/thumbnail", json={"spec": bad}).status_code == 422
