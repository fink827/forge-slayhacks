"""What the API returns for a system: the summary, a mesh per solid for the viewer, the bill of
materials and an exploded view. These are the worker-pool jobs (forge/worker.py); every failure
leaves as an engine.DesignError with sentences for the user."""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import time
from collections import OrderedDict
from typing import Any

import numpy as np

from .. import engine
from ..materials import MATERIALS, get_material
from . import motion, paint
from .build import Assembled, assemble, check_for_change
from .graph import SystemError_, apply_change
from .spec import SystemSpec

log = logging.getLogger(__name__)
PRINTED = ("pla", "petg", "abs", "asa", "nylon", "tpu", "pc")


def _checked(raw: Any) -> SystemSpec:
    try:
        return SystemSpec.model_validate(raw)
    except Exception as e:  # pydantic's message names the field
        errs = [str(x.get("msg", "")).removeprefix("Value error, ") for x in getattr(e, "errors", lambda: [])()]
        raise engine.DesignError("Invalid machine specification.", [m for m in errs if m] or [str(e)]) from e


def _assemble(raw: Any, say: Any = None) -> Assembled:
    try:
        return assemble(_checked(raw), say)
    except SystemError_ as e:
        raise engine.DesignError("The machine can't be built.", e.errors) from e


def bom_part_name(label: str) -> str:
    """A made part's name on its line: a left and a right one share a line, and the name keeps its
    own capitals ("Finger A", not "Finger a")."""
    name = label.removeprefix("Left ").removeprefix("Right ")
    return name[:1].upper() + name[1:]


_NUMBERED = re.compile(r"\s+\d+(?:/\d+)*$")


def bom(built: Assembled) -> list[dict]:
    """Made parts one line each (identical ones counted together), then purchased items by
    designation with the document their dimensions come from."""
    made: dict[tuple, list] = {}
    bought: dict[str, dict] = {}
    for p in (x for q in built.parts.values() for x in (q, *q.extras())):   # a wheel's tyre is a line of its own
        if p.kind == "made" and p.bought:       # modelled, but bought: a purchased line with its measured mass and its source
            c = p.world[0]
            vol = engine.volume(c.shape, c.adaptive_volume)
            name = bom_part_name(p.label)
            mass = round(vol / 1000 * MATERIALS[p.material]["density"], 2)
            # one line per purchase: the same name from another source, or of another mass, is another line
            row = bought.setdefault((name, p.source, mass), {"part": name, "qty": 0, "ids": [], "material": MATERIALS[p.material]["name"],
                                                             "volume_cm3": round(vol / 1000, 3), "mass_g": mass,
                                                             "process": "Purchased", "source": p.source})
            row["qty"] += 1
            row["ids"].append(p.id)
        elif p.kind == "made":
            c = p.world[0]
            vol = engine.volume(c.shape, c.adaptive_volume)
            name = bom_part_name(p.label)
            # one line only for the same solid, turned by quarter circles at most, by the test the print files are
            # grouped by ("Spacer 1" to "Spacer 4"; a mirror image is another part). Neither a name nor the same rounded
            # volume is enough: 10×10×10 and 5×10×20 mm have one volume
            from .printing import same_solid

            color = paint.of(built, p)      # a left wheel and a right one in two colours are two lines
            key = (_NUMBERED.sub("", name).casefold(), p.material, round(vol, 3)) + ((color,) if color else ())
            shape = p.components[0].shape
            row = None
            for have, shape_, name_ in made.setdefault(key, []):
                if same_solid(shape_, shape):   # a name alone is never enough
                    row = have
                    break
            if row is None:
                row = {"part": name, "qty": 0, "ids": [], "material": MATERIALS[p.material]["name"],
                       "volume_cm3": round(vol / 1000, 3), "mass_g": round(vol / 1000 * MATERIALS[p.material]["density"], 2),
                       "process": "3D print" if p.material in PRINTED else "CNC machine", "source": None} | ({"color": color} if color else {})
                made[key].append((row, shape, name))
            row["qty"] += 1
            row["ids"].append(p.id)
            if row["qty"] == 2:
                row["part"] = _NUMBERED.sub("", row["part"])   # four identical "Spacer n" are "Spacer", 4
        else:
            name = next((c.bom_name for c in p.components if c.bom_name), p.label)
            known = next((m["mass_g"] for m in built.mass["parts"] if m["id"] == p.id and m["basis"] == "datasheet"), None)
            row = bought.setdefault((name, p.source, known), {"part": name, "qty": 0, "ids": [], "material": "purchased",
                                           "volume_cm3": None, "mass_g": known, "process": "Purchased",
                                           "source": p.source})
            row["qty"] += 1
            row["ids"].append(p.id)
    # what a made part's template needs bought with it (a motor mount's motor and screws, an enclosure lid's screws...):
    # on the line of the same purchase when the system has one
    from .template_parts import rows as template_rows

    for r in template_rows(built):
        have = bought.get((r["part"], r["source"], r["mass_g"]))
        if have is None:
            bought[(r["part"], r["source"], r["mass_g"])] = r
        else:
            have["qty"] += r["qty"]
            have["ids"] += r["ids"]
    rows = [r for g in made.values() for r, _, _ in g] + sorted(bought.values(), key=lambda r: (r["part"], r["source"] or "", r["mass_g"] or 0))
    for i, r in enumerate(rows, 1):
        r["item"] = i
    return rows


