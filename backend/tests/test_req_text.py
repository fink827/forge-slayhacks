"""Requirements stated in a sentence, read by rules (forge/req_text.py; no AI).

The corpus below was written and committed before the parser. Three promises are tested: what is
read is read exactly; what is not read is listed back, never dropped; and a request to change the
part is not taken for a requirement (or the other way round)."""
import pytest

from forge.ai import RuleInterpreter
from forge.req_text import is_requirement, merge, parse
from forge.requirements import validate
from forge.spec import default_spec

LB = 0.45359237  # kg, exact by definition
OZ = 28.349523125  # g


def load(kg=None, n=None, sf=2.0, d=None):
    out = {"load_kg": kg} if kg is not None else {"force_n": n}
    if sf is not None:
        out["min_safety_factor"] = sf
    if d is not None:
        out["max_deflection_mm"] = d
    return {"load": out}


# sentence → the whole requirements object, with nothing left over
READ = [
    # load (a safety factor of 2 is assumed when none is given)
    ("it must hold 8 kg", load(8)),
    ("It must hold 8 kg with a safety factor of 2 and weigh under 20 g", {**load(8), "max_mass_g": 20}),
    ("it has to support 50 N", load(n=50)),
    ("it must carry at least 12 kilos", load(12)),
    ("it should hold 500 g", load(0.5)),
    ("must withstand 1,500 N", load(n=1500)),
    ("it needs to hold 2,5 kg", load(2.5)),
    ("it must hold 20 lb", load(20 * LB)),
    ("it must hold twenty pounds", load(20 * LB)),
    ("it must withstand 2 kN", load(n=2000)),
    ("it must be strong enough for 5 kg", load(5)),
    ("it must be strong enough to hold 5 kg", load(5)),
    ("it must take a load of 80 N", load(n=80)),
    ("it must hold a 5 kg weight", load(5)),
    ("it must hold up to 8 kg", load(8)),
    ("it must hold 8 kg with a factor of safety of at least 2.5", load(8, sf=2.5)),
    ("it must hold 8 kg, SF 3", load(8, sf=3)),
    ("it must hold 8 kg at a safety factor of 1.5 or more", load(8, sf=1.5)),
    # deflection
    ("it must hold 8 kg and deflect less than 1 mm", load(8, d=1)),
    ("it must hold 8 kg without bending more than 0.5 mm", load(8, d=0.5)),
    ("it must deflect less than 1 mm under 50 N", load(n=50, sf=None, d=1)),
    ("it must sag no more than 2 mm with a 5 kg load", load(5, sf=None, d=2)),
    ("it must hold 3 kg with a safety factor of 2 and a deflection below 0.2 cm", load(3, d=2)),
    # mass
    ("it must weigh under 15 g", {"max_mass_g": 15}),
    ("it should weigh less than 0.5 kg", {"max_mass_g": 500}),
    ("it must weigh no more than 2 oz", {"max_mass_g": 2 * OZ}),
    ("it can't weigh more than 20 g", {"max_mass_g": 20}),
    ("it must not exceed 20 grams", {"max_mass_g": 20}),
    ("it must be lighter than 30 g", {"max_mass_g": 30}),
    ("keep it under 20 g", {"max_mass_g": 20}),
    ("max weight 20 g", {"max_mass_g": 20}),
    ("the weight must be at most 20 g", {"max_mass_g": 20}),
    ("it must weigh at least 100 g", {"min_mass_g": 100}),
    ("it must weigh between 10 and 20 g", {"min_mass_g": 10, "max_mass_g": 20}),
    ("requirement: 15 g max", {"max_mass_g": 15}),
    # overall size
    ("it must be at most 80 x 40 x 60 mm", {"max_size_mm": [80, 40, 60]}),
    ("it has to fit in 80 × 40 × 60 mm", {"max_size_mm": [80, 40, 60]}),
    ("it must fit in a 100 mm cube", {"max_size_mm": [100, 100, 100]}),
    ("it must fit inside a 8 x 4 x 6 cm box", {"max_size_mm": [80, 40, 60]}),
    ("it must be no larger than 3 x 2 x 1 inches", {"max_size_mm": [76.2, 50.8, 25.4]}),
    ("it must fit within 80mm x 40mm x 6cm", {"max_size_mm": [80, 40, 60]}),
    ("it must be at least 50 x 30 x 10 mm", {"min_size_mm": [50, 30, 10]}),
    # material, checks
    ("requirement: PETG", {"material": "petg"}),
    ("requirements: hold 8 kg, safety factor 2, under 15 g, fits in 80 x 40 x 60 mm, PETG, prints without supports",
     {**load(8), "max_mass_g": 15, "max_size_mm": [80, 40, 60], "material": "petg", "checks_pass": ["orientation"]}),
    ("it must hold 8 kg and be made of stainless steel", {**load(8), "material": "ss304"}),
    ("it must weigh under 90 g in aluminium 6061", {"max_mass_g": 90, "material": "al6061"}),
    ("it must have no warnings", {"no_warnings": True}),
    ("it must pass all the checks", {"no_failed_checks": True}),
    ("it must hold 5 kg with no failed checks", {**load(5), "no_failed_checks": True}),
    ("it must print without supports", {"checks_pass": ["orientation"]}),
    # other ways to say it
    ("I need it to hold 8 kg", load(8)),
    ("make sure it holds 8 kg", load(8)),
    ("the bracket must hold 8 kg", load(8)),
    ("this part has to hold 8 kg please", load(8)),
]

