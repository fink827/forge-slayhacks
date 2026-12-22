"""The desktop app leaves out the packages desktop/build.py calls dev-only. Nothing the app runs
may import one of them: on 2026-12-05 the rebuilt app did not start because forge/llm_compat.py
imported httpx, which was then on that list."""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
IMPORT_NAME = {"pypdfium2": "pypdfium2", "pytest": "pytest", "httpx": "httpx"}


def dev_only() -> set[str]:
    src = (ROOT / "desktop" / "build.py").read_text()
    names = set(re.findall(r'"([^"]+)"', re.search(r"^DEV_ONLY = \{([^}]*)\}", src, re.M).group(1)))
    assert names, "desktop/build.py has no DEV_ONLY set"
    return names


def test_the_app_imports_no_package_the_desktop_build_leaves_out():
    banned = {IMPORT_NAME.get(n, n.replace("-", "_")) for n in dev_only()}
    found = []
    for path in sorted((ROOT / "backend" / "forge").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            found += [(str(path.relative_to(ROOT)), m) for m in mods if m.split(".")[0] in banned]
    assert not found, f"the desktop app would not start or would fail later: {found}"


def test_the_check_would_have_caught_httpx():
    assert "httpx" not in dev_only()
    assert any("import httpx" in p.read_text() for p in (ROOT / "backend" / "forge").rglob("*.py"))
