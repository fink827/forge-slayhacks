"""What a visitor without a key gets when FORGE makes no such part (judged on the live site, 2026-12-14:
"a model zeppelin", "a phone stand", "a watering can" got a list of 17 part names, and "a gear with 30 teeth" was
read as a change to the open Arduino box): one sentence, one question and parts that build; and a
request that is another part starts that part, while a change stays a change."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from forge import ai, refusals
from forge.ai import RuleInterpreter
from forge.api import app
from forge.engine import build_design
from forge.spec import default_spec
from forge.templates import TEMPLATES

R = RuleInterpreter()
PARTS = [(job, label, prompt) for job, _, parts in refusals.JOBS for label, prompt in parts]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


# ----------------------------------------------------------------------------- the refusal
# Until 2026-12-16 this list had "a phone stand", "make me a phone stand" and "a hook to hang my backpack on a desk": those are
# built now (forge/everyday.py, tests/test_everyday.py), so three other things FORGE has no part for stand in their place.
# The same on 2026-12-17 for "a model zeppelin" and "make me a teapot", built by everyday_models4.py and everyday_toys3.py.
# And for "a watering can", built by everyday_models5.py: "a toothbrush" stands in its place here and below.
@pytest.mark.parametrize("msg", ["a model zeppelin", "a treehouse", "a lamp shade to hang over my desk", "a toothbrush",
                                 "make me a chandelier", "alligator statue with segmented plates"])
def test_a_refusal_asks_what_the_part_has_to_do(msg):
    r = R.interpret(msg, None)
    assert r.action.action in ("unsupported", "clarify") and r.spec is None and r.engine == "rules"
    h, said = r.help, r.action.explanation
    assert h["makes"] in said and h["question"] in said and "Offline rule-based parser" in said
    assert [j["label"] for j in h["jobs"]] == ["Make something for the home or desk", "Just for fun", "Hold something up",
                                              "Hold electronics", "Connect to a motor", "Fasten things together", "Join two parts that move"]
    assert all(2 <= len(j["parts"]) <= (6 if j["id"] == "home" else 3) for j in h["jobs"])
    assert h["reason"]   # says something about what was asked for, not only what FORGE makes
    assert h["part_types"] == [t.name for t in TEMPLATES.values()]  # the full list is kept, as data …
    assert not any(t.name in said for t in TEMPLATES.values() if t.id != "mounting_plate")  # … not in the sentence


def test_the_key_hint_names_no_provider():
    for r in (R.interpret("a toothbrush", None), R.interpret("make it red", default_spec("wheel")),
              R.interpret("make a phone stand with a plate", None)):
        assert refusals.KEY_HINT in r.action.explanation
        assert not re.search(r"anthropic|claude", json.dumps([r.action.explanation, r.help]), re.I)


def test_the_words_of_the_refusal_are_not_words_the_parser_knows():
    assert {"toys", "art"} <= set(ai.unknown_words("toys and art"))


@pytest.mark.parametrize("job,label,prompt", PARTS, ids=[label for _, label, _ in PARTS])
def test_every_suggested_part_builds_and_passes_its_checks(job, label, prompt):
    r = R.interpret(prompt, None)
    assert r.action.action == "create" and r.spec and not r.errors, r.action.explanation
    assert not any(a.startswith("Not u") for a in r.action.assumptions), r.action.assumptions  # nothing ignored
    checks = build_design(r.spec)["analysis"]["checks"]
    assert checks and [c for c in checks if c["status"] in ("warn", "fail", "unknown")] == []


@pytest.mark.parametrize("tid,prompt", refusals.catalogue(), ids=list(TEMPLATES))
def test_every_part_in_the_whole_list_opens_without_a_failed_check(tid, prompt):
    """Codex's review of rc24 (2026-12-15, H2): the list opened the part types' defaults, and the timing pulley and the
    belt drive fail their own checks at those. Here nothing fails; the belt drive's flanges keep one printing warning."""
    r = R.interpret(prompt, None)
    assert (r.action.action, r.action.template) == ("create", tid) and r.spec and not r.errors, r.action.explanation
    assert not any(a.startswith("Not u") for a in r.action.assumptions), r.action.assumptions
    checks = build_design(r.spec)["analysis"]["checks"]
    assert tid == "custom" or checks
    assert {c["id"] for c in checks if c["status"] in ("warn", "fail", "unknown")} == ({"orientation"} if tid == "belt_drive" else set())
    assert all(c["status"] != "fail" for c in checks)


