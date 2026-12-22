"""FORGE Systems as MCP tools: several parts designed as one machine (forge/systems/).

As in mcp.py, FORGE calls no model here. The assistant writes a SystemSpec or changes one; FORGE's
deterministic code builds it, measures it and checks it, through the same worker jobs as the Systems
page. Stateless: every tool takes the whole spec, or the id of an example. Each check goes back with
its status, basis, formula and assumptions, as the build made it.
"""
from __future__ import annotations

import asyncio
import re
import math
import os
import secrets
from typing import Any, get_args

from fastapi import Request
from pydantic import ValidationError

from .. import db
from ..systems import architect, store, strength
from ..systems import examples as ex
from ..systems.library import LIBRARY
from ..systems.spec import SystemSpec
from ..templates.custom import Feature
from ..worker import FEA_TIMEOUT_S, POOL
from . import systems as routes
from .common import check_spec_size
from .mcp_args import Refused, _bad, _number, _only, _public_base, _r

MAX_SYSTEMS = int(os.environ.get("FORGE_MCP_MAX_SYSTEMS", "200"))  # saved through MCP; past this many, old ones go
KEEP_DAYS = float(os.environ.get("FORGE_MCP_KEEP_DAYS", "60"))  # a link is kept at least this long (as in mcp.py)
MAX_RECENT_SYSTEMS = int(os.environ.get("FORGE_MCP_MAX_RECENT_SYSTEMS", "2000"))  # with this many inside KEEP_DAYS, saves are refused
OWNER = "mcp-"
MAX_EDITS = 20
_OPS = {op: m for m in get_args(get_args(Feature)[0]) for op in get_args(m.model_fields["op"].annotation)}   # "hole" → its model

INSTRUCTIONS = """Systems (several parts as one machine: a robot base, a gearbox, a gripper):
1. list_example_systems and list_hardware show what there is; describe_system_format says how to write a SystemSpec \
(parts, links between their dimensions, mates, joints, a duty). Start from an example when one is close.
2. build_system builds and checks the whole system. change_system changes dimensions, purchased parts or the duty as \
one transaction: everything linked follows and no gating check fails, or nothing changes and the reasons come back.
3. check_system_strength runs a finite-element analysis of one made part under the loads the system puts on it.
4. save_system returns a link to the system in 3D and a link to its build package. Give the user both.
Report only numbers a tool returned. Pass a check that says "warn" or "unknown" on as exactly that, with its reason: \
"unknown" means not checked, never that it is fine. Say what a check assumes when the user will rely on it. The \
checks are calculations and CAD measurements: nothing has been built or tested."""

_WHICH = {"spec": {"type": "object", "description": "The whole SystemSpec, as another systems tool returned it in `spec` or as "
                                                    "you wrote it from describe_system_format."},
          "example": {"type": "string", "description": "Instead of `spec`: the id of an example from list_example_systems."}}


def _tool(name: str, title: str, description: str, properties: dict | None = None, required: tuple = (),
          saves: bool = False) -> dict:
    return {"name": name, "title": title, "description": description,
            "inputSchema": {"type": "object", **({"required": list(required)} if required else {}),
                            "additionalProperties": False, "properties": properties or {}},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
            if saves else {"readOnlyHint": True}}


