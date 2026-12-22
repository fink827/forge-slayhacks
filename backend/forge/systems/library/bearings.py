"""Deep-groove ball bearings. Frame of reference: the axis is z, the bearing is centred on the
origin (z from −B/2 to +B/2). The solid is a plain ring d × D × B: balls, cage and the chamfers
ISO 15 allows are left out."""
from __future__ import annotations

from typing import Any

import cadquery as cq

from ...templates.base import Component
from ...templates.bearing_housing import BEARINGS
from ..frames import Interface


def _build(v: dict[str, Any]) -> list[Component]:
    d, D, B = v["bore_diameter"], v["outer_diameter"], v["width"]
    ring = cq.Workplane("XY").circle(D / 2).circle(d / 2).extrude(B).translate((0, 0, -B / 2))
    return [Component("Bearing", ring.val(), material="steel1018", feature="Bearing", purchased=True,
                      reference=True, bom_name="Ball bearing %s (%g × %g × %g mm)" % (v["designation"], d, D, B))]


def _interfaces(v: dict[str, Any]) -> list[Interface]:
    d, D, B = v["bore_diameter"], v["outer_diameter"], v["width"]
    mid = (d + D) / 4
    return [
        Interface("bore", "bore", (0, 0, 0), diameter=d, length=B),
        Interface("outer", "shaft", (0, 0, -B / 2), diameter=D, length=B, note="the outside, to sit in a pocket"),
        Interface("side_a", "face", (0, 0, B / 2), probe=(mid, 0.0)),
        Interface("side_b", "face", (0, 0, -B / 2), z=(0, 0, -1), probe=(mid, 0.0)),
    ]


# What may touch the side of a bearing without rubbing on the other ring. Only where a maker's page was read.
SKF_625 = "abutment diameters: SKF product page 625-2Z (skf.com), read 2026-12-07"
ABUTMENT = {"625": {"shaft_abutment_min": 7.4, "shaft_abutment_max": 8.3, "housing_abutment_max": 13.6, "recess_diameter": 13.22}}


# Load ratings, only where a maker's page was read. SKF's page for the 625-2Z (shields both sides) lists, under Performance,
# "Basic dynamic load rating 1.14 kN" and "Basic static load rating 0.38 kN". Another maker's, or the open 625's, may differ.
SKF_625_RATINGS = ("load ratings: SKF product page 625-2Z, https://www.skf.com/group/products/rolling-bearings/ball-bearings/"
                   "deep-groove-ball-bearings/productid-625-2Z (Technical specification, Performance), read 2026-12-11")
RATINGS = {"625": {"static_load_rating_n": 380.0, "dynamic_load_rating_n": 1140.0}}


def _items():
    from . import Item

    return [Item(id=f"bearing_{code}", name=f"Ball bearing {code}", category="Bearings",
                 source="ISO 15 boundary dimensions (radial bearings)" + (f"; {SKF_625}" if code in ABUTMENT else "")
                 + (f"; {SKF_625_RATINGS}" if code in RATINGS else ""),
                 props={"designation": code, "bore_diameter": float(d), "outer_diameter": float(D), "width": float(B),
                        **ABUTMENT.get(code, {}), **RATINGS.get(code, {})},
                 build=_build, interfaces=_interfaces,
                 note="Boundary dimensions" + ("; the 625's ratings are SKF's for the 625-2Z, the only ones read. "
                                           if code in RATINGS else " only. ") + "Load ratings differ by maker and are not recorded for the other sizes.")
            for code, (d, D, B) in BEARINGS.items()]


ITEMS = _items()
