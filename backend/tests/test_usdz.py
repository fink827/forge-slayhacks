"""USDZ export (forge/usdz.py, `engine.export_bytes(spec, "usdz")`, the export and share routes):
the design at true size for AR Quick Look and other USD readers.

What is checked here is what the file says, read back from its bytes: the archive's layout against
the USDZ rules, the units, and the geometry against a shape with a known answer or against what the
CAD kernel measured (volume within the mesh's tolerance bound, never a triangle count). Whether an
iPhone places it correctly in AR cannot be tested here."""
import io
import struct
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import usdz
from forge.api import app

ALICE = {"X-Forge-Client": "alice-0123456789abcdef"}


def box(lx=10.0, ly=20.0, lz=30.0, origin=(5.0, -3.0, 2.0)):
    """A box in millimetres, Z up, as the display mesh has it: every face with its own four vertices,
    two outward triangles each."""
    o = np.array(origin)
    P, I = [], []
    faces = [((0, 0, 0), (0, ly, 0), (lx, 0, 0)), ((0, 0, lz), (lx, 0, 0), (0, ly, 0)),   # bottom, top
             ((0, 0, 0), (lx, 0, 0), (0, 0, lz)), ((0, ly, 0), (0, 0, lz), (lx, 0, 0)),   # y = 0, y = ly
             ((0, 0, 0), (0, 0, lz), (0, ly, 0)), ((lx, 0, 0), (0, ly, 0), (0, 0, lz))]   # x = 0, x = lx
    for c, u, v in faces:
        c, u, v = np.array(c, float), np.array(u, float), np.array(v, float)
        n = len(P)
        P += [o + c, o + c + u, o + c + u + v, o + c + v]
        I += [(n, n + 1, n + 2), (n, n + 2, n + 3)]
    return np.array(P), np.array(I)


def part(P, I, name="Box", color="#ff6b2c"):
    return {"name": name, "color": color, "P": P, "I": I}


def expected(P, I, name="Box", volume=6000.0, area=2200.0):
    return {"name": name, "volume_mm3": volume, "area_mm2": area, "bbox_min": P.min(axis=0).tolist(),
            "bbox_max": P.max(axis=0).tolist(), "triangles": len(I)}


# ----------------------------------------------------------------------------- the archive
def test_every_file_is_stored_and_starts_at_a_multiple_of_64_bytes():
    """The USDZ rules: no compression, no encryption, each file's data aligned to 64 bytes, the layer
    first. Names and sizes of every length class, so the padding is exercised from 0 to 63 bytes."""
    files = [(f"{'n' * k}.usda" if k == 1 else f"{'d' * k}/t.png", bytes(range(256)) * 3 + b"x" * (k * 7)) for k in range(1, 70)]
    data = usdz.package(files)
    assert data[:4] == b"PK\x03\x04"
    lay = usdz.layout(data)
    assert lay["crc_ok"] and [e["name"] for e in lay["entries"]] == [n for n, _ in files]
    for e, (name, body) in zip(lay["entries"], files):
        assert e["data_offset"] % 64 == 0 and e["stored"] and not e["encrypted"] and not e["data_descriptor"]
        assert data[e["data_offset"]:e["data_offset"] + e["bytes"]] == body       # the bytes are there as they are
    # Python's own zip reader agrees, and so does the padding it never looks at: one well-formed extra field
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None and all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())
        assert z.read(files[5][0]) == files[5][1]
    first = lay["entries"][0]
    nlen, xlen = struct.unpack("<HH", data[26:30])
    extra = data[30 + nlen:30 + nlen + xlen]
    hid, size = struct.unpack("<HH", extra[:4])
    assert size == len(extra) - 4 and first["data_offset"] == 30 + nlen + xlen and set(extra[4:]) <= {0}
    assert usdz.package(files) == data                                             # the same input, the same bytes


def test_millimetres_z_up_become_metres_y_up_and_back():
    P = np.array([[1.0, 2.0, 3.0], [-40.0, 0.5, 120.0]])
    U = usdz.to_usd(P)
    assert U.tolist() == [[0.001, 0.003, -0.002], [-0.04, 0.12, -0.0005]]          # (x, z, −y) / 1000
    assert usdz.from_usd(U) == pytest.approx(P)
    # a rotation, not a mirror: a right-handed frame stays right-handed
    R = usdz.to_usd(np.eye(3)) * 1000
    assert np.linalg.det(R) == pytest.approx(1.0)


