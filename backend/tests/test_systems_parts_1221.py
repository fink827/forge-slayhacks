"""A system's parts list has what each made part's template needs bought with it (systems/template_parts.py), on the page
(view.bom) and in the build package alike: a motor mount's motor, motor screws and coupler set screws, a hinge's pin, a belt
drive's belt and pulley set screws, an enclosure lid's screws, a coupler's and a timing pulley's set screws, a bearing housing's
bearing and a grooved wheel's tyre. 2026-12-21."""
from __future__ import annotations

import csv as _csv
import io
import math
import zipfile

from forge import fasteners
from forge.materials import MATERIALS
from forge.systems import package, shorthand
from forge.systems.build import assemble
from forge.systems.library import LIBRARY
from forge.systems.view import bom, purchased_from_bom, purchased_names
from forge.templates import TEMPLATES


def _built(text):
    return assemble(shorthand.read(text))


def _bought(rows):
    return {r["part"]: r for r in rows if r["process"] == "Purchased"}


def test_a_motor_mount_lists_its_motor_its_four_screws_and_the_set_screws_of_its_coupler():
    built = _built("m: motor_mount al6061")
    rows = bom(built)
    got = _bought(rows)
    v = built.resolved.values["m"]
    motor = got["NEMA 17 stepper motor (body %g mm, shaft Ø5 × %g mm)" % (v["motor_length"], v["motor_shaft_length"])]
    assert (motor["qty"], motor["of"], motor["source"], motor["mass_g"]) == (1, "m", LIBRARY["nema17"].source, None)  # an envelope: no mass
    screw = TEMPLATES["motor_mount"].screw(v)["designation"]                        # the template's own choice: ISO 4762 M3×8
    assert screw == "ISO 4762 M3×8" and got[screw]["qty"] == 4 and got[screw]["source"] == package.SCREW_SOURCE
    assert all(i.startswith("screw_m/") for i in got[screw]["ids"]) and len(got[screw]["ids"]) == 4
    # one Ø2.5 (M3 tap drill) hole over each shaft of the Ø19 coupler: (19 - 5) / 2 = 7 mm of wall over the motor's shaft takes
    # an M3×6, (19 - 8) / 2 = 5.5 mm over the output shaft an M3×5, the longest ISO 4026 lengths that do not stand out
    assert (v["coupler_diameter"], v["shaft_diameter"]) == (19.0, 8.0)
    assert fasteners.set_screw_length("M3", 7.0) == 6 and fasteners.set_screw_length("M3", 5.5) == 5
    assert got["ISO 4026 M3×6"]["qty"] == got["ISO 4026 M3×5"]["qty"] == 1 and got["ISO 4026 M3×6"]["source"] == fasteners.SET_SCREW_SOURCE
    # the coupler and the output shaft are still made, and the items are numbered in order
    assert {r["part"] for r in rows if r["process"] != "Purchased"} == {"M", "M: Coupler", "M: Output shaft"}
    assert [r["item"] for r in rows] == list(range(1, len(rows) + 1))
    # none of them is a part of the system: what a caller keeps of the purchased parts leaves them out
    assert purchased_from_bom(rows) == purchased_names(built) == {}


def test_the_build_package_lists_the_same_parts_as_the_page():
    built = _built("m: motor_mount al6061")
    data, report, _ = package.build_package(built)
    z = zipfile.ZipFile(io.BytesIO(data))
    name = next(n for n in z.namelist() if n.endswith("bom.csv"))
    csv = z.read(name).decode()
    md = z.read(next(n for n in z.namelist() if n.endswith("ASSEMBLY.md"))).decode()
    listed = [(int(r["qty"]), r["part"], r["make_or_buy"]) for r in _csv.DictReader(io.StringIO(csv))]
    assert listed == [(r["qty"], r["part"], r["process"]) for r in bom(built)]
    assert "4 × ISO 4762 M3×8 (buy;" in md and "1 × NEMA 17 stepper motor" in md


def test_an_enclosure_lid_screws_are_on_the_page_list_once_and_in_the_package_once():
    built = _built("name Box with a screwed-on lid\nbox: enclosure petg")
    rows = bom(built)
    screw = _bought(rows)["ISO 4762 M3×8"]
    assert (screw["qty"], screw["of"], screw["ids"][0]) == (4, "box", "screw_box/lid1")
    assert screw["ids"] == package.lid_screws(built)[0]["row"]["ids"]          # one rule: the package's lid screws are these
    assert package.rows_with_lid_screws(built, rows) == rows                    # already there: not added twice
    data, _, _ = package.build_package(built)
    z = zipfile.ZipFile(io.BytesIO(data))
    csv = z.read(next(n for n in z.namelist() if n.endswith("bom.csv"))).decode()
    assert csv.count("ISO 4762 M3×8") == 1 and "4,ISO 4762 M3×8,Purchased" in csv


