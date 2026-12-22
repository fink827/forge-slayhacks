"""What carries the torque from a shaft into a D-shaped bore, and the pinion's push on the motor: two calculated rows,
run after the build (they read its measured solids), for every duty.

- **Torque through the flats** (`flat_torque`). A D-shaped bore turns with its shaft through the flat alone: the round
  side's push goes through the axis and carries no torque (friction left out). With the pressure on the flat rising in a
  straight line from its middle to one edge, T = p_max L w² / 12 (w: the flat's width, L: the length of flat inside the
  bore, measured), so p_max = 12 T / (L w²). Where a set screw's hole, a lead-in cone or another opening cuts the
  flat, the same pressure is integrated over the patch that still touches (measured on the two solids). If that half pressed with S all the way across
  (an assumed cap, not a crushing test), T_cap = S L w² / 8.
  T is the motor's holding torque at that bore (through the gears for the output gear, with no loss), times the same load
  factor as Shaft stress. S is the bore's material's strength, and the row says which one. A first-order estimate: it can
  say a flat is enough ("pass" at a factor of 2), and below that it warns with the numbers; it never says "fail".
- **Motor shaft load** (`motor_shaft_load`, a gear drive). The tooth force on the pinion and how far from the motor's
  face it acts are derived (`strength.mesh_statics`); the motor's radial rating is compared only when one is on record
  with its source. None is, so the row is "not checked" and says so."""
from __future__ import annotations

import logging
from typing import Any

from ..materials import MATERIALS, strength_basis
from . import fits, plain, strength as st, words

log = logging.getLogger(__name__)

FLAT_SF = 2.0          # factor asked of the flat's elastic peak against the bore's strength, with the load factor in the torque
MIN_E_MPA = 1000.0     # under this modulus a part is too soft for a stiff-contact estimate (FORGE's cut-off, not a standard)
FORMULA = ("w = 2 √(r² − f²);  p_max = 12 T / (L w²)  (pressure rising linearly from the flat's middle to one edge);  "
           "T_cap = S L w² / 8 (that pressure all the way across half the flat: an assumed cap);  both integrated over the "
           "part of the flat that touches, where openings cut it;  safety factor = S / p_max;  T = load factor × holding torque at that bore")
TITLE = "Torque through the flats"


def flat_pressure(torque_nmm: float, patch: dict) -> dict:
    """The first-order numbers of one flat under `torque_nmm`, from the measured contact patch (`fits.flat_patch`):
    {p_max_mpa, per_mpa_nmm}. The pressure rises in a straight line from the flat's middle to the patch's edge, so
    T = p_max / reach · ∫ x² dA. `per_mpa_nmm`: the torque per MPa if half of the patch pressed evenly (∫ x dA).
    A whole rectangle w × L gives p_max = 12 T / (L w²) and L w² / 8."""
    if patch["i_mm4"] <= 0:
        raise ValueError("no flat")
    return {"p_max_mpa": torque_nmm * patch["reach_mm"] / patch["i_mm4"], "per_mpa_nmm": patch["s_mm3"]}


