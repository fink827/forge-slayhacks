"""Prepares the three example machines for the front page: their real solids, how they really move, and what FORGE found.

    python scripts/home_machines.py                # the three machines
    python scripts/home_machines.py --results DIR  # what the gripper's build package holds and how strong a finger is

It builds each example as the site does, derives its motion (forge/systems/motion.py) and steps the solids through it. A
machine whose motion cannot be derived, or whose parts meet on the way, stops the script: the front page never shows one.
From that it writes
  frontend/public/home/<id>.bin        the solids' triangles, so that showing one costs the server nothing (forge/systems/solids.py)
  frontend/src/data/home-machines.json the numbers the page states, all read from the build and its checks

  frontend/src/data/home-results.json  the same for the results; DIR gets the package's files and the finger's stress field

Then run frontend/scripts/home-pictures.mjs, with DIR, for the still pictures of the same solids. No model.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "frontend/src/data/home-machines.json"
RESULTS = ROOT / "frontend/src/data/home-results.json"
MESHES = ROOT / "frontend/public/home"
MACHINES = ["robot_chassis", "gear_reduction", "gripper"]


def make(name: str) -> dict[str, Any]:
    from forge.systems import examples, motion
    from forge.systems.build import assemble
    from forge.systems.solids import pack
    from forge.systems.view import view

    built = assemble(getattr(examples, name)())
    v = view(built)
    m = v["run"]["motion"]
    if not m:
        raise SystemExit(f"{name}: no motion: {v['run'].get('reason')}")
    found = motion.check(built, m)
    if found["status"] != "clear":
        raise SystemExit(f"{name}: {found['status']}: {found['headline']}")
    run = {k: m.get(k) for k in ("kind", "unit_per_s", "speed_m_s", "ground", "open", "close", "object")}
    run["groups"] = [{k: g.get(k) for k in ("components", "origin", "axis", "per_unit", "mesh")} for g in m["groups"]]
    MESHES.mkdir(parents=True, exist_ok=True)
    data = pack(v | {"motion": run}, {p.id: p.transform for p in built.parts.values()})
    (MESHES / f"{name}.bin").write_bytes(gzip.compress(data, 9, mtime=0))
    status = [c["status"] for c in v["checks"]]
    return {"id": name, "name": v["spec"]["name"], "parts": len(v["parts"]), "size_mm": [round(x, 1) for x in v["bbox"]["size"]],
            "checks": {s: status.count(s) for s in ("pass", "warn", "fail", "unknown")}, "motion": found["headline"],
            "speed_m_s": m.get("speed_m_s"), "speeds": m["speeds"], "object": m.get("object"), "jaw_mm": m.get("jaw_mm"), "bytes": len(data)}


def results(folder: Path) -> None:
    from forge.systems import examples, printing, strength
    from forge.systems.build import assemble
    from forge.systems.package import build_package

    built = assemble(examples.gripper())
    c = strength.check(built, "finger_a", with_field=True)
    if c["status"] != "pass":
        raise SystemExit(f"finger: {c['status']}: {c['detail']}")
    data, report, _ = build_package(built)
    if not report["ok"]:
        raise SystemExit("a file of the package failed its read-back")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "finger.json").write_text(json.dumps({"surface": {k: c["field"]["surface"][k] for k in ("positions", "indices", "von_mises")}}))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(folder / "package")
        names = z.namelist()
        sheet = z.read("PRINTING.md").decode()
    import pypdfium2
    pdf = pypdfium2.PdfDocument(str(folder / "package/drawing.pdf"))
    pdf[1].render(scale=1.6).to_pil().save(folder / "drawing.png")
    r, prints = c["results"], [n for n in names if n.startswith("print/")]
    total = re.search(r"about (\d+) g", sheet)
    RESULTS.write_text(json.dumps({
        "strength": {"part": c["title"].removeprefix("Strength of "), "safety_factor": r["safety_factor"], "asked": r["target_sf"],
                     "load_factor": r["load_factor"], "material": r["material"], "max_mpa": r["max_von_mises_mpa"]},
        "package": {"files": len(names), "sheets": len(pdf), "bytes": len(data)},
        "print": {"files": len(prints), "pieces": sum(int(re.search(r"_(\d+)x_", n)[1]) for n in prints), "filament_g": int(total[1]),
                  "bed_mm": printing.BED[0], "supports": "| yes |" in sheet.split("## ")[0].replace("| yes | no |", "")},
    }, indent=1, ensure_ascii=False) + "\n")
    print(RESULTS.read_text())


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--results", type=Path, metavar="DIR")
    o = a.parse_args()
    if o.results:
        return results(o.results)
    with ProcessPoolExecutor(2) as pool:
        rows = list(pool.map(make, MACHINES))
    INDEX.write_text(json.dumps({"machines": [{k: x for k, x in r.items() if k != "bytes"} for r in rows]}, indent=1, ensure_ascii=False) + "\n")
    for r in rows:
        print(f"{r['id']}: {r['parts']} parts, {r['checks']}, {r['bytes'] / 1e6:.2f} MB. {r['motion']}")


if __name__ == "__main__":
    main()
