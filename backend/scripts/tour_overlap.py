"""The picture of the tour's refused step (frontend/public/tour/overlap.webp): the robot base with the deck the tour asks
for, which FORGE refuses, built anyway so that what would overlap can be seen. The shared volume is the exact boolean of the
two motors' solids. Ordinary code, no model. Run again when the tour's machine or sentences change:

    python scripts/tour_overlap.py
"""
from __future__ import annotations

import base64
import gzip
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from forge.systems import build as asm, build_cache, made, own_edit, plain_edit, view  # noqa: E402
from forge.systems.graph import resolve  # noqa: E402


def changed(spec: dict, text: str) -> dict:
    return own_edit.apply(spec, plain_edit.read(spec, text).answer)


def main() -> None:
    tour = build_cache.TOUR
    spec = json.loads(gzip.decompress(made.packed(tour["made"])))["build"]["spec"]
    wheels = view.build_view(changed(spec, tour["wheels"]))["spec"]
    refused = changed(wheels, tour["deck"])
    built = asm.assemble(resolve(refused))
    shown = view.view(built)

    def nums(c: dict, key: str, kind: str) -> list:
        return np.frombuffer(base64.b64decode(c["mesh"][key]), kind).round(3).tolist()

    solids = [{"part": c["part"], "p": nums(c, "positions", "<f4"), "i": nums(c, "indices", "<u4"), "e": nums(c, "edges", "<f4")}
              for c in shown["components"]]
    a, b = (built.parts[k].world[0].shape for k in ("motor_l", "motor_r"))
    both = a.intersect(b)
    volume = both.Volume()
    assert volume > 1000, "the two motors no longer overlap: this picture is not true any more"
    points, triangles = both.tessellate(0.05)
    solids.append({"part": "shared", "p": [round(v, 3) for q in points for v in q.toTuple()], "i": [n for t in triangles for n in t], "e": []})
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / "solids.json"
        job.write_text(json.dumps(solids))
        out = ROOT / "frontend" / "public" / "tour" / "overlap.webp"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["node", "scripts/tour-overlap.mjs", str(job), str(out)], cwd=ROOT / "frontend", check=True)
    print(f"{out.relative_to(ROOT)}: the two motors share {volume:,.0f} mm³")


if __name__ == "__main__":
    main()
