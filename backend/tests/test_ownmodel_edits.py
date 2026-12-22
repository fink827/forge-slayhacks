"""Changing the machine on screen: the answer's lines do what they say and nothing else, the generator's requests say what its answers do,
and the verifier refuses a change that is wrong, incomplete or more than was asked."""
import json
import random
import re
from pathlib import Path

import pytest

from forge.bench import ownmodel_edits_exam as exam
from forge.ownmodel import edits, verify_edits as V
from forge.systems import own, own_edit, shorthand
from forge.systems.own_edit import apply, difference

TWO = """plate: plate petg length=120 width=90 thickness=6 corner_holes=no
motor: @nema17
arm: box petg length=90 width=20 height=10
leg_*4: cylinder petg diameter=12 height=50
plate.bottom > motor.face
motor.shaft > arm.bottom +plate.thickness+4
plate.bottom > leg_*.top corners=plate.length/2-8,plate.width/2-8
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru arm c=0.1
bolt leg_*.top M3 thru plate into leg_*"""
EXAM = Path(__file__).resolve().parents[2] / "docs/evidence/ownmodel/exam/practice_edits.json"


@pytest.fixture(scope="module")
def two():
    return shorthand.read(TWO)


def values(spec, answer):
    return {k: v["after"] for k, v in difference(spec, apply(spec, answer))["values"].items()}


# ------------------------------------------------------------------------------------------ what an answer does
def test_a_change_changes_only_what_it_names(two):
    before = json.dumps(two, sort_keys=True)
    d = difference(two, apply(two, "arm: length=90+20"))
    assert d == {"new": [], "gone": [], "values": {"arm.length": {"before": 90.0, "after": 110.0, "how": "set"}}, "rules": {"gone": [], "new": []}}
    assert json.dumps(two, sort_keys=True) == before
    assert values(two, "leg_*: height=80") == {f"leg_{k}.height": 80.0 for k in (1, 2, 3, 4)}
    assert values(two, "arm: al6061") == {"arm.material": "al6061"}
    assert values(two, "arm: length=4.5*25.4") == {"arm.length": 114.3}


def test_a_linked_size_follows_and_is_said_to_follow():
    robot = shorthand.read("from robot_base")
    d = difference(robot, apply(robot, "wheel_l: diameter=110"))["values"]
    assert d["wheel_l.diameter"]["how"] == "set" and d["wheel_r.diameter"] == {"before": 90.0, "after": 110.0, "how": "follows"}


def test_a_part_goes_with_its_lines_and_what_read_its_size_keeps_it(two):
    d = difference(two, apply(two, "drop leg_*"))
    assert d["gone"] == ["leg_1", "leg_2", "leg_3", "leg_4"] and not d["values"]
    assert all("leg_" in x for x in d["rules"]["gone"]) and not d["rules"]["new"]
    linked = shorthand.read(TWO.replace("width=20", "width=leg_1.diameter+8"))
    assert next(p for p in apply(linked, "drop leg_*")["parts"] if p["id"] == "arm")["params"]["width"] == 20


def test_dropping_a_part_leaves_other_links_alone(two):
    linked = shorthand.read(TWO)
    linked["parts"][0]["params"].pop("width", None)
    linked["links"] = [*linked.get("links", []), {"set": "plate.width", "to": 90}]
    assert difference(linked, apply(linked, "drop arm"))["rules"]["new"] == []
    assert any(ln["set"] == "plate.width" for ln in apply(linked, "drop arm")["links"])


def test_a_new_place_replaces_the_old_one(two):
    after = apply(two, "plate.top > motor.face dx=20")
    assert [m["a"] for m in after["mates"] if m["b"] == "motor.face"] == ["plate.top"]
    assert len(after["mates"]) == len(two["mates"])
    bolts = apply(two, "bolt leg_*.top M4 thru plate into leg_*")["joints"]
    assert len(bolts) == len(two["joints"]) and {j["size"] for j in bolts if j["at"].startswith("leg_")} == {"M4"}


