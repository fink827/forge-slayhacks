"""The wall of machines FORGE's own model designed (the page /made), made again from the model's recorded answers.

    python scripts/made_machines.py --model "Qwen3.5 0.8B, trained by FORGE, round 2" --date 2026-12-20 \\
        --exam DIR_OF_AN_EXAM_RUN --mined DIR_WITH_right.jsonl_AND_ask.judged.jsonl [--work DIR] [--sheet]

A machine can be on the wall only if it is the model's first answer to a request it was not trained on (the practice exam, or
requests set aside: right.jsonl), was judged right then, and still is: this script reads the answer again, builds it, runs every
check, compares it with the request and steps it through its motion. One that fails any of that is left out and named. The
answers are used as they were written.

Which ones: first the keys in scripts/made_picks.json, chosen by eye, then whatever differs most from those already chosen, up
to --n. `--sheet` builds --n candidates and draws them all on one picture (WORK/sheet.webp) for choosing; the site's files stay.

It writes
  frontend/src/data/made-machines.json        what the page says of each: the request, parts, checks, what moves
  frontend/public/made/<id>.webp, <id>.bin    the picture (frontend/scripts/made-pictures.mjs) and the solids, for pointing at it
  backend/forge/systems/made_files/           each machine as the site opens it (forge/systems/made.py)
Builds are kept in WORK, so a second run takes a minute. No model is asked, and none of this is AI."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
PICKS = Path(__file__).with_name("made_picks.json")
PRACTICE = ROOT / "docs/evidence/ownmodel/exam/practice.json"
INDEX = ROOT / "frontend/src/data/made-machines.json"
PUBLIC = ROOT / "frontend/public/made"
LONGEST = 230         # characters of a request: it has to be read beside a picture
NEAR = 0.16           # two machines less different than this are twins to a visitor


# ------------------------------------------------------------------------------------------ the model's right first answers
def from_exam(folder: Path) -> list[dict]:
    said = {r["id"]: r["request"] for r in json.loads(PRACTICE.read_text())["requests"]}
    out = []
    for f in sorted(folder.glob("p[0-9]*.json")):
        if "." in f.stem:
            continue
        got = json.loads(f.read_text())
        first = folder / f"{f.stem}.attempt1.json"
        if got["pass"] and got["proposals"] == 1 and not got["declined"] and got["id"] in said and first.exists():
            out.append({"id": got["id"], "request": said[got["id"]], "answer": json.loads(first.read_text())["answer"], "from": "practice exam"})
    return out


def from_mined(folder: Path) -> list[dict]:
    """Of the answers to requests set aside, the ones written the way the model is most sure of (temperature 0)."""
    def rows(name: str) -> list[dict]:
        return [json.loads(x) for x in (folder / name).read_text().splitlines() if x.strip()]

    said = {json.dumps(r["key"]): r["request"] for r in rows("right.jsonl")}
    out = []
    for r in rows("ask.judged.jsonl"):
        seed, warmth = r["key"]
        if warmth == 0.0 and r["problems"] == [] and not r["answer"].startswith("cannot"):
            out.append({"id": f"m{seed}", "request": said[json.dumps(seed)], "answer": r["answer"], "from": "requests set aside", "same": bool(r.get("same"))})
    return out


# ------------------------------------------------------------------------------------------ how different two machines are
def number(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def features(spec: dict) -> dict:
    """What one sees first: which parts and how many, the large sizes, how it is put together."""
    kinds: Counter = Counter()
    sizes: dict[str, float] = {}
    for p in spec["parts"]:
        kind = p.get("hardware") or p["template"]
        kind = "nema17" if kind.startswith("stepperonline") else "bearing" if kind.startswith("bearing") else kind
        par = p.get("params") or {}
        if kind == "custom":
            kind = "round" if par.get("base_shape") == "cylinder" else "block"
        kinds[kind] += 1
        for k in ("length", "width", "diameter", "height", "teeth", "thickness", "upright_height"):
            v = number(par.get(k))
            if v:
                sizes[f"{kind} {k}"] = max(v, sizes.get(f"{kind} {k}", 0))
    duty = (spec.get("duty") or {}).get("kind")
    meets = Counter(re.sub(r"\w+\.(\w+?)(_\d+)?$", r"\1", m["a"]) + ">" + re.sub(r"\w+\.(\w+?)(_\d+)?$", r"\1", m["b"]) for m in spec.get("mates", []))
    return {"kinds": kinds, "sizes": sizes, "duty": duty, "meets": meets}


def _apart(a: Counter, b: Counter) -> float:
    keys = set(a) | set(b)
    return 1 - sum(min(a[k], b[k]) for k in keys) / max(1, sum(max(a[k], b[k]) for k in keys))


def apart(a: dict, b: dict) -> float:
    """0 the same, 1 nothing in common."""
    new = len(set(a["kinds"]) ^ set(b["kinds"])) / max(1, len(set(a["kinds"]) | set(b["kinds"])))
    both = set(a["sizes"]) & set(b["sizes"])
    size = sum(min(1.0, abs(math.log(a["sizes"][k] / b["sizes"][k]))) for k in both) / len(both) if both else 1.0
    return 0.35 * new + 0.25 * _apart(a["kinds"], b["kinds"]) + 0.2 * _apart(a["meets"], b["meets"]) + 0.1 * (a["duty"] != b["duty"]) + 0.1 * size


def order(rows: list[dict], first: list[str], n: int, leave: set[str]) -> list[dict]:
    """The picked ones, then each time the one furthest from all before it. Goes on past `n`: some won't build any more."""
    by = {r["id"]: r for r in rows if r["id"] not in leave}
    out = [by.pop(k) for k in first if k in by]
    near = {k: min((apart(r["f"], o["f"]) for o in out), default=1.0) for k, r in by.items()}

    def worth(k: str) -> float:
        r = by[k]
        words = len(r["request"])
        return near[k] - (0.06 if r.get("same") else 0) - 0.0006 * max(0, words - 130) + (0.04 if "nema17" in r["f"]["kinds"] else 0)

    while by and len(out) < max(2 * n, len(first) + n):
        k = max(by, key=lambda k: (worth(k), k))
        if near[k] < NEAR:
            break
        r = by.pop(k)
        out.append(r)
        near = {j: min(near[j], apart(by[j]["f"], r["f"])) for j in by}
    return out