def _explode(built: Assembled) -> list[dict]:
    """Per solid, a direction and a distance for the exploded view: away from the middle of the
    assembly, screws along their own axis. A display aid; nothing is measured from it."""
    lo, hi = np.array(built.bbox["min"]), np.array(built.bbox["max"])
    mid, span = (lo + hi) / 2, float(np.linalg.norm(hi - lo))
    out = []
    for p in built.parts.values():
        for c in p.world:
            bb = c.shape.BoundingBox()
            v = np.array([bb.center.x, bb.center.y, bb.center.z]) - mid
            if p.id.startswith("screw_"):
                v = p.transform[:3, 2] * max(float(np.linalg.norm(v)), 1.0)  # head-ward
            n = float(np.linalg.norm(v))
            out.append({"component": c.name, "direction": (v / n).tolist() if n > 1e-9 else [0.0, 0.0, 1.0],
                        "distance": 0.35 * span * (n / (span / 2) if span else 0.0) + (0.15 * span if p.id.startswith("screw_") else 0.0)})
    return out


def _clean(x):
    """Floats to a billionth of a millimetre or gram. The digits after that are the processor's rounding (an Arm and an Intel
    machine differ in them), so a machine built on one would not be, to the letter, the same machine built on the other."""
    if isinstance(x, float):
        return round(x, 9) + 0.0      # + 0.0: never "-0.0"
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    return [_clean(v) for v in x] if isinstance(x, (list, tuple)) else x


def view(built: Assembled) -> dict:
    out = built.summary()
    out["mass"], out["mates"] = _clean(out["mass"]), _clean(out["mates"])
    diag = float(np.linalg.norm(np.array(built.bbox["size"])))
    comps = []
    spec = built.resolved.spec
    for p in built.parts.values():
        for k, c in enumerate(p.world):
            mesh = engine.tessellate(c.shape, diag, None, c.name, c.mesh_scale)
            mesh.pop("_P", None), mesh.pop("_I", None)
            mat = c.material or "pla"
            own = spec.part(p.id) if k == 0 and p.kind == "made" else None
            comps.append({"name": c.name, "part": p.id, "kind": p.kind, "material": mat,
                          "color": "#8a8f98" if c.reference else paint.hex_of(own, get_material(mat)["color"]),
                          "mesh": mesh} | ({"painted": True} if own and own.color and not c.reference else {}))
    out["components"] = comps
    out["bom"] = bom(built)
    out["explode"] = _clean(_explode(built))
    # how the system moves, if its duty says: groups of solids, each turning about a line. The
    # duty's checks pose the solids from this same data; the page only draws it.
    out["motion"] = (built.duty or {}).get("motion")
    # how it runs, derived from its motors, shafts and gears (motion.py): {motion, reason}. For the page's Run
    # button; what the solids meet on the way is tested on request only (POST /api/systems/motion)
    out["run"] = motion.plan(built)
    return out


