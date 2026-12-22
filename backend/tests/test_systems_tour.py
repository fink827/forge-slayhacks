"""The front page's one-minute tour: the server warms exactly the sentences the page will say, and each does what the tour's
captions say it does."""
from __future__ import annotations

import asyncio
import gzip
import json
from pathlib import Path

from forge.systems import build_cache, drive, made, motion, motion_fix, own_change, plain_edit, view

PAGE = Path(__file__).parents[2] / "frontend" / "src" / "data" / "tour.json"


def test_the_server_warms_what_the_page_says():
    assert json.loads(PAGE.read_text()) == build_cache.TOUR
    shown = PAGE.parents[1] / "components" / "systems" / "recorded" / f"{build_cache.TOUR['screw']}.json"
    recorded = json.loads(shown.read_text())
    assert json.loads(build_cache.SCREW.read_text()) == {"request": recorded["request"], "spec": recorded["spec"]}


def test_the_arm_passes_standing_still_hits_its_screw_and_is_fixed():
    screw = json.loads(build_cache.SCREW.read_text())
    built = view.build_view(screw["spec"])
    assert all(c["status"] != "fail" for c in built["checks"])      # "passed every check standing still"
    run = motion.motion_view(built["spec"])
    assert run["check"]["status"] == "collision"                     # "run, it hits its own screw"
    fix = motion_fix.fix_view(built["spec"], screw["request"], run)
    assert fix["finished"] and fix["choices"]                        # "FORGE offers a fix"


def _say(spec: dict, text: str) -> dict:
    async def build(s: dict, _seconds: float):
        return view.build_view(s)

    async def run():
        async for ev in own_change.by_code(spec, plain_edit.read(spec, text), build, None):
            if ev["type"] == "result":
                return ev["data"]

    return asyncio.run(run())


def test_each_step_of_the_tour_does_what_its_caption_says():
    machine = json.loads(gzip.decompress(made.packed(build_cache.TOUR["made"])))
    spec = machine["build"]["spec"]
    # "What was asked, beside what was measured": nothing differs; "Run it": clear
    assert not machine["asked"]["summary"]["differs"]
    assert machine["motion"]["check"]["status"] == "clear"

    wheels = _say(spec, build_cache.TOUR["wheels"])      # "both wheels grow, and the skids follow"
    assert wheels["kind"] == "changed" and not wheels["failing"]
    followed = " ".join(f"{r['name']} {r['what']}" for r in wheels["rows"] if r["how"] == "follows").lower()
    assert "right wheel" in followed and "skid" in followed
    bigger = wheels["build"]["spec"]

    deck = _say(bigger, build_cache.TOUR["deck"])      # "too narrow to hold both motors: FORGE refuses, and shows where"
    assert deck["kind"] == "refused" and {"motor_l", "motor_r"} <= set(deck["error_parts"])
    assert any("motor_l" in e and "motor_r" in e for e in deck["errors"])

    # "an Arduino program for its motors, with wiring"
    program = drive.drive_view(bigger)["drive"]
    assert program and program["code"] and len(program["wiring"]) == 2