TOOLS: list[dict[str, Any]] = [
    _tool("list_example_systems", "List example systems",
          "The example systems FORGE has (several parts designed as one machine): id, name, parts and duty of each. With "
          "`example`, that one's complete SystemSpec, to read or to change.",
          {"example": {"type": "string", "description": "Optional: an example's id, to get its whole spec."}}),
    _tool("list_hardware", "List purchased hardware",
          "The purchased parts a system can use (motors, bearings), each with its fixed dimensions, the options you may set "
          "and the document the dimensions come from. Hardware that is not listed can't be used in a system."),
    _tool("describe_system_format", "Describe the SystemSpec format",
          "How to write a SystemSpec: its fields, the rules for links, mates and joints, every template with its parameters "
          "and interfaces, the hardware, and a small complete example. About 15,000 characters or more; read it once, before "
          "you write a system by hand. Changing an example with change_system does not need it."),
    _tool("build_system", "Build and check a system",
          "Build every part of a system with the CAD kernel, place them, cut the holes the joints ask for, pick the screws, and "
          "check the result. Returns the size, the mass, the parts list and every check with its status (pass, warn, fail, "
          "unknown), basis, detail, formula and assumptions. `all_pass` is true only when every check passes. A spec that "
          "can't be built is refused with the reasons. Usually takes seconds to a minute, longer when FORGE is busy. Nothing is saved.", _WHICH),
    _tool("change_system", "Change a system (one transaction)",
          "Apply edits to a system as one transaction. Every linked dimension follows, the system is rebuilt and every check "
          "runs again. Accepted: what you changed, what else changed and through which link, the new `spec` and its checks. "
          "Refused (a gating check would fail, or a part can't be built): the reasons, the parts involved, and nothing is changed. "
          "A failure that does not gate, such as a motor too weak for the load, is accepted with a `warning`. "
          "A system that already fails a gating check is repaired by edits that cure every such failure together, "
          "or by sending a corrected spec to build_system. Usually takes seconds to a minute, longer when FORGE is busy. Nothing is saved.",
          {**_WHICH, "edits": {"type": "array", "minItems": 1, "maxItems": MAX_EDITS,
                               "description": "Each edit is {part, param, value} for a dimension, {part, hardware} to swap a purchased "
                                              "part for another, or {part: 'duty', param, value} for the job it is checked against.",
                               "items": {"type": "object", "required": ["part"], "additionalProperties": False, "properties": {
                                   "part": {"type": "string", "description": "A part's id, or 'duty'."},
                                   "param": {"type": "string", "description": "The parameter to set, e.g. 'diameter'."},
                                   "value": {"type": ["number", "string", "boolean"], "description": "Its new value (mm for lengths)."},
                                   "hardware": {"type": "string", "description": "An id from list_hardware."}}}}}, ("edits",)),
    _tool("check_system_strength", "Check the strength of one part of a system (FEA)",
          "Run a linear-static finite-element analysis of one made part under the loads the system itself puts on it (weights, "
          "payload, ground reaction, gear tooth force), held where it is screwed down. Returns status pass, warn, fail or "
          "unknown, with the loads and where each comes from, the assumptions, the stress, the safety factor and the "
          "deflection. Loads that can't be derived give 'unknown' with the reason: that part is not checked. "
          "Takes seconds to minutes.",
          {**_WHICH, "part": {"type": "string", "description": "The id of a part FORGE models as a solid (made, or bought and modelled), e.g. 'bracket_l'."},
           "load_factor": {"type": "number", "minimum": 0.1, "maximum": 20,
                           "description": "Multiplies every static load, for handling and bumps: an assumption. Default 2."},
           "target_safety_factor": {"type": "number", "minimum": 0.1, "maximum": 50, "description": "Default 2."},
           "quality": {"type": "string", "enum": ["normal", "fine"], "description": "Mesh quality. Default 'normal'."},
           "up": {"type": "string", "description": "Only when nothing in the system says which way is up: an interface "
                                                   "(part.interface) whose z points away from the ground."}}, ("part",)),
    _tool("save_system", "Save a system and get its links",
          "Build the system, save it and return `view_url` (the system in 3D with its parts and checks; read-only, anyone with "
          "the link) and `package_url` (the build package: a zip with the assembly STEP, STL and STEP of each made part, drawing, "
          "parts list, assembly steps and validation report). A system with failing checks is saved too, and the page says "
          "so. Call this once, for the final design, and give the user both links.",
          {**_WHICH, "name": {"type": "string", "description": "A short name for the system."}}, saves=True),
]


# ----------------------------------------------------------------------------- arguments
def _examples() -> dict[str, dict]:
    return {e["id"]: e for e in routes.examples()["examples"]}


def _example(eid: Any) -> dict:
    got = _examples()
    eid = {"robot_base": "robot_chassis"}.get(eid, eid) if isinstance(eid, str) else eid      # the name the site shows
    if not isinstance(eid, str) or eid not in got:
        raise _bad(f"Unknown example {str(eid)[:60]!r}.", "Examples: " + ", ".join(got) + ".")
    return got[eid]["spec"]


