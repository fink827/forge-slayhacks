"""Follow-ups to the judge's-eye pass (fixed afterwards): sizes in
feet (#13), "a wheel with no groove" (built WITH the groove, and nothing said), FEA Suggest on a
threaded part (#51), and suggestion chips for the five part types that had none."""
import pytest

from forge.ai import RuleInterpreter
from forge.spec import default_spec

R = RuleInterpreter()


def updates(msg, cur=None):
    r = R.interpret(msg, cur, [])
    return {u.name: u.value for u in r.action.param_updates}, r


@pytest.mark.parametrize("msg,name,mm", [
    ("a 1-foot long mounting plate", "length", 304.8),
    ("a plate 1 foot long and 6 inches wide", "length", 304.8),
    ("a 2 ft long mounting plate", "length", 609.6),
])
def test_feet_are_read_as_twelve_inches(msg, name, mm):
    u, r = updates(msg)
    assert u[name] == pytest.approx(mm)


@pytest.mark.parametrize("msg", ["a bracket 3 feet tall", "a bracket three feet tall", "a bracket 2 ft tall"])
def test_a_size_in_feet_past_the_limit_is_refused_with_the_limit(msg):
    u, r = updates(msg)
    assert u["upright_height"] > 500
    assert any("≤ 500 mm" in e for e in r.errors), r.errors
    assert not any("feet" in a for a in r.action.assumptions)  # no longer "not understood"


def test_words_ending_in_ft_are_not_feet():
    u, _ = updates("a shaft coupler from 5 mm to 8 mm")
    assert u == {"bore_a_diameter": 5.0, "bore_b_diameter": 8.0}


@pytest.mark.parametrize("msg", ["a wheel with no groove", "a wheel without a groove", "a wheel with no tire groove",
                                 "a wheel without grooves"])
def test_a_wheel_with_no_groove_has_none(msg):
    u, r = updates(msg)
    assert u["tire_groove"] is False and "no tire groove" in r.action.explanation
    assert "traction_grooves" not in u  # the default wheel has none to remove


def test_no_grooves_on_a_wheel_with_both_removes_both():
    cur = default_spec("wheel")
    cur["params"].update(tire_groove=True, traction_grooves=24)
    u, _ = updates("no grooves", cur)
    assert u == {"tire_groove": False, "traction_grooves": 0}
    u, _ = updates("no groove", cur)  # singular: the tire groove; traction grooves are named as such
    assert u == {"tire_groove": False}


def test_fea_suggest_on_a_threaded_part_says_fea_is_not_offered():
    """Suggest proposed faces on a bolt, then Run refused (judge-pass log #51): it now refuses first,
    with the same sentence."""
    from forge import fea
    from forge.engine import DesignError

    with pytest.raises(DesignError) as e:
        fea.suggest(default_spec("threaded_fastener"))
    assert "real threads" in str(e.value)
    assert fea.suggest(default_spec("bracket"))["fixtures"]  # unthreaded parts unchanged


NEW_CHIP_TYPES = ("motor_mount", "sheet_metal_bracket", "snap_fit", "hinge", "standoff")


@pytest.mark.parametrize("tid", NEW_CHIP_TYPES)
def test_the_new_chips_build_without_a_failed_check(tid):
    """test_parser_corpus checks every chip parses; these also build, with no check failing."""
    from forge.engine import build_design
    from chips import chips as ui_chips

    chips = ui_chips()[tid]
    assert 3 <= len(chips) <= 6
    for chip in chips:
        r = R.interpret(chip, default_spec(tid), [])
        assert r.action.action == "modify" and r.changes and not r.errors, (chip, r.action.explanation)
        b = build_design(r.spec)
        fails = [c["title"] for c in b["analysis"]["checks"] if c["status"] == "fail"]
        assert not fails, (chip, fails)


@pytest.mark.parametrize("tid,msg,param", [
    ("wheel", "make the hub wider", "hub_diameter"),          # a wider round hub: a bigger diameter
    ("wheel", "make the hub thicker", "hub_diameter"),
    ("wheel", "make the web thicker", "web_thickness"),
    ("bracket", "make the gusset thicker", "gusset_thickness"),  # was the plate's thickness (log #68)
    ("motor_mount", "make the gussets thicker", "gusset_thickness"),
    ("motor_mount", "make the shaft thicker", "shaft_diameter"),
    ("motor_mount", "make the shaft longer", "shaft_length"),
    ("hinge", "make the pin thicker", "pin_diameter"),
    ("hinge", "make the leaves thicker", "thickness"),         # not the leaf WIDTH
    ("timing_pulley", "make the hub longer", "hub_length"),
    ("standoff", "make the stud longer", "stud_length"),
])
def test_a_named_part_changes_the_size_the_word_is_about(tid, msg, param):
    u, r = updates(msg, default_spec(tid))
    changed = {k for k in u if k != "gusset"}  # "the gusset" on a bracket without one also turns it on
    assert changed == {param}, (msg, u, r.action.explanation)


