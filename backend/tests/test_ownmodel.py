"""The factory of training pairs: the same seed gives the same pair, every number in a request is accounted for, and the verifier
refuses a pair whose machine isn't what the words say."""
import copy
import json
import re

import pytest

from forge.ownmodel import factory, verify
from forge.ownmodel.factory import FAMILIES, Pair, generate
from forge.systems import shorthand
from forge.systems.library import LIBRARY


def test_a_seed_always_gives_the_same_pair():
    for seed in range(40):
        assert generate(seed).to_json() == generate(seed).to_json()


def test_every_family_comes_up_and_reads():
    seen, unread = set(), []
    for seed in range(500):
        p = generate(seed)
        seen.add(p.family)
        try:
            spec = shorthand.read(p.shorthand)
        except shorthand.ShorthandError as e:
            unread.append((seed, e.errors))
            continue
        assert ("cannot" in spec) == (p.family == "cannot")
    assert seen == set(FAMILIES)
    assert len(unread) <= 5, unread                         # a few draws don't fit; verify.py refuses them


def test_every_number_in_a_request_is_claimed_and_says_its_value():
    for seed in range(1500):
        p = generate(seed)
        if p.family != "cannot":
            assert verify.said_values(p.request, p.claims) == [], (seed, p.request)


def test_requests_have_no_marks_or_holes_left():
    for seed in range(1500):
        p = generate(seed)
        assert not re.search("[\ue000-\ue002{}]|None|  ", p.request), p.request
        assert not re.search(r"\ba (?!one)[aeio]|\ban [bcdfgjkpqtvwz]", p.request.lower()), p.request


def test_the_factorys_own_copy_of_the_hardware_sizes_is_right():
    for name, (bore, outer, width) in factory.BEARINGS.items():
        props = LIBRARY["bearing_" + name].props
        assert (props["bore_diameter"], props["outer_diameter"], props["width"]) == (bore, outer, width)
    assert LIBRARY["nema17"].props["flange"] == factory.FLANGE


# ------------------------------------------------------------------------------------------ the verifier
def claim(request: str, words: str, **kw) -> dict:
    at = request.index(words)
    return {"text": words, "at": [at, at + len(words)]} | kw


REQUEST = "A NEMA 17 motor under a 100 x 80 mm plate, turning a 90 mm arm."
PAIR = Pair(0, "test", REQUEST, """plate: plate petg length=100 width=80 thickness=6 corner_holes=no
motor: @nema17
arm: box petg length=90 width=20 height=10
plate.bottom > motor.face
motor.shaft > arm.bottom +plate.thickness+4
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru arm c=0.1""", [
    claim(REQUEST, "NEMA 17", kind="hardware", parts=["motor"], value="nema17"),
    claim(REQUEST, "100", kind="size", parts=["plate"], dim="length", value=100.0),
    claim(REQUEST, "80 mm", kind="size", parts=["plate"], dim="width", value=80.0),
    claim(REQUEST, "90 mm", kind="size", parts=["arm"], dim="length", value=90.0)], [
    {"fact": "motor_on_plate", "motor": "motor", "plate": "plate", "side": "below"},
    {"fact": "on_shaft", "part": "arm", "shaft": "motor", "where": "centre"},
    {"fact": "whole", "ids": ["arm", "motor", "plate"]}])


def test_a_right_pair_is_accepted():
    out = verify.check(PAIR)
    assert out["ok"], out["reasons"]
    assert [m["measured"] for m in out["measured"]] == [["nema17"], [100.0], [80.0], [90.0]]


@pytest.mark.parametrize("old,new,says", [
    ("length=90", "length=80", "differs: size length"),
    ("length=100 width=80", "length=80 width=100", "differs: size length"),
    ("length=90 width=20", "length=20 width=90", "differs: size length"),
    ("plate.bottom > motor.face", "plate.top > motor.face", "not so: motor_on_plate"),
    ("+plate.thickness+4", "+plate.thickness+4 dx=20", "not so: on_shaft"),
    ("+plate.thickness+4", "+plate.thickness+40", "not so: on_shaft"),
    ("+plate.thickness+4", "+plate.thickness-3", "check interference"),
    ("arm: box", "extra: box petg length=12 width=12 height=10\nplate.top > extra.bottom dy=32\narm: box", "not so: whole"),
    ("arm: box", "arm: boxy", "unreadable"),
    ("motor: @nema17", "motor: @stepperonline_17hs19_2004s1", "differs: hardware")])