def test_the_whole_list_names_every_part_and_starts_a_new_one_over_the_same_type():
    for cur in (None, default_spec("wheel")):
        assert [(c["id"], c["label"]) for c in refusals.help_for(cur)["catalogue"]] == [(t.id, t.name) for t in TEMPLATES.values()]
    for tid, prompt in refusals.catalogue():
        new = next(c["prompt"] for c in refusals.help_for(default_spec(tid))["catalogue"] if c["id"] == tid)
        r = R.interpret(new, default_spec(tid))
        assert r.action.action == "create" and r.spec["params"] == R.interpret(prompt, None).spec["params"], (new, r.action.explanation)


def test_with_a_part_open_a_suggestion_starts_a_new_part_even_of_the_same_type():
    for _, _, prompt in PARTS:
        fresh = R.interpret(prompt, None)
        cur = default_spec(fresh.action.template)
        new = next(p["prompt"] for j in refusals.help_for(cur)["jobs"] for p in j["parts"]
                   if p["prompt"].split()[3:] == prompt.split()[2:])
        r = R.interpret(new, cur)
        assert r.action.action == "create" and r.spec["params"] == fresh.spec["params"], (new, r.action.explanation)


def test_the_chat_reply_carries_the_question_and_an_ai_reply_does_not(client, monkeypatch):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    d = client.post(f"/api/projects/{pid}/chat", json={"message": "a model zeppelin"}).json()
    assert d["build"] is None and d["reply"]["meta"]["help"]["question"] == refusals.QUESTION
    assert client.get(f"/api/projects/{pid}").json()["messages"][-1]["meta"]["help"]["jobs"]  # after a reload
    assert client.post("/api/interpret", json={"message": "a toothbrush"}).json()["help"]["jobs"]
    # a model answers in its own words
    own = ai.Interpretation(ai.DesignAction(action="clarify", explanation="Which size of cup?"), None, engine="llm", model="stub")
    monkeypatch.setattr(ai, "interpret", lambda *a, **k: own)
    d = client.post(f"/api/projects/{pid}/chat", json={"message": "a toothbrush"}).json()
    assert d["reply"]["content"] == "Which size of cup?" and "help" not in d["reply"]["meta"]


# ----------------------------------------------------------------------------- another part, or a change
@pytest.mark.parametrize("open_part,msg,tid", [
    ("enclosure", "a gear with 30 teeth", "spur_gear"), ("enclosure", "30 tooth gear", "spur_gear"),
    ("enclosure", "ok, now a gear with 30 teeth", "spur_gear"), ("enclosure", "what about a hinge", "hinge"),
    ("enclosure", "an M8 nut", "threaded_fastener"), ("enclosure", "M8 nut", "threaded_fastener"),
    ("wheel", "an M8 bolt 30 mm long", "threaded_fastener"), ("wheel", "a box for an Arduino Uno", "enclosure"),
    ("bracket", "a plate 100 x 60 mm", "mounting_plate"), ("enclosure", "a housing for a 608 bearing", "bearing_housing"),
    ("enclosure", "two gears with a 3:1 ratio", "gear_pair"),
    ("gear_pair", "a gear with 30 teeth", "spur_gear"), ("wheel", "a 20 mm cube with a 5 mm hole", "custom"),
])
def test_a_request_that_is_another_part_starts_it(open_part, msg, tid):
    r = R.interpret(msg, default_spec(open_part))
    assert (r.action.action, r.action.template) == ("create", tid), r.action.explanation
    assert r.spec["params"] == R.interpret(msg, None).spec["params"]  # the same part as from the start screen
    assert refusals.started_another(TEMPLATES[open_part].name) in r.action.assumptions


