"""A system's results must not depend on Python's hash seed, which changes with every start of the server: the
gripper's motion check once ordered its moving parts by iterating a set (2026-12-08)."""
import json
import os
import subprocess
import sys
from pathlib import Path


BUILD = """
import json, sys
from forge.systems import examples
from forge.systems.build import assemble
s = examples.gripper()
next(p for p in s["parts"] if p["id"] == "finger_a")["params"]["width"] = 40     # the fingers then collide as it opens
b = assemble(s)
json.dump(b.summary(), sys.stdout, sort_keys=True, default=str)
"""


def _built(seed: str) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    out = subprocess.run([sys.executable, "-c", BUILD], cwd=Path(__file__).parent.parent, env=env, capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_the_wide_finger_gripper_is_the_same_under_two_hash_seeds():
    one, two = _built("0"), _built("1")     # before the fix these two differed
    assert {c["id"] for c in one["checks"] if c["status"] == "fail"} >= {"travel"}
    assert one == two