def test_a_machine_that_isnt_the_request_is_refused(old, new, says):
    p = copy.deepcopy(PAIR)
    assert old in p.shorthand
    p.shorthand = p.shorthand.replace(old, new)
    out = verify.check(p)
    assert not out["ok"] and any(r.startswith(says) for r in out["reasons"]), out["reasons"]


def test_words_that_no_claim_covers_or_that_say_another_number_are_refused():
    p = copy.deepcopy(PAIR)
    p.claims.pop()
    assert any("not covered: 90" in r for r in verify.check(p)["reasons"])
    p = copy.deepcopy(PAIR)
    p.request = REQUEST.replace("90", "95")
    assert not verify.check(p)["ok"]
    p = copy.deepcopy(PAIR)
    p.request = REQUEST.replace("an arm", "two arms").replace("turning a 90", "turning two 90")
    assert any("not covered: two" in r for r in verify.check(p)["reasons"])
    p = copy.deepcopy(PAIR)
    p.request = REQUEST.replace("90 mm", "90 cm")
    p.claims[-1]["text"] = "90 cm"
    assert any("disagree" in r for r in verify.check(p)["reasons"])


def test_only_a_request_for_something_missing_may_be_declined():
    p = copy.deepcopy(PAIR)
    p.shorthand = "cannot FORGE's parts include no arms"
    assert verify.check(p)["reasons"][0].startswith("decline")
    p = next(generate(s) for s in range(200) if generate(s).family == "cannot")
    assert verify.check(p)["ok"]
    p.shorthand = PAIR.shorthand
    assert not verify.check(p)["ok"]


def test_a_number_that_cant_be_measured_is_refused():
    p = copy.deepcopy(PAIR)
    p.claims[-1]["dim"] = "wingspan"
    assert any(r.startswith("not measured") for r in verify.check(p)["reasons"])


# ------------------------------------------------------------------------------------------ sentences that stand alone
ALU = PAIR.shorthand.replace("plate: plate petg", "plate: plate al6061")


@pytest.mark.parametrize("words,shorthand_,says", [
    (" It should all be 3D printable.", PAIR.shorthand, None),
    (" It should all be 3D printable.", ALU, "every made part is printed"),
    (" I want to 3D print every part I can't buy.", ALU, "every made part is printed"),
    (" No duty or load to check.", PAIR.shorthand, None),
    (" No duty or load to check.", "from robot_base", "no duty"),
    (" No motor needed.", PAIR.shorthand, "no motor"),
    (" No electronics, just the mechanics.", PAIR.shorthand, "no motor"),
    (" Direct drive, no gears.", PAIR.shorthand, None),
    (" Direct drive, no gears.", "from gear_reduction", "no gears"),
    (" Keep it simple.", PAIR.shorthand, None),
    (" Keep it simple.", "from gripper", "few parts"),
    (" As small as possible.", PAIR.shorthand, "can't be told"),
    (" The belt and pulleys come later, leave them out.", PAIR.shorthand, None),
    (" Thanks!", ALU, None)])
def test_a_sentence_about_the_whole_machine_must_be_so(words, shorthand_, says):
    out = verify.sentences(REQUEST + words, shorthand.read(shorthand_))
    assert (out == []) if says is None else any(x.startswith(says) for x in out), out


def test_such_a_sentence_refuses_the_pair():
    p = copy.deepcopy(PAIR)
    p.shorthand, p.request = ALU, REQUEST + " It should all be 3D printable."
    assert any(r.startswith("sentence: every made part is printed") for r in verify.check(p)["reasons"])


def test_the_factory_only_says_what_is_so():
    """Both sides read the shorthand by rules of their own; they must agree on every closing sentence the factory writes."""
    for seed in range(1_000_000, 1_002_000):
        p = generate(seed)
        try:
            spec = shorthand.read(p.shorthand)
        except shorthand.ShorthandError:
            continue
        assert verify.sentences(p.request, spec) == [], (seed, p.request)


def test_what_is_printed_is_what_forge_prints():
    from forge.systems.view import PRINTED
    assert set(verify.PRINTED) == set(PRINTED)
    assert not set(factory.METALS) & set(PRINTED)