# ------------------------------------------------------------------------------------------ built, checked, compared, run
def make(row: dict, work: str) -> dict:
    """Runs in a worker. {"why": the reason it can't be shown} or the machine."""
    from forge.systems import architect, made, own
    from forge.systems.solids import pack
    from forge.systems.view import _assemble

    name = hashlib.sha256(json.dumps([row["request"], row["answer"], made.code()]).encode()).hexdigest()[:24]
    kept = Path(work) / f"{name}.json.gz"
    if kept.exists():
        return json.loads(gzip.decompress(kept.read_bytes())) | {"bin": str(kept.with_suffix("").with_suffix(".bin"))}
    try:
        spec, declined, problems = own.read(row["answer"])
        if spec is None or problems or declined:
            return {"why": "; ".join(problems) or "declined"}
        got = made.machine(spec, row["request"])
        b, asked, run = got["build"], got["asked"], got["motion"]
        if bad := architect.judge(b):
            return {"why": "; ".join(bad)[:300]}
        if asked is None or (bad := own.differences(asked)):
            return {"why": "; ".join(bad if asked else ["not compared"])[:300]}
        if run["check"] and run["check"]["status"] == "collision":
            return {"why": "run: " + run["check"]["headline"]}
        m = run["motion"]
        move = {"kind": "turn", "unit_per_s": 0, "groups": []} if not m else {k: m.get(k) for k in ("kind", "unit_per_s", "speed_m_s", "ground", "open", "close", "object")}
        if m:
            move["groups"] = [{k: g.get(k) for k in ("components", "origin", "axis", "per_unit", "mesh")} for g in m["groups"]]
        built = _assemble(spec)
        data = gzip.compress(pack(b | {"motion": move}, {p.id: p.transform for p in built.parts.values()}), 9, mtime=0)
    except Exception as e:  # noqa: BLE001  whatever it is, that machine is not shown
        return {"why": f"{type(e).__name__}: {e}"[:300]}
    out = {"spec": spec, **got}
    kept.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode(), 5, mtime=0))
    kept.with_suffix("").with_suffix(".bin").write_bytes(data)
    return out | {"bin": str(kept.with_suffix("").with_suffix(".bin"))}


def entry(row: dict, got: dict) -> dict:
    """What the page says of a machine: nothing but what is in its build."""
    b, m = got["build"], got["motion"]["motion"]
    checks = [*([got["motion"]["row"]] if got["motion"].get("row") else []), *b["checks"]]     # as the machine's own page counts them
    status = Counter(c["status"] for c in checks)
    return {"id": row["id"], "request": row["request"], "name": b["spec"]["name"], "parts": len(b["parts"]),
            "size_mm": [round(x, 1) for x in b["bbox"]["size"]], "checks": {s: status[s] for s in ("pass", "warn", "fail", "unknown")},
            "warnings": [c["title"] for c in checks if c["status"] == "warn"],
            "moves": None if not m else "drives" if m.get("ground") else "grips" if m["kind"] == "swing" else "turns",
            "from": row["from"]}


