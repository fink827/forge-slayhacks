"""What Codex's review of the second December release found (MORE_REVIEW_R1.md), each with the request it gave."""
import pytest

from forge import ai, engine, everyday
from forge.engine import DesignError

EACH = {}


def ask(text, current=None):
    return ai.RuleInterpreter().interpret(text, current, [])


def opened(text):
    if text not in EACH:
        EACH[text] = ask(text).spec
        assert EACH[text], text
    return EACH[text]


def said(r):
    return " ".join([r.action.explanation, *r.action.assumptions, *r.errors])


@pytest.mark.parametrize("text", ["a wall hook for 5 kg to possibly 10", "a wall hook for 5 kg to as much as 10", "a wall hook for 5 to 10 kg", "a wall hook for several 5 kg bags"])
def test_a_range_or_an_unknown_number_of_loads_is_asked_about(text):
    r = ask(text)
    assert r.spec is None and "for example" in said(r)


@pytest.mark.parametrize("text,kg", [("a wall hook for two 5 kg shopping bags", 10), ("a wall hook for 4 bags of 2 kg each", 8), ("a wall hook for two heavy bags weighing 3 kg", 6), ("a wall hook for 2 bags, 3 kg each", 6)])
def test_the_hook_is_sized_for_all_of_the_bags(text, kg):
    assert f"For {kg} kg hung" in said(ask(text))


def test_seven_bags_are_not_taken_for_one():
    r = ask("a wall hook for 7 bags of 5 kg each")
    assert "35 kg" in said(r) and "For 5 kg" not in said(r)


@pytest.mark.parametrize("text,newtons", [("will it hold two 5 kg bags?", 98.1), ("will it hold 5 kg?", 49.05), ("will it hold 3 boxes of 2 kg?", 58.86), ("can it hold a 2 kg bag?", 19.62)])
def test_the_strength_question_counts_them_too(text, newtons):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(newtons, abs=0.1)


def test_the_strength_button_asks_for_the_whole_load():
    assert "will it hold 10 kg?" in said(ask("a shelf bracket for two 5 kg shopping bags"))


@pytest.mark.parametrize("text", ["a side plate 100 mm by 60 mm by 4 mm", "a side plate with four M5 holes"])
def test_a_side_plate_is_a_mounting_plate(text):
    assert opened(text)["template"] == "mounting_plate"


@pytest.mark.parametrize("text", ["a sign that says NO TEXT", "make a heart without text", "make it say NO TEXT", "put ribs on it", "add feet on the bottom"])
def test_the_lettering_stays_unless_its_removal_is_asked_for(text):
    r = ask(text, opened("a coaster that says HOME"))
    assert "Removed" not in said(r)
    if text.startswith(("put", "add")):
        assert "RIBS" not in said(r).split("“HOME”")[-1] and not (r.spec and r.spec["name"] == "Coaster" and r.spec != opened("a coaster that says HOME"))


@pytest.mark.parametrize("text", ["remove the text", "without the letters", "make it without text", "please take off the lettering"])
def test_the_lettering_goes_when_asked(text):
    assert "Removed “HOME”" in said(ask(text, opened("a coaster that says HOME")))


@pytest.mark.parametrize("make,edit,size", [("a cube that says HELLO", "make it 8 mm wide", {"edge": 8.0}), ("a medal that says BEST DAD EVER", "make it 30 mm in diameter", {"diameter": 30.0}),
                                            ("a coin that says ANNA", "make it 15 mm in diameter", {"diameter": 15.0})])
def test_a_size_too_small_for_the_letters_is_refused_with_the_least_that_fits(make, edit, size):
    spec = opened(make)
    with pytest.raises(DesignError, match="at least"):
        everyday.resize(spec, size)
    r = ask(edit, spec)
    assert r.spec is None and "too small to print" in said(r)


def test_a_relative_edit_of_the_open_toy_is_an_edit():
    r = ask("make the car 20 mm longer", opened("a toy car 90 mm long"))
    assert r.action.action == "modify" and "90 → 110 mm" in said(r)


@pytest.mark.parametrize("text", ["a robot that is powered by a motor", "a lid for my enclosure", "a working toy car with a motor"])
def test_a_machine_or_a_mating_part_is_no_figure(text):
    r = ask(text)
    assert not r.spec or r.spec["name"] not in ("Robot figure", "Lid", "Toy car"), said(r)


