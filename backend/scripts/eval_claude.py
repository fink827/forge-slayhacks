"""Evaluate FORGE's Claude interpreter (and the offline parser as a baseline) on a fixed set of
realistic requests, then build every resulting spec with the CAD kernel.

    cd forge/backend
    ANTHROPIC_API_KEY=sk-ant-... .venv/bin/python scripts/eval_claude.py            # asks first
    .venv/bin/python scripts/eval_claude.py --rules-only                            # free baseline
    ... --model claude-sonnet-5-5 --effort low --limit 10 --yes
    .venv/bin/python scripts/eval_claude.py --rules-only --cases scripts/eval_sets/test.json

--cases FILE grades a JSON set (scripts/eval_sets/: "dev" is used to find and fix parser
failures; "test" is only scored, so its number isn't tuned to). A case may also state the
material, features the spec must include, the load and safety factor of a load check, and
equally good alternative readings (any one passes).

Grading is deterministic: the action, the template and every parameter the request states
(numbers within 1 %); the spec must also validate and build. Writes docs/eval/<stamp>.md and
.json. The key is read from the environment only and never written anywhere.

--provider gemini|groq|openrouter runs the same cases through the app's OpenAI-compatible
interpreter (forge/llm_compat.py) instead of Claude, with your own free-tier key: read from
GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY in the environment or backend/.env, never
printed or written. --provider-model picks another model at that provider; --pause waits between
cases, and a case that hits the provider's rate limit is retried after a minute (up to 3 times)
and is otherwise reported as "not answered", apart from the failures.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
ENV_FILE = pathlib.Path(__file__).resolve().parents[1] / ".env"

from forge import ai, llm_compat  # noqa: E402
from forge.engine import DesignError, build_design  # noqa: E402
from forge.spec import default_spec  # noqa: E402

PRICES = {  # $ per million tokens: input, output, cache read, cache write (≈1.25 × input)
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-sonnet-5-5": (2.0, 10.0, 0.20, 2.5),
}

# (current template or None, request, expected action, expected template, expected params)
CASES: list[tuple[str | None, str, str, str | None, dict]] = [
    (None, "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
     "create", "wheel", {"diameter": 65, "width": 15, "bore_diameter": 4, "bore_type": "d_shaft", "tire_groove": True}),
    (None, "I need a wheel for a robot, 80mm across and 20 mm thick, 5mm hex shaft", "create", "wheel",
     {"diameter": 80, "width": 20, "bore_type": "hex", "bore_diameter": 5}),
    (None, "Make a 3 inch wheel with a 1/4 inch bore", "create", "wheel", {"diameter": 76.2, "bore_diameter": 6.35}),
    (None, "Create a 20 tooth gear, mod 2, 10 mm face width, 6 mm D shaft", "create", "spur_gear",
     {"teeth": 20, "module": 2, "face_width": 10, "bore_diameter": 6, "bore_type": "d_shaft"}),
    (None, "Make a helical gear with 30 teeth, module 1, 25° helix, left-hand", "create", "spur_gear",
     {"teeth": 30, "module": 1, "helix_angle": 25, "helix_hand": "left"}),
    (None, "Make a 3:1 gear reduction with module 1.5, an 18-tooth pinion on a 5 mm D-shaft and an 8 mm gear bore, on a base plate.",
     "create", "gear_pair", {"module": 1.5, "pinion_teeth": 18, "gear_teeth": 54, "pinion_bore": 5, "gear_bore": 8, "base_plate": True}),
    (None, "Make an L bracket 50 x 40 x 20 mm, 4mm thick, with M4 holes and a gusset", "create", "bracket",
     {"base_length": 50, "upright_height": 40, "width": 20, "thickness": 4, "gusset": True}),
    (None, "Design an electronics enclosure 100 x 60 x 40 mm with a lid, 2 mm walls and vent slots", "create", "enclosure",
     {"length": 100, "width": 60, "height": 40, "lid": True, "wall": 2}),
    (None, "Design a flexible coupling for a 6 mm motor shaft and an 8 mm lead screw", "create", "shaft_coupler",
     {"bore_a_diameter": 6, "bore_b_diameter": 8}),
    (None, "Make a NEMA 17 motor mount plate, 5 mm thick", "create", "mounting_plate",
     {"grid_spacing_x": 31, "thickness": 5}),
    (None, "Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.", "create",
     "timing_pulley", {"profile": "gt2", "teeth": 20, "belt_width": 6, "bore_diameter": 5, "set_screws": 2}),
    (None, "Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.", "create",
     "belt_drive", {"profile": "gt2", "driver_teeth": 20, "driven_teeth": 60, "centre_distance": 80}),
    (None, "Design a pillow block for a 608 bearing with M5 mounting slots.", "create", "bearing_housing",
     {"bearing": "608", "style": "pillow_block", "slotted": True}),
    (None, "Make an M8 x 30 hex bolt", "create", "threaded_fastener", {"size": "m8", "length": 30, "kind": "hex_bolt"}),
    (None, "Make a spacer tube 12 mm OD, 6 mm ID, 15 mm long", "create", "custom",
     {"base_shape": "tube", "diameter": 12, "inner_diameter": 6, "height": 15}),
    (None, "Make a duct transition from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm", "create", "custom",
     {"base_shape": "loft"}),
    (None, "Make a bent tube 8 mm OD, 6 mm ID with a 90° bend, legs 40 and 50 mm, bend radius 15 mm", "create",
     "custom", {"base_shape": "sweep"}),
    (None, "Make me a phone stand shaped like a cat", "unsupported", None, {}),
    ("wheel", "Make the wheel 20% wider and add traction grooves", "modify", "wheel", {"width": 18}),
    ("wheel", "make the hub bigger", "modify", "wheel", {}),
    ("wheel", "double the width", "modify", "wheel", {"width": 30}),
    ("spur_gear", "add 10 more teeth", "modify", "spur_gear", {"teeth": 34}),
    ("enclosure", "remove the vents and add a 6 mm cable hole", "modify", "enclosure", {"cable_hole_diameter": 6}),
    ("timing_pulley", "use an HTD 3M belt", "modify", "timing_pulley", {"profile": "htd3m"}),
    ("bracket", "Will it hold 5 kg on the shelf?", "simulate", None, {}),
    ("gear_pair", "Use a 20° helix", "modify", "gear_pair", {"helix_angle": 20}),
    ("threaded_fastener", "make it a nut", "modify", "threaded_fastener", {"kind": "hex_nut"}),
]


def as_case(c) -> dict:
    """A built-in tuple case or a JSON case, as one dict."""
    if isinstance(c, dict):
        return {"current": None, "action": "create", **c}
    cur, req, act, tid, exp = c
    return {"current": cur, "request": req, "action": act, "template": tid, "params": exp}


def close(got, want) -> bool:
    num = (int, float)
    if isinstance(want, num) and not isinstance(want, bool) and isinstance(got, num) and not isinstance(got, bool):
        return abs(float(got) - want) <= 0.01 * max(abs(want), 1e-9)
    return got == want


def check_spec(spec: dict, exp: dict) -> list[str]:
    """What in `spec` differs from one reading `exp` (template, params, material, features)."""
    why = []
    tids = exp.get("template")
    if tids and spec["template"] not in (tids if isinstance(tids, list) else [tids]):
        why.append(f"template {spec['template']} ≠ {tids}")
        return why
    for k, v in (exp.get("params") or {}).items():
        got = spec["params"].get(k)
        if not close(got, v):
            why.append(f"{k} = {got!r} ≠ {v!r}")
    if exp.get("material") and spec.get("material") != exp["material"]:
        why.append(f"material {spec.get('material')!r} ≠ {exp['material']!r}")
    for want in exp.get("features_include") or []:
        if not any(all(close(f.get(k), v) for k, v in want.items()) for f in spec.get("features") or []):
            why.append(f"no feature like {want}")
    return why


def grade(case, res, build: bool = True) -> tuple[bool, list[str]]:
    c = as_case(case)
    a = res.action
    acts = c["action"] if isinstance(c["action"], list) else [c["action"]]
    why = []
    if a.action not in acts:
        why.append(f"action {a.action} ≠ {c['action']}")
    elif a.action in ("create", "modify"):
        if res.errors or res.spec is None:
            why.append("invalid spec: " + "; ".join(res.errors))
        else:
            readings = [{**{k: c.get(k) for k in ("template", "params", "material", "features_include")}, **alt}
                        for alt in c.get("alternatives") or [{}]]
            tried = [check_spec(res.spec, r) for r in readings]
            why += [] if any(not t for t in tried) else min(tried, key=len)
            if not why and build:
                try:
                    build_design(res.spec)
                except DesignError as e:
                    why.append("kernel: " + "; ".join(e.errors))
    elif a.action in ("simulate", "optimize"):
        if not a.load_n > 0:
            why.append("no load")
        if c.get("load_n") and not close(a.load_n, c["load_n"]):
            why.append(f"load {a.load_n} N ≠ {c['load_n']} N")
        if c.get("target_sf") and not close(a.target_sf, c["target_sf"]):
            why.append(f"safety factor {a.target_sf} ≠ {c['target_sf']}")
    return not why, why


def read_env(name: str, env_file: pathlib.Path = ENV_FILE) -> str | None:
    """`name` from the environment, else from backend/.env (`NAME=value`). Never printed."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip().removeprefix("export ").lstrip()
        k, sep, v = line.partition("=")
        if sep and k.strip() == name:
            return v.strip().strip("'\"") or None
    return None


