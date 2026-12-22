"""Lessons for what the model still gets wrong: every number is claimed and measured, seats and stacks are as deep and as high as they should be."""
import re
from collections import Counter

import pytest

from forge.ownmodel import daily, factory, verify
from forge.ownmodel.factory import Pair
from forge.ownmodel.gaps import ASIDE, FAMILIES, NOT_HERE, drawn, generate, set_aside
from forge.systems import own, shorthand
from forge.systems.graph import resolve

MANY = 5000


@pytest.fixture(scope="module")
def pairs():
    return [generate(seed) for seed in range(MANY)]


def _first(key, want=lambda p: True):
    return next(p for p in (generate(s, f"gap_{key}") for s in range(3000)) if want(p))


def test_a_seed_always_gives_the_same_pair():
    for seed in range(60):
        assert generate(seed).to_json() == generate(seed).to_json()
    assert not any(k.startswith("gap") for k in factory.FAMILIES)


def test_every_family_comes_up_and_a_quarter_are_declined(pairs):
    seen = Counter(p.family for p in pairs)
    assert set(seen) == set(FAMILIES) and all(k.startswith("gap_") for k in FAMILIES)
    assert 0.2 <= seen["gap_cannot"] / MANY <= 0.3


def test_every_answer_reads_and_fits(pairs):
    for p in pairs:
        spec = shorthand.read(p.shorthand)
        assert ("cannot" in spec) == (p.family == "gap_cannot"), p
        assert own.MIN_REQUEST <= len(own.clean(p.request)) <= own.MAX_REQUEST, p.request
        assert len(p.shorthand) <= 2100 and len(spec.get("parts", [])) <= 40, (p.family, len(p.shorthand))


def test_every_number_in_a_request_is_claimed(pairs):
    for p in pairs:
        if p.family != "gap_cannot":
            assert verify.said_values(p.request, p.claims) == [], (p.seed, p.request)
            assert verify.sentences(p.request, shorthand.read(p.shorthand)) == [], (p.seed, p.request)


def test_requests_read_well(pairs):
    for p in pairs:
        assert not re.search("[\ue000-\ue002{}\\[\\]|~]|None|  | ,| \\.", p.request), p.request
        assert not re.search(r"\ba (?!one|used|usb|uni|ute)[aeiou]|\ban [bcdfgjkpqtvwz]", p.request.lower()) or re.search(r"\ban? (led|lx|nema|rc|n20|mg90s|scara|xy)", p.request.lower()), p.request


def test_the_same_sentence_never_has_two_answers(pairs):
    """Nor one here and another in the everyday requests or the factory's."""
    seen = {}
    for p in [*pairs, *(daily.generate(s) for s in range(3000)), *(factory.generate(s) for s in range(2000))]:
        key = re.sub(r"[\s.!?,]+", " ", p.request.lower()).strip()
        assert seen.setdefault(key, p.shorthand) == p.shorthand, p.request


def test_sizes_set_aside(pairs):
    """Three sets of sizes are in no lesson, neither in its words nor in its answer."""
    for p in pairs:
        assert not set_aside(p), p.request
        numbers = {round(float(x) * k, 3) for x in re.findall(r"\d+(?:\.\d+)?", p.request) for k in (1, 10)}
        assert not any(set(group) <= numbers for group in ASIDE), p.request
    words = lambda text: Pair(0, "gap_posts", text, "cannot x", [], [], [])              # noqa: E731
    assert all(set_aside(words(" ".join(f"{x} mm" for x in group))) for group in ASIDE)
    assert all(set_aside(words(" ".join(f"{x / 10:g} cm" for x in group))) for group in ASIDE)
    assert not any(set_aside(words(" ".join(f"{x + 1} mm" for x in group))) for group in ASIDE)
    a, b = ASIDE[0]
    assert set_aside(Pair(0, "gap_posts", "a round post", f"post: cylinder petg diameter={a} height={b}", [], [], []))
    assert any(drawn(s)[1] for s in range(1000))                  # it does take some out


def test_posts_are_as_long_as_the_stated_gap(pairs):
    for p in pairs:
        if p.family == "gap_stack":
            gap = next(c["value"] for c in p.claims if c["kind"] == "between")
            spec = shorthand.read(p.shorthand)
            posts = [q for q in spec["parts"] if q.get("params", {}).get("base_shape") == "cylinder"]
            assert posts and posts[0]["params"]["height"] == gap, p.request


