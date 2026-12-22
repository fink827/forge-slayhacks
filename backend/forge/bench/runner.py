"""Running and grading a set: models × briefs × attempts, resumable.

Order: attempt 1 of every brief, then attempt 2 of every brief, and so on, so a daily quota that
runs out part-way leaves whole attempts done. A complete transcript is skipped; an incomplete one
continues from its last step. On a daily quota the run stops cleanly (QuotaExhausted) and the same
command, run again later, picks up where it stopped.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable

from .agent import Caps, Episode, is_complete, load_transcript, transcript_path
from .briefs import Brief
from .evidence import grade_path, transcripts
from .grade import grade
from .mcp_client import MCPClient, MCPError
from .model import ModelClient, endpoint_host

REPO = Path(__file__).resolve().parents[3]


def default_label(model: str, base_url: str) -> str:
    return re.sub(r"[^a-z0-9._@-]+", "-", f"{model}@{endpoint_host(base_url)}".lower()).strip("-")[:120]


def forge_commit(repo: Path = REPO) -> dict:
    """The commit of the checkout the harness runs from. The FORGE server under test is assumed to run
    the same checkout; the transcript says so."""
    try:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=10).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
                                    capture_output=True, text=True, timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        head, dirty = "", False
    return {"commit": head or None, "commit_dirty": dirty,
            "commit_is": "the git commit of the checkout the harness ran from; the FORGE server is assumed to run it"}


def run_set(briefs: list[Brief], set_name: str, model: ModelClient, mcp: MCPClient, runs_dir: Path, label: str, *,
            attempts: int = 1, caps: Caps | None = None, compact: bool = True, forge_meta: dict | None = None,
            log: Callable[[str], None] = print, only_tools: list[str] | None = None) -> dict:
    """Run every (brief, attempt) that has no complete transcript. Raises QuotaExhausted / SetupError
    after saving the run in flight."""
    done = skipped = 0
    for attempt in range(1, attempts + 1):
        for b in briefs:
            path = transcript_path(runs_dir, label, b.id, attempt)
            if is_complete(load_transcript(path)):
                skipped += 1
                continue
            log(f"{label}: {b.id} attempt {attempt}")
            t = Episode(model, mcp, b, attempt, path, label=label, set_name=set_name, caps=caps, compact=compact,
                        forge_meta=forge_meta, log=log, only_tools=only_tools).run()
            done += 1
            log(f"  → {t['stop_reason']} after {t['counts']['turns']} turns, {t['counts']['tool_calls']} tool calls, "
                f"{t['usage']['total_tokens']} tokens, {t['active_s']:.0f} s")
    return {"ran": done, "skipped_complete": skipped}


def grade_runs(runs_dir: Path, mcp: MCPClient, *, labels: list[str] | None = None, regrade: bool = False,
               log: Callable[[str], None] = print) -> dict:
    """Grade every complete transcript that has no grade yet, or whose grade is an error (all of them
    with regrade). Refuses to start on a FORGE without check_requirements, so no run is marked as an
    error for a missing tool."""
    from .agent import write_atomic

    if "check_requirements" not in mcp.tool_names():
        raise MCPError(f"FORGE at {mcp.base_url} has no check_requirements tool: grade on a FORGE that has it")
    counts: dict[str, int] = {}
    for p in transcripts(runs_dir):
        if labels and p.parent.name not in labels:
            continue
        t = load_transcript(p)
        if not is_complete(t):
            continue
        gp = grade_path(p)
        if gp.exists() and not regrade and (load_transcript(gp) or {}).get("outcome") != "error":
            continue
        g = grade(t, mcp)
        write_atomic(gp, g)
        counts[g["outcome"]] = counts.get(g["outcome"], 0) + 1
        log(f"{p.parent.name}/{p.name}: {g['outcome']}" + (f" — {g.get('reason')}" if g.get("reason") else "")
            + (f" — {g['view_url']}" if g.get("view_url") else ""))
    return counts