def test_make_the_hub_longer_changes_the_hub_extension_not_its_diameter():
    """It grew the hub's DIAMETER by 25 % (judge-pass log #68)."""
    cur = default_spec("wheel")
    u, r = updates("make the hub longer", cur)
    assert u == {} and r.action.action == "clarify"           # 25 % of 0 mm is still 0: say so
    assert "Hub extension is 0 mm" in r.action.explanation and "the Sizes tab" in r.action.explanation
    cur["params"]["hub_extension"] = 4.0
    u, _ = updates("make the hub longer", cur)
    assert u == {"hub_extension": 5.0}


BOARD_CASES = [  # request, board length × width (makers' specs, see forge.ai.BOARDS), name in the note
    ("a box for an Arduino Uno", 68.6, 53.4, "Arduino Uno R3"),
    ("an Arduino Nano box", 45.0, 18.0, "Arduino Nano"),
    ("an enclosure for an Arduino Mega 2560", 101.52, 53.3, "Arduino Mega 2560"),
    ("a Raspberry Pi 4 case", 85.0, 56.0, "Raspberry Pi"),
    ("a case for my Raspberry Pi Zero 2 W", 65.0, 30.0, "Raspberry Pi Zero"),
    ("a housing for a Raspberry Pi Pico", 51.0, 21.0, "Raspberry Pi Pico"),
]


@pytest.mark.parametrize("msg,bl,bw,name", BOARD_CASES)
def test_a_box_for_a_named_board_is_sized_around_it(msg, bl, bw, name):
    """"a box for an Arduino Uno" built the default box and listed "arduino, uno" as not understood
    (judge-pass log #5). Outer length = board + 2 × 2 mm clearance + the two lid-screw bosses
    (2 × (6.5 − 0.3) mm) + 2 walls; width = board + 2 × 2 mm + 2 walls."""
    u, r = updates(msg)
    assert r.action.template == "enclosure" and not r.errors
    assert u["length"] == pytest.approx(round(bl + 4 + 12.4 + 4, 1))
    assert u["width"] == pytest.approx(round(bw + 4 + 4, 1))
    notes = " ".join(r.action.assumptions)
    assert f"{name}" in notes and "Not understood" not in notes and "Not used" not in notes


def test_the_request_s_own_sizes_win_over_the_board_s():
    u, _ = updates("a box for an Arduino Uno, 100 mm long")
    assert u["length"] == 100.0 and u["width"] == pytest.approx(61.4)
    u, _ = updates("an enclosure for a Raspberry Pi 5 without bosses")  # no bosses: no room kept for them
    assert u["length"] == pytest.approx(85 + 4 + 4) and u["bosses"] is False


def test_a_board_named_on_another_part_is_reported_not_used():
    u, r = updates("a bracket for a raspberry pi")
    assert r.action.template == "bracket" and "length" not in u
    assert any("Only an enclosure is sized to fit a board" in a for a in r.action.assumptions)


@pytest.mark.parametrize("msg,bl,bw", [(m, bl, bw) for m, bl, bw, _ in BOARD_CASES[:2] + BOARD_CASES[3:4]])
def test_the_board_fits_in_the_built_box_with_its_clearance(msg, bl, bw):
    """Independent check on the solid: a board-sized slab on the floor touches nothing (no wall, no
    boss); grown by 2.1 mm a side (past the 2 mm clearance) it overlaps the walls or bosses."""
    import cadquery as cq
    from forge.engine import build_components

    r = R.interpret(msg, None, [])
    _, comps = build_components(r.spec)
    box = comps[0].shape
    floor = float(r.spec["params"].get("floor", 2.0))
    bb = box.BoundingBox()
    cx, cy = (bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2

    def slab(grow):
        return cq.Solid.makeBox(bl + 2 * grow, bw + 2 * grow, 1.6,
                                cq.Vector(cx - bl / 2 - grow, cy - bw / 2 - grow, bb.zmin + floor + 0.05))

    def overlap(s):
        x = box.intersect(s)
        return x.Volume() if x.Solids() else 0.0

    assert overlap(slab(0.0)) == pytest.approx(0, abs=1e-6)
    assert overlap(slab(2.1)) > 0.01


def test_a_box_whose_sizes_are_given_says_whether_the_board_fits():
    """"a project box for an Arduino Uno, 80x60x30mm" (the parser corpus): the sizes stay as given,
    and the reply says the Uno does not fit beside the bosses (it takes 89.0 x 61.4 mm outside)."""
    u, r = updates("Make a project box for an Arduino Uno, 80x60x30mm, with a USB opening")
    assert (u["length"], u["width"], u["height"]) == (80.0, 60.0, 30.0)
    notes = " ".join(r.action.assumptions)
    assert "does not fit this 80 × 60 mm box" in notes and "89 × 61.4 mm" in notes
    u, r = updates("a box for an Arduino Uno, 100 x 70 x 30 mm")
    assert (u["length"], u["width"]) == (100.0, 70.0)
    assert "An Arduino Uno R3 board (68.6 × 53.4 mm) fits with 2 mm clearance" in " ".join(r.action.assumptions)
