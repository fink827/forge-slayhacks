# An MCP client session with FORGE Systems

Recorded 2026-12-08 by `backend/scripts/systems_mcp_session.py` over HTTP against a local FORGE server (code on top of commit [revision omitted]). No language model took part: a script made these tool calls, in this order. The client is the one FORGE's benchmark uses (`forge/bench/mcp_client.py`). No website ran beside this server, so the `view_url` of step 10 was not opened; the package link was.

Trimmed for reading: whole specs are replaced by their size, the format text is cut, hardware shows three fields, and passing checks are shown without their formula and assumptions (every result carries them). Nothing else is changed.

`initialize` → FORGE, protocol 2025-06-18. `tools/list` → 21 tools: `list_part_types`, `describe_part_type`, `build_part`, `check_strength`, `fix_warnings`, `save_design`, `check_requirements`, `size_for_load`, `start_generative`, `generative_status`, `check_assembly`, `flat_pattern`, `compare_designs`, `natural_frequencies`, `list_example_systems`, `list_hardware`, `describe_system_format`, `build_system`, `change_system`, `check_system_strength`, `save_system`.

## 1. What is there

`list_example_systems`
```json
{}
```
Result, 0.0 s:
```json
{"ok": true,
 "examples": [
  {"id": "robot_chassis", "name": "Two-wheel robot base", "duty": {"kind": "wheeled_base", "drives": [{"motor": "motor_l", "wheel": "wheel_l"}, {"motor": "motor_r", "wheel": "wheel_r"}], "supports": ["skid_front", "skid_rear"], "up": "deck.top", "payload_kg": 1.0, "payload_on": "deck.top", "payload_height": 40.0, "slope_deg": 5.0, "speed_m_s": 0.3, "accel_m_s2": 0.5}, "parts": [{"id": "deck", "name": "Deck", "is": "mounting_plate", "kind": "made"}, {"id": "skid_front", "name": "Front skid", "is": "custom", "kind": "made"}, {"id": "skid_rear", "name": "Rear skid", "is": "custom", "kind": "made"}, {"id": "bracket_l", "name": "Left motor bracket", "is": "bracket", "kind": "made"}, {"id": "motor_l", "name": "Left motor", "is": "stepperonline_17hs19_2004s1", "kind": "purchased"}, {"id": "wheel_l", "name": "Left wheel", "is": "wheel", "kind": "made"}, {"id": "bracket_r", "name": "Right motor bracket", "is": "bracket", "kind": "made"}, {"id": "motor_r", "name": "Right motor", "is": "stepperonline_17hs19_2004s1", "kind": "purchased"}, {"id": "wheel_r", "name": "Right wheel", "is": "wheel", "kind": "made"}]},
  {"id": "gear_reduction", "name": "Single-stage gear reduction", "duty": {"kind": "gear_drive", "motor": "motor", "pinion": "pinion", "gear": "gear", "output": "shaft", "load_torque_ncm": 50.0, "efficiency": 0.9}, "parts": [{"id": "back", "name": "Back plate", "is": "custom", "kind": "made"}, {"id": "front", "name": "Front plate", "is": "custom", "kind": "made"}, {"id": "motor", "name": "Motor", "is": "stepperonline_17hs19_2004s1", "kind": "purchased"}, {"id": "pinion", "name": "Pinion", "is": "spur_gear", "kind": "made"}, {"id": "gear", "name": "Output gear", "is": "spur_gear", "kind": "made"}, {"id": "bearing_back", "name": "Back bearing", "is": "bearing_625", "kind": "purchased"}, {"id": "bearing_front", "name": "Front bearing", "is": "bearing_625", "kind": "purchased"}, {"id": "shaft", "name": "Output shaft", "is": "custom", "kind": "made"}, {"id": "spacer_1", "name": "Spacer 1", "is": "custom", "kind": "made"}, {"id": "spacer_2", "name": "Spacer 2", "is": "custom", "kind": "made"}, {"id": "spacer_3", "name": "Spacer 3", "is": "custom", "kind": "made"}, {"id": "spacer_4", "name": "Spacer 4", "is": "custom", "kind": "made"}]},
  {"id": "gripper", "name": "Two-finger gripper", "duty": {"kind": "gripper", "motor": "motor", "drive_gear": "gear_a", "driven_gear": "gear_b", "finger_a": "finger_a", "finger_b": "finger_b", "open_deg": 30.0, "contact_from_tip": 10.0, "object_width": 40.0, "payload_kg": 0.1, "friction": 0.3, "efficiency": 0.9}, "parts": [{"id": "back", "name": "Back plate", "is": "custom", "kind": "made"}, {"id": "front", "name": "Front plate", "is": "custom", "kind": "made"}, {"id": "motor", "name": "Motor", "is": "stepperonline_17hs19_2004s1", "kind": "purchased"}, {"id": "gear_a", "name": "Drive gear", "is": "spur_gear", "kind": "made"}, {"id": "gear_b", "name": "Driven gear", "is": "spur_gear", "kind": "made"}, {"id": "bearing_back", "name": "Back bearing", "is": "bearing_625", "kind": "purchased"}, {"id": "bearing_front", "name": "Front bearing", "is": "bearing_625", "kind": "purchased"}, {"id": "shaft", "name": "Pivot shaft", "is": "custom", "kind": "made"}, {"id": "finger_a", "name": "Finger A", "is": "custom", "kind": "made"}, {"id": "finger_b", "name": "Finger B", "is": "custom", "kind": "made"}, {"id": "spacer_1", "name": "Spacer 1", "is": "custom", "kind": "made"}, {"id": "spacer_2", "name": "Spacer 2", "is": "custom", "kind": "made"}, {"id": "spacer_3", "name": "Spacer 3", "is": "custom", "kind": "made"}, {"id": "spacer_4", "name": "Spacer 4", "is": "custom", "kind": "made"}]}],
 "next": "build_system or change_system with `example` set to an id. Screws are added by the build."}
```

