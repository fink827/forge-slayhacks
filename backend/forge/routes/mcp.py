"""FORGE as tools for an AI assistant, over the Model Context Protocol (MCP).

The assistant's model runs in the user's own client (Claude Code, the Claude apps, any MCP
client): FORGE holds no key and calls no model here. What it offers are its engineering functions
as tools (the parametric CAD kernel, the measurements, the checks, the finite-element analysis
and the design review), so every number the assistant reports comes from a tool result, measured
or computed by the same code the app uses. Nothing in this module is AI.

Transport: Streamable HTTP, stateless. One JSON-RPC message per POST, answered with JSON; there
are no sessions and no server-initiated stream (GET answers 405, as the specification allows).
A browser page on another site can't use it: a request that carries an `Origin` is only served
when that origin is this deployment's own (the DNS-rebinding rule of the specification).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import secrets
import time
import uuid
from collections import OrderedDict
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from .. import ai, db, fea
from .. import requirements as reqs
from ..engine import DesignError
from ..materials import MATERIALS
from ..requirements import measured as _measured, strength_setup
from ..spec import resolve, spec_hash
from ..templates import TEMPLATES
from ..templates.base import Template
from ..worker import FEA_TIMEOUT_S, POOL, POOL_LONG, TIMEOUT_S, CadTimeout
from . import generative as gen
from . import mcp_systems as systems
from .common import _build, _slug, _validate_spec
from .mcp_args import Refused, _bad, _number, _only, _public_base, _r
from .requirements import _valid

log = logging.getLogger("forge.api")
router = APIRouter()

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
FALLBACK_PROTOCOL = "2025-06-18"  # answered when a client asks for a revision this server doesn't know
SERVER_INFO = {"name": "forge", "title": "FORGE", "version": "1.0.0"}
MAX_DESIGNS = int(os.environ.get("FORGE_MCP_MAX_DESIGNS", "500"))  # saved through MCP; past this many, old ones go
KEEP_DAYS = float(os.environ.get("FORGE_MCP_KEEP_DAYS", "60"))  # a link is kept at least this long
MAX_RECENT_DESIGNS = int(os.environ.get("FORGE_MCP_MAX_RECENT", "5000"))  # with this many inside KEEP_DAYS, saves are refused
G = 9.80665

PART_INSTRUCTIONS = """FORGE builds real parametric CAD parts (OpenCascade B-rep solids) and checks them with \
engineering code. Use it to design a mechanical part from a description.

How to work:
1. list_part_types, then describe_part_type for the one that fits: it lists the parameters and their limits.
2. build_part with the parameters that differ from the defaults. It returns the full spec, the measured size, \
volume and mass, the engineering checks (pass / warn / fail) and the fixes FORGE can apply.
3. If the part has to carry a load, check_strength runs a finite-element analysis. Change a dimension with \
build_part and check again until the safety factor is what the user needs (2 or more is a common target).
4. fix_warnings applies the fixes that need no decision and checks the rebuilt part again. A fix marked \
needs_decision changes how the part fits other parts: ask the user, or decide and say that you did.
5. save_design returns a link where the user sees the part in 3D and downloads STEP and STL files. Give the \
user that link.

More tools:
- check_requirements grades a design against a list of requirements (mass, size, load and safety factor, checks, \
parameter ranges). Use it to check your own work before you save: it is the same grading FORGE applies to a brief.
- size_for_load finds the lightest value of a part's sizing dimension that still holds a load at a target safety \
factor (minutes). compare_designs shows what changed between two designs and what that did to the numbers.
- start_generative and generative_status run generative design (topology optimisation, several minutes): the \
result is a verified triangle mesh with STL, 3MF and STEP links, not an editable parametric part.
- check_assembly reads the mates and overlaps of an assembly; flat_pattern gives a sheet-metal part's blank and bend \
numbers; natural_frequencies runs a modal analysis.

