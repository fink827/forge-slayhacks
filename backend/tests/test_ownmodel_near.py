"""Near-miss lessons (ownmodel/near.py): every refusal is past a limit that FORGE's own code has, and every mirror is a machine
that builds, passes its checks and is the kind that was asked for."""
import random
import re
from collections import Counter

import pytest
from pydantic import ValidationError

from forge.ownmodel import daily, factory, gaps, near, verify
from forge.ownmodel.daily import Make
from forge.ownmodel.factory import Pair, Work
from forge.ownmodel.near import DECLINED, FAMILIES, generate
from forge.ownmodel.words import Voice
from forge.systems import kind, own, shorthand
from forge.systems.library import LIBRARY
from forge.systems.spec import DriveSpec, DutySpec, GearDutySpec, GripperDutySpec
from forge.templates import TEMPLATES

MANY = 4000


@pytest.fixture(scope="module")
def pairs():
    return [generate(seed) for seed in range(MANY)]


def _first(key, want=lambda p: True):
    return next(p for p in (generate(s, f"gap_near_{key}") for s in range(3000)) if want(p))


@pytest.fixture(scope="module")
def unslipped():
    """The same lessons without spelling slips ("telve wheels", "gear stagaes"), for the tests that read what a request asks for."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(Voice, "slip", lambda self, text: text)
        return [generate(seed) for seed in range(MANY)]


def _number(text: str) -> list[int]:
    """The whole numbers of a request, written in digits or in words."""
    words = {w: n for n, w in near.NUMBER.items()}
    return [int(x) if x.isdigit() else words[x] for x in re.findall(r"\d+|twenty-four|" + "|".join(sorted(words, key=len, reverse=True)), text.lower()) if x.isdigit() or x in words]


# ------------------------------------------------------------------------------------------ the pairs
def test_a_seed_always_gives_the_same_pair():
    for seed in range(60):
        assert generate(seed).to_json() == generate(seed).to_json()
    assert all(k.startswith("gap_near_") for k in FAMILIES)
    assert not set(FAMILIES) & (set(gaps.FAMILIES) | set(factory.FAMILIES) | set(daily.families()))


def test_every_family_comes_up_and_every_refusal_has_its_mirror(pairs):
    seen = Counter(p.family for p in pairs)
    assert set(seen) == set(FAMILIES)
    assert all(k.endswith("_no") and k.removesuffix("_no") in FAMILIES for k in DECLINED)
    assert 0.35 <= sum(seen[k] for k in DECLINED) / MANY <= 0.5              # more mirrors than refusals


def test_verify_knows_which_families_decline():
    assert {k for k in verify.DECLINED if k.startswith("gap_near_")} == set(DECLINED)


def test_every_answer_reads_and_fits(pairs):
    for p in pairs:
        spec = shorthand.read(p.shorthand)
        assert ("cannot" in spec) == (p.family in DECLINED), p
        assert own.MIN_REQUEST <= len(own.clean(p.request)) <= own.MAX_REQUEST, p.request
        assert len(p.request) >= 8 and len(p.shorthand) <= 2100 and len(spec.get("parts", [])) <= 40, (p.family, len(p.shorthand))
        assert (p.claims == [] and p.facts == []) or p.family not in DECLINED


def test_every_number_in_a_request_is_claimed(pairs):
    for p in pairs:
        if p.family not in DECLINED:
            assert verify.said_values(p.request, p.claims) == [], (p.seed, p.request)
            assert verify.sentences(p.request, shorthand.read(p.shorthand)) == [], (p.seed, p.request)


def test_requests_read_well(pairs):
    for p in pairs:
        assert not re.search("[\ue000-\ue002{}\\[\\]|~]|None|  | ,| \\.", p.request), p.request
        assert not re.search(r"\ba (?!one|used|usb|uni|ute)[aeiou]|\ban [bcdfgjkpqtvwz]", p.request.lower()) or re.search(r"\ban? (led|lx|nema|rc|n20|mg90s|scara|xy)", p.request.lower()), p.request
        assert not re.search(r"\ba (8|11|18)\b|\ban (?!8|11|18)\d", p.request), p.request


def test_the_same_sentence_never_has_two_answers(pairs):
    """Nor one here and another in the everyday requests, the gap lessons or the factory's."""
    seen = {}
    for p in [*pairs, *(daily.generate(s) for s in range(3000)), *(gaps.generate(s) for s in range(3000)), *(factory.generate(s) for s in range(2000))]:
        key = re.sub(r"[\s.!?,]+", " ", p.request.lower()).strip()
        assert seen.setdefault(key, p.shorthand) == p.shorthand, p.request


