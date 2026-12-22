"""What was asked next to what FORGE measured (forge/systems/asked.py). A wrong "matches" is the worst answer this can
give, so most of these requests are ones where a number is true of the wrong thing."""
import copy

import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge import worker
from forge.systems import asked, build_cache, examples, view
from forge.systems.asked import DIFFER, MATCH, SKIP

H = {"X-Forge-Client": "asked-tests-0001"}


def two_plates(gap=40, spacer_names="Standoff"):
    """Two 100 × 80 × 4 mm plates, `gap` apart on four Ø10 standoffs with eight M3 screws."""
    ids = [f"standoff_{i}" for i in range(1, 5)]
    at = [(40, 30), (-40, 30), (-40, -30), (40, -30)]
    plate = {"length": 100, "width": 80, "thickness": 4, "corner_holes": False}
    return {
        "kind": "system", "name": "Two plates", "ground": "lower",
        "parts": [{"id": "lower", "template": "mounting_plate", "name": "Lower plate", "material": "pla", "params": plate},
                  {"id": "upper", "template": "mounting_plate", "name": "Upper plate", "material": "pla", "params": dict(plate)},
                  *({"id": i, "template": "custom", "name": f"{spacer_names} {n}", "material": "pla",
                     "params": {"base_shape": "cylinder", "diameter": 10, "height": gap}} for n, i in enumerate(ids, 1))],
        "links": [],
        "mates": [*({"a": "lower.top", "b": f"{i}.bottom", "kind": "against", "dx": x, "dy": y} for i, (x, y) in zip(ids, at)),
                  {"a": "lower.top", "b": "upper.bottom", "kind": "against", "offset": gap}],
        "joints": [*({"kind": "bolt", "at": f"{i}.bottom", "size": "M3", "through": ["lower"], "into": i} for i in ids),
                   *({"kind": "bolt", "at": f"{i}.top", "size": "M3", "through": ["upper"], "into": i} for i in ids)],
    }


@pytest.fixture(scope="module")
def machines():
    kept = {}

    def get(name):
        if name not in kept:
            kept[name] = view._assemble(two_plates() if name == "plates" else getattr(examples, name)())
        return kept[name]
    return get


def rows(machine, request):
    return {r["quote"]: r for r in asked.compare(request, machine)}


def said(machine, request):
    return {q: (r["status"], r["measured"]) for q, r in rows(machine, request).items()}


# ------------------------------------------------------------------ the case this was made for
def test_the_gap_that_was_asked_for_is_compared_with_the_gap_that_was_built():
    """A real run asked for plates 35 mm apart, got 47, and every check let it pass."""
    built = view._assemble(two_plates(47))
    assert not [c for c in built.checks if c["status"] == "fail"]
    got = rows(built, "Two 100 × 80 mm plates held 35 mm apart by four standoffs.")
    r = got["35 mm apart"]
    assert (r["status"], r["asked"], r["measured"], r["basis"]) == (DIFFER, "35 mm", "47 mm", asked.MEASURED)
    assert got["100 × 80 mm"]["status"] == got["four standoffs"]["status"] == MATCH


def test_every_number_has_a_row_and_says_what_it_was_compared_with(machines):
    got = said(machines("plates"), "Two 100 × 80 mm plates held 40 mm apart by four standoffs, with eight M3 screws, for a phone 75 mm wide.")
    assert got == {"Two 100 × 80 mm plates": (MATCH, "2"), "100 × 80 mm": (MATCH, "100 × 80 mm"), "40 mm apart": (MATCH, "40 mm"),
                   "four standoffs": (MATCH, "4"), "eight M3 screws": (MATCH, "8 × M3"), "75 mm wide": (SKIP, None)}


# ------------------------------------------------------------------ what differs
@pytest.mark.parametrize("request_, quote, measured", [
    ("Two 100x80x5 plates", "100x80x5", "100 × 80 × 4 mm"),
    ("Two plates, 120 mm long and 80 mm wide", "120 mm long", "100 mm"),
    ("Two plates on three spacers", "three spacers", "4"),
    ("Two plates with M4 screws", "M4 screws", "8 × M3"),
    ("Leave 30 mm between the upper plate and the lower plate", "30 mm between", "40 mm"),
    ("The top plate is 90 mm long", "90 mm long", "100 mm"),
    ("four standoffs, 35 mm tall", "35 mm tall", "40 mm"),
    ("Two plates with a thickness of 1 cm", "1 cm", "4 mm"),
])
def test_a_number_that_was_not_built_is_shown_as_a_difference(machines, request_, quote, measured):
    assert said(machines("plates"), request_)[quote] == (DIFFER, measured)