@pytest.mark.parametrize("open_part,msg,changed", [
    ("enclosure", "make it 20% wider", {"width"}), ("wheel", "add six mounting holes", {"mounting_holes"}),
    ("bracket", "add a 1 mm chamfer", {"edge_chamfer"}), 
    ("gear_pair", "add a base plate", {"base_plate"}), ("gear_pair", "a base plate", {"base_plate"}),
    ("spur_gear", "a gear with 30 teeth", {"teeth"}), ("bracket", "a gusset", {"gusset"}),
    ("enclosure", "a thicker plate", {"wall"}), ("motor_mount", "a 6 mm plate", {"plate_thickness"}),
])
def test_a_change_stays_a_change(open_part, msg, changed):
    cur = default_spec(open_part)
    for flag in ("base_plate", "gusset"):
        if flag in cur["params"]:
            cur["params"][flag] = False
    r = R.interpret(msg, cur)
    assert r.action.action == "modify" and r.action.template == open_part, r.action.explanation
    assert changed <= {c["param"] for c in r.changes}, r.changes


@pytest.mark.parametrize("msg", ["add a gear", "with a hinge", "a plate on the bottom", "the bracket", "four standoffs",
                                 "a NEMA 17 pattern", "make it red", "add a standoff"])
def test_a_request_about_the_open_part_never_starts_another(msg):
    r = R.interpret(msg, default_spec("enclosure"))
    assert r.spec is None and r.help is None and r.action.explanation.startswith("I couldn't identify a supported change")


def test_an_unknown_thing_asks_the_question_with_a_part_open_too():
    r = R.interpret("a toothbrush", default_spec("enclosure"))
    assert r.spec is None and r.help["reason"] == "Nothing was changed on the open part."
    assert next(j for j in r.help["jobs"] if j["id"] == "hold")["parts"][0]["prompt"].startswith("Make a new L-bracket")


def test_the_box_stays_in_the_history_and_undo_brings_it_back(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]

    def say(m):
        return client.post(f"/api/projects/{pid}/chat", json={"message": m}).json()
    assert say("a box for an Arduino")["build"]["spec"]["template"] == "enclosure"
    d = say("a gear with 30 teeth")
    assert d["build"]["spec"]["template"] == "spur_gear" and d["build"]["spec"]["params"]["teeth"] == 30
    assert [v["number"] for v in sorted(d["project"]["versions"], key=lambda v: v["number"])] == [1, 2]
    assert say("undo")["build"]["spec"]["template"] == "enclosure"


REQUESTS = json.loads((Path(__file__).parent / "data" / "replace_or_ask.json").read_text())


def _open(part):
    """The design on screen: a part type's default, or "nut" / "bolt", the same part type with another kind."""
    if part in ("nut", "bolt"):
        spec = default_spec("threaded_fastener")
        spec["params"]["kind"] = f"hex_{part}"
        return spec
    return default_spec(part) if part else None


@pytest.mark.parametrize("part,msg,want", [pytest.param(*row, id=f"{row[0]}: {row[1]}") for k in ("report", "own", "unseen", "codex2", "own2")
                                           for row in REQUESTS[k]])