def test_a_hinge_lists_its_steel_pin_with_its_mass():
    built = _built("h: hinge petg")
    v = built.resolved.values["h"]
    pin = _bought(bom(built))[f"Steel pin Ø{v['pin_diameter']:g} × {v['length']:g} mm"]
    # a Ø3 × 40 mm cylinder: π × 1.5² × 40 = 282.7 mm³ of steel at 7.87 g/cm³ = 2.23 g
    vol = math.pi * (v["pin_diameter"] / 2) ** 2 * v["length"]
    assert (v["pin_diameter"], v["length"]) == (3.0, 40.0)
    assert pin["mass_g"] == round(vol / 1000 * MATERIALS["steel1018"]["density"], 2) == 2.23
    assert (pin["qty"], pin["of"], pin["material"]) == (1, "h", "Steel 1018")


def test_a_belt_drive_buys_its_belt_and_the_set_screws_of_its_pulleys():
    from forge.templates.belt_drive import BeltDriveTemplate

    built = _built("b: belt_drive petg")
    rows = bom(built)
    v = built.resolved.values["b"]
    g = BeltDriveTemplate()._g(v)
    assert all("Belt" not in r["part"] for r in rows if r["process"] != "Purchased")         # no longer a printed part
    assert not any("belt" in p.id for q in built.parts.values() for p in q.extras())         # so no print file either
    belt = _bought(rows)[f"GT2 2 mm closed-loop timing belt, {g['belt_teeth']} teeth ({g['L']:g} mm), 6 mm wide"]
    assert g["L"] == g["belt_teeth"] * 2 and belt["qty"] == 1
    # each pulley's hub is its bore + 7 mm (at least 10) across with two Ø2.5 holes: the 3.5 mm of wall takes an M3×3
    for bore in (v["driver_bore"], v["driven_bore"]):
        assert fasteners.set_screw_length("M3", (max(bore + 7, 10) - bore) / 2) == 3
    assert _bought(rows)["ISO 4026 M3×3"]["qty"] == 4


def test_couplers_and_pulleys_list_the_set_screws_their_holes_are_cut_for():
    got = _bought(bom(_built("c: shaft_coupler petg set_screws=2")))
    # Ø19 coupler: (19 - 5) / 2 = 7 mm of wall over bore A takes M3×6, (19 - 8) / 2 = 5.5 mm over bore B M3×5; two on each side
    assert (got["ISO 4026 M3×6"]["qty"], got["ISO 4026 M3×5"]["qty"]) == (2, 2)
    assert not any("ISO 4026" in p for p in _bought(bom(_built("c: shaft_coupler petg set_screws=0"))))
    got = _bought(bom(_built("p: timing_pulley petg")))
    assert got["ISO 4026 M3×5"]["qty"] == 2                                          # (16 - 5) / 2 = 5.5 mm of hub wall
    assert not _bought(bom(_built("p: timing_pulley petg set_screws=0")))


def test_a_bearing_housing_lists_its_bearing_and_a_grooved_wheel_its_tyre():
    got = _bought(bom(_built("hs: bearing_housing petg bearing=6001")))
    row = got["Ball bearing 6001 (12 × 28 × 8 mm)"]
    assert (row["qty"], row["source"]) == (1, LIBRARY["bearing_6001"].source)       # named and sourced as the library's
    v = _built("w: wheel petg").resolved.values["w"]
    tyre = _bought(bom(_built("w: wheel petg")))
    # the groove's bottom: 65 - 2 × 2 = 61 mm across; its width 9 mm
    assert list(tyre) == ["Rubber tire / O-ring, ID ≈ %.1f mm, cross-section ≈ %.1f mm"
                          % (v["diameter"] - 2 * v["tire_groove_depth"], v["tire_groove_width"])] == ["Rubber tire / O-ring, ID ≈ 61.0 mm, cross-section ≈ 9.0 mm"]
    assert not _bought(bom(_built("w: wheel petg tire_groove=no")))
    rows = bom(_built("w: wheel petg include_tire=yes"))                          # the tyre is a made part of its own
    assert not _bought(rows) and any(r["part"].endswith("Tire") for r in rows)


def test_templates_that_need_nothing_bought_list_nothing_bought():
    for text in ("g: gear_pair petg", "s: standoff petg", "pl: mounting_plate petg", "br: bracket petg", "sp: spur_gear petg"):
        assert not _bought(bom(_built(text))), text
