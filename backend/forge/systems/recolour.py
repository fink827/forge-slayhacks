"""A machine's finished answer (view.view) with its parts in other colours, without the solids.

A colour is not built, measured or checked (paint.py). So when only colours change, the answer the API process already holds is
the new one, but for three things: the spec it carries, the colour each solid is drawn in, and the part list, where two equal
parts in two colours are two lines. tests/test_systems_recolour.py compares it, byte for byte, with the answer of a real build."""
from __future__ import annotations

import copy

from ..materials import get_material
from . import paint
from .view import _NUMBERED, bom_part_name

REFERENCE = "#8a8f98"      # a solid that only shows where something is (view.view)


def colourless(spec: dict) -> dict:
    """The spec as it is built: without its parts' colours."""
    return spec | {"parts": [{k: v for k, v in p.items() if k != "color"} for p in spec["parts"]]}


def same_solids(build: dict) -> list[list[str]] | None:
    """Which made parts are one solid, as the part list of this answer groups them; None where its colours hide that: two lines
    in two colours that a common colour may or may not make one."""
    rows = [r for r in build["bom"] if r["process"] in ("3D print", "CNC machine")]
    seen: dict[tuple, set] = {}
    for r in rows:
        seen.setdefault((_NUMBERED.sub("", r["part"]).casefold(), r["material"], r["volume_cm3"]), set()).add(r.get("color"))
    return None if any(len(c) > 1 for c in seen.values()) else [r["ids"] for r in rows]


def recolour(build: dict, spec: dict, groups: list[list[str]]) -> dict:
    """`build`: the answer for a machine that differs from `spec` (written out, resolved.canonical()) only in its parts' colours."""
    colours = {p["id"]: p.get("color") for p in spec["parts"]}
    label = {p["id"]: p["label"] for p in build["parts"]}
    place = {pid: i for i, pid in enumerate(label)}
    out = build | {"spec": spec}

    seen: set[str] = set()
    out["components"] = []
    for c in build["components"]:
        first, c = c["part"] not in seen, dict(c)
        seen.add(c["part"])
        if first and c["kind"] == "made" and c["color"] != REFERENCE:
            c.pop("painted", None)
            own = colours.get(c["part"])
            c["color"] = paint.PALETTE[own] if own else get_material(c["material"])["color"]
            if own:
                c["painted"] = True
        out["components"].append(c)

    def at(pid: str) -> float:      # a part's extra solid (a wheel's tyre) comes right after the part
        return place[pid] if pid in place else max((i for p, i in place.items() if pid.startswith(p + "_")), default=len(place)) + 0.5

    def name_of(pid: str, was: str) -> str:
        return bom_part_name(label[pid]) if pid in label else was

    old = {i: r for r in build["bom"] for i in r["ids"] if r["process"] in ("3D print", "CNC machine")}
    rows: list[tuple[tuple, float, dict]] = []
    for ids in groups:
        for colour in dict.fromkeys(colours.get(i) for i in ids):
            mine = [i for i in ids if colours.get(i) == colour]
            r = {k: v for k, v in old[mine[0]].items() if k not in ("color", "item")}
            name = name_of(mine[0], r["part"])
            if len(mine) > 1:
                name = _NUMBERED.sub("", name)
            r |= {"part": name, "qty": len(mine), "ids": mine} | ({"color": colour} if colour else {})
            rows.append(((_NUMBERED.sub("", name).casefold(), r["material"], r["volume_cm3"], colour), at(mine[0]), r))
    first_of: dict[tuple, float] = {}
    for key, i, _ in rows:
        first_of[key] = min(i, first_of.get(key, i))
    rows.sort(key=lambda x: (first_of[x[0]], x[1]))
    bom = [r for _, _, r in rows] + [dict(r) for r in build["bom"] if r["process"] == "Purchased"]
    for i, r in enumerate(bom, 1):
        r["item"] = i
    out["bom"] = bom
    return copy.copy(out)