def test_the_open_part_is_replaced_only_by_a_clear_request_for_another(part, msg, want):
    """Codex's review of rc24 (2026-12-15, H1, H3, M2, M3). Losing the open part is the worst mistake, so a request that
    fits both readings asks and changes nothing. See the file for what each expectation means."""
    cur = _open(part)
    r = R.interpret(msg, cur)
    a, (what, *rest) = r.action, want.split(":")
    if msg == "an M3 screw for my 3D printer":  # the M3 bolt itself doesn't build at its default 30 mm of thread
        assert (a.action, a.template) == ("create", "threaded_fastener") and "thread is too long" in r.errors[0]
    elif what == "new":
        assert a.action == "create" and r.spec and not r.errors, a.explanation
        assert not rest or a.template == rest[0]
        assert len(rest) < 2 or r.spec["params"]["kind"] == rest[1]
    elif what == "edit":
        assert a.action == "modify" and r.changes, a.explanation
    elif what == "keep":
        assert a.action != "create" and (r.spec is None or r.spec["template"] == cur["template"]), a.explanation
    else:  # ask, refuse
        assert r.spec is None and not r.errors and a.action in ("clarify", "unsupported"), a.explanation
        assert what == "ask" or f"{rest[0]} screws" in a.explanation


def test_the_question_says_what_to_type_and_that_works():
    for part, msg, name in (("enclosure", "a hinge on my box", "hinge"), ("wheel", "a pulley on my wheel", "pulley"),
                            ("enclosure", "a screw for each corner", "screw"), ("motor_mount", "a plate with extra holes", "plate")):
        said = R.interpret(msg, default_spec(part)).action.explanation
        assert f"open {TEMPLATES[part].name}, and nothing was changed" in said and f"“make a new {name}”" in said
        r = R.interpret(f"make a new {name}", default_spec(part))
        assert r.action.action == "create" and r.spec, (name, r.action.explanation)


@pytest.mark.parametrize("part,msg", [
    ("enclosure", "a hinge for the lid"), ("wheel", "a gear with 30 teeth and make it 20% wider"),  # both may be about the open part
    ("sheet_metal_bracket", "a corner brace on each leg"), ("sheet_metal_bracket", "a corner brace on both legs"),
    ("sheet_metal_bracket", "a bracket per leg"), ("hinge", "a bracket on each leaf"),
])
def test_what_may_be_about_the_open_part_asks_and_returns_no_design(part, msg):
    r = R.interpret(msg, default_spec(part))
    assert (r.action.action, r.spec) == ("clarify", None), r.action.explanation


@pytest.mark.parametrize("msg,tid", [("an L-bracket with two M5 holes on each leg", "bracket"), ("a hinge with three holes in each leaf", "hinge"),
                                     ("please make a gear in polished steel", "spur_gear"), ("a bracket in brushed aluminum", "bracket")])
def test_a_feature_of_the_new_part_and_a_finish_still_start_it(msg, tid):
    r = R.interpret(msg, default_spec("enclosure"))
    assert (r.action.action, r.action.template) == ("create", tid), r.action.explanation


@pytest.mark.parametrize("part", [None, "wheel", "enclosure"])
@pytest.mark.parametrize("msg", ["a screw into wood with 0 nuts", "a screw into wood with the nut removed", "a screw into pine, nut lost",
                                 "a screw for plywood where the insert fell out", "a screw into oak, zero inserts", "a screw for wood that had a nut",
                                 "a screw into wood with a nut not installed", "a screw into wood, existing insert lost"])
def test_wood_needs_a_nut_that_is_there(part, msg):
    r = R.interpret(msg, default_spec(part) if part else None)
    assert (r.action.action, r.spec) == ("unsupported", None), r.action.explanation


@pytest.mark.parametrize("msg", ["a screw for a threaded insert in plywood", "a screw into wood with a nut", "an M5 screw for an M5 t-nut in oak",
                                 "a screw into wood with an existing threaded insert", "a screw into sheet metal with a nut installed"])
def test_wood_with_a_nut_or_insert_takes_the_bolt(msg):
    r = R.interpret(msg, None)
    assert (r.action.action, r.action.template) == ("create", "threaded_fastener") and r.spec, r.action.explanation


