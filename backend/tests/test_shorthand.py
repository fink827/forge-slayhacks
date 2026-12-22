"""The shorthand: it goes both ways without changing the machine, and whatever it can't read is an error that names its line."""
import json
import random
import re
from pathlib import Path

import pytest

from forge.systems import shorthand as sh
from forge.systems.build import assemble
from forge.systems.graph import resolve
from forge.systems.shorthand import ShorthandError, machine, read, write

RUNS = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "systems" / "architect_runs" / "development"
ACCEPTED = {f.stem: d["spec"] for f in sorted(RUNS.glob("*.json")) if (d := json.loads(f.read_text()))["pass"] and d["spec"]}
SPECS = {n: f() for n, f in sh.BASES.items()} | ACCEPTED

ARM = """name Motor with arm
plate: plate petg length=100 width=100 thickness=6 corner_holes=no
motor: @nema17 body_length=40
arm: box petg length=90 width=20 height=10
plate.bottom > motor.face
motor.shaft > arm.bottom +plate.thickness
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru arm c=0.1"""

STACK = """lower: plate petg length=100 width=80 thickness=4 corner_holes=no
upper: plate petg length=lower.length width=lower.width thickness=4 corner_holes=no
post_*4: cylinder petg diameter=10 height=40
lower.top > post_*.bottom corners=lower.length/2-8,lower.width/2-8
lower.top > upper.bottom +post_1.height
bolt post_*.bottom M3 thru lower into post_*
bolt post_*.top M3 thru upper into post_*"""


# ------------------------------------------------------------------------------------------ both ways
@pytest.mark.parametrize("name", SPECS)
def test_round_trip_keeps_the_machine(name):
    spec = SPECS[name]
    text = write(spec)
    assert machine(read(text)) == machine(spec)
    full = sh._Writer(spec).full()
    assert machine(read(full)) == machine(spec)
    assert write(read(text)) == text                   # a second pass changes nothing
    assert len(full) < 0.5 * len(json.dumps(spec))


def test_the_development_set_is_there():
    assert len(ACCEPTED) == 7


def test_an_example_is_one_line():
    for name, base in sh.BASES.items():
        assert write(base()) == f"from {name}"
        assert machine(read(f"from {name}")) == machine(base())


@pytest.mark.parametrize("name", ["motor_stand", "dev_arm_90", "dev_two_plates", "dev_shaft_bearings"])
def test_the_built_solids_are_the_same(name):
    """Not only the numbers: both specs built, every solid the same size, volume and place."""
    a, b = assemble(SPECS[name]), assemble(read(sh._Writer(SPECS[name]).full()))

    def solids(built):
        rows = []
        for c in built.components:
            bb, com = c.shape.BoundingBox(), c.shape.Center()
            rows.append([c.shape.Volume(), bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax, com.x, com.y, com.z])
        return sorted(rows)
    for x, y in zip(solids(a), solids(b), strict=True):
        assert x == pytest.approx(y, abs=1e-6)
    assert [(c["id"], c["status"]) for c in a.checks] == [(c["id"], c["status"]) for c in b.checks]


def test_what_a_text_expands_to():
    s = read(ARM)
    assert s["name"] == "Motor with arm" and s["ground"] == "plate" and "duty" not in s
    assert [p.get("template") or p["hardware"] for p in s["parts"]] == ["mounting_plate", "nema17", "custom"]
    assert s["parts"][2] == {"id": "arm", "template": "custom", "name": "Arm", "material": "petg", "features": [],
                             "params": {"base_shape": "box", "length": 90.0, "width": 20.0, "height": 10.0}}
    assert s["mates"][1]["kind"] == "against" and s["mates"][1]["offset"] == "plate.thickness"
    assert [j["at"] for j in s["joints"]] == ["motor.pilot", *(f"motor.mount_{i}" for i in (1, 2, 3, 4)), "motor.shaft"]
    assert s["joints"][0]["clearance"] == 0.3
    assert resolve(s).ok