def rate_limited(e: Exception) -> bool:
    return isinstance(e, ai.LLMError) and "rate limit" in str(e)


def run(interp, name: str, cases, build: bool = True, quiet: bool = False, pause: float = 0.0,
        retry_wait: float = 60.0) -> dict:
    """`quiet` prints only the score: for a held-out set whose individual failures stay unseen.
    A case the provider's rate limit stopped (after 3 retries) is "not answered": counted apart,
    never as a pass."""
    rows = []
    for case in cases:
        c = as_case(case)
        cur = default_spec(c["current"]) if c["current"] else None
        if pause and rows:
            time.sleep(pause)
        t = time.perf_counter()
        unanswered = False
        for retry in range(4):
            try:
                res = interp.interpret(c["request"], cur, []) if name != "rules" else interp.interpret(c["request"], cur)
                ok, why = grade(c, res, build)
                attempts = res.attempts
            except Exception as e:  # noqa: BLE001 - an eval records failures, it doesn't stop on them
                ok, why, attempts = False, [f"{type(e).__name__}: {e}"], 0
                if rate_limited(e):
                    unanswered = True
                    if retry < 3:
                        time.sleep(retry_wait)
                        t = time.perf_counter()
                        continue
            else:
                unanswered = False
            break
        rows.append({"request": c["request"], "pass": ok, "why": why, "seconds": round(time.perf_counter() - t, 2),
                     "attempts": attempts, **({"not_answered": True} if unanswered else {})})
        if not quiet:
            print(f"[{name}] {'PASS' if ok else 'FAIL'} {rows[-1]['seconds']:>6.2f}s  {c['request'][:70]}"
                  + ("" if ok else f"  ← {why}"))
    skipped = sum(bool(r.get("not_answered")) for r in rows)
    print(f"[{name}] {sum(r['pass'] for r in rows)}/{len(rows)} passed"
          + (f" ({skipped} not answered: rate limit)" if skipped else ""))
    return {"engine": name, "rows": rows, "passed": sum(r["pass"] for r in rows), "total": len(rows),
            "not_answered": skipped}


