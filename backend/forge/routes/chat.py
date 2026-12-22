"""The AI layer over HTTP: conversational design edits, stateless interpretation and key checks."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from .. import ai, db, review
from ..engine import DesignError
from .common import (_build, _head_spec, _project_or_404, _user_cred, client_id)
from .requirements import said_in_chat
from .review import FixRequest, fix_project

log = logging.getLogger("forge.api")
router = APIRouter()


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@router.post("/api/llm/check")
async def llm_check(x_anthropic_key: str | None = Header(default=None),
                    x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None)):
    provider, key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    if not key:
        raise HTTPException(400, "Send your key in the X-Anthropic-Key header (or X-LLM-Provider and X-LLM-Key).")
    return await asyncio.to_thread(ai.check_key, key, provider)


@router.post("/api/interpret")
async def interpret(body: dict, x_anthropic_key: str | None = Header(default=None),
                    x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None)):
    """Stateless NL → spec (used by tests / integrations)."""
    msg = str(body.get("message", ""))[:2000]
    current = body.get("spec")
    provider, key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    res = await asyncio.to_thread(ai.interpret, msg, current, [], key, provider)
    return {"action": res.action.model_dump(), "spec": res.spec, "errors": res.errors,
            "engine": res.engine, "changes": res.changes, "model": res.model, "help": res.help,
            "provider": _provider_of(res)}


@router.post("/api/projects/{pid}/chat")
async def chat(pid: str, req: Chat, x_anthropic_key: str | None = Header(default=None),
               x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None),
               owner: str = Depends(client_id)):
    provider, user_key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    p = _project_or_404(pid, owner)
    db.require_room(pid)
    current = _head_spec(p)
    if current is not None and review.is_fix_request(req.message):
        # "fix the warnings", "make it printable": the design review's rules, not an interpreter
        return await fix_project(pid, p, FixRequest(), said=req.message)
    said = await said_in_chat(pid, p, req.message)
    if said is not None:  # "it must hold 8 kg and weigh under 20 g": read by rules, the same with or without a key
        return said
    history = db.recent_messages(pid, 10)
    db.add_message(pid, "user", req.message)
    cmd = ai.chat_command(req.message)
    if cmd:  # "undo that", "thanks!": handled here, the same with or without a key
        return await _chat_command(cmd, pid, p)
    asked = ai.measurement_question(req.message) if current else []
    if asked:  # "what is the mass?": answered from the design's own measurements, nothing changes
        try:
            reply = _measured_answer(asked, await _build(current), p)
        except DesignError as e:
            reply = "I couldn't measure the current design: " + "; ".join(e.errors)
        m = db.add_message(pid, "assistant", reply, None, {"engine": "measure", "action": "answer", "asked": asked})
        return {"project": db.get_project(pid), "reply": m, "build": None, "version": None}
    printing = ai.chat_gate.print_question(req.message) if current else None
    if printing:  # "how long will it take to print?": what FORGE knows of it, and where the file is
        try:
            reply = _print_answer(printing, await _build(current))
        except DesignError as e:
            reply = "I couldn't build the current design: " + "; ".join(e.errors)
        m = db.add_message(pid, "assistant", reply, None, {"engine": "measure", "action": "answer", "asked": ["printing"]})
        return {"project": db.get_project(pid), "reply": m, "build": None, "version": None}
    res = await asyncio.to_thread(ai.interpret, req.message, current, history, user_key, provider)
    act = res.action
    held = None
    if act.action in ("simulate", "optimize") and res.engine != "rules" and not ai.permits_action(req.message, act.action):
        # a model's classification only proposes: the browser starts a solver run (and saves a sized
        # design) from this reply, so the user's own words must ask for that run (ai.permits_action)
        held = act.action
        act = act.model_copy(update={"action": "answer", "load_n": 0.0, "target_sf": 0.0, "max_deflection_mm": 0.0,
                                     "explanation": "Your message doesn't ask for this strength check or sizing, so "
                                                    "nothing was run. To run one, say so, e.g. “will it hold 5 kg?” or "
                                                    "“make it as light as possible for 50 N”."})
        res.action = act
    meta: dict[str, Any] = {"engine": res.engine, "model": res.model, "action": act.action,
                            "provider": _provider_of(res),
                            "provider_label": ai.provider_label(_provider_of(res)) if res.engine == "llm" else None,
                            "key_source": ("user" if user_key and res.engine == "llm" else
                                           "server" if res.engine == "llm" else None),
                            "assumptions": act.assumptions, "warnings": act.warnings,
                            "attempts": res.attempts}
    if held:
        meta["held_action"] = held
    if res.help:  # the offline parser matched no part: the page asks what the part has to do
        meta["help"] = res.help
    if act.action in ("simulate", "optimize"):
        meta["load_n"] = act.load_n
    if act.action == "optimize":
        meta["target_sf"] = act.target_sf
        if act.max_deflection_mm:
            meta["max_deflection_mm"] = act.max_deflection_mm
    build = None
    version = None
    if res.spec is not None:
        try:
            build = await _build(res.spec)
        except DesignError as e:
            if res.engine == "llm":
                try:
                    rep = await asyncio.to_thread(ai.interpreter_for(provider, user_key).repair_after_kernel_error,
                                                  req.message, current, res.spec, e.errors)
                    if rep.spec:
                        build = await _build(rep.spec)
                        res, act = rep, rep.action
                        meta["attempts"] += 1
                except Exception as e2:  # noqa: BLE001
                    log.warning("repair failed: %s", e2)
            if build is None:
                meta["errors"] = e.errors
                reply = ("I interpreted the request, but the CAD kernel could not build it: " +
                         "; ".join(e.errors))
                m = db.add_message(pid, "assistant", reply, None, meta)
                return {"project": db.get_project(pid), "reply": m, "build": None, "version": None}
        # a project still under its automatic name follows the part: "L-Bracket" must not stay on a
        # block made later in the same project; a name the user typed is kept
        if act.action == "create" and (p["name"] in ("Untitled design", "") or (current and p["name"] == current.get("name"))):
            db.rename_project(pid, build["spec"]["name"])
        version = db.add_version(pid, build["spec"], db.summary_from_build(build), req.message,
                                 res.engine if res.engine in ("llm", "rules") else "ai",
                                 p["head_version_id"])
        meta["changes"] = ai.diff_specs(current, build["spec"])
        reply = act.explanation or "Done."
    else:
        if res.errors:
            meta["errors"] = res.errors
            reply = (act.explanation + " " if act.explanation and act.action not in ("create", "modify")
                     else "") + "I couldn't apply that: " + "; ".join(res.errors)
        else:
            reply = act.explanation or "I couldn't map that request to a supported design change."
    m = db.add_message(pid, "assistant", reply, version["id"] if version else None, meta)
    return {"project": db.get_project(pid), "reply": m, "build": build, "version": version}


def _provider_of(res: ai.Interpretation) -> str | None:
    """Which AI provider read the request (None when no AI did)."""
    return (res.provider or "anthropic") if res.engine == "llm" else None


async def _chat_command(cmd: str, pid: str, p: dict) -> dict:
    """Undo and redo move the current version back or forward, exactly as the toolbar's buttons do
    (no new version); thanks and hello get a short reply. Nothing here is interpreted by AI."""
    vs = sorted(p.get("versions", []), key=lambda v: v["number"])
    i = next((k for k, v in enumerate(vs) if v["id"] == p.get("head_version_id")), -1)
    build = None
    if cmd in ("undo", "redo"):
        j = i - 1 if cmd == "undo" else i + 1
        if i < 0 or not 0 <= j < len(vs):
            reply = ("There's nothing to undo: " + ("no design yet." if i < 0 else f"v{vs[i]['number']} is the first version.")
                     if cmd == "undo" else "There's nothing to redo: this is the latest version.")
        else:
            v = vs[j]
            build = await _build(v["spec"])
            db.set_head(pid, v["id"])
            what = f" (“{v['message']}”)" if v.get("message") else ""
            reply = (f"{'Undone' if cmd == 'undo' else 'Redone'}: back to v{v['number']}{what}. "
                     f"Every version stays in Design History.")
    elif cmd == "thanks":
        reply = "You're welcome."
    else:
        reply = ("Hello. Describe a part with its sizes, for example “a 65 mm wheel, 15 mm wide, with a 4 mm "
                 "D-shaped shaft hole”, or ask for a change to the current design.")
    m = db.add_message(pid, "assistant", reply, None, {"engine": "rules", "action": cmd})
    return {"project": db.get_project(pid), "reply": m, "build": build, "version": None}


def _measured_answer(asked: list[str], build: dict, project: dict) -> str:
    """The numbers a question asked for, from the current version's build: the CAD kernel's exact
    volume (and the mass from it and the material's density), the exact bounding box, the surface
    area; the filament use is the FDM estimate shown in the Print tab, and says so."""
    an = build["analysis"]
    tot, mat = an["totals"], an["material"]
    n = next((v["number"] for v in project.get("versions", []) if v["id"] == project.get("head_version_id")), None)
    parts = []
    for k in asked:
        if k == "mass":
            parts.append(f"mass {tot['mass_g']:.2f} g in {mat['name']} ({mat['density']:g} g/cm³), from the exact "
                         f"volume of {tot['volume_mm3'] / 1000:.2f} cm³")
        elif k == "volume" and "mass" not in asked:
            parts.append(f"volume {tot['volume_mm3'] / 1000:.2f} cm³ ({tot['volume_mm3']:,.0f} mm³), exact")
        elif k == "size":
            x, y, z = tot["bbox_size"]
            parts.append(f"overall size {x:.2f} × {y:.2f} × {z:.2f} mm (X × Y × Z, exact bounding box)")
        elif k == "area":
            parts.append(f"surface area {tot['area_mm2'] / 100:.2f} cm²")
        elif k == "material" and "mass" not in asked:
            parts.append(f"material {mat['name']} ({mat['density']:g} g/cm³); say e.g. “make it PETG” to change it")
        elif k == "filament":
            fdm = an.get("fdm")
            parts.append(f"filament about {fdm['filament_length_m']:.2f} m ({fdm['filament_mass_g']:.1f} g): an estimate "
                         f"assuming {fdm['assumptions']}, not a slicer result" if fdm else
                         "no filament estimate: this part isn't printed in this material (see Make for its estimate)")
    return f"Measured on the current design{f' (v{n})' if n else ''}: " + "; ".join(parts) + "."


def _print_answer(asked: str, build: dict) -> str:
    """What FORGE knows about printing the open part: the check on the best way up, the filament estimate and the file."""
    an = build["analysis"]
    way = next((c.get("plain") for c in an.get("checks", []) if c["id"] == "orientation"), None)
    fdm = an.get("fdm")
    parts = ["FORGE doesn't estimate the printing time: it depends on your printer and its settings, and the slicer (the printer's program) shows it once you open the file."
             if asked == "time" else "FORGE makes the file; a 3D printer, yours or a library's, makes the part. Download the STL and open it in the printer's program (the slicer)."]
    if way:
        parts.append(way)
    if fdm:
        parts.append(f"It takes about {fdm['filament_length_m']:.2f} m of filament ({fdm['filament_mass_g']:.1f} g), an estimate with {fdm['assumptions']}.")
    return " ".join(parts)