def test_the_contracts_own_example_reads():
    text = ARM.replace("plate: plate petg", "plate: mounting_plate petg").replace("arm: box petg", "arm: custom petg base_shape=box")
    assert machine(read(text)) == machine(read(ARM))


def test_a_group_places_and_screws_each_of_its_parts():
    s = read(STACK)
    r = resolve(s)
    assert r.values["post_3"]["height"] == 40 and {"set": "post_3.height", "to": "post_1.height", "why": ""} in s["links"]
    at = machine(s)["parts"]
    assert [(at[f"post_{i}"]["at"][0][3], at[f"post_{i}"]["at"][1][3]) for i in (1, 2, 3, 4)] == [(42, 32), (-42, 32), (-42, -32), (42, -32)]
    assert sum(j["kind"] == "bolt" for j in s["joints"]) == 8
    assert write(s).count("\n") == STACK.count("\n")


def test_two_groups_count_together():
    s = read("""base: plate petg length=200 width=80 thickness=6 corner_holes=no
motor_*2: @nema17
disc_*2: cylinder petg diameter=40 height=8
base.bottom > motor_*.face at=-50,0;50,0,30
motor_*.shaft > disc_*.bottom +base.thickness+2
bolt motor_*.mount_* thru base
pass motor_*.pilot thru base c=0.3
pass motor_*.shaft thru disc_* c=0.1""")
    assert [(m["a"], m["b"]) for m in s["mates"][2:]] == [("motor_1.shaft", "disc_1.bottom"), ("motor_2.shaft", "disc_2.bottom")]
    assert s["mates"][0]["dx"] == -50 and "angle" not in s["mates"][0] and s["mates"][1]["angle"] == 30
    assert sum(j["kind"] == "bolt" for j in s["joints"]) == 8
    assert s["joints"][-1]["through"] == ["disc_2"]


def test_a_change_to_an_example():
    s = read("from robot_base\ndeck: length=200 width=140\nwheel_l: diameter=100\nduty payload_kg=1.5 slope_deg=6")
    r = resolve(s)
    assert (r.values["deck"]["length"], r.values["deck"]["width"]) == (200, 140)
    assert r.values["wheel_r"]["diameter"] == 100                      # it followed the left one before, and still does
    assert (s["duty"]["payload_kg"], s["duty"]["slope_deg"], s["duty"]["speed_m_s"]) == (1.5, 6, 0.3)
    assert len(s["parts"]) == 9


def test_a_value_takes_the_place_of_the_examples_link():
    s = read("from motor_stand\nbracket: upright_height=90 width=60\nmotor: @stepperonline_17hs19_2004s1")
    r = resolve(s)
    assert r.values["bracket"]["upright_height"] == 90 and "bracket.upright_height" not in r.driven
    assert r.values["motor"]["body_length"] == 48


def test_dropping_a_part_takes_its_mates_and_joints():
    s = read("from motor_stand\ndrop wheel")
    assert [p["id"] for p in s["parts"]] == ["base", "bracket", "motor"]
    assert not [x for x in s["mates"] + s["links"] + s["joints"] if "wheel" in json.dumps(x)]
    s = read("from motor_stand\ndrop bolt motor.mount_*\ndrop motor.shaft = wheel.bore\nmotor.shaft = wheel.bore +15")
    assert sum(j["kind"] == "bolt" for j in s["joints"]) == 2 and s["mates"][-1]["offset"] == 15


def test_several_screws_at_one_face():
    text = """plate: plate petg length=100 width=60 thickness=6 corner_holes=no
block: box petg length=40 width=30 height=20
lid: box petg length=40 width=30 height=5
plate.top > block.bottom
block.top > lid.bottom
bolt block.bottom M3 thru plate into block corners=block.length/2-6,block.width/2-6
bolt block.top M3 thru lid into block at=10,0;-10,0"""
    s = read(text)
    assert [(resolve(s).spec.joints[i].dx, s["joints"][i]["dy"]) for i in (4, 5)] == [(10, 0), (-10, 0)]
    assert len(s["joints"]) == 6 and len({j["title"] for j in s["joints"][:4]}) == 4
    assert "corners=" in write(s) and "at=10,0;-10,0" in write(s) and machine(read(write(s))) == machine(s)
    built = assemble(s)
    assert sum(r["ok"] for r in built.joints) == 6 and not built.failing