def _unknown_keys(raw: Any, model: Any, where: str = "") -> list[str]:
    """Keys of the spec as it was sent that its validated model does not have. Pydantic drops them
    silently, so a misspelt `offset` would build a different machine without a word."""
    if isinstance(raw, list) and isinstance(model, list):
        return [x for i, (r, m) in enumerate(zip(raw, model)) for x in _unknown_keys(r, m, f"{where}[{i}]")]
    fields = getattr(type(model), "model_fields", None)
    if not isinstance(raw, dict) or fields is None:
        return []
    return [f"{where + ': ' if where else ''}unknown key '{str(k)[:60]}'. Keys here: {', '.join(fields)}."
            for k in raw if k not in fields] \
        + [x for k in raw if k in fields for x in _unknown_keys(raw[k], getattr(model, k), f"{where}.{k}" if where else k)]


def _unknown_feature_keys(m: SystemSpec) -> list[str]:
    """The same for features, which the spec keeps as they were sent."""
    return [f"parts[{i}].features[{k}]: unknown key '{str(key)[:60]}'. Keys here: {', '.join(_OPS[f['op']].model_fields)}."
            for i, p in enumerate(m.parts) for k, f in enumerate(p.features) if isinstance(f.get("op"), str) and f["op"] in _OPS
            for key in f if key not in _OPS[f["op"]].model_fields]


def _compact(m: SystemSpec) -> dict:
    """The spec without the fields that only repeat a default: what an assistant has to send back."""
    out = {"kind": m.kind, **m.model_dump(exclude_defaults=True)}
    for d, x in zip(out.get("mates", []), m.mates):
        d["kind"] = x.kind
    if m.duty is not None:
        out["duty"] = {"kind": m.duty.kind, **out["duty"]}
    return out


def _system(args: dict) -> SystemSpec:
    """The system an assistant means, checked before a CAD worker is used."""
    raw = args.get("spec")
    if (raw is None) == (args.get("example") is None):
        raise _bad("Give the system as `spec` (a SystemSpec) or as `example` (an id from list_example_systems): one of the two.")
    if raw is None:
        raw = _example(args["example"])
    if not isinstance(raw, dict):
        raise _bad("`spec` must be a SystemSpec object.", "describe_system_format says how to write one.")
    check_spec_size(raw)
    try:
        m = SystemSpec.model_validate(raw)
    except ValidationError as e:
        rows = []
        for x in e.errors()[:12]:
            loc = ".".join(str(v) for v in x["loc"])
            rows.append((f"{loc}: " if loc else "") + str(x["msg"]).removeprefix("Value error, "))
        raise _bad("This is not a valid SystemSpec.", *rows, "describe_system_format says how to write one.") from e
    unknown = _unknown_keys(raw, m) + _unknown_feature_keys(m)
    if unknown:
        raise _bad("The spec has keys FORGE does not know; it ignores none of them silently.", *unknown[:12])
    return m


def _edits(args: dict) -> list[dict]:
    edits = args.get("edits")
    if not isinstance(edits, list) or not 1 <= len(edits) <= MAX_EDITS:
        raise _bad(f"Give `edits`: a list of 1 to {MAX_EDITS} edits, e.g. "
                   '[{"part": "wheel_l", "param": "diameter", "value": 100}].')
    out = []
    for i, e in enumerate(edits):
        def bad(why: str):
            return _bad(f"edits[{i}]: {why}", "An edit is {part, param, value}, or {part, hardware} to swap a purchased part.")

        if not isinstance(e, dict) or not isinstance(e.get("part"), str):
            raise bad("it must be an object with the `part` it changes.")
        if set(e) == {"part", "hardware"} and isinstance(e["hardware"], str):
            out.append(dict(e))
        elif set(e) == {"part", "param", "value"} and isinstance(e["param"], str):
            v = e["value"]
            if not isinstance(v, (bool, int, float, str)) or (isinstance(v, float) and not math.isfinite(v)):
                raise bad("`value` must be a number, a string, or true or false.")
            out.append(dict(e))
        else:
            raise bad("it has " + ", ".join(map(repr, e)) + ".")
    return out


