"""The backend container's health check (backend/Dockerfile): `python -m forge.healthcheck`.

Exit 1 (Docker shows "unhealthy") when the API does not answer or says it is degraded: a broken
worker pool, a database that can't be written, or full storage.

Docker does not restart an unhealthy container, only one whose process ended. With
FORGE_SELF_RESTART=<n> (docker-compose.prod.yml), after n failed checks in a row of the kind a restart
can cure (no answer, or a broken worker pool) the API process is ended, and the restart policy starts
it again. Never for a read-only or full database. Needs `init: true`: the API must not be PID 1,
which can't be killed from inside its own container."""
from __future__ import annotations

import json
import os
import signal
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8000/api/health"
COUNT = "/tmp/forge-health-failures"


def fetch() -> dict | None:
    try:
        with urllib.request.urlopen(URL, timeout=20) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001  refused, timed out, not JSON: no healthy answer
        return None


def judge(h: dict | None) -> tuple[bool, bool]:
    """(healthy, alive): alive is False only for what a restart can cure."""
    if not h:
        return False, False
    return h.get("status") == "ok", h.get("cad") == "ok"


def count(path: str, alive: bool, limit: int) -> bool:
    """Count failed checks in a row; True when the limit is reached (the count then starts over).
    A count older than 5 minutes belongs to an earlier run of the container."""
    if alive:
        if os.path.exists(path):
            os.remove(path)
        return False
    n = 0
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 300:
        with open(path) as fh:
            n = int(fh.read() or 0)
    with open(path, "w") as fh:
        fh.write(str(0 if n + 1 >= limit else n + 1))
    return n + 1 >= limit


def api_pid() -> int | None:
    for d in os.listdir("/proc"):
        if d.isdigit() and d != "1" and int(d) != os.getpid():
            try:
                with open(f"/proc/{d}/cmdline", "rb") as fh:
                    if b"forge.api:app" in fh.read().split(b"\0"):
                        return int(d)
            except OSError:
                continue
    return None


def main() -> int:
    healthy, alive = judge(fetch())
    limit = int(os.environ.get("FORGE_SELF_RESTART") or 0)
    if limit > 0 and count(COUNT, alive, limit):
        pid = api_pid()
        if pid:
            print(f"{limit} failed checks in a row: ending the API process {pid}", flush=True)
            os.kill(pid, signal.SIGKILL)
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