def test_features_seats_and_set_screws_go_both_ways():
    text = """wall: box petg length=60 width=60 height=bearing.width
bearing: @bearing_608
shaft: cylinder al6061 diameter=bearing.bore_diameter height=50
wheel: wheel petg diameter=60 width=12 bore_type=round bore_diameter=shaft.diameter hub_diameter=20 tire_groove=no
feature shaft revolve profile=[[shaft.diameter/2-1,10],[shaft.diameter/2+2,10],[shaft.diameter/2+2,12],[shaft.diameter/2-1,12]]
feature wall hole x=20 y=20 diameter=4
feature wall text text="Hello, world 1" z=3 height=6 depth=0.6 mode=cut
wall.top > bearing.side_b +1-bearing.width
bearing.bore = shaft.axis -bearing.width/2-1
shaft.axis = wheel.bore +30
pass bearing.outer thru wall c=0 depth=bearing.width-1 opening=bearing.outer_diameter-2.6
setscrew wheel.bore M3 onto shaft along=0 access"""
    try:
        s = read(text)
    except ShorthandError as e:
        pytest.fail(str(e.errors))
    assert s["parts"][2]["features"][0]["profile"][0] == ["=shaft.diameter/2-1", 10]
    assert s["joints"][1] == {"kind": "set_screw", "at": "wheel.bore", "size": "M3", "onto": "shaft", "along": 0, "access": True,
                              "into": "wheel", "title": "Wheel set screw"}
    assert machine(read(write(s))) == machine(s)


def test_cannot():
    assert read("cannot FORGE has no springs") == {"cannot": "FORGE has no springs"}
    assert write({"cannot": "FORGE has  no springs"}) == "cannot FORGE has no springs"


# ------------------------------------------------------------------------------------------ mistakes
def _with(line: str, at: int | None = None) -> str:
    rows = ARM.split("\n")
    return "\n".join([*rows, line] if at is None else rows[:at] + [line] + rows[at + 1:])


