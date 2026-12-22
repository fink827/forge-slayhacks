"""The Mac App Store build of the desktop app (desktop/build.py --app-store, desktop/launcher.py).

What the App Sandbox refused when a sandboxed build was run (2026-12-06), and what the launcher
does about it, without needing a sandbox: these run anywhere. The sandboxed app itself is checked
by `desktop/smoke_test.py FORGE.app --sandboxed` (macOS only)."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"desktop_{name}", ROOT / "desktop" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = load("build")

PROBE = r"""
import json, mimetypes, sys
sys.path.insert(0, sys.argv[1])
import launcher
import multiprocessing.connection as mc, multiprocessing.process as p, multiprocessing.synchronize as s
c = p.current_process()._config
print(json.dumps({"semprefix": c.get("semprefix"), "family": mc.default_family,
                  "knownfiles": list(mimetypes.knownfiles), "name": s.SemLock._make_name()}))
"""


def probe(tmp_path, sandboxed: bool, group: str | None):
    app = tmp_path / "app"
    app.mkdir()
    (app / "launcher.py").write_text((ROOT / "desktop" / "launcher.py").read_text())
    if group is not None:
        (app / "app_group").write_text(group + "\n")
    env = {k: v for k, v in os.environ.items() if k != "APP_SANDBOX_CONTAINER_ID"}
    env["HOME"] = str(tmp_path / "home")
    if sandboxed:
        env["APP_SANDBOX_CONTAINER_ID"] = "io.github.fink827.forge"
    out = subprocess.run([sys.executable, "-c", PROBE, str(app)], env=env, capture_output=True, text=True,
                         check=True).stdout
    return json.loads(out)


def test_outside_the_sandbox_the_launcher_changes_nothing(tmp_path):
    got = probe(tmp_path, sandboxed=False, group="ABCDE12345.forge")
    assert got["semprefix"] == "/mp"
    assert got["family"] == "AF_UNIX"
    assert got["knownfiles"]


def test_in_the_sandbox_semaphores_mime_types_and_sockets_are_set_up(tmp_path):
    got = probe(tmp_path, sandboxed=True, group="ABCDE12345.forge")
    # the sandbox allows only "<application group>/<name>", without a leading slash
    assert got["semprefix"] == "ABCDE12345.forge/mp"
    assert got["name"].startswith("ABCDE12345.forge/mp-")
    assert got["knownfiles"] == []  # /etc/apache2/mime.types is outside the sandbox
    # the Manager's socket: a Unix socket path in the container is too long; 127.0.0.1 instead
    assert got["family"] == "AF_INET"


def test_semaphore_names_fit_macos_31_character_limit(tmp_path):
    got = probe(tmp_path, sandboxed=True, group="ABCDE12345.forge")  # a Team ID is 10 characters
    assert len(got["name"]) <= 31, got["name"]


def test_a_manager_works_with_the_sandbox_settings(tmp_path):
    """The generative design's progress queue: a spawn Manager, listening on 127.0.0.1."""
    code = PROBE.split("print(")[0] + (
        "import multiprocessing as m\n"
        "if __name__ == '__main__':\n"
        "    mgr = m.get_context('spawn').Manager(); q = mgr.Queue(); q.put(42)\n"
        "    print(json.dumps({'got': q.get(), 'address': list(mgr.address)})); mgr.shutdown()\n")
    app = tmp_path / "app"
    app.mkdir()
    (app / "launcher.py").write_text((ROOT / "desktop" / "launcher.py").read_text())
    (app / "app_group").write_text("ABCDE12345.forge\n")
    script = tmp_path / "probe_manager.py"
    script.write_text(code)
    env = {**os.environ, "HOME": str(tmp_path), "APP_SANDBOX_CONTAINER_ID": "io.github.fink827.forge"}
    got = json.loads(subprocess.run([sys.executable, str(script), str(app)], env=env, capture_output=True,
                                    text=True, check=True, timeout=120).stdout.strip().splitlines()[-1])
    assert got["got"] == 42
    assert got["address"][0] in ("127.0.0.1", "localhost")


def test_app_store_entitlements_are_the_sandbox_and_nothing_more():
    main = build.app_store_entitlements("ABCDE12345.forge", None, inherit=False)
    assert main == {
        "com.apple.security.app-sandbox": True,
        "com.apple.security.network.server": True,  # 127.0.0.1 only (launcher.py)
        "com.apple.security.network.client": True,  # an AI provider, only with the user's own key
        "com.apple.security.application-groups": ["ABCDE12345.forge"],
    }
    helper = build.app_store_entitlements("ABCDE12345.forge", None, inherit=True)
    assert helper == {"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}
    with_profile = build.app_store_entitlements("ABCDE12345.forge", "ABCDE12345", inherit=False)
    assert with_profile["com.apple.application-identifier"] == "ABCDE12345." + build.BUNDLE_ID
    assert with_profile["com.apple.developer.team-identifier"] == "ABCDE12345"


def test_app_store_info_plist():
    info = build.info_plist(app_store=True, build_number="7", has_icon=True)
    assert info["LSApplicationCategoryType"] == "public.app-category.graphics-design"
    assert info["CFBundleVersion"] == "7" and info["CFBundleShortVersionString"] == build.VERSION
    assert info["CFBundleIconFile"] == "AppIcon"
    assert info["LSMinimumSystemVersion"] == "14.0"  # NumPy/SciPy wheels; arm64-only App Store apps
    plain = build.info_plist(app_store=False, build_number="", has_icon=False)
    assert "LSApplicationCategoryType" not in plain and "CFBundleIconFile" not in plain
    assert plain["CFBundleVersion"] == build.VERSION and plain["LSMinimumSystemVersion"] == "14.0"