# sentence → what is read, and a fragment of what must be listed back as not understood
PARTLY = [
    ("it must hold 8 kg and survive a 1 m drop", load(8), "1 m drop"),
    ("it must hold 8 kg and be 5 mm thick", load(8), "5 mm thick"),
    ("it must hold 8 kg and be waterproof", load(8), "waterproof"),
    ("it must hold 8 kg on the tip", load(8), "tip"),
    ("it must weigh under 20 g and not be PLA", {"max_mass_g": 20}, "pla"),
    ("it must weigh under 20 g and be PLA or PETG", {"max_mass_g": 20}, "petg"),
    ("it must weigh under 20 g, under 15 g", {"max_mass_g": 20}, "15 g"),
    ("it must weigh under 20 g and fit in 80 x 40 mm", {"max_mass_g": 20}, "80 x 40"),
    ("it must weigh under 20 g and withstand 80 °C", {"max_mass_g": 20}, "80"),
    ("it must weigh under 20 g and cost less than 5 dollars", {"max_mass_g": 20}, "5 dollars"),
    ("it must weigh under 20 g and have a safety factor of 3", {"max_mass_g": 20}, "safety factor"),
    ("it must hold 8 kg and the motor", load(8), "motor"),
]

# nothing may be read from these: the number does not say what it seems to
NOT_READ = [
    "it must withstand 5 Nm of torque", "it must survive 5 g", "it must hold a 608 bearing", "it must hold 4 M3 screws",
    "it must hold 5 to 8 kg", "it must hold 5-8 kg", "it must hold 5 kg per hole", "it must hold 5 kg each side",
    "it must hold 2 x 5 kg", "it must hold two 5 kg weights", "it must not hold 8 kg", "it must hold less than 8 kg",
    "it must weigh 15 g", "it must withstand 5 kg/cm2", "it must fit a 80 x 40 x 60 mm battery",
    "it must fit in a 40 mm hole", "it must hold 0 kg", "it must be 80 x 40 x 60 mm", "it must not bend",
    "it must deflect less than 1 mm", "it must have a safety factor of 2",
]

# in the chat these change or question the part, as before: they never set a requirement
EDITS = [
    "make it hold 8 kg", "make it 20% wider", "it should be 5 mm thick", "it needs to be wider", "it must be PETG",
    "the holes must be at least 5 mm", "it has to be at most 80 mm wide", "it must hold a M5 screw",
    "it must be as light as possible and hold 5 kg", "lightest bracket that holds 5 kg", "will it hold 8 kg?",
    "it must hold 8 kg, will it?", "what must it weigh?", "can it weigh under 20 g?", "L bracket 60x40 that holds 8 kg",
    "design a bracket that must hold 8 kg and weigh under 20 g", "use PETG", "it should be 80 x 40 x 60 mm",
    "run a stress test with 200 N", "reduce the weight", "make it weigh less", "add a hole for a 5 kg motor",
]


@pytest.mark.parametrize("text,want", READ, ids=[t for t, _ in READ])
def test_read_exactly_and_completely(text, want):
    got = parse(text)
    assert got.unread == []
    assert _approx(got.requirements) == _approx(want)
    spec = default_spec("bracket")
    assert validate(got.requirements, spec)[1] == []  # the checker accepts what the parser writes
    assert is_requirement(text)


def _approx(o):
    if isinstance(o, dict):
        return {k: _approx(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_approx(v) for v in o]
    return round(float(o), 6) if isinstance(o, (int, float)) and not isinstance(o, bool) else o


@pytest.mark.parametrize("text,want,left", PARTLY, ids=[t for t, _, _ in PARTLY])
def test_what_is_not_read_is_listed_back(text, want, left):
    got = parse(text)
    assert _approx(got.requirements) == _approx(want)
    assert left in " | ".join(got.unread).lower()
    assert is_requirement(text)


@pytest.mark.parametrize("text", NOT_READ)
def test_a_number_that_means_something_else_is_not_read(text):
    got = parse(text)
    assert got.requirements == {} and got.unread
    assert not is_requirement(text)


@pytest.mark.parametrize("text", EDITS)
def test_edits_and_questions_are_not_requirements(text):
    assert not is_requirement(text)


def test_an_assumed_safety_factor_is_said():
    assert any("safety factor" in n.lower() and "2" in n for n in parse("it must hold 8 kg").notes)
    assert parse("it must hold 8 kg, safety factor 3").notes == []


def test_a_new_sentence_adds_to_the_requirements_there_are():
    have = parse("it must hold 8 kg with a safety factor of 3 and weigh under 20 g").requirements
    new = merge(have, parse("it must hold 10 kg", have).requirements)
    assert new == {"load": {"load_kg": 10, "min_safety_factor": 3}, "max_mass_g": 20}  # the factor said earlier stays
    new = merge(have, parse("it must have a safety factor of 2.5", have).requirements)
    assert new["load"] == {"load_kg": 8, "min_safety_factor": 2.5}
    new = merge(have, parse("it must deflect less than 1 mm", have).requirements)
    assert new["load"] == {"load_kg": 8, "min_safety_factor": 3, "max_deflection_mm": 1}
    new = merge(have, parse("it must withstand 50 N", have).requirements)
    assert new["load"] == {"force_n": 50, "min_safety_factor": 3}
    assert have["load"]["load_kg"] == 8  # unchanged
    # a limit that contradicts an earlier one replaces it instead of making the set impossible
    assert merge({"max_mass_g": 20}, {"min_mass_g": 50}) == {"min_mass_g": 50}


def test_make_it_hold_is_sized_by_the_optimiser():
    res = RuleInterpreter().interpret("make it hold 8 kg", default_spec("bracket"))
    assert res.action.action == "optimize" and res.action.load_n == pytest.approx(8 * 9.81)
    # ... but a thing to hold that is not a weight is still an edit
    assert RuleInterpreter().interpret("make it hold a M5 screw", default_spec("bracket")).action.action == "modify"
