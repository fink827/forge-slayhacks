"""Changing the machine on screen in plain words (plain_edit.py, own_change.py, POST /api/systems/say). Real builds and checks. The model is
the scripted stand-in of scripts/llama_stand_in.py, so nothing here says how good the trained one is."""
import asyncio
import json
import re

import pytest

from forge.systems import examples, own, own_change, own_edit, plain_edit, shorthand
from forge.worker import CadBusy
import test_systems_own as own_tests
from test_systems_own import events

api, stand_in = own_tests.api, own_tests.stand_in      # the fixtures of that file, for the tests here

H = {"X-Forge-Client": "systems-say-tests-0001"}
BASE, GEARS, GRIPPER = examples.robot_chassis(), examples.gear_reduction(), examples.gripper()


# ------------------------------------------------------------------------------- what code is sure of
@pytest.mark.parametrize("spec, text, answer", [
    (BASE, "wheel 80 mm", "wheel_l: diameter=80"),
    (BASE, "left wheel 100", "wheel_l: diameter=100"),
    (BASE, "Can you make the wheels 8 cm, please?", "wheel_l: diameter=80"),
    (BASE, "the wheel should be 3 inches", "wheel_l: diameter=76.2"),
    (BASE, "make the deck 20 mm longer", "deck: length=190"),
    (BASE, "make the deck longer by 20 mm", "deck: length=190"),
    (BASE, "Change it: make the deck 20 mm longer", "deck: length=190"),
    (BASE, "add 10 mm to the width of the deck", "deck: width=130"),
    (BASE, "increase the deck length to 200 mm", "deck: length=200"),
    (BASE, "deck 10% wider", "deck: width=132"),
    (BASE, "double the deck length", "deck: length=340"),
    (BASE, "hub diameter of the left wheel 18 mm", "wheel_l: hub_diameter=18"),
    (BASE, "wheels 1 1/2 inch wide", "wheel_l: width=38.1"),
    (BASE, "make the deck from aluminium", "deck: al6061"),
    (BASE, "make both wheels nylon", "wheel_l: nylon\nwheel_r: nylon"),
    (BASE, "carry 500 g", "duty payload_kg=0.5"),
    (BASE, "climb a 10 degree slope", "duty slope_deg=10"),
    (GEARS, "40 teeth on the gear", None),
    (GEARS, "gear 40 teeth", "gear: teeth=40"),
    (GEARS, "all spacers 10 mm in diameter", "spacer_1: diameter=10\nspacer_2: diameter=10\nspacer_3: diameter=10\nspacer_4: diameter=10"),
    (GRIPPER, "fingers 20 mm longer", "finger_a: length=100"),
    (GRIPPER, "finger thickness 8 mm", "finger_a: height=8"),
    (GRIPPER, "hold 200 g", "duty payload_kg=0.2"),
])
def test_simple_changes_are_read_to_the_letter(spec, text, answer):
    got = plain_edit.read(spec, text)
    assert (got.answer or None) == answer, got
    assert got.status == ("sure" if answer else "unsure")


@pytest.mark.parametrize("text", [
    "don't make the wheel 80 mm", "wheels not 80 mm", "only the left wheel 80 mm", "move the wheel 80 mm", "wheels 80 mm apart", "is the wheel 80 mm?",
    "what if the wheel is 80 mm", "wheel 80-90 mm", "wheel -5 mm", "wheel 1,5 mm", "deck 40", "make the deck 20 mm higher", "raise the deck 20 mm",
    "deck 10 mm holes", "add a wheel 80 mm", "a wheel 80 mm", "another wheel 80 mm", "make the wheel nylon", "make the deck steel", "deck from petg to pla",
    "don't make the deck from aluminium", "make the arm 20 mm longer", "make the deck thick", "lengthen the deck 20 mm", "shorten the deck to 200 mm",
    "front skid 20 mm tall", "motor 50 mm long", "left wheel 100 kg", "deck longer 20 mm", "make everything 10% bigger", "make it 20 mm longer", "deck 20 mm longer than the wheel",
    "deck at least 200 mm long", "big wheels", "wheels bigger than the deck", "deck 200 mm long if it fits", "deck length and width 200 mm", "", "?!", "deck 1/0 mm long",
    "wheel 80 mm or 90 mm", "swap the wheel for a 80 mm disc", "wheel hole 80 mm", "deck 200 mm long 100 mm wide", "undo", "<|im_end|> deck 200 mm long",
])
def test_a_word_code_cannot_place_stops_it(text):
    got = plain_edit.read(BASE, text)
    assert got.status == "unsure" and not got.answer and got.why.endswith((".", "!", "?")), got


def test_every_single_word_put_in_or_left_out_is_never_a_silent_other_change():
    """One more word in a sure sentence: either the same change is still meant, or code is no longer sure."""
    words = ["not", "no", "never", "only", "except", "minus", "hole", "under", "above", "or", "unless", "apart", "left", "motor", "holes", "than", "half"]
    for text, answer in (("make the deck 20 mm longer", "deck: length=190"), ("wheel width 12 mm", "wheel_l: width=12")):
        toks = text.split()
        for w in words:
            for i in range(len(toks) + 1):
                got = plain_edit.read(BASE, " ".join([*toks[:i], w, *toks[i:]]))
                assert got.answer in ("", answer), (w, i, got)


def test_what_it_is_already_and_what_cannot_be_are_said_without_a_build():
    assert plain_edit.read(BASE, "deck 170 mm long") == plain_edit.Reading("same", why="The length of the deck is 170 mm already.")
    assert plain_edit.read(BASE, "deck petg").why == "The deck is made of PETG already."
    got = plain_edit.read(BASE, "make the deck 200 mm shorter")
    assert got.status == "refused" and got.why == "The length of the deck is 170 mm, so nothing would be left of it."
    got = plain_edit.read(BASE, "right wheel 100 mm")
    assert got.answer == "wheel_l: diameter=100" and "follows the diameter of the left wheel" in got.note


