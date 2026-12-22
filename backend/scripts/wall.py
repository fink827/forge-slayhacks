"""Everything that shows the wall of machines, rebuilt by one command. Safe to run again.

    python scripts/wall.py --model "NAME AS THE PAGE GIVES IT" --date YYYY-MM-DD --exam DIR --mined DIR --lessons FILE.jsonl
        new machines from the model: every option goes to made_machines.py (its own text says what each takes)
    python scripts/wall.py
        the same machines: only the link previews and the loop are drawn again

It runs, in this order, and stops at the first that fails:
  1. made_machines.py (only when options are given): the stills, the solids the pages move, the machines as the site opens them
  2. share_cards.py: the link previews (frontend/public/og/*.jpg and frontend/src/app/opengraph-image.png)
  3. frontend/scripts/wall-loop.mjs: the wide loop, docs/screenshots/own-model/wall-loop.gif and .mp4

The pages move the machines live from the same solids, so there is no loop per machine to make. It needs what those scripts
need: the backend's Python, the frontend's node_modules (with Playwright's Chromium) and ffmpeg. With --sheet, only the
candidates are drawn (made_machines.py) and nothing else changes. No model is asked, and none of this is AI."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
FRONTEND = SCRIPTS.parents[1] / "frontend"


def steps(options: list[str]) -> list[tuple[list[str], Path]]:
    """(command, the folder it runs in) of each step, in order."""
    made = [([sys.executable, str(SCRIPTS / "made_machines.py"), *options], SCRIPTS.parent)] if options else []
    if "--sheet" in options:
        return made
    return [*made, ([sys.executable, str(SCRIPTS / "share_cards.py")], SCRIPTS.parent), (["node", "scripts/wall-loop.mjs"], FRONTEND)]


def main(options: list[str]) -> None:
    if {"-h", "--help"} & set(options):
        return print(__doc__)
    # asked for now, not after twenty minutes of building
    if missing := [x for x in ("node", "ffmpeg") if not shutil.which(x)]:
        raise SystemExit(f"not found: {', '.join(missing)}")
    for command, folder in steps(options):
        print(f"== {Path(command[1]).name}", flush=True)
        if subprocess.run(command, cwd=folder).returncode:
            raise SystemExit(f"{Path(command[1]).name} failed: nothing after it was run")


if __name__ == "__main__":
    main(sys.argv[1:])