def test_changes_of_a_ready_machine_use_its_own_part_names(pairs):
    for p in pairs:
        if p.shorthand.startswith("from "):
            base = shorthand.read(p.shorthand.split("\n")[0])
            have = {q["id"] for q in base["parts"]}
            assert {q["id"] for q in shorthand.read(p.shorthand)["parts"]} == have, p.shorthand


def test_declines_give_the_missing_part_once():
    reasons = [what for what, _, _ in NOT_HERE]
    assert len(set(reasons)) == len(reasons)
    owner = {}
    for what, things, has in NOT_HERE:
        for x in things + has:
            assert owner.setdefault(x, what) == what, x


def test_the_fingers_of_a_gripper_reach_out_of_its_plates():
    """Wider plates alone would swallow them. The stock gripper: fingers of 80 mm reach 27 mm past plates of 90."""
    for seed in range(300):
        p = generate(seed, "gap_gripper")
        v = resolve(shorthand.read(p.shorthand)).values
        assert 27 + (v["finger_a"]["length"] - 80) - (v["back"]["width"] - 90) / 2 >= verify.REACH, (p.request, p.shorthand)


def test_rows_may_be_claimed_with_their_word():
    for text in ("2 rows", "two", "2"):
        claim = {"kind": "rows", "value": 2, "text": text, "at": [0, len(text)]}
        assert verify.said_values(text, [claim]) == []
        assert verify.said_values(text, [claim | {"value": 3}])


# ------------------------------------------------------------------------------------------ built
@pytest.mark.parametrize("key,kind", [("holes", "hole_count"), ("holes", "cols"), ("stack", "between"), ("apart", "pitch"), ("posts", "count"), ("total", "overall")])
def test_what_is_stated_is_measured_on_the_machine(key, kind):
    p = _first(key, lambda p: any(c["kind"] == kind for c in p.claims))
    out = verify.check(p)
    assert out["ok"], (p.request, out["reasons"])
    wrong = generate(p.seed, f"gap_{key}")
    next(c for c in wrong.claims if c["kind"] == kind)["value"] += 1
    assert not verify.check(wrong)["ok"]


def test_a_hole_too_many_or_in_another_place_is_refused():
    p = _first("holes", lambda p: "grid_rows=1" in p.shorthand and "corner_holes=no" in p.shorthand)
    p.claims = []
    p.request = "a plate with holes"
    assert verify.check(p)["ok"]
    good = p.shorthand
    p.shorthand = good.replace("corner_holes=no", "corner_holes=yes corner_hole_diameter=2")
    assert any("holes_at" in r for r in verify.check(p)["reasons"])


def test_a_seat_that_goes_right_through_is_refused():
    p = _first("seat_plate", lambda p: "thickness=bearing.width" in p.shorthand)
    assert verify.check(p)["ok"]
    p.shorthand = p.shorthand.replace(" depth=bearing.width-1 opening=bearing.outer_diameter-2.6", "")
    assert not verify.check(p)["ok"]


def test_a_gripper_whose_fingers_stay_between_its_plates_is_refused():
    def reasons(change):
        return verify.check(Pair(0, "gap_gripper", "a gripper", "from gripper" + change, [], [], []))["reasons"]
    assert reasons("") == []
    assert any(r.startswith("fingers: ") for r in reasons("\nback: width=160"))
    assert reasons("\nback: width=120\nfinger_a: length=back.width/2+35") == []


def test_a_screw_less_is_refused():
    p = _first("standoffs")
    p.facts = [x | {"n": x["n"] + 1} if x["fact"] == "screws" else x for x in p.facts]
    assert any("screws" in r for r in verify.check(p)["reasons"])


def test_run_takes_the_kind(tmp_path):
    seeds = [s for s in range(200) if generate(s).family == "gap_cannot"]
    first = next(s for s in seeds if s + 1 in seeds)
    assert verify.run(first, first + 2, 1, tmp_path, 60, quiet=True, kind="gap")["accepted"] == 2
    good, _ = verify.rows(tmp_path)
    assert {r["family"] for r in good} == {"gap_cannot"}
