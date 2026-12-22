"""The start page's list of everyday objects: complete, and every button builds what it says."""
import pytest
from fastapi.testclient import TestClient

from forge import everyday
from forge.ai import RuleInterpreter
from forge.api import app
from forge.spec import default_spec


def test_the_list_names_every_object_once():
    d = TestClient(app).get("/api/everyday").json()
    ids = [t["id"] for g in d["groups"] for t in g["items"]]
    assert sorted(ids) == sorted(everyday.RECIPES) and d["count"] == len(ids)


@pytest.mark.parametrize("rid", list(everyday.RECIPES))
def test_each_request_builds_its_object(rid):
    r = everyday.RECIPES[rid]
    assert RuleInterpreter().interpret(r.example, None, []).spec["name"] == r.name
    kind, _, rest = r.example.partition(" ")
    assert kind in ("a", "an")
    new = RuleInterpreter().interpret("a new " + rest, default_spec("wheel"), [])   # what the button sends with a part open
    assert new.action.action == "create" and new.spec["name"] == r.name, new.action.explanation