Rules:
- Lengths are millimetres, masses grams, forces newtons.
- Report only numbers a tool returned, and say what the tool says about them (exact, measured, estimate). \
Never guess a mass, a safety factor or whether something fits.
- When build_part refuses a design, its reasons say what to change. When no part type fits the request, say \
so; `custom` covers blocks, cylinders and turned parts with holes, pockets, bosses, threads, raised or cut block text, lofts and sweeps.
- These tools are deterministic engineering code (a CAD kernel, measurements, FEA), not AI. Strength results \
are linear-static for an isotropic material; printed parts are weaker across their layers."""
INSTRUCTIONS = PART_INSTRUCTIONS + "\n\n" + systems.INSTRUCTIONS

_SPEC_ARG = {"type": "object",
             "description": "The design, exactly as build_part returned it in `spec` (template, params, material, name, features)."}

TOOLS: list[dict[str, Any]] = [
    {"name": "list_part_types", "title": "List part types",
     "description": "The kinds of part FORGE can build (wheel, bracket, enclosure, gears, pulleys, threaded "
                    "fasteners, hinge, snap-fit, sheet metal, a motor-mount assembly, a feature-based custom "
                    "part, …) and the materials it knows. Start here.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True}},
    {"name": "describe_part_type", "title": "Describe a part type",
     "description": "Every parameter of one part type: name, unit, allowed range, default and what it means; for "
                    "`custom`, also the feature operations (holes, pockets, bosses, threads, revolves, lofts, sweeps, text).",
     "inputSchema": {"type": "object", "required": ["part_type"], "additionalProperties": False,
                     "properties": {"part_type": {"type": "string", "description": "An id from list_part_types, e.g. 'bracket'."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "build_part", "title": "Build and measure a part",
     "description": "Build a part with FORGE's CAD kernel and measure it. Give the part type and only the "
                    "parameters that differ from its defaults (or pass back a `spec` with changes in `params`). "
                    "Returns the full spec, the exact size and volume, the mass, the engineering checks and the "
                    "fixes FORGE can apply. A design that breaks a rule is refused with the reasons. Nothing is saved.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "part_type": {"type": "string", "description": "An id from list_part_types. Not needed when `spec` is given."},
         "params": {"type": "object", "description": "Parameter values in millimetres (names from describe_part_type). "
                                                      "Parameters you leave out keep their default, or their value in `spec`."},
         "material": {"type": "string", "description": "A material id from list_part_types, e.g. 'petg'. Default: the part type's own."},
         "name": {"type": "string", "description": "A short name for the design."},
         "features": {"type": "array", "items": {"type": "object"},
                      "description": "Only for part type 'custom': the complete ordered list of feature operations."},
         "spec": {"type": "object", "description": "A spec returned earlier by build_part, to change: `params` and the other "
                                                    "arguments given here replace its values."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "check_strength", "title": "Check strength under a load (FEA)",
     "description": "Run a linear-static finite-element analysis of the design under a load, on supports FORGE "
                    "suggests for that part type (the result says how it is held and where the load acts). Returns "
                    "the safety factor against the material's strength, the stress and the deflection. Usually "
                    "takes seconds to a minute, longer when FORGE is busy.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "load_kg": {"type": "number", "description": "The load as a mass in kilograms (converted with g = 9.80665 m/s²)."},
         "force_n": {"type": "number", "description": "The load as a force in newtons. Give this or load_kg."},
         "quality": {"type": "string", "enum": ["normal", "fine"],
                     "description": "Mesh quality; 'fine' is slower and is the one to quote as the final answer. Default 'normal'."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "fix_warnings", "title": "Fix check warnings (design review)",
     "description": "Apply FORGE's fixes for the checks that warn or fail, rebuild the part and run every check "
                    "again. A fix is kept only if its check passes on the rebuilt part and no other check got "
                    "worse. Without `check_id`: every fix that needs no decision. With `check_id` (and `option`): "
                    "that one fix, including one marked needs_decision. Returns the new spec and each check before → after.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "check_id": {"type": "string", "description": "A check id from build_part's `fixes`, to apply just that fix."},
         "option": {"type": "integer", "minimum": 0, "description": "Which of that check's fixes (0 = the first). Default 0."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "save_design", "title": "Save the design and get a link",
     "description": "Save the design and return a link: the page shows the part in 3D with its measurements and "
                    "offers verified STEP and STL downloads. Read-only for whoever opens it. Call this once, for "
                    "the final design, and give the user the link. With `requirements`, the page also shows them and "
                    "whether this design meets each one, graded as check_requirements does (a minute or more with "
                    "a load). The design is saved whether or not it meets them.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG, "name": {"type": "string", "description": "A short name for the design."},
         "requirements": {"type": "object", "description": "Optional: what the design must meet, as in check_requirements."}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}},
    {"name": "check_requirements", "title": "Check a design against requirements",
     "description": "Grade a design against a list of requirements with FORGE's own measurements, and say for each one "
                    "what was wanted, what was measured, whether it passed and how the number was obtained. Every key "
                    "of `requirements` is optional: part_type, material, max_mass_g, min_mass_g, max_size_mm and "
                    "min_size_mm ([3] mm, compared largest-first so orientation doesn't matter), load ({load_kg or "
                    "force_n, min_safety_factor, max_deflection_mm}: FEA on the fine mesh with the supports "
                    "check_strength uses), no_failed_checks, no_warnings, checks_pass (check ids from build_part), "
                    "params and derived (name → {min, max} or {equals}; derived names as build_part's "
                    "measured.derived shows them). An unknown key, a wrong type or an unknown check id is refused "
                    "with the reason, never ignored. Takes seconds; a minute or more with a load.",
     "inputSchema": {"type": "object", "required": ["spec", "requirements"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "requirements": {"type": "object", "description": "What the design must meet, e.g. {\"max_mass_g\": 15, "
                                                           "\"load\": {\"load_kg\": 8, \"min_safety_factor\": 2}}."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "size_for_load", "title": "Size a part for a load",
     "description": "Find the lightest value of one sizing dimension (a bracket's or plate's thickness, a housing's or "
                    "enclosure's wall, a custom box's height) that still reaches a target safety factor under a load, at "
                    "its hot spot too, on the supports check_strength uses: the app's Size-for-load optimiser. Returns the new spec, the "
                    "value before → after and the safety factor and mass of each. Runs many finite-element analyses: "
                    "typically one to a few minutes (limit 8 minutes). Nothing is saved.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "load_kg": {"type": "number", "description": "The load as a mass in kilograms."},
         "force_n": {"type": "number", "description": "The load as a force in newtons. Give this or load_kg."},
         "target_safety_factor": {"type": "number", "minimum": 1, "maximum": 20, "description": "Default 2."},
         "max_deflection_mm": {"type": "number", "description": "Optional: the largest deflection allowed."},
         "param": {"type": "string", "description": "Optional: the parameter to size. Default: the part type's own."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "start_generative", "title": "Start generative design (topology optimisation)",
     "description": "Start a generative-design run: FORGE removes material from the part where the load doesn't need "
                    "it, down to a mass target, on the supports check_strength uses, then rebuilds the surface and "
                    "checks it with an independent FEA. Returns a job_id at once; call generative_status until it is "
                    "done. Limits: the result is a triangle mesh (STL, 3MF, and a faceted STEP), not an editable "
                    "parametric part; one run at a time per caller and " + str(gen.MAX_GLOBAL) + " on the whole "
                    "server; each run is stopped after " + f"{gen.TIMEOUT_S / 60:.0f}" + " minutes. Resolutions "
                    "offered on this server: " + ", ".join(gen.RESOLUTIONS) + " (draft is quickest and coarsest; "
                    "GET /api/health → host says the measured times). Not for threaded parts.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "load_kg": {"type": "number", "description": "The load as a mass in kilograms."},
         "force_n": {"type": "number", "description": "The load as a force in newtons. Give this or load_kg."},
         "target_fraction": {"type": "number", "minimum": 0.05, "maximum": 0.95,
                             "description": "Mass target as a fraction of the part's mass. Default 0.5."},
         "target_mass_g": {"type": "number", "description": "Mass target in grams (instead of target_fraction)."},
         "resolution": {"type": "string", "enum": list(gen.RESOLUTIONS),
                        "description": "Default: 'fast' where offered."},
         "min_member_mm": {"type": "number", "minimum": 0.8, "maximum": 100,
                           "description": "Thinnest strut the result may have. Default 2."},
         "print_direction": {"type": "string", "enum": ["+x", "-x", "+y", "-y", "+z", "-z"],
                             "description": "Optional: design it to print along this axis without supports."},
         "symmetry": {"type": "string", "enum": ["x", "y", "z"], "description": "Optional: mirror symmetry plane."},
         "target_safety_factor": {"type": "number", "minimum": 1, "maximum": 50,
                                  "description": "Optional: aim for this safety factor (limits stress, not just stiffness)."}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}},
    {"name": "generative_status", "title": "Generative design progress or result",
     "description": "The state of a run start_generative began: its phase and iteration while it runs; when done, the "
                    "mass saved, the independently verified safety factor and deflection, the mesh checks, the "
                    "limits that apply, and STL / 3MF / STEP download links. Results are kept for the last "
                    + str(gen.MAX_SAVED) + " runs.",
     "inputSchema": {"type": "object", "required": ["job_id"], "additionalProperties": False, "properties": {
         "job_id": {"type": "string", "description": "The id start_generative returned."}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "check_assembly", "title": "Check an assembly's mates and overlaps",
     "description": "For an assembly part type (a motor mount, gear pair, belt drive, hinge, bolt with nut, …): every "
                    "part, every declared mate measured on the built solids (fits, contacts, alignment: expected vs "
                    "measured) and every pair of parts checked for overlap, with the overlap volume. Refused for a "
                    "single part.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {"spec": _SPEC_ARG}},
     "annotations": {"readOnlyHint": True}},
    {"name": "flat_pattern", "title": "Sheet-metal flat pattern",
     "description": "For a sheet-metal part: the flat blank before bending (length × width), bend allowance, bend "
                    "deduction, outside setback, the bend lines and hole centres on the blank and the cut length, "
                    "computed in closed form from the parameters. Refused for a part that isn't sheet metal.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {"spec": _SPEC_ARG}},
     "annotations": {"readOnlyHint": True}},
    {"name": "compare_designs", "title": "Compare two designs",
     "description": "Build two designs and list what differs: the parameters, the measured size, mass, volume, area "
                    "and thinnest wall (b − a and percent), the derived values and the checks whose status changed.",
     "inputSchema": {"type": "object", "required": ["spec_a", "spec_b"], "additionalProperties": False, "properties": {
         "spec_a": _SPEC_ARG, "spec_b": _SPEC_ARG}},
     "annotations": {"readOnlyHint": True}},
    {"name": "natural_frequencies", "title": "Natural frequencies (modal analysis)",
     "description": "The part's lowest natural frequencies and how each mode moves, by finite-element modal analysis, "
                    "either held on the supports check_strength uses or free in space. Use it when a part must stay "
                    "clear of a vibration (a motor's speed, a fan). Usually takes seconds to a minute, longer when FORGE is busy.",
     "inputSchema": {"type": "object", "required": ["spec"], "additionalProperties": False, "properties": {
         "spec": _SPEC_ARG,
         "held": {"type": "string", "enum": ["suggested", "free"], "description": "Default 'suggested'."},
         "modes": {"type": "integer", "minimum": 1, "maximum": 12, "description": "How many modes. Default 4."}}},
     "annotations": {"readOnlyHint": True}},
    *systems.TOOLS,  # several parts as one machine
]


# ----------------------------------------------------------------------------- helpers
def _spec_from(args: dict) -> dict:
    """The spec an assistant means: a part type with the parameters that differ from the defaults,
    or a spec returned earlier with changes on top. Validated like every spec the app accepts."""
    base = args.get("spec")
    if base is not None and not isinstance(base, dict):
        raise _bad("`spec` must be the object build_part returned.")
    base = base or {}
    # A spec names its part type in `template`. Models that rebuild a spec by hand often write
    # `part_type` there instead (the name build_part's own argument has); it means the same.
    base_tid = base.get("template") or base.get("part_type")
    tid = args.get("part_type") or base_tid
    if not tid and base:
        raise _bad("The `spec` you sent has no `template` (its part type).",
                   "Send the spec exactly as build_part returned it: it has `template`, `params`, `material`, `name` and `features`.",
                   "Or add `part_type` beside it. Call list_part_types to see the part types.")
    if not tid:
        raise _bad("Say which part type to build.", "Call list_part_types to see them.")
    if not isinstance(tid, str):
        raise _bad("`part_type` must be a part type's id (a string).", "Part types: " + ", ".join(TEMPLATES))
    if tid not in TEMPLATES:
        raise _bad(f"Unknown part type '{tid}'.", "Part types: " + ", ".join(TEMPLATES))
    params, feats = args.get("params"), args.get("features")
    if params is not None and not isinstance(params, dict):
        raise _bad("`params` must be an object of parameter names and values.")
    if feats is not None and not isinstance(feats, list):
        raise _bad("`features` must be a list of feature operations.")
    same = base_tid == tid
    spec = {"template": tid,
            "params": {**(base.get("params") or {} if same else {}), **(params or {})},
            "material": args.get("material") or (base.get("material") if same else None) or TEMPLATES[tid].default_material,
            "name": str(args.get("name") or (base.get("name") if same else None) or TEMPLATES[tid].name)[:120],
            "features": feats if feats is not None else (base.get("features") or [] if same else [])}
    try:
        return _validate_spec(spec)
    except DesignError as e:
        raise DesignError(str(e), [*e.errors, f"describe_part_type('{tid}') lists its parameters and their ranges."]) from e


def _force(args: dict) -> float:
    """The load in newtons, from `load_kg` or `force_n`."""
    kg, n = args.get("load_kg"), args.get("force_n")
    for v in (kg, n):
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise _bad("The load must be a number: `load_kg` or `force_n`.")
    try:
        force = float(n) if n is not None else float(kg) * G if kg is not None else 0.0
    except OverflowError:  # an integer too large for a float
        force = math.inf
    if not 0 < force <= 1e6:
        raise _bad("Give the load as `load_kg` or `force_n`: a positive number (at most 1,000,000 N).")
    return force


def _need_spec(args: dict) -> dict:
    if not isinstance(args.get("spec"), dict):
        raise _bad("Give the design as `spec`: the object build_part returned.")
    return _spec_from({"spec": args["spec"]})


def _checks(b: dict) -> tuple[list[dict], str]:
    cs = b["analysis"]["checks"]
    n = {k: sum(1 for c in cs if c["status"] == k) for k in ("pass", "warn", "fail")}
    return ([{"id": c["id"], "status": c["status"], "title": c["title"], "detail": c["detail"]} for c in cs],
            f"{n['pass']} pass, {n['warn']} warn, {n['fail']} fail")


def _fixes(review: dict | None) -> list[dict]:
    out = []
    for it in (review or {}).get("items", []):
        opts = it.get("options") or []
        row: dict[str, Any] = {"check_id": it["id"], "title": it["title"], "status": it["status"]}
        if opts:
            row["fixes"] = [{"option": k, "change": o["text"], "why": o.get("why", ""),
                             **({"needs_decision": True} if o.get("ask") else {})} for k, o in enumerate(opts[:3])]
        else:
            row["no_automatic_fix"] = it.get("reason") or "no single dimension cures this check"
        out.append(row)
    return out


def _origin_ok(request: Request) -> bool:
    """Requests from MCP clients carry no Origin. One that does comes from a web page: it is served
    only from this deployment's own pages, or between localhost addresses on a developer's machine."""
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return origin is None
    allowed = {o.strip().rstrip("/") for o in os.environ.get(
        "FORGE_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()}
    if origin.rstrip("/") in allowed:
        return True
    local = {"localhost", "127.0.0.1", "::1"}
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    return (urlsplit(origin).hostname or "") in local and host in local


def _prune() -> None:
    db.prune_mcp(MAX_DESIGNS, KEEP_DAYS)


def _room() -> None:
    """Refuse a save the server has no room for, before anything is built."""
    _prune()
    try:
        db.require_room()
    except db.StorageFull as e:
        raise _bad(str(e)) from e
    if db.count_mcp() >= MAX_RECENT_DESIGNS:
        raise _bad("This server's space for designs saved by assistants is full, so nothing was saved. build_part still works.")


# ----------------------------------------------------------------------------- the tools
async def _list_part_types(args: dict, request: Request) -> dict:
    return {"part_types": [{"id": t.id, "name": t.name, "category": t.category, "description": t.description}
                           for t in TEMPLATES.values()],
            "materials": [{"id": k, "name": v["name"], "density_g_cm3": v["density"], "process": v["process"],
                           "tensile_mpa": v["tensile_mpa"], "note": v["note"]} for k, v in MATERIALS.items()],
            "units": "millimetres, grams, newtons"}


async def _describe_part_type(args: dict, request: Request) -> dict:
    tid = args.get("part_type")
    if tid is None:
        raise _bad("Say which part type to describe, as `part_type`.", "Part types: " + ", ".join(TEMPLATES))
    if not isinstance(tid, str) or tid not in TEMPLATES:
        raise _bad(f"Unknown part type {str(tid)[:60]!r}.", "Part types: " + ", ".join(TEMPLATES))
    t = TEMPLATES[tid]
    params = []
    for p in t.params:
        row: dict[str, Any] = {"name": p.name, "label": p.label, "type": p.kind, "default": p.default}
        if p.unit:
            row["unit"] = p.unit
        if p.kind in ("float", "int"):
            row["min"], row["max"] = p.min, p.max
        if p.options:
            row["options"] = list(p.options)
        if p.description:
            row["description"] = p.description
        params.append(row)
    out: dict[str, Any] = {"id": t.id, "name": t.name, "description": t.description, "default_material": t.default_material,
                           "example_request": t.example_prompt, "parameters": params}
    if getattr(t, "supports_features", False):
        out["features"] = _feature_text()
    return out


def _feature_text() -> str:
    """The feature operations of the custom part, in the words the app's own interpreter prompt uses."""
    text = ai.catalog_text()
    return text.split("- features (only for `custom`): ", 1)[1].split("\n\n", 1)[0] if "- features (only for `custom`): " in text else ""


