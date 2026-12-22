"""Atomic changes and their reported parameter differences."""

from copy import deepcopy

from forge.systems import examples, graph
from forge.systems.spec import SystemSpec


def test_bad_link_arithmetic_rolls_back_all_edits():
    spec = {
        "kind": "system",
        "parts": [{"id": "plate", "template": "custom", "params": {"length": 60, "width": 40, "height": 10}}],
        "links": [{"set": "plate.width", "to": "400 / (plate.height - 2)"}],
    }
    original = deepcopy(spec)
    callbacks = []
    # Initially width = 400/(10-2) = 50 mm. At height 2 the denominator is zero.
    assert graph.resolve(spec).get("plate.width") == 50
    change = graph.apply_change(spec, [
        {"part": "plate", "param": "length", "value": 80},
        {"part": "plate", "param": "height", "value": 2},
    ], callbacks.append)
    assert not change.ok
    assert change.spec == SystemSpec.model_validate(original).model_dump()
    assert spec == original
    assert change.changed == callbacks == []
    assert "plate.width" in change.errors[0] and "zero" in change.errors[0]


def test_repeated_duty_edit_reports_only_the_net_change():
    spec = examples.robot_chassis()
    change = graph.apply_change(spec, [
        {"part": "duty", "param": "payload_kg", "value": 3},
        {"part": "duty", "param": "payload_kg", "value": 4},
    ])
    assert change.ok, change.errors
    # Original payload 1 kg, then 3 kg, then 4 kg. The net change is 4 - 1 = 3 kg.
    assert change.spec["duty"]["payload_kg"] == 4
    assert change.changed == [{"ref": "duty.payload_kg", "before": 1, "after": 4, "via": None}]