# ------------------------------------------------------------------ never a verdict on a guess
@pytest.mark.parametrize("request_, quote", [
    ("Two plates at least 40 mm apart", "40 mm"),                         # a limit, and true: still not a size to compare
    ("Two plates no more than 80 mm wide", "80 mm wide"),
    ("The plates must not be 100 mm long", "100 mm long"),
    ("Plates between 80 and 100 mm long", "100 mm long"),
    ("Two plates with holes 60 mm apart", "60 mm apart"),                  # holes, not plates
    ("Two plates 44 mm apart", "44 mm apart"),                             # 44 is the distance between their middles
    ("Two plates 100 mm wide", "100 mm wide"),                             # the length is 100
    ("The front plate is 100 mm long", "100 mm long"),                     # no part is called front
    ("A box for a 100 mm long phone", "100 mm long"),
    ("A stand 100 mm long", "100 mm long"),                                # the whole thing, or its plate?
    ("Plates 1/4 inch thick", "1/4 inch"),
    ("A 100 mm plate", "100 mm"),                                          # which of its sizes?
    ("Two plates with a 4 mm hole", "4 mm"),                               # the plate is 4 mm thick
    ("Plates with a corner radius of 4 mm", "4 mm"),
    # found by a review on 2026-12-19: each of these said "differs"
    ("4 x 40 mm standoffs", "4 x 40 mm"),                                  # four of them, or 4 × 40?
    ("2 x 100 x 80 mm plates", "2 x 100 x 80 mm"),
    ("Plates 3 mm or thicker", "3 mm"),
    ("Plates 3 mm thick and up", "3 mm thick"),
    ("Plates 90 mm long or larger", "90 mm long"),
    ("Plates 120 mm long at the most", "120 mm long"),
    ("Plates limited to 120 mm long", "120 mm long"),
    ("6 standoffs or fewer", "6 standoffs"),
    ("Plates 110 mm ± 15 mm long", "110 mm ± 15 mm"),
    ("standoffs M3 x 40", "M3 x 40"),
    ("Plates 4 mm and 6 mm thick", "4 mm"), ("Plates 4 mm and 6 mm thick", "6 mm thick"),
    ("Two 100 mm long plates or two 120 mm long plates", "100 mm long"),
])
def test_a_number_that_could_mean_two_things_is_not_compared(machines, request_, quote):
    r = rows(machines("plates"), request_)[quote]
    assert r["status"] == SKIP and r["why"]


@pytest.mark.parametrize("request_, quote, want", [
    ("plate thickness: 4", "4", (MATCH, "4 mm")), ("standoff height 30.", "30", (DIFFER, "40 mm")),
    ("Plates with a length of 100, a width of 80", "100", (MATCH, "100 mm")), ("100-mm long plates", "100-mm long", (MATCH, "100 mm")),
    ("A 100 mm long, 80 mm wide plate", "100 mm long", (MATCH, "100 mm")),
])
def test_sizes_written_without_a_unit_or_with_a_hyphen(machines, request_, quote, want):
    assert said(machines("plates"), request_)[quote] == want


def test_the_robot_s_body_is_not_the_motor_s_and_an_acceleration_is_no_speed(machines):
    got = said(machines("robot_chassis"), "A robot with a 200 mm long body. It is accelerating at 0.5 m/s².")
    assert [v[0] for v in got.values()] == [SKIP, SKIP]
    assert said(machines("robot_chassis"), "a NEMA 17 motor with a 48 mm long body")["48 mm long"][0] == MATCH


def test_small_sizes_are_held_to_less_than_half_a_millimetre():
    spec = two_plates()
    for p in spec["parts"][:2]:
        p["params"]["thickness"] = 3.6
    assert said(view._assemble(spec), "Two plates 4 mm thick")["4 mm thick"] == (DIFFER, "3.6 mm")


def test_about_gives_three_per_cent_and_no_more(machines):
    got = said(machines("plates"), "The upper plate is about 98 mm long. The lower plate is about 95 mm long.")
    assert got["98 mm long"][0] == MATCH and got["95 mm long"][0] == DIFFER


def test_one_part_of_two_having_the_size_is_not_a_match(machines):
    spec = two_plates()
    spec["parts"][1]["params"]["thickness"] = 6
    r = rows(view._assemble(spec), "Two plates 4 mm thick")["4 mm thick"]
    assert r["status"] == SKIP and r["measured"] == "4 mm and 6 mm"