async def _build_part(args: dict, request: Request) -> dict:
    spec = _spec_from(args)
    b = await _build(spec)
    checks, summary = _checks(b)
    return {"ok": True, "spec": b["spec"], "measured": _measured(b), "checks_summary": summary, "checks": checks,
            "fixes": _fixes(b.get("review")), "saved": False}


_REACHES = ("the lowest load at which the stress reaches the strength away from the supports and sharp corners, on "
            "every way from a loaded area to the supports, or in 1 % of the whole part; `reaches_strength_where` says "
            "which. It can be less than load × safety factor, which is a 99th percentile")


async def _check_strength(args: dict, request: Request) -> dict:
    spec = _need_spec(args)
    force = _force(args)
    quality = args.get("quality") or "normal"
    if quality not in ("normal", "fine"):
        raise _bad("`quality` is 'normal' or 'fine'.")
    g = await POOL.run("fea_suggest", spec)
    res = await POOL.run("fea", spec, strength_setup(g, force, quality), timeout=FEA_TIMEOUT_S)
    r, mat, mesh = res["results"], res["material"], res["mesh"]
    sf = float(r["safety_factor_p99"])
    gov = res["verdict"]
    return {"ok": True, "load": f"{force:.1f} N (≈ {force / G:.2f} kg)", "how_it_is_held": g["description"],
            "component": res["component"], "safety_factor": _r(sf), "verdict": gov["text"],
            "safety_factor_is": f"{mat['strength_kind']} strength of {mat['name']} ({mat['strength_mpa']:g} MPa) ÷ the "
                                "99th-percentile von Mises stress; 2 or more counts as 'with margin' unless a hot spot away from the supports "
                                "and sharp corners is under 1.2, and under 1.2 as 'likely to fail'",
            "stress_p99_mpa": _r(r["p99_von_mises_mpa"]), "stress_peak_mpa": _r(r["max_von_mises_mpa"], 1),
            "max_deflection_mm": _r(r["max_displacement_mm"], 3),
            "safety_factor_at_highest_point": _r(r["safety_factor"]),
            **({"verdict_reason": gov["reason"]} if gov["reason"] else {}),
            "reaches_strength_at_n": _r(force * gov["load_factor"], 1), "reaches_strength_where": gov["load_is"],
            "reaches_strength_is": _REACHES,
            "mesh": f"{mesh['elements']:,} {mesh['element']}s, {mesh['size_mm']:.1f} mm, quality '{quality}'",
            "equilibrium_error": float(f"{float(r['equilibrium_error']):.1e}"),
            "notes": res.get("notes", [])}


