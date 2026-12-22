"""Time FORGE's heaviest requests against a running deployment, to re-set the time-based limits
on the hosting machine.

The 45 s CAD timeout, the 52-turn thread cap and the generative "≈ ½ min / 1½ min / 3–5 min"
hints were measured on the development Mac. This script sends the requests nearest those limits
to a deployment over HTTP(S), one at a time, and reports the wall time each took from this
machine (so it includes the network round trip) next to the limit that applies.

Standard library only: run it from any machine with Python 3.10+, no venv needed.

    python3 backend/scripts/host_timing.py https://<your-host>
    python3 backend/scripts/host_timing.py https://<your-host> --skip-high --out docs/evidence/host-timing.md

A run is meaningful only with nothing else using the host. "High" generative takes minutes.
"""
from __future__ import annotations

import argparse
import json
import platform
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

CAD_LIMIT_S = 45.0  # FORGE_CAD_TIMEOUT default (backend/forge/worker.py)
FEA_LIMIT_S = 90.0  # routes/fea.py: max(TIMEOUT_S, 90)
GEN_LIMIT_S = 600.0  # FORGE_GENERATIVE_TIMEOUT default
OPT_LIMIT_S = 480.0  # routes/fea.py: sizing (optimize) runs, confirmed on the fine mesh
STEP_LIMIT_S = 180.0  # FORGE_GENERATIVE_STEP_TIMEOUT default: a generative result as a faceted STEP solid
REVIEW_LIMIT_S = 120.0  # routes/review.py: max(FORGE_CAD_TIMEOUT, 120) for a design-review fix run

# The requests nearest the limits, from the evidence sweeps (docs/evidence/features/).
GEAR_130_392 = {"module": 4.13, "pinion_teeth": 130, "gear_teeth": 392, "pressure_angle": 21.59, "backlash": 0.52,
                "helix_angle": 8.35, "face_width": 58.69, "pinion_bore_type": "hex", "pinion_bore": 100.25,
                "gear_bore_type": "round", "gear_bore": 282.42, "flat_depth": 18.64, "base_plate": True,
                "plate_thickness": 6.46, "plate_margin": 38.75, "shaft_clearance": 1.1, "gap": 5.46}
GEAR_103_297 = {"module": 9.43, "pinion_teeth": 103, "gear_teeth": 297, "pressure_angle": 17.26, "backlash": 0.56,
                "helix_angle": 38.77, "face_width": 10.2, "pinion_bore_type": "double_d", "pinion_bore": 122.46,
                "gear_bore_type": "round", "gear_bore": 101.09, "flat_depth": 16.24, "base_plate": True,
                "plate_thickness": 24.32, "plate_margin": 28.17, "shaft_clearance": 0.54, "gap": 20.13}
GEAR_150_365 = {"module": 1.85, "pinion_teeth": 150, "gear_teeth": 365, "pressure_angle": 16.58, "backlash": 0.73,
                "helix_angle": 30.18, "face_width": 180.57, "pinion_bore_type": "hex", "pinion_bore": 18.01,
                "gear_bore_type": "double_d", "gear_bore": 211.01, "flat_depth": 13.08, "base_plate": False,
                "plate_thickness": 11.42, "plate_margin": 22.54, "shaft_clearance": 0.27, "gap": 26.96}

