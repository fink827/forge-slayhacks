"""Offline (no-key) parser regression corpus: realistic create and edit prompts.

Each case lists only the fields the prompt states; everything else must stay at its default.
Every accepted result must also pass full spec validation.
"""
import json

import pytest
from chips import chips as ui_chips

from forge.ai import RuleInterpreter
from forge.spec import default_spec, resolve
from forge.templates import TEMPLATES

R = RuleInterpreter()

CREATE = [
    ("I need a wheel for a robot, 80mm across and 20 mm thick, 5mm hex shaft", "wheel",
     {"diameter": 80, "width": 20, "bore_type": "hex", "bore_diameter": 5}),
    ("Make a 3 inch wheel with a 1/4 inch bore", "wheel", {"diameter": 76.2, "bore_diameter": 6.35}),
    ("wheel 100mm diameter 25mm wide with 6 lightening holes and a TPU tire", "wheel",
     {"diameter": 100, "width": 25, "lightening_holes": 6, "include_tire": True}),
    ("Design a caster wheel, 50 mm, 8 mm round bore, PETG", "wheel",
     {"diameter": 50, "bore_type": "round", "bore_diameter": 8}),
    ("Make a 72mm wheel in aluminium", "wheel", {"diameter": 72}),
    ("Make a spur gear with 30 teeth, module 1.5, 8mm bore", "spur_gear",
     {"teeth": 30, "module": 1.5, "bore_diameter": 8}),
    ("Create a 20 tooth gear, mod 2, 10 mm face width, 6 mm D shaft", "spur_gear",
     {"teeth": 20, "module": 2, "face_width": 10, "bore_diameter": 6, "bore_type": "d_shaft"}),
    ("Make a gear with 40 teeth and a hub", "spur_gear", {"teeth": 40, "hub_diameter": 16}),
    ("Design a 3:1 gear pair on a base plate", "gear_pair", {"gear_teeth": 54, "base_plate": True}),
    ("Make an L bracket 50 x 40 x 20 mm, 4mm thick, with M4 holes and a gusset", "bracket",
     {"base_length": 50, "upright_height": 40, "width": 20, "thickness": 4, "hole_diameter": 4.5, "gusset": True}),
    ("I want a corner bracket 60mm by 60mm with slotted holes", "bracket",
     {"base_length": 60, "upright_height": 60, "slotted_holes": True}),
    ("Create a shelf bracket with 2 holes on each leg, M5", "bracket",
     {"base_holes": 2, "upright_holes": 2, "hole_diameter": 5.5}),
    ("Design an electronics enclosure 100 x 60 x 40 mm with a lid, 2 mm walls and vent slots", "enclosure",
     {"length": 100, "width": 60, "height": 40, "lid": True, "wall": 2, "vent_slots": 8}),
    ("Make a project box for an Arduino Uno, 80x60x30mm, with a USB opening", "enclosure",
     {"length": 80, "width": 60, "height": 30, "cable_hole_diameter": 12}),
    ("box 120 x 80 x 50 with screw bosses for M3 and 10 vent slots", "enclosure",
     {"length": 120, "width": 80, "height": 50, "bosses": True, "screw_hole_diameter": 2.5, "vent_slots": 10}),
    ("Make a 5mm to 8mm shaft coupler with set screws", "shaft_coupler", {"bore_a_diameter": 5, "bore_b_diameter": 8}),
    ("Design a flexible coupling for a 6 mm motor shaft and an 8 mm lead screw", "shaft_coupler",
     {"bore_a_diameter": 6, "bore_b_diameter": 8}),
    ("Create a clamp-style coupler 5 mm to 5 mm, 25 mm long", "shaft_coupler",
     {"bore_a_diameter": 5, "bore_b_diameter": 5, "clamp_slot": True, "length": 25}),
    ("Make a NEMA 17 motor mount plate, 5 mm thick", "mounting_plate",
     {"pattern": "grid", "grid_spacing_x": 31, "center_hole_diameter": 22.5, "thickness": 5}),
    ("Design a 100 x 100 x 4 mm mounting plate with M4 corner holes and countersinks", "mounting_plate",
     {"length": 100, "width": 100, "thickness": 4, "countersink": True, "corner_hole_diameter": 4.5}),
    ("plate with 6 holes on a bolt circle and a 22 mm center hole", "mounting_plate",
     {"pattern": "circular", "circle_count": 6, "center_hole_diameter": 22}),
    ("Make a 60 tooth GT2 pulley with an 8mm bore", "timing_pulley", {"profile": "gt2", "teeth": 60, "bore_diameter": 8}),
    ("HTD 5M pulley, 24 teeth, 15mm belt, 12 mm bore, no flanges", "timing_pulley",
     {"profile": "htd5m", "teeth": 24, "belt_width": 15, "bore_diameter": 12, "flanges": False}),
    ("Make a GT2 idler pulley with 16 teeth for a 9 mm belt and a 5 mm bore", "timing_pulley",
     {"teeth": 16, "belt_width": 9, "bore_diameter": 5}),
    ("Design a bearing holder for a 6201 bearing with a square flange and M5 bolts", "bearing_housing",
     {"bearing": "6201", "style": "flange_square", "bolt_diameter": 5.5}),
    ("Make a flange bearing housing for a 608, 4 bolts M4", "bearing_housing",
     {"bearing": "608", "style": "flange_round", "bolt_count": 4, "bolt_diameter": 4.5}),
    ("pillow block bearing 6204 with M6 holes", "bearing_housing", {"bearing": "6204", "style": "pillow_block"}),
    # a standoff used to be built as a custom cylinder; the standoff template owns the word now
    ("Make a standoff 8mm diameter 20mm tall with a 3mm hole", "standoff",
     {"shape": "round", "across": 8, "length": 20, "kind": "spacer", "size": "m3"}),
    ("Make a spacer tube 12 mm OD, 6 mm ID, 15 mm long", "custom",
     {"base_shape": "tube", "diameter": 12, "inner_diameter": 6, "height": 15}),
    ("Design a washer 20 mm OD with an 8.4 mm hole, 2 mm thick", "custom",
     {"base_shape": "cylinder", "diameter": 20, "height": 2}),
    ("Make a 100 x 20 x 5 mm bar with a row of 6 M3 holes 15 mm apart", "custom",
     {"length": 100, "width": 20, "height": 5}),
    # the 2026-11-10 part types, phrased the ways a person might type them (brief B1, task 3)
    ('NEMA 17 motor mount assembly', 'motor_mount', {}),
    ('motor mount for a nema17 stepper with a 6 mm plate', 'motor_mount', {'plate_thickness': 6}),
    ('Make a stepper motor bracket for NEMA 17 with an 8mm output shaft 80 mm long', 'motor_mount', {'shaft_diameter': 8, 'shaft_length': 80}),
    ('a nema 17 mount, 5mm thick plate, no gussets', 'motor_mount', {'plate_thickness': 5, 'gussets': False}),
    ('Design a motor mount assembly with a 10 mm shaft', 'motor_mount', {'shaft_diameter': 10}),
    ('nema 17 motor mount with M5 base screws', 'motor_mount', {'base_screw': 'm5'}),
    ('Make a NEMA 17 stepper mount with a 30 mm coupler', 'motor_mount', {'coupler_length': 30}),
    ('motor mount assembly, 4mm plate, 50 mm motor body', 'motor_mount', {'plate_thickness': 4, 'motor_length': 50}),
    ('sheet metal bracket', 'sheet_metal_bracket', {}),
    ('a bent sheet metal bracket 3 mm thick', 'sheet_metal_bracket', {'thickness': 3}),
    ('Make a sheet-metal angle 60 mm wide with 40 and 25 mm flanges', 'sheet_metal_bracket', {'width': 60, 'flange_a': 40, 'flange_b': 25}),
    ('sheet metal bracket bent to 120 degrees', 'sheet_metal_bracket', {'bend_angle': 120}),
    ('an aluminium sheet metal bracket, 1.5mm sheet, 3 mm bend radius', 'sheet_metal_bracket', {'thickness': 1.5, 'bend_radius': 3}),
    ('sheet metal bracket with no holes', 'sheet_metal_bracket', {'holes_a': 0, 'holes_b': 0}),
    ('Make a sheet metal L bracket 2mm thick, 80mm wide, with 3 holes in each flange', 'sheet_metal_bracket', {'thickness': 2, 'width': 80, 'holes_a': 3, 'holes_b': 3}),
    ('laser cut and bent bracket from 1 mm steel, K factor 0.33', 'sheet_metal_bracket', {'thickness': 1, 'k_factor': 0.33}),
    ('sheet metal bracket with M5 holes', 'sheet_metal_bracket', {'hole_diameter': 5.5}),
    ('snap fit clip', 'snap_fit', {}),
    ('a snap-fit hook 25 mm long', 'snap_fit', {'length': 25}),
    ('Make a cantilever snap fit 15mm long and 1.5 mm thick', 'snap_fit', {'length': 15, 'thickness': 1.5}),
    ('snap fit with a 1 mm undercut in PLA', 'snap_fit', {'undercut': 1}),
    ('Design a snap clip 10 mm wide with a 45 degree lead-in', 'snap_fit', {'width': 10, 'lead_angle': 45}),
    ('snapfit latch 30mm long, 2.5mm thick, 6mm wide', 'snap_fit', {'length': 30, 'thickness': 2.5, 'width': 6}),
    ('snap-fit clip with a 2 mm hook', 'snap_fit', {'undercut': 2}),
    ('a snap fit clip in nylon', 'snap_fit', {}),
    ('hinge', 'hinge', {}),
    ('a butt hinge 60 mm long', 'hinge', {'length': 60}),
    ('Make a hinge with 30 mm leaves and 7 knuckles', 'hinge', {'leaf_width': 30, 'knuckles': 7}),
    ('hinge 50mm long, 4mm thick, with a 4 mm pin', 'hinge', {'length': 50, 'thickness': 4, 'pin_diameter': 4}),
    ('Design a hinge opened to 90 degrees', 'hinge', {'open_angle': 90}),
    ('a 3-knuckle hinge 30 mm long', 'hinge', {'knuckles': 3, 'length': 30}),
    ('hinge with 3 holes per leaf', 'hinge', {'holes': 3}),
    ('a door hinge 80 mm long with 40 mm leaves', 'hinge', {'length': 80, 'leaf_width': 40}),
    ('M3 standoff 10 mm', 'standoff', {'size': 'm3', 'length': 10}),
    ('an M4 hex spacer 15mm long', 'standoff', {'size': 'm4', 'length': 15, 'kind': 'spacer', 'shape': 'hex'}),
    ('round standoff M2.5 x 8 mm', 'standoff', {'size': 'm2.5', 'length': 8, 'shape': 'round'}),
    ('male-female M3 standoff 20 mm', 'standoff', {'size': 'm3', 'length': 20, 'kind': 'male_female'}),
    ('female female M5 standoff 25 mm long', 'standoff', {'size': 'm5', 'length': 25, 'kind': 'female_female'}),
    ('Make an M6 standoff 30 mm tall with real threads', 'standoff', {'size': 'm6', 'length': 30, 'threads': 'helical'}),
    ('standoff for M4 screws, 12 mm long', 'standoff', {'size': 'm4', 'length': 12}),
    ('a 6 mm long M3 spacer', 'standoff', {'size': 'm3', 'length': 6, 'kind': 'spacer'}),
    ('pcb standoff m3 x 10', 'standoff', {'size': 'm3', 'length': 10}),
    ('Make an M10x1.25 bolt 40 mm long', 'threaded_fastener', {'size': 'm10x1.25', 'kind': 'hex_bolt', 'length': 40}),
    ('an M8 x 1 hex bolt, 25 mm', 'threaded_fastener', {'size': 'm8x1', 'kind': 'hex_bolt', 'length': 25}),
    ('5/16-18 bolt 1.5 inch long', 'threaded_fastener', {'size': '5/16_18_unc', 'kind': 'hex_bolt', 'length': 38.1}),
    ('1/2-20 UNF nut', 'threaded_fastener', {'size': '1/2_20_unf', 'kind': 'hex_nut'}),
    ('a 3/8-16 threaded rod 50mm long', 'threaded_fastener', {'size': '3/8_16_unc', 'kind': 'threaded_rod', 'length': 50}),
    ('M12 x 1.25 nut', 'threaded_fastener', {'size': 'm12x1.25', 'kind': 'hex_nut'}),
    ('Make a 1/4-28 UNF bolt 3/4 inch long', 'threaded_fastener', {'size': '1/4_28_unf', 'kind': 'hex_bolt', 'length': 19.05}),
    ('M20x1.5 threaded rod 60 mm', 'threaded_fastener', {'size': 'm20x1.5', 'kind': 'threaded_rod', 'length': 60}),
    ('hex nut 5/16-24', 'threaded_fastener', {'size': '5/16_24_unf', 'kind': 'hex_nut'}),
    ('M24x2 bolt 80mm', 'threaded_fastener', {'size': 'm24x2', 'kind': 'hex_bolt', 'length': 80}),
]