## 2. Purchased parts and their sources

`list_hardware`
```json
{}
```
Result, 0.0 s:
```json
{"ok": true,
 "hardware": [
  {"id": "nema17", "name": "NEMA 17 stepper motor", "source": "NEMA ICS 16, frame size 17 (mounting dimensions)"},
  {"id": "stepperonline_17hs19_2004s1", "name": "StepperOnline 17HS19-2004S1 stepper motor (NEMA 17, 59 N·cm)", "source": "StepperOnline 17HS19-2004S1: dimensional drawing DWG A0842 rev 0, and the maker's product page (omc-stepperonline.com), both read 2026-12-07"},
  {"id": "bearing_625", "name": "Ball bearing 625", "source": "ISO 15 boundary dimensions (radial bearings); abutment diameters: SKF product page 625-2Z (skf.com), read 2026-12-07"},
  {"id": "bearing_626", "name": "Ball bearing 626", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_688", "name": "Ball bearing 688", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_608", "name": "Ball bearing 608", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6000", "name": "Ball bearing 6000", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6001", "name": "Ball bearing 6001", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6002", "name": "Ball bearing 6002", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6200", "name": "Ball bearing 6200", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6201", "name": "Ball bearing 6201", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6202", "name": "Ball bearing 6202", "source": "ISO 15 boundary dimensions (radial bearings)"},
  {"id": "bearing_6204", "name": "Ball bearing 6204", "source": "ISO 15 boundary dimensions (radial bearings)"}],
 "note": "`props` are fixed by `source`: a system can read them in expressions, never set them. `options` can be set in a part's params. Screws are not listed: FORGE picks them from ISO 4762 for each bolt joint."}
```

## 3. How to write a system

`describe_system_format`
```json
{}
```
Result, 0.0 s:
```json
{"ok": true,
 "format": "{\"kind\": \"system\", \"name\": str, \"ground\": <id of the part that stays put>,\n \"parts\": [ {\"id\": lower_snake, \"template\": <template>, \"name\": str, \"material\": <material>, \"params\": {..}}\n          | {\"id\": lower_snake, \"hardware\": <library item>, \"name\": str, \"params\": {<options only>}} ],\n \"links\": [ {\"set\": \"part.param\", \"to\": <number or expression>, \"why\": str} ],\n \"mates\": [ {\"a\": \"part.interface\", \"b\": \"part.interface\", \"kind\": \"against\"|\"align\",\n             \"offset\": <number or expression>, \"dx\": .., \"dy\": .., \"angle\": <degrees>, \"title\": str} ],\n \"joints\": [ {\"kind\": \"bolt\", \"at\": \"part.interface\", \"through\": [part ids], \"into\": <part id or omitted>, \"size\": \"M3\", \"title\": str}\n         […3,428 more characters]",
 "catalogue": "TEMPLATES (made parts). Materials: pla, petg, abs (3D printed), al6061 (machined).\n\nwheel: A wheel whose axis is z, centred on the origin: it spans z = −width/2 … +width/2.\n  param diameter = 65 mm [10–500]\n  param width = 15 mm [3–200]\n  param hub_diameter = 14 mm [4–200]\n  param bore_type = d_shaft one of d_shaft/double_d/round/hex\n  param bore_diameter = 4 mm [1–100]\n  param flat_depth = 0.5 mm [0.1–20]\n  param bore_clearance = 0.1 mm [0–1]\n  param tire_groove = True\n  interface bore (bore): origin (0, 0, 0), z (0.0, 0.0, 1.0), x (1.0, 0.0, 0.0) at the defaults; origin at the middle of the wheel's width\n  interface hub_back (face): origin (0, 0, -7.5), z (0, 0, -1), x (1.0, 0.0, 0.0) at t […8,194 more characters]",
 "example": {"kind": "system", "name": "Motor stand", "ground": "base", "parts": [{"id": "base", "template": "mounting_plate", "name": "Base", "material": "petg", "params": {"length": 90, "width": 70, "thickness": 6, "corner_holes": false}}, {"id": "bracket", "template": "bracket", "name": "Motor bracket", "material": "petg", "params": {"base_length": 50, "thickness": 4, "base_holes": 2, "upright_holes": 0}}, {"id": "motor", "hardware": "nema17", "name": "Motor"}, {"id": "wheel", "template": "wheel", "name": "Wheel", "material": "petg", "params": {"diameter": 60, "width": 15, "bore_type": "round", "tire_groove": false}}], "links": [{"set": "bracket.width", "to": "motor.flange + 4", "why": "2 mm of bracket each side of the motor"}, {"set": "bracket.upright_height", "to": "motor.flange + bracket.thickness + 10", "why": "room under the motor for the heads of the screws that hold the bracket down"}, {"set": "bracket.hole_diameter", "to": 3.4, "why": "ISO 273 medium clearance for M3"}, {"set": "wheel.bore_diameter", "to": "motor.shaft_diameter", "why": "the wheel sits on the motor shaft"}], "mates": [{"a": "base.top", "b": "bracket.base_bottom", "kind": "against", "title": "Bracket on the base"}, {"a": "bracket.upright_inner", "b": "motor.face", "kind": "against", "title": "Motor against the bracket"}, {"a": "motor.shaft", "b": "wheel.bore", "kind": "align", "offset": "motor.shaft_length - wheel.width / 2", "title": "Wheel on the motor shaft"}], "joints": [{"kind": "pass", "at": "motor.pilot", "through": ["bracket"], "clearance": 0.3, "title": "Pilot boss and shaft through the bracket"}, {"kind": "bolt", "at": "motor.mount_1", "through": ["bracket"], "title": "Motor screw 1"}, {"kind": "bolt", "at": "motor.mount_2", "through": ["bracket"], "title": "Motor screw 2"}, {"kind": "bolt", "at": "motor.mount_3", "through": ["bracket"], "title": "Motor screw 3"}, {"kind": "bolt", "at": "motor.mount_4", "through": ["bracket"], "title": "Motor screw 4"}, {"kind": "bolt", "at": "bracket.base_hole_1", "size": "M3", "through": ["bracket"], "into": "base", "title": "Bracket screw 1"}, {"kind": "bolt", "at": "bracket.base_hole_2", "size": "M3", "through": ["bracket"], "into": "base", "title": "Bracket screw 2"}]},
 "notes": ["Send the SystemSpec object itself to build_system as `spec`. If the parts to make what the user wants are not in the catalogue, tell the user so.", "A `custom` part also takes `features`: describe_part_type('custom') lists them.", "list_example_systems with an `example` id gives larger complete specs, including the gripper's duty."]}
```