def test_no_lesson_has_the_sizes_set_aside(pairs):
    assert not any(gaps.set_aside(p) for p in pairs)


# ------------------------------------------------------------------------------------------ the limits are the code's own
def test_the_limits_are_read_from_the_duties_and_the_gear():
    drives = [DriveSpec(motor=f"motor_{i}", wheel=f"wheel_{i}") for i in range(1, near.WHEELS + 2)]
    DutySpec(drives=drives[:near.WHEELS], payload_kg=near.CARRIES, slope_deg=near.CLIMBS, speed_m_s=near.DRIVES)
    for more in ({"drives": drives}, {"payload_kg": near.CARRIES + 1}, {"slope_deg": near.CLIMBS + 1}, {"speed_m_s": near.DRIVES + 1}):
        with pytest.raises(ValidationError):
            DutySpec(**({"drives": drives[:2]} | more))
    grip = dict(kind="gripper", motor="motor", drive_gear="gear_a", driven_gear="gear_b", finger_a="finger_a", finger_b="finger_b")
    GripperDutySpec(**grip, open_deg=near.OPENS, payload_kg=near.HOLDS)
    assert near.FINGERS == 2 and not any(k.startswith("finger") and k not in ("finger_a", "finger_b") for k in GripperDutySpec.model_fields)
    for more in ({"open_deg": near.OPENS + 1}, {"payload_kg": near.HOLDS + 1}):
        with pytest.raises(ValidationError):
            GripperDutySpec(**grip, **more)
    gear = dict(kind="gear_drive", motor="motor", pinion="pinion", gear="gear")
    GearDutySpec(**gear, load_torque_ncm=near.TORQUE * 100)
    with pytest.raises(ValidationError):
        GearDutySpec(**gear, load_torque_ncm=near.TORQUE * 100 + 1)
    assert sum("gear" in k or k == "pinion" for k in GearDutySpec.model_fields) == 2          # one pair
    teeth = next(p for p in TEMPLATES["spur_gear"].params if p.name == "teeth")
    assert near.RATIO == teeth.max / teeth.min == 25
    with pytest.raises(ValueError):
        teeth.coerce(teeth.max + 1)


def test_the_reasons_state_those_limits():
    assert near.WHEELS_NO == "cannot FORGE's robot bases have at most 8 driven wheels"
    assert near.FINGERS_NO == "cannot FORGE's grippers have two fingers"
    assert near.GEARS_NO == "cannot FORGE's gearboxes have one pair of gears, at most 25:1"
    assert (near.HEAVY, near.STEEP, near.FAST) == ("cannot FORGE's robot bases carry at most 100 kg", "cannot FORGE's robot bases climb at most 45 degrees", "cannot FORGE's robot bases drive at most 10 m/s")
    assert (near.GRIP_HEAVY, near.GRIP_WIDE, near.STRONG) == ("cannot FORGE's grippers hold at most 100 kg", "cannot FORGE's grippers open at most 120 degrees", "cannot FORGE's gearboxes deliver at most 1000 Nm")


def test_a_base_with_more_drives_than_the_duty_takes_cannot_be_written():
    eight = _first("wheels", lambda p: "wheel_*8" in p.shorthand).shorthand
    assert len(shorthand.read(eight)["duty"]["drives"]) == 8
    w = Work(random.Random(0))
    near._driven(10)(Make(w, {"made": []}, near.EIGHT.own, ()))                # the same base with ten: every line as for eight
    ten = w.text()
    with pytest.raises(shorthand.ShorthandError, match="drives: List should have at most 8 items"):
        shorthand.read(ten)