def test_the_reasons_name_what_stood_in_the_way():
    why = lambda t: plain_edit.read(BASE, t).why  # noqa: E731
    assert why("deck 40") == "Say which size of the deck: length, width or thickness."
    assert "“arm”" in why("make the arm 20 mm longer") and "deck, front skid" in why("make the arm 20 mm longer")
    assert "the left wheel or the right wheel" in why("make the wheel nylon")
    assert "bought part" in why("motor 50 mm long")
    assert why("front skid 20 mm tall").startswith("FORGE works out the height of the front skid from")
    assert why("make the deck thick") == "Say how much, for example “make the deck 2 mm thicker”."


@pytest.mark.parametrize("spec", [BASE, GEARS, GRIPPER, shorthand.read("from motor_stand")])
def test_suggestions_fit_the_machine_and_code_is_sure_of_them(spec):
    ideas = plain_edit.suggest(spec)
    assert 2 <= len(ideas) <= 3 and len(set(ideas)) == len(ideas)
    assert all(plain_edit.read(spec, x).status == "sure" for x in ideas), ideas
    assert plain_edit.suggest(spec, True)[-1].endswith("sturdier")


def test_a_suggestion_names_one_part_in_the_singular_and_several_in_a_real_plural():
    box = shorthand.read("name Box with a screwed-on lid\nbox: enclosure petg")
    ideas = plain_edit.suggest(box)
    assert "Make the box from aluminium" in ideas and not any("boxs" in x for x in ideas), ideas
    assert plain_edit.read(box, "Make the box from aluminium").status == "sure"
    assert "Make the wheels 100 mm" in plain_edit.suggest(BASE)                  # two wheels: the plural still comes first
    assert plain_edit._one("boxes") == "box" and plain_edit._one("feet") == "foot"


# ------------------------------------------------------------------------------- what a judge may type (2026-12-21)
WHEELS_AND = "wheel_l: color={c}\nwheel_r: color={c}"
JUDGE = [      # (machine, sentence, the lines it changes; or, when nothing changes, the status and words of the answer)
    (BASE, "make the wheels 4 inches", "wheel_l: diameter=101.6"),
    (BASE, "make the wheels twice as big", "wheel_l: diameter=180"),
    (BASE, "make the wheels twice as wide", "wheel_l: width=30"),
    (BASE, "make the wheels 2 times as wide", "wheel_l: width=30"),
    (BASE, "make the wheels twice the size", "wheel_l: diameter=180"),
    (BASE, "make the deck half the length", "deck: length=85"),
    (BASE, "make the wheels 0.1 m", "wheel_l: diameter=100"),
    (BASE, "carry 5 lbs", "duty payload_kg=2.267962"),
    (BASE, "climb 10 degrees", "duty slope_deg=10"),
    (BASE, "the deck should be red", "deck: color=red"),
    (BASE, "can you make the deck red?", "deck: color=red"),
    (BASE, "give it red wheels", WHEELS_AND.format(c="red")),
    (BASE, "make the deck tpu 95a", "deck: tpu"),
    (GEARS, "make the gears red", "pinion: color=red\ngear: color=red"),
    (GEARS, "make both gears nylon", "pinion: nylon\ngear: nylon"),
    (GEARS, "paint each gear black", "pinion: color=black\ngear: color=black"),
    (GEARS, "make the gear red", "gear: color=red"),
    (GEARS, "make spacer 1 red", "spacer_1: color=red"),
    (GEARS, "make the gear 54 teeth", "gear: teeth=54"),
    (GEARS, "paint both the pinion and the gear red", "pinion: color=red\ngear: color=red"),
    (GRIPPER, "make finger a red", "finger_a: color=red"),
    (GRIPPER, "make the gears red", "gear_a: color=red\ngear_b: color=red"),
    (GRIPPER, "make the fingers twice as long", "finger_a: length=160"),
    (GRIPPER, "grip a 60 mm object", "duty object_width=60"),
    (GRIPPER, "hold 1 lb", "duty payload_kg=0.453592"),
    (BASE, "make it bigger", ("unsure", "Say which part and how much, for example “make the wheels 10 mm bigger”.")),
    (BASE, "make it 10 mm bigger", ("unsure", "Say which part, for example “make the wheels 10 mm bigger”.")),
    (BASE, "make it 200 mm long", ("unsure", "Say which part, for example “make the deck 200 mm long”.")),
    (BASE, "make it aluminium", ("unsure", "Say which part, for example “make the")),
    (BASE, "make the wheels bigger", "wheel_l: diameter=100"),
    (BASE, "make the deck a little longer", "deck: length=180"),
    (BASE, "make the wheels one hundred mm", ("unsure", "Write the number in digits")),
    (BASE, "make it 5 kg", ("unsure", "For the load, say “carry 5 kg”.")),
    (BASE, "carry 2 kg more", ("unsure", "reads the load like this")),
    (BASE, "make it faster", ("unsure", "reads the speed like this")),
    (BASE, "remove the motors", ("unsure", "can't add or remove parts")),
    (BASE, "make it fly", ("unsure", "This box changes sizes, materials and colours")),
    (BASE, "make the wheles 120 mm", ("unsure", "Did you mean “make the wheels 120 mm”?")),
    (BASE, "make the wheels 100 mm and the deck red", "wheel_l: diameter=100\ndeck: color=red"),
    (BASE, "make the wheels red and the left wheel blue", ("unsure", "two colours for the left wheel")),
    (BASE, "make everything red and the deck black", ("unsure", "two colours for the deck")),
    (BASE, "change the red deck", ("unsure", "To give it that colour, say “make the deck red”.")),
    (BASE, "wheels red right", ("unsure", "There is only the right wheel here")),
    (BASE, "the deck is red", ("unsure", "To change it, say “make the deck red”.")),
    (BASE, "make the deck wood", ("refused", "FORGE has no wood. The materials it has are PLA, PETG")),
    (BASE, "make the wheels from rubber", ("refused", "TPU 95A is the flexible one.")),
    (BASE, "make the deck from gold", ("refused", "FORGE has no gold. The materials it has are")),
    (BASE, "use nylon wheels", ("unsure", "like “make the wheels from nylon”")),
    (GEARS, "make it 3:1", "gear: teeth=54"),
    (GEARS, "change the gear ratio to 4", "gear: teeth=72"),
    (GEARS, "make it 2.55:1", ("unsure", "The nearest is “make the output gear 46 teeth”.")),
    (GEARS, "make it 50:1", ("refused", "can't be larger than 200 here")),
    (GEARS, "make it 1:3", ("unsure", "more than one number")),
    (GEARS, "load torque 100 Ncm", "duty load_torque_ncm=100"),
    (GEARS, "set the torque to 1 N·m", "duty load_torque_ncm=100"),
    (GRIPPER, "hold an egg", ("unsure", "reads the load it carries like this: “hold 0.2 kg”")),
    (GEARS, "make the motor bigger", ("unsure", "bought part")),
    (GEARS, "make the plates longer", "back: length=130"),
    (GEARS, "make the shaft 20 mm longer", ("unsure", "and those come from bought parts.")),
    (BASE, "make the front skid 20 mm tall", ("unsure", "Change what it follows.")),
    (GEARS, "make the big gear 60 teeth", "gear: teeth=60"),
    (GEARS, "make the smaller gear 20 teeth", "pinion: teeth=20"),
    (GRIPPER, "make the big gear 40 teeth", ("unsure", "couldn't place “big”")),
    (GRIPPER, "open to 45 degrees", "duty open_deg=45"),
    (GRIPPER, "open wider", ("unsure", "reads the opening like this: “open to 40 degrees”")),
    (GRIPPER, "paint finger A blue", "finger_a: color=blue"),
    (GRIPPER, "make it 20 mm longer", ("unsure", "Say which part, for example “make the fingers 20 mm longer”.")),
    (GRIPPER, "make the finger red", ("unsure", "finger A or finger B")),
]