async def _fix_warnings(args: dict, request: Request) -> dict:
    from .. import review

    spec = _need_spec(args)
    cid, option = args.get("check_id"), args.get("option")
    if cid is not None and not isinstance(cid, str):
        raise _bad("`check_id` is a check id from build_part's `fixes`.")
    if option is not None and (isinstance(option, bool) or not isinstance(option, int) or option < 0):
        raise _bad("`option` is 0 or a positive whole number.")
    ids, opt = ([cid], int(option or 0)) if cid else (None, None)
    out = await POOL.run("review_fix", spec, ids, opt, None, None, timeout=max(TIMEOUT_S, 120))
    b = out["build"]
    checks, summary = _checks(b)
    return {"ok": True, "changed": bool(out["applied"]), "summary": review.describe(out), "spec": out["spec"],
            "applied": [f"{s['text']} ({s['title']})" for s in out["steps"]],
            "tried_and_not_kept": [f"{x.get('text', '')} ({x.get('title', '')}): {x.get('detail', '')}" for x in out["rejected"]],
            "before_after": [{"check": x["title"], "before": (x["before"] or {}).get("status", "none"),
                              "after": (x["after"] or {}).get("status", "none"), "outcome": x["outcome"]} for x in out["table"]],
            "measured": _measured(b), "checks_summary": summary, "fixes_left": _fixes(out.get("remaining")), "saved": False}


async def _save_design(args: dict, request: Request) -> dict:
    _room()
    spec = _need_spec(args)
    if args.get("name"):
        spec = _spec_from({"spec": spec, "name": args["name"]})
    req = graded = None
    if args.get("requirements") is not None:
        if not isinstance(args["requirements"], dict):
            raise _bad("`requirements` is an object of what the design must meet (see check_requirements).")
        req = _valid(args["requirements"], spec)  # refused here, before anything is built or saved
        graded = await POOL.run("requirements", spec, req, timeout=max(TIMEOUT_S, 240))
    b = await _build(spec)
    project = db.create_project(b["spec"]["name"], "mcp-" + secrets.token_hex(8))  # a space of its own: listed nowhere
    version = db.add_version(project["id"], b["spec"], db.summary_from_build(b),
                             "Saved by an assistant through FORGE's MCP tools", "mcp", None)
    if graded and req.get("load"):
        rows = json.loads(json.dumps([r for r in graded["results"] if r["requirement"].startswith("load.")], default=float))
        db.add_load_check(project["id"], version["id"], spec_hash(graded["spec"]), req["load"],
                          {"rows": rows, "strength": graded.get("strength")})
    share = db.create_share(project["id"], version["id"], req)
    _prune()
    m = _measured(b)
    base, token = _public_base(request), share["token"]
    fname = quote(_slug(b["spec"]["name"]))
    return {"ok": True, "saved": True, "view_url": f"{base}/s/{token}", "name": b["spec"]["name"],
            "measured": {k: m[k] for k in ("size_mm", "volume_cm3", "mass_g", "material")},
            "checks_summary": _checks(b)[1],
            **({"requirements": {k: graded[k] for k in ("passed", "met", "total", "results")}} if graded else {}),
            "note": "Anyone with the link can view this design in 3D and download STEP and STL files from the page; "
                    "it is read-only, and it is this exact version.",
            "downloads": {fmt: f"{base}/api/share/{token}/{fname}.{fmt}" for fmt in ("step", "stl", "3mf", "usdz")},
            "downloads_note": "Direct file links for the same version. Each file is built when it is opened and checked "
                              "before it is sent (re-read, watertight where it is a mesh, volume against the exact solid); "
                              "a file that fails its check is refused, not sent. USDZ opens in AR on an iPhone or iPad."}


