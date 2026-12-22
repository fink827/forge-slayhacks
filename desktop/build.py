"""Build the FORGE desktop app for the computer this runs on.

    python3 desktop/build.py [--build-dir DIR] [--skip-frontend] [--no-archive]
                             [--sign IDENTITY [--notary-profile NAME]]   (macOS)

What it makes (in DIR, default desktop/build; keep it outside iCloud on a Mac):
  macOS    FORGE.app, then FORGE-<version>-macos-<arch>.dmg
  Windows  FORGE\\ (FORGE.cmd + python\\ + app\\), then FORGE-<version>-windows-x64.zip
  Linux    forge/ (./forge + python/ + app/), then FORGE-<version>-linux-x64.tar.gz

How: the frontend is exported as static files (FORGE_DESKTOP=1), a relocatable CPython from
python-build-standalone (pinned release, SHA-256 checked) gets the backend's runtime requirements
(not the dev tools), and desktop/launcher.py starts it all on one localhost port. A real
interpreter, not a frozen one, because the backend starts worker processes with
multiprocessing "spawn" and runs gmsh as `python _gmsh_worker.py`.

macOS signing (optional): --sign "Developer ID Application: …" signs every binary inside with
the hardened runtime and a secure timestamp (desktop/macos/entitlements.plist), then the app;
--notary-profile NAME (a `xcrun notarytool store-credentials` profile in the login keychain)
also has Apple notarize the app and the .dmg and staples the tickets, so they open with a normal
double-click. --sign - makes an ad-hoc signature for testing the signed layout without a
certificate. Without --sign the app is unsigned.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.0.0"
PBS_TAG = "20261124"  # https://github.com/astral-sh/python-build-standalone/releases
PY_VERSION = "3.12.16"  # the Docker image uses Python 3.12 too
PBS_URL = "https://github.com/astral-sh/python-build-standalone/releases/download/" + PBS_TAG
TARGETS = {  # (sys.platform, machine) -> (python-build-standalone triple, archive name suffix)
    ("darwin", "arm64"): ("aarch64-apple-darwin", "macos-arm64"),
    ("darwin", "x86_64"): ("x86_64-apple-darwin", "macos-x64"),
    ("win32", "amd64"): ("x86_64-pc-windows-msvc", "windows-x64"),
    ("linux", "x86_64"): ("x86_64-unknown-linux-gnu", "linux-x64"),
}
# in backend/requirements.txt for the tests only; the app doesn't need them. (httpx was here until
# 2026-12-05: forge/llm_compat.py now imports it at start-up, and the app without it did not start.
# pypdfium2 too, until 2026-12-07: the Systems package reads its PDFs back with it.)
DEV_ONLY = {"pytest"}
# Installed as dependencies but never loaded by FORGE: numba/llvmlite and the Jupyter viewer
# (trame and its web server) come with CadQuery, matplotlib and networkx/imageio/tifffile with
# scikit-image, pip only builds the bundle. Removing them is checked by running the whole backend
# test suite on the trimmed interpreter (2026-11-29). fontTools stays: ezdxf loads it.
UNUSED = ("llvmlite", "numba", "matplotlib", "mpl_toolkits", "contourpy", "kiwisolver", "cycler",
          "trame", "trame_client", "trame_common", "trame_components", "trame_server", "trame_vtk", "trame_vuetify",
          "wslink", "aiohttp", "aiohappyeyeballs", "aiosignal", "yarl", "multidict", "frozenlist", "propcache",
          "msgpack", "networkx", "imageio", "tifffile", "pip")


def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def run(cmd: list[str], check: bool = True, **kw) -> subprocess.CompletedProcess:
    log(" ".join(cmd) if len(cmd) < 12 else " ".join(cmd[:10]) + f" … ({len(cmd) - 10} more)")
    return subprocess.run(cmd, check=check, **kw)


def du(path: str) -> int:
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for d, _, files in os.walk(path):
        for f in files:
            p = os.path.join(d, f)
            if not os.path.islink(p):
                total += os.path.getsize(p)
    return total


def mb(n: int) -> str:
    return f"{n / 1e6:.0f} MB"


def build_frontend(build_dir: str) -> str:
    """Static export of the frontend, built on a copy of frontend/ in the build folder: an export
    always goes through `.next`, which would break a dev server running in frontend/."""
    src = os.path.join(ROOT, "frontend")
    if not os.path.isdir(os.path.join(src, "node_modules")):
        sys.exit("frontend/node_modules missing: run `npm ci` in frontend first")
    npx = shutil.which("npx")
    if not npx:
        sys.exit("npx not found: install Node.js 20+ to build the frontend")
    fe = os.path.join(build_dir, "frontend-src")
    shutil.rmtree(fe, ignore_errors=True)
    shutil.copytree(src, fe, ignore=shutil.ignore_patterns(
        "node_modules", ".next*", "out", "test-results*", "playwright-report", "*.tsbuildinfo"))
    if sys.platform == "win32":  # a junction needs no special rights, unlike a symlink
        subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(fe, "node_modules"),
                        os.path.join(src, "node_modules")], check=True, stdout=subprocess.DEVNULL)
    else:
        os.symlink(os.path.join(src, "node_modules"), os.path.join(fe, "node_modules"))
    run([npx, "next", "build"], cwd=fe, env={**os.environ, "FORGE_DESKTOP": "1"})
    return os.path.join(fe, "out")


def fetch(url: str, dest: str) -> str:
    if not os.path.exists(dest):
        log(f"download {url}")
        tmp = dest + ".part"
        curl = shutil.which("curl")  # uses the system's certificates (python.org builds may have none)
        if curl:
            run([curl, "-fsSL", "--retry", "3", "-o", tmp, url])
        else:
            with urllib.request.urlopen(url) as r, open(tmp, "wb") as fh:
                shutil.copyfileobj(r, fh)
        os.replace(tmp, dest)
    return dest


def get_python(triple: str, downloads: str) -> str:
    name = f"cpython-{PY_VERSION}+{PBS_TAG}-{triple}-install_only.tar.gz"
    os.makedirs(downloads, exist_ok=True)
    tarball = fetch(f"{PBS_URL}/{name.replace('+', '%2B')}", os.path.join(downloads, name))
    sums = fetch(f"{PBS_URL}/SHA256SUMS", os.path.join(downloads, f"SHA256SUMS-{PBS_TAG}"))
    want = next((line.split()[0] for line in open(sums) if line.strip().endswith(name)), None)
    h = hashlib.sha256()
    with open(tarball, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if want is None or h.hexdigest() != want:
        os.remove(tarball)
        sys.exit(f"SHA-256 of {name} does not match the release's SHA256SUMS; deleted it, try again")
    log(f"{name}: SHA-256 matches the release")
    return tarball


def runtime_requirements(dest: str) -> str:
    keep, dropped = [], set()
    for line in open(os.path.join(ROOT, "backend", "requirements.txt")):
        name = line.split("#")[0].strip().split(";")[0]
        pkg = name.split("[")[0].split("=")[0].split(">")[0].split("<")[0].strip().lower()
        if pkg in DEV_ONLY:
            dropped.add(pkg)
            continue
        keep.append(line)
    if dropped != DEV_ONLY:  # requirements.txt changed: decide again what the app needs
        sys.exit(f"expected dev-only requirements {sorted(DEV_ONLY)}, found {sorted(dropped)}")
    with open(dest, "w") as fh:
        fh.writelines(keep)
    return dest


def trim(pydir: str) -> int:
    """Remove the UNUSED packages (code and metadata) from the bundled interpreter; returns bytes freed."""
    import glob
    sp = (glob.glob(os.path.join(pydir, "lib", "python3*", "site-packages")) + glob.glob(os.path.join(pydir, "Lib", "site-packages")))[0]
    norm = {n.lower().replace("-", "_") for n in UNUSED}
    freed = 0
    for entry in os.listdir(sp):
        base = entry.split("-")[0] if entry.endswith(".dist-info") else entry
        if base.lower().replace("-", "_") in norm:
            path = os.path.join(sp, entry)
            freed += du(path)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    for script in ("pip", "pip3", "pip3.12", "numba", "pycc"):  # their command-line launchers
        for d in ("bin", "Scripts"):
            for ext in ("", ".exe"):
                f = os.path.join(pydir, d, script + ext)
                if os.path.isfile(f):
                    os.remove(f)
    left = [n for n in norm if os.path.exists(os.path.join(sp, n))]
    if left:
        sys.exit(f"trim left {left} in place")
    return freed


def python_exe(pydir: str) -> str:
    return os.path.join(pydir, "python.exe") if sys.platform == "win32" else os.path.join(pydir, "bin", "python3")


def plain_signatures(pydir: str) -> None:
    """A reused interpreter may carry an earlier App Store build's signature (sandbox + inherit
    only), and macOS kills such a program when it runs outside a sandbox (SIGTRAP, found
    2026-12-06). Give its executables a plain ad-hoc signature, as they came, before running them;
    signing at the end of the build replaces it again."""
    for d, _, files in os.walk(pydir):
        for f in files:
            p = os.path.join(d, f)
            if not os.path.islink(p) and macho_kind(p) == "exe":
                run(["codesign", "--force", "--sign", "-", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stage(res: str, triple: str, web: str, build_dir: str, reuse_python: bool = False) -> None:
    """Fill `res` with python/ (interpreter + packages) and app/ (backend, frontend, launcher)."""
    py = python_exe(os.path.join(res, "python"))
    if reuse_python and os.path.exists(py) and sys.platform == "darwin":
        plain_signatures(os.path.join(res, "python"))
    if not (reuse_python and os.path.exists(py)):
        shutil.rmtree(res, ignore_errors=True)
        os.makedirs(res)
        safe = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}  # Python 3.12+/backports
        with tarfile.open(get_python(triple, os.path.join(build_dir, "downloads"))) as t:
            t.extractall(res, **safe)
        reqs = runtime_requirements(os.path.join(build_dir, "requirements-app.txt"))
        run([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location", "-r", reqs])
        log(f"removed packages FORGE never loads: {mb(trim(os.path.join(res, 'python')))}")
    app = os.path.join(res, "app")
    shutil.rmtree(app, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "backend", "forge"), os.path.join(app, "forge"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(web, os.path.join(app, "web"))
    shutil.copy2(os.path.join(ROOT, "desktop", "launcher.py"), os.path.join(app, "launcher.py"))
    shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(res, "LICENSE"))
    # third-party licences, incl. gmsh (GPL-2.0+) and casadi (LGPL-3.0+) whose wheels carry no licence file
    shutil.copy2(os.path.join(ROOT, "NOTICE.md"), os.path.join(res, "NOTICE.md"))
    # the GPL asks that its text travels with the program (gmsh); casadi's wheel carries its own
    shutil.copytree(os.path.join(ROOT, "licenses"), os.path.join(res, "licenses"), dirs_exist_ok=True)
    # Precompile everything: the app runs with -B (never writes .pyc), because writing into a
    # signed app breaks its signature and a quarantined app may run from a read-only place.
    run([py, "-m", "compileall", "-q", app])
    # some packages ship deliberately invalid test files, so failures here are only reported
    run([py, "-m", "compileall", "-q", "-j", "0", os.path.join(res, "python")], check=False,
        stdout=subprocess.DEVNULL)


BUNDLE_ID = "io.github.fink827.forge"
APP_CATEGORY = "public.app-category.graphics-design"  # the Mac App Store's category for CAD tools
# The oldest macOS the app runs on. The NumPy and SciPy wheels pip installs on Apple silicon need
# macOS 14 (their binaries say minos 14.0; found 2026-12-06), so on 11-13 the app would open and
# then fail to start. Declaring 14.0 makes Finder say so instead. (The Mac App Store reportedly
# also wants 13 or later for an arm64-only app; 14 covers that.)
MIN_MACOS = "14.0"
MIN_MACOS_APP_STORE = MIN_MACOS
ICON_PNG = os.path.join(ROOT, "desktop", "macos", "AppIcon.png")  # 1024 x 1024; the App Store needs one


def make_icns(png: str, dest: str) -> None:
    """AppIcon.icns from one 1024 x 1024 PNG (every size macOS asks for, down to 16 px)."""
    iconset = dest[:-5] + ".iconset"
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            run(["sips", "-z", str(px), str(px), png, "--out", os.path.join(iconset, name)], stdout=subprocess.DEVNULL)
    run(["iconutil", "-c", "icns", iconset, "-o", dest])
    shutil.rmtree(iconset)


def info_plist(app_store: bool, build_number: str, has_icon: bool) -> dict:
    info = {
        "CFBundleName": "FORGE", "CFBundleDisplayName": "FORGE", "CFBundleExecutable": "FORGE",
        "CFBundleIdentifier": BUNDLE_ID, "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION, "CFBundleVersion": build_number or VERSION,
        "LSMinimumSystemVersion": MIN_MACOS_APP_STORE if app_store else MIN_MACOS, "NSHighResolutionCapable": True,
    }
    if has_icon:
        info["CFBundleIconFile"] = "AppIcon"
    if app_store:
        info["LSApplicationCategoryType"] = APP_CATEGORY
        info["NSHumanReadableCopyright"] = "Copyright 2026 fink827. MIT licence; third-party licences in NOTICE.md."
    return info


def package_macos(build_dir: str, triple: str, web: str, reuse_python: bool, app_store: bool = False,
                  app_group: str = "", build_number: str = "", icon: str = ICON_PNG) -> str:
    app = os.path.join(build_dir, "FORGE.app")
    contents = os.path.join(app, "Contents")
    if not reuse_python:
        shutil.rmtree(app, ignore_errors=True)
    stage(os.path.join(contents, "Resources"), triple, web, build_dir, reuse_python)
    group_file = os.path.join(contents, "Resources", "app", "app_group")
    if app_store:  # read by desktop/launcher.py's sandbox_setup
        with open(group_file, "w") as fh:
            fh.write(app_group + "\n")
    elif os.path.exists(group_file):  # left by an earlier App Store build in the same folder
        os.remove(group_file)
    os.makedirs(os.path.join(contents, "MacOS"), exist_ok=True)
    exe = os.path.join(contents, "MacOS", "FORGE")
    arch = "arm64" if triple.startswith("aarch64") else "x86_64"
    run(["clang", "-O2", "-Wall", "-arch", arch, f"-mmacosx-version-min={MIN_MACOS_APP_STORE if app_store else MIN_MACOS}", "-o", exe,
         os.path.join(ROOT, "desktop", "macos", "launcher_stub.c")])
    has_icon = os.path.exists(icon)
    if has_icon:
        make_icns(icon, os.path.join(contents, "Resources", "AppIcon.icns"))
    elif app_store:
        sys.exit(f"--app-store needs the app icon: a 1024 x 1024 PNG at {icon} (or --icon FILE)")
    with open(os.path.join(contents, "Info.plist"), "wb") as fh:
        plistlib.dump(info_plist(app_store, build_number, has_icon), fh)
    return app


def app_store_entitlements(app_group: str, team_id: str | None, inherit: bool) -> dict:
    """The App Sandbox entitlements of an App Store build. The main program: listen on 127.0.0.1
    (the API and pages), connect out (only to an AI provider whose key the user pasted), and the
    application group whose prefix the sandbox requires for multiprocessing's semaphores. Every
    other program inside (the Python interpreter that runs FORGE and its workers, gmsh's helper):
    only the sandbox it inherits, as Apple asks of helper programs."""
    if inherit:
        return {"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}
    ent = {
        "com.apple.security.app-sandbox": True,
        "com.apple.security.network.server": True,
        "com.apple.security.network.client": True,
        "com.apple.security.application-groups": [app_group],
    }
    if team_id:  # must match the provisioning profile that is embedded with it
        ent["com.apple.application-identifier"] = f"{team_id}.{BUNDLE_ID}"
        ent["com.apple.developer.team-identifier"] = team_id
    return ent


MACHO_THIN = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"}
MACHO_FAT = {b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}
MH_EXECUTE = 2


def macho_kind(path: str) -> str | None:
    """'exe' for a Mach-O executable, 'lib' for any other Mach-O file (dylib, Python extension),
    None for anything else."""
    with open(path, "rb") as fh:
        head = fh.read(32)
    if len(head) < 16:
        return None
    if head[:4] in MACHO_THIN:
        order = "little" if head[:4] in (b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe") else "big"
        return "exe" if int.from_bytes(head[12:16], order) == MH_EXECUTE else "lib"
    if head[:4] in MACHO_FAT:
        narch = int.from_bytes(head[4:8], "big")
        if not 0 < narch < 20:  # 0xcafebabe is also a Java class file, whose next field is a version
            return None
        offset = int.from_bytes(head[16:20], "big")  # the first architecture's slice
        with open(path, "rb") as fh:
            fh.seek(offset)
            sub = fh.read(16)
        order = "little" if sub[:4] in (b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe") else "big"
        return "exe" if len(sub) == 16 and int.from_bytes(sub[12:16], order) == MH_EXECUTE else "lib"
    return None


LC_BUILD_VERSION = 0x32
LC_VERSION_MIN_MACOSX = 0x24


def macho_sdks(path: str) -> list[int]:
    """The SDK version recorded in each architecture slice of a Mach-O file, as Apple encodes it
    (0x000B0000 = 11.0; 0 = not recorded); [] if the file is not 64-bit Mach-O or has neither
    load command."""
    with open(path, "rb") as fh:
        data = fh.read(1 << 20)  # the load commands are at the start of each slice
        slices = []
        if data[:4] in MACHO_FAT:
            narch = int.from_bytes(data[4:8], "big")
            wide = data[:4] == b"\xca\xfe\xba\xbf"
            step = 32 if wide else 20
            for i in range(min(narch, 20)):
                ent = data[8 + i * step: 8 + (i + 1) * step]
                off = int.from_bytes(ent[8:16] if wide else ent[8:12], "big")
                fh.seek(off)
                slices.append(fh.read(1 << 20))
        else:
            slices.append(data)
    sdks = []
    for sl in slices:
        if sl[:4] != b"\xcf\xfa\xed\xfe":  # 64-bit little-endian (arm64, x86_64)
            continue
        ncmds = int.from_bytes(sl[16:20], "little")
        pos, sdk = 32, None
        for _ in range(ncmds):
            cmd, size = int.from_bytes(sl[pos:pos + 4], "little"), int.from_bytes(sl[pos + 4:pos + 8], "little")
            if cmd == LC_BUILD_VERSION:
                sdk = int.from_bytes(sl[pos + 16:pos + 20], "little")
            elif cmd == LC_VERSION_MIN_MACOSX:
                sdk = int.from_bytes(sl[pos + 12:pos + 16], "little")
            if size <= 0:
                break
            pos += size
        if sdk is not None:
            sdks.append(sdk)
    return sdks


def stamp_unknown_sdk(paths: list[str]) -> list[str]:
    """Notarization refuses binaries built against an SDK older than macOS 10.9, and a binary that
    records no SDK at all may count as one. casadi's gfortran runtime (libgfortran, libquadmath,
    libgcc_s, built with GCC) records none. Write 11.0, its own minimum, into those files' build
    version (`vtool`; only that load command changes, and the libraries still load: checked
    2026-12-06). Done before signing, which the change would otherwise break."""
    stamped = []
    for p in paths:
        if 0 in macho_sdks(p):
            tmp = p + ".vtool"
            run(["xcrun", "vtool", "-set-build-version", "macos", "11.0", "11.0", "-replace", "-output", tmp, p],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.replace(tmp, p)
            stamped.append(p)
    if stamped:
        log(f"recorded SDK 11.0 in {len(stamped)} binaries that recorded none: "
            + ", ".join(os.path.basename(p) for p in stamped))
    return stamped


def check_identity(identity: str, notarizing: bool) -> None:
    """Stop early, with the names that are there, if the signing certificate is not in the keychain
    (read-only: `security find-identity`)."""
    if identity == "-":
        return
    out = subprocess.run(["security", "find-identity", "-v", "-p", "codesigning"], capture_output=True,
                         text=True).stdout
    names = [line.split('"')[1] for line in out.splitlines() if line.count('"') >= 2]
    if not any(identity == n or identity in n for n in names):
        sys.exit(f"no signing certificate {identity!r} in the keychain; found: {names or 'none'}")
    if notarizing and not any(n.startswith("Developer ID Application") and identity in n for n in names):
        sys.exit(f"{identity!r} is not a Developer ID Application certificate; Apple notarizes only those "
                 "(an Apple Development certificate is for testing on your own Macs)")


def gatekeeper_check(app: str, dmg: str | None) -> None:
    """What a downloading Mac will check: the stapled tickets, and Gatekeeper's verdict on the app
    and the disk image."""
    run(["xcrun", "stapler", "validate", app])
    run(["spctl", "--assess", "--type", "execute", "--verbose=2", app])
    if dmg:
        run(["xcrun", "stapler", "validate", dmg])
        run(["spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "--verbose=2", dmg])
    log("Gatekeeper accepts it (notarized, tickets stapled)")


def sign_macos(app: str, identity: str, app_store: bool = False, app_group: str = "",
               team_id: str | None = None, profile: str | None = None, work_dir: str = "") -> None:
    """Sign inside out: every Mach-O file in the bundle, then the bundle (which seals all other
    files as resources). Developer ID (default): hardened runtime everywhere, entitlements only on
    executables. App Store (app_store=True): the App Sandbox; helper executables get only
    sandbox + inherit; an embedded provisioning profile when given."""
    if app_store:
        main_ent = os.path.join(work_dir, "entitlements-appstore.plist")
        helper_ent = os.path.join(work_dir, "entitlements-appstore-inherit.plist")
        with open(main_ent, "wb") as fh:
            plistlib.dump(app_store_entitlements(app_group, team_id, inherit=False), fh)
        with open(helper_ent, "wb") as fh:
            plistlib.dump(app_store_entitlements(app_group, team_id, inherit=True), fh)
        if profile:
            shutil.copy2(profile, os.path.join(app, "Contents", "embedded.provisionprofile"))
        base = ["codesign", "--force", "--sign", identity,
                "--timestamp" if identity != "-" else "--timestamp=none"]
    else:
        main_ent = helper_ent = os.path.join(ROOT, "desktop", "macos", "entitlements.plist")
        base = ["codesign", "--force", "--options", "runtime", "--sign", identity,
                "--timestamp" if identity != "-" else "--timestamp=none"]
    libs, exes = [], []
    for d, _, files in os.walk(os.path.join(app, "Contents", "Resources")):
        for f in files:
            p = os.path.join(d, f)
            if os.path.islink(p):
                continue
            kind = macho_kind(p)
            if kind == "lib":
                libs.append(p)
            elif kind == "exe":
                exes.append(p)
    if not app_store:
        stamp_unknown_sdk(libs + exes)
    log(f"signing {len(libs)} libraries and {len(exes)} executables with {identity!r}"
        + (" for the App Store (App Sandbox)" if app_store else ""))
    for i in range(0, len(libs), 150):
        run(base + libs[i:i + 150], stdout=subprocess.DEVNULL)
    for i in range(0, len(exes), 150):
        run(base + ["--entitlements", helper_ent] + exes[i:i + 150], stdout=subprocess.DEVNULL)
    run(base + ["--entitlements", main_ent, app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=1", app])


def app_store_pkg(build_dir: str, app: str, installer_identity: str | None) -> str:
    """The installer package App Store Connect takes for a Mac app (uploaded with Transporter).
    Signed with the "3rd Party Mac Developer Installer" (Mac Installer Distribution) certificate."""
    dist = os.path.join(build_dir, "dist")
    os.makedirs(dist, exist_ok=True)
    out = os.path.join(dist, f"FORGE-{VERSION}-appstore.pkg")
    cmd = ["productbuild", "--component", app, "/Applications"]
    if installer_identity:
        cmd += ["--sign", installer_identity]
    run(cmd + [out])
    return out


def notarize(path: str, profile: str) -> None:
    """Upload to Apple's notary service, wait for the verdict, and staple the ticket to `path`
    (an .app is sent as a zip; a .dmg as itself)."""
    upload = path
    if path.endswith(".app"):
        upload = path[:-4] + "-notarize.zip"
        run(["ditto", "-c", "-k", "--keepParent", path, upload])
    r = run(["xcrun", "notarytool", "submit", upload, "--keychain-profile", profile, "--wait",
             "--output-format", "json"], check=False, capture_output=True, text=True)
    try:
        result = json.loads(r.stdout)
    except ValueError:
        sys.exit(f"notarytool failed: {r.stderr.strip() or r.stdout.strip()}")
    log(f"notarization of {os.path.basename(path)}: {result.get('status')} (id {result.get('id')})")
    if result.get("status") != "Accepted":
        run(["xcrun", "notarytool", "log", result.get("id", ""), "--keychain-profile", profile], check=False)
        sys.exit("Apple did not accept the upload; the log above says which files and why")
    if upload != path:
        os.remove(upload)
    run(["xcrun", "stapler", "staple", path])


def package_folder(build_dir: str, triple: str, web: str, name: str, reuse_python: bool) -> str:
    top = os.path.join(build_dir, name)
    stage(top, triple, web, build_dir, reuse_python)
    if sys.platform == "win32":
        with open(os.path.join(top, "FORGE.cmd"), "w") as fh:
            fh.write('@echo off\r\nstart "" "%~dp0python\\pythonw.exe" -I -B "%~dp0app\\launcher.py"\r\n')
    else:
        exe = os.path.join(top, "forge")
        with open(exe, "w") as fh:
            fh.write('#!/bin/sh\nR="$(cd "$(dirname "$0")" && pwd)"\n'
                     'exec "$R/python/bin/python3" -I -B "$R/app/launcher.py" "$@"\n')
        os.chmod(exe, 0o755)
    return top


def archive(build_dir: str, built: str, suffix: str, identity: str | None = None,
            notary_profile: str | None = None) -> str:
    dist = os.path.join(build_dir, "dist")
    os.makedirs(dist, exist_ok=True)
    base = os.path.join(dist, f"FORGE-{VERSION}-{suffix}")
    if sys.platform == "darwin":
        src = os.path.join(build_dir, "dmg-root")
        shutil.rmtree(src, ignore_errors=True)
        os.makedirs(src)
        run(["ditto", built, os.path.join(src, "FORGE.app")])
        os.symlink("/Applications", os.path.join(src, "Applications"))
        out = base + ".dmg"
        if os.path.exists(out):
            os.remove(out)
        run(["hdiutil", "create", "-volname", "FORGE", "-srcfolder", src, "-format", "UDZO", "-ov", out])
        shutil.rmtree(src)
        if identity and identity != "-":
            run(["codesign", "--force", "--timestamp", "--sign", identity, out])
        if notary_profile:
            notarize(out, notary_profile)
    elif sys.platform == "win32":
        out = base + ".zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for d, _, files in os.walk(built):
                for f in files:
                    p = os.path.join(d, f)
                    z.write(p, os.path.relpath(p, build_dir))
    else:
        out = base + ".tar.gz"
        with tarfile.open(out, "w:gz") as t:
            t.add(built, arcname=os.path.basename(built))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build-dir", default=os.path.join(ROOT, "desktop", "build"))
    ap.add_argument("--skip-frontend", action="store_true", help="reuse the frontend from an earlier build")
    ap.add_argument("--no-archive", action="store_true", help="stop before making the .dmg/.zip/.tar.gz")
    ap.add_argument("--reuse-python", action="store_true",
                    help="keep the bundled Python and packages from an earlier build; refresh only the app files")
    ap.add_argument("--sign", metavar="IDENTITY",
                    help='macOS: codesign identity, e.g. "Developer ID Application: Name (TEAMID)"; - for ad-hoc')
    ap.add_argument("--notary-profile", metavar="NAME",
                    help="macOS: notarytool keychain profile; notarizes and staples the app and the .dmg")
    ap.add_argument("--app-store", action="store_true",
                    help="macOS: a Mac App Store build (App Sandbox; needs --sign and --team-id; makes a .pkg)")
    ap.add_argument("--team-id", metavar="TEAMID", help="App Store build: the Apple Developer Team ID (10 characters)")
    ap.add_argument("--provisioning-profile", metavar="FILE",
                    help="App Store build: the Mac App Store provisioning profile to embed")
    ap.add_argument("--installer-sign", metavar="IDENTITY",
                    help='App Store build: "3rd Party Mac Developer Installer: Name (TEAMID)" to sign the .pkg')
    ap.add_argument("--icon", default=ICON_PNG, help="the app icon, a 1024 x 1024 PNG (default desktop/macos/AppIcon.png)")
    ap.add_argument("--build-number", default="", help="CFBundleVersion (each App Store upload needs a higher one)")
    a = ap.parse_args()
    if a.app_store:
        if sys.platform != "darwin":
            sys.exit("--app-store is for macOS builds")
        if not a.sign or not a.team_id or len(a.team_id) != 10 or not a.team_id.isalnum():
            sys.exit("--app-store needs --sign (an Apple Distribution identity, or - to test) and --team-id (10 characters)")
        if a.notary_profile:
            sys.exit("App Store builds are not notarized (Apple reviews them); drop --notary-profile")
        if a.sign != "-" and not a.provisioning_profile:
            sys.exit("a distributable App Store build needs --provisioning-profile")
    if (a.sign or a.notary_profile) and sys.platform != "darwin":
        sys.exit("--sign and --notary-profile are for macOS builds")
    if a.notary_profile and (not a.sign or a.sign == "-"):
        sys.exit("notarizing needs --sign with a Developer ID Application identity")
    key = (sys.platform, platform.machine().lower())
    if key not in TARGETS:
        sys.exit(f"no desktop build for {key}; supported: {sorted(TARGETS)}")
    triple, suffix = TARGETS[key]
    build_dir = os.path.abspath(a.build_dir)
    os.makedirs(build_dir, exist_ok=True)

    web = os.path.join(build_dir, "frontend-src", "out") if a.skip_frontend else build_frontend(build_dir)
    if not os.path.exists(os.path.join(web, "index.html")):
        sys.exit(f"{web}/index.html missing: build the frontend first")
    if sys.platform == "darwin":
        built = package_macos(build_dir, triple, web, a.reuse_python, a.app_store,
                              f"{a.team_id}.forge" if a.app_store else "", a.build_number, a.icon)
    else:
        built = package_folder(build_dir, triple, web, "FORGE" if sys.platform == "win32" else "forge",
                               a.reuse_python)
    if a.sign:
        check_identity(a.sign, notarizing=bool(a.notary_profile))
        sign_macos(built, a.sign, a.app_store, f"{a.team_id}.forge" if a.app_store else "",
                   a.team_id if a.app_store and a.provisioning_profile else None, a.provisioning_profile, build_dir)
        if a.notary_profile:
            notarize(built, a.notary_profile)
    log(f"built {built} ({mb(du(built))} on disk)")
    if a.app_store:
        if not a.no_archive:
            out = app_store_pkg(build_dir, built, a.installer_sign)
            log(f"App Store package: {out} ({mb(du(out))})" + ("" if a.installer_sign else " (unsigned: for checks only)"))
        return
    if not a.no_archive:
        out = archive(build_dir, built, suffix, a.sign, a.notary_profile)
        log(f"download: {out} ({mb(du(out))})")
        if a.notary_profile:
            gatekeeper_check(built, out)
    elif a.notary_profile:
        gatekeeper_check(built, None)


if __name__ == "__main__":
    main()