# ----------------------------------------------------------------------------- results
CHECK_KEYS = ("id", "title", "status", "basis", "detail", "formula", "assumptions", "parts")


def _check(c: dict) -> dict:
    """A check as the build made it; `gates` says whether change_system refuses a change that fails it."""
    return {k: c[k] for k in CHECK_KEYS if c.get(k) not in (None, [])} | {"gates": bool(c.get("gate", True))}


def _counts(checks: list[dict]) -> str:
    return ", ".join(f"{sum(c['status'] == k for c in checks)} {k}" for k in ("pass", "warn", "fail", "unknown"))


def _verdict(b: dict) -> dict:
    cs = b["checks"]
    return {"checks_summary": _counts(cs), "all_pass": all(c["status"] == "pass" for c in cs),
            "not_passed": [f"{c['title']}: {c['status']}" for c in cs if c["status"] != "pass"]}


def _measured(b: dict) -> dict:
    m = b["mass"]
    return {"size_mm": [_r(v) for v in b["bbox"]["size"]], "mass_g": _r(m["made_g"]),
            "mass_leaves_out": m["without_mass"], "mass_is": m["note"],
            "center_of_gravity_mm": [_r(v) + 0.0 for v in m["center_of_gravity"]] if m.get("center_of_gravity") else None,
            "how": "size: exact bounding box of the assembled solids"}


def _report(b: dict) -> dict:
    return {**_verdict(b), "measured": _measured(b),
            "parts_list": [{k: r[k] for k in ("item", "part", "qty", "ids", "material", "process", "mass_g", "source")
                            if r.get(k) is not None} for r in b["bom"]],
            "parts_list_note": ("mass_g is for one piece; a purchased part without it has no mass on record. A bought part FORGE models as a "
                                "solid has its mass measured from that solid (from its modelled solid), not from a datasheet."),
            "linked_values": {ref: {"value": _value(d["value"]), "follows": d["to"]} for ref, d in b["driven"].items()},
            "checks": [_check(c) for c in b["checks"]]}


def _value(v: Any) -> Any:
    return round(v, 4) if isinstance(v, float) else v  # a tooth count stays a whole number


def _changes(rows: list[dict]) -> dict:
    def row(c: dict) -> dict:
        return {"what": c["ref"], "before": _value(c["before"]), "after": _value(c["after"])}

    # a swapped purchased part brings its own fixed values: listed with the edit, since no link moved them
    return {"changed": [row(c) for c in rows if c["via"] is None],
            "also_changed": [{**row(c), "because_it_follows": c["via"]} for c in rows if c["via"] is not None]}


def _loads(g: dict) -> list[dict]:
    """The forces of one load group of a strength check, as magnitudes with where each comes from."""
    if "bearing" in g:  # a gearbox plate: a bearing's share of the tooth force, for each direction of the torque
        return [{"what": f"push of {g['bearing']} on its seat, {way}", "force_n": _r(math.hypot(*f)),
                 "from": f"{g['share'] * 100:.0f} % of the gear tooth force"} for way, f in g["force_n"].items()]
    return [{"what": f["what"], "force_n": _r(math.hypot(*f["force_n"])), "from": f["source"]} for f in g.get("forces", [])]


# ----------------------------------------------------------------------------- the tools
async def _list_example_systems(args: dict, request: Request) -> dict:
    _only(args, ("example",))
    if args.get("example") is not None:
        return {"ok": True, "example": args["example"], "spec": _compact(SystemSpec.model_validate(_example(args["example"])))}
    return {"ok": True, "examples": [
        {"id": e["id"], "name": e["name"], "duty": e["spec"].get("duty"),
         "parts": [{"id": p["id"], "name": p.get("name"), "is": p.get("template") or p.get("hardware"),
                    "kind": "purchased" if p.get("hardware") else "made"} for p in e["spec"]["parts"]]}
        for e in _examples().values()],
        "next": "build_system or change_system with `example` set to an id. Screws are added by the build."}


