"""The Developer ID (signed and notarized) Mac download: the checks desktop/build.py makes around
signing. Pure Python, so they run anywhere; signing and notarizing themselves need macOS and,
for notarization, a Developer ID certificate (the signing status of the apps is in desktop/README.md)."""
import importlib.util
import pathlib
import plistlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("desktop_build_signing", ROOT / "desktop" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def thin_macho(sdk: int | None, filetype: int = 6) -> bytes:
    """A minimal 64-bit arm64 Mach-O header with one LC_BUILD_VERSION (or none)."""
    cmds = b""
    if sdk is not None:  # cmd, cmdsize, platform (1 = macOS), minos 11.0, sdk, ntools
        cmds = b"".join(x.to_bytes(4, "little") for x in (build.LC_BUILD_VERSION, 24, 1, 0x000B0000, sdk, 0))
    head = b"\xcf\xfa\xed\xfe" + b"".join(
        x.to_bytes(4, "little") for x in (0x0100000C, 0, filetype, 1 if cmds else 0, len(cmds), 0, 0))
    return head + cmds


def fat(*slices: bytes) -> bytes:
    """A universal file wrapping the slices (fat_header, then fat_arch entries, big-endian)."""
    out = b"\xca\xfe\xba\xbe" + len(slices).to_bytes(4, "big")
    off = 4096
    entries, body = b"", b""
    for sl in slices:
        entries += b"".join(x.to_bytes(4, "big") for x in (0x0100000C, 0, off + len(body), len(sl), 12))
        body += sl
    out += entries
    return out + b"\0" * (off - len(out)) + body


def test_reads_the_sdk_of_a_thin_binary(tmp_path):
    f = tmp_path / "lib.dylib"
    f.write_bytes(thin_macho(0x000F0500))
    assert build.macho_sdks(str(f)) == [0x000F0500]


def test_a_binary_that_records_no_sdk_reads_as_zero(tmp_path):
    # casadi's libgfortran: LC_BUILD_VERSION with sdk 0 ("n/a" in otool)
    f = tmp_path / "libgfortran.5.dylib"
    f.write_bytes(thin_macho(0))
    assert build.macho_sdks(str(f)) == [0]


def test_universal_binaries_report_every_slice(tmp_path):
    f = tmp_path / "fat.dylib"
    f.write_bytes(fat(thin_macho(0x000B0000), thin_macho(0)))
    assert build.macho_sdks(str(f)) == [0x000B0000, 0]


def test_files_without_a_build_version_or_not_macho(tmp_path):
    f = tmp_path / "old.dylib"
    f.write_bytes(thin_macho(None))
    assert build.macho_sdks(str(f)) == []
    g = tmp_path / "script.py"
    g.write_text("print('hi')\n")
    assert build.macho_sdks(str(g)) == []


def fake_identities(monkeypatch, *names: str):
    out = "".join(f'  {i + 1}) {"A" * 40} "{n}"\n' for i, n in enumerate(names))
    real = subprocess.run

    def run(cmd, *a, **kw):
        if cmd[:2] == ["security", "find-identity"]:
            return subprocess.CompletedProcess(cmd, 0, out, "")
        return real(cmd, *a, **kw)

    monkeypatch.setattr(build.subprocess, "run", run)


def test_identity_check_stops_without_the_certificate(monkeypatch):
    fake_identities(monkeypatch, "Apple Development: A B (XXXXXXXXXX)")
    with pytest.raises(SystemExit, match="no signing certificate"):
        build.check_identity("Developer ID Application: A B (TEAMID1234)", notarizing=True)


def test_notarizing_needs_a_developer_id_certificate(monkeypatch):
    fake_identities(monkeypatch, "Apple Development: A B (XXXXXXXXXX)")
    with pytest.raises(SystemExit, match="not a Developer ID Application"):
        build.check_identity("Apple Development", notarizing=True)
    build.check_identity("Apple Development", notarizing=False)  # signing to test is fine


def test_developer_id_certificate_passes(monkeypatch):
    fake_identities(monkeypatch, "Developer ID Application: A B (TEAMID1234)")
    build.check_identity("Developer ID Application: A B (TEAMID1234)", notarizing=True)
    build.check_identity("-", notarizing=False)  # ad-hoc needs no certificate


def test_developer_id_entitlements_are_only_the_two_runtime_exceptions():
    """Hardened runtime with two exceptions the bundled Python needs; nothing that notarization
    refuses (get-task-allow) and no sandbox (that is the App Store build)."""
    with open(ROOT / "desktop" / "macos" / "entitlements.plist", "rb") as fh:
        ent = plistlib.load(fh)
    assert ent == {"com.apple.security.cs.allow-unsigned-executable-memory": True,
                   "com.apple.security.cs.disable-library-validation": True}


def test_the_download_carries_the_complete_licence_texts_it_needs():
    """gmsh is GPL-2.0+, casadi and SLEQP LGPL-3.0 (which needs the GPL-3.0 text too), OpenCascade,
    LibRaw, qpOASES and CSparse LGPL-2.1. desktop/build.py copies licenses/ into the app. Each text
    is gnu.org's, complete: its first line and its last words."""
    lic = ROOT / "licenses"
    ends = {
        "GPL-2.0.txt": ("GNU GENERAL PUBLIC LICENSE", "Public License instead of this License."),
        "GPL-3.0.txt": ("GNU GENERAL PUBLIC LICENSE", "<https://www.gnu.org/licenses/why-not-lgpl.html>."),
        "LGPL-2.1.txt": ("GNU LESSER GENERAL PUBLIC LICENSE", "That's all there is to it!"),
        "LGPL-3.0.txt": ("GNU LESSER GENERAL PUBLIC LICENSE", "Library."),
    }
    for name, (first, last) in ends.items():
        text = (lic / name).read_text().strip()
        assert text.splitlines()[0].strip() == first, name
        assert text.endswith(last), name
    assert 'os.path.join(ROOT, "licenses")' in (ROOT / "desktop" / "build.py").read_text()