PLACED = ["with two holes near the rim", "for mine", "with a lip over the opening", "where the shaft comes out", "and fix it down", "as a lid",
          "replacing the front", "with holes as before", "sitting flush with the edge", "to go with it", "with holes, then attach",
          "at the far end", "using the same holes", "in the corner", "per side", "with a hub like that", "with a hole in one end",
          "in PLA on the back", "with M4 holes through the plate", "for the lid", "and make it 20% wider"]


@pytest.mark.parametrize("part", ["enclosure", "wheel", "bracket", "gear_pair"])
@pytest.mark.parametrize("noun", ["hinge", "bracket", "wheel", "pulley", "gear", "coupler", "clip", "box"])
def test_no_word_outside_the_new_part_gets_past(part, noun):
    """Whatever the wording, a word that does not describe the new part means a question or a change, never a new part."""
    for lead in ("a", "design a", "I need a new"):
        for how in PLACED:
            r = R.interpret(f"{lead} {noun} {how}", default_spec(part))
            assert r.action.action != "create" and (r.spec is None or r.spec["template"] == part), (lead, noun, how)


@pytest.mark.parametrize("msg", ["a screw into wood with no nut", "a screw for plywood without inserts", "a screw into oak with neither nuts nor inserts",
                                 "a nut-free screw for pine", "a screw for birch, nut missing", "a screw for a tapped hole in wood"])
def test_a_mate_that_is_said_to_be_missing_does_not_make_a_wood_screw_a_bolt(msg):
    for cur in (None, default_spec("wheel")):
        r = R.interpret(msg, cur)
        assert r.spec is None and "It doesn't make wood screws" in r.action.explanation, r.action.explanation
    assert R.interpret("a screw for a nut in a wooden shelf", None).spec["params"]["kind"] == "hex_bolt"


def test_a_screw_for_something_unclear_asks_what_it_goes_into():
    r = R.interpret("a screw to hang a picture", None)
    assert r.spec is None and r.action.explanation.startswith("Does the screw go into a nut or a threaded hole, or straight into the material?")


# ----------------------------------------------------------------------------- screws and other everyday names
HEX_HEAD = "FORGE makes hex-head bolts; a socket or pan head isn't available, so this has a hex head."


@pytest.mark.parametrize("msg,length", [("a screw", None), ("some screws", None), ("screws", None), ("I need some screws", None),
                                        ("a screw for my bracket", None), ("a 20 mm screw", 20), ("a screw 20 mm long", 20),
                                        ("an M4 screw 12 mm long", 12)])
def test_a_screw_is_the_hex_bolt_and_says_so(msg, length):
    r = R.interpret(msg, None)
    assert (r.action.action, r.action.template) == ("create", "threaded_fastener") and r.spec, r.action.explanation
    p = r.spec["params"]
    assert p["kind"] == "hex_bolt" and HEX_HEAD in r.action.assumptions
    assert length is None or p["length"] == length


@pytest.mark.parametrize("msg", ["a screw", "a screw 20 mm long", "an M4 screw 12 mm long"])
def test_a_screw_with_a_box_open_is_a_screw_not_a_size_of_the_box(msg):
    r = R.interpret(msg, default_spec("enclosure"))
    assert (r.action.action, r.action.template) == ("create", "threaded_fastener"), r.action.explanation


@pytest.mark.parametrize("open_part", [None, "enclosure"])
@pytest.mark.parametrize("msg,kind", [("a wood screw", "wood"), ("some wood screws", "wood"), ("an M4 wood screw", "wood"),
                                      ("a screw for wood", "wood"), ("a drywall screw", "drywall"), ("a lag bolt", "lag"),
                                      ("a sheet metal screw", "sheet metal"), ("a self-tapping screw", "self-tapping")])
