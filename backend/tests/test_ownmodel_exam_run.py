"""The exam started as a program takes the answers of the site's own converter (they were refused as another class's)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_program_takes_the_converters_answers(tmp_path):
    (tmp_path / "said.py").write_text("def source(request, previous=None):\n    return 'cannot no springs here'\n")
    exam = ROOT / "docs/evidence/ownmodel/exam/practice.json"
    one = next(r["id"] for r in json.loads(exam.read_text())["requests"] if r["category"] == "decline")
    out = subprocess.run([sys.executable, "-m", "forge.bench.ownmodel_exam", "run", str(exam), "--out", str(tmp_path / "out"), "--only", one,
                          "--source-func", "said:source", "--convert", "forge.bench.ownmodel_source:convert"],
                         cwd=ROOT / "backend", env={"PYTHONPATH": f"{ROOT / 'backend'}:{tmp_path}", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    r = json.loads((tmp_path / "out" / f"{one}.json").read_text())
    assert r["declined"] and "TypeError" not in str(r["why"]), out.stderr[-800:]
