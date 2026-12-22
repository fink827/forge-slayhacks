"""The Systems Architect: a language model proposes a system, FORGE builds and checks it.

The model's whole output is a SystemSpec (JSON) and a few sentences of explanation. It makes no
geometry and reports no measurement: every number a visitor sees comes from the build
(forge/systems/build.py, validate.py). What the checks say goes back to the model, which may
repair its proposal a few times. A proposal that still does not build is returned as a failure
with the reasons, never as a design.

`design()` is the loop, free of HTTP and threads so tests can drive it with a scripted model.
`run()` wraps it for the route: the visitor's key lives in one ModelClient for one run.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from typing import Any, AsyncIterator, Callable

from ..templates import TEMPLATES
from . import examples, repair
from .interfaces import TEMPLATE_INTERFACES, template_interfaces
from .library import LIBRARY

ROUNDS = int(os.environ.get("FORGE_ARCHITECT_ROUNDS", "6"))
MAX_TOKENS = int(os.environ.get("FORGE_ARCHITECT_TOKENS", "120000"))
MAX_SECONDS = float(os.environ.get("FORGE_ARCHITECT_SECONDS", "420"))
REPLY_TOKENS = 8000

# The part's own coordinates, one sentence per template: what no parameter list can say.
GEOMETRY = {
    "mounting_plate": "A flat plate centred on the origin in x and y, length along x, width along y, from z = 0 up to z = thickness.",
    "bracket": "An L: the outer corner is on the origin, the base leg runs along +x (base_length), the upright along +z "
               "(upright_height), the width along +y from 0.",
    "wheel": "A wheel whose axis is z, centred on the origin: it spans z = −width/2 … +width/2.",
    "custom": "base_shape box (length × width × height), cylinder (diameter × height) or tube, standing on z = 0, centred in x and y.",
    "spur_gear": "A gear whose axis is z, lying on z = 0 with its teeth up to z = face_width; one tooth is centred on +x.",
}
# Parameters worth showing; a model may still set any parameter the template has.
SHOWN = {
    "mounting_plate": ("length", "width", "thickness", "corner_radius", "corner_holes"),
    "bracket": ("base_length", "upright_height", "width", "thickness", "bend_radius", "base_holes", "upright_holes",
                "hole_diameter", "gusset", "edge_fillet"),
    "wheel": ("diameter", "width", "hub_diameter", "bore_type", "bore_diameter", "flat_depth", "bore_clearance", "tire_groove"),
    "custom": ("base_shape", "length", "width", "height", "diameter", "inner_diameter"),
    "spur_gear": ("module", "teeth", "pressure_angle", "backlash", "face_width", "bore_type", "bore_diameter", "flat_depth",
                  "hub_diameter", "hub_length"),
}
MATERIALS = "pla, petg, abs (3D printed), al6061 (machined)"

RULES = """You design mechanical systems for FORGE. Answer with ONE JSON object and nothing else:
{"spec": <SystemSpec>, "notes": ["a short sentence per design decision"]}

FORGE builds your spec with a CAD kernel and checks it. You never state a measurement, a mass or a
check result: FORGE measures them. If FORGE reports errors, answer again with a corrected spec.