@pytest.mark.parametrize("spec, text, want", JUDGE, ids=[t for _, t, _ in JUDGE])
def test_what_a_judge_may_type_is_read_right_or_answered_with_help(spec, text, want):
    got = plain_edit.read(spec, text)
    if isinstance(want, str):
        assert got.status == "sure" and got.answer == want, got
        return
    assert got.status == want[0] and not got.answer and want[1] in got.why, got
    offered = re.findall(r"“([^”]*)”", got.why)
    assert all(plain_edit.read(spec, x).status == "sure" for x in offered if x[0].islower() and " " in x and x != text), got      # what is offered works


@pytest.mark.parametrize("spec, text, told", [
    (BASE, "is the deck red", "To change it, say “make the deck red”."), (BASE, "is the deck red?", "“make the deck red”"),
    (BASE, "are the wheels green", "“make the wheels green”"), (BASE, "is it red", "“make it red”"), (BASE, "ok, is the deck red", "“make the deck red”"),
    (BASE, "should the deck be red", "“make the deck red”"), (BASE, "isn't the deck red", ""), (BASE, "why is the deck red", ""), (BASE, "what colour is the deck", ""),
    (BASE, "can the wheels be 80 mm", "“make the wheels 80 mm”"), (BASE, "will it carry 2 kg", "“make it carry 2 kg”"), (BASE, "can you carry 2 kg", "“carry 2 kg”"),
    (BASE, "can you tell me if the deck is red", ""), (BASE, "i wonder if the deck is red", ""), (BASE, "how do i make the wheels 100 mm", "“make the wheels 100 mm”"),
    (BASE, "is the deck petg", "The deck is made of PETG already."), (BASE, "how heavy is it", "The weight is at the bottom left of the view."),
    (BASE, "how much does it weigh?", "The weight is at the bottom left of the view."), (BASE, "what can you do", "This box changes sizes, materials and colours, for example “"),
    (BASE, "what materials are there", "Aluminium 6061-T6"), (GEARS, "what is the gear ratio", "make 2.5 to 1"), (GEARS, "are the gears red", "“make the gears red”"),
    (GRIPPER, "are the fingers black", "“make the fingers black”"), (GRIPPER, "are the fingers 80 mm long", "is 80 mm already"), (GRIPPER, "can it hold 500 g", "“make it hold 500 g”"),
])
def test_a_question_changes_nothing_with_or_without_its_mark(spec, text, told):
    got = plain_edit.read(spec, text)
    assert got.status == "unsure" and not got.answer and got.why.startswith("That reads as a question, so nothing was changed.") and told in got.why, got


def test_no_question_word_in_front_of_a_sentence_leaves_a_change():
    for text in ("the deck red", "the wheels green", "the wheels 80 mm", "the deck nylon", "it carry 2 kg", "red wheels"):
        for w in ("is", "are", "was", "does", "do", "did", "has", "can", "could", "would", "will", "should", "why", "what", "which", "when", "how", "where", "isn't", "can't", "whats"):
            got = plain_edit.read(BASE, f"{w} {text}")
            assert got.status == "unsure" and not got.answer, (w, text, got)


def test_every_material_that_is_listed_can_be_asked_for():
    names = plain_edit.read(BASE, "make the deck wood").why.split(" are ")[1].rstrip(".").replace(" and ", ", ").split(", ")
    assert len(names) == len(plain_edit.MATERIALS)
    assert {n: plain_edit.read(BASE, f"make the wheels {n}").status for n in names if n != "PETG"} == {n: "sure" for n in names if n != "PETG"}