def _bores(built) -> tuple[list[dict], list[str]]:
    """Every D-shaped bore the duty's torque goes through: ([{part, on, radius, flat, length, torque_nmm, how}], what is
    not judged, in sentences). The torques carry no load factor."""
    spec, values, parts = built.resolved.spec, built.resolved.values, built.parts
    duty = spec.duty
    rows, odd = [], []

    def on_motor(pid: str, motor: str, torque: float, how: str) -> None:
        P, M = values[pid], values[motor]
        if P.get("bore_type") != "d_shaft":
            odd.append(f"{parts[pid].label} has a {P.get('bore_type')} bore: only a D-shaped bore on a flat is estimated")
            return
        across = M.get("shaft_flat_across")
        if across:      # cylinders overlapping along the axis is not enough: the two flats must lie on each other
            gap = (P["bore_diameter"] + P.get("bore_clearance", 0)) / 2 - P["flat_depth"] - (across - M["shaft_diameter"] / 2)
            if not fits.flats_meet(gap):
                odd.append(f"the flat of {parts[pid].label}'s bore does not sit on the flat of {parts[motor].label}'s shaft "
                           f"({gap:.2f} mm between them; up to {fits.FLAT_MATCH:g} mm is accepted), so it is credited with no torque")
                return
        patch = None
        if across and (fits.on_flat(parts[motor], M, parts[pid]) or {"length_mm": 0})["length_mm"]:
            patch = fits.flat_patch(parts[motor], parts[motor].interfaces["shaft"], parts[pid], parts[pid].interfaces["bore"],
                                    M["shaft_diameter"] / 2)
        if not patch or patch["i_mm4"] <= 0:
            odd.append(f"the flat of {parts[motor].label}'s shaft touches {parts[pid].label}'s bore on one side of its middle only"
                       if patch and patch["length_mm"] else
                       f"no flat of {parts[motor].label}'s shaft is measured on a flat of {parts[pid].label}'s bore")
            return
        rows.append({"part": pid, "on": motor, "patch": patch, "torque_nmm": torque, "how": how})

    if duty.kind == "wheeled_base":
        for d in duty.drives:
            hold = float(values[d.motor].get("holding_torque_ncm") or 0) * 10.0
            if not hold:
                odd.append(f"no holding torque is on record for {parts[d.motor].label}")
                continue
            on_motor(d.wheel, d.motor, hold, "the motor's holding torque")
        return rows, odd
    hold = float(values[duty.motor].get("holding_torque_ncm") or 0) * 10.0
    if not hold:
        return [], [f"no holding torque is on record for {parts[duty.motor].label}"]
    if duty.kind == "gripper":
        on_motor(duty.drive_gear, duty.motor, hold, "the motor's holding torque, all of which goes through this bore")
        return rows, odd
    on_motor(duty.pinion, duty.motor, hold, "the motor's holding torque")
    if duty.output:
        G, z1, z2 = values[duty.gear], float(values[duty.pinion]["teeth"]), float(values[duty.gear]["teeth"])
        shaft = parts[duty.output]
        if G.get("bore_type") != "d_shaft" or "axis" not in shaft.interfaces:
            odd.append(f"{parts[duty.gear].label} has a {G.get('bore_type')} bore on {shaft.label}: only a D-shaped bore "
                       "on a flat is estimated")
        else:
            got = fits.flat_patch(shaft, shaft.interfaces["axis"], parts[duty.gear], parts[duty.gear].interfaces["bore"],
                                  float(G["bore_diameter"]) / 2)
            if not got or got["i_mm4"] <= 0:
                odd.append(f"no flat of {shaft.label} is measured on a flat of {parts[duty.gear].label}'s bore")
            else:
                rows.append({"part": duty.gear, "on": duty.output, "patch": got, "torque_nmm": hold * z2 / z1,
                             "how": f"the motor's holding torque through {z1:g} : {z2:g} teeth, with no loss"})
    return rows, odd