# ------------------------------------------------------------------------------- worker jobs
def build_view(raw: Any, say: Any = None, request: str | None = None) -> dict:
    """`request`: the words the machine was designed for. The build is compared with them on the same solids (asked.py), as
    `asked`: asked later, the same answer costs a second build. That holds for a machine with a failing check too: it is the one a
    visitor is shown when every proposal failed, and the page asks at once."""
    t0 = time.monotonic()
    built = None if say else _reused(_checked(raw))   # only a colour is new: nothing is built again (see _reused)
    if built is None:
        built = _assemble(raw, say)
        if not say:
            _remember(built)
    t1 = time.monotonic()
    out = view(built)
    t2 = time.monotonic()
    if request:
        from . import asked
        try:
            out["asked"] = asked.answer(request, built)
        except Exception as e:  # noqa: BLE001  it is asked again on its own, and says there what went wrong
            log.warning("The comparison with the request failed: %s", type(e).__name__)
    if os.environ.get("FORGE_LOG_JOBS") == "1":      # in the worker process: where one build's seconds go
        print(f"build_view: built and checked {t1 - t0:.2f} s, page data {t2 - t1:.2f} s, compared with the request {time.monotonic() - t2:.2f} s", flush=True)
    return out


_BUILT: "OrderedDict[str, Assembled]" = OrderedDict()   # the last two builds of this process, by the spec they were built from, colours left out


def _key(res: Any) -> str:
    """A machine as text with every value written out, and without the colours of its parts: a colour is not built, measured or checked."""
    d = res.canonical()
    for p in d["parts"]:
        p.pop("color", None)
    return json.dumps(d, sort_keys=True, default=str)


def _remember(built: Assembled) -> None:
    key = _key(built.resolved)
    _BUILT[key] = built
    _BUILT.move_to_end(key)
    while len(_BUILT) > 2:
        _BUILT.popitem(last=False)


def _reused(spec: Any) -> Assembled | None:
    """The last build of this very machine, if only the colours of its parts differ from it: the solids, placement, checks and masses
    are the same, so what changes is the spec it carries, which is where the page, the files and the package read the colours.
    Only for the jobs that read the build and change nothing in it (the view); None for anything else."""
    from .graph import Resolved, resolve
    res = spec if isinstance(spec, Resolved) else resolve(spec)
    have = _BUILT.get(_key(res)) if res.ok else None
    if have is None or {p.id: p.color for p in have.resolved.spec.parts} == {p.id: p.color for p in res.spec.parts}:
        return None
    return dataclasses.replace(have, resolved=res)


def purchased_names(b: Assembled) -> dict[str, str]:
    """Each purchased part of a build (a bought catalogue part, a modelled part that is bought, or a screw FORGE chose) by
    its designation, as the BOM names it: what a caller keeps of a build to give the next edit as `previous`."""
    return {p.id: (bom_part_name(p.label) if p.kind == "made" else next((c.bom_name for c in p.components if c.bom_name), p.label))
            for p in b.parts.values() if p.kind != "made" or p.bought}


def purchased_from_bom(bom: list[dict]) -> dict[str, str]:
    """purchased_names, read from a build's BOM rows (what a page or a caller holds of a build): the rows whose process
    is Purchased, a bought modelled part included. What a template needs bought with a made part (template_parts) is
    no part of the system: its ids, which hold a "/", are left out."""
    return {i: r["part"] for r in bom if r.get("process") == "Purchased" for i in r["ids"] if "/" not in i}   # "box/lid1": a template's own


_REF = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
PAGE_LABEL = "before as your page showed it"


def clean_previous(previous: dict | None, known: set[str]) -> dict[str, str]:
    """What a client says it bought, kept only where it can be true: a part id of the old spec or the new build, written
    as FORGE writes ids, with a designation of printable text (no control or direction-changing characters, not empty)."""
    out: dict[str, str] = {}
    for ref, name in (previous or {}).items():
        if (isinstance(ref, str) and isinstance(name, str) and _REF.fullmatch(ref) and ref in known
                and name.strip() and name.isprintable() and len(name) <= 200):
            out[ref] = name
    return out