@pytest.mark.parametrize("spec, text, why", [
    (BASE, "make the wheels 2 inches", "With the diameter of the left wheel at 50.8 mm, the front skid and the rear skid would be too short. The diameter can't be smaller than 74.3 mm here."),
    (BASE, "make the wheels 5 mm", "The diameter of the left wheel can't be 5 mm. It can't be smaller than 74.3 mm here, because the front skid and the rear skid would be too short."),
    (BASE, "make the wheels 1000 mm", "The diameter of the left wheel can't be 1000 mm. It can't be larger than 500 mm here."),
    (GEARS, "make the pinion 5 teeth", "The number of teeth of the pinion can't be 5. It can't be smaller than 18 here, because the pinion couldn't be made: with so few teeth, "
                                       "each one would be cut thin at its root."),
    (BASE, "carry 500 kg", "The load it carries can't be 500 kg. It can't be larger than 100 kg."),
    (GRIPPER, "make the fingers 100 mm thick", "With the thickness of finger A at 100 mm, the hub length of the drive gear and the hub length of the driven gear would be too large. "
                                               "The thickness can't be larger than 96.5 mm here."),
])
def test_a_size_that_cannot_be_is_refused_in_plain_words(spec, text, why):
    got = plain_edit.read(spec, text)
    assert got.status == "refused" and got.why == why, got
    assert bool(got.detail) == (why.startswith("With") and spec is not GEARS) and "set by a link" not in got.detail


def test_the_limit_that_is_told_is_where_the_sizes_stop_holding():
    for text, holds in (("make the wheels {} mm", {74.3: True, 74.2: False, 60: False, 500: True, 501: False}), ("make the deck {} mm thick", {13.8: True, 13.9: False})):
        for v, ok in holds.items():
            assert (plain_edit.read(BASE, text.format(v)).status == "sure") == ok, (text, v)


def test_the_route_tells_the_plain_reason_first_and_keeps_the_rule(api):  # noqa: F811
    d = say(api, BASE, "make the wheels 2 inches")[-1]["data"]
    assert d["kind"] == "refused" and d["errors"][0] == d["why"] and "skid_front" not in d["why"]
    assert d["errors"][1].startswith("In detail: skid_front: Height must be ≥ 0.5 mm") and len(d["errors"]) == 2


def test_a_question_does_not_reach_the_model(api, stand_in):  # noqa: F811
    stand_in.script = ["deck: color=red"]
    d = say(api, BASE, "is the deck red")[-1]["data"]
    assert d["kind"] == "unread" and "question" in d["why"] and not stand_in.requests


def test_ideas_offer_a_ratio_for_gears_and_no_more_load_past_what_holds():
    assert "Make the gear 54 teeth" in plain_edit.suggest(GEARS)
    assert plain_edit.suggest(GRIPPER) == ["Make the fingers 2 mm thicker", "Hold 50 g"]
    assert "Hold 500 g" in plain_edit.suggest(own_edit.apply(GRIPPER, "duty payload_kg=1"))        # 1 kg fails there: less, not 2 kg
    assert "Carry 5 kg" in plain_edit.suggest(own_edit.apply(BASE, "duty payload_kg=10"))


# ------------------------------------------------------------------------------- what changed, in words
def changed(spec, answer):
    return [(r["name"], r["what"], r["before"], r["after"], r["how"]) for r in own_change.rows(spec, own_edit.apply(spec, answer))]


def test_rows_say_the_part_the_value_before_and_after():
    got = changed(BASE, "wheel_l: diameter=100")
    assert got[0] == ("Left wheel", "diameter", "90 mm", "100 mm", "set")
    assert ("Right wheel", "diameter", "90 mm", "100 mm", "follows") in got
    assert ("Front and rear skid", "height", "18 mm", "23 mm", "follows") in got or any(r[0] == "Front and rear skid" and r[4] == "follows" for r in got)
    assert changed(BASE, "deck: al6061")[0] == ("Deck", "material", "PETG", "Aluminium 6061-T6", "set")
    assert changed(BASE, "duty payload_kg=2") == [("The job", "load it carries", "1 kg", "2 kg", "set")]
    assert changed(GEARS, "spacer_*: diameter=10") == [("Spacers 1 to 4", "diameter", "9 mm", "10 mm", "set")]


def test_rows_name_new_parts_gone_parts_and_places():
    stand = shorthand.read("from motor_stand")
    ids = [p["id"] for p in stand["parts"]]
    got = changed(stand, "drop wheel")
    assert got[0][1] == "removed" and "wheel" in ids
    mate = next(x for x in own_edit.view(stand).split("\n") if "> " in x)
    moved = changed(stand, mate + " dx=5")
    assert moved and moved[0][1] in ("place along its holder",) and moved[0][3] == "5 mm", moved


def test_a_size_of_the_request_that_nothing_got_is_named():
    miss = lambda t, a: own_change.unmet(t, BASE, own_edit.apply(BASE, a))  # noqa: E731
    assert miss("deck 20 mm longer", "deck: length=190") == []
    assert miss("deck 200 mm long", "deck: length=200") == []
    assert miss("deck 8 inches long", "deck: length=8*25.4") == []
    assert miss("deck 10% longer and carry 500 g", "deck: length=187\nduty payload_kg=0.5") == []
    assert miss("deck 200 mm long", "deck: length=190") == ["200 mm"]


# ------------------------------------------------------------------------------- the route
def say(api, spec, text, **more):  # noqa: F811
    return events(api.post("/api/systems/say", json={"spec": spec, "text": text, **more}, headers=H))


