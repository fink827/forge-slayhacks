"""An independent check of the hand estimates in forge/everyday.py: statics and beam theory worked here from the
recipes' sizes alone, the CAD kernel's mass and centre of mass, and FORGE's own linear-static finite-element run
with the supports and loads `fea.suggest` proposes. Prints one JSON object per line.

    cd backend && .venv/bin/python scripts/everyday_checks.py tipping
    cd backend && .venv/bin/python scripts/everyday_checks.py fea [name ...]

The page docs/evidence/everyday-checks-2026-12-16.md was written from this output. Solves run in the main thread."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import everyday as E, fea  # noqa: E402
from forge.ai import RuleInterpreter  # noqa: E402
from forge.engine import build_components  # noqa: E402
from forge.materials import MATERIALS  # noqa: E402

G = 9.81
R = RuleInterpreter()


def spec_of(example: str, sizes: dict | None = None) -> tuple[dict, dict]:
    r = R.interpret(example, None)
    assert r.spec is not None, (example, r.errors)
    spec = E.resize(r.spec, sizes)[0] if sizes else r.spec
    return spec, E.recipe_of(spec)[1]


def out(**row) -> None:
    print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}), flush=True)


# ----------------------------------------------------------------------------- by hand
def winkler(R_c: float, t: float) -> float:
    """Curved-beam factor at the inside fibre of a rectangular section bent to centre-line radius R_c (Winkler–Bach):
    the stress there over the straight-beam 6·M / (w·t²)."""
    ri, ro = R_c - t / 2, R_c + t / 2
    rn = t / math.log(ro / ri)
    e = R_c - rn
    return (rn - ri) / (t * e * ri) / (6 / t ** 2)


def bend_radius(w: float, t: float) -> float:
    return float(math.ceil(math.hypot(w, t) / 2 + 1))


def desk_by_hand(p: dict, F: float) -> dict:
    """Load F down at mid-reach. The plate is held by its screws and pressed on the desk behind them, so the moment grows
    from the bend to the first screw (9 mm past the bend), where the hole leaves w − d of width."""
    w, t, r = p["width"], p["thickness"], bend_radius(p["width"], p["thickness"])
    a_screw, a_bend = p["reach"] / 2 + r + 9, p["reach"] / 2 + r
    return {"gross_at_screw": 6 * F * a_screw / (w * t * t), "net_at_screw": 6 * F * a_screw / ((w - p["hole"]) * t * t),
            "bend_top_curved": winkler(r, t) * 6 * F * a_bend / (w * t * t), "bend_top_straight": 6 * F * a_bend / (w * t * t),
            "curve_factor": winkler(r, t), "tip_load_over_mid": (p["reach"] - t / 2 + r + 9) / a_screw,
            "forge_says": E.hook_stress(p, **{k: v for k, v in E.desk_section(p).items() if k != "where"}) * F / G}


def wall_by_hand(p: dict, F: float) -> dict:
    """Load F down at mid-reach. The moment F·reach/2 is largest where the lower bend meets the back; the inside fibre of
    the bend carries the curved-beam factor and the back's direct tension F / (w·t)."""
    w, t, r = p["width"], p["thickness"], bend_radius(p["width"], p["thickness"])
    straight = 6 * F * p["reach"] / 2 / (w * t * t)
    return {"straight": straight, "curved": winkler(r, t) * straight, "curved_plus_tension": winkler(r, t) * straight + F / (w * t),
            "curve_factor": winkler(r, t), "tip_load_over_mid": (p["reach"] - t / 2) / (p["reach"] / 2),
            "forge_says": E.hook_stress(p, **{k: v for k, v in E.wall_section(p).items() if k != "where"}) * F / G}


def handle_by_hand(p: dict, F: float) -> dict:
    """The bar as a beam of span L between the legs under an even pull: ends built in, F·L/12; ends free to turn, F·L/8."""
    L, z = p["spacing"], p["width"] * p["thickness"] ** 2 / 6
    return {"built_in": F * L / 12 / z, "simply_supported": F * L / 8 / z}


def cup_by_hand(p: dict, F: float) -> dict:
    """The floor as a round plate under an even load: edge built in, 0.75·F / (π·t²); edge free to turn, 3(3+ν)/8·F / (π·t²)."""
    t, nu = E._CH["floor"], MATERIALS["pla"]["nu"]
    return {"built_in": 0.75 * F / (math.pi * t * t), "simply_supported": 3 * (3 + nu) / 8 * F / (math.pi * t * t)}


