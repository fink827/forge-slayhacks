"""The small bridge: one solid at every size limit, sizes read back, an honest load estimate, other bridges left alone."""
import itertools
import math
import pytest

from forge import everyday as E
from forge import everyday_bridge as B
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design

R = RuleInterpreter()
VISITOR = ("A small bridge that will hold more than you expect And you can connect between two frames that you want to But I don’t "
           "actually want to do any measurements Just via photo Like on a corner of a wall or something")


def made(msg):
    r = R.interpret(msg, None)
    assert r.spec and E.recipe_of(r.spec), (r.errors, r.action.explanation)
    return r


def text(r):
    return " ".join(r.action.assumptions)


def test_the_visitors_request_builds_a_bridge_and_says_the_default_was_used():
    r = made(VISITOR)
    recipe, sizes, tail = E.recipe_of(r.spec)
    assert recipe.id == "bridge" and sizes == recipe.defaults() and not tail
    said = text(r)
    assert "No gap was given, so the default span of 60 mm was used" in said and "ruler" in said
    assert "Not checked: the screws, the supports and the bond between printed layers" in said
    assert "not a promise" in said and "holds more than" not in said.lower()
    assert not [c for c in build_design(r.spec)["analysis"]["checks"] if c["status"] == "fail"]


def test_a_stated_span_needs_no_ruler_note():
    r = made("a small bridge with an 80 mm gap")
    assert E.recipe_of(r.spec)[1]["span"] == 80 and "default span" not in text(r)


def _corners():
    recipe = B.RECIPE
    d = recipe.defaults()
    cases = [d] + [{**d, s.name: v} for s in recipe.sizes for v in (s.lo, s.hi)]
    cases += [dict(zip(d, combo)) for combo in itertools.product(*[(s.lo, s.hi) for s in recipe.sizes])]
    return cases


def _expected_volume(p):
    # deck + the two ribs (they stand on the deck, so they add 2·4·L·r above... but start at z = 0, inside it) - two holes through the tabs
    deck = p["width"] * p["thickness"] * (p["span"] + 2 * B.TAB)
    ribs = 2 * B.RIB_T * p["span"] * p["rib"]
    holes = 2 * math.pi * (B.HOLE / 2) ** 2 * p["thickness"]
    return deck + ribs - holes


@pytest.mark.parametrize("p", _corners(), ids=lambda p: "-".join(f"{v:g}" for v in p.values()))
def test_every_limit_and_corner_is_one_valid_solid(p):
    spec, _ = E.resize(made("a bridge").spec, p)
    shape = build_components(spec)[1][0].shape
    assert shape.isValid() and len(shape.Solids()) == 1
    got, back, tail = E.recipe_of(spec)
    assert got.id == "bridge" and not tail and back == pytest.approx(p)
    v = shape.Vertices()   # the exact corners (a bounding box carries the kernel's small tolerance)
    size = tuple(max(getattr(a, k) for a in v) - min(getattr(a, k) for a in v) for k in "XYZ")
    assert size == pytest.approx((p["span"] + 2 * B.TAB, p["width"], p["thickness"] + p["rib"]), abs=1e-4)
    assert min(a.Z for a in v) == pytest.approx(0, abs=1e-4)
    assert shape.Volume() == pytest.approx(_expected_volume(p), rel=1e-6)
    for sign in (-1, 1):   # a screw hole in each tab, and none in the middle
        x = sign * (p["span"] / 2 + B.TAB / 2)
        assert not shape.isInside((x, 0, p["thickness"] / 2)) and shape.isInside((x, B.HOLE, p["thickness"] / 2))
    assert shape.isInside((0, 0, p["thickness"] / 2))
    assert not [c for c in build_design(spec)["analysis"]["checks"] if c["status"] == "fail"]


def test_sizes_are_read_back_from_the_words():
    r = made("a bridge 120 mm span 50 mm wide 5 mm thick 15 mm ribs")
    assert E.recipe_of(r.spec)[1] == {"span": 120, "width": 50, "thickness": 5, "rib": 15}