# ----------------------------------------------------------------------------- the newer tools
async def _check_requirements(args: dict, request: Request) -> dict:
    _only(args, ("spec", "requirements"))
    spec = _need_spec(args)
    if "requirements" not in args:
        raise _bad("Give `requirements`: an object of what the design must meet (see this tool's description).")
    reqs.check_static(spec, args["requirements"])  # refused here, before a CAD worker is used
    out = await POOL.run("requirements", spec, args["requirements"], timeout=max(TIMEOUT_S, 240))
    return {**out, "graded_by": "FORGE's deterministic code (CAD kernel, measurements, FEA): not a model's opinion"}


async def _size_for_load(args: dict, request: Request) -> dict:
    _only(args, ("spec", "load_kg", "force_n", "target_safety_factor", "max_deflection_mm", "param"))
    spec = _need_spec(args)
    force = _force(args)
    sf = _number(args, "target_safety_factor", 1, 20, 2.0)
    dmax = _number(args, "max_deflection_mm", 1e-3, 1000)
    param = args.get("param")
    if param is not None and (not isinstance(param, str) or not param or len(param) > 40):
        raise _bad("`param` is a parameter name from describe_part_type.")
    # the same job as POST /api/optimize, with its time limit
    res = await POOL.run("optimize", spec, force, sf, param, None, dmax, timeout=max(TIMEOUT_S, 480))
    s0, f = res["start"], res["final"]

    def nums(r: dict, mesh: str) -> dict:
        return {res["param"]: r["value"], "safety_factor": _r(r["sf"]), "safety_factor_p99": _r(r["sf_p99"]),
                "safety_factor_section": _r(r["sf_section"]), "safety_factor_hot_spot": _r(r["sf_smooth"]),
                "reaches_strength_at_n": _r(force * r["load_factor"], 1),
                "reaches_strength_where": r["load_is"], "mass_g": _r(r["mass_g"]),
                "max_deflection_mm": _r(r["max_disp_mm"], 3), "mesh": mesh}

    return {"ok": True, "spec": _validate_spec(res["spec"]),
            "changed": {"param": res["param"], "label": res["label"], "unit": res["unit"], "from": res["from"], "to": res["to"]},
            "load": f"{force:.1f} N (≈ {force / G:.2f} kg)", "target_safety_factor": sf, "max_deflection_mm": dmax,
            "how_it_is_held": res["setup"],
            "before": nums(s0, "coarse"), "after": nums(f, "fine"), "reaches_strength_is": _REACHES,
            "sized_by": res["decided_by"], "note": res["note"],
            "mass_change_pct": _r(res["mass_change_pct"], 1), "fea_runs": len(res["evaluations"]),
            "how": "One sizing dimension is searched (expand, then bisection to 0.1 mm) with linear-static FEA on a "
                   "coarse mesh, and the answer is confirmed on the fine mesh, which reads lower (a hot spot much lower); "
                   "short there, it searches again on the fine mesh: `after` is the fine-mesh result, `before` the "
                   "coarse-mesh result for the design as given. A size counts only if three safety factors reach the "
                   "target: strength ÷ the 99th-percentile von Mises stress, ÷ the stress on every way from a loaded "
                   "area to the supports, and ÷ the highest stress away from the supports and sharp corners (the hot "
                   "spot); `safety_factor` is the lowest, `sized_by` says which, and `safety_factor_p99`, `safety_factor_section` and `safety_factor_hot_spot` give each (null when it could not be read). Without a hot-spot figure, the first "
                   "two (`note` says so). check_strength's verdict counts a hot spot only once it is over the strength, "
                   "so it can read higher. Mass = exact volume × density. Nothing is saved: build_part or save_design "
                   "the returned spec.",
            "saved": False}


_GEN_ARGS = ("spec", "load_kg", "force_n", "target_fraction", "target_mass_g", "resolution", "min_member_mm",
             "print_direction", "symmetry", "target_safety_factor")
_gen_runs: "OrderedDict[str, dict]" = OrderedDict()  # job id → state of a run started here (this process)
_gen_tasks: set = set()
MAX_GEN_RUNS = 64
_JOB_RE = re.compile(r"[0-9a-f]{32}")


async def _start_generative(args: dict, request: Request) -> dict:
    from ..api import client_ip

    _only(args, _GEN_ARGS)
    spec = _need_spec(args)
    force = _force(args)
    res = args.get("resolution") or ("fast" if "fast" in gen.RESOLUTIONS else gen.RESOLUTIONS[0])
    if res not in ("draft", "fast", "high"):
        raise _bad("`resolution` is 'draft', 'fast' or 'high'.")
    if res not in gen.RESOLUTIONS:
        raise _bad(f"The {res} resolution isn't offered on this server: it takes longer than its "
                   f"{gen.TIMEOUT_S / 60:.0f}-minute limit here. Use {' or '.join(gen.RESOLUTIONS)}.")
    for k in ("print_direction", "symmetry"):
        if args.get(k) is not None and not isinstance(args[k], str):
            raise _bad(f"`{k}` must be a string.")
    from ..topopt import pipeline

    if not pipeline.available():
        raise _bad("Generative design isn't available on this server (it needs the gmsh mesher, pyamg and scikit-image).")
    g = await POOL.run("fea_suggest", spec)
    try:
        greq = gen.GenerativeRequest(
            spec=spec, component=g["component"], fixtures=g["fixtures"],
            loads=[{"faces": g["load_faces"], "force_n": force, "direction": g["direction"]}],
            target_fraction=args.get("target_fraction"), target_mass_g=args.get("target_mass_g"),
            min_member_mm=args.get("min_member_mm", 2.0), resolution=res, overhang=args.get("print_direction"),
            symmetry=args.get("symmetry"), target_sf=args.get("target_safety_factor"))
        setup, options = gen._setup(greq)
    except ValidationError as e:
        raise _bad("The generative settings are out of range.",
                   *[f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]) from e
    except HTTPException as e:
        raise _bad(str(e.detail)) from e
    key = gen.MCP_OWNER + client_ip(request)
    refused = gen.claim(key)  # the same slots as the app's runs: at most one per caller and FORGE_LONG_WORKERS in all
    if refused:
        raise _bad(refused)
    job = uuid.uuid4().hex
    _gen_runs[job] = {"state": "running", "phase": "starting", "iteration": 0, "max_iter": None,
                      "started": time.monotonic(), "resolution": res}
    while len(_gen_runs) > MAX_GEN_RUNS:
        old = next((k for k, v in _gen_runs.items() if v["state"] != "running"), None)
        if old is None:
            break
        _gen_runs.pop(old)
    task = asyncio.create_task(_run_generative(job, key, spec, setup, options, spec.get("name", "part")))
    _gen_tasks.add(task)
    task.add_done_callback(_gen_tasks.discard)
    target = options["target"]
    times = os.environ.get("FORGE_GENERATIVE_TIMES", "")
    return {"ok": True, "job_id": job, "status": "running", "resolution": res,
            "load": f"{force:.1f} N (≈ {force / G:.2f} kg)", "how_it_is_held": g["description"],
            "mass_target": (f"{target['mass_g']:g} g" if "mass_g" in target else f"{target['mass_fraction'] * 100:g} % of the part's mass"),
            "time_limit_s": gen.TIMEOUT_S,
            **({"typical_times": times} if times else {}),
            "next": "Call generative_status with this job_id every 20–60 seconds until its status is 'done' or it "
                    "reports an error. One run at a time per caller."}


