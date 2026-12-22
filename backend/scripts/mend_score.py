"""How many of the model's failed first answers does the mender (forge/systems/mend.py) rescue, and are the rescued machines
what `right` describes?

    python scripts/mend_score.py DATA_DIR [--only even|odd] [--limit N] [--workers 3] [--out FILE.jsonl] [--cache FILE.jsonl]

DATA_DIR holds right.jsonl ({key, request, right, family}) and ask.judged.jsonl ({key: [seed, temperature], answer, problems}).
Even seeds are the half to develop on, odd seeds the half that only measures; both are reported. A failure is rescued when a
candidate of `mend` reads, builds, passes every check and every number of the request (verify.judged, which is what the site
asks of a proposal). A rescue is "wrong" when its parts, their counts and their main sizes are not those of `right`.
Run from backend/, with nice: every judged candidate is a build.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_CACHE: dict[str, list[str]] = {}
_CACHE_FILE: Path | None = None


def _key(text: str, request: str) -> str:
    return hashlib.sha256(json.dumps([text, request]).encode()).hexdigest()


def judged(text: str, request: str) -> list[str]:
    from forge.ownmodel import verify

    k = _key(text, request)
    if k in _CACHE:
        return _CACHE[k]
    problems = verify.judged(text, request)[0]
    _CACHE[k] = problems
    if _CACHE_FILE:
        with _CACHE_FILE.open("a") as f:
            f.write(json.dumps({"k": k, "problems": problems}) + "\n")
    return problems


def signature(text: str) -> list[tuple]:
    """The parts of a machine, groups spelled out: what each is made of or bought as, and its main sizes."""
    from forge.systems import shorthand
    from forge.systems.graph import resolve

    res = resolve(shorthand.read(text))
    out = []
    for p in res.spec.parts:
        pid = p.id
        kind = p.hardware or (p.params or {}).get("base_shape") and f"{p.template}:{p.params['base_shape']}" or p.template
        key = f"{p.template}:{(p.params or {}).get('base_shape')}" if p.template == "custom" else p.template
        dims = []
        for d in shorthand.MAIN.get({"custom:box": "box", "custom:cylinder": "cylinder", "custom:tube": "tube"}.get(key, p.template), ()):
            try:
                v = res.get(f"{pid}.{d}")
                dims.append(round(float(v), 1))
            except Exception:  # noqa: BLE001
                dims.append(None)
        out.append((str(kind), tuple(dims)))
    return sorted(out, key=repr)


def same_as_right(text: str, right: str) -> tuple[bool, str]:
    try:
        a, b = signature(text), signature(right)
    except Exception as e:  # noqa: BLE001
        return False, f"could not compare: {type(e).__name__}"
    if a == b:
        return True, ""
    if sorted(k for k, _ in a) == sorted(k for k, _ in b):
        return True, "sizes differ only"
    ca, cb = Counter(a), Counter(b)
    return False, f"mended-only {list((ca - cb).elements())[:3]}; right-only {list((cb - ca).elements())[:3]}"


def work(job: tuple[dict, dict]) -> dict:
    from forge.systems import mend

    row, gold = job
    request, text = gold["request"], row["answer"]
    t0, c0 = time.monotonic(), time.process_time()
    builds = [0]

    async def judge(t: str) -> list[str]:
        builds[0] += 1
        return await asyncio.to_thread(judged, t, request)

    found = asyncio.run(mend.search(text, row["problems"], request, judge))
    out = {"seed": row["key"][0], "family": gold["family"], "seconds": round(time.monotonic() - t0, 2), "cpu": round(time.process_time() - c0, 2), "builds": builds[0],
           "rescued": found is not None, "rules": list(found.rules) if found else [], "says": list(found.says) if found else [],
           "tried": [m.rules for m in mend.mend(text, row["problems"], request)][:6], "problem": row["problems"][0][:120]}
    if found:
        ok, why = same_as_right(found.text, gold["right"])
        out |= {"same": ok and not why, "same_parts": ok, "why": why, "mended": found.text}
    return out


def init(cache: str | None) -> None:
    global _CACHE_FILE
    os.nice(5)
    if cache:
        _CACHE_FILE = Path(cache)
        if _CACHE_FILE.exists():
            for line in _CACHE_FILE.read_text().splitlines():
                try:
                    d = json.loads(line)
                    _CACHE[d["k"]] = d["problems"]
                except ValueError:
                    pass


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("data", type=Path)
    ap.add_argument("--only", choices=["even", "odd"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--cache", type=str)
    ap.add_argument("--rule", help="only failures whose mend offers this rule")
    o = ap.parse_args(argv)
    gold = {}
    for line in (o.data / "right.jsonl").read_text().splitlines():
        r = json.loads(line)
        gold[r["key"]] = r
    rows = [json.loads(x) for x in (o.data / "ask.judged.jsonl").read_text().splitlines()]
    total = Counter(r["key"][0] % 2 for r in rows)
    failed = [r for r in rows if r["problems"] and not r["answer"].lstrip().startswith("cannot")
              and (o.only is None or r["key"][0] % 2 == (o.only == "odd"))]
    if o.rule:
        from forge.systems import mend
        failed = [r for r in failed if any(o.rule in m.rules for m in mend.mend(r["answer"], r["problems"], gold[r["key"][0]]["request"]))]
    if o.limit:
        failed = failed[:o.limit]
    jobs = [(r, gold[r["key"][0]]) for r in failed]
    t0 = time.monotonic()
    with mp.get_context("spawn").Pool(o.workers, initializer=init, initargs=(o.cache,)) as pool:
        results = pool.map(work, jobs, chunksize=1)
    if o.out:
        o.out.write_text("".join(json.dumps(r) + "\n" for r in results))
    print(f"{len(results)} failures looked at in {time.monotonic() - t0:.0f} s\n")
    half = {0: "even (develop)", 1: "odd (measure)"}
    print(f"{'rule':30} {'half':15} {'failures':>8} {'rescued':>8} {'other parts/counts':>18}")
    for h in (0, 1):
        sub = [r for r in results if r["seed"] % 2 == h]
        if not sub:
            continue
        by = defaultdict(lambda: [0, 0])
        for r in sub:
            if r["rescued"]:
                k = "+".join(r["rules"])
                by[k][0] += 1
                by[k][1] += not r["same_parts"]
        for k, (n, w) in sorted(by.items(), key=lambda kv: -kv[1][0]):
            print(f"{k:30} {half[h]:15} {'':>8} {n:>8} {w:>18}")
        n, w = sum(v[0] for v in by.values()), sum(v[1] for v in by.values())
        print(f"{'ALL':30} {half[h]:15} {len(sub):>8} {n:>8} {w:>18}   = {100 * n / total[h]:.2f} % of {total[h]} answers\n")
    wrong = [r for r in results if r["rescued"] and not r["same_parts"]]
    sizes = [r for r in results if r["rescued"] and r["same_parts"] and not r["same"]]
    print(f"rescued but other PARTS or COUNTS than right: {len(wrong)}; same parts, another main size somewhere: {len(sizes)}")
    cpu = sorted(r["cpu"] for r in results if r["rescued"])
    if cpu:
        print(f"CPU time per rescue (the Mac is shared, so not the clock): median {cpu[len(cpu) // 2]} s, slowest {cpu[-1]} s; builds: {Counter(r['builds'] for r in results if r['rescued'])}")


if __name__ == "__main__":
    main()
