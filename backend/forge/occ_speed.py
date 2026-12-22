"""One speed-up of the CAD library, with the same answers.

cadquery lists a shape's faces, edges, solids and so on (`Shape.Faces()`, `.Edges()`, `.Solids()`, ...) by looping over an OpenCascade
indexed map with Python's iterator. Asking the map for its entries by number (`FindKey`) gives the same entries in the same order,
faster. How much faster depends on the installed OCP build, with the same cadquery 2.8.0 and cadquery-ocp 7.9.3.1.1:
- macOS (Apple silicon, Python 3.14): the loop takes about 0.3 ms per entry whatever the shape (694 faces of a 31-part machine took
  199 ms); the listing of faces is about 200 times faster (116 ms against 0.58 ms for 34 shapes), and whole builds about half as long (533 s to 263 s over ten sentences).
- Linux (x86-64, WSL Ubuntu, Python 3.14.4, Intel Core Ultra 9 285H): the loop is already cheap. The listing is 4 to 12 times faster
  (faces 12, edges 5; `Faces()` and `Edges()`, which also make a wrapper object for every entry, 4 and 2), but it was only 0.2 to 0.3 % of a build,
  so whole builds are about 3 to 5 % shorter (robot base 2.52 s to 2.41 s, gear reduction 3.52 s to 3.38 s, motor stand 0.73 s to 0.71 s).
The server runs Linux: expect the small figure there. Its Python is 3.12 (the Dockerfile), which was not measured.
`faster()` puts it in place of the library's method; `tests/test_occ_speed.py` holds it to the same entries, in the same order, as the
original on real parts, and to at least 3 times the speed on the same listing.

Imported by forge/engine.py and forge/assembly.py, which every build goes through, in the API process and in each CAD worker."""
from __future__ import annotations

from typing import Any

from cadquery.occ_impl import shapes as _shapes
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape

original = _shapes.Shape.__dict__["_entities"]      # kept for the test, which compares the two


def _entities(self: Any, topo_type: str) -> list:
    entries = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(self.wrapped, _shapes.inverse_shape_LUT[topo_type], entries)
    return [entries.FindKey(i) for i in range(1, entries.Extent() + 1)]


def faster() -> None:
    if _shapes.Shape.__dict__["_entities"] is original:
        _shapes.Shape._entities = _entities


faster()
