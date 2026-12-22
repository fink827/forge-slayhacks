"""Prepares the examples of the page /how-it-learned: real pairs of the generator, built and judged by FORGE here and now.

    python scripts/ownmodel_story.py --draw        # draw the picked seeds from the factory, then build them
    python scripts/ownmodel_story.py               # build the recorded pairs again (the factory may have changed since)
    python scripts/ownmodel_story.py --only 96     # one of them

The pairs are recorded in docs/evidence/ownmodel/story_pairs.json. From them this writes
  frontend/src/data/own-model-examples.json        the words, what was measured, the checks and the verdict
  frontend/public/how-it-learned/<seed>.bin        the solids' triangles, so that showing one costs the server nothing
Which pairs are shown is picked by hand. Whether one is kept, every measurement and every reason come from verify.check and
from FORGE's checks, never from this file: a pick whose verdict is not the expected one stops the script. No model.

A .bin file: the length of a JSON head (uint32), the head, padding to 4 bytes, then the arrays it points into. Points are
uint16 steps inside their part's own box (under 0.01 mm here); equal solids (screws) are stored once and placed by a matrix.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
PAIRS = ROOT / "docs/evidence/ownmodel/story_pairs.json"
INDEX = ROOT / "frontend/src/data/own-model-examples.json"
MESHES = ROOT / "frontend/public/how-it-learned"

# seed, a short title, the verdict it was picked for, and the parts to point at where the failed check names none itself
PICKS: list[tuple[int, str, bool, list[str]]] = [
    (58, "Motor and arm", True, []),
    (1109, "Robot base, wide wheels", False, []),
    (95, "Robot base, two decks", True, []),
    (1020, "Gearbox for a heavy load", False, ["motor", "pinion", "gear"]),
    (96, "Gripper", True, []),
    (1007, "Four motors, four wheels", True, []),
    (55, "Hatch on gas struts", True, []),
]
DIMS = {"face_width": "width", "body_length": "body length", "base_length": "base length", "upright_height": "height"}
DUTY = {"load_torque_ncm": ("Load", "N·cm"), "payload_kg": ("Payload", "kg"), "slope_deg": ("Slope", "°"), "speed_m_s": ("Speed", "m/s"),
        "open_deg": ("Opens by", "°"), "object_width": ("Object width", "mm")}


def number(v: float) -> str:
    return f"{round(v, 2):g}"


def measured_rows(claims: list[dict], got: list[dict], labels: dict[str, str]) -> list[dict[str, str]]:
    """Asked and measured, one row for each number or name of the request."""
    from forge.materials import MATERIALS
    from forge.systems.library import LIBRARY

    def whose(ids: list[str]) -> str:
        names = [labels[i] for i in ids]
        if len(names) == 1:
            return names[0]
        stems = {re.sub(r"^(Left|Right) | (\d+|[AB])$", "", n) for n in names}
        return (stems.pop().capitalize() + "s") if len(stems) == 1 else " to ".join(n.lower() if k else n for k, n in enumerate(names))

    out = []
    for c in sorted(claims, key=lambda c: c["at"]):
        values = next(g["measured"] for g in got if g["text"] == c["text"] and g["kind"] == c["kind"] and len(g["measured"]) and (
            isinstance(g["measured"][0], str) or abs(g["measured"][0] - c["value"]) < 0.03))
        how = "measured"
        if c["kind"] == "duty":
            what, unit = DUTY[c["key"]]
            found, how = number(values[0]) + ("" if unit == "°" else " ") + unit, "used in the checks"
        elif c["kind"] == "hardware":
            item = LIBRARY[values[0]].name.split(" (")[0]
            what, found, how = whose(c["parts"]), item if len(values) == 1 else f"{len(values)} × {item}", "placed"
        elif c["kind"] == "material":
            what, found, how = whose(c["parts"]) + ", material", MATERIALS[values[0]]["name"], "set"
        elif c["kind"] == "count":
            what, found, how = whose(c["parts"]), number(values[0]), "counted"
        elif c["kind"] == "gap":
            what, found = "Gap, " + whose(c["parts"]).lower(), number(values[0]) + " mm"
        elif c["kind"] == "size":
            what, found = f"{whose(c['parts'])}, {DIMS.get(c['dim'], c['dim'])}", number(values[0]) + " mm"
        else:
            raise SystemExit(f"no words for a {c['kind']}")
        row = {"what": what, "asked": c["text"], "found": found, "how": how}
        if row not in out:
            out.append(row)
    return out


def make(job: tuple[dict[str, Any], str, bool, list[str]]) -> dict[str, Any]:
    from forge.ownmodel.factory import Pair
    from forge.ownmodel.verify import check
    from forge.systems import shorthand
    from forge.systems.build import assemble
    from forge.systems.solids import pack
    from forge.systems.view import view

    raw, title, expected, look = job
    pair = Pair(**raw)
    verdict = check(pair)
    if verdict["ok"] != expected:
        raise SystemExit(f"seed {pair.seed}: picked as {'kept' if expected else 'thrown out'}, but FORGE says otherwise: {verdict['reasons']}")
    out: dict[str, Any] = {"id": str(pair.seed), "title": title, "request": pair.request, "shorthand": pair.shorthand,
                           "kept": verdict["ok"], "declined": pair.family == "cannot"}
    if out["declined"]:
        return out
    built = assemble(shorthand.read(pair.shorthand))
    v = view(built)
    MESHES.mkdir(parents=True, exist_ok=True)
    (MESHES / f"{pair.seed}.bin").write_bytes(pack(v, {p.id: p.transform for p in built.parts.values()}))
    failed = [c for c in v["checks"] if c["status"] == "fail"]
    labels = {p["id"]: p["label"] for p in v["parts"]}
    return out | {
        "numbers": sorted([c["at"] for c in pair.claims]),
        "size_mm": [round(x, 1) for x in v["bbox"]["size"]],
        "parts": [{"id": p["id"], "label": p["label"]} for p in v["parts"]],
        "measured": measured_rows(pair.claims, verdict["measured"], labels) if verdict.get("measured") else [],
        "checks": [{"id": c["id"], "title": c["title"], "status": c["status"], "plain": c.get("plain") or c["detail"]} for c in v["checks"]],
        "why": [{"check": c["title"], "detail": c["detail"]} for c in failed],
        "focus": sorted({p for c in failed for p in c.get("parts") or look}),
    }


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--draw", action="store_true", help="draw the picked seeds from the factory again and record them")
    a.add_argument("--only", type=int, nargs="+", help="build these seeds only and leave the others as they are in the page's file")
    o = a.parse_args()
    if o.draw:
        from forge.ownmodel.factory import generate
        from forge.ownmodel.verify import version
        PAIRS.write_text(json.dumps({"factory": version(), "pairs": [generate(s).to_json() for s, *_ in PICKS]}, indent=1, ensure_ascii=False) + "\n")
    recorded = json.loads(PAIRS.read_text())
    pairs = {p["seed"]: p for p in recorded["pairs"]}
    have = {e["id"]: e for e in json.loads(INDEX.read_text())["examples"]} if o.only else {}
    with ProcessPoolExecutor(2) as pool:
        for row in pool.map(make, [(pairs[s], title, kept, look) for s, title, kept, look in PICKS if not o.only or s in o.only]):
            have[row["id"]] = row
    rows = [have[str(s)] for s, *_ in PICKS]
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps({"factory": recorded["factory"], "examples": rows}, indent=1, ensure_ascii=False) + "\n")
    total = 0
    for r in rows:
        f = MESHES / f"{r['id']}.bin"
        total += f.stat().st_size if f.exists() else 0
        print(r["id"], "kept" if r["kept"] else "thrown out", f.stat().st_size if f.exists() else "no mesh", r["title"])
    print(f"{total / 1e6:.2f} MB of meshes")


if __name__ == "__main__":
    main()