# ----------------------------------------------------------------------------- a shape with a known answer
def test_a_box_comes_back_with_its_size_volume_and_place():
    P, I = box()
    data = usdz.write("A box", [part(P, I)])
    r = usdz.read(data)
    assert [e["name"] for e in r["layout"]["entries"]] == ["model.usda"]
    assert r["meta"] == {"header": True, "meters_per_unit": 1.0, "up_axis": "Y", "default_prim": "Root"}
    m, = r["meshes"]
    assert m["name"] == "Box" and m["triangles_only"] and m["subdivision"] == "none" and m["bound"]
    assert np.abs(m["P"] - P).max() < 1e-4 and (m["I"] == I).all()                 # 7 decimals of a metre
    assert usdz.signed_volume(m["P"], m["I"]) == pytest.approx(10 * 20 * 30, rel=1e-6)   # outward triangles
    assert usdz.watertight(m["P"], m["I"])
    # in the file: metres, Y up. The box is 10 × 20 × 30 mm with Z up, so 0.010 wide, 0.030 high, 0.020 deep
    U = m["P_usd"] + np.array(r["translate_m"])
    assert (U.max(axis=0) - U.min(axis=0)) == pytest.approx([0.010, 0.030, 0.020], abs=1e-7)
    # standing on the ground plane, the middle of its footprint on the origin
    assert U.min(axis=0) == pytest.approx([-0.005, 0.0, -0.010], abs=1e-7)
    # normals: one per point, unit length, and on a box each is its face's normal
    n = m["normals"]
    assert len(n) == len(P) and np.linalg.norm(n, axis=1) == pytest.approx(1.0, abs=1e-4)
    tri = m["P_usd"][m["I"]]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn /= np.linalg.norm(fn, axis=1)[:, None]
    assert np.abs(n[m["I"][:, 0]] - fn).max() < 1e-4
    # the colour is stored linear: sRGB #ff6b2c
    assert m["color_linear"] == pytest.approx([1.0, ((0x6b / 255 + 0.055) / 1.055) ** 2.4, ((0x2c / 255 + 0.055) / 1.055) ** 2.4], abs=1e-4)


def test_two_parts_keep_their_names_and_colours_and_stand_together():
    P, I = box()
    Q, J = box(4, 4, 50, origin=(100.0, 0.0, -10.0))
    data = usdz.write('Two "parts"', [part(P, I, "Body"), part(Q, J, 'Pin "A" (steel)', "#8a8f98")])
    r = usdz.read(data)
    assert [m["name"] for m in r["meshes"]] == ["Body", 'Pin "A" (steel)']
    assert all(m["bound"] for m in r["meshes"]) and r["meshes"][0]["color_linear"] != r["meshes"][1]["color_linear"]
    rep = usdz.verify(data, [expected(P, I, "Body"), expected(Q, J, 'Pin "A" (steel)', 800.0, 832.0)], tol_mm=0.01)
    assert rep["ok"] and rep["on_ground"] and len(rep["components"]) == 2
    # the pair spans x 5..104, z −10..40 (up), y −3..17: one translation for both
    assert rep["size_m"] == pytest.approx([0.099, 0.050, 0.020], abs=1e-6)
    assert rep["placed_min_m"][1] == pytest.approx(0.0, abs=2e-7)