def test_a_screw_with_its_own_thread_is_refused_with_the_reason(msg, kind, open_part):
    r = R.interpret(msg, default_spec(open_part) if open_part else None)
    assert r.action.action == "unsupported" and r.spec is None
    assert r.help["jobs"] and f"It doesn't make {kind} screws" in r.help["reason"]
    assert r.action.explanation.startswith("FORGE's bolts have machine threads, for a nut or a threaded hole.")


def test_screws_as_a_detail_are_read_as_before():
    r = R.interpret("a plate with screw holes", None)
    assert (r.action.action, r.action.template) == ("create", "mounting_plate")
    for msg in ("lid with screws", "a lid with screws"):
        assert R.interpret(msg, None).help and R.interpret(msg, default_spec("enclosure")).action.template == "enclosure"
    r = R.interpret("add screw holes", default_spec("wheel"))
    assert r.action.action == "modify" and r.action.template == "wheel" and {c["param"] for c in r.changes} >= {"mounting_holes"}
    for msg in ("add screw holes", "add screws", "M4 screws", "use M4 screws", "add wood screws"):
        r = R.interpret(msg, default_spec("enclosure"))
        assert r.spec is None and r.help is None and r.action.action == "clarify", msg
    for msg in ("a set screw", "a lead screw", "a thumb screw", "a screwdriver"):  # a hex bolt is none of these
        assert R.interpret(msg, None).spec is None, msg


@pytest.mark.parametrize("msg,tid", [
    ("a corner brace", "bracket"), ("a shelf support", "bracket"), ("a gear wheel", "spur_gear"), ("a cogwheel", "spur_gear"),
    ("a toothed wheel", "spur_gear"), ("a gear box", "gear_pair"), ("a motor holder", "motor_mount"),
    ("a bearing seat", "bearing_housing"), ("a bearing support", "bearing_housing"), ("a shaft connector", "shaft_coupler"),
    ("a threaded bar", "threaded_fastener"), ("a drive wheel", "wheel"), ("a box", "enclosure"),
])
def test_everyday_names_of_parts_forge_makes(msg, tid):
    r = R.interpret(msg, None)
    assert (r.action.action, r.action.template) == ("create", tid), r.action.explanation
    assert msg != "a threaded bar" or r.spec["params"]["kind"] == "threaded_rod"
    name = dict(refusals.EVERYDAY).get(msg.removeprefix("a "))
    assert r.action.assumptions[:1] == ([f"Read “{msg[2:]}” as “{name}”."] if name else [])  # said, not silent


def test_everyday_names_do_not_teach_the_parser_their_words():
    r = R.interpret("a bracket for my shelf with a connector", None)
    # what a bracket is for is understood; an everyday word it has no use for is still said
    assert "Not understood, so ignored: connector." in r.action.assumptions


def test_the_rate_limit_does_not_call_the_offline_parser_ai(client, monkeypatch):
    from forge import api

    monkeypatch.setitem(api._RATE, "ai", 1)
    say = [client.post("/api/interpret", json={"message": "a toothbrush"}) for _ in range(2)]
    assert [r.status_code for r in say] == [200, 429]
    assert say[1].json()["error"] == "Rate limit: max 1 requests per minute. Please wait a moment."


# ----------------------------------------------------------------------------- the two belt parts
HTD = "No belt was named, so this is for an HTD 5M belt 9 mm wide"


def fails(spec):
    return [c["id"] for c in build_design(spec)["analysis"]["checks"] if c["status"] == "fail"]


@pytest.mark.parametrize("msg,tid", [("a pulley", "timing_pulley"), ("a belt drive please", "belt_drive"), ("I need a new timing pulley", "timing_pulley")])
def test_a_bare_request_for_a_belt_part_gets_the_checked_one_and_says_which_belt(msg, tid):
    for cur in (None, default_spec("enclosure")):
        r = R.interpret(msg, cur)
        assert r.action.template == tid and any(a.startswith(HTD) for a in r.action.assumptions), r.action.assumptions
        assert r.spec["params"] == R.interpret(dict(refusals.catalogue())[tid], None).spec["params"]
    assert fails(r.spec) == []


