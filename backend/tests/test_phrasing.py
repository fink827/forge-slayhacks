"""Ordinary wordings (forge/phrasing.py): the ninth check's requests (MORE_REVIEW_R9.md) and their neighbours."""
import math
import random

import pytest

from forge import everyday as E
from forge.ai import RuleInterpreter, measurement_question
from forge.phrasing import plainer

R = RuleInterpreter()


def ask(text, start=None):
    return R.interpret(text, R.interpret(start, None).spec if start else None)


@pytest.mark.parametrize("text,key,sizes", [
    ("a little stand to rest my phone on", "phone_stand", {}), ("something to hold my phone", "phone_stand", {}), ("a stand to hold up my ipad", "phone_stand", {}),
    ("a stand for my apple watch", "watch_stand", {}), ("an apple watch stand", "watch_stand", {}), ("a stand for a cookbook", "book_stand", {}),
    ("a pot for my succulent 8cm wide", "plant_pot", {"top": 80}), ("a little box for earrings", "jewelry_box", {}), ("a box to keep my rings in", "jewelry_box", {}),
    ("a tiny house for birds", "birdhouse", {}), ("make me a toy fire engine", "truck", {}), ("a fire truck", "truck", {}),
    ("a domino with 4 on both ends", "domino", {"left": 4, "right": 4}), ("a double six domino", "domino", {"left": 6, "right": 6}),
    ("a ring to fit a 19mm finger", "ring", {"inside": 19}), ("a 25mm knob for a 6mm shaft", "knob", {"diameter": 25, "shaft": 6}),
])
def test_an_ordinary_wording_makes_the_object(text, key, sizes):
    made = E.recipe_of(ask(text).spec)
    assert made and made[0].id == key, text
    assert {k: made[1][k] for k in sizes} == sizes


@pytest.mark.parametrize("text,word", [("can you make a dog tag with MAX on it", "MAX"), ("a keychain with Ana on it", "Ana"), ("a sign with KEEP OUT on it", "KEEP OUT")])
def test_the_word_on_a_tag(text, word):
    assert any(f.get("text") == word for f in ask(text).spec["features"])


@pytest.mark.parametrize("text,base,upright,hole", [
    ("an L bracket 90mm tall with 3 holes in the wall and none in the base", 0, 3, 4.3), ("a 5mm thick bracket with no holes in the base and two in the upright", 0, 2, 4.3),
    ("an L bracket with a hole", 0, 1, 4.3), ("a bracket with 2 holes each 5mm", 1, 1, 5), ("a bracket with 4 holes 2 on each leg", 2, 2, 4.3), ("a bracket with 2 rows of holes", 2, 2, 4.3)])
def test_the_holes_of_a_bracket_leg_by_leg(text, base, upright, hole):
    p = ask(text).spec["params"]
    assert (p["base_holes"], p["upright_holes"], p["hole_diameter"]) == (base, upright, hole)


@pytest.mark.parametrize("start,text,sizes", [
    ("a shelf bracket", "get rid of the holes in the base", {"base_holes": 0, "upright_holes": 2}), ("a shelf bracket", "make the wall side 75mm tall", {"upright_height": 75, "base_length": 40}),
    ("a 24 tooth gear", "can you double the tooth count", {"teeth": 48}), ("an enclosure", "make the bottom 3mm thick", {"floor": 3}), ("an enclosure", "set the floor thickness to 3 mm", {"floor": 3}),
    ("an enclosure", "give it rounded corners", {"corner_radius": 6}), ("an enclosure", "make the walls half as thick", {"wall": 1})])
def test_an_ordinary_edit(start, text, sizes):
    p = ask(text, start).spec["params"]
    assert {k: p[k] for k in sizes} == sizes


