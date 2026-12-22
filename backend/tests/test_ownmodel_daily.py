"""Everyday requests: the same sentence always gets the same machine, what can be made is never declined, and every number is claimed."""
import re
from collections import Counter

import pytest

from forge.materials import MATERIALS
from forge.ownmodel import factory, verify
from forge.ownmodel.daily import DESIGNS, MISSING, NO, SIZE_WORDS, SPOILERS, TALK, bare, families, generate
from forge.systems import own, shorthand

MANY = 6000


@pytest.fixture(scope="module")
def pairs():
    return [generate(seed) for seed in range(MANY)]


def test_a_seed_always_gives_the_same_pair_and_the_factory_is_untouched():
    for seed in range(60):
        assert generate(seed).to_json() == generate(seed).to_json()
    assert not any(k.startswith("daily") for k in factory.FAMILIES)


def test_every_family_comes_up_in_its_share(pairs):
    share, seen = families(), Counter(p.family for p in pairs)
    assert set(seen) == set(share) and all(k.startswith("daily_") for k in share)
    assert sum(share.values()) == pytest.approx(1)
    assert max(v for k, v in share.items() if k != "daily_cannot") <= 0.08
    assert 0.2 <= seen["daily_cannot"] / MANY <= 0.3


def test_every_answer_reads_and_fits(pairs):
    for p in pairs:
        spec = shorthand.read(p.shorthand)
        assert ("cannot" in spec) == (p.family == "daily_cannot"), p
        assert own.MIN_REQUEST <= len(own.clean(p.request)) <= own.MAX_REQUEST, p.request
        assert len(p.shorthand) <= 2100, (p.family, len(p.shorthand))
        if "cannot" not in spec:
            assert len(spec["parts"]) <= 40
            assert spec["name"]


def test_every_number_in_a_request_is_claimed_and_what_it_says_of_the_whole_is_so(pairs):
    for p in pairs:
        if p.family != "daily_cannot":
            assert verify.said_values(p.request, p.claims) == [], (p.seed, p.request)
            assert verify.sentences(p.request, shorthand.read(p.shorthand)) == [], (p.seed, p.request)


def test_requests_read_well(pairs):
    for p in pairs:
        assert not re.search("[\ue000-\ue002{}\\[\\]|~]|None|  | ,| \\.", p.request), p.request
        assert not re.search(r"\ba (?!one|used|usb|uni|ute)[aeiou]|\ban [bcdfgjkpqtvwz]", p.request.lower()) or re.search(r"\ban? (led|lx|nema|rc|scara|led|xy)", p.request.lower()), p.request


def test_the_same_sentence_never_has_two_answers(pairs):
    seen = {}
    for p in pairs:
        key = re.sub(r"[\s.!?,]+", " ", p.request.lower()).strip()
        assert seen.setdefault(key, p.shorthand) == p.shorthand, p.request


def _phrase(text):
    return re.sub(r"^(a|an|the|some) ", "", bare(text).lower())


def test_no_phrase_stands_for_two_things():
    owner = {}
    for d in DESIGNS:
        for x in {_phrase(x) for x in d.nouns + d.ways + d.wants}:
            assert owner.setdefault(x, d.key) == d.key, (x, owner[x], d.key)
    for reason, nouns, ways in MISSING:
        for x in {_phrase(x) for x in nouns + ways}:
            assert owner.setdefault(x, reason) == reason, (x, owner[x], reason)
    for x in TALK:
        assert owner.setdefault(_phrase(x), "talk") == "talk", x


def test_a_size_word_is_never_part_of_a_things_name():
    """ "a small table" is the table made smaller: were it a name of the table too, the same words would mean two sizes."""
    for d in DESIGNS:
        for x in d.nouns:
            assert bare(x).split()[0].lower() not in SIZE_WORDS, x


def test_declines_give_the_part_that_is_missing_in_the_factorys_words():
    theirs = {what for what, _ in factory.MISSING} | {what for what, _ in factory.SPOILERS}
    for what in {what for group in SPOILERS.values() for what, _ in group}:
        assert what in theirs or NO + what in {r for r, _, _ in MISSING}, what
    assert all(d.spoil in SPOILERS for d in DESIGNS)
    for reason, _, _ in MISSING:
        assert set(shorthand.read(reason)) == {"cannot"}


def test_small_and_big_and_stated_sizes_change_the_design_one_way():
    for d in DESIGNS:
        plain = Counter(generate(s, f"daily_{d.key}").shorthand for s in range(80) if not generate(s, f"daily_{d.key}").claims)
        assert plain, d.key
    table = {}
    for s in range(600):
        p = generate(s, "daily_table")
        for word in ("small", "tiny", "big"):
            if not p.claims and re.search(rf"\b{word}\b", p.request.lower()):
                table.setdefault(word, set()).add(re.search(r"top: plate petg length=(\S+)", p.shorthand)[1])
    assert table == {"small": {"120"}, "tiny": {"80"}, "big": {"240"}}


def test_every_material_is_one_forge_has(pairs):
    for p in pairs:
        for c in p.claims:
            if c["kind"] == "material":
                assert c["value"] in MATERIALS and c["parts"], p.request


# ------------------------------------------------------------------------------------------ built
def _first(key, want=lambda p: True):
    return next(p for p in (generate(s, f"daily_{key}") for s in range(3000)) if want(p))


@pytest.mark.parametrize("key,kind", [("table", "overall"), ("shelf", "count"), ("turntable", "size"), ("tubes", "hole_count")])
def test_what_is_stated_is_measured_on_the_machine(key, kind):
    p = _first(key, lambda p: any(c["kind"] == kind for c in p.claims))
    out = verify.check(p)
    assert out["ok"], (p.request, out["reasons"])
    bad = generate(p.seed, f"daily_{key}")
    c = next(c for c in bad.claims if c["kind"] == kind)
    c["value"] += 1
    assert not verify.check(bad)["ok"]


def test_a_machine_that_hangs_below_its_feet_is_refused():
    p = _first("turntable", lambda p: not p.claims)
    p.shorthand = p.shorthand.replace("height=55", "height=30")
    assert any("feet" in r for r in verify.check(p)["reasons"])


def test_a_decline_is_judged_as_one():
    p = _first("cannot")
    assert verify.check(p)["ok"]
    p.shorthand = "from robot_base"
    assert not verify.check(p)["ok"]


def test_run_takes_the_kind(tmp_path):
    seeds = [s for s in range(200) if generate(s).family == "daily_cannot"]
    first = next(s for s in seeds if s + 1 in seeds)
    tally = verify.run(first, first + 2, 1, tmp_path, 60, quiet=True, kind="daily")
    assert tally["accepted"] == 2
    good, _ = verify.rows(tmp_path)
    assert {r["family"] for r in good} == {"daily_cannot"}
    verify.export([tmp_path], tmp_path / "rows")
    assert len((tmp_path / "rows" / "first.jsonl").read_text().splitlines()) == 2