def test_what_is_refused_is_past_the_limit(unslipped):
    """And what a mirror asks for is within it."""
    for p in unslipped:
        n, text = _number(p.request), p.request.lower()
        if p.family == "gap_near_wheels_no":
            assert p.shorthand == near.WHEELS_NO and (max(n) > near.WHEELS or "each side" in text and max(n) > near.WHEELS / 2), p.request
        elif p.family == "gap_near_fingers_no":
            assert p.shorthand == near.FINGERS_NO and any(3 <= x <= 6 for x in n), p.request
        elif p.family == "gap_near_gears_no":
            assert p.shorthand == near.GEARS_NO and (max(n, default=0) > near.RATIO or re.search(r"stage|pairs|double|triple|compound|times in a row", text)), p.request
        elif p.family == "gap_near_duty_no":
            limit = {near.HEAVY: near.CARRIES, near.GRIP_HEAVY: near.HOLDS, near.STEEP: near.CLIMBS, near.GRIP_WIDE: near.OPENS, near.STRONG: near.TORQUE,
                     near.FAST: near.DRIVES * (3.6 if "km/h" in text else 1)}[p.shorthand]
            assert max(n) > limit, p.request
        elif p.family == "gap_near_wheels":
            assert len(shorthand.read(p.shorthand)["duty"]["drives"]) in (4, 6, 8)
        elif p.family == "gap_near_duty":
            duty = shorthand.read(p.shorthand)["duty"]
            assert duty["payload_kg"] <= near.CARRIES and duty.get("slope_deg", 0) <= near.CLIMBS, p.request


def test_a_missing_part_is_one_the_other_lessons_also_call_missing():
    """Mecanum and omni wheels are new here: FORGE's one wheel is a plain disc on a hub, and nothing in its library rolls sideways."""
    known = {x[0].removeprefix(daily.NO) for x in daily.MISSING} | {x for ways in daily.SPOILERS.values() for x, _ in ways} | {x for x, _ in factory.MISSING} | {x for x, _ in factory.SPOILERS} | {x for x, _, _ in gaps.NOT_HERE}
    mine = {what for _, missing in near.MOTION_NO for what, _ in missing}
    assert mine - known == {"mecanum or omni wheels"}
    assert not any(re.search("mecanum|omni", f"{i} {x.name}", re.I) for i, x in LIBRARY.items()) and not any(re.search("mecanum|omni|roller", t) for t in TEMPLATES)
    assert not any(re.search("mecanum|omni|roller", p.name) for p in TEMPLATES["wheel"].params)


def test_no_words_are_both_a_refusal_and_a_mirror():
    no = {post for _, missing in near.MOTION_NO for _, ways in missing for post, _ in ways}
    yes = {post for _, ways in near.MOTION for post, _ in ways}
    assert not no & yes
    for keys, _ in [*near.MOTION_NO, *near.MOTION]:
        assert set(keys) <= set(near.D), keys


def test_a_refusal_names_one_missing_part(pairs):
    reasons = Counter(p.shorthand for p in pairs if p.family == "gap_near_motion_no")
    assert all(r.startswith(daily.NO) for r in reasons) and len(reasons) >= 12


@pytest.mark.parametrize("which", ["pairs", "unslipped"])
def test_the_page_never_calls_a_mirror_another_kind_of_machine(which, request):
    """kind.py reads the request and the machine by its parts: an arm asked for with five joints has five, a base with eight wheels eight.
    Read with spelling slips ("3D printted wheeled robot" names no three wheels) and without them."""
    pairs = request.getfixturevalue(which)
    said = Counter()
    for p in pairs:
        if p.family not in DECLINED:
            found = kind.compare(p.request, shorthand.read(p.shorthand))
            assert found["answer"] != kind.NO, (p.request, found)
            said[found["answer"]] += 1
            if p.family == "gap_near_joints":
                n = next(c["value"] for c in p.claims if c["kind"] == "count")
                assert kind.Machine(shorthand.read(p.shorthand)).joints == n, p.request
    assert said[kind.YES] > 0.8 * sum(said.values()), said


