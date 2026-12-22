"""forge/occ_speed.py lists a shape's faces, edges, solids and so on faster than cadquery does, and must list the same ones in the
same order: the checks of a build read them by position."""
from __future__ import annotations

import time

import cadquery as cq

from forge import occ_speed
from forge.systems import examples
from forge.systems.build import assemble
from forge.systems.view import _checked

KINDS = ("Vertex", "Edge", "Wire", "Face", "Shell", "Solid", "Compound")


def _shapes() -> list:
    box = cq.Workplane("XY").box(20, 14, 8).faces(">Z").workplane().hole(4).val()
    out = [box, cq.Workplane("XY").circle(10).extrude(5).val(), cq.Workplane("XY").box(5, 5, 5).union(cq.Workplane("XY").box(9, 2, 2).translate((8, 0, 0))).val()]
    built = assemble(_checked(examples.gripper()))
    return out + [w.shape for p in built.parts.values() for w in p.world]


def test_the_listing_is_installed_and_gives_the_libraries_entries_in_its_order():
    assert cq.occ_impl.shapes.Shape.__dict__["_entities"] is not occ_speed.original
    shapes = _shapes()
    assert len(shapes) > 10
    for s in shapes:
        for kind in KINDS:
            got = s._entities(kind)
            was = list(occ_speed.original(s, kind))
            assert [x.__hash__() for x in got] == [x.__hash__() for x in was], kind
            assert all(a.IsSame(b) for a, b in zip(got, was))


def test_the_listing_is_faster_than_the_librarys_on_the_same_shapes():
    """Like for like: the installed listing and the library's own, both asked for the faces of the same shapes and both giving a list
    of the entries (not cadquery's `Faces()`, which also makes an object for every face). Best of 15 passes each, so that a busy
    machine does not decide it. Measured: about 200 times on a Mac, 12 times on Linux (x86-64, the same cadquery and OCP)."""
    shapes = _shapes()
    assert cq.occ_impl.shapes.Shape.__dict__["_entities"] is not occ_speed.original      # `s._entities` below is the installed one

    def best(listing) -> float:
        runs = []
        for _ in range(15):
            t = time.perf_counter()
            for s in shapes:
                list(listing(s, "Face"))
            runs.append(time.perf_counter() - t)
        return min(runs)

    fast = best(lambda s, kind: s._entities(kind))
    slow = best(occ_speed.original)
    assert fast < slow / 3, (fast, slow)