def test_resize_by_words():
    r = made("a small bridge with an 80 mm gap")
    wider = R.interpret("make it 10 mm wider", r.spec)
    assert E.recipe_of(wider.spec)[1] == {"span": 80, "width": 50, "thickness": 4, "rib": 12}
    longer = R.interpret("make the span 100 mm", r.spec)
    assert E.recipe_of(longer.spec)[1]["span"] == 100


def _hand_sigma(span, width, t, rib, load_n):
    """Independent of the module: thin horizontal strips of the section from the underside up (deck, then the two 4 mm ribs)."""
    n = 20000
    h = (t + rib) / n
    strips = [(h * (i + 0.5), (width if h * (i + 0.5) < t else 8.0) * h) for i in range(n)]
    area = sum(a for _, a in strips)
    mid = sum(y * a for y, a in strips) / area
    inertia = sum(a * (y - mid) ** 2 for y, a in strips)
    c = max(mid, t + rib - mid)
    return (load_n * span / 4) * c / inertia


@pytest.mark.parametrize("msg, span, width, t, rib, kg", [
    ("a bridge 60 mm span for 5 kg", 60, 40, 4, 12, 5),
    ("a bridge 100 mm span 30 mm wide 5 mm thick 10 mm ribs for 3 kg", 100, 30, 5, 10, 3),
    ("a bridge 20 mm span 20 mm wide 3 mm thick 4 mm ribs for 0.5 kg", 20, 20, 3, 4, 0.5)])
def test_load_estimate_matches_a_hand_calculation(msg, span, width, t, rib, kg):
    r = made(msg)
    p = E.recipe_of(r.spec)[1]
    assert p == {"span": span, "width": width, "thickness": t, "rib": rib}      # stated sizes are kept
    sigma = _hand_sigma(span, width, t, rib, kg * 9.81)
    assert B._sigma(p, kg * 9.81) == pytest.approx(sigma, rel=1e-3)
    said = text(r)
    assert f"gives {sigma:.1f} MPa" in said and f"a safety factor of {50 / sigma:.1f} on PLA" in said
    assert "M·c / I" in said and "M = F·L / 4" in said and "Not checked: the screws" in said


def test_a_load_makes_the_unstated_ribs_and_deck_bigger_until_the_aim():
    r = made("a bridge 200 mm span for 40 kg")
    p = E.recipe_of(r.spec)[1]
    assert (p["span"], p["width"]) == (200, 40) and p["rib"] > 12
    assert 50 / (B.stress_per_newton(p) * 40 * 9.81) >= E.SF_AIM
    assert "Made" in text(r)
    stated = E.recipe_of(made("a bridge 200 mm span 4 mm thick 12 mm ribs for 20 kg").spec)[1]
    assert (stated["thickness"], stated["rib"]) == (4, 12)    # what was said is never changed


def test_an_overload_is_refused_with_the_numbers():
    r = R.interpret("a bridge 100 mm span 20 mm wide for 300 kg", None)
    assert r.spec is None and r.errors
    sigma = _hand_sigma(100, 20, 8, 30, 300 * 9.81)
    assert f"{sigma:.0f} MPa" in r.errors[0] and "FORGE does not build a bridge" in r.errors[0]


@pytest.mark.parametrize("msg, name", [
    ("bridge rectifier", "bridge rectifier"), ("a guitar bridge", "guitar bridge"), ("a bridge for my dental", "bridge"),
    ("bridge a gap in my code", "bridge a gap"), ("a suspension bridge model", "suspension bridge model")])
def test_other_bridges_keep_todays_answer(msg, name):
    r = R.interpret(msg, None)
    assert r.spec is None and f"can't make “{name}”." in r.help["reason"]


@pytest.mark.parametrize("msg", ["a bridge 300 mm", "a bridge 10 mm span", "a bridge 5 mm wide"])
def test_sizes_outside_the_limits_are_refused(msg):
    r = R.interpret(msg, None)
    assert r.spec is None and "can be" in " ".join(r.errors)