## 4. Open the robot base

`build_system`
```json
{"example": "robot_chassis"}
```
Result, 14.3 s:
```json
{"ok": true,
 "name": "Two-wheel robot base",
 "checks_summary": "7 pass, 1 warn, 0 fail, 0 unknown",
 "all_pass": false,
 "not_passed": ["Held along the axis: warn"],
 "measured": {"size_mm": [170.0, 160.0, 90.0], "mass_g": 1102.07, "mass_leaves_out": [], "mass_is": "Volume of each solid × its material's density (screws as plain steel cylinders); a purchased part's mass is its datasheet's, placed at the centre of its envelope. ", "center_of_gravity_mm": [0.0, 0.0, 30.57], "how": "size: exact bounding box of the assembled solids"},
 "parts_list": [
  {"item": 1, "part": "Deck", "qty": 1, "ids": ["deck"], "material": "PETG", "process": "3D print", "mass_g": 154.74},
  {"item": 2, "part": "Front skid", "qty": 1, "ids": ["skid_front"], "material": "PETG", "process": "3D print", "mass_g": 2.09},
  {"item": 3, "part": "Rear skid", "qty": 1, "ids": ["skid_rear"], "material": "PETG", "process": "3D print", "mass_g": 2.09},
  {"item": 4, "part": "Motor bracket", "qty": 2, "ids": ["bracket_l", "bracket_r"], "material": "PETG", "process": "3D print", "mass_g": 21.83},
  {"item": 5, "part": "Wheel", "qty": 2, "ids": ["wheel_l", "wheel_r"], "material": "PETG", "process": "3D print", "mass_g": 52.75},
  {"item": 6, "part": "ISO 4762 M3×10", "qty": 4, "ids": ["screw_7", "screw_8", "screw_13", "screw_14"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 7, "part": "ISO 4762 M3×12", "qty": 2, "ids": ["screw_1", "screw_2"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 8, "part": "ISO 4762 M3×8", "qty": 8, "ids": ["screw_3", "screw_4", "screw_5", "screw_6", "screw_9", "screw_10", "screw_11", "screw_12"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 9, "part": "StepperOnline 17HS19-2004S1 stepper motor", "qty": 2, "ids": ["motor_l", "motor_r"], "material": "purchased", "process": "Purchased", "mass_g": 390.0, "source": "StepperOnline 17HS19-2004S1: dimensional drawing DWG A0842 rev 0, and the maker's product page (omc-stepperonline.com), both read 2026-12-07"}],
 "parts_list_note": "mass_g is for one piece; a purchased part without it has no mass on record.",
 "linked_values": {"bracket_l.upright_height": {"value": 56.3, "follows": "motor_l.flange + bracket_l.thickness + 10"}, "skid_front.height": {"value": 8.35, "follows": "wheel_l.diameter / 2 - (bracket_l.upright_height + bracket_l.thickness) / 2 - deck.thickness - 0.5"}, "skid_rear.height": {"value": 8.35, "follows": "skid_front.height"}, "bracket_l.width": {"value": 46.3, "follows": "motor_l.flange + 4"}, "bracket_l.hole_diameter": {"value": 3.4, "follows": "3.4"}, "wheel_l.bore_diameter": {"value": 5.0, "follows": "motor_l.shaft_diameter"}, "wheel_l.hub_diameter": {"value": 14.0, "follows": "max(14, motor_l.shaft_diameter * 2.4)"}, "wheel_l.flat_depth": {"value": 0.5, "follows": "motor_l.shaft_diameter - motor_l.shaft_flat_across"}, "bracket_r.width": {"value": 46.3, "follows": "motor_r.flange + 4"}, "bracket_r.upright_height": {"value": 56.3, "follows": "motor_r.flange + bracket_r.thickness + 10"}, "bracket_r.hole_diameter": {"value": 3.4, "follows": "3.4"}, "wheel_r.bore_diameter": {"value": 5.0, "follows": "motor_r.shaft_diameter"}, "wheel_r.hub_diameter": {"value": 14.0, "follows": "max(14, motor_r.shaft_diameter * 2.4)"}, "wheel_r.flat_depth": {"value": 0.5, "follows": "motor_r.shaft_diameter - motor_r.shaft_flat_across"}, "wheel_r.diameter": {"value": 90.0, "follows": "wheel_l.diameter"}, "wheel_r.width": {"value": 15.0, "follows": "wheel_l.width"}},
 "checks": [
  {"id": "mates", "title": "Mates", "status": "pass", "basis": "measured", "detail": "All 8 mates hold. 8 were measured on the solids (axes in line, clearances, faces touching); the other 0 only place a part.", "gates": true},
  {"id": "interference", "title": "Interference between parts", "status": "pass", "basis": "measured", "detail": "No two parts overlap (294 pairs checked). 6 screws thread into a tap-drill hole; those pairs are checked under Fasteners instead.", "gates": true},
  {"id": "fasteners", "title": "Fasteners", "status": "pass", "basis": "measured", "detail": "Screws: 4 × ISO 4762 M3×10, 2 × ISO 4762 M3×12, 8 × ISO 4762 M3×8. Material under each head and behind each thread is measured on the solids; lengths are picked from ISO 4762. Thread engagement is judged by a rule of thumb, not a strength calculation.", "gates": true},
  {"id": "ground", "title": "Ground contact", "status": "pass", "basis": "measured", "detail": "2 wheels stand on one plane (within 0.05 mm); nothing else reaches below it. skid_front clears the ground by 0.50 mm; skid_rear clears the ground by 0.50 mm.", "gates": true},
  {"id": "coupling", "title": "Wheels on their shafts", "status": "pass", "basis": "calculated", "detail": "Each wheel's D-shaped bore sits on the flat of its motor's shaft (wheel_l: 0.05 mm between the bore's flat and the shaft's; wheel_r: 0.05 mm between the bore's flat and the shaft's; up to 0.15 mm is accepted). How much torque a printed flat carries is not calculated; nothing but the fit keeps the wheel from sliding off the shaft.", "gates": false},
  {"id": "stability", "title": "Tipping", "status": "pass", "basis": "calculated", "detail": "The centre of gravity (2.10 kg with the payload) is 46.8 mm above the ground and 50.7 mm inside the nearest edge of its footprint: it tips beyond a 47.3° slope; the duty asks for 5°.", "gates": false},
  {"id": "drive", "title": "Drive torque", "status": "pass", "basis": "calculated", "detail": "Each of the 2 driven wheels (radius 45.0 mm, measured) needs 7.8 N·cm to move 2.10 kg up 5° while accelerating at 0.5 m/s², and turns at 64 rev/min for 0.3 m/s. The motor's holding torque is 59.0 N·cm, 7.6 times that. A stepper delivers less than its holding torque once it turns, and its torque-speed curve is not on record; the rule of thumb used here asks for 2 times.", "gates": false},
  {"id": "retention", "title": "Held along the axis", "status": "warn", "basis": "measured", "detail": "wheel_l is free away from motor_l (+y); wheel_r is free away from motor_r (−y). Only friction in the fit holds a free part. wheel_l toward motor_l (−y): held by motor_l after 0.00 mm; wheel_r toward motor_r (+y): held by motor_r after 0.00 mm.", "formula": "travel = the shortest chain of gaps between flat faces square to the axis that ends at the grounded part", "assumptions": ["parts joined by a screw move as one; a loose part that is pushed moves along", "friction, press fits and glue are not counted", "only flat faces square to the axis count as a stop; a cone or a rounded edge is not seen", "a bearing is drawn as one solid ring: whether a stop touches only its inner or only its outer ring is not checked", "how much push a stop can take is not calculated"], "gates": false}],
 "spec": "[a SystemSpec with 9 parts, 6,820 characters]",
 "saved": false}
```