async def _run_generative(job: str, key: str, spec: dict, setup: dict, options: dict, name: str) -> None:
    rec = _gen_runs[job]
    try:
        async for ev in POOL_LONG.stream("generative", spec, setup, options, timeout=gen.TIMEOUT_S, cancellable=True):
            t = ev.get("type")
            if t == "phase":
                rec["phase"] = ev.get("phase")
            elif t == "start":
                rec["max_iter"] = ev.get("max_iter")
            elif t == "iter":
                rec["iteration"] = ev.get("i", rec["iteration"])
            elif t == "result":
                await asyncio.to_thread(gen._store, ev["data"], key, name, job)
                rec["state"] = "done"
            elif t == "error":
                rec.update(state="error", error=ev.get("message") or "The run failed.", reasons=ev.get("errors") or [])
    except Exception:  # noqa: BLE001: the poll reports it; the log gets the traceback
        log.exception("MCP generative run %s failed", job)
        rec.update(state="error", error="FORGE hit an internal error during the run.", reasons=[])
    finally:
        gen.release(key)
        if rec["state"] == "running":
            rec.update(state="error", error="The run stopped without a result.", reasons=[])


def _gen_summary(job: str, r: dict, request: Request) -> dict:
    v, m, c = r["verification"], r["mass"], r["checks"]
    vr, vm = v["results"], v["mesh"]
    sf = float(vr["safety_factor_p99"])
    gov = v.get("verdict") or fea.verdict([("", vr)])
    base = f"{_public_base(request)}/api/generative/{job}/export"
    out = {"ok": True, "status": "done", "job_id": job,
           "mass": {"original_g": _r(m["original_g"]), "target_g": _r(m["target_g"]), "generated_g": _r(m["generated_g"]),
                    "saved_pct": _r(m["saved_pct"], 1)},
           "verified_strength": {"safety_factor": _r(sf), "verdict": gov["text"],
                                 **({"verdict_reason": (f"in {gov['case']}, " if gov["case"] else "") + gov["reason"]} if gov["reason"] else {}),
                                 "max_deflection_mm": _r(vr["max_displacement_mm"], 3),
                                 "stress_p99_mpa": _r(vr["p99_von_mises_mpa"]),
                                 "method": v["label"],
                                 "mesh": f"{vm['elements']:,} {vm['element']}s, {vm['size_mm']:.2f} mm"},
           "mesh_checks": {"watertight": c.get("watertight"), "volume_mm3": _r(c.get("volume_mm3")),
                           "thinnest_wall_mm": _r(c.get("min_wall_mm")), "self_intersections": c.get("self_intersections")},
           "notes": r.get("notes", []), "limits": r.get("limits", []), "timing_s": r.get("timing_s"),
           "downloads": {"stl": f"{base}.stl", "3mf": f"{base}.3mf", "step": f"{base}.step"},
           "downloads_note": "STL and 3MF are the generated triangle mesh, re-read and checked (watertight, volume) before "
                             "they are sent. STEP is a faceted solid built from that mesh when first opened (up to a few "
                             "minutes), and is refused if it fails its checks. None of them is an editable parametric part.",
           "how": "Topology optimisation on a voxel grid (deterministic code), turned into a surface mesh, then checked by "
                  "an independent finite-element analysis of that mesh: `verified_strength` is that analysis, safety "
                  "factor = strength ÷ 99th-percentile von Mises stress. Masses are mesh volume × density."}
    if r.get("stress_limit"):
        out["stress_limit"] = r["stress_limit"]
    return out


async def _generative_status(args: dict, request: Request) -> dict:
    _only(args, ("job_id",))
    job = args.get("job_id")
    if not isinstance(job, str) or not _JOB_RE.fullmatch(job):
        raise _bad("`job_id` is the id start_generative returned (32 hexadecimal characters).")
    rec = _gen_runs.get(job)
    if rec and rec["state"] == "running":
        return {"ok": True, "status": "running", "job_id": job, "phase": rec["phase"], "iteration": rec["iteration"],
                "max_iterations": rec["max_iter"], "elapsed_s": round(time.monotonic() - rec["started"]),
                "time_limit_s": gen.TIMEOUT_S,
                "phases": "voxelise → optimise (the iterations) → reconstruct (surface mesh) → verify (FEA)",
                "next": "Call generative_status again in 20–60 seconds."}
    if rec and rec["state"] == "error":
        raise _bad("The generative run failed: " + rec["error"], *rec.get("reasons", []))
    saved = gen._jobs.get(job) or await asyncio.to_thread(gen._load, job)
    if not saved or not str(saved.get("owner", "")).startswith(gen.MCP_OWNER) or not saved.get("result"):
        raise _bad("No generative run with this id is on the server (results are kept for the last "
                   f"{gen.MAX_SAVED} runs). Start it again with start_generative.")
    return _gen_summary(job, saved["result"], request)