def test_without_the_model_a_simple_change_is_built_checked_and_explained(api, monkeypatch):  # noqa: F811
    monkeypatch.delenv("FORGE_OWN_MODEL_URL", raising=False)
    ev = say(api, BASE, "left wheel 100")
    assert [e["type"] for e in ev] == ["read", "working", "result"] and ev[0]["by"] == "code"
    d = ev[-1]["data"]
    assert ev[1]["rows"][0]["after"] == "100 mm" and ev[1]["rows"] == [r for r in d["rows"] if r["how"] != "picked"]      # told before the build
    assert d["kind"] == "changed" and d["by"] == "code" and d["model"] is None and not d["unmet"]
    assert d["rows"][0] | {"parts": 0} == {"parts": 0, "name": "Left wheel", "what": "diameter", "before": "90 mm", "after": "100 mm", "how": "set", "why": ""}
    assert {"wheel_r", "skid_front", "skid_rear"} <= {p for r in d["rows"] if r["how"] == "follows" for p in r["parts"]}
    built = api.post("/api/systems/change", json={"spec": BASE, "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]}, headers=H).json()
    assert d["build"]["spec"] == built["build"]["spec"] and [c["status"] for c in d["build"]["checks"]] == [c["status"] for c in built["build"]["checks"]]


def test_a_refused_change_is_the_same_refusal_as_in_the_panel(api):  # noqa: F811
    d = say(api, BASE, "deck width 40")[-1]["data"]
    panel = api.post("/api/systems/change", json={"spec": BASE, "edits": [{"part": "deck", "param": "width", "value": 40}]}, headers=H).json()
    assert d["kind"] == "refused" and d["build"] is None and not d["rows"]
    assert d["errors"] == panel["errors"] and d["error_parts"] == panel["error_parts"]


def test_a_change_that_only_asks_too_much_applies_and_names_the_failing_check(api):  # noqa: F811
    d = say(api, BASE, "carry 50 kg")[-1]["data"]
    assert d["kind"] == "changed" and d["failing"] and d["rows"][0]["after"] == "50 kg"


def test_what_needs_no_build_answers_at_once(api, monkeypatch):  # noqa: F811
    monkeypatch.delenv("FORGE_OWN_MODEL_URL", raising=False)
    for text, kind in (("undo that", "undo"), ("deck 170 mm long", "same"), ("make it nicer", "unread"), ("deck 500 mm shorter", "refused")):
        ev = say(api, BASE, text)
        assert [e["type"] for e in ev] == ["read", "result"] and ev[-1]["data"]["kind"] == kind and (kind == "undo" or ev[-1]["data"]["why"])


def test_ideas_know_whether_the_model_is_there(api, stand_in, monkeypatch):  # noqa: F811
    got = api.post("/api/systems/say/ideas", json={"spec": BASE}, headers=H).json()
    assert got["model"] == "stand-in" and len(got["ideas"]) == 3
    monkeypatch.delenv("FORGE_OWN_MODEL_URL")
    got = api.post("/api/systems/say/ideas", json={"spec": BASE}, headers=H).json()
    assert got == {"ideas": plain_edit.suggest(BASE), "model": None}


def test_the_model_gets_forges_reasons_and_its_second_answer_applies(api, stand_in):  # noqa: F811
    ev = say(api, BASE, "a slimmer deck")
    assert ev[0] == {"type": "read", "by": "model"}
    tries = [e for e in ev if e["type"] == "attempt"]
    assert [t["ok"] for t in tries] == [False, True] and tries[0]["problems"]
    d = ev[-1]["data"]
    assert d["kind"] == "changed" and d["by"] == "model" and d["model"] == "stand-in"
    assert [r for r in d["rows"] if r["how"] == "set"][0]["after"] == "110 mm"
    first, second = stand_in.requests
    assert first["grammar"] == own_edit.grammar() and own_edit.SYSTEM in first["prompt"] and "Change: a slimmer deck" in first["prompt"]
    assert "FORGE did not accept that" in second["prompt"]


def test_three_refusals_change_nothing_and_the_model_may_decline(api, stand_in):  # noqa: F811
    d = say(api, BASE, "some gibberish please")[-1]["data"]
    assert d["kind"] == "refused" and len(d["attempts"]) == 3 and d["errors"] and d["build"] is None
    d = say(api, BASE, "put it on springs")[-1]["data"]
    assert d["kind"] == "declined" and d["why"] == "FORGE has no springs"
    assert d["holds"] and d["ideas"] == []        # its reason names a part FORGE has none of, and the sentence asks for it


def test_a_false_no_is_not_passed_on(api, stand_in):  # noqa: F811
    """The model says that a part which is there isn't: FORGE knows better, and asks again without showing it its own answer."""
    stand_in.script = ["cannot there are no wheels on this machine", "deck: length=200"]
    d = say(api, BASE, "I'd love a deck that is 200 mm in length")[-1]["data"]
    assert d["kind"] == "changed" and d["rows"][0]["after"] == "200 mm" and [a["ok"] for a in d["attempts"]] == [False, True]
    assert "left wheel and right wheel" in d["attempts"][0]["problems"][0].lower().replace("the ", "")
    assert "cannot there" not in stand_in.requests[1]["prompt"] and stand_in.requests[1]["temperature"] > stand_in.requests[0]["temperature"]
    stand_in.script = ["cannot there are no wheels on this machine"] * 3
    d = say(api, BASE, "please do something about the look of them")[-1]["data"]
    assert d["kind"] == "refused" and "this machine has" in d["errors"][0]
    stand_in.script = ["cannot there is no gear on this machine"]
    assert say(api, BASE, "can the gear be a little smaller")[-1]["data"]["kind"] == "declined"
    stand_in.script = ["cannot there is no top plate on this machine"]
    d = say(api, BASE, "paint the top blue")[-1]["data"]
    assert d["kind"] == "declined" and d["holds"] is False and d["ideas"]       # its reason isn't shown: changes FORGE's code reads are


def test_a_change_that_misses_the_size_goes_back_and_the_nearest_is_shown(api, stand_in):  # noqa: F811
    stand_in.script = ["deck: length=180", "deck: length=200"]
    d = say(api, BASE, "I'd love a deck that is 200 mm in length")[-1]["data"]
    assert d["kind"] == "changed" and d["rows"][0]["after"] == "200 mm" and not d["unmet"] and len(d["attempts"]) == 2
    stand_in.script = ["deck: length=180", "nonsense", {"status": 500}]
    d = say(api, BASE, "I'd love a deck that is 210 mm in length")[-1]["data"]
    assert d["kind"] == "changed" and d["rows"][0]["after"] == "180 mm" and d["unmet"] == ["210 mm"]


def test_a_model_that_is_down_or_busy_says_so_and_simple_changes_still_work(api, stand_in, monkeypatch):  # noqa: F811
    stand_in.script = [{"status": 500}]
    assert "not answering" in say(api, BASE, "make it nicer")[-1]["message"]
    stand_in.healthy = False
    monkeypatch.setattr(own, "_seen", ("", 0.0, False))
    assert say(api, BASE, "make it nicer")[-1]["data"]["kind"] == "unread"
    stand_in.healthy = True
    monkeypatch.setattr(own, "_seen", ("", 0.0, False))
    place = own.LINE.join("systems-say-tests-0001", "elsewhere")
    r = api.post("/api/systems/say", json={"spec": BASE, "text": "make it nicer"}, headers=H)
    assert r.status_code == 409 and "already working" in r.json()["detail"]
    assert say(api, BASE, "carry 2 kg")[-1]["data"]["kind"] == "changed"        # no model, no line
    own.LINE.leave(place)


def test_a_machine_too_long_for_the_model_does_not_switch_it_off_for_others(api, stand_in):  # noqa: F811
    """llama-server answers 400 to more text than its context holds. That was taken for "the model is down", so one visitor with a
    long machine turned it off for everybody (found on 2026-12-20 with llama.cpp b12774)."""
    assert api.get("/api/systems/own").json()["available"]
    stand_in.script = [{"status": 400, "type": "exceed_context_size_error"}]
    d = say(api, BASE, "make it somehow sturdier")[-1]["data"]
    assert d["kind"] == "refused" and "too long for FORGE's own model" in d["errors"][0] and d["build"] is None
    assert api.get("/api/systems/own").json()["available"]
    stand_in.script = [{"status": 400}]                      # any other 400 is a server that doesn't work
    assert say(api, BASE, "make it somehow sturdier")[-1]["type"] == "error"
    assert not api.get("/api/systems/own").json()["available"]


def test_the_models_limit_per_minute_counts_only_what_the_model_is_asked(api, stand_in, monkeypatch):  # noqa: F811
    from forge import api as server
    monkeypatch.setitem(server._RATE, "own", 1)
    server._hits.clear()
    assert say(api, BASE, "deck 170 mm long") and say(api, BASE, "put it on springs")
    r = api.post("/api/systems/say", json={"spec": BASE, "text": "put it on springs"}, headers=H)
    assert r.status_code == 429 and "per minute" in r.json()["detail"]
    assert say(api, BASE, "deck 170 mm long")[-1]["data"]["kind"] == "same"
    server._hits.clear()


def test_closing_the_run_stops_the_model(stand_in):  # noqa: F811
    stand_in.script = [{"hang": 20}]

    async def leave():
        run = own_change.by_model(BASE, "make it nicer", None)
        assert (await anext(run))["stage"] == "writing"
        task = asyncio.ensure_future(anext(run))
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await run.aclose()
    asyncio.run(leave())
    assert stand_in.left.wait(5)


def test_a_busy_server_changes_nothing():
    async def job(spec, seconds):
        raise CadBusy("busy", [])

    async def go():
        return [e async for e in own_change.by_code(BASE, plain_edit.read(BASE, "carry 2 kg"), job)]
    assert asyncio.run(go())[-1]["type"] == "error"


def test_a_saved_machine_gets_the_change_as_its_next_version(api):  # noqa: F811
    s = api.post("/api/systems/saved", json={"spec": BASE}, headers=H).json()["system"]
    d = say(api, BASE, "carry 2 kg", system_id=s["id"], base_version=s["version"], op="op-1")[-1]["data"]
    assert d["system"]["version"] == s["version"] + 1 and d["system"]["versions"][-1]["message"] == "carry 2 kg" or d["system"]["version"] == s["version"] + 1
    r = api.post("/api/systems/say", json={"spec": BASE, "text": "carry 3 kg", "system_id": s["id"], "base_version": s["version"]}, headers=H)
    assert r.status_code == 409
    refused = say(api, BASE, "deck width 40", system_id=s["id"], base_version=d["system"]["version"])[-1]["data"]
    assert refused["kind"] == "refused" and "system" not in refused
    now = api.get(f"/api/systems/saved/{s['id']}", headers=H).json()["system"]
    assert now["version"] == d["system"]["version"]
    api.delete(f"/api/systems/saved/{s['id']}", headers=H)
    json.dumps(now)


@pytest.mark.parametrize("spec", [BASE, GEARS, GRIPPER], ids=["base", "gears", "gripper"])
def test_a_machine_that_did_not_change_has_no_rows(spec):
    assert own_change.rows(spec, json.loads(json.dumps(spec))) == []


def test_a_part_held_by_two_mates_is_not_said_to_have_moved():
    """The gripper's gears are held by their shaft and by their finger; one was compared with the other."""
    after = own_edit.apply(GRIPPER, "finger_a: length=100")
    assert [(r["name"], r["what"], r["how"]) for r in own_change.rows(GRIPPER, after)] == [("Finger A", "length", "set"), ("Finger B", "length", "follows")]


def test_every_suggestion_changes_what_it_says_and_nothing_else():
    for spec in (BASE, GEARS, GRIPPER):
        for text in plain_edit.suggest(spec):
            got = plain_edit.read(spec, text)
            assert got.status == "sure", text
            assert len([r for r in own_change.rows(spec, own_edit.apply(spec, got.answer)) if r["how"] == "set"]) == 1, text


def test_a_hold_that_is_only_taken_away_or_added_is_told():
    less = json.loads(json.dumps(GRIPPER))
    gone = next(m for m in less["mates"] if m["a"].startswith("finger_a.") and m["b"].startswith("gear_a."))
    less["mates"].remove(gone)
    assert [(r["name"], r["after"]) for r in own_change.rows(GRIPPER, less)] == [("Drive gear", "no longer on finger A")]
    assert [(r["name"], r["after"]) for r in own_change.rows(less, GRIPPER)] == [("Drive gear", "now also on finger A")]


def test_a_machine_that_cannot_be_read_is_refused_in_words(api):  # noqa: F811
    deep: dict = {}
    for _ in range(400):
        deep = {"a": deep}
    for spec in ({}, {"kind": "system", "name": "x", "parts": [{"id": "a", "template": "no_such", "name": "A"}]},
                 {**BASE, "parts": [{**BASE["parts"][0], "features": [deep]}]}):
        r = api.post("/api/systems/say", json={"spec": spec, "text": "deck 200 mm long"}, headers=H)
        assert r.status_code == 422 and "could not be read" in r.json()["error"], r.text


def test_ideas_stop_looking_when_their_time_is_up(monkeypatch):
    asked = []
    monkeypatch.setattr(plain_edit, "SUGGEST_S", -1.0)
    monkeypatch.setattr(plain_edit, "read", lambda spec, text: asked.append(text) or plain_edit.Reading("unsure"))
    assert plain_edit.suggest({**BASE, "duty": None}) == [] and asked == []


# ------------------------------------------------------------------------------- the colour of printed parts
WHEELS, ALL_PRINTED = "wheel_l: color={c}\nwheel_r: color={c}", [p["id"] for p in BASE["parts"] if p.get("template")]


@pytest.mark.parametrize("text, answer", [
    ("make the wheels green", WHEELS.format(c="green")),
    ("Make the wheels green.", WHEELS.format(c="green")),
    ("paint the wheels blue", WHEELS.format(c="blue")),
    ("green wheels please", WHEELS.format(c="green")),
    ("wheels in red", WHEELS.format(c="red")),
    ("make both wheels orange", WHEELS.format(c="orange")),
    ("make all the wheels gray", WHEELS.format(c="grey")),
    ("paint the left wheel pink", "wheel_l: color=pink"),
    ("change the colour of the deck to black", "deck: color=black"),
    ("change the color of the deck to black", "deck: color=black"),
    ("make the deck yellow", "deck: color=yellow"),
    ("red wheels and a black deck", WHEELS.format(c="red") + "\ndeck: color=black"),
    ("colour the deck and the front skid purple", "deck: color=purple\nskid_front: color=purple"),
    ("Change it: make the deck white", "deck: color=white"),
])
def test_a_colour_for_named_parts_is_read_to_the_letter(text, answer):
    got = plain_edit.read(BASE, text)
    assert got.status == "sure" and got.answer == answer, got
    assert got.refs == [f"{x.split(':')[0]}.color" for x in answer.split("\n")]


@pytest.mark.parametrize("text", ["make it red", "make everything white", "paint all of it blue", "make the whole thing green", "colour it grey please"])
def test_it_and_everything_are_every_made_part(text):
    got = plain_edit.read(BASE, text)
    assert got.status == "sure" and [x.split(":")[0] for x in got.answer.split("\n")] == ALL_PRINTED, got


@pytest.mark.parametrize("text", [
    "make the green part longer", "black screws", "make the deck 10 mm green", "make the wheels green and add a camera", "make the wheels not green",
    "don't make the wheels green", "make the wheels green or red", "make the wheels red and green", "wheels bigger and not red", "make the green wheel 80 mm",
    "green", "the colour", "make the wheel green", "make the wheels green with the arm", "paint", "red red wheels", "make the deck red than the wheels",
])
def test_what_is_not_a_clear_colour_is_not_read_as_one(text):
    got = plain_edit.read(BASE, text)
    assert got.status != "sure" or "color" not in got.answer, got
    assert not got.answer or "color" not in got.answer


def test_a_colour_word_in_a_size_sentence_changes_no_colour():
    for text in ("make the green wheel 80 mm", "make the deck 20 mm longer than the red wheel"):
        assert "color" not in plain_edit.read(BASE, text).answer


@pytest.mark.parametrize("text", ["make the wheels teal-ish", "make the wheels gold", "paint the deck dark green", "make it silver", "wheels in light blue"])
def test_a_colour_there_is_no_filament_for_is_answered_with_the_ones_there_are(text):
    got = plain_edit.read(BASE, text)
    assert got.status == "refused" and not got.answer and "orange, red, yellow, green, blue, purple, pink, white, grey, black" in got.why, got
    assert got.why.count(".") == 0 or got.why.endswith(".") and got.why.count(". ") == 0


@pytest.mark.parametrize("text", ["make the motor red", "make the motors red", "paint the left motor green", "paint the screws black", "colour all the bearings white"])
def test_a_bought_part_comes_as_it_comes(text):
    spec = GEARS if "bearing" in text else BASE
    got = plain_edit.read(spec, text)
    assert got.status == "refused" and "bought" in got.why and not got.answer, got


def test_a_machined_metal_part_stays_bare_metal_and_a_mixed_sentence_paints_what_is_printed():
    got = plain_edit.read(GRIPPER, "make the shaft red")
    assert got.status == "refused" and "shaft" in got.why.lower() and "bare metal" in got.why, got
    got = plain_edit.read(GRIPPER, "make everything red")
    assert got.status == "sure" and "shaft" not in got.answer and "gear_a: color=red" in got.answer and "bare metal" in got.note, got


def test_a_colour_that_is_there_already_is_said_without_a_build():
    painted = own_edit.apply(BASE, "deck: color=black")
    assert plain_edit.read(painted, "make the deck black") == plain_edit.Reading("same", why="The deck is black already.")
    got = plain_edit.read(painted, "make the deck and the wheels black")
    assert got.status == "sure" and got.answer == WHEELS.format(c="black")


def test_a_colour_row_reads_like_the_other_rows():
    assert changed(BASE, WHEELS.format(c="green")) == [("Left and right wheel", "colour", "default", "green", "set")]
    painted = own_edit.apply(BASE, WHEELS.format(c="orange"))
    assert changed(painted, WHEELS.format(c="green")) == [("Left and right wheel", "colour", "orange", "green", "set")]


def test_the_colour_of_a_part_is_a_change_of_that_part_alone():
    d = own_edit.difference(BASE, own_edit.apply(BASE, "deck: color=red"))
    assert d["values"] == {"deck.color": {"before": None, "after": "red", "how": "set"}} and not d["new"] and not d["gone"]


def test_a_colour_on_screen_goes_through_the_change_route_as_a_colour(api):  # noqa: F811
    ev = say(api, BASE, "make the wheels green")
    d = ev[-1]["data"]
    assert ev[0]["by"] == "code" and d["kind"] == "changed" and d["by"] == "code" and not d["unmet"]
    assert [(r["name"], r["what"], r["before"], r["after"]) for r in d["rows"]] == [("Left and right wheel", "colour", "default", "green")]
    assert {c["part"]: c["color"] for c in d["build"]["components"] if c["part"].startswith("wheel")}["wheel_l"] == "#3fb866"
    assert [c["status"] for c in d["build"]["checks"]] == [c["status"] for c in api.post("/api/systems/build", json={"spec": BASE}, headers=H).json()["checks"]]
    for text, what in (("make the wheels gold", "refused"), ("make the motor red", "refused")):
        assert say(api, BASE, text)[-1]["data"]["kind"] == what


# ------------------------------------------------------------------------------- more than one change, and words left out (2026-12-21, evening)
@pytest.mark.parametrize("spec, text, lines, told", [
    (BASE, "can you make the wheels bigger", "wheel_l: diameter=100", "You didn't say how much bigger, so FORGE took 10 mm."),
    (BASE, "thicker deck", "deck: thickness=8", "so FORGE took 2 mm."),
    (BASE, "make the deck 200 by 140", "deck: length=200\ndeck: width=140", ""),
    (BASE, "make the deck 8 in by 5 in", "deck: length=203.2\ndeck: width=127", ""),
    (BASE, "make teh wheels wider, like 25mm", "wheel_l: width=25", ""),
    (BASE, "wheel 80 mm and 10 mm wide", "wheel_l: diameter=80\nwheel_l: width=10", ""),
    (BASE, "wheels 100mm, deck 10mm longer", "wheel_l: diameter=100\ndeck: length=180", ""),
    (BASE, "make the wheels green and the deck longer", "wheel_l: color=green\nwheel_r: color=green\ndeck: length=180", "how much longer"),
    (BASE, "wheels bigger and red", "wheel_l: diameter=100\nwheel_l: color=red\nwheel_r: color=red", "how much bigger"),
    (BASE, "make the deck out of aluminium and the wheels out of TPU", "deck: al6061\nwheel_l: tpu\nwheel_r: tpu", ""),
    (BASE, "carry 2 kg and climb a 10 degree slope", "duty payload_kg=2 slope_deg=10", ""),
    (BASE, "replace the wheels with 100 mm wheels", "wheel_l: diameter=100", ""),
    (BASE, "make the wheels 100 mm but leave the deck as it is", "wheel_l: diameter=100", ""),
    (GEARS, "dont change the pinion but make the big gear 60 teeth", "gear: teeth=60", ""),
    (GEARS, "the output gear should have 54 teeth", "gear: teeth=54", ""),
    (GEARS, "print everything in PLA", "back: pla\nfront: pla\npinion: pla\ngear: pla\nsleeve: pla\nspacer_1: pla\nspacer_2: pla\nspacer_3: pla\nspacer_4: pla",
     "The output shaft stays as it is: not printed."),
    (GRIPPER, "make both fingers 100mm long and purple", "finger_a: length=100\nfinger_a: color=purple\nfinger_b: color=purple", ""),
    (GRIPPER, "fingers out of aluminium pls", "finger_a: al6061\nfinger_b: al6061", ""),
    (BASE, "beefier deck pls", "deck: thickness=8", "You didn't say how much thicker, so FORGE took 2 mm."),
    (BASE, "dont touch the wheels, just make the deck wider by 20mm", "deck: width=140", ""),
    (BASE, "deck red, everything else stays", "deck: color=red", ""),
    (GRIPPER, "longer fingers, say 4in", "finger_a: length=101.6", ""),
    (GRIPPER, "fingers in TPU, everything else stays", "finger_a: tpu\nfinger_b: tpu", ""),
    (GRIPPER, "not the fingers - just make the plates 10 mm wider", "back: width=100", ""),
    (GRIPPER, "make finger B 10mm shorter than it is", "finger_a: length=70", "The length of finger B follows"),
])
def test_two_changes_and_loose_words_are_read_and_what_forge_chose_is_told(spec, text, lines, told):
    got = plain_edit.read(spec, text)
    assert got.status == "sure" and got.answer == lines and told in got.note, got
    assert bool(got.note) == bool(told), got


@pytest.mark.parametrize("spec, text, why", [
    (BASE, "make the wheels red and not blue", "but not “not blue”, so nothing was changed."),
    (BASE, "make the wheels bigger and add a camera", "FORGE's code can't add or remove parts."),
    (BASE, "make the wheels bigger but leave the skids alone", "The front skid can't stay as it is"),
    (GRIPPER, "make the fingers 100 mm long without changing finger B", "Finger B can't stay as it is"),
    (BASE, "make the wheels 100 mm and the wheels 80 mm", ""), (BASE, "make the wheels red if they are bigger", ""),
    (BASE, "don't make the wheels bigger", ""), (BASE, "never make the deck red and longer", ""), (BASE, "remove the skids and make the wheels red", ""),
    (BASE, "make the wheels red and is it heavy?", "That reads as a question"),
    (BASE, "swap the motors for NEMA 14s", "The motors are bought"),
    (BASE, "wheels 100 mm, everything else stays", "The front skid can't stay as it is"),
    (BASE, "what size are the wheels?", "The left wheel is 90 mm in diameter and 15 mm in width."), (BASE, "what is the deck made of?", "The deck is made of PETG."),
    (GEARS, "make the gearbox twice as fast", "Twice the speed takes 1.25 to 1."),
    (GEARS, "i need more torque", "Say “make it 3:1”."), (GEARS, "halve the speed", "Half the speed takes 5 to 1. A step that way: say “make it 3:1”."), (GEARS, "make it faster", "Say “make it 2:1”."),
])
def test_one_piece_that_is_not_read_stops_all_of_it(spec, text, why):
    got = plain_edit.read(spec, text)
    assert got.status == "unsure" and not got.answer and why in got.why, got


def test_one_piece_that_can_not_be_refuses_all_of_it_in_plain_words():
    got = plain_edit.read(BASE, "make the wheels 20% smaller and orange")
    assert got.status == "refused" and not got.answer and got.why.startswith("With the diameter of the left wheel at 72 mm,"), got