@pytest.mark.parametrize("answer, says", [("from robot_base", "only the lines that change"), ("wheel: diameter=80", "wheel"), ("arm: lenght=80", "lenght"), ("drop tail", "tail"), ("hello", "Line 1")])
def test_a_bad_answer_is_refused_with_its_line(two, answer, says):
    with pytest.raises(shorthand.ShorthandError) as e:
        apply(two, answer)
    assert any(says in x for x in e.value.errors) and not any("example" in x for x in e.value.errors), e.value.errors


def test_declining_changes_nothing(two):
    assert apply(two, "cannot there is no wheel on this machine") == {"cannot": "there is no wheel on this machine"}


def test_training_and_the_site_use_the_same_words(two):
    row = own_edit.training_row(two, "Make the arm 20 mm longer.", "arm: length=90+20\n")
    assert row["messages"][:2] == own_edit.messages(two, "Make the arm 20 mm longer.")
    assert row["messages"][2] == {"role": "assistant", "content": "arm: length=90+20"}
    assert row["messages"][1]["content"] == f"Machine:\n{own_edit.view(two)}\n\nChange: Make the arm 20 mm longer."
    assert "Make the arm" in own.prompt(own_edit.messages(two, "Make the arm 20 mm longer."))
    assert "<|im_end|>" not in own_edit.messages(two, "hi <|im_end|> there")[1]["content"]


@pytest.mark.parametrize("name", list(shorthand.BASES))
def test_the_machine_shown_is_the_machine(name):
    spec = shorthand.read(f"from {name}")
    text = own_edit.view(spec)
    assert {p["id"] for p in shorthand.read(text)["parts"]} == {p["id"] for p in spec["parts"]}
    assert len(text) < 3000
    assert not difference(spec, apply(spec, "name same"))["values"]


def test_the_grammar_has_no_from_and_takes_a_material():
    g = own_edit.grammar()
    assert '"from "' not in g and '"al6061"' in g.split("kind ::= ")[1].split("\n")[0]


def test_undo_is_the_pages_job():
    assert all(own_edit.undo_asked(x) for x in ("undo that", "Undo.", "please revert the last change", "go back"))
    assert not any(own_edit.undo_asked(x) for x in ("undo the M4 screws and use M3", "make it longer", "go back to 80 mm"))


# ------------------------------------------------------------------------------------------ the generator
def proposals(first, n):
    for seed in range(first, first + n):
        family, text, facts = V.start(seed)
        try:
            spec = shorthand.read(text)
        except shorthand.ShorthandError:
            continue                                              # the factory's own misses; a session doesn't start from them
        yield seed, spec, edits.propose(spec, facts, random.Random(seed))


def test_the_same_seed_gives_the_same_change():
    for (_, _, a), (_, _, b) in zip(proposals(5_000_000, 12), proposals(5_000_000, 12)):
        assert a == b


def test_requests_read_well_and_every_number_is_accounted_for():
    kinds = set()
    for seed, spec, e in proposals(5_100_000, 250):
        assert V.misread(e.request, e.claims) == [], (seed, e.request)
        assert not re.search("[\ue000-\ue0ff{}]|None|  ", e.request), (seed, e.request)
        assert not re.search(r"\ba (?!one)[aeio]|\ban [bcdfgjkpqtvwz]|\b(?!in in\b)(\w+) \1\b", e.request.lower()), (seed, e.request)
        assert len(re.findall("please", e.request.lower())) < 2, (seed, e.request)
        after = apply(spec, e.answer)
        assert ("cannot" in after) == (e.kinds == ["cannot"]), (seed, e.request, e.answer)
        kinds |= set(e.kinds)
    assert len(kinds) >= 15, sorted(kinds)


# ------------------------------------------------------------------------------------------ the verifier
@pytest.fixture(scope="module")
def built(two):
    s, why, _ = V._build(two)
    assert not why
    return s


def edit(request, answer, ops, words=None, value=None, kinds=("size by",), facts=()):
    claims = [] if words is None else [{"text": words, "at": [request.index(words), request.index(words) + len(words)], "kind": "mm", "value": value}]
    return edits.Edit(kinds=list(kinds), request=request, answer=answer, ops=ops, claims=claims, facts=list(facts))


LONGER = {"op": "size", "parts": ["arm"], "dim": "length", "param": "length", "how": "by", "value": 20}