def flat_check(built, load_factor: float = st.LOAD_FACTOR) -> dict | None:
    """The "Torque through the flats" row; None for a system with no duty."""
    spec = built.resolved.spec
    if spec.duty is None or spec.duty.kind == "arm":      # an arm's duty names no bore: what its motors hold is arm.py's row
        return None
    cid = "flat_torque"

    def unknown(why: str) -> dict:
        return {"id": cid, "title": TITLE, "status": "unknown", "basis": "not checked", "gate": False,
                "detail": "Not checked: " + why}

    rows, odd = _bores(built)
    judged, sources = [], []
    for r in rows:
        mat_id = spec.part(r["part"]).made_of
        mat = MATERIALS.get(mat_id or "")
        if not mat:
            odd.append(f"{built.parts[r['part']].label} has no material on record")
            continue
        s, kind, source = strength_basis(mat)
        if not s:
            odd.append(f"no strength is on record for {mat['name']}")
            continue
        if float(mat.get("e_mpa") or 0) < MIN_E_MPA:
            odd.append(f"{built.parts[r['part']].label} is {mat['name']} (modulus {mat.get('e_mpa'):g} MPa): too soft for this "
                       f"estimate, which takes the bore as stiff (FORGE's cut-off is {MIN_E_MPA:g} MPa)")
            continue
        at = r["patch"]
        n = flat_pressure(load_factor * r["torque_nmm"], at)
        judged.append({**r, **n, "width_mm": at["width_mm"], "length": at["length_mm"], "share": at["share"], "material": mat["name"], "strength_mpa": float(s), "strength_kind": kind,
                       "safety_factor": float(s) / n["p_max_mpa"],
                       "yielded_over_unfactored": float(s) * n["per_mpa_nmm"] / r["torque_nmm"]})
        sources.append(f"{mat['name']}: {kind} strength {s:g} MPa, {source}")
    if not judged:
        return unknown("; ".join(dict.fromkeys(odd)) + "." if odd else "no D-shaped bore carries the duty's torque.")
    worst = min(judged, key=lambda j: j["safety_factor"])
    said, same = [], {}
    for j in judged:      # bores with the same numbers (a base's two wheels) are said once
        same.setdefault((round(j["width_mm"], 3), round(j["length"], 2), round(j["share"], 4), round(j["torque_nmm"], 3), j["material"]), []).append(j)
    for group in same.values():
        j = group[0]
        cut = "" if j["share"] >= 0.995 else f"; openings and the bore's mouth leave {100 * j['share']:.0f} % of that touching"
        label = " and ".join(f"{built.parts[g['part']].label} on {built.parts[g['on']].label}" for g in group)
        said.append(
            f"{label}{', each' if len(group) > 1 else ''}: the flat is {j['width_mm']:.1f} mm wide with {j['length']:.1f} mm inside the bore (measured{cut}); "
            f"{load_factor:g} × {j['torque_nmm']:.0f} N·mm ({j['how']}) gives {j['p_max_mpa']:.0f} MPa at its edge against a "
            f"{j['strength_kind']} strength of {j['strength_mpa']:g} MPa for {j['material']}: safety factor "
            f"{words.factor(j['safety_factor'], 1.0, FLAT_SF, places=2)}; if half the flat pressed at that strength all the way "
            f"across, it would carry {words.factor(j['yielded_over_unfactored'], 1.0, places=2)} × that torque before the factor")
    low = worst["safety_factor"] < FLAT_SF
    tail = (f" {FLAT_SF:g} or more is asked." + (
        " Under that, a printed bore on a flat this small wants more than the flat: a metal hub or a clamping hub "
        "pinned or screwed to the part, or a part of a stronger material. A first-order estimate, so it warns and does "
        "not fail: friction on the round side, which helps, is left out." if low else ""))
    gone = [j for j in judged if j["yielded_over_unfactored"] < 1.0]
    if gone:      # even the assumed cap is under the motor's own torque: said in so many words
        tail += (" Even at that cap, the flat of " + " and of ".join(built.parts[j["part"]].label for j in gone)
                 + " would carry less than the torque the motor's holding torque puts on it, with no factor: plan on something "
                   "else carrying the torque. What the flat really holds is not known: the strength is the material's, "
                   "not a crushing test of this bore.")
    more = (" Not judged: " + "; ".join(dict.fromkeys(odd)) + "." if odd else "")
    return {
        "id": cid, "title": TITLE, "basis": "calculated", "gate": False,
        "status": "warn" if low or odd else "pass",
        "plain": plain.factor(f"By a first-order estimate, the flat in {built.parts[worst['part']].label} has", worst["safety_factor"], FLAT_SF,
                              then="Use a metal hub or a clamping hub pinned or screwed to the part, or a stronger material.")
                 + (" Not every bore was judged." if odd else ""),
        "detail": ". ".join(said) + "." + tail + more,
        "formula": FORMULA,
        "assumptions": [
            f"load factor {load_factor:g}, the same as Shaft stress: an assumption, not a measurement",
            "the flat alone carries the torque: the round side's push goes through the axis; friction there and under "
            "any set screw is left out (it helps)",
            "pressure rising in a straight line from the flat's middle to one edge; the bore's wall does not open; "
            "no wear, no fatigue",
            *dict.fromkeys(sources),
            "a printed part is weaker across its layers: not included"],
        "numbers": {"safety_factor": worst["safety_factor"], "p_max_mpa": worst["p_max_mpa"],
                    "strength_mpa": worst["strength_mpa"], "strength_kind": worst["strength_kind"],
                    "torque_nmm": load_factor * worst["torque_nmm"], "flat_width_mm": worst["width_mm"],
                    "flat_length_mm": worst["length"], "flat_share": worst["share"], "load_factor": load_factor, "part": worst["part"],
                    "yielded_over_unfactored": worst["yielded_over_unfactored"],
                    "bores": [{k: j[k] for k in ("part", "on", "width_mm", "length", "share", "torque_nmm", "p_max_mpa",
                                                 "strength_mpa", "strength_kind", "safety_factor",
                                                 "yielded_over_unfactored")} for j in judged]},
        "parts": sorted({j["part"] for j in judged if j["safety_factor"] < FLAT_SF})}