@pytest.mark.parametrize("msg,want", [
    ("a pulley with 2 mm pitch", {}), ("a belt drive with 2 mm pitch", {}), ("a GT2 pulley", {}), ("a pulley in PLA", {}),
    ("a 30 tooth pulley", {"teeth": 30}), ("a pulley for a 15 mm belt", {"belt_width": 15}), ("a 3:1 belt drive", {"driven_teeth": 60}),
    ("a belt drive on a base plate", {"base_plate": True}), ("a pulley without flanges", {"flanges": False}),
])
def test_a_request_that_states_anything_starts_from_the_part_types_own_defaults(msg, want):
    r = R.interpret(msg, None)
    assert r.spec["params"] == {**default_spec(r.action.template)["params"], **want} and r.spec["params"]["profile"] == "gt2"
    assert not any("belt was named" in a for a in r.action.assumptions)


def test_a_count_out_of_range_is_refused_with_its_range():
    assert R.interpret("a pulley with 0 teeth", None).errors == ["Teeth (grooves) must be ≥ 8"]
    assert R.interpret("a belt drive with 0 and 40 teeth", None).errors == ["Driver teeth must be ≥ 10"]


@pytest.mark.parametrize("tid", list(TEMPLATES))
def test_no_part_opened_from_the_templates_page_fails_a_check(client, tid):
    d = client.post("/api/projects", json={"template": tid, "preset": True}).json()
    said = d["project"]["messages"][0]["content"]
    assert [c["id"] for c in d["build"]["analysis"]["checks"] if c["status"] == "fail"] == []
    assert (HTD in said) == (tid in refusals.BELT_PARTS) and said.startswith(f"Started from the {TEMPLATES[tid].name} template.")
    if tid not in refusals.BELT_PARTS:
        assert d["build"]["spec"]["params"] == default_spec(tid)["params"]


def test_other_callers_still_get_the_defaults(client):
    b = client.post("/api/projects", json={"template": "timing_pulley"}).json()["build"]
    assert b["spec"]["params"] == default_spec("timing_pulley")["params"] and b["spec"]["params"]["profile"] == "gt2"


# The first is real: what somebody typed when asked for anything they would want printed (2026-12-16). The second person asked
# for a dragon, which FORGE makes since its fourth batch of everyday objects: a griffin stands in for it here.
@pytest.mark.parametrize("msg, name", [
    ("idk prolly sunglass frames or smth idk", "sunglass frames"),
    ("can you 3d print me a griffin", "griffin"), ("i want to make a sword for my brother", "sword"), ("make something else", ""),
    ("idk", ""), ("asdfgh", ""), ("12345", ""), ("a yoda head lol", "yoda head"), ("Make me a new iPhone 17 pro max", "iPhone")])
def test_the_refusal_names_what_was_asked_for(msg, name):
    assert refusals.named_thing(msg) == name
    r = R.interpret(msg, None)
    expected = f"can't make “{name}”." if name else "didn't name something"
    if name == "sword":
        expected = "FORGE can't make weapons or weapon parts."
    assert r.spec is None and expected in r.help["reason"], r.help["reason"]
    assert ("from a photo" in r.help["reason"]) == ("photo" in msg)
    assert r.help["jobs"][0]["id"] == "home"


def test_the_small_bridge_request_is_no_longer_refused():
    # The first message above, 2026-12-16: FORGE now builds a small bridge (tests/test_everyday_bridge.py); the name is still read.
    msg = ("A small bridge that will hold more than you expect And you can connect between two frames that you want to But I don’t "
           "actually want to do any measurements Just via photo Like on a corner of a wall or something")
    assert refusals.named_thing(msg) == "small bridge"
    r = R.interpret(msg, None)
    assert r.spec is not None and r.help is None