## 5. Larger wheels: the skids follow

`change_system`
```json
{"example": "robot_chassis", "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]}
```
Result, 14.5 s:
```json
{"ok": true,
 "accepted": true,
 "changed": [
  {"what": "wheel_l.diameter", "before": 90.0, "after": 100.0}],
 "also_changed": [
  {"what": "skid_front.height", "before": 8.35, "after": 13.35, "because_it_follows": "wheel_l.diameter / 2 - (bracket_l.upright_height + bracket_l.thickness) / 2 - deck.thickness - 0.5"},
  {"what": "skid_rear.height", "before": 8.35, "after": 13.35, "because_it_follows": "skid_front.height"},
  {"what": "wheel_r.diameter", "before": 90.0, "after": 100.0, "because_it_follows": "wheel_l.diameter"}],
 "checks_summary": "7 pass, 1 warn, 0 fail, 0 unknown",
 "all_pass": false,
 "not_passed": ["Held along the axis: warn"],
 "measured": {"size_mm": [170.0, 160.0, 100.0], "mass_g": 1124.56, "mass_leaves_out": [], "mass_is": "Volume of each solid × its material's density (screws as plain steel cylinders); a purchased part's mass is its datasheet's, placed at the centre of its envelope. ", "center_of_gravity_mm": [0.0, 0.0, 30.56], "how": "size: exact bounding box of the assembled solids"},
 "parts_list": [
  {"item": 1, "part": "Deck", "qty": 1, "ids": ["deck"], "material": "PETG", "process": "3D print", "mass_g": 154.74},
  {"item": 2, "part": "Front skid", "qty": 1, "ids": ["skid_front"], "material": "PETG", "process": "3D print", "mass_g": 3.34},
  {"item": 3, "part": "Rear skid", "qty": 1, "ids": ["skid_rear"], "material": "PETG", "process": "3D print", "mass_g": 3.34},
  {"item": 4, "part": "Motor bracket", "qty": 2, "ids": ["bracket_l", "bracket_r"], "material": "PETG", "process": "3D print", "mass_g": 21.83},
  {"item": 5, "part": "Wheel", "qty": 2, "ids": ["wheel_l", "wheel_r"], "material": "PETG", "process": "3D print", "mass_g": 62.53},
  {"item": 6, "part": "ISO 4762 M3×10", "qty": 4, "ids": ["screw_7", "screw_8", "screw_13", "screw_14"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 7, "part": "ISO 4762 M3×16", "qty": 2, "ids": ["screw_1", "screw_2"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 8, "part": "ISO 4762 M3×8", "qty": 8, "ids": ["screw_3", "screw_4", "screw_5", "screw_6", "screw_9", "screw_10", "screw_11", "screw_12"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"},
  {"item": 9, "part": "StepperOnline 17HS19-2004S1 stepper motor", "qty": 2, "ids": ["motor_l", "motor_r"], "material": "purchased", "process": "Purchased", "mass_g": 390.0, "source": "StepperOnline 17HS19-2004S1: dimensional drawing DWG A0842 rev 0, and the maker's product page (omc-stepperonline.com), both read 2026-12-07"}],
 "parts_list_note": "mass_g is for one piece; a purchased part without it has no mass on record.",
 "linked_values": {"bracket_l.upright_height": {"value": 56.3, "follows": "motor_l.flange + bracket_l.thickness + 10"}, "skid_front.height": {"value": 13.35, "follows": "wheel_l.diameter / 2 - (bracket_l.upright_height + bracket_l.thickness) / 2 - deck.thickness - 0.5"}, "skid_rear.height": {"value": 13.35, "follows": "skid_front.height"}, "bracket_l.width": {"value": 46.3, "follows": "motor_l.flange + 4"}, "bracket_l.hole_diameter": {"value": 3.4, "follows": "3.4"}, "wheel_l.bore_diameter": {"value": 5.0, "follows": "motor_l.shaft_diameter"}, "wheel_l.hub_diameter": {"value": 14.0, "follows": "max(14, motor_l.shaft_diameter * 2.4)"}, "wheel_l.flat_depth": {"value": 0.5, "follows": "motor_l.shaft_diameter - motor_l.shaft_flat_across"}, "bracket_r.width": {"value": 46.3, "follows": "motor_r.flange + 4"}, "bracket_r.upright_height": {"value": 56.3, "follows": "motor_r.flange + bracket_r.thickness + 10"}, "bracket_r.hole_diameter": {"value": 3.4, "follows": "3.4"}, "wheel_r.bore_diameter": {"value": 5.0, "follows": "motor_r.shaft_diameter"}, "wheel_r.hub_diameter": {"value": 14.0, "follows": "max(14, motor_r.shaft_diameter * 2.4)"}, "wheel_r.flat_depth": {"value": 0.5, "follows": "motor_r.shaft_diameter - motor_r.shaft_flat_across"}, "wheel_r.diameter": {"value": 100.0, "follows": "wheel_l.diameter"}, "wheel_r.width": {"value": 15.0, "follows": "wheel_l.width"}},
 "checks": [
  {"id": "mates", "title": "Mates", "status": "pass", "basis": "measured", "detail": "All 8 mates hold. 8 were measured on the solids (axes in line, clearances, faces touching); the other 0 only place a part.", "gates": true},
  {"id": "interference", "title": "Interference between parts", "status": "pass", "basis": "measured", "detail": "No two parts overlap (294 pairs checked). 6 screws thread into a tap-drill hole; those pairs are checked under Fasteners instead.", "gates": true},
  {"id": "fasteners", "title": "Fasteners", "status": "pass", "basis": "measured", "detail": "Screws: 4 × ISO 4762 M3×10, 2 × ISO 4762 M3×16, 8 × ISO 4762 M3×8. Material under each head and behind each thread is measured on the solids; lengths are picked from ISO 4762. Thread engagement is judged by a rule of thumb, not a strength calculation.", "gates": true},
  {"id": "ground", "title": "Ground contact", "status": "pass", "basis": "measured", "detail": "2 wheels stand on one plane (within 0.05 mm); nothing else reaches below it. skid_front clears the ground by 0.50 mm; skid_rear clears the ground by 0.50 mm.", "gates": true},
  {"id": "coupling", "title": "Wheels on their shafts", "status": "pass", "basis": "calculated", "detail": "Each wheel's D-shaped bore sits on the flat of its motor's shaft (wheel_l: 0.05 mm between the bore's flat and the shaft's; wheel_r: 0.05 mm between the bore's flat and the shaft's; up to 0.15 mm is accepted). How much torque a printed flat carries is not calculated; nothing but the fit keeps the wheel from sliding off the shaft.", "gates": false},
  {"id": "stability", "title": "Tipping", "status": "pass", "basis": "calculated", "detail": "The centre of gravity (2.12 kg with the payload) is 51.7 mm above the ground and 50.7 mm inside the nearest edge of its footprint: it tips beyond a 44.5° slope; the duty asks for 5°.", "gates": false},
  {"id": "drive", "title": "Drive torque", "status": "pass", "basis": "calculated", "detail": "Each of the 2 driven wheels (radius 50.0 mm, measured) needs 8.8 N·cm to move 2.12 kg up 5° while accelerating at 0.5 m/s², and turns at 57 rev/min for 0.3 m/s. The motor's holding torque is 59.0 N·cm, 6.7 times that. A stepper delivers less than its holding torque once it turns, and its torque-speed curve is not on record; the rule of thumb used here asks for 2 times.", "gates": false},
  {"id": "retention", "title": "Held along the axis", "status": "warn", "basis": "measured", "detail": "wheel_l is free away from motor_l (+y); wheel_r is free away from motor_r (−y). Only friction in the fit holds a free part. wheel_l toward motor_l (−y): held by motor_l after 0.00 mm; wheel_r toward motor_r (+y): held by motor_r after 0.00 mm.", "formula": "travel = the shortest chain of gaps between flat faces square to the axis that ends at the grounded part", "assumptions": ["parts joined by a screw move as one; a loose part that is pushed moves along", "friction, press fits and glue are not counted", "only flat faces square to the axis count as a stop; a cone or a rounded edge is not seen", "a bearing is drawn as one solid ring: whether a stop touches only its inner or only its outer ring is not checked", "how much push a stop can take is not calculated"], "gates": false}],
 "spec": "[a SystemSpec with 9 parts, 6,821 characters]",
 "saved": false}
```

