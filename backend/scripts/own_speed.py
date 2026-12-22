"""How long FORGE's own model takes to answer an everyday sentence, and where the time goes. Measures; changes nothing.

    python scripts/own_speed.py --model models/r6b-Q8_0.gguf --name r6b-Q8_0 --out run1 --reps 3 [--llama "--threads 2 ..."]

Starts a llama-server (ports are arguments, 8296 and 8096 by default) and, for each repetition, a fresh backend (so that no kept
answer is used). `--variants FILE` lists what to compare ([{name, backend (a folder), llama (flags), env, model (a file, instead of --model)}]): every repetition runs each
variant in turn, so a busy machine slows all of them alike. Every sentence is asked of POST /api/systems/own the way the page asks,
one at a time. Per request it writes, to OUT/results.jsonl: the seconds from the click to the result, the seconds each stage took
(writing, building, comparing, mending: from the arrival of the stream's events), and the model's own count of the tokens it read and
wrote and the seconds that took (own.generate's log line). With FORGE_LOG_JOBS=1 the backend's log also says how long each CAD job
waited for a worker and ran. Ends the two servers it started, by their ports. Needs no key and no network. The sentences are everyday ones,
not exam questions."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SENTENCES = [
    "a small table with four legs, 200 by 150 mm", "a lazy susan turned by a motor", "a robot car with four wheels", "a robot arm",
    "a 5:1 gearbox", "a shelf with three levels, 60 mm apart", "a rotating display stand for a 500 g statue",
    "a gripper that can pick up an egg", "a winch", "a two wheeled robot that can carry my laptop",
]
LLAMA = "--ctx-size 4096 --parallel 1 --predict 1024 --threads 2 --n-gpu-layers 0 --cache-ram 0 --no-webui --offline"
TIMING = re.compile(r"own model: read (\d+|None) tokens \((?:\d+|None) cached\) in ([\d.]+) s, wrote (\d+|None) tokens in ([\d.]+) s")


def wait_for(url: str, seconds: float = 240) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200 and b"false" not in r.read():
                    return
        except Exception:
            pass
        time.sleep(1)
    raise SystemExit(f"{url} did not come up")


def llama_numbers(log: Path, since: int) -> dict:
    """What the backend's log says (own.generate) of the requests since byte `since`: tokens read and written, and seconds, summed over the tries."""
    text = log.read_bytes()[since:].decode("utf8", "replace")
    out = {"completions": 0, "prompt_ms": 0.0, "prompt_tokens": 0, "gen_ms": 0.0, "gen_tokens": 0}
    for pn, ps, gn, gs in TIMING.findall(text):
        out["completions"] += 1
        out["prompt_ms"] += float(ps) * 1000
        out["prompt_tokens"] += int(pn) if pn.isdigit() else 0
        out["gen_ms"] += float(gs) * 1000
        out["gen_tokens"] += int(gn) if gn.isdigit() else 0
    return out


def ask(api: str, text: str, client: str) -> dict:
    body = json.dumps({"request": text}).encode()
    req = urllib.request.Request(api + "/api/systems/own", body, {"Content-Type": "application/json", "X-Forge-Client": client})
    t0, events, last = time.time(), [], None
    try:
        with urllib.request.urlopen(req, timeout=400) as f:
            for line in f:
                if line.strip():
                    ev = json.loads(line)
                    events.append((round(time.time() - t0, 3), ev.get("type"), ev.get("stage"), ev.get("n")))
                    last = ev
    except urllib.error.HTTPError as e:
        return {"q": text, "error": f"HTTP {e.code}"}
    data = (last or {}).get("data") or {}
    return {"q": text, "seconds": round(time.time() - t0, 2), "type": (last or {}).get("type"), "ok": data.get("ok"), "declined": bool(data.get("declined")),
            "tries": len(data.get("attempts") or []), "tokens": data.get("tokens"), "events": events, "model_seconds": data.get("seconds"),
            "mended": bool(data.get("mended")), "stopped_by": data.get("stopped_by"),
            "attempts": [{"n": x.get("n"), "ok": x.get("ok"), "built": x.get("built"), "problems": [str(p)[:160] for p in (x.get("problems") or [])[:3]]}
                         for x in data.get("attempts") or []]}


def stages(events: list) -> dict:
    """Seconds of each stage, summed over the tries: from a `working` event to the next one (or the try's `attempt`)."""
    out: dict[str, float] = {}
    marks = [(t, ty, st) for t, ty, st, n in events if ty in ("working", "attempt", "result", "error")]
    for (t, ty, st), (t2, _, _) in zip(marks, marks[1:]):
        if ty == "working":
            out[st] = round(out.get(st, 0) + t2 - t, 2)
    return out


def listening(port: int) -> list[int]:
    out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True).stdout.split()
    return [int(x) for x in out]


def tree(pid: int) -> list[int]:
    kids = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [pid] + [q for k in kids for q in tree(int(k))]