def cost(usage: dict, model: str) -> float | None:
    p = PRICES.get(model)
    if not p:
        return None
    return (usage["input_tokens"] * p[0] + usage["output_tokens"] * p[1] + usage["cache_read_input_tokens"] * p[2]
            + usage["cache_creation_input_tokens"] * p[3]) / 1e6


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=None, help="default: FORGE_LLM_MODEL or claude-opus-5-5")
    ap.add_argument("--effort", default=None, help="low | medium | high (default: FORGE_LLM_EFFORT or low)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--rules-only", action="store_true", help="only the free offline parser")
    ap.add_argument("--yes", action="store_true", help="don't ask before spending tokens")
    ap.add_argument("--out", default=str(pathlib.Path(__file__).resolve().parents[2] / "docs" / "eval"))
    ap.add_argument("--cases", help="a JSON set from scripts/eval_sets/ instead of the built-in cases")
    ap.add_argument("--no-build", action="store_true", help="skip building each spec with the kernel (quick runs)")
    ap.add_argument("--score-only", action="store_true",
                    help="print and write only the score, not the individual results (for the held-out test set)")
    ap.add_argument("--provider", choices=sorted(llm_compat.PROVIDERS),
                    help="run the app's OpenAI-compatible interpreter with your own free-tier key instead of Claude")
    ap.add_argument("--provider-model", help="another model at --provider (default: the app's default for it)")
    ap.add_argument("--pause", type=float, default=0.0, help="seconds to wait between cases (free-tier rate limits)")
    args = ap.parse_args(argv)
    if args.model:
        os.environ["FORGE_LLM_MODEL"] = args.model
    if args.effort:
        os.environ["FORGE_LLM_EFFORT"] = args.effort
    set_name = "built-in"
    cases = CASES
    if args.cases:
        data = json.loads(pathlib.Path(args.cases).read_text())
        set_name, cases = data.get("name", pathlib.Path(args.cases).stem), data["cases"]
    cases = cases[: args.limit] if args.limit else cases
    build, quiet = not args.no_build, args.score_only
    results = [run(ai.RuleInterpreter(), "rules", cases, build, quiet)]
    usage, model = None, ai.llm_config()["model"]
    engine = "claude"
    if args.provider and not args.rules_only:
        engine = args.provider
        if args.provider_model:
            os.environ[f"FORGE_{args.provider.upper()}_MODEL"] = args.provider_model
        prov = llm_compat.get(args.provider)
        key = read_env(f"{args.provider.upper()}_API_KEY")
        if prov is None or not key:
            print(f"No {args.provider.upper()}_API_KEY in the environment or backend/.env — ran the offline baseline only.")
        elif not llm_compat.valid_key(prov, key):
            print(f"The {prov.label} key has the wrong shape — ran the offline baseline only.")
        else:
            model = prov.model
            print(f"\nSending {len(cases)} requests to {prov.label} {model} (free tier; no cost estimate).")
            llm = llm_compat.CompatInterpreter(prov, key)
            results.append(run(llm, engine, cases, build, quiet, args.pause))
            usage = {**llm.usage, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    elif not args.rules_only:
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            print("No ANTHROPIC_API_KEY in the environment — ran the offline baseline only.")
        else:
            p = PRICES.get(model, PRICES["claude-opus-5-5"])
            est = len(cases) * (12000 * p[2] + 1500 * p[0] + 1200 * p[1]) / 1e6 + 12000 * p[3] / 1e6
            print(f"\nAbout to send {len(cases)} requests to {model} (effort {ai.llm_config()['effort']}). "
                  f"Rough estimate: ${est:.2f} (repair attempts can add more).")
            if not args.yes and input("Proceed? [y/N] ").strip().lower() != "y":
                print("Cancelled.")
                return 1
            llm = ai.LLMInterpreter()
            results.append(run(llm, "claude", cases, build, quiet))
            usage = llm.usage
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    spent = cost(usage, model) if usage and engine == "claude" else None
    if quiet:  # keep the held-out set's individual results unseen: scores only
        results = [{k: v for k, v in r.items() if k != "rows"} | {"rows": []} for r in results]
    report = {"stamp": stamp, "set": set_name, "built": build, "model": model, "provider": engine,
              "effort": ai.llm_config()["effort"] if engine == "claude" else None,
              "results": results, "usage": usage, "cost_usd": spent}
    (out / f"{stamp}-{set_name}.json").write_text(json.dumps(report, indent=2))
    lines = [f"# FORGE interpreter eval — {stamp}, set “{set_name}”"
             + ("" if build else " (specs not built)"), "",
             "| Engine | Passed | Not answered (rate limit) | Mean latency | Repair attempts > 1 |", "|---|---|---|---|---|"]
    for r in results:
        rows = r["rows"]
        lat = f"{sum(x['seconds'] for x in rows) / len(rows):.2f} s" if rows else "–"
        lines.append(f"| {r['engine']}{' (' + model + ')' if r['engine'] != 'rules' else ''} | {r['passed']}/{r['total']} | "
                     f"{r.get('not_answered', 0)} | {lat} | {sum(x['attempts'] > 1 for x in rows) if rows else '–'} |")
    if usage:
        lines += ["", f"Tokens: {usage['input_tokens']:,} in, {usage['output_tokens']:,} out, "
                  f"{usage['cache_read_input_tokens']:,} cache-read, {usage['cache_creation_input_tokens']:,} cache-write "
                  f"over {usage['calls']} calls" + (f" ≈ ${spent:.2f}" if spent is not None else "") + "."]
    lines += ["", "## Failures", ""]
    for r in results:
        for row in r["rows"]:
            if not row["pass"]:
                lines.append(f"- **{r['engine']}** — {row['request']} — {'; '.join(row['why'])}")
    (out / f"{stamp}-{set_name}.md").write_text("\n".join(lines) + "\n")
    print(f"\nReport: {out / (stamp + '-' + set_name + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
