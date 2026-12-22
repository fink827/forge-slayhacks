"""'a stand for my controller' and the like: a thing named as '<object> for my <what it serves>' is read as the
everyday object '<what it serves> <object>' when only the turned-round words name one (Dec 18)."""
import pytest

from forge import ai, phrasing
from forge.everyday import recipe_of


def _read(m):
    r = ai.interpret(m, None, [], None, None)
    return r.action.model_dump().get("action"), r.spec


@pytest.mark.parametrize("message, recipe", [
    ("a stand for my controller", "controller_stand"),
    ("a holder for my controller", "controller_stand"),
    ("a stand for my xbox controller please", "controller_stand"),
    ("a small stand for my controller 150 mm wide", "controller_stand"),
    ("a holder for my airpods", "earbud_holder"),
    ("make me a cute holder for my airpods", "earbud_holder"),
    ("a clip for my cables", "cable_clip"),
    ("a clip for a bag", "chip_clip"),
    ("a cap for my bottle", "bottle_cap"),
    ("a stopper for my door", "door_stop"),
    ("a toy for my cat", "cat_toy"),
    ("a tag for my keys", "key_tag"),
    ("a tag for my key", "key_tag"),
])
def test_turned_round_it_builds(message, recipe):
    action, spec = _read(message)
    assert action == "create"
    assert recipe_of(spec)[0].id == recipe


def test_the_size_asked_for_is_kept():
    _, spec = _read("a small stand for my controller 150 mm wide")
    assert recipe_of(spec)[1]["width"] == 150


@pytest.mark.parametrize("message", ["a holder for my phone", "a hook for my keys", "a bracket for my shelf",
                                     "a case for my glasses", "a toy for my kid", "an organizer for my cables"])
def test_what_already_reads_is_left_as_written(message):
    assert phrasing.plainer(message, None)[0] == message


@pytest.mark.parametrize("message", ["a mount for my tv", "a cover for my outlet", "a mount for a nema 17 motor"])
def test_nothing_is_made_up_when_no_object_fits(message):
    assert phrasing.plainer(message, None)[0] == message
