"""Questions about the current design are answered from its measurements (judge-pass log #22:
"what is the mass?" got "I couldn't identify a supported change"). The chat route answers them
from the design's own build; nothing is changed and no version is added."""
import pytest
from fastapi.testclient import TestClient

from forge.ai import measurement_question
from forge.api import app


@pytest.mark.parametrize("msg,asked", [
    ("what is the mass?", ["mass"]), ("How heavy is it?", ["mass"]), ("how much does it weigh", ["mass"]),
    ("what's the volume?", ["volume"]), ("how big is it?", ["size"]), ("What are the dimensions?", ["size"]),
    ("how tall is it?", ["size"]), ("what is the width?", ["size"]), ("what is the surface area?", ["area"]),
    ("what material is it?", ["material"]), ("how much filament will it use?", ["filament"]),
    ("what is the mass and size?", ["mass", "size"]),
])
def test_questions_about_the_design_are_recognised(msg, asked):
    assert measurement_question(msg) == asked


@pytest.mark.parametrize("msg", [
    "make it heavier", "reduce the weight", "Will it hold 5 kg on the shelf?", "make it as light as possible for 5 kg",
    "what is the safety factor?", "how long is the shaft?", "what is the hub length?", "make the hub longer",
    "what size bolt do I need?", "use PETG", "add traction grooves", "a box for an Arduino Uno",
])
def test_edits_and_other_questions_are_not(msg):
    assert measurement_question(msg) == []


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_chat_answers_from_the_design_s_own_measurements(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    b = client.post(f"/api/projects/{pid}/chat", json={
        "message": "Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaped shaft hole"}).json()["build"]
    tot, mat = b["analysis"]["totals"], b["analysis"]["material"]
    assert abs(tot["mass_g"] - tot["volume_mm3"] * mat["density"] / 1000) < 1e-9  # mass = V · ρ

    r = client.post(f"/api/projects/{pid}/chat", json={"message": "What is the mass?"}).json()
    text = r["reply"]["content"]
    assert r["build"] is None and r["version"] is None and r["reply"]["meta"]["action"] == "answer"
    assert r["reply"]["meta"]["engine"] == "measure"  # shown as "Measured · OpenCascade B-rep", not as the parser or AI
    assert text.startswith("Measured on the current design (v1): ")
    assert f"mass {tot['mass_g']:.2f} g in {mat['name']}" in text and f"{tot['volume_mm3'] / 1000:.2f} cm³" in text
    assert len(r["project"]["versions"]) == 1                                         # nothing changed

    x, y, z = tot["bbox_size"]
    text = client.post(f"/api/projects/{pid}/chat", json={"message": "how big is it?"}).json()["reply"]["content"]
    assert f"overall size {x:.2f} × {y:.2f} × {z:.2f} mm" in text
    assert abs(x - 65) < 0.05 and abs(z - 15) < 0.05                                  # the size asked for

    fdm = b["analysis"]["fdm"]
    text = client.post(f"/api/projects/{pid}/chat", json={"message": "How much filament will it use?"}).json()["reply"]["content"]
    assert f"{fdm['filament_length_m']:.2f} m" in text and "an estimate" in text and "not a slicer result" in text

    # an edit still edits
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "make it 20% wider"}).json()
    assert r["version"] is not None and r["build"]["spec"]["params"]["width"] == pytest.approx(18)


def test_a_question_before_any_design_goes_to_the_interpreter(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": "what is the mass?"}).json()
    assert r["reply"]["meta"]["action"] != "answer" and r["version"] is None


@pytest.mark.parametrize("msg,asked", [
    ("how long will it take to print", "time"), ("How long does it take to print this?", "time"), ("what is the print time?", "time"), ("how long will it take?", "time"),
    ("can you print this?", "how"), ("can I 3d print it", "how"), ("is it printable?", "how"), ("how do I print it?", "how"), ("print it", "how"), ("which way up should I print it?", "how"),
    ("make it printable", None), ("how long is the shaft?", None), ("how long will it hold 5 kg?", None), ("print it 20 mm wide", None), ("how long will it take to print and will it support 10 lb?", None), ("how many teeth does it have", None), ("a box to hold prints", None)])
def test_questions_about_printing(msg, asked):
    from forge.chat_gate import print_question

    assert print_question(msg) == asked


def test_printing_is_answered_and_starts_no_strength_check(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    client.post(f"/api/projects/{pid}/chat", json={"message": "a phone stand"})
    for msg, words in (("how long will it take to print", "doesn't estimate the printing time"), ("can you print this?", "Download the STL")):
        r = client.post(f"/api/projects/{pid}/chat", json={"message": msg}).json()
        text = r["reply"]["content"]
        assert r["reply"]["meta"]["action"] == "answer" and r["version"] is None
        assert words in text and "est way up to print" in text and " m of filament" in text, text
