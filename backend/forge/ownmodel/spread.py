"""How varied accepted pairs are: how many of each repeated thing, and which supports, attachments and loads occur together."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from . import words as W

LEGS = {W.slug(x) for x in W.NOUNS["leg"]} | {"leg", "foot"}
POSTS = {W.slug(x) for x in W.NOUNS["post"]} | {"post", "spacer", "top_post"}
SHELVES = {W.slug(x) for x in W.NOUNS["shelf"]} | {"shelf"}
LOADS = {"box": "arm", "wheel": "wheel", "gear": "gear", "cylinder": "disc, drum or pulley"}


def _shape(text: str, pid: str) -> str:
    """What the part `pid` is made as, also when it was written in a group."""
    stem = re.escape(re.sub(r"_\d+$", "", pid))
    m = re.search(rf"^(?:{re.escape(pid)}|{stem}_\*\d+): (\S+)", text, re.M)
    return m[1] if m else "of the example"


def _counts(row: dict[str, Any]) -> dict[str, set[int]]:
    text, out = row["shorthand"], defaultdict(set)
    for stem, n in re.findall(r"^(\w+?)_\*(\d+): ", text, re.M):
        stem = re.sub(r"_[a-h]$", "", stem)
        for name, words in (("legs", LEGS), ("posts", POSTS), ("plates of a stack", SHELVES)):
            if stem in words:
                out[name].add(int(n))
    for stem, n in re.findall(r"^(\w+?)_\*(\d+): @(?:nema|stepper)", text, re.M):
        out["motors"].add(int(n))
    for c in row["claims"]:
        if c["kind"] in ("corner_holes", "hole_count"):
            out["holes"].add(int(c["value"]))
        elif c["kind"] == "screw_count":
            out["screws"].add(int(c["value"]))
    alike = Counter((f["shaft"], re.sub(r"_\d+$", "", f["part"])) for f in row["facts"] if f["fact"] == "on_shaft")
    if alike and max(alike.values()) > 1:
        out["alike on one shaft"].add(max(alike.values()))
    return out


def _parts(row: dict[str, Any]) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """(support, attachments, loads) of a machine."""
    text, facts = row["shorthand"], row["facts"]
    what = {f["fact"] for f in facts}
    legs = any(re.sub(r"_(\*\d+|\d+)$", "", p) in LEGS for p in re.findall(r"^(\w+(?:\*\d+)?): ", text, re.M))
    if text.startswith("from "):
        support = text.split("\n")[0]
    else:
        support = "an upright plate" if "on_edge" in what else "plates above each other" if "over" in what else "one plate or none"
    support += " on legs" if legs else ""
    has = [name for name, ok in (("motor through a plate", "motor_on_plate" in what), ("motor on a bracket", "motor_on_bracket" in what),
                                 ("gears in mesh", "mesh" in what), ("shaft in two bearings", "level" in what), ("upright shaft", "upright" in what and "mesh" not in what),
                                 ("block or plain bracket", any(f["fact"] == "screwed" and _shape(text, f["part"]) == "box" for f in facts) or ": bracket" in text and "upright_holes=1" in text)) if ok]
    loads = sorted({LOADS.get(_shape(text, f["part"]), "the example's") for f in facts if f["fact"] == "on_shaft"})
    if "order" in what:
        loads.append("two different things on one shaft")
    return support, tuple(has), tuple(loads)


def spread(good: list[dict[str, Any]]) -> list[str]:
    """Lines for a report about accepted pairs."""
    made = [r for r in good if not r["family"].endswith("cannot")]
    counts: dict[str, Counter] = defaultdict(Counter)
    supports, attached, loads, mixed = Counter(), Counter(), Counter(), Counter()
    for r in made:
        for name, found in _counts(r).items():
            counts[name].update(found)
        s, a, b = _parts(r)
        supports[s] += 1
        attached.update(a)
        loads.update(b)
        mixed[s, a, b] += 1
    out = ["how many of each (machines):", f"{'':22}" + "".join(f"{n:6}" for n in range(1, 9))]
    out += [f"{name:22}" + "".join(f"{c[n]:6}" for n in range(1, 9)) for name, c in sorted(counts.items())]
    for title, c in (("supports", supports), ("attached", attached), ("on a shaft", loads)):
        out += ["", f"{title}:"] + [f"{n:6}  {x}" for x, n in c.most_common()]
    grown = sum(r["family"] == "grow" for r in good)
    out += ["", f"{len(mixed)} different combinations of support, attachments and loads in {len(made)} machines; the commonest occurs {max(mixed.values(), default=0)} times.",
            f"{grown} of {len(good)} pairs ({grown / max(len(good), 1):.0%}) come from the free generator."]
    return out
