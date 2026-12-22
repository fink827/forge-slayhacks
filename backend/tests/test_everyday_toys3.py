"""Check the third batch of everyday objects as requested, built, exported and read back."""
import random

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, export_bytes
from forge.everyday_toys3 import MAZE_IN, MAZE_N, MAZE_OUT, MAZE_TRAILS, MAZE_EDGE, TOYS3, maze_cell, maze_passages, maze_route

READER = RuleInterpreter()
OWN = {k: r for k, r in TOYS3.items()}

# Which side of the box each size is measured along (x, y or z) for the objects whose sizes are overall measures.
AXIS = dict(
    chopstick_rest=dict(length="x"), spoon_rest=dict(length="x"), shower_caddy=dict(width="x"), dice_tray=dict(width="x"),
    brush_rest=dict(length="x"), maze=dict(width="x"), helicopter=dict(length="x"), skateboard=dict(length="x"),
    church=dict(height="z"), taco=dict(width="x"), cheese_wedge=dict(length="x"), spider=dict(height="z"), crab=dict(width="x"),
    octopus=dict(height="z"), snail=dict(length="x"), t_rex=dict(height="z"), sushi=dict(height="z"), ufo=dict(diameter="x"),
    saturn=dict(diameter="x"), ladybug=dict(length="x"), teapot=dict(height="z"), candle=dict(height="z"),
    cupcake=dict(height="z"), cake=dict(height="z"), clock_face=dict(diameter="x"),
    controller_stand=dict(width="x", depth="y"),
)


def ask(text):
    return READER.interpret(text, None, []).spec


def samples(recipe):
    yield recipe.defaults()
    for size in recipe.sizes:
        for value in (size.lo, size.hi):
            yield {**recipe.defaults(), size.name: value}
    rng = random.Random(recipe.id)
    for _ in range(2):
        yield {s.name: round(rng.uniform(s.lo, s.hi), 3) if s.unit != "pcs" else float(rng.randint(int(s.lo), int(s.hi)))
               for s in recipe.sizes}


def _cylinders(shape):
    return [f.BoundingBox() for f in shape.Faces() if f.geomType() == "CYLINDER"]


def measure(key, shape, p):
    """The sizes of the object as the solid really has them."""
    b = shape.copy(mesh=False).BoundingBox()
    box = dict(x=b.xlen, y=b.ylen, z=b.zlen)
    out = {name: box[axis] for name, axis in AXIS.get(key, {}).items()}
    if key.replace("_charm", "") in FLAT_KEYS:
        out.update(width=b.xlen, thickness=b.zlen)
    if key == "controller_stand":
        ys = [abs(f.Center().x) for f in shape.Faces() if abs(f.normalAt().x) > .99 and f.Center().z > 10]
        out["gap"] = 2*min(ys)
    elif key == "cable_clip":
        out["cable"] = max(c.xlen for c in _cylinders(shape) if c.ylen > 9.9)
    elif key in ("curtain_ring", "napkin_ring"):
        out["inside"] = min(c.xlen for c in _cylinders(shape))
    elif key == "page_holder":
        out["thumb"] = min(c.xlen for c in _cylinders(shape) if c.zlen > 8.9)
    elif key == "ice_cube_tray":
        out["pockets"] = sum(1 for f in shape.Faces() if abs(f.normalAt().z) > .99 and abs(f.Center().z - 3) < .01)
    elif key == "egg_tray":
        top = max(shape.Faces(), key=lambda face: face.Center().z)
        wires = top.innerWires()
        assert len(wires) == 6
        out["pocket"] = wires[0].BoundingBox().xlen
    elif key == "clock_face":
        out["hole"] = min(c.xlen for c in _cylinders(shape) if c.zlen > 3.9)
    return out


FLAT_KEYS = ("leaf", "gem", "kite", "boomerang", "hand", "eye", "mountain", "wave", "palm_tree", "motorcycle")