def test_verification_passes_on_a_true_file_and_fails_on_a_wrong_one():
    P, I = box()
    data = usdz.write("A box", [part(P, I)])
    good = usdz.verify(data, [expected(P, I)], tol_mm=0.01)
    assert good["ok"] and good["aligned_64"] and good["stored"] and good["crc_ok"] and good["first_is_layer"] and good["layer_ok"]
    c, = good["components"]
    assert c["ok"] and c["watertight"] and c["volume_error_pct"] < 1e-4 and c["bbox_error_mm"] < 1e-4
    assert c["size_mm"] == pytest.approx([10, 20, 30], abs=1e-4) and good["media_type"] == "model/vnd.usdz+zip"

    # the solid is 2 % larger than what is in the file
    assert not usdz.verify(data, [expected(P, I, volume=6120.0)], tol_mm=0.01)["ok"]
    # the B-rep reaches 0.5 mm further than the mesh
    far = expected(P, I)
    far["bbox_max"] = [far["bbox_max"][0] + 0.5, *far["bbox_max"][1:]]
    assert not usdz.verify(data, [far], tol_mm=0.01)["ok"]
    # a triangle is missing, or a component
    assert not usdz.verify(usdz.write("A box", [part(P, I[:-1])]), [expected(P, I)], tol_mm=0.01)["ok"]
    assert not usdz.verify(data, [expected(P, I), expected(P, I)], tol_mm=0.01)["ok"]
    # an inside-out mesh has the opposite volume
    assert not usdz.verify(usdz.write("A box", [part(P, I[:, ::-1])]), [expected(P, I)], tol_mm=0.01)["ok"]
    # the same layer in an ordinary zip: compressed, or stored but not aligned
    layer = usdz.read(data)["layout"]["entries"][0]
    text = data[layer["data_offset"]:layer["data_offset"] + layer["bytes"]]
    for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", method) as z:
            z.writestr("model.usda", text)
        rep = usdz.verify(buf.getvalue(), [expected(P, I)], tol_mm=0.01)
        assert not rep["ok"] and (not rep["stored"] if method == zipfile.ZIP_DEFLATED else not rep["aligned_64"])
    # millimetres declared as metres would be a part a thousand times too large: the layer must say metres, Y up
    wrong = usdz.package([("model.usda", text.replace(b"metersPerUnit = 1", b"metersPerUnit = 0.001"))])
    assert not usdz.verify(wrong, [expected(P, I)], tol_mm=0.01)["ok"]
    # the layer is not the first file
    assert not usdz.verify(usdz.package([("a.png", b"x"), ("model.usda", text)]), [expected(P, I)], tol_mm=0.01)["ok"]


# ----------------------------------------------------------------------------- real parts (the CAD kernel)
@pytest.mark.parametrize("template", ["bracket", "motor_mount"])
def test_a_part_and_an_assembly_are_exported_at_true_size(template):
    """One part and the motor-mount assembly (several components, each with its own mesh and colour): the
    file read back against the solids the kernel built. Tolerances come from the mesh's own chordal
    tolerance, so nothing here depends on how the mesher happened to triangulate."""
    from forge.engine import build_components, build_design, export_bytes
    from forge.materials import get_material
    from forge.spec import default_spec

    spec = default_spec(template)
    data, rep = export_bytes(spec, "usdz")
    assert rep["ok"] and rep["format"] == "usdz" and rep["bytes"] == len(data)
    assert rep["aligned_64"] and rep["stored"] and rep["crc_ok"] and rep["layer_ok"] and rep["on_ground"]
    rd, comps = build_components(spec)
    assert rep["components"] == len(comps) == len(rep["entries"]) and (len(comps) > 1) == (template == "motor_mount")
    tol = rep["mesh_tolerance_mm"]
    for e, c in zip(rep["entries"], comps):
        assert e["name"] == c.name and e["ok"] and e["triangles"] > 0
        assert e["expected_volume_mm3"] == pytest.approx(c.shape.Volume(), rel=1e-3)
        assert e["volume_error_pct"] < max(0.5, e["chordal_bound_pct"])   # |ΔV| ≤ tolerance × area
        assert e["bbox_error_mm"] <= tol + 2e-4
    # the whole design is as large as the build says, in metres, with Z (up) as the file's Y
    size = build_design(spec)["analysis"]["totals"]["bbox_size"]
    assert rep["size_m"] == pytest.approx([size[0] / 1000, size[2] / 1000, size[1] / 1000], abs=2 * tol / 1000)
    # read back from the bytes alone: names, colours, and the same volume
    r = usdz.read(data)
    assert [m["name"] for m in r["meshes"]] == [c.name for c in comps]
    for m, c in zip(r["meshes"], comps):
        assert m["color_linear"] == pytest.approx(usdz._linear(get_material(c.material or rd.spec.material)["color"]), abs=1e-4)
    assert sum(usdz.signed_volume(m["P"], m["I"]) for m in r["meshes"]) == pytest.approx(rep["mesh_volume_mm3"], rel=1e-9)
    # one component on its own
    one, rep1 = export_bytes(spec, "usdz", comps[0].name)
    assert rep1["ok"] and rep1["components"] == 1 and len(one) <= len(data)