# ------------------------------------------------------------------ the three examples
def test_the_robot_base(machines):
    got = said(machines("robot_chassis"), "A two-wheel robot base with 90 mm wheels and 2 NEMA 17 motors, deck 170 x 120 mm and 5 mm thick, "
                                          "carrying 1 kg up a 10° ramp. It is 250 mm long.")
    assert got["two-wheel"] == (MATCH, "2") and got["90 mm"] == (MATCH, "90 mm") and got["170 x 120 mm"][0] == MATCH
    assert got["5 mm thick"] == (DIFFER, "6 mm") and got["1 kg"] == (MATCH, "1 kg") and got["10°"] == (DIFFER, "5°")
    assert got["250 mm long"][0] == SKIP and got["2 NEMA 17 motors"][0] == MATCH


def test_a_load_is_what_the_checks_used_and_says_so(machines):
    r = rows(machines("robot_chassis"), "a rover carrying 2 kg")["2 kg"]
    assert (r["status"], r["measured"], r["basis"]) == (DIFFER, "1 kg", asked.USED)


def test_the_gearbox(machines):
    got = said(machines("gear_reduction"), "A 3 : 1 gear reduction, with two 608 bearings and a NEMA 23 motor")
    assert got["3 : 1"][0] == DIFFER and got["3 : 1"][1].startswith("2.5 : 1")
    assert said(machines("gear_reduction"), "a pinion and one gear")["one gear"] == (MATCH, "1")
    assert got["two 608 bearings"][0] == DIFFER and got["NEMA 23"][0] == SKIP


# ------------------------------------------------------------------ it only looks
def test_it_changes_nothing_and_answers_the_same_twice(machines):
    built = machines("plates")
    before = copy.deepcopy(built.summary())
    q = "Two 100 × 80 mm plates 35 mm apart"
    assert asked.compare(q, built) == asked.compare(q, built)
    assert built.summary() == before


@pytest.mark.parametrize("text", ["", " ", "?", "mm", "5", "x x x 5 x", "½ × ¼", "İ 5 mm plate", "1" * 400 + " mm plate", "and " * 400, "5 x " * 400, "two " * 400,
                                  "a 5 mm, 6 mm, 7 mm, 8 mm", "each", "between 5 and", "M3", "Ø", "NEMA", "plate 5 mm apart between", "-5 mm plate", "two-"])
def test_odd_text_never_breaks_it(machines, text):
    out = asked.compare(text, machines("plates"))
    assert all(r["status"] in (MATCH, DIFFER, SKIP) for r in out)


def test_the_route():
    with TestClient(app) as c:
        r = c.post("/api/systems/asked", json={"spec": two_plates(), "request": "Two plates 35 mm apart"}, headers=H)
        assert r.status_code == 200 and r.json()["summary"] == {MATCH: 1, DIFFER: 1, SKIP: 0} and r.json()["left_out"] == 0
        assert c.post("/api/systems/asked", json={"spec": {"kind": "system"}, "request": "5 mm"}, headers=H).status_code == 422
        assert c.post("/api/systems/asked", json={"spec": two_plates(), "request": "x" * 2001}, headers=H).status_code == 422


def test_the_same_question_is_built_once_and_a_request_without_numbers_not_at_all(monkeypatch):
    """Everybody who opens a recorded run asks the same question, and a build takes seconds on the small server."""
    calls = []

    async def run(kind, *args, **_):
        calls.append((kind, args))
        return {"rows": [], "n": len(calls)}
    monkeypatch.setattr(build_cache, "_asked", type(build_cache._asked)())
    monkeypatch.setattr(worker.POOL, "run", run)
    with TestClient(app) as c:
        def ask(spec, text):
            return c.post("/api/systems/asked", json={"spec": spec, "request": text}, headers=H).json()["n"]
        assert [ask({"a": 1}, "5 mm"), ask({"a": 1}, "5 mm"), ask({"a": 1}, "6 mm"), ask({"a": True}, "5 mm"), ask({"a": 1}, "5 mm")] == [1, 1, 2, 3, 1]
        for k in range(build_cache.KEEP_ASKED + 3):
            ask({"a": k}, "7 mm")
    assert len(build_cache._asked) == build_cache.KEEP_ASKED
    monkeypatch.setattr(view, "_assemble", lambda raw: pytest.fail("built"))
    assert asked.asked_view({}, "a robot, please") == {"rows": [], "left_out": 0, "summary": {MATCH: 0, DIFFER: 0, SKIP: 0}}


def test_a_list_that_was_cut_says_how_much_is_missing(machines):
    out = asked._answer(asked.compare("a 5 mm plate, " * 60, machines("plates")))
    assert len(out["rows"]) == asked.MAX_ROWS and out["left_out"] == 20


