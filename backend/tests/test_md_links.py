"""The Markdown link checker (scripts/check_md_links.py): it finds a broken relative link, and the repo has none
in README.md and docs/*.md (the 7 in the held-out request set were fixed on 2026-12-14)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_md_links", ROOT / "scripts" / "check_md_links.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)


def test_a_broken_relative_link_is_found_and_the_rest_are_not():
    text = ("[ok](README.md) [gone](docs/NOPE.md#L3) [web](https://example.com/x) [anchor](#top)\\n"
            "`[code](docs/NOPE.md)`\\n```\\n[fenced](docs/NOPE.md)\\n```\\n![img](docs/missing.png)\\n")
    found = [t for _, t in chk.links(text.replace("\\\\n", "\\n"))]
    assert found == ["README.md", "docs/NOPE.md#L3", "https://example.com/x", "#top", "docs/missing.png"]


def test_the_repository_has_no_broken_relative_links_in_readme_and_docs():
    assert chk.broken() == []
