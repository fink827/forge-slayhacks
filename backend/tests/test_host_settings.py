"""A slow host states its own limits and measured times (docs/evidence/host-timing.md: the
2-vCPU website is 3-5x slower than the development Mac), and leaves out a generative resolution
that can't finish within its limit there. Without the settings, nothing changes."""
from fastapi.testclient import TestClient

from forge.api import app
from forge.routes import generative, meta
from forge.spec import default_spec

HEADERS = {"X-Forge-Client": "host-settings-test-0000001"}


def test_without_settings_the_defaults_are_reported():
    with TestClient(app) as c:
        h = c.get("/api/health").json()["host"]
    assert h["generative_resolutions"] == ["draft", "fast", "high"]
    assert h["generative_times"] == {} and h["times_measured_on"] is None and h["demo_minutes"] is None
    assert h["cad_timeout_s"] > 0


def test_a_slow_host_states_its_own_times(monkeypatch):
    monkeypatch.setenv("FORGE_GENERATIVE_TIMES", "draft=≈ 2½ min, fast=≈ 7 min, bogus=1 s")
    monkeypatch.setenv("FORGE_TIMES_MEASURED_ON", "this server (2 vCPU)")
    monkeypatch.setenv("FORGE_DEMO_MINUTES", "5")
    monkeypatch.setattr(generative, "RESOLUTIONS", ("draft", "fast"))
    h = meta._host()
    assert h["generative_times"] == {"draft": "≈ 2½ min", "fast": "≈ 7 min"}
    assert h["times_measured_on"] == "this server (2 vCPU)" and h["demo_minutes"] == 5
    assert h["generative_resolutions"] == ["draft", "fast"]


def test_a_resolution_the_host_leaves_out_is_refused_with_the_way_round(monkeypatch):
    monkeypatch.setattr(generative, "RESOLUTIONS", ("draft", "fast"))
    body = {"spec": default_spec("bracket"), "fixtures": [0], "loads": [{"faces": [1], "force_n": 50}],
            "resolution": "high"}
    with TestClient(app) as c:
        r = c.post("/api/generative/stream", json=body, headers=HEADERS)
    assert r.status_code == 422
    msg = r.json()["error"]
    assert "high resolution isn't offered on this server" in msg and "Draft or Fast" in msg and "desktop app" in msg


def test_the_websites_stated_times_follow_the_live_measurement():
    """docker-compose.prod.yml's defaults are what the website's buttons and /api/health say. Draft took 230 s on the
    live site on 2026-12-14 (164 s optimising + 5 s meshing + 61 s verifying), so it must not read 2½ minutes."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "docker-compose.prod.yml").read_text(encoding="utf-8")
    default = re.search(r"FORGE_GENERATIVE_TIMES: \$\{FORGE_GENERATIVE_TIMES:-([^}]*)\}", text).group(1)
    times = dict(item.split("=", 1) for item in default.split(","))
    assert times["draft"] == "≈ 4 min" and times["fast"] == "≈ 7 min"
    assert "FORGE_DEMO_MINUTES:-6" in text      # the guided demo took about 6 minutes there, ending in a Draft run