def test_what_is_declined_is_really_missing():
    """No decline names hardware the library has."""
    have = {i.removeprefix("bearing_") for i in LIBRARY}
    assert not set(factory.BEARINGS_NOT) & have
    bores = {x.props["bore_diameter"] for i, x in LIBRARY.items() if i.startswith("bearing_")}
    assert not set(factory.BORES_NOT) & bores
    assert not any(m.replace(" ", "").lower() in i for m in factory.MOTORS_NOT for i in LIBRARY)


def test_no_words_give_a_decline_away():
    """A phrase that only declined requests use would teach the model to refuse whoever writes it. Parts FORGE lacks may; asides may not."""
    no = [generate(seed, "cannot").request.lower() for seed in range(1_000_000, 1_003_000)]
    yes = [p.request.lower() for p in map(generate, range(1_000_000, 1_003_000)) if p.family != "cannot"]
    asides = ["for a school project", "3d print", "aluminium", "for my workshop", "keep it simple", "up to you", "thanks", "belt", "spring", "hinge", "magnet", "servo", "lead screw",
              "chain drive", "electronics", "quick one", "science fair"]
    for words in asides:
        assert any(words in q for q in no) and any(words in q for q in yes), words
    assert not any("as small as" in q or "cheap" in q for q in no)


# ------------------------------------------------------------------------------------------ wrong first answers
def test_a_wrong_answer_comes_with_what_forge_itself_says():
    assert verify.judged(PAIR.shorthand) == ([], [])
    problems, advice = verify.judged(PAIR.shorthand.replace("\npass motor.shaft thru arm c=0.1", ""))
    assert len(problems) == 1 and "overlap" in problems[0] and advice
    problems, _ = verify.judged(PAIR.shorthand.replace("plate.bottom > motor.face\n", ""))
    assert problems and "motor" in problems[0]
    assert verify.judged(PAIR.shorthand.replace("motor.face", "motor.front"))[0]


def test_mistakes_change_the_answer_and_keep_the_right_one():
    import random

    from forge.ownmodel.mistakes import FROM, MISTAKES, TYPICAL, spoil
    seen = set()
    for seed in range(1_000_000, 1_004_000):
        p = generate(seed)
        made = spoil(p.shorthand, random.Random(seed))
        if p.family == "cannot":
            assert made is None
        elif made:
            assert made[0] != p.shorthand and made == spoil(p.shorthand, random.Random(seed))
            seen |= set(made[1])
    assert seen == set(MISTAKES) | set(TYPICAL) | set(FROM)


# ------------------------------------------------------------------------------------------ the command
def cheap() -> int:
    """The first of two seeds in a row that decline: nothing is built for them."""
    return next(s for s in range(5000) if generate(s).family == generate(s + 1).family == "cannot")


def test_a_run_goes_on_where_it_stopped(tmp_path, monkeypatch):
    a = cheap()
    verify.run(a, a + 2, 1, tmp_path, 60, quiet=True)
    f = tmp_path / f"pairs-{a}-{a + 2}.jsonl"
    whole = sorted(f.read_text().splitlines())
    assert [json.loads(x)["seed"] for x in whole] == [a, a + 1]
    f.write_text(whole[0] + "\n" + whole[1][:30])                   # stopped in the middle of a line
    assert verify.run(a, a + 2, 1, tmp_path, 60, quiet=True).total() == 1
    again = [json.loads(x) for x in f.read_text().splitlines()]
    drop = lambda r: {k: v for k, v in r.items() if k != "seconds"}      # noqa: E731
    assert [drop(r) for r in again] == [drop(json.loads(x)) for x in whole]
    assert verify.run(a, a + 2, 1, tmp_path, 60, quiet=True).total() == 0
    assert "2 accepted, 0 rejected" in verify.report(tmp_path)
    monkeypatch.setattr(verify, "version", lambda: "another")
    with pytest.raises(SystemExit):
        verify.run(a, a + 2, 1, tmp_path, 60, quiet=True)


def test_a_build_that_takes_too_long_is_ended(tmp_path):
    slow = next(s for s in range(500) if generate(s).family == "from_gears")
    verify.run(slow, slow + 1, 1, tmp_path, 0.2, quiet=True)
    row = json.loads((tmp_path / f"rejected-{slow}-{slow + 1}.jsonl").read_text())
    assert row["seed"] == slow and row["reasons"] == ["time limit: 0.2 s"]


# ------------------------------------------------------------------------------------------ data version 3: counts, free composition, names
def drawn(n: int = 3000, family: str | None = None) -> list[Pair]:
    return [p for p in (generate(s, family) for s in range(2_500_000, 2_500_000 + n)) if p.family != "cannot"]