async def _check_assembly(args: dict, request: Request) -> dict:
    _only(args, ("spec",))
    spec = _need_spec(args)
    b = await _build(spec)
    a = b.get("assembly")
    if not a:
        n = len(b["analysis"].get("components") or [])
        raise _bad(f"A {TEMPLATES[spec['template']].name} " + ("is a single part: it has no mates or overlaps to check."
                                                                if n < 2 else "has no mates or overlap check declared."),
                   "Assemblies: " + ", ".join(t.id for t in TEMPLATES.values() if getattr(t, "check_interference", False)
                                              or type(t).mates is not Template.mates) + ".")
    checks = {c["id"]: c for c in b["analysis"]["checks"]}
    return {"ok": True, "parts": [{"name": c["name"], "quantity": c.get("quantity", 1), "material": c.get("material_name"),
                                   "mass_g": None if c.get("reference") else _r(c.get("mass_g")),
                                   **({"purchased": True} if c.get("purchased") else {}),
                                   **({"reference": "a mounting envelope (its outline only): its mass isn't known and "
                                                    "isn't counted"} if c.get("reference") else {})}
                                  for c in b["analysis"]["components"]],
            "overlaps": {"pairs_checked": a["pairs_checked"],
                         "overlapping": [{"a": c["a"], "b": c["b"], "volume_mm3": _r(c["volume_mm3"], 3)} for c in a["clashes"]],
                         "not_verified": [{"a": u["a"], "b": u["b"]} for u in a.get("unverified", [])],
                         "status": (checks.get("interference") or {}).get("status", "not checked")},
            "mates": [{"title": m["title"], "kind": m["kind"], "a": m["a"], "b": m["b"], "holds": m["ok"],
                       "expected": m.get("expected"), "measured": m.get("measured"), "detail": m.get("detail")}
                      for m in a.get("mates", [])],
            "mates_status": (checks.get("mates") or {}).get("status", "no mates declared"),
            "how": "Measured on the built solids: an overlap is the exact volume of the B-rep intersection of two parts "
                   "(every pair); a mate is measured as axis offset and angle, exact minimum distance between solids, "
                   "and bore Ø − shaft Ø for fits. A pair in `not_verified` failed the kernel's sanity test and is "
                   "unknown, not clear."}


def _flat_of(spec: dict) -> dict | None:
    rd = resolve(spec)
    tpl = rd.template
    return tpl.flat_pattern(rd.params) if hasattr(tpl, "flat_pattern") else None


async def _flat_pattern(args: dict, request: Request) -> dict:
    _only(args, ("spec",))
    spec = _need_spec(args)
    f = _flat_of(spec)
    if f is None:
        raise _bad(f"A {TEMPLATES[spec['template']].name} isn't sheet metal: it has no flat pattern.",
                   "Sheet-metal part types: " + ", ".join(t.id for t in TEMPLATES.values() if hasattr(t, "flat_pattern")) + ".")
    return {"ok": True, "blank_mm": [_r(f["length"], 3), _r(f["width"], 3)],
            "thickness_mm": f["thickness"], "inside_radius_mm": f["inside_radius"], "bend_angle_deg": f["angle_deg"],
            "k_factor": f["k_factor"], "bends": len(f["bend_xs"]),
            "bend_allowance_mm": _r(f["bend_allowance"], 3), "bend_deduction_mm": _r(f["bend_deduction"], 3),
            "outside_setback_mm": _r(f["outside_setback"], 3),
            "bend_lines_at_mm": [_r(x, 3) for x in f["bend_xs"]],
            "holes": {"diameter_mm": f["hole_diameter"], "centres_mm": [[_r(x, 3), _r(y, 3)] for x, y in f["holes"]]},
            "cut_length_mm": _r(f["cut_length"], 1), "note": f["note"],
            "how": "Closed form, from the parameters: bend allowance BA = θ·(R + K·T), outside setback OSSB = "
                   "(R + T)·tan(θ/2), bend deduction BD = 2·OSSB − BA, blank length = sum of the flange lengths − BD per "
                   "bend. Coordinates: x along the blank from the base flange's free end, y across it from the centre "
                   "line. K is the part's k_factor parameter: ask the shop for theirs."}


async def _compare_designs(args: dict, request: Request) -> dict:
    _only(args, ("spec_a", "spec_b"))
    specs = []
    for k in ("spec_a", "spec_b"):
        if not isinstance(args.get(k), dict):
            raise _bad(f"Give `{k}`: a spec as build_part returned it.")
        specs.append(_spec_from({"spec": args[k]}))
    ba, bb = await _build(specs[0]), await _build(specs[1])
    sa, sb = ba["spec"], bb["spec"]
    pa, pb = sa["params"], sb["params"]
    params = [{"name": k, "a": pa.get(k), "b": pb.get(k),
               **({"change": _r(pb[k] - pa[k], 4)} if all(isinstance(x.get(k), (int, float)) and not isinstance(x.get(k), bool)
                                                         for x in (pa, pb)) else {})}
              for k in sorted(set(pa) | set(pb)) if pa.get(k) != pb.get(k)]
    ma, mb = _measured(ba), _measured(bb)

    def diff(k: str, n: int = 2) -> dict | None:
        a, b = ma.get(k), mb.get(k)
        if a is None or b is None:
            return None
        if isinstance(a, list):
            return {"a": a, "b": b, "change": [_r(y - x, n) for x, y in zip(a, b)]}
        return {"a": a, "b": b, "change": _r(b - a, n), **({"change_pct": _r((b - a) / a * 100, 1)} if a else {})}

    measured = {k: d for k, d in ((k, diff(k, 3 if k == "volume_cm3" else 2)) for k in
                                  ("size_mm", "mass_g", "volume_cm3", "surface_area_cm2", "thinnest_wall_mm")) if d}
    ca = {c["id"]: c["status"] for c in ba["analysis"]["checks"]}
    cb = {c["id"]: c["status"] for c in bb["analysis"]["checks"]}
    checks = [{"check": k, "a": ca.get(k, "none"), "b": cb.get(k, "none")} for k in list(ca) + [k for k in cb if k not in ca]
              if ca.get(k) != cb.get(k)]
    da, db_ = ma.get("derived") or {}, mb.get("derived") or {}
    derived = [{"name": k, "a": da.get(k), "b": db_.get(k)} for k in list(da) + [k for k in db_ if k not in da] if da.get(k) != db_.get(k)]
    out = {"ok": True, "same_part_type": sa["template"] == sb["template"],
           "part_types": [sa["template"], sb["template"]], "params_changed": params, "measured": measured,
           "checks_changed": checks, "checks_summary": [_checks(ba)[1], _checks(bb)[1]],
           "how": "Both designs built by the CAD kernel and measured as build_part does (exact size, volume, area; mass = "
                  "volume × density; thinnest wall ray-cast). `change` is b − a."}
    if sa["material"] != sb["material"]:
        out["material"] = [sa["material"], sb["material"]]
    if derived:
        out["derived_changed"] = derived
    if sa.get("features") != sb.get("features"):
        out["features"] = {"a": len(sa.get("features") or []), "b": len(sb.get("features") or []), "differ": True}
    return out