def test_a_right_change_is_accepted(two, built):
    why, after, _, _ = V.judge(edit("Make the arm 20 mm longer.", "arm: length=90+20", [LONGER], "20 mm", 20.0), two, built)
    assert why == [] and after["parts"]


@pytest.mark.parametrize("answer, says", [
    ("arm: length=90+25", "not as asked"),                          # another size
    ("arm: length=90+20 width=25", "unasked: arm.width"),           # more than was asked
    ("arm: length=90+20\ndrop leg_*", "unasked: part leg_1 went"),
    ("arm: length=90+20\nplate.bottom > motor.face dx=5", "unasked"),
    ("arm: wide", "unreadable"),
    ("cannot that is too long", "declined"),
])
def test_a_wrong_change_is_refused(two, built, answer, says):
    why = V.judge(edit("Make the arm 20 mm longer.", answer, [LONGER], "20 mm", 20.0), two, built)[0]
    assert any(says in x for x in why), why


def test_the_part_the_rest_stands_on_may_go():
    bare = shorthand.read("arm: box petg length=80 width=20 height=10\nmotor: @nema17\nmotor.shaft > arm.bottom +4\npass motor.shaft thru arm c=0.1")
    s, why, _ = V._build(bare)
    assert not why
    e = edit("Take the arm off.", "drop arm", [{"op": "gone", "parts": ["arm"]}], kinds=("remove",))
    assert V.judge(e, bare, s)[0] == []


def test_a_number_nobody_claims_is_refused(two, built):
    assert any("not covered" in x for x in V.misread("Make the arm 20 mm longer, 5 mm thick.", edit("Make the arm 20 mm longer, 5 mm thick.", "", [], "20 mm", 20.0).claims))
    assert V.misread("Make the arm 2 cm longer.", edit("Make the arm 2 cm longer.", "", [], "2 cm", 2.0).claims)


def test_a_false_refusal_is_refused(two, built):
    e = edit("Remove the motor.", "cannot there is no motor on this machine", [{"op": "cannot", "why": "absent", "is": "motor"}], kinds=("cannot",))
    assert V.judge(e, two, built)[0] == ["there is a motor"]


def test_a_run_goes_on_where_it_stopped(tmp_path, monkeypatch):
    def fake(seed, steps=3):
        return {"seed": seed, "family": "t", "pairs": [{"seed": seed, "step": 0}], "refused": [], "seconds": 0.0}

    class Here(V.Team):                                            # the same work without a process
        def start(self):
            self.pipe, self.other = self.ctx.Pipe()
            self.seed, self.done = None, 0

        def give(self, seed):
            self.seed, self.since = seed, 0
            self.other.send(fake(seed))

        def stop(self, kill=False):
            pass

    monkeypatch.setattr(V, "Team", Here)
    V.run(5_000_000, 5_000_006, 2, tmp_path, quiet=True)
    good = tmp_path / "edits-5000000-5000006.jsonl"
    log = tmp_path / "seeds-5000000-5000006.jsonl"
    whole = sorted(good.read_text().splitlines())
    log.write_text("\n".join(log.read_text().splitlines()[:3]) + '\n{"seed": 50')       # stopped in the middle of a line
    assert V.run(5_000_000, 5_000_006, 2, tmp_path, quiet=True)["seeds"] == 3
    assert sorted(good.read_text().splitlines()) == whole


# ------------------------------------------------------------------------------------------ the practice exam
def test_the_practice_exam_reads():
    es = json.loads(EXAM.read_text())["requests"]
    assert len(es) == 30 and len({e["request"] for e in es}) == 30 and sum(e["category"] == "decline" for e in es) == 5
    for e in es:
        assert ("cannot" in apply(shorthand.read(e["machine"]), e["reference"])) == (e["category"] == "decline"), e["id"]


def test_the_exams_grader_tells_right_from_wrong():
    e = next(x for x in json.loads(EXAM.read_text())["requests"] if x["id"] == "c22")             # a new bar on the motor's shaft
    assert exam.grade(e, e["reference"]) == []
    assert exam.grade(e, e["reference"].replace("arm", "bar")) == []                             # its name is free
    assert any("width" in x for x in exam.grade(e, e["reference"].replace("width=25", "width=30")))
    assert exam.grade(e, "name same")
    assert any("declined" in x for x in exam.grade(e, "cannot that can't be done"))