# ------------------------------------------------------------------ what was asked for and is not there ("lacking")
def lacks(machine, request):
    return {r["what"]: r for r in asked.lacking(request, machine)}


def test_a_gripper_asked_for_at_the_end_of_an_arm_is_named_when_the_machine_has_none(machines):
    """The page said "two-joint: not compared" and never that there was no gripper (judge pass 3, 2026-12-21)."""
    got = lacks(machines("robot_chassis"), "A two-joint robot arm with a gripper at the end")
    assert list(got) == ["gripper"]
    assert (got["gripper"]["quote"], got["gripper"]["kind"], got["gripper"]["why"]) == ("a gripper", "absent", "This machine has no gripper.")
    # the machine that is a gripper has one, and the same words name nothing
    assert lacks(machines("gripper"), "A two-joint robot arm with a gripper at the end") == {}
    # an arm built from motors: the made machine "Plate with motors and arm" has its arm, and still no gripper
    arm = view._assemble(one_made("m2103816")["spec"])
    got = lacks(arm, "a robot arm with an arm and a gripper at the end")
    assert list(got) == ["gripper"]


def one_made(mid):
    import gzip
    import json
    from forge.systems import made
    return json.loads(gzip.decompress((made.HERE / f"{mid}.json.gz").read_bytes()))


def test_a_part_FORGE_has_none_of_is_named_with_what_it_lacks_in_FORGEs_own_words(machines):
    from forge.systems import kind
    got = lacks(machines("robot_chassis"), "a two-wheel robot base with 80 mm wheels and a camera, a battery and a drawer")
    assert list(got) == ["camera", "battery", "drawer"]
    assert {w: r["kind"] for w, r in got.items()} == {"camera": "unavailable", "battery": "unavailable", "drawer": "unavailable"}
    assert got["camera"]["why"] == asked.MISSING_WHY + kind.WHY["sensors"]
    assert got["battery"]["why"] == asked.MISSING_WHY + kind.WHY["electronics"]
    assert "wheel" not in got                                      # the machine has its wheels


def test_every_word_kind_py_lists_for_a_part_FORGE_has_none_of_is_named(machines):
    """Read from the code, not from a list of this module: each such word, asked for with "with a …", comes back as unavailable."""
    from forge.systems import kind
    built = machines("robot_chassis")
    words = sorted({p[0] for p, (what, key) in kind._phrases().items() if len(p) == 1 and what == "lacks" and key in kind.NEEDS and key in kind.WHY} - asked.LOOSE)
    assert len(words) > 40
    missed = [w for w in words if not any(r["kind"] == "unavailable" for r in asked.lacking(f"a base with a {w}", built))
              and not asked._present_words(built, asked.Machine(built)) & {asked.stem(w)}]
    assert missed == []


def test_nothing_is_named_that_the_request_does_not_say_the_machine_has(machines):
    chassis = machines("robot_chassis")
    for words in ("A robot base without a gripper.", "A robot base, no camera.", "A robot that does not need a camera or a gripper",
                  "a robot base that can pick up a cup", "something that can hold my camera", "A stand for a camera",
                  "a two-wheel robot base with 80 mm wheels that carries 1.5 kg up a 5° ramp", "a plate with four holes and a slot"):
        assert lacks(chassis, words) == {}, words
    assert list(lacks(chassis, "A NEMA 17 motor with an 18-tooth pinion")) == ["pinion"]       # the base has no gears at all
    assert lacks(machines("gear_reduction"), "A NEMA 17 motor with an 18-tooth pinion that drives a 64-tooth gear.") == {}
    assert lacks(machines("gripper"), "A two-finger gripper with 90 mm fingers that holds an object of 120 g.") == {}


def test_a_count_the_numbers_already_compare_is_not_named_twice(machines):
    chassis = machines("robot_chassis")
    said = asked.answer("A robot with four motors and a gripper", chassis)
    assert [r["what"] for r in said.get("missing", [])] == ["gripper"]
    assert any("four motors" in r["quote"] for r in said["rows"])


def test_the_answer_has_a_missing_list_only_when_something_is_missing_and_the_numbers_are_as_they_were(machines):
    chassis = machines("robot_chassis")
    plain = asked.answer("A two-wheel robot base with 90 mm wheels.", chassis)
    assert "missing" not in plain                                   # the kept files of /made have none either: a rebuilt one must equal its file
    lacking = asked.answer("A two-wheel robot base with 90 mm wheels and a gripper.", chassis)
    assert [r["what"] for r in lacking["missing"]] == ["gripper"]
    assert {k: v for k, v in lacking.items() if k != "missing"} == plain
    assert asked.answer("A robot base with a gripper", chassis)["rows"] == []           # no number in the request: no rows, and still the gripper
    assert asked.asked_view(examples.robot_chassis(), "A robot base with a camera")["missing"][0]["what"] == "camera"