async def _list_hardware(args: dict, request: Request) -> dict:
    _only(args, ())
    return {"ok": True, "hardware": [i.to_json() for i in LIBRARY.values()],
            "note": "`props` are fixed by `source`: a system can read them in expressions, never set them. `options` can be set "
                    "in a part's params. Screws are not listed: FORGE picks them from ISO 4762 for each bolt joint."}


async def _describe_system_format(args: dict, request: Request) -> dict:
    _only(args, ())
    # the text the Systems Architect's model gets, from where the format starts (before it: how that model must reply)
    _, _, rules = architect.RULES.partition("SystemSpec:\n")
    return {"ok": True, "format": rules or architect.RULES, "catalogue": architect.catalogue(), "example": ex.motor_stand(),
            "notes": ["Send the SystemSpec object itself to build_system as `spec`. If the parts to make what the user wants are "
                      "not in the catalogue, tell the user so.",
                      "A `custom` part also takes `features`: describe_part_type('custom') lists them.",
                      "list_example_systems with an `example` id gives larger complete specs, including the gripper's duty."]}


async def _build_system(args: dict, request: Request) -> dict:
    _only(args, ("spec", "example"))
    m = _system(args)
    b = await POOL.run("system_build", m.model_dump())
    return {"ok": True, "name": m.name, **_report(b), "spec": _compact(m), "saved": False}


async def _change_system(args: dict, request: Request) -> dict:
    _only(args, ("spec", "example", "edits"))
    m, edits = _system(args), _edits(args)
    # the old system is built beside the change, on another worker, so the edit's time is not doubled; its purchased parts
    # (the screws FORGE picks) are compared with the new build's, whichever worker's cache holds what
    out, old = await asyncio.gather(POOL.run("system_change", m.model_dump(), edits), POOL.run("system_build", m.model_dump()),
                                    return_exceptions=True)
    if isinstance(out, BaseException):
        raise out
    if out["ok"] and not isinstance(old, BaseException):
        from ..systems import view as sview
        out["changed"] = [*out["changed"], *sview.purchased_diff(
            sview.purchased_from_bom(old["bom"]), sview.purchased_from_bom(out["build"]["bom"]),
            {q["id"]: q["bought_dropped"] for q in out["build"]["parts"] if q.get("bought_dropped")})]
    if not out["ok"]:
        would = _changes(out["changed"])
        # refused before a build (a dimension's limit): the reasons name the parts, as "skid_front: Height must be ..."
        named = [p.id for p in m.parts if any(re.search(rf"(?<![\w]){re.escape(p.id)}(?![\w])", e) for e in out["errors"])]
        raise Refused({"ok": False, "accepted": False, "error": "The change was refused and nothing was changed.",
                       "reasons": out["errors"], "parts_involved": out["error_parts"] or named,
                       **({"would_have_changed": would["changed"] + would["also_changed"]} if out["changed"] else {}),
                       "next": "The system you sent still stands. Try another value, or change the cause the reasons name in "
                               "the same call."})
    failing = [c["title"] for c in out["build"]["checks"] if c["status"] == "fail"]
    return {"ok": True, "accepted": True, **({"warning": f"The change was made, but the machine now fails: {', '.join(failing)}. "
                                              "Don't call it finished: change something else, or undo this."} if failing else {}),
            **_changes(out["changed"]), **_report(out["build"]),
            "spec": _compact(SystemSpec.model_validate(out["spec"])), "saved": False}