def test_most_machines_are_grown_and_every_count_comes_up():
    pairs = drawn()
    assert sum(p.family == "grow" for p in pairs) / 3000 > 0.6
    seen: dict[str, set[int]] = {}
    for p in pairs:
        for word, n in re.findall(r"^([a-z_]+?)_\*(\d+): ", p.shorthand, re.M):
            seen.setdefault(word, set()).add(int(n))
    assert seen["leg"] == {3, 4, 5, 6, 7, 8}
    seen["posts"] = set().union(*(seen[w] for w in ("spacer", "standoff", "post", "pillar", "column")))
    seen["plates"] = set().union(*(seen.get(w, set()) for w in ("plate", "shelf", "tray", "deck", "tier")))
    for word in ("posts", "motor", "plates"):
        assert seen[word] >= set(range(2, 9)), (word, seen[word])


def test_a_part_is_called_what_the_request_calls_it():
    for p in drawn(600):
        for word in ("drum", "shelf", "spool", "turntable", "lever", "knob", "tray"):
            if re.search(rf"\b{word}\b", p.request.lower()) and not p.shorthand.startswith("from"):
                assert re.search(rf"^(\w+_)?{word}(_\*\d+)?: ", p.shorthand, re.M), (p.request, p.shorthand)


def test_renaming_changes_ids_and_nothing_else():
    was = "plate: plate petg length=10"
    assert factory._renamed(was, "plate", "shelf") == "shelf: plate petg length=10"
    assert factory._renamed("wheel: wheel petg width=3 hub_diameter=wheel.width", "wheel", "roller") == "roller: wheel petg width=3 hub_diameter=roller.width"
    assert factory._renamed("leg_*4: cylinder petg height=leg_1.diameter", "leg", "foot") == "foot_*4: cylinder petg height=foot_1.diameter"
    assert factory._renamed("bolt leg_*.top M3 thru plate into leg_*", "leg", "foot") == "bolt foot_*.top M3 thru plate into foot_*"
    assert factory._renamed("base.top > bracket.base_bottom", "base", "deck") == "deck.top > bracket.base_bottom"
    assert factory._renamed("name Plate with leg", "leg", "foot") == "name Plate with leg"
    assert factory._renamed("duty gear_drive pinion=pinion gear=gear", "gear", "big") == "duty gear_drive pinion=pinion gear=big"


def built(text: str) -> "verify.Solids":
    from forge.systems.build import assemble
    return verify.Solids(assemble(shorthand.read(text)))


def test_holes_along_the_edges_are_measured():
    s = built("plate: plate petg length=100 width=80 thickness=6 corner_hole_diameter=5 corner_hole_inset=10")
    here = dict(parts=["plate"], all=4)
    assert verify.measure(s, dict(kind="hole_inset", **here)) == pytest.approx([10.0] * 6)
    assert verify.measure(s, dict(kind="corner_holes", **here)) == [4.0] and verify.measure(s, dict(kind="corner_hole", **here)) == pytest.approx([5.0] * 4)
    with pytest.raises(verify.Wrong):
        verify.measure(s, dict(kind="corner_holes", parts=["plate"], all=6))
    s = built("plate: plate petg length=120 width=80 thickness=6 corner_holes=no pattern=grid grid_rows=2 grid_cols=3 grid_spacing_x=50 grid_spacing_y=60 pattern_hole_diameter=5")
    assert verify.measure(s, dict(kind="hole_rows", parts=["plate"], all=6)) == [2.0]
    assert verify.measure(s, dict(kind="hole_inset", parts=["plate"], all=6)) == pytest.approx([10.0] * 8)


def test_how_far_legs_stand_from_the_edges_is_measured():
    s = built("""plate: plate petg length=100 width=80 thickness=6 corner_holes=no
leg_*3: cylinder petg diameter=12 height=30
plate.bottom > leg_*.top at=plate.length/2-30,plate.width/2-8;30-plate.length/2,plate.width/2-8;0,8-plate.width/2
bolt leg_*.top M3 thru plate into leg_*""")
    here = dict(parts=["leg_1", "leg_2", "leg_3"], over="plate")
    assert verify.measure(s, dict(kind="in_rows", **here)) == [2.0]
    assert verify.measure(s, dict(kind="inset", **here)) == pytest.approx([8, 8, 8, 30, 30])      # 30 from the short edges: "8 from the edges" is refused
    with pytest.raises(verify.Wrong):
        verify.fact(s, {"fact": "in_rows", "parts": here["parts"], "on": "plate", "rows": 1})


