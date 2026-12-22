"""The box that asks for a machine also takes one part in plain words (routes/everyday.py, offer): it is offered when FORGE's own
rules make it from those words as they are, and never for a machine."""
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.routes.everyday import offer


@pytest.mark.parametrize("text, label", [
    ("a phone stand", "Phone stand"), ("a coffee mug", "Mug"), ("make me a chess king 60 mm tall", "Chess king"), ("a hook for my coat", "Wall hook"),
    ("a gear with 20 teeth", "Spur / Helical Gear"), ("an electronics box 100 x 60 x 40", "Electronics Enclosure"), ("a hinge", "Butt Hinge"),
    ("a plate 100 x 60 mm with four holes", "Mounting Plate")])
def test_one_part_is_offered(text, label):
    assert offer(text) == {"label": label}


@pytest.mark.parametrize("text", [
    "a phone stand with a motor that turns it", "a tower of three plates", "two wheels on an axle", "a 5:1 gearbox", "a shelf with three levels, 60 mm apart",
    "a base plate 120 x 80 mm, 6 mm thick, on four legs", "a block with a cover", "a robot car with four wheels", "a drone", "a laptop stand", "hello",
    "A two-wheel robot base with 80 mm wheels that carries 1.5 kg up a 5° ramp.", "A two-finger gripper with 90 mm fingers that holds an object of 120 g."])
def test_a_machine_is_left_to_the_model(text):
    assert offer(text) is None


def test_the_route():
    c = TestClient(app)
    assert c.post("/api/everyday/offer", json={"text": "a phone stand"}).json() == {"part": {"label": "Phone stand"}}
    assert c.post("/api/everyday/offer", json={"text": "  "}).json() == {"part": None}
    assert c.post("/api/everyday/offer", json={"text": "x" * 601}).status_code == 422


def test_a_line_of_numbers_is_no_part_and_is_not_read_at_length(monkeypatch):
    """600 characters of fractions took the size reader a second of the API's one process (2026-12-20)."""
    from forge import sizes
    monkeypatch.setattr(sizes, "scan", lambda *a, **k: pytest.fail("read at length"))
    for bit in ("½", "1/2 ", "7 ", "3 mm, "):
        assert offer(("plate: plate petg " + bit * 600)[:600]) is None