async def _check_system_strength(args: dict, request: Request) -> dict:
    _only(args, ("spec", "example", "part", "load_factor", "target_safety_factor", "quality", "up"))
    m, pid, up = _system(args), args.get("part"), args.get("up")
    sp = m.part(pid) if isinstance(pid, str) else None
    if sp is None or not sp.template:
        raise _bad(f"`part` must be the id of a part of this system that FORGE models as a solid (made, or bought and modelled), not {str(pid)[:60]!r}.",
                   "Parts with a modelled solid: " + ", ".join(p.id for p in m.parts if p.template) + ".")
    if up is not None and (not isinstance(up, str) or up.count(".") != 1):
        raise _bad("`up` is an interface written part.interface, e.g. 'deck.top'.")
    quality = args.get("quality") or "normal"
    if quality not in ("normal", "fine"):
        raise _bad("`quality` is 'normal' or 'fine'.")
    c = (await POOL.run("system_strength", m.model_dump(), pid, {
        "load_factor": _number(args, "load_factor", 0.1, 20, 2.0), "target_sf": _number(args, "target_safety_factor", 0.1, 50, 2.0),
        "quality": quality, "up": up, "field": False}, timeout=FEA_TIMEOUT_S))["check"]
    out = {"ok": True, "part": pid, "checked": c["status"] != "unknown",
           **{k: c[k] for k in ("title", "status", "basis", "detail", "formula", "assumptions", "notes", "supports") if c.get(k)}}
    if up is None and strength.NO_UP in c["detail"]:
        out["hint"] = "Give `up`: an interface (part.interface) whose z points away from the ground, e.g. 'base.top'."
    if c.get("loads"):
        out["loads"] = [x for g in c["loads"] for x in _loads(g)]
        out["loads_note"] = "force_n is a magnitude and already includes the load factor."
    r = c.get("results")
    if r:
        gov, gov_measure = strength.governing(r, c["status"])
        out["results"] = {"safety_factor_governing": None if gov is None else _r(gov), "governing_measure": gov_measure,
                          # `safety_factor` keeps its old meaning (the 99th percentile); it is not always the one the status rests on
                          "safety_factor": _r(r["safety_factor_p99"]), "safety_factor_p99": _r(r["safety_factor_p99"]),
                          "safety_factor_at_highest_point": _r(r["safety_factor"]),
                          "stress_p99_mpa": _r(r["p99_von_mises_mpa"]), "stress_peak_mpa": _r(r["max_von_mises_mpa"]),
                          "max_deflection_mm": _r(r["max_displacement_mm"], 3), "strength_mpa": r["strength_mpa"],
                          "strength_kind": r["strength_kind"], "material": r["material"], "load_factor": r["load_factor"],
                          "target_safety_factor": r["target_sf"], "equilibrium_error": float(f"{r['equilibrium_error']:.1e}"),
                          "mesh": f"{r['mesh']['elements']:,} {r['mesh']['element']}s, {r['mesh']['size_mm']:.1f} mm, quality '{quality}'"}
    return out


def _room() -> None:
    """Refuse a save the server has no room for. A recent link is never dropped to make some."""
    store.prune(OWNER, MAX_SYSTEMS, KEEP_DAYS)
    try:
        db.require_room()
    except db.StorageFull as e:
        raise _bad(str(e)) from e
    if store.count_prefix(OWNER) >= MAX_RECENT_SYSTEMS:
        raise _bad("This server's space for systems saved by assistants is full, so nothing was saved. build_system still works.")


async def _save_system(args: dict, request: Request) -> dict:
    _only(args, ("spec", "example", "name"))
    m, name = _system(args), args.get("name")
    if name is not None:
        if not isinstance(name, str) or not name.strip():
            raise _bad("`name` must be a short text.")
        m = m.model_copy(update={"name": name.strip()[:120]})
    _room()      # before CAD time is spent
    b = await POOL.run("system_build", m.model_dump())
    _room()      # and as it is now
    owner = OWNER + secrets.token_hex(8)  # a space of its own: no browser workspace lists it
    s = store.create(owner, b, "Saved by an assistant through FORGE's MCP tools")
    token = store.share(s["id"], owner)
    base = _public_base(request)
    return {"ok": True, "saved": True, "name": m.name, "view_url": f"{base}/systems?share={token}",
            "package_url": f"{base}/api/systems/share/{token}/package.zip", "measured": _measured(b), **_verdict(b),
            "note": "Anyone with the link can see this system in 3D with its checks; it is read-only.",
            "package_note": "The zip is built when the link is opened (seconds to a minute). Its CAD files and PDFs are read back "
                            "first; a package that fails is refused, not sent. Its validation report repeats every check, "
                            "warnings included. Strength checks are not in it: check_system_strength runs them one part at a time."}


FUNCS = {"list_example_systems": _list_example_systems, "list_hardware": _list_hardware,
         "describe_system_format": _describe_system_format, "build_system": _build_system, "change_system": _change_system,
         "check_system_strength": _check_system_strength, "save_system": _save_system}