@pytest.mark.parametrize("text", ["a plane?", "can you make a plane?"])
def test_a_plane_with_a_question_mark_is_a_plane(text):
    assert opened(text)["name"] == "Toy plane"


@pytest.mark.parametrize("text,words", [('a coaster that says "THE WORD IS"', "THE WORD IS"), ('a heart that says "with the letter A"', "with the letter A"), ('a heart that says "A OR B"', "A OR B")])
def test_quoted_words_are_kept_as_typed(text, words):
    assert [f["text"] for f in opened(text)["features"] if f["op"] == "text"] == [words]


def test_the_lettered_table_is_not_printed_on_its_letters():
    r = ask("a toy table that says HI")
    assert "turned over" not in said(r) and "without them" in said(r)
    assert not engine.build_design(r.spec)["analysis"]["orientations"][0]["orientation"].startswith("−Z")


def test_the_replies_say_which_width_they_mean():
    assert "115 mm across" in said(ask("a birdhouse 91 mm wide")) and "94 mm" not in said(ask("a business card holder 120 mm wide"))
    assert "At 48 mm tall" in said(ask("an egg cup 70 mm tall"))


def test_a_shelf_with_a_load_suggests_one_check():
    r = ask("a wall shelf for 25 kg")
    assert "will it hold 1 kg" not in said(r) and "will it hold 25 kg" in said(r)
    assert "will it hold 1 kg" in said(ask("a wall shelf"))


@pytest.mark.parametrize("text", ["a name tag for visitors", "a dog tag for puppies"])
def test_people_in_general_are_no_name(text):
    r = ask(text)
    assert r.spec is None and "name" in said(r)


def test_the_ruler_has_every_centimetre():
    marks = [f for f in opened("a ruler 51 mm long")["features"] if f.get("mode") == "cut"]
    assert len(marks) == 5
    engine.build_design(opened("a ruler 51 mm long"))


# ---- the second check (MORE_REVIEW_R2.md)
@pytest.mark.parametrize("load", ["3 x 5 kg bags", "5 kg plus 10 kg", "two 5 kg bags and two 2 kg bags", "several bags that weigh 5 kg each", "thirty 5 kg bags", "bags of 5 kg", "5 kg to 10 kg", "some 5 kg bags"])
def test_an_unclear_total_is_asked_about_and_never_checked(load):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "clarify" and "total weight" in said(r)
    assert ask(f"a wall hook for {load}").spec is None


@pytest.mark.parametrize("load,kg", [("thirteen 5 kg bags", 65), ("two bags weighing 5 kg total", 5), ("a total of 5 kg", 5), ("two bags with a combined weight of 5 kg", 5), ("two 5 kg bags", 10),
                                     ("a 5 kg bag", 5), ("my backpack at 5 kg", 5), ("5 kg of books", 5), ("clothes weighing 3 kg", 3), ("3 kg", 3), ("about 3 kg", 3), ("at least 3 kg of tools", 3)])
def test_a_plain_total_is_checked_as_it_is(load, kg):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(kg * 9.81, abs=0.1)


@pytest.mark.parametrize("text", ["a dinner plate", "a dinner plate 200 mm in diameter", "a serving plate"])
def test_a_dinner_plate_is_round(text):
    assert opened(text)["name"] == "Plate"


@pytest.mark.parametrize("text", ["a plane with a motor", "a plane powered by a motor?"])
def test_a_plane_with_a_motor_is_no_mounting_plate(text):
    r = ask(text)
    assert r.spec is None and "toy plane" in said(r)


@pytest.mark.parametrize("text", ["put vents on it", "put ridges on it", "add knurling on it", "remove the text from the sign"])
def test_the_word_on_the_coaster_stays(text):
    r = ask(text, opened("a coaster that says HOME"))
    assert r.spec is None or [f["text"] for f in r.spec["features"] if f["op"] == "text"] == ["HOME"]


@pytest.mark.parametrize("text,words", [("put MOM on it", "MOM"), ("add the name Ana", "Ana"), ("put \"ribs\" on it", "ribs"), ("make it say NO TEXT?", "NO TEXT")])
def test_letters_are_put_on_when_they_are_meant(text, words):
    r = ask(text, opened("a coaster"))
    assert [f["text"] for f in r.spec["features"] if f["op"] == "text"] == [words]


