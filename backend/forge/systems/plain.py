"""One plain sentence for the top of a check's card: the field `plain`.

A sentence is built from the values and the status the check already has, where the check is made. It
says no more than the check does: the status and the basis stay beside it on the card, and the full
text, the formula and the assumptions stay as they are, under "Details". A check with no sentence
here has no `plain` field and is shown as before."""
from __future__ import annotations

from . import words


def field(sentence: str | None) -> dict:
    """{"plain": sentence}, or nothing when there is no sentence."""
    return {"plain": sentence} if sentence else {}


def pairs(n: int) -> str:
    return f"{n} pair{'s' if n != 1 else ''}"


def overlap(clashes: int, unverified: int) -> str:
    if clashes:
        return f"{pairs(clashes)} of parts overlap."
    if unverified:
        return f"No overlap was found, but {pairs(unverified)} could not be checked."
    return "No two parts overlap."


def running_hit(check: dict, hits: list[dict]) -> str:
    h = hits[0]
    more = f", and {len(hits) - 1} more like it" if len(hits) > 1 else ""
    first = f"{h['part']} hits {h['by']} as it turns{more}."
    return f"{check['plain']} {first}" if check["status"] == "fail" else first


def fasteners(n: int, failed: list[dict], weak: list[dict]) -> str:
    def first(r: dict) -> str:
        return f" The first: {r['title']}: {r['notes'][0]}." if r.get("notes") else ""
    joints = f"{n} screw joint{'s' if n != 1 else ''}"
    if failed:
        return f"{len(failed)} of {joints} {'does' if len(failed) == 1 else 'do'} not hold." + first(failed[0])
    if weak:
        return f"{len(weak)} of {joints} {'holds' if len(weak) == 1 else 'hold'}, with a remark." + first(weak[0])
    return (f"All {joints} have material under the head and behind the thread; thread length is judged by a rule of thumb."
            if n != 1 else "The screw joint has material under the head and behind the thread; thread length is judged by a rule of thumb.")


def times(lead: str, k: float, ask: float, what: str, tail: str = "") -> str:
    """"<lead> 5.3 times <what>; 2 times is asked." With "only" under the asked factor, "not enough" under 1."""
    n = words.factor(k, 1.0, ask)
    if k < 1:
        return f"{lead} {n} times {what}: not enough."
    if k < ask:
        return f"{lead} only {n} times {what}; {ask:g} times is asked" + (f", {tail}." if tail else ".")
    return f"{lead} {n} times {what}; {ask:g} times is asked."


def factor(lead: str, sf: float, ask: float, places: int = 2, then: str = "") -> str:
    """"<lead> a safety factor of 2.31; 2 or more is asked." `then`: what to do, said only under the asked factor."""
    return (f"{lead} a safety factor of {words.factor(sf, 1.0, ask, places=places)}; {ask:g} or more is asked."
            + (f" {then}" if then and sf < ask else ""))
