"""Measure the Systems Architect on a written set of requests, through the local route.

    GEMINI_API_KEY is read from the env file named on the command line and sent only in a header:
    python -m forge.bench.architect_eval --set development --env <path to .env> [--only id,id] [--out DIR]

`judge` is the pass criterion, fixed before the first run: the route's `ok`, and the numbers the
request states found in the final spec. It reads the built result, not the model's notes.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

RUNS = Path(__file__).resolve().parents[3] / "docs" / "evidence" / "systems" / "architect_runs"
MOTORS = ("nema17", "stepperonline")


def _near(a: Any, b: float, tol: float = 0.5) -> bool:
    return isinstance(a, (int, float)) and abs(a - b) <= tol


def _dims(p: dict) -> list[float] | None:
    """Thickness, width, length of a flat or long made part, smallest first."""
    q = p["params"]
    if p.get("template") == "mounting_plate":
        return sorted((q["thickness"], q["width"], q["length"]))
    if p.get("template") == "custom" and q.get("base_shape") == "box":
        return sorted((q["height"], q["width"], q["length"]))
    return None


def _centre(p: dict, placed: dict) -> tuple[list[float], list[float]]:
    """(centre of a plate, its normal) in the world, from its placed transform."""
    q, t = p["params"], placed[p["id"]]["transform"]
    size = [q["length"], q["width"], q["thickness"] if p["template"] == "mounting_plate" else q["height"]]
    k = size.index(min(size))
    mid = [0.0, 0.0, size[2] / 2]
    return [sum(t[r][c] * mid[c] for c in range(3)) + t[r][3] for r in range(3)], [t[r][k] for r in range(3)]


def check(e: dict, build: dict) -> str | None:
    """None when the expectation holds on the built system, else what is missing."""
    parts = build["spec"]["parts"]
    placed = {p["id"]: p for p in build["parts"]}
    n = e.get("n", 1)
    if "motors" in e:
        got = [p for p in parts if (p.get("hardware") or "").startswith(MOTORS)]
        ok = len(got) == n and all(p["hardware"] in e["motors"] for p in got)
        return None if ok else f"wanted {n} motor(s) of {e['motors']}, got {[p['hardware'] for p in got]}"
    if "motor_option" in e:
        got = [p for p in parts if (p.get("hardware") or "").startswith(MOTORS) and _near(p["params"].get(e["motor_option"]), e["is"])]
        return None if len(got) >= n else f"{len(got)} of {n} motors have {e['motor_option']} {e['is']}"
    if "hardware_prefix" in e:
        k = sum((p.get("hardware") or "").startswith(e["hardware_prefix"]) for p in parts)
        return None if k >= n else f"{k} of {n} {e['hardware_prefix']}"
    if "template" in e:
        k = sum(p.get("template") == e["template"] and all(_near(p["params"].get(a), b, 0.01) for a, b in e.get("params", {}).items())
                for p in parts)
        return None if k >= n else f"{k} of {n} {e['template']} {e.get('params', '')}"
    if "plate" in e or "plate_gap" in e or "bar" in e:
        flat = [(p, d) for p in parts if (d := _dims(p))]
        if "bar" in e:
            k = sum(_near(d[2], e["bar"]) and ("width" not in e or _near(d[1], e["width"]) or _near(d[0], e["width"])) for _, d in flat)
            return None if k >= n else f"{k} of {n} arms {e['bar']} mm long" + (f", {e['width']} mm wide" if "width" in e else "")
        if "plate" in e:
            w, l = sorted(e["plate"])
            k = sum(_near(d[1], w) and _near(d[2], l) and ("thickness" not in e or _near(d[0], e["thickness"])) for _, d in flat)
            return None if k >= n else f"{k} of {n} plates {l} × {w}" + (f" × {e['thickness']}" if "thickness" in e else "")
        big = max((d[1] * d[2] for _, d in flat), default=0)      # the plates: the largest flat parts
        rows = [(_centre(p, placed), d[0]) for p, d in flat if d[1] * d[2] > 0.9 * big]
        if not rows:
            return "no plates"
        axis = rows[0][0][1]
        pos = sorted((sum(a * b for a, b in zip(c, axis)), t) for (c, _), t in rows)
        gaps = [b[0] - a[0] - (a[1] + b[1]) / 2 for a, b in zip(pos, pos[1:])]
        k = sum(_near(g, e["plate_gap"]) for g in gaps)
        return None if k >= n else f"gaps between plates {[round(g, 2) for g in gaps]}, wanted {n} of {e['plate_gap']} mm"
    if "disc" in e:
        def is_disc(p):
            q = p["params"]
            if p.get("template") == "wheel":
                return _near(q["diameter"], e["disc"]) and ("width" not in e or _near(q["width"], e["width"]))
            return (p.get("template") == "custom" and q.get("base_shape") in ("cylinder", "tube") and _near(q["diameter"], e["disc"])
                    and ("width" not in e or _near(q["height"], e["width"])))
        k = sum(map(is_disc, parts))
        return None if k >= n else f"{k} of {n} wheels or discs of {e['disc']} mm" + (f", {e['width']} mm wide" if "width" in e else "")
    if "rod" in e:
        d, l = e["rod"]
        k = sum(p.get("template") == "custom" and p["params"].get("base_shape") == "cylinder" and _near(p["params"]["diameter"], d)
                and p["params"]["height"] > d and (l is None or _near(p["params"]["height"], l)) for p in parts)
        return None if k >= n else f"{k} of {n} shafts Ø{d}" + (f" × {l}" if l else "")
    if "ratio" in e:
        z = sorted(p["params"]["teeth"] for p in parts if p.get("template") == "spur_gear")
        return None if len(z) == 2 and abs(z[1] / z[0] / e["ratio"] - 1) <= 0.02 else f"gears with {z} teeth, wanted {e['ratio']} : 1"
    if "duty" in e:
        got = (build["spec"].get("duty") or {}).get(e["duty"])
        return None if _near(got, e["is"], 1e-6 + 0.005 * abs(e["is"])) else f"duty {e['duty']} is {got}, wanted {e['is']}"
    if "screws" in e:
        k = sum(p["id"].startswith("screw_") for p in build["parts"])
        return None if k >= e["screws"] else f"{k} screws, wanted {e['screws']}"
    if "motor_distance" in e:
        at = [[r[3] for r in placed[p["id"]]["transform"][:3]] for p in parts if (p.get("hardware") or "").startswith(MOTORS)]
        d = math.dist(*at) if len(at) == 2 else None
        return None if d is not None and _near(d, e["motor_distance"]) else f"motors {d} mm apart, wanted {e['motor_distance']}"
    raise ValueError(f"unknown expectation {e}")


def judge(entry: dict, result: dict | None) -> tuple[bool, list[str]]:
    """(pass, why not). `result` is the route's final `result` data, None when there was none."""
    if result is None:
        return False, ["the route returned no result"]
    if entry.get("cannot"):
        if result.get("error"):
            return False, [f"error: {result['error']}"]
        return (False, ["a design was accepted for something FORGE cannot express"]) if result["ok"] else (True, [])
    if not result["ok"]:
        return False, ["no proposal passed FORGE's checks"]
    missed = [m for e in entry["expect"] if (m := check(e, result["build"]))]
    return not missed, missed