@pytest.mark.parametrize("text,words", [('a cube that says "HI"?', "HI"), ('a heart that says "A OR B"?', "A OR B"), ('a coaster that says "HELLO"?', "HELLO")])
def test_a_question_mark_after_the_request_changes_nothing(text, words):
    assert [f["text"] for f in opened(text)["features"] if f["op"] == "text"] == [words]


def test_a_polite_edit_is_an_edit():
    assert "90 → 110 mm" in said(ask("make the car 20 mm longer?", opened("a toy car 90 mm long")))


def test_a_tag_for_nurses_asks_for_a_name_and_one_for_james_does_not():
    assert ask("a name tag for nurses").spec is None and opened("a name tag for james")


# ---- the third check (MORE_REVIEW_R3.md)
@pytest.mark.parametrize("load", ["3x5 kg bags", "3×5 kg bags", "3*5 kg bags", "several bags weighing about 2 kg each", "several bags of about 2 kg", "5 kg each for three bags", "twenty-one 2 kg bags", "two dozen 2 kg bags",
                                  "three bags, about 6 kg", "a hundred 2 kg bags", "bags that weigh roughly 2 kg each"])
def test_a_count_that_is_not_plain_is_asked_about(load):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "clarify", said(r)
    r = ask(f"a wall hook for {load}")
    assert r.spec is None and "for example" in said(r), said(r)


@pytest.mark.parametrize("load,kg", [("three bags that weigh 3 kg together", 3), ("two bags weighing 5 kg between them", 5), ("three bags weighing about 2 kg each", 6), ("a couple of 2 kg bags", 4)])
def test_a_plain_count_or_total_is_used(load, kg):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(kg * 9.81, abs=0.1), said(r)


@pytest.mark.parametrize("text", ["remove the text from the wheel", "remove the text from the bracket"])
def test_another_part_named_keeps_the_text(text):
    assert "Removed" not in said(ask(text, opened("a coaster that says HOME")))


@pytest.mark.parametrize("start", ["a wheel", "an enclosure", "a coaster"])
def test_an_edit_that_names_another_part_changes_nothing(start):
    r = ask("make the bracket 10 mm wider", opened(start))
    assert r.spec is None and "not a bracket" in said(r)
    assert ask("make the bracket 10 mm wider", opened("a shelf bracket")).spec and ask("make the wheel 10 mm wider", opened("a wheel")).spec


# ---- the fourth check (MORE_REVIEW_R4.md)
@pytest.mark.parametrize("load", ["4 kg bags x 3", "4 kg bags, three of them", "5 kg x 3", "a stack of 4 kg bags", "a pile of 4 kg bags", "a handful of 4 kg bags", "several dozen 4 kg bags", "4 kg shopping bags"])
def test_things_that_weigh_so_much_need_their_number(load):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "clarify", said(r)
    r = ask(f"a wall hook for {load}")
    assert r.spec is None and "for example" in said(r), said(r)


@pytest.mark.parametrize("load,kg", [("three bags weighing 2 kg collectively", 2), ("three bags weighing 2 kg in aggregate", 2), ("three bags each weighing 2 kg", 6), ("three bags, each weighing 5 kg", 15), ("2 boxes, each 4 kg", 8),
                                     ("three bags at approx. 4 kg", 12), ("5 kg with two screws", 5), ("5 kg on its end", 5), ("5 kg of heavy books", 5), ("a 4 kg shopping bag", 4), ("4 kg when the wall is dry", 4)])
def test_the_whole_load_is_what_was_said(load, kg):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(kg * 9.81, abs=0.1), said(r)


@pytest.mark.parametrize("start,text", [("a wheel", "make my bracket 10 mm wider"), ("a wheel", "make this bracket 10 mm wider?"), ("an enclosure", "make the shelf bracket 10 mm wider"), ("a shelf bracket", "make the wheel twice as wide")])
def test_another_part_named_in_other_words(start, text):
    r = ask(text, opened(start))
    assert r.spec is None and "The open part is" in said(r)


@pytest.mark.parametrize("text", ["a 3 mm thick hook for 10 kg", "a hook 60 mm long for 10 kg", "a key rack with 6 hooks for 1 kg each", "2 wall hooks for 5 kg", "a wall hook with 2 holes for 5 kg"])
def test_sizes_and_counts_of_the_part_are_no_count_of_loads(text):
    assert "total weight" not in said(ask(text))