SystemSpec:
{"kind": "system", "name": str, "ground": <id of the part that stays put>,
 "parts": [ {"id": lower_snake, "template": <template>, "name": str, "material": <material>, "params": {..}, "features": [..]}
          | {"id": lower_snake, "hardware": <library item>, "name": str, "params": {<its options>}} ],
 "links": [ {"set": "part.param", "to": <number or expression>, "why": str} ],
 "mates": [ {"a": "part.interface", "b": "part.interface", "kind": "against"|"align",
             "offset": <number or expression>, "dx": .., "dy": .., "angle": <degrees>, "title": str} ],
 "joints": [ {"kind": "bolt", "at": "part.interface", "through": [part ids], "into": <part id or omitted>, "size": "M3", "title": str}
           | {"kind": "pass", "at": "part.interface", "through": [part ids], "clearance": 0.3, "title": str}
           | {"kind": "pass", .., "depth": <mm>, "opening": <mm>, "reverse": bool}   (a blind seat for a bearing)
           | {"kind": "set_screw", "at": "hub.bore", "into": "hub", "onto": <part whose shaft it is>, "size": "M3",
              "along": <mm>, "angle": <degrees>, "access": bool} ],
 "duty": {"kind": "wheeled_base", "drives": [{"motor": id, "wheel": id}], "supports": [ids], "up": "part.interface",
          "payload_kg": n, "payload_on": "part.interface", "payload_height": mm, "slope_deg": n, "speed_m_s": n}
       | {"kind": "gear_drive", "motor": id, "pinion": id, "gear": id, "output": <id of the gear's shaft>,
          "load_torque_ncm": n}
       | {"kind": "gripper", "motor": id, "drive_gear": id, "driven_gear": id, "finger_a": id, "finger_b": id,
          "open_deg": n, "contact_from_tip": mm, "object_width": mm, "payload_kg": n}
       | {"kind": "arm", "payload_kg": n, "payload_on": "part.interface" (omit: the far end of the last link),
          "tilt_deg": 0 as drawn … 90 on a wall}   (FORGE works out which motor carries what) }

Rules:
- Use only the templates, library items, parameters and interfaces listed below. Never invent hardware
  or a dimension of purchased hardware: its props are fixed and can only be read in expressions; set
  only its listed options, in "params".
- A link makes one parameter follow others: "bracket.width" = "motor.flange + 4". Expressions may use
  numbers, part.parameter, + - * /, min, max, abs, mod. Link every dimension that must fit another part
  (a bore to its shaft, a bracket to its motor) instead of typing the number twice. No cycles.
- A mate places part b so that its interface lands on interface a. Mates may come in any order; every part
  must be joined to the ground part through them. One mate places each part; another between placed parts
  is only checked: a second "align" mate on the same axis must give the same angle.
  "against": two faces touch; b's x axis lies along a's x axis and b's y along a's −y.
  "align": the z axes agree (a shaft in a bore). offset moves b along a's z; dx, dy slide it along
  a's x and y; angle turns it about a's z (degrees, counter-clockwise seen from outside a).