# ----------------------------------------------------------------------------- tipping against the CAD solid
def cad_mass(spec: dict, material: str = "pla") -> tuple[float, tuple[float, float, float]]:
    import cadquery as cq

    shape = build_components(spec)[1][0].shape
    c = cq.Shape.centerOfMass(shape)
    return shape.Volume() * MATERIALS[material]["density"] / 1000.0, (c.x, c.y, c.z)


def tipping() -> None:
    stands = [("default phone", "a stand for my phone", None, E.PHONE),
              ("default tablet", "a stand for my tablet", None, E.TABLET),
              ("tall, upright, shallowest base", "a stand for my phone", {"height": 150, "angle": 80, "depth": 60, "thickness": 2.4}, E.PHONE),
              ("tall and reclined, tablet", "a stand for my tablet", {"height": 250, "angle": 60, "depth": 230}, E.TABLET),
              ("narrowest, thin, 2 kg device", "a stand for my phone", {"width": 40, "thickness": 2.4}, {**E.PHONE, "mass_g": 2000.0}),
              ("deep base at 45°", "a stand for my phone", {"depth": 300, "angle": 45}, E.PHONE)]
    for label, msg, sizes, dev in stands:
        try:
            spec, p = spec_of(msg, sizes)
        except Exception as e:  # noqa: BLE001  a size FORGE refuses is a finding too
            out(check="stand", case=label, refused=str(getattr(e, "errors", e))[:300])
            continue
        m, c = cad_mass(spec)
        a, t = math.radians(p["angle"]), p["thickness"]
        foot = t + p["slot"]
        dx = foot + dev["tall"] / 2 * math.cos(a) - dev["thick"] / 2 * math.sin(a)
        top = (foot + dev["tall"] * math.cos(a) - dev["thick"] * math.sin(a), t + dev["tall"] * math.sin(a) + dev["thick"] * math.cos(a))
        cx = (m * c[0] + dev["mass_g"] * dx) / (m + dev["mass_g"])
        arm = top[1] * math.sin(a) + (top[0] - p["depth"]) * math.cos(a)
        W = (m + dev["mass_g"]) / 1000 * G
        tip = W * (p["depth"] - cx) / arm if arm > 0 else None
        s = E.stand_statics(p, "pla", dev)
        # the push that slides it instead, for a friction coefficient mu: F·sin a = mu·(W + F·cos a)
        slide = {mu: W * mu / (math.sin(a) - mu * math.cos(a)) for mu in (0.2, 0.4)}
        out(check="stand", case=label, sizes=p, device=dev, cad_mass_g=m, code_mass_g=s["mass_g"], cad_cx=c[0], code_cx=s["cg"][0],
            margin_rear_cad=p["depth"] - cx, margin_rear_code=s["margin_rear"], arm_mm=arm, tip_n_cad=tip,
            tip_n_code=s["tip_n"] if math.isfinite(s["tip_n"]) else None, slide_n_mu02=slide[0.2], slide_n_mu04=slide[0.4],
            note=" ".join(n for n in E.PHONE_STAND.notes(p, "pla") if "Tipping" in n))
    for label, sizes, grams in (("default", None, 300.0), ("tallest on the narrowest base", {"height": 300, "base": 80, "top": 30}, 300.0),
                                ("tallest, longest top, heavy 2 kg", {"height": 300, "top": 140, "band": 90, "post": 16}, 2000.0),
                                ("lowest, widest", {"height": 150, "base": 220, "post": 50, "top": 70}, 300.0)):
        try:
            spec, p = spec_of("a headphone stand", sizes)
        except Exception as e:  # noqa: BLE001
            out(check="headphone", case=label, refused=str(getattr(e, "errors", e))[:300])
            continue
        m, c = cad_mass(spec)
        s = E.headphone_statics(p, "pla", grams)
        W = (m + grams) / 1000 * G
        out(check="headphone", case=label, sizes=p, grams=grams, cad_mass_g=m, code_mass_g=s["mass_g"], cad_centre=[round(x, 3) for x in c],
            tip_n_cad=W * (p["base"] / 2) / p["height"], tip_n_code=s["tip_n"], tip_n_cad_at_rail_top=W * (p["base"] / 2) / (p["height"] + E._HS["lip_h"]),
            slide_n_mu02=0.2 * W, slide_n_mu04=0.4 * W)


