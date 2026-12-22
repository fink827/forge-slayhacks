"""The ready-made link preview pictures of the site, from the pictures and numbers its pages already show.

    cd backend && python scripts/share_cards.py

Writes frontend/public/og/*.jpg (every machine of /made, the three examples, /made, /how-it-learned and the machine page)
and frontend/src/app/opengraph-image.png (the front page). Run it again after made_machines.py or home_machines.py."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from forge.systems import examples, share_card, view  # noqa: E402

FRONT, PUBLIC, DATA = ROOT / "frontend", ROOT / "frontend/public", ROOT / "frontend/src/data"
OG = PUBLIC / "og"
OURS = "Proposed by FORGE’s own small AI model. Built in CAD and checked by ordinary code."


def _picture(name: str) -> Image.Image:
    return Image.open(PUBLIC / name).convert("RGBA")


def _save(name: str, im: Image.Image) -> None:
    (OG / f"{name}.jpg").write_bytes(share_card.jpeg(im))


def main() -> None:
    OG.mkdir(exist_ok=True)
    made = json.loads((DATA / "made-machines.json").read_text())["machines"]
    for old in OG.glob("made-*.jpg"):
        old.unlink()
    for m in made:
        _save(f"made-{m['id']}", share_card.card(_picture(f"made/{m['id']}.webp"), m, OURS))

    for make in (examples.robot_chassis, examples.gear_reduction, examples.gripper):   # built now: the warnings are named
        facts = share_card.facts_of(json.loads(json.dumps(view.build_view(make()), default=float)))
        _save(make.__name__, share_card.card(_picture(f"home/{make.__name__}.webp"), facts, share_card.SHARED_BY))

    # one of each kind of machine first, so that a few pictures are not all the same thing
    seen: set[str] = set()
    varied = sorted(made, key=lambda m: m["name"] in seen or bool(seen.add(m["name"])))   # stable: firsts keep their order
    few = [_picture(f"made/{m['id']}.webp") for m in varied[:6]]
    _save("made", share_card.page(
        few, "Machines our own AI designed", "Each began as one sentence. FORGE’s code built each one in CAD, checked it and measured it.",
        f"{len(made)} machines, proposed by FORGE’s own small AI model."))
    _save("how-it-learned", share_card.page(
        [_picture(f"made/{m['id']}.webp") for m in varied[6:10]] or few[:4], "How we trained a small model for FORGE, and why it is not on the site",
        "A teacher builds every answer in CAD and measures it. Step through real examples in 3D, and every score.",
        "It missed its sealed exam, so it is not released."))
    _save("machine", share_card.page(
        [_picture("home/robot_chassis.webp")], "A machine, built and checked",
        "Real CAD parts that fit and move. Change a size and everything linked follows.", "Built, measured and checked by ordinary code."))
    share_card.page(
        [_picture("home/gear_reduction.webp")], "Change a machine in plain words.",
        "FORGE rebuilds it as real CAD parts that fit and move, and checks it.", "Free, no sign-in."
    ).save(FRONT / "src/app/opengraph-image.png", optimize=True)
    (FRONT / "src/app/opengraph-image.alt.txt").write_text(
        "FORGE: “Change a machine in plain words.” Beside it, a gear reduction in 3D, drawn from its real CAD parts.\n")
    print(len(list(OG.glob("*.jpg"))), "pictures in", OG.relative_to(ROOT))


if __name__ == "__main__":
    main()
