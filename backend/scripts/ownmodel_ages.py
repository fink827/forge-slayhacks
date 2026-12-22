"""Prepares "Same request, every age of the model" on the page /how-it-learned: what the model answered before training and
after each round, built and judged by FORGE here and now.

    python scripts/ownmodel_ages.py                                          # build the recorded answers again
    python scripts/ownmodel_ages.py --age now "Now" DIR                      # add (or replace) one age of the model, then build
    python scripts/ownmodel_ages.py --age r0 "Before training" DIR --age r1 "After round 1" DIR ...

DIR is what `python -m forge.bench.ownmodel_exam run` wrote for the practice exam. Of it, the FIRST answer to each picked
request (<id>.attempt1.json) is copied into docs/evidence/ownmodel/ages/<age>/, word for word, so that the page can be rebuilt
from the repository. From those this writes
  frontend/src/data/own-model-ages.json              the words, the verdict and FORGE's reason
  frontend/public/how-it-learned/ages/<id>-<age>.bin the solids of every answer that built (gzip of forge/systems/solids.py's file)
Which requests are shown is picked by hand (PICKS). Nothing else is: each answer is read, built and graded again by the exam's
own code, and a verdict that differs from the recorded one stops the script. No model.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
EXAM = ROOT / "docs/evidence/ownmodel/exam/practice.json"
KEPT = ROOT / "docs/evidence/ownmodel/ages"
INDEX = ROOT / "frontend/src/data/own-model-ages.json"
MESHES = ROOT / "frontend/public/how-it-learned/ages"
UNTRAINED = "r0"    # the id of the age before any training
TEXT = 1200         # characters of an answer the page gets; the whole of it is in the evidence folder

# request, a short title, and what the request calls the things its expectations measure
PICKS: list[tuple[str, str, dict[str, str]]] = [
    ("p30", "Gearbox with an arm", {"box": "arm"}),
    ("p09", "Shelf on six posts", {"count": "posts"}),
    ("p31", "Two motors, two arms", {"apart": "shafts"}),
    ("p36", "Latch with a solenoid", {}),
]


def plain(e: dict[str, Any], miss: str, noun: str | None) -> str:
    """One missed expectation of the grader in plain words. `miss` is the grader's own line."""
    n = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", miss.split("{")[0])]
    kind = e["type"]
    if kind == "count" and n:
        return f"{n[0]:g} {noun or 'parts'}, not {e['n']}."
    if kind == "screws" and n:
        return f"{n[0]:g} screws, not {e['n']}."
    if kind == "box" and miss.startswith("box: 0 "):
        size = " and ".join(f"{e[k]:g} mm {w}" for k, w in (("l", "long"), ("w", "wide"), ("t", "thick")) if k in e)
        return f"There is no {noun or 'part'} {size}."
    if kind == "apart" and "apart, wanted" in miss and n:
        return f"The {noun or 'parts'} are {n[0]:g} mm apart, not {e['mm']:g}."
    if kind == "round" and miss.startswith("round: 0 "):
        size = " and ".join(f"{e[k]:g} mm {w}" for k, w in (("d", "across"), ("len", "long")) if k in e)
        return f"There is no {noun or 'round part'} {size}."
    print(f"  no plain words for: {miss}", file=sys.stderr)
    return "It is not what the request asks for."


def collide(failed: dict[str, Any], labels: dict[str, str]) -> str:
    names = [labels[p] for p in failed.get("parts") or []]
    return f"{names[0]} and {names[1][0].lower() + names[1][1:]} run into each other." if len(names) == 2 else f"{len(names)} parts run into each other."


def make(job: tuple[dict[str, Any], str, dict[str, str], str]) -> dict[str, Any]:
    from forge.bench import ownmodel_exam as exam
    from forge.bench.ownmodel_source import convert
    from forge.systems import motion
    from forge.systems.solids import pack
    from forge.systems.view import view

    entry, _, nouns, age = job
    name = f"{entry['id']}-{age}"
    told = json.loads((KEPT / age / f"{entry['id']}.json").read_text())
    ans, built, problems, _ = exam.attempt(told["answer"], convert)
    verdict = exam.grade(entry, ans, built, problems)
    was = bool(told["grade"] and told["grade"]["pass"])
    if (verdict["pass"], ans.kind, built is not None) != (was, told["kind"], told["built"]):
        raise SystemExit(f"{name}: recorded as {told['kind']}, built {told['built']}, right {was}; FORGE now says {ans.kind}, {built is not None}, {verdict}")
    text = told["answer"].strip()
    out: dict[str, Any] = {"age": age, "right": verdict["pass"], "text": text[:TEXT], "cut": len(text) > TEXT, "why": verdict["why"]}
    if ans.kind == "invalid":
        # said beside the untrained model's text, so that the comparison is fair: it was asked the same, but never taught the language
        at = re.match(r"Line \d+", ans.error)
        where = "the first line" if at and at[0] == "Line 1" else at[0].lower() if at else "its answer"
        line = f"It had never been shown the shorthand FORGE reads, so it fails at {where}." if age == UNTRAINED else f"FORGE can't read {where}."
        return out | {"kind": "unread", "line": line + " Nothing is built."}
    if ans.kind == "decline":
        return out | {"kind": "declined", "line": "This can't be made from FORGE's parts." if verdict["pass"] else "FORGE could have made this one.", "said": ans.reason}
    if built is None:
        return out | {"kind": "unbuilt", "line": "FORGE can read this, but it can't be built."}
    v = view(built)
    labels = {p["id"]: p["label"] for p in v["parts"]}
    failed = [c for c in v["checks"] if c["status"] == "fail"]
    run = None
    if verdict["pass"]:
        line = "Everything asked for was measured on it."
        m = (v.get("run") or {}).get("motion")
        # only a right machine runs, and only if its solids were stepped through the motion and nothing met
        if m and m["kind"] == "turn" and motion.check(built, m)["status"] == "clear":
            run = {"unit_per_s": m.get("unit_per_s"), "groups": [{k: g.get(k) for k in ("components", "origin", "axis", "per_unit")} for g in m["groups"]]}
    elif entry["category"] == "decline":
        line = "It made something up. The right answer is no."
    elif failed:
        line = collide(failed[0], labels) if failed[0]["id"] == "interference" else (failed[0].get("plain") or failed[0]["detail"])
    else:
        by = {e["type"]: e for e in entry["expect"]}
        line = " ".join(plain(by[w.split(":")[0]], w, nouns.get(w.split(":")[0])) for w in verdict["why"][:2])
    (MESHES / f"{name}.bin").write_bytes(gzip.compress(pack(v | {"motion": run}, {p.id: p.transform for p in built.parts.values()}), 9, mtime=0))
    return out | {"kind": "built", "line": line, "parts": len(v["parts"]), "size_mm": [round(x) for x in v["bbox"]["size"]],
                  "focus": sorted({p for c in failed for p in c.get("parts") or []}), "runs": run is not None}


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--age", nargs=3, action="append", default=[], metavar=("ID", "LABEL", "DIR"), help="take one age's first answers from an exam's folder")
    o = a.parse_args()
    ids = [p[0] for p in PICKS]
    KEPT.mkdir(parents=True, exist_ok=True)
    listed = KEPT / "ages.json"
    ages: dict[str, str] = json.loads(listed.read_text()) if listed.exists() else {}
    for age, label, folder in o.age:
        if not re.fullmatch(r"[a-z0-9]+", age):
            raise SystemExit(f"{age}: an age's id is small letters and digits")
        for i in ids:                                    # all of them are there, or nothing is copied
            if json.loads((Path(folder).expanduser() / f"{i}.attempt1.json").read_text())["n"] != 1:
                raise SystemExit(f"{folder}/{i}: not a first answer")
        shutil.rmtree(KEPT / age, ignore_errors=True)
        (KEPT / age).mkdir()
        for i in ids:
            shutil.copy(Path(folder).expanduser() / f"{i}.attempt1.json", KEPT / age / f"{i}.json")
        ages[age] = label
    ages = {k: ages[k] for k in sorted(ages, key=lambda k: (k == "now", k))}        # r0, r1, r2, ..., now
    listed.write_text(json.dumps(ages, indent=1) + "\n")

    asked = {r["id"]: r for r in json.loads(EXAM.read_text())["requests"]}
    shutil.rmtree(MESHES, ignore_errors=True)
    MESHES.mkdir(parents=True)
    with ProcessPoolExecutor(2) as pool:
        rows = list(pool.map(make, [(asked[i], title, nouns, age) for i, title, nouns in PICKS for age in ages]))
    for r in rows:
        r["line"] = r["line"].replace("'", "’")
    k = len(ages)
    INDEX.write_text(json.dumps({
        "ages": [{"id": i, "label": label} for i, label in ages.items()],
        "requests": [{"id": i, "title": title, "request": asked[i]["request"], "answers": rows[n * k:(n + 1) * k]} for n, (i, title, _) in enumerate(PICKS)],
    }, indent=1, ensure_ascii=False) + "\n")
    for n, (i, title, _) in enumerate(PICKS):
        print(i, title)
        for r in rows[n * k:(n + 1) * k]:
            f = MESHES / f"{i}-{r['age']}.bin"
            print(f"   {r['age']:4} {'right' if r['right'] else 'wrong'} {r['kind']:9} {f.stat().st_size if f.exists() else 0:7} {'runs' if r.get('runs') else ''} {r['line']}")


if __name__ == "__main__":
    main()