def learned(files: list[Path], requests: set[str]) -> set[str]:
    """The requests that are in what the model was trained on: it may know those by heart, so they can't be shown as new to it."""
    found: set[str] = set()
    for f in files:
        with f.open() as lines:
            for line in lines:
                if line.strip():
                    found |= {t for m in json.loads(line)["messages"] if (t := m["content"].strip()) in requests}
    return found


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--exam", type=Path, action="append", default=[], help="a run of the practice exam (pNN.json, pNN.attempt1.json)")
    a.add_argument("--mined", type=Path, action="append", default=[], help="a folder with right.jsonl and ask.judged.jsonl")
    a.add_argument("--lessons", type=Path, action="append", default=[], help="the rows this model was trained on (jsonl with messages): a request among them is never shown")
    a.add_argument("--model", required=True, help="the model's name as the page gives it")
    a.add_argument("--date", required=True, help="the day it answered, YYYY-MM-DD")
    a.add_argument("--n", type=int, default=27)
    a.add_argument("--work", type=Path, default=Path.home() / ".cache/forge-made")
    a.add_argument("--workers", type=int, default=1)
    a.add_argument("--max-load", type=float, default=0, help="wait with the pictures, which need a browser, until this computer is less busy")
    a.add_argument("--sheet", action="store_true", help="only draw the candidates side by side")
    o = a.parse_args()
    from forge.systems import made, own

    picks = json.loads(PICKS.read_text()) if PICKS.exists() else {}
    rows, unread = [], 0
    for r in [*(x for d in o.exam for x in from_exam(d)), *(x for d in o.mined for x in from_mined(d))]:
        if len(r["request"]) > LONGEST:
            continue
        spec, _, problems = own.read(r["answer"])
        if spec is None or problems:
            unread += 1
            continue
        rows.append(r | {"f": features(spec)})
    if o.lessons:
        known = learned(o.lessons, {r["request"].strip() for r in rows})
        rows = [r for r in rows if r["request"].strip() not in known]
        print(f"{len(known)} requests were in its lessons and are left out")
    else:
        print("NOT CHECKED: whether the model was trained on any of these requests. The page says it was not: give --lessons, or only requests kept from it")
    print(f"{len(rows)} right first answers with a short enough request; {unread} FORGE no longer reads")
    todo = order(rows, picks.get("keys", []), o.n, set(picks.get("leave", [])))
    o.work.mkdir(parents=True, exist_ok=True)
    shown: list[tuple[dict, dict]] = []
    with ProcessPoolExecutor(o.workers) as pool:
        # a few more than needed at a time: the next takes the place of one that is refused
        while todo and len(shown) < o.n:
            part, todo = todo[:o.n - len(shown)], todo[o.n - len(shown):]
            for row, got in zip(part, pool.map(make, part, [str(o.work)] * len(part))):
                if "why" in got:
                    print(f"  left out {row['id']}: {got['why']}", flush=True)
                else:
                    shown.append((row, got))
                    print(f"  {row['id']}: {len(got['build']['parts'])} parts. {row['request'][:90]}", flush=True)
    want = picks.get("order", [])
    shown.sort(key=lambda x: want.index(x[0]["id"]) if x[0]["id"] in want else len(want))     # (stable)
    out = o.work / "pictures"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    looks = picks.get("look", {})
    (out / "job.json").write_text(json.dumps([{"id": r["id"], "bin": g["bin"], "parts": {p["id"]: p.get("template") for p in g["spec"]["parts"]},
                                              "look": looks.get(r["id"], {})} for r, g in shown]))
    while o.max_load and os.getloadavg()[0] > o.max_load:
        time.sleep(15)
    subprocess.run(["node", str(ROOT / "frontend/scripts/made-pictures.mjs"), str(out)], check=True)
    found = json.loads((out / "looks.json").read_text())
    if o.sheet:
        return sheet(shown, out, o.work / "sheet.webp")
    for folder in (PUBLIC, made.HERE):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
    for r, g in shown:
        shutil.copyfile(out / f"{r['id']}.webp", PUBLIC / f"{r['id']}.webp")
        shutil.copyfile(g["bin"], PUBLIC / f"{r['id']}.bin")
        (made.HERE / f"{r['id']}.json.gz").write_bytes(made.pack({"id": r["id"], "request": r["request"], "answer": r["answer"], "model": o.model,
                                                                 "date": o.date, **{k: g[k] for k in ("spec", "asked", "build", "motion")}}))
    (made.HERE / "index.json").write_text(json.dumps({"code": made.code(), "ids": [r["id"] for r, _ in shown]}, indent=1) + "\n")
    INDEX.write_text(json.dumps({"model": o.model, "date": o.date, "machines": [entry(r, g) | {"look": found[r["id"]]} for r, g in shown]},
                                indent=1, ensure_ascii=False) + "\n")
    total = sum(f.stat().st_size for d in (PUBLIC, made.HERE) for f in d.iterdir())
    print(f"{len(shown)} machines on the wall, {total / 1e6:.1f} MB in all")


def sheet(shown: list[tuple[dict, dict]], pictures: Path, to: Path) -> None:
    import textwrap

    from PIL import Image, ImageDraw

    w, h = 480, 400
    all_ = Image.new("RGB", (4 * w, math.ceil(len(shown) / 4) * h), "#1b1a19")
    pen = ImageDraw.Draw(all_)
    for i, (r, g) in enumerate(shown):
        x, y = i % 4 * w, i // 4 * h
        im = Image.open(pictures / f"{r['id']}.webp").resize((w, 320))
        all_.paste(im, (x, y), im)
        e = entry(r, g)
        pen.text((x + 8, y + 318), f"{r['id']}  {e['parts']} parts, {e['moves']}, warns: {len(e['warnings'])}\n" + "\n".join(textwrap.wrap(r["request"], 76)[:4]), fill="#ddd")
    all_.save(to, quality=85)
    print(to)


if __name__ == "__main__":
    main()