# ---- the fifth check (MORE_REVIEW_R5.md)
@pytest.mark.parametrize("load", ["two bags each weighing 3 kg plus one more", "two bags each weighing 3 kg and another two", "three boxes each weighing 4 kg (x2)", "a 4 kg bag (x3)", "a 4 kg bag, three of them",
                                  "4 kg multiplied by 3", "a 4 kg bag plus two more", "three sets of two 4 kg bags", "2 bags of 4 kg x 3", "several sets of two 4 kg bags"])
def test_a_quantity_that_is_left_over_is_asked_about(load):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "clarify", said(r)
    r = ask(f"a wall hook for {load}")
    assert r.spec is None and "for example" in said(r), said(r)


@pytest.mark.parametrize("load,kg", [("three bags of 4 kg for all three", 4), ("4 kg sideways", 4), ("4 kg outdoors", 4), ("two 5 kg bags with a safety factor of 2", 10), ("two 5 kg bags 80 mm from the wall", 10)])
def test_what_is_not_a_quantity_changes_nothing(load, kg):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(kg * 9.81, abs=0.1), said(r)


def test_a_hook_with_sizes_and_two_bags_is_built():
    assert "For 10 kg hung" in said(ask("a wall hook 30 mm wide with 2 screws for two 5 kg bags"))


@pytest.mark.parametrize("start,text", [("a wheel", "can you make the bracket 8 mm wider?"), ("an enclosure", "make the mounting bracket 8 mm wider?"), ("a shelf bracket", "make the wheel a little wider?")])
def test_another_part_named_politely(start, text):
    r = ask(text, opened(start))
    assert r.spec is None and "The open part is" in said(r)