BAD = [
    # (text, the line it must name, what it must say)
    ("", 1, "nothing to read"),
    ("\n\n", 1, "nothing to read"),
    ("name Only a name", 1, "no part"),
    (_with("put the arm on the motor"), 10, "no statement"),
    (_with("Arm2: box petg"), 10, "no statement"),
    (_with("arm2: pyramid petg"), 10, "needs what it is"),
    (_with("arm2: length=20"), 10, "needs what it is"),
    (_with("arm2:"), 10, "needs what it is"),
    (_with("arm: box petg length=20"), 10, "already there (line 4)"),
    (_with("arm2: box oak length=20"), 10, "not a material"),
    (_with("arm2: box petg 20x30x4"), 10, "key=value"),
    (_with("arm2: box petg lenght=20"), 10, "no 'lenght'"),
    (_with("arm2: box petg length="), 10, "no value"),
    (_with("arm2: box petg length=20 length=30"), 10, "given twice"),
    (_with("arm2: box petg length=20mm"), 10, "plain number"),
    (_with("arm2: box petg length=20 cm"), 10, "key=value"),
    (_with("arm2: box petg length=5000"), 10, "≤ 1000"),
    (_with("arm2: box petg length=-5"), 10, "≥ 1"),
    (_with("arm2: box petg length=long"), 10, "not a reference"),
    (_with("arm2: box petg length=plat.length"), 10, "reads plat.length"),
    (_with("arm2: box petg length=motor.depth"), 10, "reads motor.depth"),
    (_with("arm2: box petg length=2**3"), 10, "Only numbers"),
    (_with("arm2: box petg length=(2+3"), 10, "bracket is not closed"),
    (_with("arm2: box petg length=2)"), 10, "never opened"),
    (_with("arm2: box petg length=arm3.length\narm3: box petg length=arm2.length"), 10, "circle"),
    (_with("w: wheel petg diameter=20 hub_diameter=40"), 10, "w:"),
    (_with("w: wheel petg bore_type=square"), 10, "one of"),
    (_with("w: wheel petg tire_groove=maybe"), 10, "yes or no"),
    (_with("g: gear petg teeth=20.5"), 10, "whole number"),
    (_with("m2: @nema23"), 10, "not in the library"),
    (_with("m2: @nema17 petg"), 10, "no material"),
    (_with("m2: @nema17 flange=50"), 10, "fixed at 42.3"),
    (_with("m2: @nema17 length=50"), 10, "no 'length'"),
    (_with("b: @bearing_608 width=9"), 10, "fixed at 7"),
    (_with("link arm.length = "), 10, "a link is written"),
    (_with("link arm.length = 40"), 10, "set twice"),
    (_with("link arm.depth = 40"), 10, "no 'depth'"),
    (_with("link lid.depth = 40"), 10, "not a size of a part"),
    (_with("ground lid"), 10, "id of one part"),
    (_with("ground plate\nground arm"), 11, "written twice"),
    (_with("name Another"), 10, "given twice"),
    (_with("plate.side > arm.top"), 10, "no 'side'"),
    (_with("lid.top > arm.top"), 10, "no part 'lid'"),
    (_with("plate.top > arm"), 10, "not part.interface"),
    (_with("plate.top > plate.bottom"), 10, "to itself"),
    (_with("plate.top > arm.bottom 5"), 10, "key=value"),
    (_with("plate.top > arm.bottom + 5"), 10, "expression"),
    (_with("plate.top > arm.bottom +5 -3"), 10, "two offsets"),
    (_with("plate.top > arm.bottom z=5"), 10, "no 'z'"),
    (_with("plate.top > arm.bottom dx=lid.length"), 10, "reads lid.length"),
    (_with("plate.top > arm.bottom corners=5,5"), 10, "place a group"),
    (_with("plate.top > arm.bottom at=5,5"), 10, "place a group"),
    (_with("bolt motor.mount_5 thru plate"), 10, "no 'mount_5'"),
    (_with("bolt motor.screw_* thru plate"), 10, "has no screw_1"),
    (_with("bolt motor.mount_1"), 10, "needs `thru`"),
    (_with("bolt motor.mount_1 thru"), 10, "names no part"),
    (_with("bolt motor.mount_1 thru lid"), 10, "no part 'lid'"),
    (_with("bolt motor.mount_1 thru plate into arm"), 10, "tapped hole"),
    (_with("bolt arm.top M3 thru motor into plate"), 10, "only made parts"),
    (_with("bolt arm.top M3 thru plate"), 10, "`into` a part"),
    (_with("bolt arm.top thru plate into arm"), 10, "needs a size"),
    (_with("bolt arm.top M7 thru plate into arm"), 10, "no size of screw"),
    (_with("bolt arm.top M3 M4 thru plate into arm"), 10, "given twice"),
    (_with("bolt arm.top M3 thru plate into arm fit=tight"), 10, "fine, medium or coarse"),
    (_with("bolt arm.top M3 thru plate onto arm"), 10, "for a set screw"),
    (_with("bolt arm.top M3 thru plate into arm at=1,2 dx=3"), 10, "places once"),
    (_with("bolt arm.top M3 thru plate into arm at=1,2,90"), 10, "angle is not read"),
    (_with("bolt arm.top M3 thru plate into arm at=1;2"), 10, "x,y"),
    (_with("pass motor.shaft thru arm at=1,2"), 10, "no 'at'"),
    (_with("bolt arm.top M3 thru plate into arm reverse=no"), 10, "without a value"),
    (_with("pass motor.shaft thru arm into plate"), 10, "takes no into"),
    (_with("pass motor.face thru arm"), 10, "no diameter"),
    (_with("pass motor.shaft thru arm c=9"), 10, "0 to 5"),
    (_with("pass motor.shaft thru arm c=plate.thickness"), 10, "plain number"),
    (_with("pass"), 10, "needs where it is"),
    (_with("setscrew motor.shaft M3 onto arm"), 10, "bought part"),
    (_with("setscrew arm.top M3 onto motor"), 10, "wall of a bore"),
    (_with("setscrew arm.top onto motor"), 10, "needs a size"),
    (_with("feature plate hole diameter=4"), 10, "takes no features"),
    (_with("feature arm drill diameter=4"), 10, "not an operation"),
    (_with("feature arm hole width=4"), 10, "no 'width'"),
    (_with("feature arm hole x=4"), 10, "eature"),
    (_with("feature arm hole diameter=lid.width"), 10, "reads lid.width"),
    (_with("feature arm"), 10, "a feature is written"),
    (_with("feature arm hole diameter=4\nfeature arm hole diameter=-4"), 11, "greater than 0"),
    (_with("feature arm revolve profile=[[1,2],[3,4]"), 10, "not closed"),
    (_with("duty payload_kg=1"), 10, "starts with its kind"),
    (_with("duty gear_drive motor=motor pinion=lid gear=arm"), 10, "no part 'lid'"),
    (_with("duty gear_drive motor=motor"), 10, "pinion"),
    (_with("duty wheeled_base drives=motor"), 10, "motor:wheel"),
    (_with("duty wheeled_base drives=motor:arm payload_kg=plate.length"), 10, "nothing is linked"),
    (_with("duty wheeled_base drives=motor:arm payload_kg=900"), 10, "100"),
    (_with("drop arm"), 10, "only goes with `from`"),
    (_with("cannot do this"), 1, "stands alone"),
    ("cannot", 1, "needs a sentence"),
    ("cannot " + "x" * 400, 1, "longer than 300"),
    (_with("post_*3: cylinder petg\nplate.top > post_*.bottom corners=9,9"), 11, "places four parts"),
    (_with("post_*3: cylinder petg\nplate.top > post_*.bottom at=9,9;1,1"), 11, "2 places for a group of 3"),
    (_with("post_*2: cylinder petg\nplate.top > post_*.bottom at=9;1"), 11, "x,y"),
    (_with("post_*: cylinder petg"), 10, "say how many"),
    (_with("post_*1: cylinder petg"), 10, "2 to 20"),
    (_with("bolt post_*.top M3 thru plate into arm"), 10, "no parts post_1"),
    (_with("a_*2: box petg\nb_*3: box petg\na_*.top > b_*.bottom"), 12, "differ in size"),
    (_with("a_1: box petg\na_*2: box petg"), 11, "already there"),
    ("from car", 1, "takes one of"),
    ("from", 1, "takes one of"),
    ("from gripper\nfrom gripper", 2, "written twice"),
    ("a: box petg\nfrom gripper", 2, "comes first"),
    ("from motor_stand\nwheel: wheel diameter=80", 2, "write only what changes"),
    ("from motor_stand\nwheel: @nema17", 2, "made part"),
    ("from motor_stand\nwheel: diameter=80\nwheel: diameter=90", 3, "set twice"),
    ("from motor_stand\nlid: diameter=80", 2, "needs what it is"),
    ("from motor_stand\ndrop lid", 2, "drop takes"),
    ("from motor_stand\ndrop base.top > wheel.bore", 2, "has no mate"),
    ("from motor_stand\ndrop bolt wheel.bore", 2, "has no bolt"),
    ("from motor_stand\ndrop duty", 2, "has no duty"),
    ("from motor_stand\ndrop features wheel", 2, "no features"),
    ("from motor_stand\ndrop motor", 1, "reads motor."),
    ("x" * 30000, 1, "longer than"),
]