def read_key(env: Path) -> str:
    for line in env.read_text().splitlines():
        if line.strip().startswith("GEMINI_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    sys.exit("no GEMINI_API_KEY in that file")


def run_one(entry: dict, url: str, key: str) -> tuple[dict, bool]:
    """(the record, whether to stop the whole run: the quota is used up)."""
    import httpx

    t0, events, result, error = time.time(), [], None, None
    with httpx.stream("POST", url + "/api/systems/architect", json={"request": entry["request"]}, timeout=900,
                      headers={"X-Forge-Client": "architect-eval-0001", "X-LLM-Provider": "gemini", "X-LLM-Key": key}) as r:
        if r.status_code != 200:
            r.read()
            error = f"HTTP {r.status_code}: {r.text[:300]}"
        else:
            for line in r.iter_lines():
                ev = json.loads(line) if line.strip() else {"type": ""}
                if ev["type"] == "result":
                    result = ev["data"]
                elif ev["type"] == "error":
                    error = ev["message"]
                elif ev["type"] in ("working", "attempt"):
                    events.append(ev)
    ok, missed = judge(entry, result)
    res = result or {}
    b = res.get("build") or {}
    rec = {"id": entry["id"], "kind": entry["kind"], "request": entry["request"], "date": time.strftime("%Y-%m-%d"),
           "pass": ok, "missed": missed, "route_ok": res.get("ok"), "model": res.get("model"), "tokens": res.get("tokens"),
           "seconds": round(time.time() - t0, 1), "stopped_by": res.get("stopped_by"), "error": error or res.get("error"),
           "declined": (res.get("stopped_by") or "") if "no parts for this" in (res.get("stopped_by") or "") else None, "waits": [e["text"] for e in events if "rate limit" in e.get("text", "")],
           "attempts": res.get("attempts") or [e for e in events if e["type"] == "attempt"], "notes": res.get("notes"),
           "checks": [{k: c.get(k) for k in ("id", "status", "basis", "detail")} for c in b.get("checks", [])], "spec": b.get("spec")}
    return rec, "quota" in (rec["error"] or "")


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--set", choices=("development", "heldout"), required=True)
    a.add_argument("--env", type=Path, required=True)
    a.add_argument("--url", default="http://127.0.0.1:8050")
    a.add_argument("--only", default="")
    a.add_argument("--out", type=Path, default=RUNS)
    o = a.parse_args()
    key = read_key(o.env)
    entries = json.loads((RUNS / f"requests_{o.set}.json").read_text())["requests"]
    only = [x for x in o.only.split(",") if x]
    o.out.mkdir(parents=True, exist_ok=True)
    passed = done = 0
    for e in entries:
        if only and e["id"] not in only:
            continue
        rec, stop = run_one(e, o.url, key)
        text = json.dumps(rec, indent=1, ensure_ascii=False)
        assert key not in text, "the key is in the record: not saved"
        (o.out / f"{e['id']}.json").write_text(text + "\n")
        done += 1
        passed += rec["pass"]
        print(f"{'PASS' if rec['pass'] else 'FAIL'}  {e['id']}  proposals {len(rec['attempts'])}  tokens {rec['tokens']}  "
              f"{rec['seconds']} s  {rec['declined'] or rec['error'] or '; '.join(rec['missed'])}", flush=True)
        if stop:
            print("The quota is used up: stopped.")
            break
    print(f"{passed} of {done}")


if __name__ == "__main__":
    main()