@pytest.mark.parametrize("prompt,tid,expect", CREATE, ids=[c[0][:40] for c in CREATE])
def test_create_corpus(prompt, tid, expect):
    res = R.interpret(prompt, None)
    a = res.action
    assert (a.action, a.template) == ("create", tid), a.explanation
    got = {u.name: u.value for u in a.param_updates}
    for k, v in expect.items():
        assert got.get(k) == (pytest.approx(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v), (k, got)
    assert not res.errors and res.spec and resolve(res.spec).ok


def test_create_features():
    a = R.interpret("Make a 100 x 20 x 5 mm bar with a row of 6 M3 holes 15 mm apart", None).action
    assert json.loads(a.features_json) == [
        {"op": "hole", "x": -37.5, "y": 0, "diameter": 3.4, "depth": 0},
        {"op": "linear_pattern", "target": 1, "count": 6, "dx": 15.0, "dy": 0}]
    a = R.interpret("Design a washer 20 mm OD with an 8.4 mm hole, 2 mm thick", None).action
    assert json.loads(a.features_json) == [{"op": "hole", "x": 0, "y": 0, "diameter": 8.4, "depth": 0}]


EDIT = [
    ("wheel", "make it 10 mm bigger", {"diameter": 75}),
    ("wheel", "double the width", {"width": 30}),
    ("wheel", "scale it up by 50%", {"diameter": 97.5}),
    ("wheel", "make the hub bigger", {"hub_diameter": 17.5}),
    ("wheel", "use a 6mm D shaft", {"bore_diameter": 6}),
    ("wheel", "add 4 M3 mounting holes", {"mounting_holes": 4}),
    ("wheel", "get rid of the tire groove", {"tire_groove": False}),
    ("spur_gear", "add 10 more teeth", {"teeth": 34}),
    ("spur_gear", "two fewer teeth", {"teeth": 22}),
    ("spur_gear", "Add 25% more teeth", {"teeth": 30}),
    ("spur_gear", "25 percent fewer teeth", {"teeth": 18}),
    ("spur_gear", "10% more teeth", {"teeth": 26}),  # 26.4, rounded; the reply says so
    ("enclosure", "add a 6 mm cable hole", {"cable_hole_diameter": 6}),
    ("enclosure", "make it 20 mm taller", {"height": 55}),
    ("timing_pulley", "use an HTD 3M belt", {"profile": "htd3m"}),
    ("timing_pulley", "remove the flanges", {"flanges": False}),
    ("bearing_housing", "thicker walls", {"wall": 5}),
    ("bracket", "3 holes on each leg", {"base_holes": 3, "upright_holes": 3}),
    ("shaft_coupler", "change the second bore to 10 mm", {"bore_b_diameter": 10}),
    ("gear_pair", "use a 20 tooth pinion", {"pinion_teeth": 20}),
    ("gear_pair", "make the ratio 4:1", {"gear_teeth": 72}),
]


@pytest.mark.parametrize("tid,prompt,expect", EDIT, ids=[f"{c[0]}:{c[1]}" for c in EDIT])
def test_edit_corpus(tid, prompt, expect):
    cur = default_spec(tid)
    res = R.interpret(prompt, cur)
    a = res.action
    assert (a.action, a.template) == ("modify", tid), a.explanation
    changed = {c["param"]: c["to"] for c in res.changes}
    for k, v in expect.items():
        assert changed.get(k) == (pytest.approx(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v), (k, changed)
    # nothing the user didn't ask for (wheel mounting holes may also place a bolt circle)
    assert set(changed) - set(expect) <= {"mounting_hole_diameter", "mounting_hole_pcd", "tire_groove"}, changed


def test_edit_negation_and_no_change():
    cur = default_spec("enclosure")
    cur["params"]["vent_slots"] = 6
    res = R.interpret("remove the vents", cur)
    assert [(c["param"], c["to"]) for c in res.changes] == [("vent_slots", 0)]
    res = R.interpret("add a lid", default_spec("enclosure"))
    assert res.changes == [] and "already on" in res.action.explanation


def test_edit_does_not_switch_part_type():
    res = R.interpret("add a base plate", {**default_spec("gear_pair"), "params": {**default_spec("gear_pair")["params"], "base_plate": False}})
    assert res.action.template == "gear_pair" and res.changes[0]["param"] == "base_plate"
    res = R.interpret("now design a bracket", default_spec("wheel"))
    assert (res.action.action, res.action.template) == ("create", "bracket")


def test_custom_feature_edits_with_positions():
    cur = default_spec("custom")
    res = R.interpret("add a 4 mm hole at x=10 y=-5", cur)
    assert json.loads(res.action.features_json) == [{"op": "hole", "x": 10.0, "y": -5.0, "diameter": 4.0, "depth": 0}]
    assert "Ø4 mm through hole at (10, -5)" in res.action.explanation
    res = R.interpret("add a 10 x 10 mm pocket 3 mm deep", cur)
    assert json.loads(res.action.features_json) == [
        {"op": "pocket", "x": 0, "y": 0, "length": 10.0, "width": 10.0, "depth": 3.0}]
    assert not any(c["param"] in ("length", "width") for c in res.changes)


def test_unsupported_stays_honest():
    # until 2026-12-16: "Make me a phone stand", "Design a knob". Both are built now (forge/everyday.py, tests/test_everyday.py)
    assert R.interpret("Design a lamp shade", None).spec["name"] == "Lampshade"
    # until 2026-12-17: "Make me a teapot". It is built now (forge/everyday_toys3.py), as a solid model that holds nothing
    assert R.interpret("Make me a teapot", None).spec["name"] == "Teapot"
    for p in ("Design a floor lamp",):
        assert R.interpret(p, None).action.action == "unsupported"


CHIPS = [(tid, chip) for tid, said in ui_chips().items() for chip in said]


@pytest.mark.parametrize("tid,chip", CHIPS, ids=[f"{t}:{c}" for t, c in CHIPS])
def test_every_ui_suggestion_chip_works_offline(tid, chip):
    cur = default_spec(tid)
    if tid == "custom":
        cur["params"]["base_shape"] = "box"
    res = R.interpret(chip, cur)
    a = res.action
    assert a.action in ("modify", "simulate", "optimize"), (chip, a.action, a.explanation)
    if a.action == "modify":
        assert res.changes and not res.errors, (chip, res.errors, a.explanation)


# ----------------------------------------------------------------------------- refusals (P1)
ALLIGATOR = "Create a lifelike alligator statue with segmented plates along its back and a long tail"


def test_a_part_type_named_in_passing_does_not_decide_the_request():
    """The original bug: "…segmented plates…" in a request for an alligator statue built a
    mounting plate. (The exact wording wasn't recorded; this prompt has the same shape.)"""
    for prompt in (ALLIGATOR, "alligator statue with segmented plates", "build me a dragon egg holder with a gear",
                   "make a phone stand with a plate"):
        res = R.interpret(prompt, None)
        assert res.action.action == "unsupported" and res.spec is None, prompt
        assert "only as a detail of something else" in res.action.explanation
        assert "Offline rule-based parser" in res.action.explanation      # it never poses as the AI
    exp = R.interpret(ALLIGATOR, None).action.explanation
    assert "“lifelike alligator statue”" in exp and "Did you want the Mounting Plate on its own?" in exp
    assert "“plate”" in exp and "Mounting Plate" in exp


def test_an_unknown_word_next_to_a_real_part_is_built_and_reported():
    res = R.interpret("make a gator bracket", None)
    assert res.action.action == "create" and res.action.template == "bracket" and res.spec
    assert res.action.assumptions == ["Not understood, so ignored: gator."]
    res = R.interpret("Make a sturdy bracket 60 mm wide for my bookshelf", None)
    assert res.action.template == "bracket" and res.spec["params"]["width"] == 60
    assert "Not understood, so ignored: sturdy, bookshelf." in res.action.assumptions
    # edits report unknown words too, and still apply what they understood
    res = R.interpret("make it 10 mm wider and more gnarly", default_spec("bracket"))
    assert res.action.action == "modify" and any("gnarly" in a for a in res.action.assumptions)


def test_ordinary_requests_report_nothing_ignored():
    from forge.ai import request_subject, unknown_words

    for tpl in TEMPLATES.values():
        res = R.interpret(tpl.example_prompt, None)
        assert res.action.action == "create", (tpl.id, res.action.explanation)
        assert not any(a.startswith("Not understood") for a in res.action.assumptions), (tpl.id, res.action.assumptions)
    # across the whole create corpus no prompt contains a word the parser has no use for
    flagged = {}
    for prompt, tid, _ in CREATE:
        notes = [a for a in R.interpret(prompt, None).action.assumptions if a.startswith("Not understood")]
        if notes:
            flagged[prompt] = notes[0]
    # (until 2026-11-30 also "a project box for an Arduino Uno, …": the board is read now and its fit
    # checked, see test_judge_followups.py)
    # (until 2026-12-17 also "a shelf bracket …": a shelf is what the bracket is for)
    assert flagged == {}
    assert request_subject(" make me a lifelike alligator statue with plates ") == "lifelike alligator statue"
    assert request_subject(" i need a pulley for a 6 mm belt ") == "pulley"
    assert unknown_words("a gear with 24 teeth and a d-shaft bore") == []


def test_every_start_screen_example_builds():
    """The example prompts on the app's start screen (frontend/src/components/Workspace.tsx) must
    each create a valid part with the offline parser, with nothing reported as ignored."""
    import os
    import re

    from forge.ai import apply_action

    path = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "Workspace.tsx")
    if not os.path.exists(path):
        pytest.skip("frontend sources are not next to the backend here")
    src = open(path, encoding="utf-8").read()
    start = src.index("const EXAMPLES = [")
    prompts = re.findall(r'^\s*"(.*)",$', src[start:src.index("];", start)], re.M)
    assert len(prompts) >= 16
    kinds = set()
    for p in prompts:
        res = R.interpret(p, None)
        assert res.action.action == "create", (p, res.action.explanation)
        spec, errors = apply_action(res.action, None)
        assert not errors and resolve(spec).ok, (p, errors)
        assert not any(a.startswith("Not understood") for a in res.action.assumptions), (p, res.action.assumptions)
        kinds.add(res.action.template)
    assert {"motor_mount", "sheet_metal_bracket", "snap_fit", "hinge", "standoff", "threaded_fastener", "gear_pair"} <= kinds