async def _natural_frequencies(args: dict, request: Request) -> dict:
    _only(args, ("spec", "held", "modes"))
    spec = _need_spec(args)
    held = args.get("held") or "suggested"
    if held not in ("suggested", "free"):
        raise _bad("`held` is 'suggested' (FORGE's supports, as check_strength uses) or 'free' (free in space).")
    n = args.get("modes", 4)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 12:
        raise _bad("`modes` is a whole number from 1 to 12.")
    if held == "suggested":
        g = await POOL.run("fea_suggest", spec)
        setup = {"component": g["component"], "fixtures": g["fixtures"], "sliders": [], "quality": "normal", "modes": n}
        how_held = "Fixed on the faces FORGE suggests for this part type (the static load of that setup plays no part here): " + g["description"]
    else:
        setup = {"component": None, "fixtures": [], "sliders": [], "quality": "normal", "modes": n}
        how_held = "Free in space: no supports. Its six rigid-body modes (0 Hz) are left out."
    res = await POOL.run("fea_modal", spec, setup, timeout=max(TIMEOUT_S, 120))  # as POST /api/fea/modal
    mesh = res["mesh"]
    return {"ok": True, "how_it_is_held": how_held, "component": res["component"], "mass_g": _r(res["mass_g"]),
            "modes": [{"mode": m["index"], "frequency_hz": _r(m["frequency_hz"], 1),
                       "motion_xyz": [_r(x, 3) for x in m["motion"]],
                       "effective_mass_fraction_xyz": [_r(x, 3) for x in m["effective_mass_fraction"]]}
                      for m in res["modes"]],
            "mesh": f"{mesh['elements']:,} {mesh['element']}s, {mesh['size_mm']:.2f} mm, quality 'normal'",
            "notes": res.get("notes", []),
            "how": "Modal analysis (deterministic FEA): K φ = ω² M φ on quadratic tetrahedra with the consistent mass "
                   "matrix, linear-elastic and isotropic. motion_xyz is the share of each mode's motion along x, y, z; the "
                   "effective mass fraction is how strongly a base vibration along that axis excites it. Printed parts "
                   "are less stiff across their layers, so their real frequencies can be lower."}


FUNCS = {"list_part_types": _list_part_types, "describe_part_type": _describe_part_type, "build_part": _build_part,
         "check_strength": _check_strength, "fix_warnings": _fix_warnings, "save_design": _save_design,
         "check_requirements": _check_requirements, "size_for_load": _size_for_load,
         "start_generative": _start_generative, "generative_status": _generative_status,
         "check_assembly": _check_assembly, "flat_pattern": _flat_pattern, "compare_designs": _compare_designs,
         "natural_frequencies": _natural_frequencies, **systems.FUNCS}


# ----------------------------------------------------------------------------- protocol
def _dumps(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))


def _result(payload: dict, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": _dumps(payload)}], "isError": is_error}


PROPERTIES = {t["name"]: tuple(t["inputSchema"]["properties"]) for t in TOOLS}


async def call_tool(name: str, args: dict, request: Request) -> dict:
    """A tool's result. Refusals and failures are results too (`isError`), with the reasons, so the
    assistant can correct itself; only an unknown tool is a protocol error."""
    try:
        out = await FUNCS[name](args, request)
        # a misspelt argument would otherwise be left out without a word (the systems' tools refuse one)
        extra = [k for k in args if k not in PROPERTIES[name]]
        return _result({**out, "ignored_arguments": extra, "ignored_note": f"{name} doesn't take these. It takes: "
                        + (", ".join(PROPERTIES[name]) or "nothing") + "."} if extra else out)
    except Refused as e:
        return _result(e.payload, True)
    except DesignError as e:
        return _result({"ok": False, "error": str(e), "reasons": e.errors}, True)
    except CadTimeout as e:
        from ..api import TIMEOUT_ADVICE

        return _result({"ok": False, "error": f"{e} {TIMEOUT_ADVICE}"}, True)
    except Exception:  # noqa: BLE001: the assistant gets a plain sentence, the log gets the traceback
        log.exception("MCP tool %s failed", name)
        return _result({"ok": False, "error": "FORGE hit an internal error running this tool. Try again, or change the design."}, True)


def _ok(mid: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _err(mid: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


async def handle(msg: Any, request: Request) -> dict | None:
    """One JSON-RPC message → its response, or None for a notification (and for a client's response)."""
    if not isinstance(msg, dict):
        return _err(None, -32600, "Invalid Request")
    if "method" not in msg:
        return None if ("result" in msg or "error" in msg) else _err(msg.get("id"), -32600, "Invalid Request")
    method, mid, params = msg["method"], msg.get("id"), msg.get("params")
    params = {} if params is None else params
    if "id" not in msg:
        return None  # notifications/initialized, notifications/cancelled, …
    if not isinstance(method, str) or not isinstance(params, dict):
        return _err(mid, -32600, "Invalid Request")
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _ok(mid, {"protocolVersion": asked if asked in PROTOCOLS else FALLBACK_PROTOCOL,
                         "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER_INFO,
                         "instructions": INSTRUCTIONS})
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {"tools": TOOLS})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        args = {} if args is None else args
        if not isinstance(name, str):
            return _err(mid, -32602, "`name` must be a tool's name (a string)")
        if name not in FUNCS:
            return _err(mid, -32602, "Unknown tool: " + name[:80].encode(errors="replace").decode())
        if not isinstance(args, dict):
            return _err(mid, -32602, "`arguments` must be an object")
        return _ok(mid, await call_tool(name, args, request))
    return _err(mid, -32601, f"Method not found: {method}")


@router.post("/api/mcp")
async def mcp_post(request: Request):
    if not _origin_ok(request):
        return JSONResponse(_err(None, -32600, "This origin may not use FORGE's MCP endpoint."), status_code=403)
    try:
        msg = json.loads(await request.body())
    except Exception:  # noqa: BLE001
        return JSONResponse(_err(None, -32700, "Parse error"), status_code=400)
    if isinstance(msg, list):  # a batch (allowed by the 2025-03-26 revision)
        # One tool call per HTTP request: the rate limit counts requests, so a batch of tool calls
        # (each can be an FEA run) would multiply what one request is allowed to do.
        calls = sum(1 for m in msg if isinstance(m, dict) and m.get("method") == "tools/call")
        if not msg or len(msg) > 20 or calls > 1:
            return JSONResponse(_err(None, -32600, "Invalid Request: at most one tools/call per batch"
                                     if calls > 1 else "Invalid Request"), status_code=400)
        out = [r for r in [await handle(m, request) for m in msg] if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    r = await handle(msg, request)
    return JSONResponse(r) if r is not None else Response(status_code=202)


@router.get("/api/mcp")
async def mcp_get():
    """No server-initiated stream is offered. A person who opens the address gets told what it is."""
    return JSONResponse({"error": "This is FORGE's MCP endpoint (Model Context Protocol, Streamable HTTP). Add this "
                                  "address to an MCP client such as Claude; it answers POST requests only."},
                        status_code=405, headers={"Allow": "POST"})