def motor_shaft_check(built, load_factor: float = st.LOAD_FACTOR) -> dict | None:
    """The "Motor shaft load" row of a gear drive; None for any other system. The force is derived; it is compared
    with the motor's radial rating only when the library has one with its source, and it has none."""
    spec = built.resolved.spec
    duty = spec.duty
    if duty is None or duty.kind != "gear_drive":
        return None
    cid, title = "motor_shaft_load", "Motor shaft load"
    try:
        ms = st.mesh_statics(built)
    except st.NotDerivable as e:
        return {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False,
                "detail": "Not checked: " + str(e)}
    m = ms["motor"]
    where = (f", {m['overhang_mm']:.1f} mm out from the motor's face ({m['moment_nmm']:.0f} N·mm there)"
             if m["overhang_mm"] is not None else "")
    known = (f"At the motor's holding torque the pinion pushes sideways on the motor's shaft with {ms['force']:.1f} N{where}; "
             f"with the load factor of {load_factor:g} that is {load_factor * ms['force']:.1f} N.")
    out: dict[str, Any] = {
        "id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False,
        "formula": "F = √(F_t² + F_r²), F_t = T / r_pinion, F_r = F_t tan α; lever: from the motor's face to the middle of the face in mesh",
        "numbers": {"force_n": ms["force"], "overhang_mm": m["overhang_mm"], "moment_nmm": m["moment_nmm"],
                    "load_factor": load_factor}}
    out["plain"] = (f"Not checked: the maker's limit on the sideways load of the motor's shaft is not in FORGE's library. The pinion "
                    f"pushes on it with {ms['force']:.1f} N: read the limit from the motor's sheet.")
    out["detail"] = (f"Not checked: no sourced radial rating. The maker's limit on the sideways load of "
                     f"{built.parts[duty.motor].label}'s shaft is not in FORGE's library (its sheet was not read), so this "
                     f"force is compared with nothing: read it from the motor's sheet. {known}")
    return out


def checks(built, load_factor: float = st.LOAD_FACTOR) -> list[dict]:
    """The rows of this module for a built system. Nothing here may break a build: an unexpected fault leaves a row
    "not checked" and is logged."""
    out = []
    for fn, cid, title in ((flat_check, "flat_torque", TITLE), (motor_shaft_check, "motor_shaft_load", "Motor shaft load")):
        try:
            row = fn(built, load_factor)
        except Exception:      # noqa: BLE001
            log.exception("%s failed", cid)
            row = {"id": cid, "title": title, "status": "unknown", "basis": "not checked", "gate": False,
                   "detail": "Not checked: the check did not run (an unexpected fault; it is logged on the server)."}
            if built.resolved.spec.duty is None or built.resolved.spec.duty.kind == "arm" or (cid == "motor_shaft_load" and built.resolved.spec.duty.kind != "gear_drive"):
                row = None
        if row is not None:
            out.append(row)
    return out