def purchased_diff(a: dict[str, str], b: dict[str, str], dropped: dict[str, list[str]] | None = None,
                   note: str | None = None) -> list[dict]:
    """The purchased parts (the screws FORGE chooses among them) whose designation differs between two builds, as rows of
    the change summary: the design picked them, no edit did, so no link of the spec says so. `dropped`: for a bought part
    that is made now, why its purchase no longer holds (its own row). `note` says where `a` came from, when it is not a build
    FORGE made itself."""
    rows = []
    for pid in dict.fromkeys([*a, *b]):
        if a.get(pid) == b.get(pid):
            continue
        why = (dropped or {}).get(pid)
        if pid in a and pid not in b and why:
            rows.append({"ref": pid, "before": a[pid], "after": "made, not bought",
                         "via": "the purchase option is lost: " + "; ".join(why) + (f" ({note})" if note else "")})
        else:
            rows.append({"ref": pid, "before": a.get(pid, "none"), "after": b.get(pid, "none"),
                         "via": "a purchased part: FORGE picks it from the dimensions" + (f" ({note})" if note else "")})
    return rows


def purchased_changes(old: dict[str, str], new: Assembled) -> list[dict]:
    """purchased_diff between the previous build's `old` (purchased_names) and the new build."""
    return purchased_diff(old, purchased_names(new), {p.id: p.bought_dropped for p in new.parts.values() if p.bought_dropped},
                          PAGE_LABEL)


def change_view(raw: Any, edits: list[dict], previous: dict[str, str] | None = None) -> dict:
    """Apply edits as one transaction (graph.apply_change). `previous`: the purchased parts of the build the edit starts
    from, id to designation (purchased_names), for the swapped-parts rows of the summary. Accepted: the new spec, what changed
    and the new build. Refused: the old spec, what would have changed, and the reasons."""
    checked = _checked(raw)

    def check(res: Any) -> tuple[list[str], Any]:
        if (same := _reused(res)) is not None:
            return [f"{c['title']}: {c['detail']}" for c in same.failing], same
        return check_for_change(res)

    ch = apply_change(checked, edits, check)
    refused = ch.result if not ch.ok and isinstance(ch.result, Assembled) else None
    changed = list(ch.changed)
    if ch.ok and isinstance(ch.result, Assembled):
        # the previous build is never rebuilt here (that doubled an edit's time, and which worker had it cached changed the
        # answer): the caller that holds it says what it bought. With no `previous` the summary has no purchased-part rows
        previous = clean_previous(previous, {p.id for p in checked.parts} | set(ch.result.parts))
        if previous:
            changed += purchased_changes(previous, ch.result)
        _remember(ch.result)
    return {"ok": ch.ok, "spec": ch.spec, "changed": changed, "errors": ch.errors,
            "build": view(ch.result) if ch.ok and ch.result is not None else None,
            # refused after building: the parts the failing checks of that build name, so the page can
            # show where on the unchanged model. Empty when the change didn't get as far as a build.
            "error_parts": list(dict.fromkeys(p for c in refused.failing for p in c.get("parts", [])))
                           if refused else []}


def export_file(raw: Any, what: str, fmt: str, part: str | None = None) -> tuple[bytes, dict, str]:
    """(bytes, read-back report, file name). what="assembly": the whole system as STEP.
    what="part": one made part as STL or STEP, in its own coordinates."""
    from . import export

    built = _assemble(raw)
    if what == "package":
        from . import package

        return package.build_package(built)
    if what == "assembly":
        if fmt != "step":
            raise engine.DesignError("The assembly is exported as STEP.")
        data, rep = export.assembly_step(built)
        return data, rep, export._safe(built.resolved.spec.name).lower() + "_assembly.step"
    if fmt not in ("stl", "step"):
        raise engine.DesignError(f"Unsupported format '{fmt}' for a part.")
    f = next((x for x in export.part_files(built, fmt, only=part)), None)
    if f is None:
        raise engine.DesignError(f"'{part}' is not a made part of this system.")
    return f["data"], f["report"], f["filename"]