@pytest.mark.parametrize("key", OWN)
def test_object(key):
    recipe = OWN[key]
    assert ev.recipe_of(ask(recipe.example)) == (recipe, recipe.defaults(), [])
    for p in samples(recipe):
        _, spec = ev._spec(recipe, p, "pla")
        assert ev.recipe_of(spec) == (recipe, p, [])
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        measured = measure(key, shape, p)
        assert set(measured) == set(p), (key, measured)
        assert measured == pytest.approx(p, abs=.001), key
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("text,key", [
    ("a game controller stand", "controller_stand"), ("ps5 controller holder", "controller_stand"), ("xbox controller dock", "controller_stand"),
    ("a gamepad stand", "controller_stand"), ("chopstick rest", "chopstick_rest"), ("chop stick holder", "chopstick_rest"),
    ("a spoon rest", "spoon_rest"), ("ladle rest", "spoon_rest"), ("a cable clip", "cable_clip"), ("wire clip", "cable_clip"),
    ("a curtain ring", "curtain_ring"), ("shower curtain rings", "curtain_ring"), ("an ice cube tray", "ice_cube_tray"),
    ("ice cube mold", "ice_cube_tray"), ("a shower caddy", "shower_caddy"), ("shower basket", "shower_caddy"), ("a napkin ring", "napkin_ring"),
    ("an egg tray", "egg_tray"), ("egg carton", "egg_tray"), ("a dice tray", "dice_tray"), ("paintbrush rest", "brush_rest"),
    ("a brush rest", "brush_rest"), ("a book page holder", "page_holder"), ("thumb ring for reading", "page_holder"),
    ("a clock face blank", "clock_face"), ("clock dial", "clock_face"), ("a maze", "maze"), ("a labyrinth", "maze"),
    ("a helicopter", "helicopter"), ("a skateboard", "skateboard"), ("skate board", "skateboard"), ("a church", "church"),
    ("a taco", "taco"), ("a wedge of cheese", "cheese_wedge"), ("a spider", "spider"), ("a crab", "crab"), ("an octopus", "octopus"),
    ("a snail", "snail"), ("a t rex", "t_rex"), ("a trex", "t_rex"), ("a tyrannosaurus", "t_rex"), ("a sushi roll", "sushi"),
    ("a ufo", "ufo"), ("a flying saucer", "ufo"), ("saturn", "saturn"), ("a ladybug", "ladybug"), ("a ladybird", "ladybug"),
    ("a teapot", "teapot"), ("a candle", "candle"), ("a cupcake", "cupcake"), ("a muffin", "cupcake"), ("a birthday cake", "cake"),
    ("a leaf", "leaf"), ("a gem", "gem"), ("a kite", "kite"), ("a boomerang", "boomerang"),
    ("a hand", "hand"), ("an eye", "eye"), ("a mountain", "mountain"), ("a wave", "wave"), ("a palm tree", "palm_tree"),
    ("a motorcycle", "motorcycle"), ("a motor bike", "motorcycle"), ("a flat leaf", "leaf"), ("a kite ornament", "kite_charm"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_typed_sizes():
    assert ev.recipe_of(ask("a controller stand with cradle gap 55 mm"))[1]["gap"] == 55
    assert ev.recipe_of(ask("a curtain ring with inside diameter 60 mm"))[1] == dict(inside=60)
    assert ev.recipe_of(ask("an ice cube tray with 8 pockets"))[1] == dict(pockets=8)
    assert ev.recipe_of(ask("a cable clip 8 mm cable"))[1] == dict(cable=8)
    assert ev.recipe_of(ask("a clock face 200 mm across with a 10 mm centre hole"))[1] == dict(diameter=200, hole=10)
    assert ev.recipe_of(ask("a spider 90 mm tall"))[1] == dict(height=90)
    assert ev.recipe_of(ask("a skateboard 120 mm long"))[1] == dict(length=120)


# What each phrase gave before the third batch: none of these may change.
UNCHANGED = [
    ('a 20 mm washer 2 mm thick with an 8 mm hole', ('custom', 'Custom Part (feature-based)')),
    ('cable clip for 6 mm cable', None),
    ('cable holder', ('custom', 'Cable holder')),
    ('cake topper', ('custom', 'Cake topper')),
    ('candle holder', ('custom', 'Tea light holder')),
    ('clock gear', ('spur_gear', 'Spur / Helical Gear')),
    ('clock spring', None),
    ('crab claw clamp', None),
    ('crystal oscillator case', ('enclosure', 'Electronics Enclosure')),
    ('diamond knurl', None),
    ('diamond plate', ('mounting_plate', 'Mounting Plate')),
    ('dragon drop', None),
    ('eye bolt', None),
    ('hand crank', None),
    ('hand wheel', None),
    ('helicopter rotor hub', None),
    ('ice cube', None),
    ('jaw coupling spider', ('shaft_coupler', 'Shaft Coupler')),
    ('kite string spool', None),
    ('leaf spring', None),
    ('motorcycle mount', None),
    ('napkin holder', ('custom', 'Napkin holder')),
    ('ring gear', None),
    ('skateboard truck', None),
    ('skateboard wheel', ('wheel', 'Motor Wheel')),
    ('snail cam', None),
    ('spider coupling', ('shaft_coupler', 'Shaft Coupler')),
    ('washer m8', ('custom', 'Custom Part (feature-based)')),
    ('wave spring', None),
    ('wave washer', None),
]


@pytest.mark.parametrize("text,answer", UNCHANGED)
def test_mechanical_phrases_unchanged(text, answer):
    spec = ask(text)
    assert (None if spec is None else (spec["template"], spec["name"])) == answer


def test_a_plain_washer_is_the_m6_one():
    result = READER.interpret("a washer", None, [])
    spec = result.spec
    assert (spec["params"]["diameter"], spec["params"]["height"]) == (12.0, 1.6)
    assert [f["diameter"] for f in spec["features"]] == [6.4]
    assert "ISO 7089" in " ".join(result.action.assumptions)
    for text in ("wave washer", "spring washer", "a rubber washer"):
        assert ask(text) is None


def test_trex_stands_on_two_legs():
    spec = ask("a t rex")
    shape = build_components(spec)[1][0].shape
    feet = [f for f in shape.Faces() if f.geomType() == "PLANE" and abs(f.normalAt().z) > .99 and f.Center().z < 1]
    assert 2 <= len(feet) <= 4


def _top_height(raw, points):
    """The height of the highest surface of the STL above each (x, y), by looking straight down."""
    import struct
    import numpy as np
    n = struct.unpack("<I", raw[80:84])[0]
    v = np.frombuffer(raw[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n)["v"].astype(float)
    v = v[np.abs(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])[:, 2]) > 1e-9]          # triangles that are not edge-on seen from above
    a, b, c = v[:, 0], v[:, 1], v[:, 2]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    out = []
    for x, y in points:
        l1 = ((b[:, 1] - c[:, 1]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (y - c[:, 1])) / det
        l2 = ((c[:, 1] - a[:, 1]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (y - c[:, 1])) / det
        inside = (l1 > -1e-9) & (l2 > -1e-9) & (1 - l1 - l2 > -1e-9)
        out.append(max(l1[inside] @ a[inside, 2] * 0 + (l1[inside] * a[inside, 2] + l2[inside] * b[inside, 2] + (1 - l1[inside] - l2[inside]) * c[inside, 2]).max(), 0) if inside.any() else 0.0)
    return out


def test_the_maze_has_one_way_through():
    """Solved on the layout, then again on the solid itself: every wall between cells and every gap in the border is looked at from above."""
    assert MAZE_N >= 7
    cells = [(r, c) for r in range(MAZE_N) for c in range(MAZE_N)]
    joined = maze_passages()
    # the layout: the passages join every cell, with no loop, so there is one route from the way in to the way out and no other
    assert len(joined) == MAZE_N * MAZE_N - 1
    route = maze_route()
    assert route and route[0] == MAZE_IN and route[-1] == MAZE_OUT and len(set(route)) == len(route)
    assert all(frozenset(pair) in joined for pair in zip(route, route[1:]))
    assert len(route) >= 2 * MAZE_N - 1
    assert {c for t in MAZE_TRAILS for c in t} == set(cells)
    # the solid
    w = 100.0
    recipe = TOYS3["maze"]
    _, spec = ev._spec(recipe, {"width": w}, "pla")
    raw = export_bytes(spec, "stl")[0]
    mids, kinds = [], []
    for r, c in cells:
        x, y = maze_cell(w, r, c)
        mids.append((x, y)); kinds.append(("cell", (r, c)))
        for r2, c2 in ((r + 1, c), (r, c + 1)):
            if r2 < MAZE_N and c2 < MAZE_N:
                x2, y2 = maze_cell(w, r2, c2)
                mids.append(((x + x2) / 2, (y + y2) / 2)); kinds.append(("between", frozenset(((r, c), (r2, c2)))))
    for r, c in cells:                                    # the border: one look in the middle of each cell's outer side
        x, y = maze_cell(w, r, c)
        for side, (px, py) in (("left", (-w / 2 + MAZE_EDGE / 2, y)), ("right", (w / 2 - MAZE_EDGE / 2, y)),
                               ("top", (x, w / 2 - MAZE_EDGE / 2)), ("bottom", (x, -w / 2 + MAZE_EDGE / 2))):
            if (side == "left" and c == 0) or (side == "right" and c == MAZE_N - 1) or (side == "top" and r == 0) or (side == "bottom" and r == MAZE_N - 1):
                mids.append((px, py)); kinds.append(("border", (side, r, c)))
    heights = _top_height(raw, mids)
    low = lambda z: z < 4.0                               # floor is 2 mm, walls 7 mm
    open_between, open_border = set(), []
    for (kind, ident), z in zip(kinds, heights):
        if kind == "cell":
            assert low(z), ident                          # every cell is a passage floor
        elif kind == "between" and low(z):
            open_between.add(ident)
        elif kind == "border" and low(z):
            open_border.append(ident)
    assert open_between == joined                         # the solid has exactly the passages of the layout
    assert sorted(open_border) == sorted([("left", MAZE_IN[0], MAZE_IN[1]), ("right", MAZE_OUT[0], MAZE_OUT[1])])
    # solve the solid: search through the open gaps only, and count every way out of the plate
    seen, todo = {MAZE_IN}, [MAZE_IN]
    for r, c in todo:
        for n in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if frozenset(((r, c), n)) in open_between and n not in seen:
                seen.add(n); todo.append(n)
    assert MAZE_OUT in seen and seen == set(cells)
    assert len([b for b in open_border]) == 2


def test_every_new_object_is_listed():
    from forge.routes.everyday import GROUPS
    listed = {i for _, ids in GROUPS for i in ids.split()}
    assert set(OWN) <= listed


def test_printing_notes_and_not_claims():
    for key, r in OWN.items():
        notes = " ".join(r.notes(r.defaults())).lower()
        assert notes, key
        assert not any(w in notes for w in ("food safe.", "strong enough", "guaranteed")), key
