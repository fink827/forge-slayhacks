"""Grades FORGE's own model at changing a machine: docs/evidence/ownmodel/exam/practice_edits.json.

    python -m forge.bench.ownmodel_edits_exam run EXAM --out DIR          # asks the model at FORGE_OWN_MODEL_URL
    python -m forge.bench.ownmodel_edits_exam run EXAM --out DIR --source reference       # the written answers: must be 30 of 30
    python -m forge.bench.ownmodel_edits_exam run EXAM --out DIR --source nothing         # always the same machine: must be 0

One answer to each request, no second try. A change passes when its lines read, the new machine builds with no failed check, what was
asked is measured on the solids, what has to be true of it is, and nothing else differs but what the links force. How the answer is
written doesn't matter, nor what it calls a new part. A request that can't be met passes when it is declined. Ordinary code, no model.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from ..ownmodel.verify import Wrong, fact, size
from ..ownmodel.verify_edits import IS, _build, asked, unasked
from ..systems import own, own_edit, shorthand
from ..systems.own_edit import difference

Source = Callable[[dict, dict[str, Any]], str]


def from_server(spec: dict, entry: dict[str, Any]) -> str:
    import httpx

    r = httpx.post(os.environ["FORGE_OWN_MODEL_URL"].rstrip("/") + "/completion", timeout=600, json={
        "prompt": own.prompt(own_edit.messages(spec, entry["request"])), "n_predict": own.REPLY_TOKENS, "temperature": 0.0, "stream": False, "stop": ["<|im_end|>", "<|im_start|>"]})
    r.raise_for_status()
    return r.json()["content"]


SOURCES: dict[str, Source] = {"model": from_server, "reference": lambda spec, entry: entry["reference"], "nothing": lambda spec, entry: "name " + spec["name"]}


def grade(entry: dict[str, Any], answer: str) -> list[str]:
    """Why the answer is wrong; nothing if it is right."""
    spec = shorthand.read(entry["machine"])
    try:
        after = own_edit.apply(spec, answer.strip())
    except shorthand.ShorthandError as e:
        return [f"can't be read: {x}" for x in e.errors[:3]]
    if entry["category"] == "decline":
        return [] if "cannot" in after else ["it should have been declined"]
    if "cannot" in after:
        return [f"declined: {after['cannot']}"]
    a, why, _ = _build(spec)
    if a is None or why:
        raise ValueError(f"{entry['id']}: the machine itself is wrong: {why}")
    b, why, _ = _build(after)
    if b is None or why:
        return why
    d = difference(spec, after)
    ops, named, left = [], {}, list(d["new"])
    for e in entry["expect"]:
        if e["op"] == "come":
            t, shape = IS[e["is"]]
            got = [p for p in left if b.spec.part(p).template == t and (shape is None or b.b.resolved.values[p].get("base_shape") == shape)]
            if len(got) != e["n"]:
                why.append(f"{len(got)} new parts of the kind {e['is']}, not {e['n']}")
                continue
            named["$" + e["is"]] = got
            left = [p for p in left if p not in got]
            ops += [{"op": "new", "parts": got, "is": e["is"]}, *({"op": "size", "parts": got, "dim": k, "how": "to", "value": v} for k, v in e["sizes"].items())]
        elif e["op"] == "factor":
            for p in e["parts"]:
                k = size(b, p, e["dim"]) / size(a, p, e["dim"])
                if not e["low"] <= k <= e["high"]:
                    why.append(f"the {e['dim']} of {p} is {k:.2f} of what it was")
            ops.append({"op": "size", "parts": e["parts"], "param": e["param"], "checked": True})
        else:
            ops.append(e)
    for op in ops:
        try:
            if not op.get("checked"):
                asked(op, a, b)
        except Wrong as x:
            why.append(f"not as asked: {x}")
    for f in entry["facts"]:
        key = next((v for v in f.values() if v in named), None)
        if key is None and any(str(v).startswith("$") for v in f.values()):
            continue                                              # the part itself is missing, which is said above
        for p in named.get(key, [None]):
            try:
                fact(b, {k: p if v == key else v for k, v in f.items()} if key else f)
            except Wrong as x:
                why.append(f"not so: {x}")
    may = [{"op": "size", "parts": [r.split(".")[0]], "param": r.split(".")[1]} for r in entry["may"]]
    return why + [f"also changed: {x}" for x in unasked(ops + may, spec, after, a, b)]


def run(exam: Path, source: Source, out: Path, only: set[str] | None = None, say: Callable[..., None] = print) -> list[dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for e in json.loads(exam.read_text(encoding="utf-8"))["requests"]:
        if only and e["id"] not in only:
            continue
        answer = source(shorthand.read(e["machine"]), e)
        why = grade(e, answer)
        rows.append({"id": e["id"], "category": e["category"], "request": e["request"], "answer": answer, "pass": not why, "why": why})
        (out / f"{e['id']}.json").write_text(json.dumps(rows[-1], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        say(f"{e['id']} {e['category']:9}{'pass' if not why else 'FAIL  ' + '; '.join(why)[:200]}", flush=True)
    good, all_ = (Counter(r["category"] for r in rows if r["pass"] or not only_good) for only_good in (True, False))
    say(f"{sum(good.values())} of {len(rows)} passed   " + "  ".join(f"{k} {good[k]}/{n}" for k, n in all_.items()))
    return rows


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m forge.bench.ownmodel_edits_exam", description="Grades changes to a machine.")
    sub = p.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run")
    r.add_argument("exam", type=Path)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--source", choices=sorted(SOURCES), default="model")
    r.add_argument("--only", help="ids, with commas between them")
    a = p.parse_args(argv)
    run(a.exam, SOURCES[a.source], a.out, set(a.only.split(",")) if a.only else None)


if __name__ == "__main__":
    sys.exit(main())
