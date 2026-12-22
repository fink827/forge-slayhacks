"""Chat words that aren't design requests (judge-pass log #22: "undo that" and "thanks!" got "I
couldn't identify a supported change"). Undo and redo move the current version like the toolbar's
buttons; thanks and hello get a short reply. Requests that only start like one still edit."""
import pytest
from fastapi.testclient import TestClient

from forge.ai import chat_command
from forge.api import app


@pytest.mark.parametrize("msg,cmd", [
    ("undo", "undo"), ("Undo that", "undo"), ("undo it please", "undo"), ("please undo the last change", "undo"),
    ("go back", "undo"), ("revert that.", "undo"), ("take that back!", "undo"),
    ("redo", "redo"), ("Redo that", "redo"),
    ("thanks!", "thanks"), ("Thank you so much", "thanks"), ("thx", "thanks"), ("cheers", "thanks"),
    ("hi", "hello"), ("Hello there!", "hello"), ("good morning", "hello"),
])
def test_whole_message_commands_are_recognised(msg, cmd):
    assert chat_command(msg) == cmd


@pytest.mark.parametrize("msg", [
    "undo the fillet", "go back to 65 mm", "thanks, now make it wider", "hi, make a 30 tooth gear",
    "make it 20% wider", "what is the mass?", "revert the material to PLA",
])
def test_requests_that_only_start_like_one_are_not(msg):
    assert chat_command(msg) is None


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def say(client, pid, msg):
    return client.post(f"/api/projects/{pid}/chat", json={"message": msg}).json()


def test_undo_and_redo_move_the_current_version_like_the_toolbar(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    assert say(client, pid, "undo")["reply"]["content"] == "There's nothing to undo: no design yet."
    v1 = say(client, pid, "Design a 65 mm wheel, 15 mm wide, with a 4 mm D-shaped shaft hole")["version"]
    v2 = say(client, pid, "make it 20% wider")["version"]
    assert v2["number"] == 2

    r = say(client, pid, "undo that")
    assert r["reply"]["content"].startswith("Undone: back to v1 (“Design a 65 mm wheel")
    assert r["reply"]["meta"]["action"] == "undo" and r["reply"]["meta"]["engine"] == "rules"
    assert r["version"] is None and r["project"]["head_version_id"] == v1["id"]
    assert len(r["project"]["versions"]) == 2                                  # nothing deleted
    assert r["build"]["spec"]["params"]["width"] == pytest.approx(15)         # the build shown is v1's
    assert say(client, pid, "undo")["reply"]["content"] == "There's nothing to undo: v1 is the first version."

    r = say(client, pid, "redo")
    assert r["reply"]["content"].startswith("Redone: back to v2 (“make it 20% wider”)")
    assert r["project"]["head_version_id"] == v2["id"] and r["build"]["spec"]["params"]["width"] == pytest.approx(18)
    assert say(client, pid, "redo")["reply"]["content"] == "There's nothing to redo: this is the latest version."

    r = say(client, pid, "thanks!")
    assert r["reply"]["content"] == "You're welcome." and r["build"] is None
    assert r["project"]["head_version_id"] == v2["id"]

    # after an undo, the next edit starts from the version shown, as after the toolbar's undo
    say(client, pid, "undo")
    r = say(client, pid, "make it 10 mm wide")
    assert r["version"]["number"] == 3 and r["version"]["parent_id"] == v1["id"]
    assert r["build"]["spec"]["params"]["width"] == pytest.approx(10)


def test_hello_before_any_design_says_how_to_start(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    r = say(client, pid, "hi")
    assert r["reply"]["content"].startswith("Hello. Describe a part with its sizes") and r["version"] is None


def test_no_app_prompt_is_taken_for_a_command_nor_a_command_for_a_fix_request():
    """Every prompt the app suggests and every request in the parser's eval sets still goes to the
    interpreter; and the design review's fix phrases and these commands never overlap."""
    import json
    import os

    from chips import chips as ui_chips

    from forge import review
    from forge.templates import TEMPLATES
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    prompts = [c for said in ui_chips().values() for c in said]
    sets = os.path.join(root, "backend", "scripts", "eval_sets")
    for name in sorted(os.listdir(sets)):
        if name.endswith(".json"):
            with open(os.path.join(sets, name)) as f:
                data = json.load(f)
            for row in (data if isinstance(data, list) else data.get("cases", [])):
                for key in ("prompt", "message", "text", "request", "edit"):
                    if isinstance(row, dict) and isinstance(row.get(key), str):
                        prompts.append(row[key])
    prompts += [t.example_prompt for t in TEMPLATES.values() if t.example_prompt]
    assert len(prompts) > 300, len(prompts)
    assert [p for p in prompts if chat_command(p)] == []
    commands = ["undo", "undo that", "please undo the last change", "go back", "redo", "thanks!", "thank you", "hi"]
    assert [c for c in commands if review.is_fix_request(c)] == []
    for fix in ("fix the warnings", "make it printable", "fix it"):
        assert review.is_fix_request(fix) and chat_command(fix) is None


def test_a_new_part_in_a_project_renames_it_unless_the_user_named_it(client):
    """Judge pass 2026-12-06: a block made in a bracket's project was still titled "L-Bracket"."""
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    assert say(client, pid, "L bracket 60x40")["project"]["name"] == "L-Bracket"
    assert say(client, pid, "make it 5 mm thick")["project"]["name"] == "L-Bracket"
    assert say(client, pid, "create a new block 60x40x15")["project"]["name"].startswith("Custom Part")
    client.patch(f"/api/projects/{pid}", json={"name": "My fixture"})
    assert say(client, pid, "create a new wheel 80mm")["project"]["name"] == "My fixture"