def end_server(port: int) -> None:
    """Ends whatever listens on `port` and what it started (the CAD workers), by process id: the python on a Mac starts another, so the
    process we started is not the one that listens."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        pids = [q for p in listening(port) for q in tree(p)]
        if not pids:
            return
        for q in pids:
            try:
                os.kill(q, sig)
            except ProcessLookupError:
                pass
        time.sleep(4 if sig == signal.SIGTERM else 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--variants", help="a JSON file: [{name, backend (folder), llama (flags), env ({NAME: value})}], run one after the other in every repetition")
    ap.add_argument("--ai-port", type=int, default=8296)
    ap.add_argument("--api-port", type=int, default=8096)
    ap.add_argument("--sentences", nargs="*", default=SENTENCES)
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args()
    out_dir = Path(a.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    variants = json.loads(Path(a.variants).read_text()) if a.variants else [{"name": "base", "backend": str(Path(__file__).resolve().parents[1]), "llama": LLAMA, "env": {}}]
    for port in (a.ai_port, a.api_port):
        if listening(port):
            raise SystemExit(f"port {port} is busy")
    try:
        with (out_dir / "results.jsonl").open("w") as sink:
            for rep in range(a.reps):
                for v in variants:
                    tag = f"{v['name']}-{rep}"
                    ai_log, api_log = out_dir / f"ai-{tag}.log", out_dir / f"api-{tag}.log"
                    llama = subprocess.Popen(["llama-server", "--model", v.get("model") or a.model, "--host", "127.0.0.1", "--port", str(a.ai_port), *v.get("llama", LLAMA).split()],
                                             stdout=ai_log.open("wb"), stderr=subprocess.STDOUT)
                    wait_for(f"http://127.0.0.1:{a.ai_port}/health")
                    env = {**os.environ, "FORGE_DB": str(out_dir / f"db-{tag}"), "FORGE_RATE_AI": "0", "FORGE_RATE_CAD": "0", "FORGE_RATE_OWN": "0",
                           "FORGE_WARM_EXAMPLES": "1", "FORGE_CAD_TIMEOUT": "90", "FORGE_OWN_MODEL_URL": f"http://127.0.0.1:{a.ai_port}",
                           "FORGE_OWN_MODEL_NAME": a.name, **v.get("env", {})}
                    subprocess.Popen([a.python, "-m", "uvicorn", "forge.api:app", "--host", "127.0.0.1", "--port", str(a.api_port)], env=env, cwd=v["backend"],
                                           stdout=api_log.open("wb"), stderr=subprocess.STDOUT)
                    try:
                        base = f"http://127.0.0.1:{a.api_port}"
                        wait_for(base + "/api/systems/own")
                        time.sleep(3)
                        k = rep % len(a.sentences)
                        for q in a.sentences[k:] + a.sentences[:k]:          # not always the same sentence first
                            since = api_log.stat().st_size
                            r = ask(base, q, f"own-speed-{tag}-{abs(hash(q)) % 10**6:06d}")
                            r |= {"variant": v["name"], "rep": rep, "llama": llama_numbers(api_log, since), "stages": stages(r.get("events", []))}
                            sink.write(json.dumps(r) + "\n")
                            sink.flush()
                            print(f"{tag:10} {r.get('seconds', 0):6.1f}s tries {r.get('tries')} ok {r.get('ok')} {r['stages']} {q}", flush=True)
                    finally:
                        end_server(a.api_port)
                        llama.send_signal(signal.SIGTERM)
                        llama.wait(15)
    finally:
        end_server(a.api_port)
        end_server(a.ai_port)
    summary(out_dir / "results.jsonl")


def summary(path: Path) -> None:
    rows = [json.loads(line) for line in path.open()]
    for name in dict.fromkeys(r.get("variant", "base") for r in rows):
        by: dict[str, list[dict]] = {}
        for r in rows:
            if r.get("variant", "base") == name:
                by.setdefault(r["q"], []).append(r)
        print(f"\n== {name}\n{'sentence':50} {'runs':>4} {'median':>7} {'worst':>7} {'tries':>5} {'read s':>7} {'write s':>7} {'build s':>7} {'mend s':>6} {'tokens/s':>8}")
        meds, worst_all, every = [], 0.0, []
        for q, rs in by.items():
            s = [r["seconds"] for r in rs if "seconds" in r]
            if not s:
                continue
            every += s
            meds.append(statistics.median(s))
            worst_all = max(worst_all, max(s))
            med = lambda f: statistics.median(f(r) for r in rs)       # noqa: E731
            rate = [r["llama"]["gen_tokens"] / (r["llama"]["gen_ms"] / 1000) for r in rs if r["llama"]["gen_ms"]]
            print(f"{q[:50]:50} {len(s):4} {statistics.median(s):7.1f} {max(s):7.1f} {med(lambda r: r['tries']):5.0f} {med(lambda r: r['llama']['prompt_ms']) / 1000:7.1f} "
                  f"{med(lambda r: r['llama']['gen_ms']) / 1000:7.1f} {med(lambda r: r['stages'].get('building', 0)):7.1f} {med(lambda r: r['stages'].get('mending', 0)):6.1f} "
                  f"{statistics.median(rate) if rate else 0:8.1f}")
        if meds:
            print(f"{'ALL: median of the medians / median of all runs / worst':50} {'':4} {statistics.median(meds):7.1f} {worst_all:7.1f}   all runs median {statistics.median(every):.1f}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--summary":
        summary(Path(sys.argv[2]))
    else:
        main()