# ----------------------------------------------------------------------------- finite elements
CASES = {
    "desk_default": ("an under-desk hook", None, desk_by_hand),
    "desk_thin_long": ("an under-desk hook", {"width": 14, "thickness": 3, "reach": 120, "drop": 60}, desk_by_hand),
    "desk_thick_narrow": ("an under-desk hook", {"width": 14, "thickness": 12}, desk_by_hand),
    "desk_for_8kg": ("an under-desk hook for 8 kg", None, desk_by_hand),
    "wall_default": ("a wall hook", None, wall_by_hand),
    "wall_thin_long": ("a wall hook", {"width": 14, "thickness": 3, "reach": 120}, wall_by_hand),
    "wall_thick_narrow": ("a wall hook", {"width": 14, "thickness": 12}, wall_by_hand),
    "wall_for_20kg": ("a wall hook for 20 kg", None, wall_by_hand),
    "handle_default": ("a drawer handle", None, handle_by_hand),
    "handle_longest": ("a drawer handle", {"spacing": 320}, handle_by_hand),
    "handle_slim_tall": ("a drawer handle", {"spacing": 200, "width": 8, "thickness": 8, "height": 60, "hole": 3}, handle_by_hand),
    "cup_default": ("a cup holder", None, cup_by_hand),
    "cup_largest_thin": ("a cup holder", {"inside": 130, "height": 150, "wall": 2}, cup_by_hand),
    "cup_smallest": ("a cup holder", {"inside": 50, "height": 40}, cup_by_hand),
    "headphone_default": ("a headphone stand", None, None),
    "headphone_tall_thin": ("a headphone stand", {"height": 300, "post": 16, "top": 140, "band": 90}, None),
    "stand_default": ("a stand for my phone", None, None),
    "stand_tablet_thin": ("a stand for my tablet", {"thickness": 2.4}, None),
    "foot_default": ("a furniture foot 40 mm across and 20 mm high", None, None),
}
FINE = {"desk_default", "desk_thick_narrow", "desk_for_8kg", "wall_default", "wall_thick_narrow", "wall_for_20kg"}   # mesh dependence, where a verdict is near
KEYS = ("max_von_mises_mpa", "smooth_von_mises_mpa", "p99_von_mises_mpa", "section_von_mises_mpa", "max_displacement_mm", "peak_at")


def run(spec: dict, s: dict, force: float, quality: str, fixtures: list[int] | None = None) -> dict:
    res = fea.run_fea(spec, {"fixtures": fixtures or s["fixtures"], "quality": quality,
                             "loads": [{"faces": s["load_faces"], "force_n": force, "direction": s["direction"]}]})["results"]
    v = fea.verdict([("load", res)])
    return {**{k: res.get(k) for k in KEYS}, "verdict": v["text"], "verdict_sf": v["safety_factor"], "verdict_reason": v["reason"]}


def fe(names: list[str], kg: float = 5.0) -> None:
    F = kg * G
    for name in names or list(CASES):
        msg, sizes, hand = CASES[name]
        try:
            spec, p = spec_of(msg, sizes)
        except Exception as e:  # noqa: BLE001
            out(check="fea", case=name, refused=str(getattr(e, "errors", e))[:300])
            continue
        s = fea.suggest(spec)
        row = {"check": "fea", "case": name, "sizes": p, "kg": kg, "supports": s["description"], "by_hand_mpa": hand(p, F) if hand else None}
        for q in ("normal", "fine") if name in FINE else ("normal",):
            row[q] = run(spec, s, F, q)
        if name.startswith("desk") and name in FINE:   # as the check held it before 2026-12-16: the whole top of the plate rigid, so nothing bends at the screw
            shape = build_components(spec)[1][0].shape
            top = [f["id"] for f in fea._faces_info(shape) if f["type"] == "PLANE" and f.get("normal", [0, 0, 0])[2] > 0.999
                   and abs(f["center"][2] - p["thickness"] / 2) < 0.05]
            row["whole_plate_top_held_fine"] = run(spec, s, F, "fine", top)
        out(**row)


if __name__ == "__main__":
    if sys.argv[1:2] == ["tipping"]:
        tipping()
    elif sys.argv[1:2] == ["fea"]:
        fe(sys.argv[2:])
    else:
        sys.exit(__doc__)