@pytest.mark.parametrize("text,line,says", BAD, ids=[f"{i}-{s[:24]}" for i, (_, _, s) in enumerate(BAD)])
def test_a_mistake_is_told_with_its_line(text, line, says):
    with pytest.raises(ShorthandError) as e:
        read(text)
    assert any(x.startswith(f"Line {line}: ") and says in x for x in e.value.errors), e.value.errors


def test_every_mistake_is_told_at_once():
    with pytest.raises(ShorthandError) as e:
        read("a: box oak\nb: box petg length=2m\nhello there\nc: @nema99")
    assert [x.split(":")[0] for x in e.value.errors] == ["Line 1", "Line 2", "Line 3", "Line 4"]


TEXTS = [ARM, STACK, *(sh._Writer(s).full() for s in SPECS.values()), "from robot_base\ndeck: length=200\nduty payload_kg=2",
         "from gear_reduction\ndrop sleeve\ngear: teeth=60"]


def test_no_word_is_passed_over():
    """A word that means nothing, put anywhere in any line, is an error on that line: nothing is skipped without a word."""
    for text in TEXTS:
        rows = text.split("\n")
        for i, row in enumerate(rows):
            if row.startswith("name "):
                continue
            words = row.split(" ")
            for k in {0, 1, len(words) // 2, len(words)}:
                bad = "\n".join(rows[:i] + [" ".join([*words[:k], "zzq", *words[k:]])] + rows[i + 1:])
                with pytest.raises(ShorthandError) as e:
                    read(bad)
                assert any(x.startswith(f"Line {i + 1}: ") for x in e.value.errors), (bad, e.value.errors)


def _broken(rng: random.Random, text: str) -> str:
    rows = text.split("\n")
    for _ in range(rng.randint(1, 3)):
        i = rng.randrange(len(rows))
        row = rows[i]
        what = rng.randrange(9)
        k = rng.randrange(len(row) + 1)
        if what == 0:
            rows[i] = row[:k] + row[k + 1:]
        elif what == 1:
            rows[i] = row[:k] + rng.choice("()[]{}=><.,;:*+-/\"'@#%_ 0aM\\\té\x00\u2028") + row[k:]
        elif what == 2:
            w = row.split(" ")
            rng.shuffle(w)
            rows[i] = " ".join(w)
        elif what == 3:
            rows[i] = row[:k]
        elif what == 4:
            rows.insert(i, rng.choice(rows))
        elif what == 5:
            del rows[i]
        elif what == 6:
            rows[i] = re.sub(r"\d+", lambda m: rng.choice(["-1", "1e400", "0", "nan", "9" * 30, "1.5.2", "", "1_0"]), row, count=1)
        elif what == 7:
            rows[i] = row.replace("=", rng.choice([" = ", "==", ":"]), 1)
        else:
            rows[i] = row[:k] + "(" * rng.choice([1, 150, 3000]) + row[k:]
        if not rows:
            return ""
    return "\n".join(rows)


def test_fuzzed_text_never_crashes_and_is_never_guessed_at():
    rng = random.Random(20261220)
    refused = accepted = 0
    for _ in range(3000):
        text = _broken(rng, rng.choice(TEXTS))
        try:
            spec = read(text)
        except ShorthandError as e:
            assert e.errors and all(re.match(r"Line \d+: .", x) for x in e.errors), (text, e.errors)
            refused += 1
            continue
        accepted += 1
        if "cannot" not in spec:
            assert resolve(spec).ok                    # what is accepted is a spec the graph takes
            assert read(text) == spec
    assert refused > 1000 and accepted > 100


def test_noise_is_an_error():
    rng = random.Random(7)
    letters = "ab.:=> \n*@#(),[]{}\"+-0123456789xyzM_"
    for _ in range(3000):
        text = "".join(rng.choice(letters) for _ in range(rng.randint(0, 80)))
        with pytest.raises(ShorthandError):
            read(text)