def test_a_failing_machine_is_compared_with_the_request_when_it_is_built(machines):
    """The page asks for the comparison the moment a proposal is shown; for a machine with a failing check it had to build it all again."""
    spec = examples.robot_chassis()
    spec["duty"]["payload_kg"] = 30                                  # a load its motors can't drive
    out = view.build_view(spec, None, "A two-wheel robot base with 90 mm wheels and a gripper.")
    assert any(c["status"] == "fail" for c in out["checks"]) and out["asked"]["missing"][0]["what"] == "gripper"


# ------------------------------------------------------------------ what the machine is called ("misnamed")
def _arm(name: str) -> dict:
    from forge.systems import shorthand
    return shorthand.read(f"name {name}\n" + """base: plate petg length=140 width=80 thickness=6 corner_holes=no
leg_*4: cylinder petg diameter=12 height=60
motor: @nema17
arm: box petg length=140 width=20 height=10
base.bottom > leg_*.top corners=base.length/2-8,base.width/2-8
base.bottom > motor.face
motor.shaft > arm.bottom +base.thickness+4 dx=arm.length/2-10
bolt leg_*.top M3 thru base into leg_*
pass motor.pilot thru base c=0.3
bolt motor.mount_* thru base
pass motor.shaft thru arm c=0.1""")


def test_a_name_that_names_a_part_the_machine_does_not_have_is_said_with_what_the_machine_is():
    """The machine round six named "gripper" on 2026-12-21: a base on four legs, a motor and an arm."""
    assert asked.misnamed(_arm("gripper")) == {"said": "gripper", "lacks": [{"what": "gripper", "why": "This machine has no gripper."}],
                                               "is": "a motor turning an arm", "name": "Motor turning an arm"}
    for name, lacks in (("Two-finger gripper", ["finger", "gripper"]), ("Two-wheel robot base", ["wheel"]), ("Single-stage gear reduction", ["gear", "reduction"]),
                        ("Arm with a claw", ["claw"]), ("Shaft in ball bearings", ["bearing"]), ("Gearbox with an arm", ["gearbox"]), ("Geared arm", [])):
        got = asked.misnamed(_arm(name))
        assert [r["what"] for r in (got or {}).get("lacks", [])] == lacks, name
        assert got is None or (got["is"], got["name"]) == ("a motor turning an arm", "Motor turning an arm")
    gripper, chassis, gears = examples.gripper(), examples.robot_chassis(), examples.gear_reduction()
    assert [r["what"] for r in asked.misnamed(chassis | {"name": "Robot arm with a gripper"})["lacks"]] == ["gripper"]      # "arm" is not held against it
    assert asked.misnamed(chassis | {"name": "Robot arm with a gripper"})["name"] == "Two-wheel robot base"
    assert asked.misnamed(gears | {"name": "Wheeled gripper"}) == {"said": "Wheeled gripper", "lacks": [{"what": "gripper", "why": "This machine has no gripper."}],
                                                                   "is": "a gear reduction", "name": "Gear reduction"}
    assert asked.misnamed(gears | {"name": "Winch with a hinge"}) is None          # a shaft may be the drum and what turns may be the hinge: not sure, so not said
    assert asked.misnamed(gripper | {"name": "Wheeled gripper"}) is None           # "wheeled" is no word for a part: only a noun FORGE knows is held against a name


def test_a_name_that_holds_or_that_forge_cannot_judge_is_left_alone():
    for spec in (examples.gripper(), examples.robot_chassis(), examples.gear_reduction(), examples.motor_stand()):
        assert asked.misnamed(spec) is None, spec["name"]
    for name in ("Arm turned by a motor", "Motor with an arm on legs", "Swinging lever", "Desk helper", "Plate with round posts", "Upright plate on a base with a motor",
                 "Drum on a motor", "Model bridge", "Low stand for a screen or a laptop", "Arm for a gripper stand", "Gripper mount with an arm", "Arm to hold a gripper", "Thing"):
        assert asked.misnamed(_arm(name)) is None, name
    assert asked.misnamed(examples.robot_chassis() | {"name": ""}) is None
    assert asked.misnamed({"name": "gripper", "parts": "no"}) is None and asked.misnamed(None) is None          # what can't be read is not renamed

