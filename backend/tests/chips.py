"""The suggestion chips a part's conversation shows (frontend/src/lib/suggest.ts), read from the file the page uses."""
import re
from pathlib import Path


def chips() -> dict[str, list[str]]:
    src = (Path(__file__).parents[2] / "frontend/src/lib/suggest.ts").read_text(encoding="utf-8")
    block = src[src.index("const SUGGEST"):]
    rows = re.split(r"^  (\w+): \[", block[:block.index("\n};")], flags=re.M)[1:]
    # a request is a sentence; the other strings there are the names and values of sizes ("hex_nut")
    return {tid: [s for s in re.findall(r'"([^"]+)"', body) if s[0].isupper() and " " in s] for tid, body in zip(rows[::2], rows[1::2])}