def test_the_length_of_a_motors_shaft_is_measured():
    from forge.systems.build import assemble
    s = verify.Solids(assemble(shorthand.read("motor: @nema17 body_length=34 shaft_length=30\nplate: plate petg length=60 width=60 thickness=6 corner_holes=no\n"
                                              "plate.bottom > motor.face\npass motor.pilot thru plate c=0.3\nbolt motor.mount_* thru plate")))
    assert verify.size(s, "motor", "shaft_length") == pytest.approx(30) and verify.size(s, "motor", "body_length") == pytest.approx(34)


def test_a_size_that_stayed_at_the_usual_one_is_answered_like_own_py_does():
    request = "A 100 x 80 mm plate on four legs with a diameter of 14 mm."
    text = ("plate: plate petg length=100 width=80 thickness=6 corner_holes=no\nleg_*4: cylinder petg diameter=12 height=30\n"
            "plate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8\nbolt leg_*.top M3 thru plate into leg_*")
    problems, advice = verify.judged(text, request)
    assert problems == ['The request says "14 mm", but 4 × Leg: diameter is 12 mm.'] and advice == []
    assert verify.judged(text.replace("diameter=12", "diameter=14"), request) == ([], [])


def test_typical_mistakes_for_changes_to_an_example():
    import random

    from forge.ownmodel.mistakes import FROM, MISTAKES, TYPICAL, spoil
    seen = set()
    for seed in range(300):
        text = "from robot_base\ndeck: length=200 width=150\nwheel_l: diameter=100"
        made = spoil(text, random.Random(seed))
        assert made and made[0] != text and made[0].startswith("from robot_base")
        seen |= set(made[1])
    assert seen >= set(FROM) and seen <= set(FROM) | set(TYPICAL) | set(MISTAKES)


def test_an_arm_that_would_hit_something_when_it_turns_is_refused():
    p = copy.deepcopy(PAIR)
    p.facts.append({"fact": "swings", "part": "arm", "shaft": "motor"})
    assert verify.check(p)["ok"]
    for dy in (34, -34):                              # beside the arm as it is drawn, in its way as it turns
        s = built(p.shorthand + f"\nblock: box petg length=10 width=10 height=30\nplate.top > block.bottom dy={dy}")
        with pytest.raises(verify.Wrong, match="hits block"):
            verify.fact(s, p.facts[-1])
        assert not any(c["status"] == "fail" and c["id"] == "interference" for c in s.b.checks)


def test_the_spread_counts_what_is_there():
    from forge.ownmodel.spread import spread
    rows = [factory.generate(seed).to_json() for seed in range(2100000, 2100400)]
    lines = spread(rows)
    legs = next(ln for ln in lines if ln.startswith("legs")).split()[1:]
    assert len(legs) == 8 and legs[:2] == ["0", "0"] and all(int(n) > 0 for n in legs[2:])
    assert int(lines[-1].split("(")[1].split("%")[0]) >= 60                     # most pairs are put together freely
    one = {"family": "x", "claims": [], "facts": [{"fact": "on_shaft", "part": f"disc_{i}", "shaft": "rod"} for i in (1, 2, 3)],
           "shorthand": "plate: plate petg\nfoot_*5: cylinder petg\nrod: cylinder steel1018\ndisc_*3: cylinder petg"}
    lines = spread([one])
    assert next(ln for ln in lines if ln.startswith("legs")).split()[1:] == list("00001000")
    assert next(ln for ln in lines if ln.startswith("alike")).split()[4:] == list("00100000")
    assert "     1  one plate or none on legs" in lines and "     1  disc, drum or pulley" in lines


def test_a_motors_shaft_beside_another_shaft_is_not_called_a_shaft_of_that_length():
    """asked.py reads "a motor with a 22 mm shaft" as the other shaft when the machine has one, and the pair would be lost."""
    seen = 0
    for seed in range(2100000, 2101200):
        p = factory.generate(seed)
        said = [c for c in p.claims if c.get("dim") == "shaft_length"]
        if said and "bearing" in p.shorthand and not p.shorthand.startswith("from "):
            assert " of shaft" in p.request, p.request
            seen += 1
    assert seen > 10
