"""Smoke-test a built FORGE desktop app: start it the way a user's computer would, then use it.

    python3 desktop/smoke_test.py <FORGE.app | FORGE folder | forge folder> [--generative]

Starts the app headless (FORGE_NO_GUI=1) with a stripped environment (no PYTHONPATH, PATH with
only the system folders, a fresh data folder), so it can't lean on a developer's Python, venv or
Node. Then over HTTP, like the browser would: health (CAD ok, FEA and generative available, no
server key), the frontend pages served from the same port (home and a share link), a bracket
built, an FEA run on it, a requirement read from a sentence and checked on a saved project, a STEP export that re-imports to the same volume, and with
--generative a Draft generative design that ends in a verified result. Exits non-zero on the
first failure. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def command(target: str) -> list[str]:
    target = os.path.abspath(target)
    if target.endswith(".app"):
        return [os.path.join(target, "Contents", "MacOS", "FORGE")]
    if sys.platform == "win32":  # python.exe, not pythonw.exe, so the output reaches the log
        return [os.path.join(target, "python", "python.exe"), "-I", os.path.join(target, "app", "launcher.py")]
    return [os.path.join(target, "forge")]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Fail(Exception):
    pass


def children(pid: int) -> list[int]:
    """The processes `pid` started (its CAD workers and their helpers); [] without pgrep (Windows)."""
    try:
        out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    except OSError:
        return []
    return [int(x) for x in out.split()]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def check(cond: bool, what: str) -> None:
    if not cond:
        raise Fail(what)
    print(f"  ok  {what}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("target")
    ap.add_argument("--generative", action="store_true", help="also run a Draft generative design (about a minute)")
    ap.add_argument("--sandboxed", action="store_true",
                    help="an App Store build (build.py --app-store): its data goes to its own container, so "
                         "no data folder is given; checks that the container was used")
    a = ap.parse_args()
    for out in (sys.stdout, sys.stderr):  # Windows' code page has no "≤"; printing one must not fail the test
        out.reconfigure(encoding="utf-8", errors="replace")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    data = tempfile.mkdtemp(prefix="forge-smoke-")
    system_path = (os.pathsep.join([os.environ.get("SystemRoot", r"C:\Windows") + r"\System32",
                                    os.environ.get("SystemRoot", r"C:\Windows")])
                   if sys.platform == "win32" else "/usr/bin:/bin:/usr/sbin:/sbin")
    # Windows gives every variable name in capitals ("SYSTEMROOT"); without it no socket can be opened
    keep = {k: v for k, v in os.environ.items()
            if k.upper() in ("HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "APPDATA",
                             "LOCALAPPDATA", "USERPROFILE", "LANG", "DISPLAY")}
    env = {**keep, "PATH": system_path, "FORGE_NO_GUI": "1", "FORGE_PORT": str(port)}
    if not a.sandboxed:  # a sandboxed app may not write outside its container
        env["FORGE_DATA_DIR"] = data
    log_path = os.path.join(data, "smoke-server.log")
    log = open(log_path, "w")
    t0 = time.perf_counter()
    proc = subprocess.Popen(command(a.target), env=env, stdout=log, stderr=subprocess.STDOUT)
    headers = {"content-type": "application/json", "X-Forge-Client": "smoke-test"}

    def call(method: str, path: str, body=None, timeout: float = 300, raw: bool = False):
        req = urllib.request.Request(base + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = r.read()
                return r.status, (payload if raw else json.loads(payload or b"null")), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read()[:500], dict(e.headers)

    try:
        print(f"Starting {a.target} on port {port}", flush=True)
        health = None
        while time.perf_counter() - t0 < 240 and proc.poll() is None:
            try:
                status, health, _ = call("GET", "/api/health", timeout=5)
                if status == 200:
                    break
            except OSError:
                pass
            time.sleep(1)
        check(proc.poll() is None and isinstance(health, dict),
              f"app started and answered /api/health ({time.perf_counter() - t0:.0f} s)")
        check(health.get("cad") == "ok", f"CAD kernel ok ({health.get('kernel')})")
        check(health.get("fea") is True, "FEA available")
        check(health.get("generative") is True, "generative design available")
        check(health.get("llm", {}).get("configured") is False, "no server API key (users may paste their own)")
        if a.sandboxed:
            import plistlib
            with open(os.path.join(os.path.abspath(a.target), "Contents", "Info.plist"), "rb") as fh:
                bundle_id = plistlib.load(fh)["CFBundleIdentifier"]
            db = os.path.expanduser(f"~/Library/Containers/{bundle_id}/Data/Library/Application Support/FORGE/forge.db")
            check(os.path.exists(db), f"projects kept in the app's sandbox container ({db})")

        status, page, hdr = call("GET", "/", raw=True)
        check(status == 200 and b"FORGE" in page and "text/html" in hdr.get("content-type", ""),
              "frontend served on the same port")
        status, page, _ = call("GET", "/s/abc123/", raw=True)
        check(status == 200 and b"<html" in page, "share-link page served for any token")
        status, _, _ = call("GET", "/api/no-such-thing")
        check(status == 404, "unknown API path is a 404, not a page")

        spec = {"template": "bracket", "params": {}}
        status, built, _ = call("POST", "/api/build", {"spec": spec})
        check(status == 200 and isinstance(built, dict) and built.get("components"), "bracket built")

        status, sug, _ = call("POST", "/api/fea/suggest", {"spec": spec})
        check(status == 200 and "fixtures" in sug, "FEA supports and load suggested")
        loads = [{"faces": sug["load_faces"], "force_n": 49.05, "direction": sug["direction"]}]
        status, fea, _ = call("POST", "/api/fea", {"spec": spec, "fixtures": sug["fixtures"], "loads": loads,
                                                   "quality": "normal"})
        ok = status == 200 and isinstance(fea, dict) and not fea.get("error")
        res = (fea.get("results") or {}) if ok else {}
        sf = res.get("safety_factor_p99")
        check(ok and isinstance(sf, (int, float)) and sf > 0, f"FEA ran (99th-percentile safety factor {sf})")

        status, made, _ = call("POST", "/api/projects", {"spec": spec})
        check(status == 200, "project saved")
        pid = made["project"]["id"]
        status, _, _ = call("POST", f"/api/projects/{pid}/requirements/text", {"text": "it must weigh under 1 g"})
        _, req, _ = call("POST", f"/api/projects/{pid}/requirements/check", {}) if status == 200 else (0, {}, {})
        rows = req.get("results") if isinstance(req, dict) else None
        check(bool(rows) and len(rows) == 1 and rows[0]["requirement"] == "max_mass_g" and rows[0]["passed"] is False,
              f"requirement read and checked (wanted {rows[0]['wanted'] if rows else '?'}, measured {rows[0]['measured'] if rows else '?'}: not met)")
        call("DELETE", f"/api/projects/{pid}")

        status, step, hdr = call("POST", "/api/export/step", {"spec": spec}, raw=True)
        verification = json.loads(hdr.get("x-forge-verification") or hdr.get("X-Forge-Verification") or "{}")
        check(status == 200 and step.lstrip().startswith(b"ISO-10303-21") and verification.get("ok") is True,
              f"STEP exported ({len(step)} bytes, verified by the export)")
        status, imp, _ = call("POST", "/api/import/step",
                              {"filename": "smoke.step", "data_b64": base64.b64encode(step).decode()})
        vols = imp.get("file", {}).get("volumes_mm3") if status == 200 else None
        want = verification.get("expected_volume_mm3")
        check(bool(vols) and len(vols) == 1 and want and abs(vols[0] - want) / want < 1e-6,
              f"STEP re-imported: 1 solid, {vols[0] if vols else '?'} mm³ (built {want} mm³)")

        if a.generative:
            body = {"spec": spec, "fixtures": sug["fixtures"], "loads": loads, "target_fraction": 0.4,
                    "resolution": "draft"}
            t = time.perf_counter()
            req = urllib.request.Request(base + "/api/generative/stream", method="POST", headers=headers,
                                         data=json.dumps(body).encode())
            events = []
            with urllib.request.urlopen(req, timeout=700) as r:
                for line in r:
                    if line.strip():
                        events.append(json.loads(line))
            verify = next((e for e in events if e.get("type") == "verify"), {})
            check(bool(events) and events[-1].get("type") == "result" and bool(verify.get("results")),
                  f"Draft generative design finished and was re-checked by the second solver "
                  f"({time.perf_counter() - t:.0f} s)")
        # stop it the way a logout or `kill` does, and make sure nothing it started keeps running
        kids = children(proc.pid)
        proc.terminate()
        try:
            proc.wait(60)
        except subprocess.TimeoutExpired:
            raise Fail("the app did not stop within 60 s of SIGTERM")
        end = time.monotonic() + 15
        while time.monotonic() < end and any(alive(k) for k in kids):
            time.sleep(0.5)
        left = [k for k in kids if alive(k)]
        for k in left:
            os.kill(k, 9)
        if sys.platform == "win32":
            # Windows has no SIGTERM: terminate() ends the process at once (exit code 1), so a clean
            # shutdown cannot be checked this way; only that it ended is.
            check(proc.returncode is not None, "stopped (Windows ends it at once; a clean shutdown and its "
                                               "child processes are not checked here)")
            print(f"PASS in {time.perf_counter() - t0:.0f} s", flush=True)
            return 0
        if left or proc.returncode != 0:
            raise Fail(f"SIGTERM didn't stop it cleanly: exit {proc.returncode}, {len(left)} of the {len(kids)} "
                       "process(es) it started were left running (now killed)")
        check(True, "stopped cleanly by SIGTERM (exit 0); " + (
            f"the {len(kids)} process(es) it started ended with it" if kids else "its child processes not checked here"))
        print(f"PASS in {time.perf_counter() - t0:.0f} s", flush=True)
        return 0
    except (Fail, OSError, ValueError, KeyError) as e:
        print(f"FAIL: {e}", flush=True)
        failed = str(e)
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        if os.environ.get("GITHUB_ACTIONS") and "failed" in locals():
            # an annotation, so the reason can be read from the run's page without opening the log
            tail = open(log_path, errors="replace").read()[-1800:]
            print("::error title=Desktop smoke test::" + (failed + "\n" + tail).replace("%", "%25")
                  .replace("\r", "").replace("\n", "%0A"), flush=True)
        if os.environ.get("FORGE_SMOKE_SHOW_LOG") or proc.returncode not in (0, None, -15, 1):
            print(open(log_path).read()[-4000:])


if __name__ == "__main__":
    sys.exit(main())