BUILDS = [
    ("Bracket (default)", {"template": "bracket", "params": {}}, "baseline"),
    ("M3 threaded rod, 26 mm (52 turns, the cap)", {"template": "threaded_fastener",
     "params": {"kind": "threaded_rod", "size": "m3", "length": 26}}, "threads.MAX_TURNS"),
    # 40 turns of M8: meshed whole, OpenCascade's mesher made 711,000 triangles of this one length
    # (45-48 s on the development Mac); cut into strips since 2026-11-30, 241,000 triangles and
    # 11-18 s there while busy
    ("M8 hex bolt, 50 mm (the slowest bolt measured)", {"template": "threaded_fastener",
     "params": {"kind": "hex_bolt", "size": "m8", "length": 50}}, "meshed in strips"),
    ("Gear pair 130:392, 8° helix, 59 mm face", {"template": "gear_pair", "params": GEAR_130_392}, "sweep-older"),
    ("Gear pair 103:297, 39° helix (slowest accepted)", {"template": "gear_pair", "params": GEAR_103_297}, "sweep-gear-pair"),
    ("Gear pair 150:365, 30° helix, 181 mm face", {"template": "gear_pair", "params": GEAR_150_365}, "last gear-pair row"),
]


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        # a workspace of its own, so the run never touches a visitor's projects
        self.headers = {"content-type": "application/json", "X-Forge-Client": f"host-timing-{secrets.token_hex(8)}"}

    def _req(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        return urllib.request.Request(self.base + path, data=data, method=method, headers=self.headers)

    def call(self, method: str, path: str, body=None, timeout: float = 700):
        try:
            with urllib.request.urlopen(self._req(method, path, body), timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, None

    def download(self, path: str, timeout: float = 700):
        """GET a file: (status, bytes, the X-Forge-Verification report)."""
        try:
            with urllib.request.urlopen(self._req("GET", path), timeout=timeout) as r:
                return r.status, r.read(), json.loads(r.headers.get("X-Forge-Verification") or "{}")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), {}

    def stream(self, path: str, body, timeout: float = 700):
        """NDJSON stream: returns (status, events, seconds to the first event)."""
        t0, first, events = time.perf_counter(), None, []
        try:
            with urllib.request.urlopen(self._req("POST", path, body), timeout=timeout) as r:
                for line in r:
                    if line.strip():
                        first = first if first is not None else time.perf_counter() - t0
                        events.append(json.loads(line))
                return r.status, events, first
        except urllib.error.HTTPError as e:
            return e.code, [{"type": "error", "message": e.read().decode(errors="replace")[:300]}], first


def row(name, seconds, limit, ok, note):
    if not ok:
        verdict = "error"
    elif seconds > limit:
        verdict = "over"
    elif seconds > 0.8 * limit:
        verdict = "within 20 % of limit"
    else:
        verdict = "ok"
    return {"name": name, "seconds": round(seconds, 1), "limit_s": limit, "verdict": verdict, "note": note}


def run(base: str, skip_high: bool) -> dict:
    c = Client(base)
    rows = []
    t0 = time.perf_counter()
    status, health = c.call("GET", "/api/health", timeout=60)
    if status != 200 or not health or health.get("cad") != "ok":
        sys.exit(f"health check failed: {status} {health}")
    print("health:", json.dumps(health))
    # a host that states its own limits (docker-compose.prod.yml): time against those
    host = health.get("host") or {}
    cad_limit = float(host.get("cad_timeout_s") or CAD_LIMIT_S)
    offered = host.get("generative_resolutions") or ["draft", "fast", "high"]
    hints = {"draft": "≈ ½ min", "fast": "≈ 1½ min", "high": "≈ 3–5 min", **(host.get("generative_times") or {})}

    for name, spec, source in BUILDS:
        t = time.perf_counter()
        status, res = c.call("POST", "/api/build", {"spec": spec})
        dt = time.perf_counter() - t
        ok = status == 200 and isinstance(res, dict) and not res.get("error")
        error = str((res or {}).get("error", "")).split(". ")[0].rstrip(".")  # its first sentence, whole
        note = source if ok else f"{source}; {status}: {error}."
        rows.append(row(name, dt, cad_limit, ok, note))
        print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {name}")

    bracket = {"template": "bracket", "params": {}}
    status, sug = c.call("POST", "/api/fea/suggest", {"spec": bracket})
    if status != 200 or not sug or "fixtures" not in sug:
        sys.exit(f"FEA suggest failed: {status} {sug}")
    loads = [{"faces": sug["load_faces"], "force_n": 50, "direction": sug["direction"]}]
    for quality in ("normal", "fine"):
        t = time.perf_counter()
        status, res = c.call("POST", "/api/fea", {"spec": bracket, "fixtures": sug["fixtures"], "loads": loads,
                                                  "quality": quality})
        dt = time.perf_counter() - t
        ok = status == 200 and isinstance(res, dict) and not res.get("error")
        rows.append(row(f"FEA, bracket, {quality} mesh", dt, max(cad_limit, FEA_LIMIT_S), ok, "" if ok else str(res)[:200]))
        print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {rows[-1]['name']}")

    # design review, "fix all": a rebuild per fix, and searches by rebuilding for measured checks
    # (docs/evidence/review/: median 2.1 s, longest 11.9 s per design on the development Mac)
    for name, tid, params, want in (
            ("Design review, fix all: enclosure with 1.2 mm walls, 1 mm floor", "enclosure", {"wall": 1.2, "floor": 1.0}, 2),
            ("Design review, fix all: shaft coupler (length found by rebuilding)", "shaft_coupler", {}, 1)):
        t = time.perf_counter()
        status, res = c.call("POST", "/api/review/fix", {"spec": {"template": tid, "params": params}})
        dt = time.perf_counter() - t
        applied = len((res or {}).get("outcome", {}).get("steps") or []) if isinstance(res, dict) else 0
        ok = status == 200 and isinstance(res, dict) and applied >= want
        note = (f"{applied} fix(es) kept, each checked on the rebuilt part" if ok
                else f"{status}: {str((res or {}).get('error', res))[:150]}")
        rows.append(row(name, dt, max(cad_limit, REVIEW_LIMIT_S), ok, note))
        print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {name}")

    # sizing: "as light as possible while holding 5 kg at a safety factor of 2" (coarse search, fine confirmation)
    t = time.perf_counter()
    status, events, first = c.stream("/api/optimize/stream", {"spec": bracket, "load_n": 49.05, "target_sf": 2.0})
    dt = time.perf_counter() - t
    last = events[-1] if events else {}
    ok = status == 200 and last.get("type") == "result"
    runs = sum(e.get("type") == "eval" for e in events)
    note = (f"bracket 4.0 → {last['data']['to']:g} mm, {runs} FEA runs (Mac: about a minute)" if ok
            else f"ended with {last.get('type')}: {str(last.get('message', ''))[:150]}")
    rows.append(row("Sizing, bracket, 5 kg at SF 2", dt, OPT_LIMIT_S, ok, note))
    print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {rows[-1]['name']}")

    for res_name in ("draft", "fast") + (() if skip_high else ("high",)):
        if res_name not in offered:
            rows.append({"name": f"Generative, bracket, {res_name}", "seconds": 0.0, "limit_s": GEN_LIMIT_S,
                         "verdict": "not offered", "note": "this host leaves it out (FORGE_GENERATIVE_RESOLUTIONS)"})
            print(f"{'':>7}    not offered            Generative, bracket, {res_name}")
            continue
        body = {"spec": bracket, "fixtures": sug["fixtures"], "loads": loads, "target_fraction": 0.4,
                "resolution": res_name}
        t = time.perf_counter()
        status, events, first = c.stream("/api/generative/stream", body)
        dt = time.perf_counter() - t
        last = events[-1] if events else {}
        ok = status == 200 and last.get("type") == "result"
        note = f"UI says {hints[res_name]}" + (f"; first event after {first:.1f} s" if first is not None else "")
        if not ok:
            note += f"; ended with {last.get('type')}: {str(last.get('message', ''))[:150]}"
        rows.append(row(f"Generative, bracket, {res_name}", dt, GEN_LIMIT_S, ok, note))
        print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {rows[-1]['name']}")
        if ok and res_name == "draft":  # its STEP download: built and checked on the server, then kept
            job = last["data"]["job"]
            for attempt in ("first download", "second download (the kept file)"):
                t = time.perf_counter()
                st, data, rep = c.download(f"/api/generative/{job}/export.step")
                dt = time.perf_counter() - t
                good = st == 200 and data.startswith(b"ISO-10303-21;") and rep.get("ok")
                note = (f"{len(data) / 1e6:.1f} MB, {rep.get('faces')} faces, within "
                        f"{max(rep.get('deviation_max_mm', 0), rep.get('deviation_back_max_mm', 0)):.3f} mm of the mesh"
                        if good else f"status {st}: {data[:150]!r}")
                rows.append(row(f"Generative STEP, draft result, {attempt}", dt, STEP_LIMIT_S, good, note))
                print(f"{rows[-1]['seconds']:7.1f} s  {rows[-1]['verdict']:22s} {rows[-1]['name']}")

    return {"base": base, "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "client": platform.platform(), "health": health, "rows": rows,
            "total_s": round(time.perf_counter() - t0, 1)}


def markdown(r: dict, label: str) -> str:
    out = ["# Host timing", "",
           f"Generated by `backend/scripts/host_timing.py`; do not edit by hand. Host: {label or r['base']}. "
           f"Run {r['when']} from {r['client']}, {r['total_s']} s in all. Wall time seen by the client, "
           "one request at a time (includes the network round trip).", "",
           "| Request | Seconds | Limit (s) | Verdict | Note |", "|---|---|---|---|---|"]
    out += [f"| {x['name']} | {x['seconds']} | {x['limit_s']:g} | {x['verdict']} | {x['note']} |" for x in r["rows"]]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("base", help="the deployment's URL, e.g. https://forge.example.org")
    ap.add_argument("--skip-high", action="store_true", help="skip the 'high' generative run (minutes)")
    ap.add_argument("--label", default="", help="host description for the report, e.g. 'Hetzner CX23, 2 vCPU, 4 GB'")
    ap.add_argument("--out", help="write a Markdown report here (and the raw numbers next to it as .json)")
    a = ap.parse_args()
    r = run(a.base, a.skip_high)
    md = markdown(r, a.label)
    print()
    print(md)
    if a.out:
        with open(a.out, "w") as f:
            f.write(md)
        with open(a.out.rsplit(".", 1)[0] + ".json", "w") as f:
            json.dump({**r, "label": a.label}, f, indent=1)
    if any(x["verdict"] in ("error",) for x in r["rows"] if "decision 14" not in x["note"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