## 6. A deck too narrow for its motors is refused

`change_system`
```json
{"spec": "[a SystemSpec with 9 parts, 6,821 characters]", "edits": [{"part": "deck", "param": "width", "value": 84}]}
```
Refused (`isError`: true), 8.9 s:
```json
{"ok": false,
 "accepted": false,
 "error": "The change was refused and nothing was changed.",
 "reasons": ["Interference between parts: 4 pairs of parts overlap: motor_l/Motor and motor_r/Motor by 35785.80 mm³; bracket_l and bracket_r by 2876.83 mm³; bracket_l and screw_14 by 27.90 mm³"],
 "parts_involved": ["bracket_l", "bracket_r", "screw_14", "motor_l", "motor_r", "screw_8"],
 "would_have_changed": [
  {"what": "deck.width", "before": 120.0, "after": 84.0}],
 "next": "The system you sent still stands. Try another value, or change the cause the reasons name in the same call."}
```

## 7. Strength of a motor bracket in the changed base

`check_system_strength`
```json
{"spec": "[a SystemSpec with 9 parts, 6,821 characters]", "part": "bracket_l"}
```
Result, 36.9 s:
```json
{"ok": true,
 "part": "bracket_l",
 "checked": true,
 "title": "Strength of Left motor bracket",
 "status": "pass",
 "basis": "calculated",
 "detail": "Carrying Left motor, Left wheel at 2 × the static loads (a net 11.9 N and 480 N·mm about the screws, through 4 screws), Left motor bracket reaches 3.67 MPa (99th percentile von Mises; 9.78 MPa at the single highest point) against a tensile strength of 50 MPa for PETG: safety factor 13.6 (5.1 at the highest point); 2 is asked. It moves 1.211 mm at most.",
 "formula": "finite elements (linear static, 10-node tetrahedra): K u = f; safety factor = strength / von Mises stress (99th percentile by volume). Screw loads: f_i = F / n + ω × r_i with J ω = M (rigid bolt group)",
 "assumptions": ["load factor 2 on every static load (handling and bumps): an assumption, not a measurement", "weight of Left motor (390.0 g): 7.65 N with the factor (datasheet mass, at the centre of its envelope)", "weight of Left wheel (62.5 g): 1.23 N with the factor (measured volume × density, at its centre of volume)", "4 × weight of ISO 4762 M3×8 (0.9 g): 0.02 N with the factor (measured volume × density, at its centre of volume)", "ground reaction under Left wheel: 20.83 N with the factor (statics: 2.125 kg × g shared by the driven wheels by the lever rule, supports taken as carrying nothing (upper bound))", "the part's own weight (0.43 N with the factor) as a body force", "standing still on level ground; driving, braking, impact and fatigue are not included", "linear static, small displacements, one isotropic bulk material", "held rigidly at the walls of 2 screw holes (Deck) and the face it sits on (2295 mm²): a real bolted face can lift and slip", "each carried group is rigid and passes its load to the walls of its screw holes, spread evenly over each wall; contact pressure between the faces and screw preload are not modelled", "the status rests on the 99th-percentile stress, because the highest point sits on an edge of a held or loaded hole where linear elasticity overstates it; both figures are given", "a printed part is weaker across its layers (often 50 to 70 % of this strength): not included in the safety factor"],
 "notes": ["Linear-static, small-displacement, isotropic material.", "Includes the part's own weight (0.429 N at 2 g) as a body force.", "FDM parts are anisotropic: strength across layers is often 50–70 % of the in-plane value — orient the print so the highest stress runs along the layers.", "The peak stress sits on sharp re-entrant corners or support edges, where linear elasticity predicts infinite stress; the 99th percentile is the robust figure."],
 "supports": ["the walls of 2 screw holes (Deck)", "the face it sits on (2295 mm²)"],
 "loads": [
  {"what": "weight of Left motor (390.0 g)", "force_n": 7.65, "from": "datasheet mass, at the centre of its envelope"},
  {"what": "weight of Left wheel (62.5 g)", "force_n": 1.23, "from": "measured volume × density, at its centre of volume"},
  {"what": "weight of ISO 4762 M3×8 (0.9 g)", "force_n": 0.02, "from": "measured volume × density, at its centre of volume"},
  {"what": "weight of ISO 4762 M3×8 (0.9 g)", "force_n": 0.02, "from": "measured volume × density, at its centre of volume"},
  {"what": "weight of ISO 4762 M3×8 (0.9 g)", "force_n": 0.02, "from": "measured volume × density, at its centre of volume"},
  {"what": "weight of ISO 4762 M3×8 (0.9 g)", "force_n": 0.02, "from": "measured volume × density, at its centre of volume"},
  {"what": "ground reaction under Left wheel", "force_n": 20.83, "from": "statics: 2.125 kg × g shared by the driven wheels by the lever rule, supports taken as carrying nothing (upper bound)"}],
 "loads_note": "force_n is a magnitude and already includes the load factor.",
 "results": {"safety_factor": 13.61, "safety_factor_at_highest_point": 5.11, "stress_p99_mpa": 3.67, "stress_peak_mpa": 9.78, "max_deflection_mm": 1.211, "strength_mpa": 50.0, "strength_kind": "tensile", "material": "PETG", "load_factor": 2.0, "target_safety_factor": 2.0, "equilibrium_error": 9.3e-12, "mesh": "12,149 10-node quadratic tetrahedrons, 4.8 mm, quality 'normal'"}}
```