- Do not type hole positions. Joints cut made parts after they are placed; a joint never places a part.
  For bolt and pass joints, `dx`, `dy` move a joint along its interface's x and y and `reverse` flips the
  interface's z; a set_screw ignores them and is placed by `along` and `angle`.
  A "bolt" joint's z points to the screw's head; its thread starts at the origin, in the part behind. `at` is
  a tapped hole of hardware (then no `into`; the size is the hole's), or a hole/face interface of a made
  part with `into` the made part the screw threads into. `through` lists the parts under the head. FORGE
  picks the screw. A "pass" joint opens `through` for a shaft or boss (a motor's pilot), `clearance` mm
  larger on the diameter (default 0.4).
- A "pass" joint with `depth` is a seat that deep from the part's +z side of `at` (`reverse`: the −z side); the
  material behind it is a lip that keeps a bearing in, with a hole of diameter `opening` through it (0: none).
- FORGE warns about a shaft, bearing, gear or wheel that can slide more than 2 mm along its axis. Stop it with
  flat faces square to the axis: a lip, a collar on the shaft (a "revolve" feature of a custom part), a gear's
  hub, or clamp it with a set screw. Press fits and glue don't count. A number inside "features" may be an
  expression written with a leading "=": "=shaft.diameter / 2".
- A "set_screw" joint clamps a hub to the shaft in its bore: `at` a bore interface (a wheel's or gear's;
  a flat part on a shaft has none), `into` the hub, `onto` the shaft's part (a motor), no `through`. It crosses the bore `along` mm up the bore's z from its origin, where hub wall and
  shaft both are, aimed along the bore's y (a D bore's flat) turned by `angle`. `access`: true cuts a way
  in for the key through a wheel's rim.
- A wheel is driven through a flat: for a motor with shaft_flat_across use bore_type "d_shaft" and link
  flat_depth to "motor.shaft_diameter - motor.shaft_flat_across". A round bore on a round shaft slips.
- A wheeled base stands on its driven wheels plus supports (skids or casters you design as parts). Link
  each support's height so it ends about 0.5 mm above the ground the wheels stand on, and make left
  and right sides follow each other with links.
- Two spur gears mesh when their axes are parallel and m (z1 + z2) / 2 apart: write that distance as an
  expression in the mate that places one axis, and link the second gear's module and pressure_angle to
  the first. With a tooth of the first gear pointing at the second, turn the second by the angle
  "(1 - mod(gear.teeth, 2)) * 180 / gear.teeth" so a gap meets the tooth. Keep at least 18 teeth.
- Give a duty when the request says what the system must carry, climb, turn or grip, so FORGE can check it. Leave
  it out otherwise.
- When an example is the kind of machine asked for, start from it: keep its parts, links, mates, joints and features as
  they are and change only the values the request states, and what must grow with them.
- Every number the request states (a size, a ratio, a load) goes into the spec exactly. A stated property of a purchased
  part is set in its "params", like a made part's: {"id": "motor", "hardware": "nema17", "params": {"body_length": ..}}. An item whose fixed
  props differ from the request is the wrong item.
- If what is asked for works by a kind of part that is not in the lists below and can't be made as a solid part,
  answer {"cannot": "one sentence: what is missing"} instead. Never let plain shapes stand in for it. A size that
  is not given, or an unusual combination of listed parts, is no reason: choose and design it.

How to lay parts out:
1. Put the largest flat part down as the ground part: its `top` looks to +z, its centre is x = 0, y = 0.
2. Before writing a mate, work out the box each part fills: its centre ± half its size. Two boxes may touch, never
   share space. Two parts side by side on one face need dx (or dy) at least half of one plus half of the other apart.
3. A round part on a shaft reaches its radius in every direction across that shaft: keep every plate, screw head and
   spacer further away than the radius, or let the part sit beyond the plate's edge.
4. A plate must cover everything fastened to it: the whole face of a motor, every spacer. With gears, link its length to
   their sizes (module * teeth) so that it grows with them and the spacers in its corners stay clear of the teeth.
5. A part that goes through another needs a "pass" joint there. A joint cuts; it never places a part.

Patterns (fragments; use your own part ids):
- Plate `upper` held above plate `lower` by a spacer (custom cylinder, at least 8 mm in diameter):
  mates {"a": "lower.top", "b": "spacer_1.bottom", "kind": "against", "dx": .., "dy": ..},
        {"a": "lower.top", "b": "upper.bottom", "kind": "against", "offset": "spacer_1.height"}   (once, not per spacer)
  joints {"kind": "bolt", "at": "spacer_1.bottom", "size": "M3", "through": ["lower"], "into": "spacer_1"},
         {"kind": "bolt", "at": "spacer_1.top", "size": "M3", "through": ["upper"], "into": "spacer_1"}
- Motor behind or under a plate, its shaft through it: mate {"a": "plate.bottom", "b": "motor.face", "kind": "against"},
  joints {"kind": "pass", "at": "motor.pilot", "through": ["plate"], "clearance": 0.3} and a bolt at motor.mount_1…4 through ["plate"].
- A flat part (custom box) lying across a motor's shaft: mate {"a": "motor.shaft", "b": "arm.bottom", "kind": "against",
  "offset": <height of its underside above the motor's face>, "dx": <slide it off centre>},
  joint {"kind": "pass", "at": "motor.shaft", "through": ["arm"], "clearance": 0.1}. The shaft must reach into it: offset < motor.shaft_length.
- A ball bearing in a plate or a bracket's upright, pressed in from face F: make that part as thick as the bearing is
  wide (link), mate {"a": "F", "b": "bearing.side_b", "kind": "against", "offset": "1 - bearing.width"}, joint {"kind": "pass",
  "at": "bearing.outer", "through": [the part], "clearance": 0, "depth": "bearing.width - 1", "opening": "bearing.outer_diameter - 2.6"}.
  The lip stops it one way only.
  A shaft in it: custom cylinder with diameter linked to bearing.bore_diameter, mate {"a": "bearing.bore", "b": "shaft.axis",
  "kind": "align", "offset": <minus the length that sticks out behind the bearing's middle>}.
  Two bearings on one shaft must be in line: give both supports the same height and the same place across the shaft.
"""


def _num(v: Any) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def catalogue() -> str:
    """Templates, their interfaces and the hardware library as text, generated from the code so it
    cannot drift from what the builder accepts."""
    L = ["TEMPLATES (made parts). Materials: " + MATERIALS + "."]
    for tid in TEMPLATE_INTERFACES:
        tpl = TEMPLATES[tid]
        L.append(f"\n{tid}: {GEOMETRY.get(tid, tpl.description)}")
        for p in tpl.params:
            if p.name in SHOWN.get(tid, [q.name for q in tpl.params]):
                rng = f" [{_num(p.min)}–{_num(p.max)}]" if p.min is not None and p.max is not None else ""
                opts = " one of " + "/".join(p.options) if p.options else ""
                L.append(f"  param {p.name} = {_num(p.default)}{' ' + p.unit if p.unit else ''}{rng}{opts}")
        defaults = tpl.defaults() | ({"base_holes": 2, "upright_holes": 2} if tid == "bracket" else {})
        for i in template_interfaces(tid, defaults):
            where = f"origin {tuple(round(v, 2) for v in i.origin)}, z {tuple(i.z)}, x {tuple(i.x)} at the defaults"
            L.append(f"  interface {i.name} ({i.kind}): {where}" + (f"; {i.note}" if i.note else ""))
        if tid == "bracket":
            L.append("  (base_hole_1…n and upright_hole_1…n exist for the numbers of holes you set; with a bolt joint "
                     "set base_holes to the number of screws and upright_holes to 0 when the upright carries a motor)")
        if tid == "custom":
            L.append("  interface axis (shaft): only with base_shape cylinder; origin at the underside, z along the cylinder")
        if tid == "mounting_plate":
            L.append("  (top: z up; bottom: z down; both centred on the plate, x along its length)")
    L.append("\nHARDWARE LIBRARY (purchased; `props` are fixed by the source, `options` you may set):")
    for it in LIBRARY.values():
        v, _ = it.resolve({})
        props = ", ".join(f"{k} {_num(x)}" for k, x in it.props.items() if isinstance(x, (int, float)))
        opts = ", ".join(f"{o.name} = {_num(o.default)}" for o in it.options)
        ifs = ", ".join(f"{i.name} ({i.kind})" for i in it.interfaces(v))
        L.append(f"  {it.id}: {it.name}. Source: {it.source}. props: {props}." + (f" options: {opts}." if opts else "")
                 + f" interfaces: {ifs}.")
    L.append("  A motor: `face` is its mounting face (z out along the shaft, origin on the shaft axis), `shaft` the output "
             "shaft from that face, `pilot` the boss round it, mount_1…4 the tapped holes in the face.")
    return "\n".join(L)


BASE_WORDS = ("robot", "wheel", "chassis", "rover", "differential", "vehicle")
GRIP_WORDS = ("gripper", "grip", "finger", "jaw", "clamp")
GEAR_WORDS = ("gear", "reduction", "ratio", "pinion", "gearbox", "torque")


def _words(text: str) -> set[str]:
    """Words of four letters or more, a plural s dropped."""
    return {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", text.lower())}


def _vocabulary(what: str, spec: dict) -> set[str]:
    """What an example is made of, in words: its description, its parts' names, its mates' and joints' titles."""
    return _words(" ".join([what, *(p.get("name") or "" for p in spec["parts"]),
                            *(x.get("title", "") for x in spec["mates"] + spec["joints"])]))


def worked_examples(request: str) -> list[tuple[str, dict, list[str]]]:
    """The hand-written systems the model is shown: always the small motor stand, and the larger ones
    whose keywords the request uses. When it uses none, the example that shares the most words with the
    request beyond the stand's own ("bearing", "shaft") is shown for its patterns. Each one builds and passes
    FORGE's checks (tested)."""
    stand = ("a motor on a bracket on a plate, a wheel on its shaft", examples.motor_stand(),
             ["The bracket is sized from the motor's flange by links, so another motor resizes it."])
    more = [
        (GEAR_WORDS, ("a motor, two spur gears and an output shaft in bearings between two plates", examples.gear_reduction(),
                      ["The axes are m (z1 + z2) / 2 apart by an expression, so a tooth-count change moves the shaft.",
                       "The gear is turned half a pitch when its tooth count is even, so a gap meets the pinion's tooth."])),
        (GRIP_WORDS, ("a two-finger gripper: a motor, two equal gears between two plates, a finger screwed to each gear",
                      examples.gripper(), ["Two equal gears turn the fingers opposite ways with no linkage."])),
        (BASE_WORDS, ("a two-wheel robot base: deck, two motor brackets, two motors, two wheels, two skids", examples.robot_chassis(),
                      ["Each bracket's upright is flush with the deck's edge, so the wheels are outside the deck.",
                       "The skids' height is linked to the wheel diameter, so they end 0.5 mm above the ground."])),
    ]
    text = request.lower()
    hit = [ex for words, ex in more if any(w in text for w in words)]
    if not hit:
        asked = _words(request) - _vocabulary(stand[0], stand[1])
        score, _, best = max(((len(asked & _vocabulary(ex[0], ex[1])), -i, ex) for i, (_, ex) in enumerate(more)), key=lambda t: t[:2])
        if score >= 2:      # one shared word is chance
            hit = [(best[0] + "; another machine than the one asked for, shown for its patterns", best[1], best[2])]
    return [stand, *hit]


def first_messages(request: str) -> list[dict]:
    shown = "".join(f"\n\nEXAMPLE ({what}). It builds and passes FORGE's checks:\n"
                    + json.dumps({"spec": spec, "notes": notes}) for what, spec, notes in worked_examples(request))
    return [{"role": "system", "content": RULES + "\n" + catalogue() + shown},
            {"role": "user", "content": "Design this system:\n" + request.strip()}]


def read_reply(text: str) -> tuple[dict | None, list[str], str | None]:
    """(spec, notes, what is wrong with the reply). Accepts the JSON bare or inside a code fence."""
    if not isinstance(text, str) or "{" not in text:
        return None, [], "The answer held no JSON object."
    try:
        obj = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except (ValueError, RecursionError) as e:
        return None, [], f"The answer is not valid JSON ({str(e)[:120]})."
    spec = obj.get("spec") if isinstance(obj, dict) and isinstance(obj.get("spec"), dict) else obj
    if not isinstance(spec, dict) or spec.get("kind") != "system" or not isinstance(spec.get("parts"), list):
        return None, [], 'The JSON has no SystemSpec under "spec" (kind "system" with a list of parts).'
    notes = [str(n)[:300] for n in obj.get("notes", [])[:12]] if isinstance(obj, dict) and isinstance(obj.get("notes"), list) else []
    return spec, notes, None


def declined(text: str) -> str | None:
    """The reason when the model answers that FORGE has no parts for the request ({"cannot": ...}), else None."""
    try:
        obj = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except (ValueError, AttributeError, RecursionError):
        return None
    why = obj.get("cannot") if isinstance(obj, dict) and not obj.get("spec") else None
    return " ".join(why.split())[:300].rstrip(".") if isinstance(why, str) and why.strip() else None


def judge(build: dict) -> list[str]:
    """What the model must fix in a system that built: every failed check, in FORGE's words."""
    return [f"{c['title']}: {c['detail']}" for c in build["checks"] if c["status"] == "fail"]


def design(chat: Callable[[list[dict]], tuple[str, int]], request: str,
           verify: Callable[[dict], tuple[dict | None, list[str]]], emit: Callable[[dict], None] = lambda e: None,
           rounds: int = ROUNDS, max_tokens: int = MAX_TOKENS, deadline: float | None = None) -> dict:
    """Propose, build, check, repair. `chat(messages)` → (reply text, tokens used).
    `verify(spec)` → (build, []) when it builds, (None, reasons) when it does not.
    Returns {ok, build, spec, notes, attempts: [{n, ok, problems}], tokens, stopped_by}."""
    first = first_messages(request)
    messages = first
    attempts: list[dict] = []
    tokens, shown = 0, None
    stopped = None
    for n in range(1, rounds + 1):
        if deadline is not None and time.monotonic() >= deadline:
            stopped = "its time limit"
            break
        emit({"type": "working", "text": "Waiting for the model's proposal" if n == 1 else f"Waiting for the model's repair ({n} of {rounds})"})
        text, used = chat(messages)
        tokens += used
        if why := declined(text):
            stopped = f"the conclusion that FORGE has no parts for this ({why})"
            break
        spec, notes, bad = read_reply(text)
        build, advice = None, []
        if bad:
            problems = [bad]
        elif not (problems := repair.precheck(spec)):      # mistakes a build would only name one kind at a time
            emit({"type": "working", "text": "FORGE is building and checking the proposal"})
            build, problems = verify(spec)
            if build is None:
                advice = repair.explain(problems)
            else:
                problems = judge(build)
                advice = repair.advice(build) if problems else []
                shown = {"build": build, "notes": notes}
        attempts.append({"n": n, "ok": not problems, "built": build is not None, "problems": problems[:8], "advice": advice,
                         "parts": len(spec["parts"]) if spec else 0})
        emit({"type": "attempt", **attempts[-1]})
        if not problems:
            return {"ok": True, "build": build, "notes": notes, "attempts": attempts, "tokens": tokens, "stopped_by": None}
        if tokens >= max_tokens:
            stopped = "its token limit"
            break
        messages = first + [{"role": "assistant", "content": text[:30000]}, {"role": "user", "content": feedback(attempts)}]
    # nothing passed: the last system that built may still be shown, marked as failing
    return {"ok": False, "build": shown["build"] if shown else None, "notes": shown["notes"] if shown else [],
            "attempts": attempts, "tokens": tokens, "stopped_by": stopped or f"its limit of {rounds} proposals"}


def _subject(line: str) -> str:
    """What a line is about, without its numbers: "gear and shaft overlap"."""
    return re.split(r" by [\d.]+| is [\d.]+|: |\. ", line, maxsplit=1)[0]


def feedback(attempts: list[dict]) -> str:
    """What the model is told after a failed proposal. Only its last proposal is sent back with it; of the
    earlier ones it hears only what is still wrong, because an old reason can argue against the present fix."""
    last = attempts[-1]
    out = ["FORGE built and checked that. It is not acceptable yet:", *("- " + p for p in last["problems"])]
    if last["advice"]:
        out += ["What would fix it, measured on your proposal (world axes; one change often fixes several lines; keep the sizes "
                "the request states):", *("- " + a for a in last["advice"])]
    before = {_subject(x) for a in attempts[:-1] for x in a["advice"] or a["problems"]}
    again = [x for x in dict.fromkeys(map(_subject, last["advice"] or last["problems"])) if x in before]
    if again:
        out.append("Reported before and still wrong: " + "; ".join(again) + ". Your last change did not touch the cause. "
                   + ("Do exactly what the line above says about it, with its numbers." if last["advice"] else "Change something else."))
    return "\n".join([*out, "Answer with the whole corrected JSON object."])


# ------------------------------------------------------------------------------- for the route
class Stopped(BaseException):
    """The visitor stopped the run or left."""


async def run(provider, key: str, request: str, build_job: Callable[[dict], Any],
              ended: Callable[[], None] = lambda: None) -> AsyncIterator[dict]:
    """`working` and `attempt` events, then one `done` with what `design` returns plus `error`.
    `build_job(spec)` is a coroutine function that builds in the worker pool. Closing the iterator
    stops the run: a build is cancelled, but a question the model is answering cannot be called back.
    `ended` is called (from any thread) once nothing of the run is left. The key is in one ModelClient for this run and nowhere else."""
    from .. import design_agent
    from ..bench.model import ModelClient, ModelError, QuotaExhausted
    from ..engine import DesignError

    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()
    deadline = time.monotonic() + MAX_SECONDS
    building: list = []   # the build under way

    def emit(ev: dict) -> None:
        if stop.is_set():
            raise Stopped()
        loop.call_soon_threadsafe(q.put_nowait, ev)

    def sleep(s: float) -> None:
        emit({"type": "working", "text": f"Waiting {s:.0f} s for {provider.label}'s rate limit"})
        if stop.wait(min(s, max(0.0, deadline - time.monotonic()))):
            raise Stopped()

    def verify(spec: dict) -> tuple[dict | None, list[str]]:
        fut = asyncio.run_coroutine_threadsafe(build_job(spec), loop)
        building[:] = [fut]
        if stop.is_set():      # it was set before `building` was: nobody else will cancel this one
            fut.cancel()
        try:
            return fut.result(timeout=300), []
        except DesignError as e:
            return None, list(e.errors) or [str(e)]
        except Exception as e:  # noqa: BLE001  busy pool, time-out: said to the model as a reason, by type only
            return None, [f"FORGE could not build it ({type(e).__name__})."]
        finally:
            fut.cancel()      # after a time-out; a finished one stays as it is

    def work() -> None:
        model = ModelClient(provider.base_url, provider.model, key, timeout_s=120.0, max_retries=6, max_wait_s=65.0,
                            sleep=sleep, max_completion_tokens=REPLY_TOKENS)

        def chat(messages: list[dict]) -> tuple[str, int]:
            msg, info = model.chat(messages, [])
            content = msg.get("content")
            if isinstance(content, list):   # some servers answer in parts
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            return model.scrub(content or ""), int((info.get("usage") or {}).get("total_tokens") or 0)

        out: dict = {"type": "done", "ok": False, "build": None, "notes": [], "attempts": [], "tokens": 0,
                     "stopped_by": None, "error": None}
        try:
            out |= design(chat, request, verify, emit, deadline=deadline)
        except Stopped:
            return
        except QuotaExhausted:
            out["error"] = f"{provider.label}'s quota for this key is used up for now. Try again later."
        except ModelError as e:
            out["error"] = design_agent.provider_error(provider, e.status, e.body)
        except BaseException as e:  # noqa: BLE001  only the type is told: the text could hold anything
            out["error"] = f"FORGE hit an internal error ({type(e).__name__}). Try again."
        finally:
            model.close()
        try:
            loop.call_soon_threadsafe(q.put_nowait, out)
        except RuntimeError:  # the server is shutting down
            pass

    def thread() -> None:
        try:
            work()
        finally:
            ended()

    try:
        threading.Thread(target=thread, name="systems-architect", daemon=True).start()
    except BaseException:
        ended()
        raise
    try:
        while True:
            ev = await q.get()
            yield ev
            if ev["type"] == "done":
                return
    finally:
        stop.set()
        for fut in building:
            fut.cancel()
