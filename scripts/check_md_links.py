#!/usr/bin/env python3
"""Broken relative links in the repo's Markdown: README.md and docs/*.md (and the one held-out request set the
public copy keeps, docs/evidence/systems/architect_runs/heldout2/ARCHITECT_HELDOUT_2.md).

    python3 scripts/check_md_links.py            # prints each broken link, exits 1 if there are any
    python3 scripts/check_md_links.py --all      # every Markdown file under docs/ too (the dated review notes
                                                 # write paths from the repo root, so they report many)

Checks `[text](path)` and `[text](path#fragment)` whose path is relative (a path starting with `/` is read from the
repo root). Skips http(s)/mailto links, pure `#anchors`, and links inside fenced or inline code. A `#L12`
line fragment is not checked beyond the file existing. Standard library only.
"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|!\[[^\]]*\]\(\s*<?([^)\s>]+)>?\)")


def files():
    yield ROOT / "README.md"
    if "--all" in sys.argv:
        yield from sorted((ROOT / "docs").rglob("*.md"))
        return
    yield from sorted((ROOT / "docs").glob("*.md"))
    yield ROOT / "docs" / "evidence" / "systems" / "architect_runs" / "heldout2" / "ARCHITECT_HELDOUT_2.md"


def links(text: str):
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for m in LINK.finditer(line):
            yield n, (m.group(1) or m.group(2))


def broken():
    out = []
    for f in files():
        if not f.exists():
            continue
        for n, target in links(f.read_text(encoding="utf-8", errors="replace")):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
                continue
            path = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not path:
                continue
            dest = (ROOT / path.lstrip("/")) if path.startswith("/") else (f.parent / path)
            if not dest.exists():
                out.append((f.relative_to(ROOT), n, target))
    return out


if __name__ == "__main__":
    bad = broken()
    for f, n, t in bad:
        print(f"{f}:{n}: {t}")
    print(f"{len(bad)} broken relative link(s) in {sum(1 for _ in files())} files")
    sys.exit(1 if bad else 0)