## 8. A new system, written by hand

`build_system`
```json
{"spec": {"kind": "system", "name": "Two-deck stand", "ground": "base", "parts": [{"id": "base", "template": "mounting_plate", "material": "petg", "params": {"length": 80, "width": 40, "thickness": 5, "corner_holes": false}}, {"id": "post_1", "template": "custom", "name": "Post", "material": "petg", "params": {"base_shape": "cylinder", "diameter": 12, "height": 30}}, {"id": "post_2", "template": "custom", "name": "Post", "material": "petg", "params": {"base_shape": "cylinder", "diameter": 12, "height": 30}}, {"id": "tray", "template": "mounting_plate", "material": "petg", "params": {"length": 80, "width": 40, "thickness": 4, "corner_holes": false}}], "links": [{"set": "post_2.height", "to": "post_1.height", "why": "the tray is level"}], "mates": [{"a": "base.top", "b": "post_1.bottom", "kind": "against", "dx": -28}, {"a": "base.top", "b": "post_2.bottom", "kind": "against", "dx": 28}, {"a": "base.top", "b": "tray.bottom", "kind": "against", "offset": "post_1.height"}], "joints": [{"kind": "bolt", "at": "post_1.bottom", "size": "M3", "through": ["base"], "into": "post_1"}, {"kind": "bolt", "at": "post_1.top", "size": "M3", "through": ["tray"], "into": "post_1"}, {"kind": "bolt", "at": "post_2.bottom", "size": "M3", "through": ["base"], "into": "post_2"}, {"kind": "bolt", "at": "post_2.top", "size": "M3", "through": ["tray"], "into": "post_2"}]}}
```
Result, 2.7 s:
```json
{"ok": true,
 "name": "Two-deck stand",
 "checks_summary": "3 pass, 0 warn, 0 fail, 0 unknown",
 "all_pass": true,
 "not_passed": [],
 "measured": {"size_mm": [80.0, 40.0, 45.0], "mass_g": 50.02, "mass_leaves_out": [], "mass_is": "Volume of each solid × its material's density (screws as plain steel cylinders); a purchased part's mass is its datasheet's, placed at the centre of its envelope. ", "center_of_gravity_mm": [0.0, 0.0, 18.38], "how": "size: exact bounding box of the assembled solids"},
 "parts_list": [
  {"item": 1, "part": "Mounting plate", "qty": 1, "ids": ["base"], "material": "PETG", "process": "3D print", "mass_g": 20.12},
  {"item": 2, "part": "Post", "qty": 2, "ids": ["post_1", "post_2"], "material": "PETG", "process": "3D print", "mass_g": 4.15},
  {"item": 3, "part": "Mounting plate", "qty": 1, "ids": ["tray"], "material": "PETG", "process": "3D print", "mass_g": 16.09},
  {"item": 4, "part": "ISO 4762 M3×16", "qty": 4, "ids": ["screw_1", "screw_2", "screw_3", "screw_4"], "material": "purchased", "process": "Purchased", "source": "ISO 4762 (socket head cap screws); length series ISO 888"}],
 "parts_list_note": "mass_g is for one piece; a purchased part without it has no mass on record.",
 "linked_values": {"post_2.height": {"value": 30.0, "follows": "post_1.height"}},
 "checks": [
  {"id": "mates", "title": "Mates", "status": "pass", "basis": "measured", "detail": "All 3 mates hold. 2 were measured on the solids (axes in line, clearances, faces touching); the other 1 only place a part.", "gates": true},
  {"id": "interference", "title": "Interference between parts", "status": "pass", "basis": "measured", "detail": "No two parts overlap (24 pairs checked). 4 screws thread into a tap-drill hole; those pairs are checked under Fasteners instead.", "gates": true},
  {"id": "fasteners", "title": "Fasteners", "status": "pass", "basis": "measured", "detail": "Screws: 4 × ISO 4762 M3×16. Material under each head and behind each thread is measured on the solids; lengths are picked from ISO 4762. Thread engagement is judged by a rule of thumb, not a strength calculation.", "gates": true}],
 "spec": "[a SystemSpec with 4 parts, 1,360 characters]",
 "saved": false}
```