@pytest.mark.parametrize("template", ["bracket", "motor_mount"])
def test_apples_usdchecker_accepts_the_files(template, tmp_path):
    """The entry texts say FORGE's USDZ files pass Apple's `usdchecker --arkit`. This runs it (macOS with
    the developer tools; skipped elsewhere, so CI on Linux does not run it)."""
    import os
    import subprocess

    from forge.engine import export_bytes
    from forge.spec import default_spec

    checker = "/usr/bin/usdchecker"
    if not os.path.exists(checker):
        pytest.skip("Apple's usdchecker is not installed")
    data, rep = export_bytes(default_spec(template), "usdz")
    assert rep["ok"]
    f = tmp_path / f"{template}.usdz"
    f.write_bytes(data)
    r = subprocess.run([checker, "--arkit", str(f)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


# ----------------------------------------------------------------------------- routes
@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_export_routes_deliver_a_verified_usdz(client):
    import json
    from forge.spec import default_spec

    r = client.post("/api/export/usdz", json={"spec": default_spec("standoff")})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "model/vnd.usdz+zip"
    assert r.headers["content-disposition"].startswith("attachment") and r.headers["content-disposition"].endswith('.usdz"')
    v = json.loads(r.headers["x-forge-verification"])
    assert v["ok"] and v["format"] == "usdz" and v["aligned_64"] and v["stored"] and v["components"] == 1 and "entries" not in v
    assert v["bytes"] == len(r.content) and usdz.read(r.content)["meta"]["meters_per_unit"] == 1.0
    # a project's version
    p = client.post("/api/projects", json={"template": "standoff"}, headers=ALICE).json()["project"]
    g = client.get(f"/api/projects/{p['id']}/versions/{p['head_version_id']}/export/usdz", headers=ALICE)
    assert g.status_code == 200 and g.headers["content-type"] == "model/vnd.usdz+zip" and "_v1.usdz" in g.headers["content-disposition"]
    assert g.content == r.content                      # the same design, the same bytes
    # not somebody else's
    assert client.get(f"/api/projects/{p['id']}/versions/{p['head_version_id']}/export/usdz",
                      headers={"X-Forge-Client": "bob-0123456789abcdef00"}).status_code == 404


def test_a_share_link_serves_its_version_as_usdz_and_nothing_else(client):
    """The public address an iPhone opens in AR: no workspace id is sent, the file is that version's
    geometry and the design's name, and it stops when the owner stops sharing."""
    p = client.post("/api/projects", json={"template": "standoff"}, headers=ALICE).json()["project"]
    spec = p["versions"][-1]["spec"] if p.get("versions") else client.get(f"/api/projects/{p['id']}", headers=ALICE).json()["versions"][-1]["spec"]
    first = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    r = client.get(f"/api/share/{first['token']}/standoff.usdz")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "model/vnd.usdz+zip" and "content-disposition" not in r.headers
    back = usdz.read(r.content)
    assert back["layout"]["crc_ok"] and all(e["data_offset"] % 64 == 0 and e["stored"] for e in back["layout"]["entries"])
    assert back["meta"]["meters_per_unit"] == 1.0 and back["meta"]["up_axis"] == "Y" and len(back["meshes"]) == 1
    # the name in the address is only a name: the token decides
    assert client.get(f"/api/share/{first['token']}/anything-else.usdz").content == r.content
    assert client.head(f"/api/share/{first['token']}/standoff.usdz").status_code == 200
    # nothing of the workspace is in the file: not its id, not what the owner typed for the next version
    edited = {**spec, "params": {**spec["params"], "length": 25.0}}
    assert client.post(f"/api/projects/{p['id']}/versions", json={"spec": edited, "message": "secret words of the owner"},
                       headers=ALICE).status_code == 200
    second = client.post(f"/api/projects/{p['id']}/share", headers=ALICE).json()
    newer = client.get(f"/api/share/{second['token']}/x.usdz")
    assert newer.status_code == 200 and newer.content != r.content           # the newer version is longer
    assert client.get(f"/api/share/{first['token']}/x.usdz").content == r.content   # the first link still shows the first
    for body in (r.content, newer.content):
        assert b"alice-0123456789abcdef" not in body and b"secret words" not in body and p["id"].encode() not in body
    longer = usdz.read(newer.content)["meshes"][0]["P"]
    assert np.ptp(longer, axis=0).max() == pytest.approx(25.0, abs=0.05)
    # unknown, malformed and revoked links say the same thing and serve nothing
    for token in ("A" * 22, "short", "has spaces in it!!!!!!", "../../etc/passwd"):
        bad = client.get(f"/api/share/{token}/x.usdz")
        assert bad.status_code == 404
    assert client.delete(f"/api/projects/{p['id']}/share", headers=ALICE).json() == {"revoked": 2}
    gone = client.get(f"/api/share/{first['token']}/standoff.usdz")
    assert gone.status_code == 404 and "not shared any more" in gone.text