# ---- the sixth check (MORE_REVIEW_R6.md): ordinary requests
def test_a_load_at_the_end_is_said_to_be_spread():
    r = ask("will it hold 2.5 kg at the end?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and "not put at one end" in said(r)
    assert "not put at one end" not in said(ask("will it hold 2.5 kg?", opened("a shelf bracket")))


@pytest.mark.parametrize("text", ["will it hold a person?", "can it hold a 70 kg person", "will it hold my weight?", "will it support a child of 20 kg?", "will it hold my son?", "size it for a person",
                                  "tell me can it hold a person?", "can i stand on it?", "is it safe to sit on it", "make it hold a 70 kg man"])
def test_a_part_that_holds_people_is_not_checked(text):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action == "clarify" and "hold a person" in said(r)


def test_a_question_about_another_material_offers_to_switch():
    r = ask("will it hold 10 kg if i print it in PLA?", opened("a shelf bracket"))
    assert r.action.action == "clarify" and "PETG, not PLA" in said(r) and "make it pla" in said(r)
    assert ask("make it pla", opened("a shelf bracket")).spec["material"] == "pla"
    assert ask("will it hold 10 kg in PETG?", opened("a shelf bracket")).action.action == "simulate"


def test_a_snap_on_lid_is_said_to_be_screwed():
    assert "not by a snap" in said(ask("project box with a snap on lid"))


@pytest.mark.parametrize("load,kg", [("one 5 kg bag", 5), ("400 g headphones", 0.4), ("my 2 kg headphones", 2)])
def test_one_thing_is_one_thing(load, kg):
    r = ask(f"will it hold {load}?", opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(kg * 9.81, abs=0.01), said(r)


# ---- the seventh check (MORE_REVIEW_R7.md)
@pytest.mark.parametrize("text,newtons", [("will it hold a baby monitor of 500 g?", 4.905), ("will it hold my son's backpack, 4 kg?", 39.24), ("will it hold 5 kg for me", 49.05),
                                          ("can you tell me if it will hold 5 kg", 49.05), ("do you think it will hold 5 kg?", 49.05)])
def test_words_about_people_that_hold_nobody_are_still_checked(text, newtons):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action == "simulate" and r.action.load_n == pytest.approx(newtons, abs=0.01), said(r)


@pytest.mark.parametrize("text", ["will it hold 3kg on each side?", "will it hold 3 kg on both ends", "can it carry 2 kg per side"])
def test_a_load_on_each_side_is_asked_as_a_total(text):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action == "clarify" and "total" in said(r)


@pytest.mark.parametrize("text,action", [("will it hold 6kg hanging off the end?", "simulate"), ("make it hold 5 kg at the end", "optimize")])
def test_the_end_load_note_comes_with_every_wording(text, action):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action == action and "not put at one end" in said(r)


def test_sizing_for_another_material_asks_first():
    r = ask("make it hold 10 kg in PLA", opened("a shelf bracket"))
    assert r.action.action == "clarify" and "PETG, not PLA" in said(r)


@pytest.mark.parametrize("text,base,upright", [("a shelf bracket with two holes", 1, 1), ("a shelf bracket with four holes", 2, 2), ("l bracket with 3 holes", 1, 2),
                                               ("an l bracket with one hole", 0, 1), ("a shelf bracket with no holes", 0, 0), ("a bracket with 3 holes for wall screws", 0, 3),
                                               ("a bracket with 2 holes in the base and 1 in the upright", 2, 1), ("a bracket with 2 pairs of holes", 2, 2), ("a bracket with a pair of screw holes", 1, 1), ("a bracket with 2 holes on each leg", 2, 2)])
def test_a_brackets_holes_are_the_number_asked_for(text, base, upright):
    r = ask(text)
    p = r.spec["params"]
    assert (p["base_holes"], p["upright_holes"], p["hole_diameter"]) == (base, upright, 4.3), said(r)


def test_a_named_part_that_is_not_there_changes_nothing():
    r = ask("make the tooth bigger", opened("a shelf bracket"))
    assert r.spec is None and "tooth" in said(r)
    for text in ("make the bracket bigger", "make the holes bigger", "make the base longer", "make it bigger"):
        assert ask(text, opened("a shelf bracket")).spec is not None, text


@pytest.mark.parametrize("text,word", [("a little pony", "pony"), ("a paw print keyring", "keyring"), ("a tiny christmas bell", "christmas"), ("a hotdog", "hotdog"), ("a gift box that opens", "opens")])
def test_a_word_that_chose_the_object_is_not_called_unknown(text, word):
    r = ask(text)
    assert r.spec["template"] == "custom" and f"ignored: {word}" not in said(r)
    assert "opens" not in text or "does not open" in said(r)


# ---- the eighth check (MORE_REVIEW_R8.md)
@pytest.mark.parametrize("text", ["could it support a 65 kg hiker?", "can it support my 8 year old?", "will it hold my partner?"])
def test_more_people(text):
    assert ask(text, opened("a shelf bracket")).action.action == "clarify"


@pytest.mark.parametrize("text,kg", [("can it hold her laptop weighing 2 kg?", 2), ("will it hold my baby camera 300g?", 0.3), ("can it hold 6 kg total across both sides?", 6),
                                     ("will it hold 4kg spread evenly over both arms?", 4), ("will it hold my dads drill, 2 kg", 2), ("make it hold a 5 kg bag", 5)])
def test_things_and_totals_are_checked(text, kg):
    r = ask(text, opened("a shelf bracket"))
    assert r.action.action in ("simulate", "optimize") and r.action.load_n == pytest.approx(kg * 9.81, abs=0.01), said(r)


@pytest.mark.parametrize("text", ["will it hold 5 kg?", "run a stress test with 200 N", "make it as light as possible for 5 kg", "will it hold 5kg at the outside edge?"])
def test_every_strength_answer_says_what_it_does_not_cover(text):
    assert "spread over the whole loaded face" in said(ask(text, opened("a shelf bracket"))) and "hold a person" in said(ask(text, opened("a shelf bracket")))


def test_half_a_load_is_not_checked():
    assert "total" in said(ask("will it hold 3kg on each short side?", opened("a shelf bracket")))


def test_a_hole_5_mm_wide_is_no_narrow_bracket():
    p = ask("a bracket with two holes 5mm wide").spec["params"]
    assert (p["width"], p["hole_diameter"], p["base_holes"] + p["upright_holes"]) == (30, 5, 2)
    p = ask("a bracket 80 mm tall with three 6 mm holes in the upright").spec["params"]
    assert (p["hole_diameter"], p["upright_holes"], p["base_holes"]) == (6, 3, 2)


@pytest.mark.parametrize("start,text,name,value", [("a 24 tooth gear", "make the cog bigger", "module", 1.875), ("a 24 tooth gear", "make the center hole wider", "bore_diameter", 6.25),
                                                   ("an enclosure", "make the container taller", "height", 43.75), ("an enclosure", "make the plastic thicker", "wall", 2.5)])
def test_other_words_for_the_part_change_it(start, text, name, value):
    assert ask(text, opened(start)).spec["params"][name] == value