def test_a_pulley_by_its_diameter_gets_the_teeth_that_come_nearest():
    r = ask("a pulley 60mm diameter with a 6mm bore")
    assert r.spec["params"]["teeth"] == 95 and r.spec["params"]["bore_diameter"] == 6
    assert any("95 GT2 teeth make it 60.0 mm across the teeth" in a for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("start,text", [("a key rack with 5 hooks", "will it hold 2 kg on each hook?"), ("a key rack with 5 hooks", "will it hold 1kg per hook?"),
                                        ("a shelf bracket", "will it hold 2kg per side evenly distributed?")])
def test_a_load_on_each_hook_needs_a_total(start, text):
    r = ask(text, start)
    assert r.action.action == "clarify" and "total" in r.action.explanation


@pytest.mark.parametrize("text", [
    "a stand for a 600 mm aquarium", "Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, M3 screw bosses, a lid and ventilation slots.",
    "Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.",
    "A bracket 60 mm wide and 4 mm thick with 5 mm holes", "Make a 24-tooth HTD 5M pulley for a 15 mm belt with an 8 mm D-shaft bore and two M4 set screws.",
    "L bracket legs 75 and 40 mm, 25 wide, 3 thick, one 6mm hole 10mm from each free end", "a 60 mm wheel with a 5 mm bore"])
def test_other_requests_are_left_as_they_are(text):
    assert plainer(text, None) == (text, [])


def test_how_wide_is_the_bracket_is_a_measuring_question():
    assert measurement_question("how wide is the bracket") == ["size"] and not measurement_question("how wide is the base")


# ---- the tenth check (MORE_REVIEW_R10.md)
@pytest.mark.parametrize("text,sizes", [
    ("a pulley 45mm diameter", {"profile": "gt2", "teeth": 71}), ("a pulley 40mm diameter with 5mm bore", {"profile": "gt2", "teeth": 64, "bore_diameter": 5}),
    ("a 20T GT2 pulley 30mm diameter", {"teeth": 20}), ("a GT2 pulley for a 9mm wide belt", {"teeth": 20, "belt_width": 9}), ("a pulley with a 10mm diameter bore", {"teeth": 20}),
    ("a gt2 pulley for a 12mm wide belt with an 8mm bore", {"teeth": 20, "belt_width": 12, "bore_diameter": 8})])
def test_a_pulleys_own_diameter_and_no_other_size_sets_its_teeth(text, sizes):
    r = ask(text)
    p = r.spec["params"]
    assert {k: p[k] for k in sizes} == sizes, r.action.assumptions
    for note in r.action.assumptions:                             # what the note says is what the part measures
        if "mm across the teeth" in note:
            assert note.startswith(f"{p['teeth']} GT2 teeth make it {p['teeth'] * 2 / 3.14159265 - 0.508:.1f} mm")


@pytest.mark.parametrize("text", ["will it hold 2kg on each of the 5 hooks?", "will it hold 2kg on each of 5 hooks?", "will it hold 2kg per hook, 5 hooks total?", "will it hold 2kg a hook?", "will it hold 2 kg each?"])
def test_a_load_per_hook_in_other_words_needs_a_total(text):
    r = ask(text, "a key rack with 5 hooks")
    assert r.action.action == "clarify" and "total" in r.action.explanation


@pytest.mark.parametrize("text", ["can it hold a total of 6 kg on both sides?", "will it hold 6 kg in total on the 5 hooks?"])
def test_a_total_is_a_total(text):
    assert ask(text, "a key rack with 5 hooks").action.load_n == pytest.approx(58.86)


@pytest.mark.parametrize("text", ["remove the rounded corners", "does this have rounded corners?", "add vents and round the corners", "remove the lid and round the corners", "no rounded corners"])
def test_only_a_plain_wish_for_rounder_corners_is_one(text):
    cur = R.interpret("an enclosure", None).spec
    assert "corner radius" not in plainer(text, cur)[0]


@pytest.mark.parametrize("start,text,sizes", [
    ("an enclosure", "make the base 5mm longer", {"length": 95, "floor": 2}), ("an enclosure", "make the base 1mm thicker", {"floor": 3, "wall": 2}), ("an enclosure", "can you take the lid off", {"lid": False}),
    ("a shelf bracket", "i only want holes on the wall side", {"base_holes": 0, "upright_holes": 2}), ("a 24 tooth gear", "can the middle hole be 9mm", {"bore_diameter": 9})])
def test_more_ordinary_edits(start, text, sizes):
    r = ask(text, start)
    assert r.spec, r.action.explanation
    assert {k: r.spec["params"][k] for k in sizes} == sizes


def test_air_holes_are_ventilation_slots_in_the_lid_only():
    assert ask("add some air holes", "an enclosure").spec["params"]["vent_slots"] > 0
    cur = R.interpret("an enclosure", None).spec
    assert plainer("put some air holes in the sides", cur)[0] == "put some air holes in the sides"


@pytest.mark.parametrize("start,text,size,value", [("a key rack with 5 hooks", "make it seven hooks", "pegs", 7), ("a key rack with 5 hooks", "add two more hooks", "pegs", 7), ("a phone stand", "tilt it back a little more", "angle", 60)])
def test_edits_of_an_object_in_other_words(start, text, size, value):
    assert value in E.recipe_of(ask(text, start).spec)[1].values(), size


def test_holes_and_edits_that_name_more_are_left_alone():
    p = ask("a bracket with 3 holes for wall screws and 2 holes in the base").spec["params"]
    assert (p["base_holes"], p["upright_holes"]) == (2, 3)
    bracket, gear, sheet = (R.interpret(t, None).spec for t in ("a shelf bracket", "a 24 tooth gear", "a sheet metal bracket"))
    for text, cur in (("add 3 holes for wall screws", bracket), ("a bracket with 2 holes each 5mm from the edge", None), ("a sheet metal bracket with a hole", None),
                      ("sheet metal bracket with no holes in the base", None), ("remove the holes in the base", sheet), ("double the tooth count and halve the module", gear)):
        assert plainer(text, cur) == (text, []), text


@pytest.mark.parametrize("text,start,word", [('a sign that says "stand for a watch"', None, "stand for a watch"), ("make it say box for rings", "a dog tag that says BOB", "box for rings"), ("a tag for my dog that says LUCKY", None, "LUCKY")])
def test_the_words_to_write_are_never_rewritten(text, start, word):
    assert any(f.get("text", "").lower() == word.lower() for f in ask(text, start).spec["features"])


def test_pencils_and_a_spacer_with_a_hole_as_wide_as_its_body():
    assert E.recipe_of(ask("a holder for six pencils").spec)[0].id == "pen_holder"
    r = ask("a 20mm long spacer with a 5mm hole")
    assert r.spec["params"]["length"] == 20 and r.spec["params"]["across"] == 10 and not r.errors


# ---- the eleventh check (MORE_REVIEW_R11.md): only a plain wish for one change is put into other words
@pytest.mark.parametrize("start,text", [
    ("a 24 tooth gear", "don't double the tooth count"), ("a 24 tooth gear", "what happens if i double the teeth?"), ("a 24 tooth gear", "make the middle hole 8mm deep"),
    ("a pulley", "make the centre hole 2mm deeper"), ("an enclosure", "don't take the lid off"), ("an enclosure", "don’t make the walls twice as thick"), ("an enclosure", "make the base 3mm thinner"),
    ("a shelf bracket", "make the holes each 5mm bigger"), ("a phone stand", "tilt it back and make it wider"), ("an enclosure", "does this have rounded corners?")])
def test_negations_questions_and_double_wishes_stay_as_typed(start, text):
    assert plainer(text, R.interpret(start, None).spec) == (text, [])


@pytest.mark.parametrize("text", ["an HTD5M pulley 42mm diameter", "a T5 pulley 32mm diameter", "an XL pulley 38mm across", "a GT3 pulley 50mm diameter", "a 12mm wide timing pulley", "a 15mm wide GT2 pulley",
                                  "pulley with a 12mm diameter center hole", "pulley with a 16mm diameter hub", "a 45mm pulley with 6mm bore and no flanges", "a bracket with 4 holes 3 on each leg",
                                  "a bracket with 2 holes each 6mm below the top", "a bracket with a hole through each arm", "a bracket with a hole on both legs"])
def test_requests_that_say_more_stay_as_typed(text):
    assert plainer(text, None) == (text, [])


def test_a_leg_by_its_other_name_keeps_its_hole():
    p = ask("a bracket with two holes for wall screws and one in the horizontal leg").spec["params"]
    assert (p["base_holes"], p["upright_holes"]) == (1, 2)


def test_both_legs_longer():
    p = ask("can you make both legs longer", "a shelf bracket").spec["params"]
    assert (p["base_length"], p["upright_height"]) == (50, 50)


@pytest.mark.parametrize("text", ["will it hold 2 kg on all five hooks each?", "will it hold 2kg on all 5 hooks each?"])
def test_each_at_the_end_needs_a_total(text):
    assert ask(text, "a key rack with 5 hooks").action.action == "clarify"


@pytest.mark.parametrize("text,key", [("a dish for the soap by my sink", "soap_dish"), ("a tag for my kitten that says BEAN", "name_tag"), ("a little toy dump truck", "truck"), ("a box for my sewing needles", "storage_bin"),
                                      ("a box for my crayons", "storage_bin"), ("a storage box", "storage_bin"), ("can you do a tiny rocking chair", "toy_chair")])
def test_more_things_by_ordinary_names(text, key):
    r = ask(text)
    assert E.recipe_of(r.spec)[0].id == key
    if key in ("storage_bin", "toy_chair"):
        assert any("open storage bin" in a or "no rockers" in a for a in r.action.assumptions)


@pytest.mark.parametrize("text", ["a box for my raspberry pi", "a storage box with a lid", "a box", "a box 100 x 60 x 35 mm"])
def test_a_closed_box_is_still_the_enclosure(text):
    assert ask(text).spec["template"] == "enclosure"


# ---- the twelfth check (MORE_REVIEW_R12.md)
@pytest.mark.parametrize("words", ["WWWWWWWWWWWWWWWWWWWWWWWW", "PLEASE PUT YOUR DRINK HERE", "HOME"])
def test_the_recess_in_the_note_is_the_coasters_own(words):
    r = ask(f'a coaster that says "{words}"')
    p = E.recipe_of(r.spec)[1]
    assert any(f"the recess is {p['diameter'] - 2 * p['rim']:g} mm across" in a for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("tall", [230, 240, 250, 120])
def test_the_base_behind_the_back_is_the_distance_it_has(tall):
    r = ask(f"a phone stand {tall}mm tall at 45 degrees")
    p = E.recipe_of(r.spec)[1]
    import math
    behind = math.floor(p["depth"] - 18 - 4 / math.sin(math.radians(45)) - (p["height"] - 4))
    assert any(f"it reaches {behind:g} mm behind" in a for a in r.action.assumptions), (behind, r.action.assumptions)


def test_totals_shares_and_a_second_thing_without_a_weight():
    assert ask("will it hold three bags weighing 4 kg in sum?", "a shelf bracket").action.load_n == pytest.approx(39.24)
    for text, start in (("will it hold three bags weighing 2 kg and a coat?", "a shelf bracket"), ("a wall hook for four 4 kg bags split across two hooks", None)):
        assert ask(text, start).action.action == "clarify", text


@pytest.mark.parametrize("start,text", [("a 24 tooth gear", "would it work if we double the teeth?"), ("a shelf bracket", "make 2 holes each 6mm")])
def test_more_messages_that_stay_as_typed(start, text):
    assert plainer(text, R.interpret(start, None).spec) == (text, [])


def test_engraved_is_said_to_be_raised():
    assert "raised" in ask('engrave "NO HOLES"', "a coaster that says HOME").action.explanation


def test_holes_on_top_and_bottom():
    p = ask("a bracket with 2 holes on top and 2 on bottom").spec["params"]
    assert (p["base_holes"], p["upright_holes"]) == (2, 2)


@pytest.mark.parametrize("text", ["a storage box with a 3mm floor", "a storage box with ventilation slots", "a storage box with 4 screw posts", "a box for my tools with a removable top", "a toy box with a sliding top"])
def test_a_box_with_an_enclosures_features_is_the_enclosure(text):
    assert ask(text).spec["template"] == "enclosure"


@pytest.mark.parametrize("text,base,upright", [
    ("remove the holes in the base and add a hole in the wall", 0, 3), ("put 3 holes in the bottom and none on the back", 3, 0), ("no holes on the wall and 3 on the base", 3, 0),
    ("add another hole to the base", 3, 2), ("add two holes to the wall", 2, 4), ("add a hole in the wall", 2, 3), ("only put holes in the wall and make it wider", 0, 2)])
def test_the_holes_of_both_legs_in_one_edit(text, base, upright):
    cur = R.interpret("a shelf bracket 100 mm tall and 100 mm deep", None).spec
    r = R.interpret(text, cur)
    assert r.spec, (r.action.explanation, r.errors)
    assert (r.spec["params"]["base_holes"], r.spec["params"]["upright_holes"]) == (base, upright)


@pytest.mark.parametrize("text,template,want,note", [
    ("a storage box with 4 screw posts", "enclosure", {"screw_hole_diameter": 2.5}, None),
    ("a box with six screw posts", "enclosure", {"screw_hole_diameter": 2.5}, "not 6"),
    ("an enclosure with 2 screw holes", "enclosure", {"screw_hole_diameter": 2.5}, "not 2"),
    ("an enclosure with 3 cable holes", "enclosure", {"cable_hole_diameter": 8}, "not 3"),
    ("an enclosure with two 6 mm cable holes", "enclosure", {"cable_hole_diameter": 6, "screw_hole_diameter": 2.5}, "not 2"),
    ("an enclosure with 2 cable holes 6 mm wide", "enclosure", {"cable_hole_diameter": 6, "screw_hole_diameter": 2.5}, "not 2"),
    ("an enclosure with a 5 mm cable hole", "enclosure", {"cable_hole_diameter": 5}, None),
    ("a raspberry pi box with 5 usb holes", "enclosure", {"cable_hole_diameter": 12}, "not 5"),
    ("a plate with 2 rows of 3 holes", "mounting_plate", {"pattern": "grid", "grid_rows": 2, "grid_cols": 3}, None),
    ("a plate 120x80x5 with 2 rows of 4 m4 holes", "mounting_plate", {"pattern": "grid", "grid_rows": 2, "grid_cols": 4, "pattern_hole_diameter": 4.5}, None),
    ("a bracket with 3 ribs", "bracket", {"gusset": True}, "not 3"),
    ("a gear with 5 spokes", "spur_gear", {"lightening_holes": 5}, "no spokes")])
def test_a_number_of_things_is_no_size(text, template, want, note):
    r = R.interpret(text, None)
    assert r.spec and r.spec["template"] == template, (r.action.explanation, r.errors)
    assert {k: r.spec["params"][k] for k in want} == want
    assert note is None or any(note in a for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("text,hooks,spacing", [("a coat rack", 5, 30), ("a coat rack with six hooks", 6, 30), ("a hat rack", 5, 30), ("a rack with 4 hooks", 4, 30),
                                                 ("a key rack 300 mm long", 5, 65), ("a key rack 200 mm long with four pegs", 4, 53.3), ("a key rack 20 cm wide with 5 hooks", 5, 40), ("a coat rack 250 mm wide with 4 hooks", 4, 70)])
def test_racks_with_pegs(text, hooks, spacing):
    from forge import everyday

    r = R.interpret(text, None)
    recipe, p = everyday.recipe_of(r.spec)[:2]
    assert recipe.id == "key_rack" and (round(p["hooks"]), round(p["spacing"], 3)) == (hooks, spacing), r.action.explanation


@pytest.mark.parametrize("text", ["a standing coat rack", "a tool rack with 4 hooks", "a gear rack", "a coat rack stand"])
def test_other_racks_are_not_the_key_rack(text):
    assert R.interpret(text, None).spec is None


def test_counts_in_an_edit_of_a_box():
    cur = R.interpret("an enclosure", None).spec
    r = R.interpret("add 3 cable holes", cur)
    assert r.spec and r.spec["params"]["cable_hole_diameter"] == 8 and any("not 3" in a for a in r.action.assumptions), (r.action.explanation, r.errors)


@pytest.mark.parametrize("text,name,times", [
    ("two phone stands", "phone_stand", "2 times"), ("make me 3 pen holders", "pen_holder", "3 times"), ("two dog tags that say REX", "name_tag", "2 times"), ("10 keychains that say MATT", "name_tag", "10 times"),
    ("6 coasters", "coaster", "6 times"), ("5 snowflakes", "snowflake", "5 times"), ("4 m4 standoffs 10 mm long", "standoff", "4 times"),
    ("two small brackets", "bracket", "2 times"), ("2 boxes", "enclosure", "2 times"), ("a few vases", "flower_vase", None), ("three wall hooks", "wall_hook", "3 times")])
def test_several_of_one_thing(text, name, times):
    from forge import everyday

    r = R.interpret(text, None)
    assert r.spec, (r.action.explanation, r.errors)
    made = everyday.recipe_of(r.spec)
    assert (made[0].id if made else r.spec["template"]) == name
    assert times is None or sum(times in a for a in r.action.assumptions) == 1, r.action.assumptions


@pytest.mark.parametrize("text,name", [("a ring that fits my finger", "ring"), ("a gift tag that says To Mom", "name_tag"), ("a gift tag for Ana", "name_tag")])
def test_gift_tags_and_rings(text, name):
    from forge import everyday

    assert everyday.recipe_of(R.interpret(text, None).spec)[0].id == name


@pytest.mark.parametrize("text", ["2 inch dreidels", "20 teeth gears", "a plate with 4 holes", "a bracket with two holes on each leg", "two bags"])
def test_a_size_is_not_a_number_of_things(text):
    assert not any("Print it" in a and "times" in a for a in R.interpret(text, None).action.assumptions)


@pytest.mark.parametrize("text", ["two gears with a 3:1 ratio", "two gears, 3:1", "two gears that mesh", "a pair of gears", "two meshing gears 20 and 40 teeth", "2 gears 20 to 40 teeth"])
def test_parts_that_work_together_are_not_one_part_made_twice(text):
    from forge import phrasing

    assert phrasing.plainer(text, None) == (text, [])


@pytest.mark.parametrize("text,template", [("two gears", "gear_pair"), ("two gears with 20 and 40 teeth", "gear_pair"), ("two gears with a 3:1 ratio", "gear_pair"),
                                           ("two pulleys and a belt", "belt_drive"), ("two pulleys 20 and 40 teeth", "belt_drive")])
def test_two_gears_or_pulleys_are_a_pair(text, template):
    assert R.interpret(text, None).spec["template"] == template


@pytest.mark.parametrize("text", ["will it hold two bags weighing 3 kg each and a coat?", "will it hold 3 bags weighing 4 kg in total plus a coat?", "will it hold two 3 kg bags each, and my jacket?",
                                  "will it hold 4 kg in total and another bag?", "will it hold two 3 kg bags and a coat?", "will it hold a 5 kg bag and a jacket?", "will it hold two 3 kg bags and groceries?"])
def test_a_second_thing_without_a_weight_is_asked_about(text):
    r = R.interpret(text, R.interpret("a shelf bracket", None).spec)
    assert r.action.action == "clarify" and "total" in r.action.explanation, r.action.explanation


@pytest.mark.parametrize("text,kg", [("will it hold 3 bags weighing 4 kg in total including a coat?", 4), ("will it hold two bags weighing 3 kg each?", 6), ("will it hold 4 kg in total?", 4), ("will it hold 4 kg of books and tools?", 4), ("will it hold 5 kg, the load at the end?", 5), ("simulate 5 kg and the result in PETG", 5),
                                     ("will it hold 5 kg and not break?", 5),
                                     ("will it hold two 3 kg bags and how much does it bend?", 6)])
def test_one_weight_is_still_checked(text, kg):
    r = R.interpret(text, R.interpret("a shelf bracket", None).spec)
    assert r.action.action == "simulate" and abs(r.action.load_n - kg * 9.81) < 0.01, r.action.explanation


@pytest.mark.parametrize("text,port,pilot", [
    ("what if I add 3 cable holes?", 8, 2.5), ("add 2 cable holes, please", 8, 2.5), ("add 3 cable holes and make it wider", 8, 2.5), ("add 2 cable holes and 4 screw posts", 8, 2.5),
    ("add 4 screw posts, please", 0, 2.5), ("add a 6 mm cable hole and make it wider", 6, 2.5)])
def test_counts_in_any_edit_of_a_box(text, port, pilot):
    r = R.interpret(text, R.interpret("an enclosure", None).spec)
    p = (r.spec or R.interpret("an enclosure", None).spec)["params"]
    assert p["screw_hole_diameter"] == pilot and p["cable_hole_diameter"] in (0, port), (r.action.explanation, p)


@pytest.mark.parametrize("text", ["an enclosure with 0 cable holes", "a case with 0 cable openings", "a box with 0 usb ports"])
def test_no_openings_asked_for_none_made(text):
    assert R.interpret(text, None).spec["params"]["cable_hole_diameter"] == 0


def test_notes_do_not_contradict_the_part():
    for text in ("a box with 3 screw posts and no bosses", "a bracket with 3 ribs and no gusset"):
        r = R.interpret(text, None)
        assert not any("not 3" in a for a in r.action.assumptions), r.action.assumptions


@pytest.mark.parametrize("text,words", [('a sign that says "6 spoke wheel"', "6 spoke wheel"), ('a sign that says "gift tag for Ana"', "gift tag for Ana"), ('a coaster that says "4-spoked gear"', "4-spoked gear"), ("a sign 'gift tag for Mom'", "gift tag for Mom"), ("a sign '6 spoke wheel'", "6 spoke wheel")])
def test_quoted_words_stay(text, words):
    from forge import phrasing

    assert words in phrasing.plainer(text, None)[0]


def test_an_apple_watch_stand_says_it_has_no_charger():
    assert any("no place for a charger" in a for a in R.interpret("an apple watch stand", None).action.assumptions)
    assert not any("charger" in a for a in R.interpret("a watch stand", None).action.assumptions)


@pytest.mark.parametrize("text,made", [
    ("a paint brush holder", "pen_holder"), ("a brush holder", "pen_holder"), ("a makeup brush holder", "pen_holder"), ("a holder for my toothbrush and toothpaste", "pen_holder"), ("a holder for my paint brushes", "pen_holder"),
    ("something to hold a book open", "book_stand"), ("something that holds my cookbook open", "book_stand"), ("something to organize my desk drawer", "storage_bin"), ("a drawer organizer", "storage_bin"),
    ("drawer dividers", "storage_bin"), ("a stand for my vinyl records", "bookend"), ("a candle holder for a 22 mm candle", "candlestick"), ("a phone stand but bigger", "phone_stand"),
    ("a bigger phone stand", "phone_stand"), ("a smaller book stand", "book_stand")])
def test_other_names_for_things_forge_makes(text, made):
    r = R.interpret(text, None)
    assert r.spec and not r.errors and E.recipe_of(r.spec)[0].id == made, r.action.explanation
    assert made != "bookend" or any("Print two" in a for a in r.action.assumptions)


def test_the_candle_decides_the_socket():
    assert E.recipe_of(R.interpret("a candle holder for a 20 mm candle", None).spec)[1]["diameter"] == 20


@pytest.mark.parametrize("text,made", [
    ("a stand for my nintendo switch", "console_stand"), ("a holder for my game console", "console_stand"), ("a holder for my glasses", "glasses_holder"), ("a stand for my sunglasses", "glasses_holder"),
    ("a mold for soap", "soap_mold"), ("a stencil of a star", "star_stencil")])
def test_the_household_batch_in_another_word_order(text, made):
    r = R.interpret(text, None)
    assert r.spec and not r.errors and E.recipe_of(r.spec)[0].id == made, r.action.explanation


@pytest.mark.parametrize("text", ["a holder for my light switch cover", "a box for a switch", "a stand for a wine glass"])
def test_a_switch_on_the_wall_and_a_wine_glass_are_other_things(text):
    r = R.interpret(text, None)
    made = E.recipe_of(r.spec) if r.spec else None
    assert not made or made[0].id not in ("console_stand", "glasses_holder"), r.action.explanation


@pytest.mark.parametrize("text", ["conical washer", "a brake washer", "a hand washer", "a bottle washer", "a motor washer", "a holder for a switch", "a switch holder", "a stand for a switch", "a dice tower",
                                  "a toy for my baby", "a toy for a toddler"])
def test_ambiguous_names_are_not_guessed(text):
    """Review of release 3: none of these may become an M6 washer, a console stand or a toy with small parts."""
    assert R.interpret(text, None).spec is None


@pytest.mark.parametrize("text", ["a washer", "make me a plain washer", "washer for a bolt"])
def test_a_washer_and_nothing_else_is_the_m6(text):
    assert any("ISO 7089" in a for a in R.interpret(text, None).action.assumptions)


@pytest.mark.parametrize("text", ["a game for my baby boy", "a toy for my baby girl", "a gift for my baby sister", "something for my toddler", "a game for a newborn"])
def test_nothing_is_picked_for_a_baby_whatever_the_dice_say(text):
    for seed in range(12):
        random.seed(seed)
        assert R.interpret(text, None).spec is None


@pytest.mark.parametrize("text", ["M6 conical washer", "an M8 countersunk washer", "M6 cup washer", "M6 washer with a cone seat", "washer with a cone seat"])
def test_a_shaped_washer_is_not_a_flat_one(text):
    r = R.interpret(text, None)
    assert r.spec is None and r.action.explanation


@pytest.mark.parametrize("text,od,hole,thick", [
    ("M4 washer for a cup holder screw", 9, 4.3, .8), ("washer 20 mm OD 8 mm ID 2 mm thick for a cup holder screw", 20, 8, 2), ("M8 washer for a tapered leg", 16, 8.4, 1.6),
    ("M6 washer for a traffic cone", 12, 6.4, 1.6), ("M10 washer for a countersunk screw", 20, 10.5, 2), ("washer for a cup hook M6", 12, 6.4, 1.6),
    ("M8 washer 2 mm thick", 16, 8.4, 2), ("M4 washer 1.5 mm thick", 9, 4.3, 1.5), ("M6 washer", 12, 6.4, 1.6), ("M4 washer for a conical spring", 9, 4.3, .8), ("M8 washer for a 30 mm thick plate", 16, 8.4, 1.6),
    ("M6 washer for a 10 mm wide slot", 12, 6.4, 1.6), ("washer for a bolt, 8 mm hole, 20 mm outside, 2 mm thick", 20, 8, 2)])
def test_what_a_washer_is_for_does_not_change_the_washer(text, od, hole, thick):
    """Third review of release 3."""
    from forge.engine import build_design
    spec = R.interpret(text, None).spec
    a = build_design(spec)["analysis"]
    assert sorted(a["totals"]["bbox_size"]) == pytest.approx([thick, od, od], abs=.02)
    assert a["totals"]["volume_mm3"] == pytest.approx(math.pi/4*(od**2 - hole**2)*thick, rel=.005)


def test_a_washer_without_a_hole_size_is_asked_about():
    r = R.interpret("washer 20 mm outside 2 mm thick", None)
    assert r.spec is None and "hole" in r.action.explanation


def test_a_washer_beside_a_plate_puts_no_hole_in_the_plate():
    """Fourth review of release 3."""
    from forge.engine import build_design
    spec = R.interpret("round plate 80 mm diameter 5 mm thick with an M6 washer", None).spec
    assert build_design(spec)["analysis"]["totals"]["volume_mm3"] == pytest.approx(math.pi/4*80**2*5, rel=.002)


def test_an_unlisted_bolt_size_is_asked_about():
    r = R.interpret("M7 washer 2 mm thick", None)
    assert r.spec is None and "hole" in r.action.explanation


def test_the_washer_question_names_the_size_that_is_missing():
    """Fifth review of release 3."""
    said = R.interpret("washer for a bolt 20 mm outside 2 mm thick", None).action.explanation
    assert "hole diameter" in said and "outside diameter" not in said
    r = R.interpret("M6 bolt 30 mm long with an M8 washer", None)
    assert "for M8" in " ".join([r.action.explanation, *r.action.assumptions])