## 9. Strength where the loads are not known

`check_system_strength`
```json
{"spec": "[a SystemSpec with 4 parts, 1,356 characters]", "part": "tray"}
```
Result, 2.1 s:
```json
{"ok": true,
 "part": "tray",
 "checked": false,
 "title": "Strength of Mounting Plate",
 "status": "unknown",
 "basis": "not checked",
 "detail": "Not checked: Nothing says which way is down for this system (no duty with an up direction): pass `up`, an interface whose z points away from the ground."}
```

## 10. Save the changed base

`save_system`
```json
{"spec": "[a SystemSpec with 9 parts, 6,821 characters]", "name": "Robot base, 100 mm wheels"}
```
Result, 11.7 s:
```json
{"ok": true,
 "saved": true,
 "name": "Robot base, 100 mm wheels",
 "view_url": "http://127.0.0.1:8060/systems?share=5GyXgX5aiBOYrVOAlwl0kg",
 "package_url": "http://127.0.0.1:8060/api/systems/share/5GyXgX5aiBOYrVOAlwl0kg/package.zip",
 "measured": {"size_mm": [170.0, 160.0, 100.0], "mass_g": 1124.56, "mass_leaves_out": [], "mass_is": "Volume of each solid × its material's density (screws as plain steel cylinders); a purchased part's mass is its datasheet's, placed at the centre of its envelope. ", "center_of_gravity_mm": [0.0, 0.0, 30.56], "how": "size: exact bounding box of the assembled solids"},
 "checks_summary": "7 pass, 1 warn, 0 fail, 0 unknown",
 "all_pass": false,
 "not_passed": ["Held along the axis: warn"],
 "note": "Anyone with the link can see this system in 3D with its checks; it is read-only.",
 "package_note": "The zip is built when the link is opened (seconds to a minute). Its CAD files and PDFs are read back first; a package that fails is refused, not sent. Its validation report repeats every check, warnings included. Strength checks are not in it: check_system_strength runs them one part at a time."}
```

## 11. Open the package link

`GET package_url` → HTTP 200, 700,819 bytes, 21 files: `assembly.step`, `parts/deck.stl`, `parts/skid_front.stl`, `parts/skid_rear.stl`, `parts/bracket_l.stl`, `parts/wheel_l.stl`, `parts/bracket_r.stl`, `parts/wheel_r.stl`, `parts/deck.step`, `parts/skid_front.step`, `parts/skid_rear.step`, `parts/bracket_l.step`, `parts/wheel_l.step`, `parts/bracket_r.step`, `parts/wheel_r.step`, `drawing.pdf`, `REPORT.pdf`, `bom.csv`, `ASSEMBLY.md`, `VALIDATION.md`, `system.json`.