def test_the_page_believes_every_refusal_and_none_of_them_for_a_mirror(unslipped):
    """kind.refusal is what the page does with a model's `cannot`: a reason it doesn't believe is sent back with "Write the machine"."""
    reasons = sorted({p.shorthand.removeprefix("cannot ") for p in unslipped if p.family in DECLINED})
    limits = [r for r in reasons if "include no" not in r]
    assert len(limits) == 9 and len(reasons) > 20
    for p in unslipped:
        if p.family in DECLINED:
            assert kind.refusal(p.request, p.shorthand.removeprefix("cannot "))["holds"], (p.request, p.shorthand)
        else:
            assert not [r for r in limits if kind.refusal(p.request, r)["holds"]], p.request


def test_the_page_believes_a_refusal_at_a_limit_and_never_for_a_mirror(unslipped):
    """kind.refusal() takes the reason a lesson gives at one of FORGE's limits as checked (the page then says FORGE can't, not that the
    model turned it down), and none of those reasons for a mirror's request, which FORGE does build."""
    limits = (near.WHEELS_NO, near.FINGERS_NO, near.GEARS_NO, near.HEAVY, daily.NO + "mecanum or omni wheels")
    held = Counter()
    for p in unslipped:
        if p.family in DECLINED and p.shorthand.startswith(limits):
            assert kind.refusal(p.request, p.shorthand.removeprefix("cannot "))["holds"], (p.request, p.shorthand)
            held[p.shorthand] += 1
        elif p.family not in DECLINED:
            for reason in limits:
                assert not kind.refusal(p.request, reason.removeprefix("cannot "))["holds"], (p.request, reason)
    assert set(held) == set(limits) and min(held.values()) >= 20, held


def test_no_reason_of_the_lessons_is_believed_for_a_request_forge_makes(unslipped, monkeypatch):
    """Before 2026-12-20 the page would have believed 4683 pairs of a makeable request and a lesson's reason, out of 6248 requests and 91
    reasons ("no sensors" for a stand that holds a camera, "no NEMA 8 motors" for an 8 mm plate). Counted again here on a smaller set."""
    monkeypatch.setattr(Voice, "slip", lambda self, text: text)             # read without spelling slips, as the other tests of what a request asks for
    others = [g(s) for g in (gaps.generate, daily.generate) for s in range(600)]
    reasons = sorted({p.shorthand.removeprefix("cannot ") for p in [*unslipped, *others] if p.shorthand.startswith("cannot ")})
    made = [p.request for p in [*unslipped[:1200], *others] if not p.shorthand.startswith("cannot ")]
    assert len(reasons) > 60 and len(made) > 1000
    believed = [(q, r) for q in made for r in reasons if kind.refusal(q, r)["holds"]]
    assert not believed, believed[:5]


# ------------------------------------------------------------------------------------------ built
@pytest.mark.parametrize("key,want", [("wheels", "wheel_*8"), ("joints", "motor_6"), ("duty", "payload_kg=5"), ("fingers", "finger_a"), ("motion", "elbow_motor")])
def test_a_mirror_builds_and_passes_every_check(key, want):
    p = _first(key, lambda p: want in p.shorthand)
    out = verify.check(p)
    assert out["ok"], (p.request, out["reasons"])
    counted = [c for c in p.claims if c["kind"] == "count"]
    if counted:
        wrong = generate(p.seed, p.family)
        next(c for c in wrong.claims if c["kind"] == "count")["value"] += 1
        assert not verify.check(wrong)["ok"]


def test_a_larger_ratio_is_no_mirror_because_the_stock_gearbox_fails_its_stress_check():
    out = verify.check(Pair(0, "gap_near_gears", "a gearbox", "from gear_reduction\ngear: teeth=108\nback: length=pinion.module*(pinion.teeth+gear.teeth+2)+30 width=max(84,gear.module*(gear.teeth+2)+6)", [], [], []))
    assert not out["ok"] and any("shaft_stress" in r for r in out["reasons"]), out["reasons"]


def test_run_takes_the_kind(tmp_path):
    seeds = [s for s in range(200) if generate(s).family in DECLINED]
    first = next(s for s in seeds if s + 1 in seeds)
    assert verify.run(first, first + 2, 1, tmp_path, 60, quiet=True, kind="near")["accepted"] == 2
    good, _ = verify.rows(tmp_path)
    assert {r["family"] for r in good} <= set(DECLINED)
