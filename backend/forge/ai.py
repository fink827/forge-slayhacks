"""Natural-language → validated DesignSpec.

Two interpreters produce the same structured `DesignAction`:
  • LLMInterpreter — Claude with JSON-schema structured outputs (used when an API key is set)
  • llm_compat.CompatInterpreter — an OpenAI-compatible provider (Gemini, Groq, OpenRouter, or the
    server owner's own endpoint) with the same schema, validation and repair loop
  • RuleInterpreter — deterministic regex/keyword parser (offline fallback, always available)

Neither may emit geometry. They only choose a template, parameter values and allowlisted
features; the result is merged onto the current spec and validated by the template before any
CAD runs. Validation/kernel errors are fed back to the LLM for a bounded number of repairs.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import clauses, outbound, people, refusals
from .materials import MATERIALS
from .parsing import axial_stock, fastener_dimensions, spoken_lengths
from .parsing import METRIC_CLEARANCE, METRIC_TAP, NUM, UNIT, ParseContext, shared_lengths, to_mm
from .spec import DesignSpec, resolve
from .templates import TEMPLATES

log = logging.getLogger("forge.ai")

Action = Literal["create", "modify", "unsupported", "clarify", "answer", "simulate", "optimize"]


class ParamUpdate(BaseModel):
    name: str
    value: float | bool | str


class DesignAction(BaseModel):
    action: Action
    template: str = "none"
    name: str = ""
    material: str = ""
    param_updates: list[ParamUpdate] = Field(default_factory=list)
    features_json: str = ""
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    load_n: float = 0.0  # for `simulate` / `optimize`: the load, in newtons
    target_sf: float = 0.0  # for `optimize`: required safety factor (default 2)
    max_deflection_mm: float = 0.0  # for `optimize`: optional stiffness limit (0 = none)


@dataclass
class Interpretation:
    action: DesignAction
    spec: dict | None
    errors: list[str] = field(default_factory=list)
    engine: str = "rules"
    model: str | None = None
    attempts: int = 1
    changes: list[dict] = field(default_factory=list)
    provider: str | None = None  # which AI provider read the request ("anthropic" when None and engine "llm")
    help: dict | None = None  # the offline parser's refusal as a question with buttons (forge/refusals.py)


# ----------------------------------------------------------------------------- spec merge
def apply_action(action: DesignAction, current: dict | None) -> tuple[dict | None, list[str]]:
    if action.action not in ("create", "modify"):
        return None, []
    errors: list[str] = []
    if action.action == "modify" and current and action.template in ("none", "", current["template"]):
        spec = json.loads(json.dumps(current))
    else:
        tid = action.template if action.template in TEMPLATES else (current or {}).get("template")
        if tid not in TEMPLATES:
            return None, [f"Template '{action.template}' is not supported. Supported: {', '.join(TEMPLATES)}"]
        tpl = TEMPLATES[tid]
        spec = DesignSpec(template=tid, name=action.name or tpl.name, material=tpl.default_material,
                          params=tpl.defaults()).model_dump()
    tpl = TEMPLATES[spec["template"]]
    known = {p.name for p in tpl.params}
    for u in action.param_updates:
        if u.name not in known:
            errors.append(f"Unknown parameter '{u.name}' for {tpl.name}.")
            continue
        spec["params"][u.name] = u.value
    if action.name and action.action == "create":
        spec["name"] = action.name[:120]
    if action.material:
        if action.material not in MATERIALS:
            errors.append(f"Unknown material '{action.material}'.")
        else:
            spec["material"] = action.material
    if action.features_json.strip():
        try:
            feats = json.loads(action.features_json)
            if not isinstance(feats, list):
                raise ValueError("features must be a list")
            spec["features"] = feats
        except Exception as e:
            errors.append(f"features_json is not a valid JSON list: {e}")
    if errors:
        return spec, errors
    try:
        rd = resolve(spec)
    except Exception as e:
        return spec, [str(e)]
    if not rd.ok:
        return spec, rd.errors
    return rd.canonical(), []


def diff_specs(old: dict | None, new: dict | None) -> list[dict]:
    if not new:
        return []
    if not old or old.get("template") != new.get("template"):
        return [{"param": "template", "label": "Template", "from": old and old.get("template"),
                 "to": new["template"]}]
    tpl = TEMPLATES[new["template"]]
    out = []
    for p in tpl.params:
        a, b = old["params"].get(p.name, p.default), new["params"].get(p.name, p.default)
        if a != b:
            out.append({"param": p.name, "label": p.label, "from": a, "to": b, "unit": p.unit})
    if old.get("material") != new.get("material"):
        out.append({"param": "material", "label": "Material", "from": old.get("material"),
                    "to": new.get("material")})
    if old.get("features") != new.get("features"):
        out.append({"param": "features", "label": "Features",
                    "from": len(old.get("features") or []), "to": len(new.get("features") or [])})
    return out


# ----------------------------------------------------------------------------- catalog
def catalog_text(compact: bool = False) -> str:
    """The template catalog for the model's instructions. `compact` leaves out each parameter's
    description and puts a template's parameters on one line (about half the tokens), for free
    tiers whose per-minute token limit is smaller than the full catalog (Groq: 8K tokens/minute)."""
    lines = []
    for t in TEMPLATES.values():
        lines.append(f"## template `{t.id}` — {t.name}\n{t.description}")
        if compact:
            ps = []
            for p in t.params:
                rng = (f" {p.min:g}–{p.max:g}" if p.kind in ("float", "int") else
                       f" {'|'.join(map(str, p.options))}" if p.kind == "enum" else f" {p.kind}")
                ps.append(f"{p.name}{rng}{' ' + p.unit if p.unit and p.kind in ('float', 'int') else ''} (={p.default!r})")
            lines.append("params: " + "; ".join(ps))
        for p in ([] if compact else t.params):
            rng = ""
            if p.kind in ("float", "int"):
                rng = f" range [{p.min:g}, {p.max:g}]"
            if p.kind == "enum":
                rng = f" one of {list(p.options)}"
            lines.append(f"- `{p.name}` ({p.kind}{', ' + p.unit if p.unit else ''}){rng}, default "
                         f"{p.default!r}: {p.description or p.label}")
        if getattr(t, "supports_features", False):
            lines.append(
                "- features (only for `custom`): ordered list of objects, each with an `op`:\n"
                "  {op:'hole', x, y, diameter, depth(0=through)} · "
                "{op:'threaded_hole', x, y, size:'m2'…'m24' (ISO coarse), depth(0=through), clearance, "
                "countersink} (real helical internal thread) · "
                "{op:'circular_holes', count, pcd, diameter, depth, start_angle, cx, cy} · "
                "{op:'grid_holes', rows, cols, spacing_x, spacing_y, diameter, depth} · "
                "{op:'pocket', x, y, length, width, depth, corner_radius} · "
                "{op:'slot', x, y, length, width, angle, depth} · "
                "{op:'boss', x, y, diameter, height, hole_diameter} · "
                "{op:'revolve', profile:[[r,z],...] (3–64 points, closed polygon, r ≥ 0 = distance "
                "from the vertical axis), mode:'add'|'cut', angle (≤360), cx, cy} · "
                "{op:'text', text, x, y, z, height:5.6–100, depth:0.2–20, mode:'add'|'cut', centered:true} "
                "(once per part on flat XY face at z, add up or cut down, false anchors lower left. "
                "1–32 characters A-Z a-z 0-9 space . , ! ? & - ' # + / : ♥. Preserve spelling, tell the user "
                "letters print in capitals. Width = (6 × character count − 1) × height / 7.) · "
                "{op:'linear_pattern', target (1-based index of an EARLIER hole/threaded_hole/pocket/slot/boss), "
                "count, dx, dy, count2, dx2, dy2} · "
                "{op:'loft', sections:[{z, shape:'circle'|'rect', diameter | length+width, corner_radius, x, y}, …] "
                "(2–8, z increasing), ruled, mode:'add'|'cut'} · "
                "{op:'sweep', path:[[x,y,z],…] (2–32 points), path_type:'polyline'|'spline', bend_radius "
                "(polyline corners), profile:'circle'|'rect', diameter, inner_diameter (tube), width, height, "
                "mode:'add'|'cut'} · "
                "{op:'shell', thickness, open:'top'|'bottom'|'both'|'none'} · "
                "{op:'fillet'|'chamfer', edges:'vertical'|'top'|'bottom'|'all', size}. "
                "Coordinates are mm on the top face, origin at the part centre. For turned/"
                "axisymmetric parts (knobs, bushings, spools) set base_shape 'revolve' and make the "
                "first feature a revolve with mode 'add' whose profile is the half cross-section. For "
                "tapers, ducts and rectangle↔circle transitions set base_shape 'loft' (first feature a "
                "loft, mode 'add'); for bent tubes, handles and rails set base_shape 'sweep'.")
        lines.append("")
    lines.append("## materials\n" + ", ".join(f"`{k}` ({v['name']}, {v['density']} g/cm³)"
                                              for k, v in MATERIALS.items()))
    return "\n".join(lines)


SYSTEM_PROMPT = """You are FORGE's design interpreter, a senior mechanical engineer who turns \
natural-language requests into structured parametric CAD actions.

You never write geometry or code. You choose one of FORGE's parametric templates and set its \
parameters; FORGE's deterministic OpenCascade kernel builds the part and validates it.

Rules:
- All dimensions are millimetres. Convert inches (×25.4) and cm (×10).
- `create` starts a new design: pick the best template and set every value the user stated, \
plus sensible engineering choices for anything implied (e.g. "rubber tire" → tire_groove true). \
- `modify` edits the current design: put ONLY the parameters that change in param_updates and \
leave every other parameter (especially shaft interfaces) untouched. Compute relative changes \
from the current values ("20% wider" with width 15 → 18). If the user names a feature the \
current template supports, enable it via its parameters.
- Set related parameters consistently so the result is valid (e.g. widening a wheel may not \
need groove changes; adding mounting holes needs a bolt circle that fits between bore and rim).
- Standard sizes: M2 clearance 2.4, M2.5 2.9, M3 3.4, M4 4.5, M5 5.5 mm; M3 tap drill 2.5 mm. \
NEMA17 bolt square 31 mm, pilot Ø22 mm; NEMA23 47.14 mm, pilot Ø38.1 mm.
- Use the `custom` template only when no specialised template fits and the part is a \
prismatic block/cylinder/tube or an axisymmetric (revolved) body with holes, pockets, slots, \
bosses, tapped (threaded) holes, revolved grooves, lofts (tapers/transitions), sweeps (bent \
tubes, channels), linear patterns, a shell, fillets or chamfers. For \
custom, features_json must contain the COMPLETE feature list as a JSON array string; otherwise \
use "".
- Threads: ISO metric coarse threads are real geometry — bolts, threaded rods and nuts via \
`threaded_fastener`, tapped holes via the custom `threaded_hole` op. Helical gears: set \
`helix_angle` (spur_gear / gear_pair). Fine or non-metric threads are not supported.
- If the request needs geometry FORGE cannot represent (organic/freeform surfaces, \
sheet-metal bends, multi-part mechanisms beyond the templates), use action `unsupported` and \
explain precisely what is missing and the closest supported alternative. Never pretend.
- Use `clarify` only when a critical dimension is truly ambiguous; otherwise assume and list \
assumptions. Use `answer` for questions about the current design that need no change.
- Use `simulate` when the user asks whether the current part can carry a load, how strong it \
is, or for a stress/FEA check: set `load_n` to the load in newtons (kg × 9.81, lbf × 4.448; \
50 if unstated, and say so in assumptions) and template "none". FORGE then runs a real \
linear-static FEA with suggested supports; never guess the outcome yourself.
- Use `optimize` when the user wants the part as light/thin as possible while still carrying a \
load ("lightest bracket that holds 5 kg with a safety factor of 2"): set `load_n` and \
`target_sf` (2 if unstated), and `max_deflection_mm` if the user limits deflection/stiffness \
(else 0). FORGE sizes the part's main thickness with repeated FEA.
- `explanation`: 1–3 sentences, engineer-to-engineer, describing what you set and why.
- `template`: the template id, or "none" for unsupported/clarify/answer/simulate.
- `load_n`: 0 unless the action is `simulate` or `optimize`; `target_sf` and `max_deflection_mm`: 0 \
unless `optimize`.
- `material`: a material id or "" to keep the current/default one.

# Template catalog
"""


def action_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "template", "name", "material", "param_updates", "features_json",
                     "explanation", "assumptions", "warnings", "load_n", "target_sf", "max_deflection_mm"],
        "properties": {
            "action": {"type": "string", "enum": ["create", "modify", "unsupported", "clarify", "answer", "simulate", "optimize"]},
            "load_n": {"type": "number"},
            "target_sf": {"type": "number"},
            "max_deflection_mm": {"type": "number"},
            "template": {"type": "string", "enum": list(TEMPLATES) + ["none"]},
            "name": {"type": "string"},
            "material": {"type": "string", "enum": list(MATERIALS) + [""]},
            "param_updates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "value"],
                    "properties": {
                        "name": {"type": "string"},
                        "value": {"anyOf": [{"type": "number"}, {"type": "boolean"}, {"type": "string"}]},
                    },
                },
            },
            "features_json": {"type": "string"},
            "explanation": {"type": "string"},
            "assumptions": {"type": "array", "items": {"type": "string"}},
            "warnings": {"type": "array", "items": {"type": "string"}},
        },
    }


# ----------------------------------------------------------------------------- LLM
def llm_config() -> dict:
    from . import llm_compat

    key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    disabled = os.environ.get("FORGE_LLM", "auto").lower() in ("off", "rules", "0", "false")
    byok = os.environ.get("FORGE_ALLOW_BYOK", "true").lower() not in ("0", "false", "off", "no")
    compat = llm_compat.allowed()
    # With FORGE_LLM_BASE_URL set, FORGE_LLM_MODEL names the model at that endpoint, so Claude's
    # model then comes from FORGE_ANTHROPIC_MODEL (unchanged behaviour when no base URL is set).
    claude = (os.environ.get("FORGE_ANTHROPIC_MODEL") or
              (None if "custom" in compat else os.environ.get("FORGE_LLM_MODEL")) or "claude-opus-5-5")
    server = "anthropic" if key else "custom" if "custom" in compat else None
    return {"provider": "anthropic", "configured": bool(server) and not disabled,
            "byok": byok and not disabled,
            "model": claude,
            "effort": os.environ.get("FORGE_LLM_EFFORT", "low"),
            "server_provider": server if not disabled else None,
            "server_model": (claude if server == "anthropic" else compat["custom"].model if server else None),
            "providers": [{"id": "anthropic", "label": "Anthropic Claude", "model": claude, "key_hint": "sk-ant-…",
                           "keys_url": "https://console.anthropic.com/settings/keys",
                           "free_tier": "Paid: usage is billed to your Anthropic account.", "key_optional": False}]
                         + [p.public() for p in compat.values()]}


_KEY_RE = re.compile(r"^sk-ant-[A-Za-z0-9_\-]{20,250}$")


def valid_user_key(key: str | None) -> bool:
    """Shape check for a visitor-supplied key. The key itself is never logged or stored."""
    return bool(key) and bool(_KEY_RE.match(key.strip()))


class LLMError(Exception):
    pass


class LLMInterpreter:
    schema: dict | None = None  # the reply's JSON schema; None = a DesignAction

    def __init__(self, api_key: str | None = None) -> None:
        import anthropic

        self._anthropic = anthropic
        self.user_key = bool(api_key)
        # A visitor's own key is used for this request only; otherwise the server's env key.
        self.client = outbound.anthropic_client(api_key.strip() if api_key else None, timeout=90.0, max_retries=2)
        cfg = llm_config()
        self.model, self.effort = cfg["model"], cfg["effort"]
        self.system = SYSTEM_PROMPT + catalog_text()
        # token usage summed over every call this interpreter makes (for evals / cost reports)
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0, "calls": 0}

    def _text(self, messages: list[dict]) -> str:
        """One call; the reply's text, which should be JSON for the schema."""
        a = self._anthropic
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            output_config={"effort": self.effort,
                           "format": {"type": "json_schema", "schema": self.schema or action_schema()}},
        )
        try:
            try:
                # Server-side refusal fallback (routes a declined request to a fallback model).
                resp = self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            except a.BadRequestError as e:  # the provider's text is not logged: only its status
                log.warning("fallback-enabled request rejected (%s); retrying without fallbacks", e.status_code)
                resp = self.client.messages.create(**kwargs)
        except a.AuthenticationError as e:
            raise LLMError("The Anthropic API key was rejected.") from e
        except a.PermissionDeniedError as e:
            raise LLMError(f"This API key cannot use model {self.model}.") from e
        except a.RateLimitError as e:
            raise LLMError("The AI service is rate-limited; try again shortly.") from e
        except a.APIConnectionError as e:
            raise LLMError("Could not reach the AI service.") from e
        except a.APIStatusError as e:
            raise LLMError(f"AI service error ({e.status_code}).") from e
        if resp.stop_reason == "refusal":
            raise LLMError("The AI model declined this request.")
        if resp.stop_reason == "max_tokens":
            raise LLMError("The AI response was truncated.")
        u = getattr(resp, "usage", None)
        if u is not None:
            self.usage["calls"] += 1
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                self.usage[k] += int(getattr(u, k, 0) or 0)
        return next((b.text for b in resp.content if b.type == "text"), "")

    def _call(self, messages: list[dict]) -> DesignAction:
        text = self._text(messages)
        try:
            return DesignAction.model_validate(json.loads(text))
        except Exception as e:
            raise LLMError(f"AI returned malformed output: {e}") from e

    def interpret(self, message: str, current: dict | None, history: list[dict],
                  max_repairs: int = 2) -> Interpretation:
        ctx = ("Current design spec (JSON):\n" + json.dumps(current, indent=1)
               if current else "There is no current design yet.")
        convo = "\n".join(f"{m['role']}: {m['content']}" for m in history[-8:])
        user = (f"{ctx}\n\nRecent conversation:\n{convo or '(none)'}\n\nNew request:\n{message}")
        messages: list[dict] = [{"role": "user", "content": user}]
        attempts = 0
        while True:
            attempts += 1
            action = self._call(messages)
            spec, errors = apply_action(action, current)
            if not errors or attempts > max_repairs:
                return Interpretation(action, spec if not errors else None, errors, "llm", self.model,
                                      attempts, diff_specs(current, spec) if not errors else [])
            messages += [
                {"role": "assistant", "content": action.model_dump_json()},
                {"role": "user", "content": "FORGE validation rejected that spec:\n- " +
                 "\n- ".join(errors) + "\nReturn a corrected action that satisfies every "
                 "constraint (keep the user's stated values where physically possible)."},
            ]

    def repair_after_kernel_error(self, message: str, current: dict | None, failed: dict,
                                  kernel_errors: list[str]) -> Interpretation:
        prompt = (f"Current design spec:\n{json.dumps(current) if current else 'none'}\n\n"
                  f"Request: {message}\n\nYour previous spec:\n{json.dumps(failed)}\n\n"
                  "The CAD kernel failed to build it:\n- " + "\n- ".join(kernel_errors) +
                  "\nReturn a corrected action (smaller fillets/chamfers or adjusted dimensions).")
        action = self._call([{"role": "user", "content": prompt}])
        spec, errors = apply_action(action, current)
        return Interpretation(action, spec if not errors else None, errors, "llm", self.model, 2,
                              diff_specs(current, spec) if not errors else [])


# ----------------------------------------------------------------------------- rule-based
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a dozen": 12,
             "dozen": 12, "a pair of": 2, "a couple of": 2, "a single": 1, "single": 1}
CREATE_WORDS = ("design", "create", "make", "generate", "build", "model", "new", "need", "want",
                "give me", "draw", "produce")
MATERIAL_WORDS = {"pla": "pla", "petg": "petg", "abs": "abs", "asa": "asa", "nylon": "nylon",
                  "pa12": "nylon", "tpu": "tpu", "rubber": None, "polycarbonate": "pc",
                  "delrin": "pom", "pom": "pom", "aluminium": "al6061", "aluminum": "al6061",
                  "stainless": "ss304", "steel": "steel1018", "brass": "brass"}
SCALE_WORDS = {
    "wider": ("width", 1), "narrower": ("width", -1), "thicker": ("thickness", 1),
    "thinner": ("thickness", -1), "taller": ("height", 1), "shorter": ("height", -1),
    "longer": ("length", 1), "larger": ("size", 1), "bigger": ("size", 1),
    "smaller": ("size", -1), "deeper": ("depth", 1), "shallower": ("depth", -1),
}
# which concrete parameter a generic dimension word maps to, per template
DIM_MAP = {
    "wheel": {"width": "width", "thickness": "width", "size": "diameter", "height": "width",
              "length": "width", "depth": "tire_groove_depth", "diameter": "diameter"},
    "bracket": {"width": "width", "thickness": "thickness", "size": "*", "height": "upright_height",
                "length": "base_length"},
    "enclosure": {"width": "width", "thickness": "wall", "size": "*", "height": "height",
                  "length": "length", "depth": "height"},
    "spur_gear": {"width": "face_width", "thickness": "face_width", "size": "module",
                  "length": "face_width", "height": "face_width"},
    "shaft_coupler": {"width": "outer_diameter", "thickness": "outer_diameter", "length": "length",
                      "size": "*", "diameter": "outer_diameter", "height": "length"},
    "mounting_plate": {"width": "width", "thickness": "thickness", "length": "length", "size": "*",
                       "height": "thickness"},
    "custom": {"width": "width", "thickness": "height", "length": "length", "height": "height",
               "size": "*", "diameter": "diameter"},
    "gear_pair": {"width": "face_width", "thickness": "face_width", "size": "module", "height": "face_width"},
    "timing_pulley": {"width": "belt_width", "thickness": "hub_length",
                      "length": "hub_length", "height": "hub_length"},
    "bearing_housing": {"thickness": "wall", "width": "wall", "size": "wall"},
    "snap_fit": {"thickness": "thickness", "width": "width", "length": "length"},
    "hinge": {"length": "length", "width": "leaf_width", "thickness": "thickness"},
    "standoff": {"length": "length", "height": "length"},
    "sheet_metal_bracket": {"width": "width", "thickness": "thickness"},
    "motor_mount": {"thickness": "plate_thickness", "width": "width"},
    "threaded_fastener": {"length": "length"},
    "belt_drive": {"width": "belt_width"},
}
SCALE_ALL = {
    "bracket": ("base_length", "upright_height", "width"),
    "enclosure": ("length", "width", "height"),
    "shaft_coupler": ("length", "outer_diameter"),
    "mounting_plate": ("length", "width"),
    "custom": ("length", "width", "height", "diameter"),
}


# Circuit boards a box can be sized for: PCB outline length × width in mm, from the makers' own
# specs (checked 2026-11-30): Arduino Uno R3 68.6 × 53.4 and Mega 2560 101.52 × 53.3
# (store.arduino.cc / docs.arduino.cc tech specs), Nano 45 × 18 (docs.arduino.cc/hardware/nano);
# Raspberry Pi 4 Model B and 5 "approximately 85 × 56" (raspberrypi.com documentation), Zero and
# Zero 2 W 65 × 30 (raspberrypi.com), Pico 51 × 21 (Pico datasheet). Connectors that overhang the
# board's edge are not part of these sizes. First match wins, so the specific names come first.
BOARDS = [
    (r"arduino\s+mega(?:\s*2560)?(?:\s*r(?:ev)?3)?|\bmega\s*2560", "Arduino Mega 2560", 101.52, 53.3),
    (r"arduino\s+nano", "Arduino Nano", 45.0, 18.0),
    (r"arduino(?:\s+uno)?(?:\s*r(?:ev)?3)?|\buno\b(?:\s*r(?:ev)?3)?", "Arduino Uno R3", 68.6, 53.4),
    (r"(?:raspberry\s+)?pi\s+zero(?:\s*2)?(?:\s*w\b)?", "Raspberry Pi Zero", 65.0, 30.0),
    (r"(?:raspberry\s+)?pi\s+pico(?:\s*2)?(?:\s*w\b)?", "Raspberry Pi Pico", 51.0, 21.0),
    (r"raspberry\s+pi(?:\s*[345](?:\s*model\s*b\+?|\s*b\+?)?)?|\bpi\s*[45]\b", "Raspberry Pi (4 or 5, Model B size)", 85.0, 56.0),
]
BOARD_CLEARANCE = 2.0  # mm between the board and the walls, and between its ends and the lid-screw bosses


# Questions about the current design ("what is the mass?", "how big is it?"): the chat route answers
# them from the design's own measurements (the CAD kernel's exact volume, mass, bounding box), so no
# interpreter changes or guesses anything. A request that asks for a change is never one of them.
_QUESTION = re.compile(r"^\s*(?:what|what's|whats|how|which|tell\s+me|show\s+me|give\s+me)\b|\?\s*$")
_EDIT_VERBS = re.compile(r"\b(?:make|change|set|add|remove|reduce|increase|decrease|lower|raise|turn|put|scale|"
                         r"resize|lighten|thicken|cut|drill|round|chamfer|fillet|hold|holds|support|carry|withstand|"
                         r"load|optimi[sz]e|fix|design|create|build)\b")
MEASURE_QUESTIONS = [  # (what is asked, how it is asked)
    ("mass", r"\bmass\b|\bweigh(?:t|s)?\b|\bhow\s+heavy\b"),
    ("volume", r"\bvolume\b"),
    ("size", r"\bhow\s+(?:big|large)\b|\bdimensions\b|\b(?:the|its|and)\s+(?:overall\s+)?(?:size|width|length|height)\b|"
             r"\bwhat\s+size\s+is\s+(?:it|this)\b|"
             r"\bhow\s+(?:tall|wide|long|high)\s+is\s+(?:it|this|the\s+(?:part|design|model|thing|object|bracket|box|case|enclosure|gear|wheel|pulley|stand|hook))\b"),
    ("area", r"\bsurface\s+area\b"),
    ("material", r"\b(?:what|which)\s+material\b|\bmade\s+(?:of|from)\b"),
    ("filament", r"\bfilament\b|\bhow\s+much\s+(?:plastic|material)\b"),
]


# Chat words that aren't design requests (judge-pass log #22: "undo that" and "thanks!" got "I couldn't
# identify a supported change"). The whole message must be the command, so "undo the fillet" or
# "thanks, now make it wider" still go to the interpreter.
_POLITE = r"(?:\s*,?\s*please)?"
CHAT_COMMANDS = [
    ("undo", re.compile(r"^\s*(?:please\s+)?(?:undo|revert|go\s+back|take\s+(?:that|it)\s+back)"
                        r"(?:\s+(?:that|it|this|(?:the\s+)?last\s+(?:change|edit|step)))?" + _POLITE + r"[\s.!]*$", re.I)),
    ("redo", re.compile(r"^\s*(?:please\s+)?redo(?:\s+(?:that|it|this))?" + _POLITE + r"[\s.!]*$", re.I)),
    ("thanks", re.compile(r"^\s*(?:thanks|thank\s+you|thx|ty|cheers)(?:\s+(?:so\s+much|a\s+lot|very\s+much))?"
                          r"(?:\s*,?\s*(?:forge|claude))?[\s.!]*$", re.I)),
    ("hello", re.compile(r"^\s*(?:hi|hello|hey|good\s+(?:morning|afternoon|evening))(?:\s+(?:there|forge|claude))?[\s.!]*$", re.I)),
]


def chat_command(message: str) -> str | None:
    """'undo', 'redo', 'thanks' or 'hello' when the whole message is that, else None."""
    for name, rx in CHAT_COMMANDS:
        if rx.match(message):
            return name
    return None


# The chat gate lives in forge/chat_gate.py, outside the parser's vocabulary (see there).
from . import chat_gate  # noqa: E402
permits_action = chat_gate.permits_action


def measurement_question(message: str) -> list[str]:
    """What a question about the current design asks for ("mass", "size", …), in this order; [] when
    it is not such a question (then it goes to the interpreter as before)."""
    t = message.lower().strip()
    if len(t) > 160 or not _QUESTION.search(t) or _EDIT_VERBS.search(t):
        return []
    return [k for k, pat in MEASURE_QUESTIONS if re.search(pat, t)]


BORE_NOUN = (r"(?:(?:(?:d[\s-]?shaped|double[\s-]?d|hex|round|motor)\s*)*(?:d[\s-]?shaft|shaft|bore|axle)"
             r"|(?:d[\s-]?shaped|double[\s-]?d|hex|round)\s+hole)")


GENERIC_DIM_WORDS = {"width", "wide", "thick", "thickness", "height", "tall", "length", "long", "size",
                     "diameter", "deep", "depth", "thicker", "thinner", "rounded", "round", "od"}


# The parameter-name endings each relative word's dimension can change ("hub_extension" is a
# length, "gusset_thickness" a thickness, "hub_diameter" neither: "make the hub longer" changed the
# hub's diameter, and "make the gusset thicker" the plate's thickness, judge-pass log #68). A round
# thing made wider or thicker gets a bigger diameter ("make the hub wider", "a thicker shaft").
DIM_ENDINGS = {"width": ("width", "diameter"), "thickness": ("thickness", "wall", "diameter"),
               "height": ("height", "length", "extension"), "length": ("length", "extension", "height"),
               "depth": ("depth",)}
SIZE_ENDINGS = ("width", "thickness", "wall", "height", "length", "extension", "depth", "diameter")


def _named_target(tpl, t: str, word: str, dim: str | None = None) -> str | None:
    """'make the HUB bigger' / 'a deeper TIRE GROOVE' → the float parameter that phrase names.
    With the word's `dim` ("length" for "longer"), a size of another kind is never chosen, and a
    parameter named "<part> <dim>" is found by its part alone ("the gusset" → gusset_thickness)."""
    m = re.search(rf"\b{word}\b", t)
    before = re.split(r"\b(?:and|with|make|it|by|is|so)\b|[.,;]", t[max(0, m.start() - 40):m.start()])[-1]
    after = re.split(r"\b(?:and|with|than|by|so)\b|[.,;]", t[m.end():m.end() + 30])[0]
    best = None
    want = DIM_ENDINGS.get(dim or "")
    for p in tpl.params:
        if p.kind != "float":
            continue
        parts = p.name.split("_")
        if want and parts[-1] in SIZE_ENDINGS and parts[-1] not in want:
            continue
        own = [" ".join(parts[:-1])] if want and parts[-1] in want and len(parts) > 1 else []
        for alias in (p.name.replace("_", " "), *p.aliases, *own):
            if alias in GENERIC_DIM_WORDS or len(alias) < 3:
                continue
            for seg in (before, after):
                if re.search(rf"\b{re.escape(alias)}s?\b", seg) and (best is None or len(alias) > best[0]):
                    best = (len(alias), p.name)
    if not best and (dim in (None, "size", "width")) and (hm := re.search(r"\b(?:([a-z]+)\s+)?holes?\b", before + " " + after)):
        kind = {"centre": "center"}.get(hm.group(1) or "", hm.group(1) or "")
        own = f"{kind}_hole_diameter"
        if any(p.name == own for p in tpl.params):
            return own  # "bigger mounting holes"
        if kind in ("", "the", "its", "bigger", "larger", "smaller", "wider", "all", "center", "middle", "central", "main") and HOLE_PARAM.get(tpl.id):
            return HOLE_PARAM[tpl.id]  # "make the hole bigger" on a wheel is its bore, not the wheel
    return best[1] if best else None


_FEATURES = "tooth teeth handle spout knuckle hook arm finger button lid flange hub spoke rim tire groove tread fin rib gusset boss slot vent leaf leaves pin magnet jaw wing tail ear head foot".split()


def _part_it_lacks(tpl, t: str, word: str) -> str | None:
    """"make the TOOTH bigger" with a bracket open: a named thing this part does not have. None for the whole part or a size it has."""
    m = re.search(rf"\b(?:make|get|have|want)\s+(?:the|its|that|those|these)\s+((?:[a-z]+\s+)?[a-z]+)\s+(?:a (?:bit|little)\s+|much\s+|slightly\s+|even\s+)?{word}\b", t)
    if not m:
        return None
    own = " ".join([tpl.id, tpl.name, *[f"{p.name} {p.label} {' '.join(p.aliases)} {p.group}" for p in tpl.params]]).lower().replace("_", " ")
    thing = m[1].split()[-1]
    return m[1] if (thing in _FEATURES or thing.rstrip("s") in _FEATURES) and not {thing.rstrip("s"), thing.rstrip("s") + "s"} & set(re.findall(r"[a-z]+", own)) and not (
        tpl.id == "spur_gear" and thing == "tooth") else None


# "the hole" on a part with one obvious hole: which diameter "make the hole bigger" / "the hole 6 mm" means
HOLE_PARAM = {"wheel": "bore_diameter", "spur_gear": "bore_diameter", "timing_pulley": "bore_diameter",
              "mounting_plate": "corner_hole_diameter", "enclosure": "screw_hole_diameter"}

# "reduce the width by 10 mm", "add 2 mm to the diameter", "cut 5 mm off the height", "make the base
# 10 mm shorter": a change BY an amount. Read first and taken out of the text, because the general
# rules read "width … 10 mm" as "set the width to 10 mm" (found 2026-12-06: the width went 30 → 10).
_AMT = r"(?<![a-wyz\d.])(\d+(?:\.\d+)?)\s*(%|percent|mm|millimet(?:er|re)s?|cm|in(?:ch(?:es)?)?\b|\")?"
_NOUN = r"((?:[a-z]+[ -]){0,3}?[a-z]+)"
_UP = ("increase", "raise", "grow", "extend", "lengthen", "widen", "thicken", "enlarge")
_DOWN = ("decrease", "reduce", "shrink", "shorten", "lower", "narrow", "thin")
_VERB_DIM = {"lengthen": "length", "extend": "length", "shorten": "length", "widen": "width", "narrow": "width",
             "thicken": "thickness", "thin": "thickness", "raise": "height", "lower": "height"}
_DIM_WORD = {"length": "longer", "width": "wider", "thickness": "thicker", "height": "taller"}
_REL = "|".join(SCALE_WORDS)
_DELTA_RULES = (
    (re.compile(rf"\b({'|'.join(_UP + _DOWN)})\s+(?:the\s+|its\s+)?{_NOUN}\s+by\s+{_AMT}"), "verb"),
    (re.compile(rf"\b(add)\s+{_AMT}\s+(?:more\s+)?(?:to|onto)\s+(?:the\s+|its\s+)?{_NOUN}\b"), "add"),
    (re.compile(rf"\b(subtract|remove|cut|take|shave|trim)\s+{_AMT}\s+(?:off\s+of|off|from)\s+(?:the\s+|its\s+)?{_NOUN}\b"), "cut"),
    (re.compile(rf"\b(?:the|its)\s+{_NOUN}\s+(?:by\s+)?{_AMT}\s*({_REL})\b"), "rel"),
)


def _delta_param(tpl, noun: str, dim: str | None) -> str | None:
    """The parameter a change-by-an-amount names ('the base' + length → base_length), or None."""
    noun = re.sub(r"^(?:overall|total|whole|outer|outside)\s+", "", noun.strip().replace("-", " "))
    by_name = {p.name: p for p in tpl.params}
    dmap = DIM_MAP.get(tpl.id, {})
    if noun in ("it", "this", "that", "part", "the part", "whole thing", "thing"):
        got = dmap.get(dim or "")
        return got if got in by_name else None
    want = DIM_ENDINGS.get(dim or "")
    for p in tpl.params:
        end = p.name.split("_")[-1]
        if want and end in SIZE_ENDINGS and end not in want:
            continue  # "the leaves 10% thicker": the leaves' WIDTH is not what gets thicker
        if p.kind in ("float", "int") and noun in (p.name.replace("_", " "), *p.aliases) and noun not in GENERIC_DIM_WORDS:
            return p.name
    last = noun.split()[-1]
    if len(noun.split()) == 1 and dmap.get(last) in by_name:
        return dmap[last]
    if noun in by_name and by_name[noun].kind in ("float", "int"):
        return noun
    for d in ([dim] if dim else [None, "length", "width", "thickness", "height"]):
        w = _DIM_WORD.get(d or "", "bigger")
        got = _named_target(tpl, f" {noun} {w} ", w, d)
        if got:
            return got
    if re.fullmatch(r"holes?|hole diameter|hole size", noun) and HOLE_PARAM.get(tpl.id) in by_name:
        return HOLE_PARAM[tpl.id]
    return None


def _deltas(t: str, tpl) -> tuple[str, list[tuple[str, int, float, str]]]:
    """Takes changes-by-an-amount out of `t`: (parameter, sign, amount, unit or '%')."""
    out: list[tuple[str, int, float, str]] = []
    for rx, kind in _DELTA_RULES:
        pos = 0
        while (m := rx.search(t, pos)):
            pos = m.end()
            if kind == "verb":
                verb, noun, amt, unit = m.group(1), m.group(2), m.group(3), m.group(4)
                sign, dim = (1 if verb in _UP else -1), _VERB_DIM.get(verb)
            elif kind in ("add", "cut"):
                amt, unit, noun = m.group(2), m.group(3), m.group(4)
                sign, dim = (1 if kind == "add" else -1), None
            else:
                noun, amt, unit, word = m.group(1), m.group(2), m.group(3), m.group(4)
                dim, sign = SCALE_WORDS[word]
                if not unit:
                    continue  # "the teeth 20 bigger" is not a size change
            if kind != "rel" and not unit and re.match(r"\s*(?:teeth|holes?|slots?|ribs?|spokes?|grooves?)\b", t[m.end():]):
                continue
            noun = re.split(r"\b(?:make|making|made|and|then|please|of)\b", noun)[-1].strip()
            target = _delta_param(tpl, noun, dim) if noun else None
            if not target:
                continue
            pct = unit in ("%", "percent")
            out.append((target, sign, float(amt), "%" if pct else (unit or "mm")))
            t = t[:m.start()] + " " + t[m.end():]
            pos = m.start()
    return t, out


SNUM = r"(-?\d+(?:\.\d+)?)"


def _position(after: str) -> tuple[float, float]:
    """'at x=10 y=-5', 'at (10, -5)', 'at 10, -5 mm' right after a feature → its XY centre."""
    m = (re.match(rf"\s*(?:centred |centered )?at\s*\(?\s*x\s*[=:]?\s*{SNUM}\s*(?:mm)?\s*,?\s*(?:and\s+)?y\s*[=:]?\s*{SNUM}", after)
         or re.match(rf"\s*at\s*\(?\s*{SNUM}\s*(?:mm)?\s*,\s*{SNUM}\s*\)?", after))
    return (float(m.group(1)), float(m.group(2))) if m else (0, 0)


def cur_val(updates: dict, base: dict, name: str) -> Any:
    return updates.get(name, base.get(name))


def _n_new(act, changes: list[dict]) -> int:
    for c in changes:
        if c.get("label") == "Features":
            try:
                return max(int(c["to"]) - int(c["from"]), 0)
            except (TypeError, ValueError):
                return 0
    return 0


def _describe_op(f: dict) -> str:
    op = f.get("op")
    at = f" at ({f.get('x', 0):g}, {f.get('y', 0):g})" if f.get("x") or f.get("y") else ""
    if op == "hole":
        return f"a Ø{f['diameter']:g} mm {'through ' if not f.get('depth') else ''}hole{at}"
    if op == "threaded_hole":
        return (f"an {f['size'].upper()} tapped hole" + (f" {f['depth']:g} mm deep" if f.get("depth") else " (through)")
                + at)
    if op == "pocket":
        return f"a {f['length']:g} × {f['width']:g} × {f['depth']:g} mm pocket{at}"
    if op == "slot":
        return f"a {f['length']:g} × {f['width']:g} mm slot{at}"
    if op == "text":
        return f"“{f['text']}” in capitals{at}"
    if op == "linear_pattern":
        return f"a ×{f['count']} pattern of feature {f['target']}"
    if op == "grid_holes":
        return f"{f['rows'] * f['cols']} Ø{f['diameter']:g} mm holes ({f['cols']} × {f['rows']})"
    if op == "shell":
        return f"a {f['thickness']:g} mm shell"
    if op in ("fillet", "chamfer"):
        return f"a {f['size']:g} mm {op} on {f.get('edges', 'all')} edges"
    return f"a {str(op).replace('_', ' ')}"


def cur_shape(updates: dict, base: dict) -> str:
    return updates.get("base_shape", base.get("base_shape", ""))


_to_mm = to_mm  # shared with templates' own parsers (forge/parsing.py)


# threads per inch of the Unified series (ASME B1.1, numbered and fractional sizes, coarse to extra fine): "10-32"
# is a thread, "3-5" is not
_TPI = {80, 72, 64, 56, 48, 44, 40, 36, 32, 28, 24, 20, 18, 16, 14, 13, 12, 11, 10, 9, 8}


def _fractions(t: str) -> str:
    """'1/4 inch' → '0.25 inch', '1-1/2"' → '1.5"' (only when a unit follows, so ratios stay)."""
    def frac(m: re.Match) -> str:
        whole = float(m.group(1) or 0)
        if not float(m.group(3)):
            return m.group(0)  # "1/0 inch": RuleInterpreter.interpret says so
        return f"{whole + float(m.group(2)) / float(m.group(3)):g}"
    # "1 / 16 inch" is 1/16 inch (it became "1 / 406.4 mm"); a unit may follow a hyphen: "a 1/4-inch plate"
    unit = r"(?=[\s-]*(?:in\b|inch|\"|mm\b|cm\b|m\b))"
    t = re.sub(rf"(?<![\d.])(\d+)\s+/\s*(\d+){unit}|(?<![\d.])(\d+)\s*/\s+(\d+){unit}",
               lambda m: f"{m.group(1) or m.group(3)}/{m.group(2) or m.group(4)}", t)
    one = r"(?:(\d+)[\s-]+)?(\d+)/(\d+)"
    # a list with its unit said once, after the last item: "1/2, 3/4 and 1/2 inch flanges" is three fractions of an
    # inch (only the last was converted, and "1/2, 3/4" then read as numbers in a list)
    item = r"(?:(?:\d+[\s-]+)?\d+/\d+|\d+(?:\.\d+)?)"
    t = re.sub(rf"(?<![\d.]){item}(?:\s*(?:,\s*and|,|and|x|by)\s*{item})+{unit}",
               lambda m: re.sub(rf"(?<![\d.]){one}", frac, m.group(0)), t)
    t = re.sub(rf"(?<![\d.]){one}{unit}", frac, t)
    # the same in words: "half an inch", "a quarter inch", "three quarters of an inch", "an inch and a half"
    t = re.sub(r"\b(?:(?:an?|one)\s+)?inch\s+and\s+a\s+half\b", "1.5 inch", t)
    t = re.sub(r"(?<![\d.])(\d+)\s+and\s+a\s+half\s+inch(?:es)?\b", lambda m: f"{int(m.group(1)) + 0.5:g} inch", t)
    for words, value in ((r"three[\s-]+quarters?", "0.75"), (r"(?:a\s+|one\s+)?half", "0.5"), (r"(?:a\s+|one\s+)?quarter", "0.25")):
        t = re.sub(rf"\b{words}(?:\s+of)?(?:\s+an?)?[\s-]+inch(?:es)?\b", f"{value} inch", t)
    return re.sub(r"\ban\s+inch\b", "1 inch", t)


_UNITS_1 = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                       "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if i >= 2}
_AFTER_NUMBER = (r"(?=[\s-]+(?:tooth|teeth|t\b|holes?|knuckles?|slots?|screws?|bolts?|grooves?|spokes?|vents?|bosses|"
                 r"mm\b|millimet|cm\b|inch|inches|feet\b|foot\b|ft\b|degrees?|°|percent|%|kg\b|kilo|newtons?|n\b|lbs?\b|pounds?))")


def _spelled_numbers(t: str) -> str:
    """'thirty tooth' → '30 tooth', 'twenty-four holes' → '24 holes', 'five mm' → '5 mm' (only before a
    count or a unit, so 'make it one piece' stays as it is)."""
    def one(m: re.Match) -> str:
        tens, units = m.group(1), m.group(2)
        if tens:
            return str(_TENS[tens] + (_UNITS_1[units] if units else 0))
        return str(_UNITS_1[units])
    units = "|".join(sorted(_UNITS_1, key=len, reverse=True))
    tens = "|".join(_TENS)
    return re.sub(rf"\b(?:({tens})(?:[\s-]+({units}))?|({units}))\b{_AFTER_NUMBER}",
                  lambda m: one(m) if m.group(1) else str(_UNITS_1[m.group(3)]), t)


_COLOURS = "black|white|gr[ae]y|red|blue|green|yellow|orange|purple|pink|brown|clear|transparent|natural|silver|gold"
_PART_NOUNS = r"(?:(?:mounting|motor|bearing|electronics|l)[\s-]+)?(?:plates?|brackets?|wheels?|box(?:es)?|enclosures?|cases?|gears?|blocks?|rods?|tubes?|rings?|discs?|disks?|spacers?|bars?|parts?)"


def _in_material(t: str) -> str:
    """'100 x 80 mm in PLA', '60x40 in black': this "in" is the word, not inches. '5 x 3 in PLA plate'
    (a part right after the material) and '5 x 3 in in PLA' are inches still."""
    mats = "|".join(re.escape(w) for w in sorted(MATERIAL_WORDS, key=len, reverse=True))
    what = rf"(?:(?:{_COLOURS})\s+)?(?:{mats})\b(?!\s+{_PART_NOUNS}\b)|(?:{_COLOURS})\b(?!\s+(?:(?:{mats})\s+)?{_PART_NOUNS}\b)"
    t = re.sub(rf"(?<=\d)(\s*(?:mm|cm|in|inch(?:es)?|\")?)\s+in\s+(?={what})", r"\1 made of ", t)
    return t


def _ratio(t: str) -> re.Match | None:
    """'3:1', '3 to 1', '1:3', 'ratio of 3': a reduction ratio (one side must be 1)."""
    return (re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?::|to)\s*1(?![\d.])", t)
            or re.search(r"(?<![\d.])1\s*(?::|to)\s*(\d+(?:\.\d+)?)(?![\d.])", t)
            or re.search(r"ratio\s*(?:of)?\s*(\d+(?:\.\d+)?)", t))


def _ratio_value(m: re.Match) -> float:
    return float(m.group(1))


_COUNT_NOUNS = r"(?:holes?|screws?|bolts?|slots?|teeth|tooth|t\b|knuckles?|grooves?|bosses|ribs?|vents?|spokes?|pieces?|parts?)"


def _stepped_profile(text: str) -> tuple[list[list[float]], str] | None:
    """Symmetric turned shaft, with a redundant overall length as a consistency check."""
    values = []
    for pattern in (rf"{NUM}{UNIT}\s*overall", rf"middle\s+{NUM}{UNIT}",
                    rf"(?:dia(?:meter)?|ø)\s*{NUM}{UNIT}",
                    rf"both ends\s+(?:down\s+)?(?:to\s+)?{NUM}{UNIT}",
                    rf"for\s+{NUM}{UNIT}\s*each"):
        match = re.search(pattern, text)
        if not match:
            return None
        values.append(to_mm(float(match[1]), match[2]))
        text = text.replace(match[0], " ", 1)
    length, middle, body, end, shoulder = values
    if min(values) <= 0 or end >= body or not math.isclose(length, middle + 2 * shoulder):
        return None
    r, R, far = end / 2, body / 2, length - shoulder
    return [[0, 0], [r, 0], [r, shoulder], [R, shoulder], [R, far], [r, far], [r, length], [0, length]], text


def _unused_numbers(t: str, fractions: dict[str, str]) -> list[str]:
    """Only unconsumed occurrences matter, even when two dimensions are equal."""
    out = re.findall(r"\b(?!custom|small|medium|large|full)\w+[ -]sized\b", t)
    for m in re.finditer(r'(?<![a-wyz\d./])(\d+/\d+|\d+(?:\.\d+)?)\s*(mm|cm|millimet\w*|in(?:ch(?:es)?)?\b|"|°|deg\w*)?', t):
        unit = m[2]
        before, rest = t[:m.start()], t[m.end():]
        if not unit and (re.match(rf"\s*(?:%|percent|:|to\s+1\b|-?(?:[a-z0-9.-]+\s+){{0,2}}{_COUNT_NOUNS}\b|"
                                  r"(?:more|fewer|less|extra|kg|kilograms?|kilos?|g|n|newtons?|lbs?|pounds?|kn|d|corners?|rows?|columns?|turns?|copies|times)\b)", rest)
                         or re.search(r"[:/]\s*$|\b(?:nema|sf|fos|safety factor|factor of safety|module|mod)\s*(?:of|=|:|-)?\s*$", before)
                         or m[1] in ("608", "6061", "8020")):
            continue
        if re.match(r"\s*(?:mm|cm|in(?:ch(?:es)?)?)?\s*(?:wider|narrower|thicker|thinner|taller|shorter|longer|larger|bigger|smaller|deeper|shallower)\b", rest):
            continue
        number = fractions.get(m[1], m[1])
        out.append(f"{number}{' ' + unit.strip() if unit else ''}".replace(" degrees", "°").replace(" deg", "°"))
    return out


def _stock_leftovers(left: str, fractions: dict[str, str]) -> tuple[list[str], list[str]]:
    """What a fully read part left unread: sizes with no name, and features that were not made."""
    words = sorted(set(re.findall(
        r"(?<!\bno )(?<!\bwithout )(?<!\bwithout a )(?<!\bno a )\b(chamfer(?:ed|s)?|fillet(?:ed|s)?|rounded (?:edges?|corners?)|keyway|key slot|grooves?|"
        r"threads?|threaded|tapped|countersunk|counterbored?|spokes?|notch\w*|set screws?|grub screws?|pockets?|"
        r"engrav\w+|emboss\w*|logo|text|taper(?:ed)?|dome[ds]?|lugs?|ribs?|gussets?)\b", left)))
    return _unused_numbers(left, fractions), words


def _count(text: str, noun: str) -> int | None:
    words = "|".join(map(re.escape, sorted(NUM_WORDS, key=len, reverse=True)))
    filler = r"(?:(?!and\b|with\b|or\b|plus\b)[a-z][a-z0-9.-]*\s+){0,3}?"  # allows "m3"
    # "two 5 mm screw holes": a number with a unit is a size, never the count, and may sit in between
    unit = r"(?:mm|cm|millimet\w*|in(?:ch(?:es)?)?)\b"
    size = rf"(?:\d+(?:\.\d+)?\s*(?:{unit}|\")\s*)?"
    m = re.search(rf"(?<![a-z\d.])(\d+|{words})\s+(?!{unit}){size}{filler}{noun}", text)
    if not m:
        return None
    w = m.group(1)
    return int(w) if w.isdigit() else NUM_WORDS.get(w)


# ---- what the offline parser knows, and what a request is about ---------------------------
STOPWORDS = frozenset("""
a an the some any each every all both this that these those it its my your our their me you we they i he she
is are was were be been being am do does did done have has had can could will would shall should may might must
and or but nor not no yes so than then also too very just only more most less least much many few other another
of in on at to by as with from for into onto over under about above below between through across around along
near up down out off per via without within what which who whom whose when where why how if while because
please thanks thank hello hi hey want need like make made making get give put use using used take let lets
there here now new one two three four five six seven eight nine ten first second third next last
good great nice simple small large big little tiny huge long short tall wide thin thick light heavy strong
shape shaped size sized part parts piece pieces thing things something anything object objects item items
kind sort type style look looks looking match fit fits fitting hold holds holding go goes going around side sides degree degrees
""".split())
_VOCAB: set[str] | None = None


def _vocabulary() -> set[str]:
    """Every word the offline parser can do something with: the words in its own rules (the
    string literals of this module and forge/parsing.py) and in the part library's metadata
    (names, keywords, parameters, options, descriptions, example prompts)."""
    global _VOCAB
    if _VOCAB is None:
        import ast
        import inspect

        from . import parsing

        words: set[str] = set(STOPWORDS)
        for mod in (inspect.getmodule(_vocabulary), parsing):
            tree = ast.parse(inspect.getsource(mod))
            docs = {id(n.body[0].value) for n in ast.walk(tree)
                    if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for node in ast.walk(tree):  # the rules' own strings; docstrings are prose about them
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    words.update(re.findall(r"[a-z]{2,}", node.value.lower()))
        for tpl in TEMPLATES.values():
            text = " ".join([tpl.name, tpl.description, tpl.category, tpl.example_prompt, *tpl.keywords]
                            + [" ".join([p.name, p.label, p.group, p.description, *p.options, *p.aliases]) for p in tpl.params])
            words.update(re.findall(r"[a-z]{2,}", text.lower().replace("_", " ")))
        words.update(MATERIAL_WORDS)
        _VOCAB = words
    return _VOCAB


def _known(w: str, vocab: set[str]) -> bool:
    if len(w) < 3 or w in vocab:
        return True
    forms = {w.rstrip("s"), w[:-2] if w.endswith(("es", "ed", "er", "ly")) else w, w[:-3] if w.endswith(("ing", "est")) else w,
             w[:-1] if w.endswith(("d", "r", "y")) else w}
    forms |= {f + "e" for f in forms} | {f[:-1] for f in forms if len(f) > 3 and f[-1] == f[-2]}
    return any(f in vocab for f in forms)


def unknown_words(text: str) -> list[str]:
    """Words of a request that the offline parser has no rule or part for, in order, once each.
    Plural and -ed/-ing/-er forms of known words count as known, and so does a hyphenated word
    made of known ones ("d-shaped", "snap-fit")."""
    vocab = _vocabulary()
    out: list[str] = []
    for w in re.findall(r"[a-z][a-z'-]*[a-z]|[a-z]", text.lower()):
        w = w.replace("'s", "").replace("n't", "").strip("'-")
        if w in out or _known(w, vocab) or all(_known(part, vocab) for part in re.split(r"[-']", w)):
            continue
        out.append(w)
    return out


def _one_slip(a: str, b: str) -> bool:
    """True when a becomes b by one typing slip: two neighbours swapped, or one letter wrong, missing or extra."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])
    long, short = (a, b) if len(a) > len(b) else (b, a)
    return long[i + 1:] == short[i:]


_PART_WORDS: list[str] | None = None


def fix_typos(text: str) -> tuple[str, list[tuple[str, str]]]:
    """'brakcet' → 'bracket', 'wheal' → 'wheel': an unknown word of five letters or more that is one
    typing slip from a part's name or keyword or a parameter's name (same first letter) is read as that word. Returns the
    text and the (typed, read) pairs, so the reply can say what was changed."""
    global _PART_WORDS
    if _PART_WORDS is None:
        words = set()
        for tpl in TEMPLATES.values():
            words.update(w for k in (tpl.name, *tpl.keywords) for w in re.findall(r"[a-z]{5,}", k.lower()))
            words.update(w for q in tpl.params for k in (q.label, *q.aliases) for w in re.findall(r"[a-z]{6,}", k.lower()))
        _PART_WORDS = sorted(words)
    fixed: list[tuple[str, str]] = []
    vocab = _vocabulary()
    for w in dict.fromkeys(re.findall(r"[a-z]{5,}", text.lower())):
        # known words stay, and so do regular forms of them ("plated", "mounting", "holders")
        if w in ("steep", "steeper") or w in vocab or (w.endswith(("s", "ed", "ing", "er", "est")) and _known(w, vocab)):
            continue
        hits = [k for k in _PART_WORDS if k[0] == w[0] and _one_slip(w, k)]
        if len(hits) == 1:
            text = re.sub(rf"(?i)\b{re.escape(w)}\b", hits[0], text)
            fixed.append((w, hits[0]))
    return text, fixed


_LEAD = re.compile(r"^\s*(?:please\s+|hey\s+|hi\s+|ok\s+)?(?:(?:can|could|would)\s+you\s+)?"
                   r"(?:i(?:'d|\s+would)?\s+(?:need|want|like)\s+(?:you\s+)?(?:to\s+)?)?"
                   r"(?:(?:design|create|generate|build|model|draw|make|produce|print|give|get|show)\s+)?(?:me\s+)?"
                   r"(?:an?\s+|the\s+|some\s+|my\s+)?")
_BOUND = re.compile(r"\s(?:with|that|which|having|featuring|including|for|onto|on|to|from|where|whose)\s|[,;:]|\.(?:\s|$)")


def request_subject(t: str) -> str:
    """The thing a create request asks for: what follows the verb and article, up to the first
    'with', 'for', 'that', comma … — "a lifelike alligator statue with segmented plates" is
    about a statue, whatever comes after 'with'."""
    rest = t[_LEAD.match(t).end():]
    m = _BOUND.search(rest)
    return (rest[:m.start()] if m else rest).strip()


def also_asked_for(t: str, chosen: str) -> list[str]:
    """Other part types a create request names as things of their own, joined on with "and a …":
    "a 65 mm wheel and a 30 tooth gear" also asks for a gear. A word the chosen part uses itself
    (a belt drive's pulleys, a motor mount's plate) is a detail of that part, not a second one."""
    tpl = TEMPLATES[chosen]
    own = " ".join([tpl.name, tpl.description, tpl.example_prompt, *tpl.keywords]
                   + [" ".join([p.name, p.label, p.description, *p.options, *p.aliases]) for p in tpl.params]).lower()
    out = []
    for other in TEMPLATES.values():
        if other.id in (chosen, "custom"):
            continue  # the custom part's words ("ring", "bar", "block") are everyday nouns
        for k in sorted(other.keywords, key=len, reverse=True):
            if k.isdigit() or re.search(rf"\b{re.escape(k)}", own):
                continue
            if re.search(rf"\b(?:and|plus|also|as well as)\s+(?:an?|another|one|two|\d+)\s+(?:[\w.-]+\s+){{0,3}}?{re.escape(k)}s?\b", t):
                out.append(other.name)
                break
    return out


NO_CHANGE = ("I couldn't identify a supported change in that request. Try e.g. 'make it 20% wider', 'change the shaft hole "
             f"to 6 mm', 'add six mounting holes', 'add a 1 mm chamfer'. ({refusals.KEY_HINT})")


def _refuse(action: str, current: dict | None, reason: str = "") -> Interpretation:
    h = refusals.help_for(current, reason)
    return Interpretation(DesignAction(action=action, explanation=refusals.help_text(h)), None, engine="rules", help=h)


def _alternative(current, word, nearest, question=""):
    reply = _refuse("clarify", current, question or f"I can't make “{word}” as requested. Would a simpler part work?")
    if nearest in ("round", "tube"):
        button = {"label": "Round blank" if nearest == "round" else "Plain tube",
                  "prompt": "Make a new cylinder 30 mm across and 20 mm tall." if nearest == "round"
                  else "Make a new tube 30 mm outside diameter, 20 mm inside diameter, 15 mm long."}
    else:
        button = next(b for b in reply.help["catalogue"] if b["id"] == nearest)
    reply.help["jobs"].insert(0, {"id": "alternative", "label": "Start with a simpler part", "parts": [button]})
    return reply


class RuleInterpreter:
    """Deterministic parser covering the supported templates' common vocabulary."""

    def _pick_template(self, t: str) -> str | None:
        if re.search(r"\b\d+\s*t\s+spur\b(?!\s+gear(?:s| pair)\b)", t):
            return "spur_gear"
        if re.search(r"\bshaft\b.*\bboth ends\b|\bround cover\b", t):
            return "custom"
        best, score = None, 0
        for tpl in TEMPLATES.values():
            sc = 0.0
            for k in tpl.keywords:
                m = re.search(rf"\b{re.escape(k)}s?\b", t)
                if m and re.search(r"\bno\s+(?:[\w-]+\s+)?$", t[:m.start()]):
                    m = None  # "two gears, no base plate": a part said not to be there isn't the subject
                if m:
                    # "a gear pair ON A BASE PLATE": a noun after on/onto/with/for is a modifier
                    mod = re.search(r"\b(?:on|onto|with|for|to|into|in)\s+(?:a|an|the|my)?\s*(?:[\w.-]+\s+){0,2}$",
                                    t[:m.start()])
                    sc += len(k) * (0.4 if mod else 1.0)
            if sc > score:
                best, score = tpl.id, sc
        if re.search(r"\bnema\s*\d+\b", t) and not best:
            best = "mounting_plate"
        if not best and re.search(r"\bm\d+(?:\.\d+)?\b[^.,]{0,25}\bscrews?\b|\bscrews?\b[^.,]{0,10}\bm\d", t):
            best = "threaded_fastener"
        if re.search(r"\b(?:two|2|pair of)\s+(?:[\w-]+\s+){0,2}pulleys\b", t):
            best = "belt_drive"  # "two GT2 pulleys 16 and 32 teeth"
        if best == "timing_pulley":
            # "an HTD 5M belt drive with a 20-tooth driver and a 60-tooth driven pulley": the belt's name ("htd",
            # "5m belt") and "pulley" outscore "belt drive", and the second pulley was dropped as "Not used: 60"
            # The thing asked for is the one named first: "a pulley for the printer's belt drive" is one pulley.
            m = re.search(r"\bbelt (?:drive|reduction|transmission)s?\b", t)
            named = m and not re.search(r"\bpulley\b", t[:m.start()])

            def counted(role: str) -> bool:  # "a 20-tooth driver", "the driven pulley has 60 teeth"
                return bool(re.search(rf"(?<![\d.])\d+[\s-]*(?:tooth|teeth|t)?\s+{role}\b|\b{role}\b(?:\s+[a-z]+){{0,3}}?\s+\d+", t))
            if named or (counted("driver") and counted("driven")):
                best = "belt_drive"
        if best in (None, "enclosure", "mounting_plate") and re.search(r"\b(?:housing|holder|seat|block|flange)\b", t) \
                and re.search(r"(?<![\d.])(?:625|626|688|608|600[0-2]|620[0-4])(?![\d.])", t):
            best = "bearing_housing"  # "square flange housing for a 6200": a bearing size names the part
        if re.search(r"\bpair of (?:[\w-]+\s+){0,2}gears\b", t):
            best = "gear_pair"  # "a pair of helical gears"
        if best == "spur_gear" and re.search(r"\bgears\b", t) and _ratio(t):
            best = "gear_pair"  # "gears with a 1:2 ratio"
        if best in (None, "bracket", "mounting_plate") and re.search(r"\bnema\s*-?\s*17\b", t) \
                and re.search(r"\b(?:assembly|bracket)\b", t):
            best = "motor_mount"  # "nema17 bracket assembly": the motor mount assembly
        if best == "bracket" and re.search(r"laser[\s-]?cut|\bflanges?\b|\bbent\b|\bfolded\b", t):
            best = "sheet_metal_bracket"  # an L-bracket made of bent sheet
        if best == "shaft_coupler" and re.search(r"\bsleeve\b", t) and re.search(r"\b(?:outside|inside|od|id|wall)\b", t) \
                and not re.search(r"coupl|shafts?\b|\bbores?\b", t):
            best = "custom"  # "sleeve 16mm outside 12mm inside": a plain tube
        if best == "enclosure" and re.search(r"\bbox\b", t) and re.search(r"\bholes?\b", t) and not re.search(
                r"enclosure|\bcase\b|housing|\blid\b|hollow|walls?\b|electronics|project|vent|\bbox\s+for\b|"
                r"cable|usb|\bport|wire|boss", t):
            best = "custom"  # "box 30 x 30 x 30 with a 5 mm hole": a solid block
        # "a housing for a 6202 bearing": the bearing is what the part is for, not a detail
        if re.search(r"\b(?:housing|holder|mount|seat|carrier|support|block)\s+for\s+(?:an?\s+|the\s+|my\s+|two\s+)?"
                     r"(?:[\w-]+\s+){0,2}bearings?\b", t):
            best = "bearing_housing"
        if refusals.screw_asked_for(t):
            best = "threaded_fastener"  # "a screw", "a screw for my bracket": not "a plate with screw holes"
        return best

    @staticmethod
    def _simulate(t: str, current: dict | None) -> "Interpretation | None":
        """'Will it hold 5 kg?', 'run a stress test with 200 N', 'is it strong enough for 20 lb?'"""
        opt = re.search(r"\b(as (?:light|thin|small) as possible|lightest|thinnest|minimi[sz]e (?:the )?(?:mass|weight|material)|"
                        r"(?:minimum|smallest|least) (?:thickness|wall|size|material)|"
                        r"optimi[sz]e|size (?:it|the \w+)\s+(?:for|to)|save (?:material|weight)|"
                        # "make it hold 8 kg": a weight or force, not "make it hold an M5 screw"
                        r"make (?:it|this|the \w+) (?:hold|support|carry|withstand) (?:at least |up to )?(?:an? |one )?"
                        r"\d+(?:\.\d+)?\s*(?:kg|kilo\w*|g|grams?|n|newtons?|lbs?|lbf|pounds?)\b)", t)
        if not opt and not (current and people.ON_IT.search(t)) and not re.search(r"\b(simulat\w*|fea\b|finite[\s-]element|stress (?:test|analysis|check)|load test|"
                         r"(?:will|can|could|does|would) (?:it|this|that|these|those|the \w+) (?:hold|take|support|carry|handle|survive)|"
                         r"(?:if|whether|that|think|sure|guess|believe|know|say) (?:it|this|that|these|those|the \w+) (?:will|can|could|does|would) (?:hold|take|support|carry|handle|survive)|"
                         r"strong enough|how (?:much|many) (?:load|weight|force|kg|newtons?)|how strong|"
                         r"(?:test|check|try|load)\s+(?:it|this|the \w+)\s+(?:with|at|under|for)\b)", t):
            return None
        if current and people.holds_people(t):
            return Interpretation(DesignAction(action="clarify", explanation=(
                "FORGE doesn't check or size parts that hold a person: an estimate for an ideal, evenly printed part is not enough for that. "
                "Ask about a thing with a known weight instead, e.g. “will it hold 5 kg?”.")), None, engine="rules")
        if not current:
            return Interpretation(DesignAction(action="clarify", explanation=(
                "Design a part first, then ask me to check it under load (e.g. 'will it hold 5 kg?').")),
                None, engine="rules")
        m = re.search(rf"{NUM}\s*(kg|kilo\w*|g\b|grams?\b|n\b|newtons?|lbs?\b|lbf|pounds?)", t)
        assumptions = []
        if m:
            v, u = float(m.group(1)), m.group(2)
            load = v * 9.81 if u.startswith("k") else v * 0.00981 if u.startswith("g") else v * 4.448 if u.startswith(("lb", "pound")) else v
            try:
                n, _ = everyday.one_load(t, m.start(1), m.end())          # "two 5 kg bags" weigh 10 kg
            except ValueError as exc:
                return Interpretation(DesignAction(action="clarify", explanation=str(exc)), None, engine="rules")
            if n != 1:
                load *= n
                assumptions.append(f"{n} × {m.group(0).strip()}: checked together, {v * n:g} {u}.")
        else:
            load = 50.0
            assumptions.append("Load not given — checked 50 N (≈ 5.1 kg).")
        kg = load / 9.81
        meant = next((v for k, v in MATERIAL_WORDS.items() if v and re.search(rf"\b{k}\b", t)), None)
        have = current.get("material")
        if meant and have and meant != have:
            return Interpretation(DesignAction(action="clarify", explanation=(
                f"The open part is set to {have.upper()}, not {meant.upper()}. Say “make it {next(k for k, v in MATERIAL_WORDS.items() if v == meant)}” first, then ask again.")), None, engine="rules")
        assumptions.append("The load is spread over the whole loaded face, not put at one end. At the end it bends the part more: pick the loaded face in the Strength tab, or ask about a larger load. "
                           "Not for parts that hold a person." if m and people.AT_THE_END.search(t) else people.ALWAYS)
        if opt:
            ms = re.search(r"(?:safety factor|factor of safety|sf|fos)\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)", t)
            sf = float(ms.group(1)) if ms else 2.0
            md = re.search(rf"(?:deflect\w*|bend\w*|sag\w*|move\w*)\s*(?:by\s+)?(?:less than|under|below|at most|no more than|<|≤)?\s*{NUM}\s*mm\b", t)
            dmax = float(md.group(1)) if md else 0.0
            if not ms:
                assumptions.append("Safety factor not given — sized for 2.")
            return Interpretation(DesignAction(
                action="optimize", load_n=round(load, 3), target_sf=sf, max_deflection_mm=dmax, assumptions=assumptions,
                explanation=(f"Sizing the part for {load:.0f} N (≈ {kg:.1f} kg) at a safety factor of {sf:g}: "
                             "repeated finite-element runs find the lightest thickness that still passes.")),
                None, engine="rules")
        return Interpretation(DesignAction(
            action="simulate", load_n=round(load, 3), assumptions=assumptions,
            explanation=(f"Running a linear-static finite-element analysis with {load:.0f} N (≈ {kg:.1f} kg) "
                         "on the suggested supports — adjust faces or force in the Strength tab.")),
            None, engine="rules")

    def interpret(self, message: str, current: dict | None, history: list[dict] | None = None) -> Interpretation:
        """Read a request. A request for a new part is read twice: by the phrase rules below (`_phrases`) and by the
        size-and-object reader (forge/objects.py); `reading.settle` says which answer agrees with the sentence."""
        first = self._phrases(message, current, history)
        clauses.name_what_was_not_done(message, current, first, self._phrases)
        if current is not None:
            return first
        from . import reading
        return reading.settle(message, first)

    def _phrases(self, message: str, current: dict | None, history: list[dict] | None = None) -> Interpretation:
        shape = refusals.unsupported_shape(message.lower(), (current or {}).get("template"))
        if shape:
            return _alternative(current, *shape)
        if refusals.ambiguous_subject(message.lower()):
            return _refuse("clarify", current, "Which mechanical part should I start with?" if current else refusals.no_recipe(message))
        message, named = refusals.read_everyday_names(message)
        message, typos = fix_typos(message)
        shape = refusals.unsupported_shape(message.lower(), (current or {}).get("template"))
        if shape:
            return _alternative(current, *shape)
        if typos and refusals.ambiguous_subject(message.lower()):
            return _refuse("clarify", current)
        typos = named + typos
        t = " " + message.lower().replace("×", "x").replace("–", "-") + " "
        t = re.sub(r"\b((?:screw |bolt |mounting )?holes?),?\s+(\d+(?:\.\d+)?)\s*mm\s+wide\b", r"\2 mm \1", t)          # "two holes 5 mm wide": the holes are, not the part
        t = re.sub(r"(\d),(\d)", r"\1.\2", t)
        t = _in_material(t)
        # "1/0 inch", "1/0-inch", "1 / 0 inch", and in a list with its unit said once: "flanges 1/0 and 1 inch"
        zero = re.search(r"(?<![\d./])\d+\s*/\s*0+(?![\d.])(?=(?:\s*(?:,\s*and|,|and|x|by)\s*(?:(?:\d+[\s-]+)?\d+\s*/\s*\d+|\d+(?:\.\d+)?))*"
                         r"[\s-]*(?:in\b|inch|\"|mm\b))", t)
        if zero:
            return Interpretation(DesignAction(action="clarify", explanation=(
                f"“{zero.group(0)}” is not a size: a fraction can't have 0 below the line. Nothing was changed.")), None, engine="rules")
        # "four 1/4-20 tapped holes" made 20 holes, "a row of 4 #8-32 threaded holes" was refused for its 32, and "a
        # 10-32 tapped hole" was dropped without a word. Tapped holes are ISO metric only, and plain holes in their
        # place are a different part, so nothing is made until the request says which it wants.
        kind = r"(?:(?:through|thru|blind)\s+)?"
        inch = [re.sub(r"\s*/\s*", "/", m.group(0).strip().upper()) for m in re.finditer(
            # "1 / 4-20" too: this runs before fractions are normalised
            r"(?<![\w./#-])(#\d+|\d+\s*/\s*\d+|\d+)\s*-\s*(\d+)(?:\s*un[cf]\b(?:\s*-?\s*[123][ab]\b)?)?"
            # "1/4-20 UNC-2B tapped holes", "1/4-20 UNC tapped through holes", "... UNC-2B through tapped holes": a thread
            # class or a kind of hole between
            rf"(?=\s+{kind}(?:tapped|threaded)\s+{kind}holes?\b)", t)
            if int(m.group(2)) in _TPI and (m.group(1)[0] == "#" or "/" in m.group(1) or int(m.group(1)) <= 12 <= 24 <= int(m.group(2)))]
        if inch:
            inch = list(dict.fromkeys(inch))
            return Interpretation(DesignAction(action="clarify", explanation=(
                f"{' and '.join(inch)} {'is an inch thread' if len(inch) == 1 else 'are inch threads'}: FORGE cuts ISO metric threads in "
                "holes (M2 to M24), not inch ones, so nothing was made or changed. Say e.g. “M5 tapped holes” for a thread, or give "
                "the holes' diameter (“four 5 mm holes”) for plain ones.")), None, engine="rules")
        # Keep the original fraction for any size that survives parsing.
        fractions = {}
        for f in re.finditer(r"(?<![\d.])(\d+)\s*/\s*([1-9]\d*)", t):
            fractions[f"{float(f[1])/float(f[2]):g}"] = f"{f[1]}/{f[2]}"
        t = _fractions(shared_lengths(spoken_lengths(t)))
        t = _spelled_numbers(t)
        # feet ("3 feet", "2 ft", "a 1-foot plate") as inches, so the size is read (and one past the
        # part's limit is refused with that limit) instead of being listed as not understood
        t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)[\s-]*(?:feet|foot|ft)\b", lambda m: f"{float(m.group(1)) * 12:g} inch", t)
        # "M3x16" → "M3 x 16": a number over 3 after the x is a length, not a thread pitch
        t = re.sub(r"\bm(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(?![\dx.])",
                   lambda m: m.group(0) if float(m.group(2)) <= 3 else f"m{m.group(1)} x {m.group(2)}", t)
        # "4 holes instead of 6", "use 8 teeth instead": what it replaces is not a size to read
        _nw = "|".join(map(re.escape, sorted(NUM_WORDS, key=len, reverse=True)))
        t = re.sub(rf"\b(?:instead\s+of|rather\s+than)\s+(?:the\s+)?(?:\d+(?:\.\d+)?|{_nw})(?:\s*mm\b)?(?:\s+(?!and\b|with\b)[a-z]+)?", " ", t)
        t = re.sub(r"\binstead\b", " ", t)
        # "width and length 80 mm" → each of the two gets the size
        _two = r"(width|length|height|depth|thickness)"
        t = re.sub(rf"\b{_two}\s+and\s+(?:the\s+)?{_two}\s*((?:both\s+)?(?:to|of|=|:|is|at)?\s*\d+(?:\.\d+)?\s*(?:mm|cm|inch(?:es)?|in\b|\")?)",
                   lambda m: f"{m.group(1)} {m.group(3)} and {m.group(2)} {m.group(3)}", t)
        deltas: list[tuple[str, int, float, str]] = []
        said = t  # before the comparisons are taken out of it
        if current and current.get("template") in TEMPLATES:
            t, deltas = _deltas(t, TEMPLATES[current["template"]])
        # "remove the vents", "get rid of all the holes", "without any fillets" → "no vents" …; "undo the
        # fillet" too (a whole message "undo that" never gets here: routes/chat.py handles it as a command)
        t = re.sub(r"\b(?:remove|delete|drop|eliminate|get rid of|take (?:off|away|out)|without|undo)\s+"
                   r"(?:all\s+)?(?:the\s+|any\s+|its\s+)?", "no ", t)
        t = re.sub(r"\bno\s+an?\s+(?=[a-z])", "no ", t) if re.search(r"\bwithout\s+an?\s", message.lower()) else t  # "without a lid"
        t = re.sub(r"\bno\s+(?:the|any|all)\s+", "no ", t)
        # "double the width" → "100% wider"; "half as wide" → "50% narrower"; "scale it up by 50%"
        for adj, (grow, shrink) in {"width": ("wider", "narrower"), "wide": ("wider", "narrower"),
                                    "thickness": ("thicker", "thinner"), "thick": ("thicker", "thinner"),
                                    "height": ("taller", "shorter"), "tall": ("taller", "shorter"),
                                    "length": ("longer", "shorter"), "long": ("longer", "shorter"),
                                    "size": ("bigger", "smaller"), "big": ("bigger", "smaller")}.items():
            t = re.sub(rf"\b(?:double|twice)\s+(?:the\s+|its\s+)?{adj}\b|\btwice\s+as\s+{adj}\b", f" 100% {grow} ", t)
            t = re.sub(rf"\b(?:halve|half)\s+(?:the\s+|its\s+)?{adj}\b|\bhalf\s+as\s+{adj}\b", f" 50% {shrink} ", t)
        # "2x bigger", "3 times as wide", "1.5x thicker" → "100% bigger" …; "2x smaller" → "50% smaller"
        grow = {"big": "bigger", "large": "larger", "wide": "wider", "thick": "thicker", "tall": "taller",
                "long": "longer", "deep": "deeper"}
        shrink = {"small": "smaller", "narrow": "narrower", "thin": "thinner", "short": "shorter", "shallow": "shallower"}

        def times(m: re.Match) -> str:
            k, word = float(m.group(1)), m.group(2)
            base_word = next(b for b in (*grow, *shrink) if word.startswith(b))
            if k <= 0:
                return m.group(0)
            if base_word in grow:
                return f" {(k - 1) * 100:g}% {grow[base_word]} " if k >= 1 else f" {(1 - k) * 100:g}% smaller "
            return f" {(1 - 1 / k) * 100:g}% {shrink[base_word]} " if k >= 1 else m.group(0)
        sizes = "|".join(f"{b}(?:g?er|r)?" for b in (*grow, *shrink))
        t = re.sub(rf"{NUM}\s*(?:x|times)\s+(?:as\s+)?({sizes})\b", times, t)
        t = re.sub(rf"\bscale\s+(?:it\s+)?up\s+(?:by\s+)?{NUM}\s*(?:%|percent)", r" \1% bigger ", t)
        t = re.sub(rf"\bscale\s+(?:it\s+)?down\s+(?:by\s+)?{NUM}\s*(?:%|percent)", r" \1% smaller ", t)
        assumptions: list[str] = [f"Read “{a}” as “{b}”." for a, b in typos]
        lead: list[str] = []       # said before anything else in the reply: something asked for that was not made
        updates: dict[str, Any] = {}
        sim = self._simulate(t, current)
        if sim is not None:
            return sim
        shape = refusals.unsupported_shape(t, (current or {}).get("template"))
        if shape:
            return _alternative(current, *shape)
        stock, stock_extra = None, ([], [])
        if not (current and re.search(r"\b(?:it|its|this|that|the (?:part|design|model))\b|^\s*(?:change|set|now|also|add|and)\b", t)):
            stock = axial_stock(t, _count(t, r"(?:bolt )?holes\b"))
        if stock and current:
            if stock.question:
                stock = None          # a part is open: a half-given request is about it, and the general reader decides
            else:
                return self._start_another(message, current, typos)   # every size given: a part of its own
        if stock:
            if stock.question:
                return _refuse("clarify", current, stock.question)
            left = t
            for a, b in stock.used:
                left = left[:a] + " " * (b - a) + left[b:]
            stock_extra = _stock_leftovers(left, fractions)
            t = " make a new custom cylinder "
        if not current and re.search(r"\bpin\b", t) and not re.search(
                r"\b(?:hinge|knuckle|leaf|snap|clip|gear|pulley|bearing|pivot|clevis|joint|bracket|plate|nut|bolt|screw)\b", t) \
                and re.search(r"\b(?:dia(?:meter)?|round|across)\b", t) and re.search(r"\b(?:long|length|tall|high)\b", t):
            t = re.sub(r"\b(?:round |plain |smooth |straight |steel |brass )*pin\b", "dowel pin", t)   # a plain pin is the dowel
        if re.search(r"\bspacer block\b|\bsolid (?:rectangular |round )?spacers?\b|\bspacers?\b.*\bsolid\b", t):
            # a solid spacer with a diameter is a round one: its diameter must not be dropped from a box
            round_ = re.search(r"\b(?:round|dia(?:meter)?|od|cylinder)\b|ø", t) and not re.search(r"\b(?:block|square|rectang\w+|x|by)\b", t)
            t = re.sub(r"\bspacers?(?: block)?\b", "cylinder" if round_ else "block", t)
        if re.search(r"\btubular spacer\b", t):
            t = t.replace("tubular spacer", "tube")
            gap = re.search(rf"\bgap\b.*?{NUM}{UNIT}.*?\bthat long\b", t)
            if gap and gap[2]:
                t = t[:gap.start()] + f" tube {gap[1]} {gap[2]} long " + t[gap.end():]
            t = re.sub(rf"{NUM}{UNIT}\s+axle\b", r"\1 \2 inside diameter", t)
            lead.append("The axle size is the bore exactly, with no clearance, and the outside diameter is the part's default: set both before use.")
        if re.search(r"\b(?:rod|dowel|pin|shaft|bar|spacer|cylinder|peg|stud|post|pillar|tube|pipe|axle|bolt)\b", t):
            t = re.sub(rf"{NUM}{UNIT}\s+round\b(?!\s+(?:hole|bore|edges?|corners?|ends?|tips?|heads?|over|on)\b)", r"\1 \2 diameter", t)
        if re.search(r"\b(?:disc|disk|cylinder|rod|dowel)\b", t):
            t = re.sub(rf"{NUM}{UNIT}\s*dia(?:meter)?\s*(?:x|by)\s*{NUM}{UNIT}",
                       lambda m: f"{m[1]} {m[2] or m[4] or 'mm'} diameter, {m[3]} {m[4] or m[2] or 'mm'} tall ", t)
        if re.search(r"\b(?:plate|box|enclosure)\b", t):
            t = re.sub(r"\bacross\s+by\b", "long and", t)
            t = re.sub(r"\bfront[ -]to[ -]back\b", "wide", t)
        if re.search(r"\bbox\b", t):
            t = re.sub(r"\bhigh\b", "tall", t)
        if re.search(r"\b(?:bracket|brace)\b", t):
            t = re.sub(r"\b(?:triangular?|triangle) web\b", "gusset", t)
        t = re.sub(r"\bbush\b", "bushing", t)
        # Functional descriptions with no part noun. Leave ambiguous edits alone.
        spacer = re.search(r"\bbetween\b.*\b(?:nuts|plates|boards)\b.*\bapart\b", t)
        lift = re.search(rf"\b(?:lift|raise|space)\b[^,]*?\b(?:board|pcb)\s+(?:by\s+)?{NUM}{UNIT}", t)
        inferred_spacer = spacer or (lift and re.search(r"\bscrew\b.*\bthrough\b", t))
        if inferred_spacer:
            if current:
                return _refuse("clarify", current, "Do you want a separate spacer?")
            gap = lift or re.search(rf"\bapart\s*(?:by\s*)?{NUM}{UNIT}", t)
            t = " spacer tube " + t
            if gap:
                t = t.replace(gap[0], f" {gap[1]} {gap[2] or 'mm'} long ", 1)
            assumptions.append("Read this as a spacer tube. Check the default diameters before use.")
        if re.search(r"\bknob\b", t) and not re.search(r"\b(?:revolve|cylinder|turned)\b", t):
            reply = _refuse("unsupported", current, "For a round knob, what diameter, height and mounting hole do you need?")
            reply.help["jobs"].insert(0, {"id": "knob", "label": "Start with a round blank", "parts": [
                {"label": "Round knob blank", "prompt": "Make a new cylinder 30 mm across and 20 mm tall."}]})
            return reply
        mentioned_tpl = self._pick_template(t)
        if inferred_spacer or stock:
            mentioned_tpl = "custom"
        if not current and mentioned_tpl == "sheet_metal_bracket" and re.search(r"\bnema\s*-?\d+", t):
            return _refuse("clarify", current, "Which way should the motor shaft point, and how should the foot attach?")
        if not current and mentioned_tpl == "mounting_plate" and "motor" in t and "shaft" in t and not re.search(r"\d", message):
            return _refuse("clarify", current, "What plate size, shaft clearance and motor bolt spacing do you need?")
        if not current and mentioned_tpl == "snap_fit" and re.search(r"\bsomething that clips\b", t):
            return _refuse("clarify", current, "What should the clip fit around, and what will it hold?")
        if not current and mentioned_tpl == "wheel" and re.search(r"\bnail\b", t) and not re.search(r"\d", t):
            return _refuse("clarify", current, "What wheel diameter, thickness and nail diameter should I use?")
        if not current and mentioned_tpl == "custom" and re.search(r"\bhole at (?:each|either) end\b", t) and not re.search(r"\d", t):
            return _refuse("clarify", current, "What are the bar dimensions, hole diameter and center spacing?")
        if mentioned_tpl == "custom" and re.search(r"\b(?:tube|pipe|spacer|bushing|sleeve|ring)\b", t) and \
                not re.search(r"\b(?:inner|inside|id)\b", t) and len(re.findall(r"\b(?:bore|holes?)\b", t)) == 1:
            # "a tube 30 mm outside diameter with a 12 mm bore": the bore is the tube's inside, not
            # a hole drilled through the 20 mm inside it has by default
            t = re.sub(rf"{NUM}{UNIT}\s*(?:bore|hole)\b", lambda m: f"{m.group(1)} {m.group(2) or 'mm'} inside diameter", t)
        wood = refusals.screw_asked_for(t)
        if wood and wood not in ("machine", refusals.UNCLEAR):  # a bolt in its place would be the wrong part
            return _refuse("unsupported", current, refusals.not_a_machine_screw(wood, bool(current)))
        create_intent = any(re.search(rf"\b{w}\b", t) for w in CREATE_WORDS)
        strong_create = re.search(r"\b(design|create|generate|build|model|draw|make)\s+(me\s+)?(a|an)\b", t)
        if strong_create and not mentioned_tpl and not re.search(r"\b(it|this|the)\b", t[:strong_create.start()]):
            if current and not unknown_words(message):  # "make a hole in the middle": about the open part, not a toy
                return Interpretation(DesignAction(action="unsupported", explanation=NO_CHANGE), None, engine="rules")
            return _refuse("unsupported", current, "" if current else refusals.no_recipe(message))
        # "add a base plate" / "make the plate thicker" edit the current part; "design a bracket",
        # "I need a pulley" or "another gear" start a new one
        switch = bool(current and mentioned_tpl and (
            (mentioned_tpl != current["template"] and (strong_create or re.search(r"\b(need|want|give me)\b", t)))
            or (create_intent and re.search(r"\b(new|another)\b", t))))
        # A part open is replaced only by a request that describes another part and nothing else: "a gear with 30 teeth"
        # over a box is a gear; "a hinge on my box" or "a gear with more teeth" may be about the open part, so they ask
        another, part = (refusals.names_another_part(said, current, self._pick_template) if current else None) or (None, "")
        if (switch or another) and not refusals.describes_only_a_new_part(said, current["template"], mentioned_tpl or current["template"]):
            subject = f" {request_subject(t)} "
            if not (switch and unknown_words(subject) and not self._pick_template(subject)):  # "a phone stand with a plate": refused below
                part = part or refusals.part_name_in(said, mentioned_tpl)
                if refusals.SCREW_LAST.search(part) or (another != "detail" and not refusals.names_a_detail(part, current["template"])):
                    return self._ask_which(part, current)
                switch, another = False, "placed"
        elif switch and another == "detail" and not strong_create and not re.search(r"\d|\b(?:new|another)\b", said):
            switch = False  # "I want a gear" on a gear pair: one of its own, or that pair's?
        if wood == refusals.UNCLEAR:
            return Interpretation(DesignAction(action="clarify", explanation=refusals.which_thread(bool(current))), None, engine="rules")
        if another == "new" and not switch:
            return self._start_another(message, current, typos)
        if current and not switch:
            action, tid = "modify", current["template"]
            base = current["params"]
        elif mentioned_tpl:
            # A part type named only in passing doesn't make the request about that part:
            # "a lifelike alligator statue with segmented plates" is not a mounting plate.
            # Refuse when the subject of the request names no part type and contains words
            # the parser has no rule for.
            subject = request_subject(t)
            # A separate introductory sentence may precede a complete part request.
            intro, sep, request = t.partition(". ")
            if sep and not self._pick_template(intro) and self._pick_template(request) == mentioned_tpl:
                subject = request_subject(request)
            strange = unknown_words(subject)
            if strange and not self._pick_template(f" {subject} "):
                hit = next((k for k in sorted(TEMPLATES[mentioned_tpl].keywords, key=len, reverse=True)
                            if re.search(rf"\b{re.escape(k)}s?\b", t)), mentioned_tpl)
                return _refuse("unsupported", current, (
                    f"I can't build “{subject}”: {', '.join(strange)} "
                    f"{'is' if len(strange) == 1 else 'are'} not something FORGE knows, and no supported part type is "
                    f"named there. The word “{hit}” later in the request matches {TEMPLATES[mentioned_tpl].name}, "
                    "but only as a detail of something else, so nothing was built."))
            action, tid = "create", mentioned_tpl
            base = TEMPLATES[tid].defaults()
            left_out = also_asked_for(t, tid)
            if left_out:  # say so instead of dropping the second part without a word
                assumptions.append(f"FORGE builds one part per request: this is the {TEMPLATES[tid].name}. Left out: "
                                   + ", ".join(left_out) + " — ask for it on its own with New Design.")
        else:
            return _refuse("unsupported" if create_intent else "clarify", current, "" if current else refusals.no_recipe(message))

        tpl = TEMPLATES[tid]
        pnames = {p.name for p in tpl.params}
        post: list[str] = []  # sizing that needs every stated dimension first

        def setp(name: str, value: Any, note: str | None = None) -> None:
            if name in pnames:
                updates[name] = value
                if note:
                    assumptions.append(note)

        interior_done = False
        interior = tid == "enclosure" and re.search(
            r"\b(?:inside|internal|inner|interior)\s+(?:is\s+|of\s+|measures?\s+)?(?:space|dimensions?|size|length|width|height|depth|\d)"
            r"|\b(?:usable|clear|free|cavity|room)\s+(?:space|size|dimensions?|room)\b|\bon the inside\b|\binside (?:of )?(?:it|the (?:box|case|enclosure))\b", t)
        if action == "modify":
            t = clauses.hide_what_it_lacks(t, tpl)
        if tid == "threaded_fastener" and base.get("kind", "hex_bolt") == "hex_bolt" and not re.search(r"\b(?:nuts?|studs?|rod)\b", t):
            # "M8, 50 mm long with a 20 mm thread": the bolt's size or length is said beside it, so 20 mm is how long the thread is
            said_len = re.search(rf"{NUM}{UNIT}\s*(?:long\b(?!\s+thread)|longer|shorter|in length)|(?<!thread )\blength\s*(?:of|to|is|=|:)?\s*{NUM}", t)
            named_m = re.search(r"\bm(\d+(?:\.\d+)?)\b", t)
            from .threads import SIZES as thread_sizes
            m = re.search(rf"\b(?:the|its)\s+thread\s+(?:to\s+(?:be\s+)?|be\s+|is\s+)?{NUM}{UNIT}(?:\s+long)?(?!\s*(?:pitch|dia))", t) if action == "modify" else None
            if not m and (named_m or (said_len and action == "modify")):
                m = re.search(rf"(?<![\w./-]){NUM}{UNIT}\s*(?:long\s+)?thread\b(?!\s*(?:length|dia|size|pitch))", t)
            if m and m[2] and not (named_m and float(named_m[1]) == _to_mm(float(m[1]), m[2])):
                v = _to_mm(float(m[1]), m[2])
                setp("thread_length", v, f"Read {v:g} mm as the length of the thread. For its size, say e.g. “M{v:g}”."
                     if f"m{v:g}" in thread_sizes else f"Read {v:g} mm as the length of the thread.")
                t = t.replace(m[0], " ", 1)
        if tid == "threaded_fastener":
            t, size, question = fastener_dimensions(t, base["size"] if current and not switch else None)
            if question:
                return _refuse("clarify", current, question)
            if size:
                setp("size", size, "Read that as the size of the thread. For its length, say e.g. “thread length 20 mm”."
                     if action == "modify" and size != base["size"] and re.search(rf"{NUM}{UNIT}\s*thread\b(?!\s*(?:size|dia))", said) else None)
            head = re.search(r"\b(?:countersunk|flat[ -]?head(?:ed)?|allen(?: key)?|socket[ -]?head(?:ed)?|hex socket|pan[ -]?head|button[ -]?head|cheese[ -]?head)\b", t)
            if head and base.get("kind", "hex_bolt") != "hex_nut" and not re.search(r"\bnuts?\b", t):
                if re.search(r"\b(?:counting|including|incl\.?|with|overall|total)\b[^,.]*\bhead\b|\bhead (?:included|counted)\b|\boverall\b", t):
                    # the length of a countersunk bolt includes its head, a hex bolt's does not: a number could not carry over
                    return _alternative(current, head[0], "threaded_fastener",
                                        f"I can't make a “{head[0]}” bolt, and its length counts the head where a hex bolt's does not. Which length under a hex head do you want?")
                lead.append(f"FORGE makes hex-head bolts only: “{head[0]}” is not available, so this has a hex head and the length is under the head.")
        if tid == "bracket":
            legs = list(re.finditer(rf"{NUM}{UNIT}\s+(?:long )?(?:leg|arm)\b", t))
            if len(legs) == 2:
                for name, leg in zip(("base_length", "upright_height"), legs):
                    setp(name, to_mm(float(leg[1]), leg[2] or legs[0][2] or legs[1][2]))
                    t = t.replace(leg[0], " ", 1)
                assumptions.append("Used the first leg as the base and the second as the upright.")
        if tid == "timing_pulley":
            from .templates.pulley import PROFILES
            pitch = re.search(rf"{NUM}{UNIT}\s*(?:belt )?pitch\b", t)
            if pitch:
                value = to_mm(float(pitch[1]), pitch[2])
                profile = next((k for k, v in PROFILES.items() if v["p"] == value), None)
                if not profile:
                    return _refuse("clarify", current, "Which belt profile fits? Choose GT2, HTD 3M or HTD 5M.")
                named = re.search(r"\b(gt2)\b|\b(?:htd\s*)?(3m)\b|\b(?:htd\s*)?(5m)\b", t)
                if named:
                    said_profile = "gt2" if named[1] else "htd3m" if named[2] else "htd5m"
                    if said_profile != profile:
                        return _refuse("clarify", current, f"{PROFILES[said_profile]['label']} has a {PROFILES[said_profile]['p']:g} mm pitch, "
                                       f"not {value:g} mm. Which belt do you want: {PROFILES[said_profile]['label']} or {PROFILES[profile]['label']}?")
                setp("profile", profile, f"Used {PROFILES[profile]['label']} for the stated pitch.")
                t = t.replace(pitch[0], " ")
            t = re.sub(r"\bbore should be\b", "bore", t)
        if tid == "custom":
            # Keep the middle hole's size with the hole, away from the disk diameter.
            middle = re.search(rf"\bhole\s+(?:in|at|through)\s+(?:the\s+)?(?:middle|cent(?:er|re))"
                               rf"\s*(?:of\s+diameter|diameter|of|:|,)?\s*{NUM}{UNIT}(?:\s*(?:across|wide|diameter))?", t)
            if middle and not re.match(r"\s*(?:thick|deep|long|tall)\b", t[middle.end():]):
                t = t[:middle.start()] + f" {middle[1]} {middle[2] or 'mm'} hole " + t[middle.end():]
            disk = re.search(rf"{NUM}{UNIT}\s*(?:puck|dis[ck])\b", t)
            if disk:
                setp("diameter", to_mm(float(disk[1]), disk[2]))
                t = t[:disk.start()] + " disk " + t[disk.end():]
            t = re.sub(r"\bdia\b", "diameter", t)
            if re.search(r"\bspacer\b", t) and re.search(r"\bscrew\b.*\bthrough\b", t):
                screw = re.search(r"\bm[\d.]+\b", t)
                if screw and screw[0] in METRIC_CLEARANCE:
                    setp("inner_diameter", METRIC_CLEARANCE[screw[0]], "Used a clearance bore for the screw.")
        if tid == "mounting_plate":
            rect = re.search(rf"\b(?:on|at)\s+(?:a\s+)?(?:cent(?:er|r)ed\s+)?{NUM}{UNIT}\s*(?:x|by)\s*{NUM}{UNIT}\s+(?:rectangle|(?:bolt )?pattern)\b", t)
            if rect and "hole" in t:
                setp("pattern", "grid")
                setp("grid_rows", 2)
                setp("grid_cols", 2)
                setp("grid_spacing_x", to_mm(float(rect[1]), rect[2] or rect[4]))
                setp("grid_spacing_y", to_mm(float(rect[3]), rect[4] or rect[2]))
                setp("corner_holes", False)
                t = t.replace(rect[0], " ")
                hole = re.search(rf"ø?{NUM}{UNIT}\s+holes\b", t)
                if hole and (hole[0].startswith("ø") or hole[2]):
                    setp("pattern_hole_diameter", to_mm(float(hole[1]), hole[2]))
                    t = t.replace(hole[0], " holes ")
        # --- "make the hole 6 mm", "a wheel with a 3 mm hole": the part's one obvious hole (HOLE_PARAM),
        # not the part's own size
        hp = HOLE_PARAM.get(tid)
        if hp in pnames:
            m = re.search(rf"\b(?:the|its)\s+holes?\s+(?:diameter\s+|size\s+)?(?:to\s+|be\s+|is\s+|are\s+)?{NUM}{UNIT}"
                          rf"(?!\s*(?:{_REL}|deep|long|apart|from|in\s+from|x\b|%))", t)
            if not m and hp == "bore_diameter":
                m = re.search(rf"\bwith\s+(?:an?\s+)?{NUM}{UNIT}\s+hole\b(?!\s+(?:pattern|circle|spacing))", t)
            if m:
                setp(hp, _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), " ")

        # "make the corner holes 5 mm": the same with the size after the name
        for m in list(re.finditer(rf"\b(mounting|lightening|corner|pattern|cent(?:er|re)|screw)\s+holes?\s*(?:to|=|:|at|of|are|be)?\s*{NUM}{UNIT}"
                                  r"(?!\s*(?:in\b|from|inset|apart|spacing|deep))", t)):
            name = f"{m.group(1).replace('centre', 'center')}_hole_diameter"
            if m.group(3) and name in pnames and name not in updates:
                setp(name, _to_mm(float(m.group(2)), m.group(3)))
                t = t.replace(m.group(0), f" {m.group(1)} holes ", 1)

        # "a 3x3 grid of holes": rows and columns of a hole pattern, not a size
        grid = None
        gm = re.search(r"(?<![\d.x])(\d+)\s*(?:x|by)\s*(\d+)\s+(?:hole\s+)?(?:grid|array|matrix)\b(?:\s+of\b)?", t)
        if gm and tid in ("custom", "mounting_plate"):
            grid = (int(gm.group(1)), int(gm.group(2)))
            t = t.replace(gm.group(0), " grid ", 1)

        # "six 3 mm mounting holes", "four 5 mm holes" on a plate: the diameter of those holes
        for m in list(re.finditer(rf"{NUM}{UNIT}\s+(?:(mounting|lightening|corner|pattern|cent(?:er|re)|screw)\s+)?holes?\b", t)):
            if not m.group(2):
                continue  # a bare number before "holes" is a count
            kind = (m.group(3) or "").replace("centre", "center")
            if not kind and action == "modify" and tid == "mounting_plate" and re.search(r"\badd\s+(?:\w+\s+)?$", t[:m.start()]):
                kind = "pattern"  # "add two 4 mm holes": the new ones, not the corner holes that are there
            if not kind and grid and "pattern_hole_diameter" in pnames:
                kind = "pattern"  # "a 4x2 grid of 5 mm holes"
            name = f"{kind}_hole_diameter" if kind else (hp if hp and hp != "bore_diameter" else None)
            if name in pnames and name not in updates:
                setp(name, _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), f" {kind} holes ", 1)

        # --- explicit "A x B x C" dimensions
        m = re.search(rf"{NUM}\s*(?:mm)?\s*x\s*{NUM}\s*(?:mm)?(?:\s*x\s*{NUM})?{UNIT}", t)
        # "5 in x 3 in", "5cm x 5cm x 2cm": a unit on every number
        mu = re.search(rf"{NUM}{UNIT}\s*x\s*{NUM}{UNIT}(?:\s*x\s*{NUM}{UNIT})?", t)
        each_unit = bool(mu and (mu.group(2) or (mu.group(4) and mu.group(6))) and tid != "threaded_fastener"
                         and not re.match(r"\s*(?:\w+\s+)?(?:pocket|slot|cutout|recess|window|rect\w*|square|section|opening)",
                                          t[mu.end():]))
        if tid not in ("custom", "mounting_plate", "bracket", "enclosure"):
            m = None  # leave dimensions for the part's own parser or the unused-size list
            each_unit = False
        if m and re.match(r"\s*(?:\w+\s+)?(?:pocket|slot|cutout|recess|window|rect\w*|square|section|opening)", t[m.end():]):
            m = None  # "10 x 10 mm pocket" is a feature, not the part size
        dims = None
        if each_unit:
            last = mu.group(6) or mu.group(4)
            dims = (_to_mm(float(mu.group(1)), mu.group(2) or mu.group(4)), _to_mm(float(mu.group(3)), mu.group(4) or last),
                    _to_mm(float(mu.group(5)), mu.group(6) or last) if mu.group(5) else None)
            t = t.replace(mu.group(0), " ")
        elif m:
            unit = m.group(4)
            dims = (_to_mm(float(m.group(1)), unit), _to_mm(float(m.group(2)), unit),
                    _to_mm(float(m.group(3)), unit) if m.group(3) else None)
            t = t.replace(m.group(0), " ")
        else:  # "120 by 80", "60mm by 40mm by 20mm": the same sizes in words
            m = re.search(rf"{NUM}{UNIT}\s*by\s*{NUM}{UNIT}(?:\s*by\s*{NUM}{UNIT})?", t)
            if m and tid in ("enclosure", "custom", "mounting_plate", "bracket"):
                last = m.group(6) or m.group(4)
                dims = (_to_mm(float(m.group(1)), m.group(2) or m.group(4) or last), _to_mm(float(m.group(3)), m.group(4) or last),
                        _to_mm(float(m.group(5)), m.group(6) or last) if m.group(5) else None)
                t = t.replace(m.group(0), " ")
        if not dims and tid in ("enclosure", "custom", "mounting_plate"):
            # "plate 100 mm square": both sides
            m = re.search(rf"{NUM}{UNIT}\s+square\b(?!\s+(?:flange|pocket|holes?|section|opening|tube|cutout|window|"
                          r"recess|slot|bar|rod|boss|peg|post))", t)
            if m and m.group(2):
                dims = (_to_mm(float(m.group(1)), m.group(2)),) * 2 + (None,)
                t = t.replace(m.group(0), " ")
        if dims:
            a, b, c = dims
            if tid in ("enclosure", "custom"):
                setp("length", a), setp("width", b)
                if c:
                    setp("height", c)
            elif tid == "mounting_plate":
                setp("length", a), setp("width", b)
                if c:
                    setp("thickness", c)
            elif tid == "bracket":
                setp("base_length", a), setp("upright_height", b)
                if c and c <= 12 and c < 0.4 * min(a, b):  # "L-bracket 40x30x5": two legs and a thickness
                    setp("thickness", c, f"Read {a:g} × {b:g} × {c:g} as base × upright × thickness.")
                elif c:
                    setp("width", c)

        # --- fasteners
        msize = re.search(r"\bm(2\.5|2|3|4|5|6|8)\b", t)
        mkey = f"m{msize.group(1)}" if msize else None

        # --- the template's own vocabulary (Template.parse_text). New part families parse
        # their phrases there, in their own file; the blocks below are the original families'.
        ctx = ParseContext(text=t, set=setp, updates=updates, assumptions=assumptions,
                           current=current, action=action, fastener=mkey)
        t = tpl.parse_text(ctx)

        # --- template-specific phrases (run before generic dimension matching)
        if tid == "wheel":
            m = re.search(rf"{NUM}{UNIT}\s*(?:diameter\s+|dia\.?\s+|ø\s*)?(?:\w+\s+)?wheel", t)
            if m and not re.search(r"wide|width|thick", m.group(0)):
                setp("diameter", _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), " wheel ")
            m = re.search(rf"{NUM}{UNIT}\s*(?:across|in diameter|dia\b|od\b)", t) or \
                re.search(rf"wheel\s*,\s*{NUM}{UNIT}\s*(?=,|$|\s(?:with|and)\b)", t)
            if m and "diameter" not in updates:
                setp("diameter", _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), " wheel ")
            m = re.search(rf"{NUM}{UNIT}\s*(?:thick|wide|width)\b", t)
            if m:
                setp("width", _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), " ")
            if re.search(r"double[\s-]?d\b|\bdd\b", t):
                setp("bore_type", "double_d")
            elif re.search(r"\bd[\s-]?(shaped|shaft|cut|profile|bore|hole)|\bflat\b", t):
                setp("bore_type", "d_shaft")
            elif re.search(r"\bhex", t):
                setp("bore_type", "hex")
            elif re.search(r"round\s+(?:[\d.]+\s*(?:mm)?\s+)?(?:shaft|bore|hole|axle)", t):
                setp("bore_type", "round")
            m = re.search(rf"(?:shaft|bore|axle)(?:\s+hole)?\s*(?:diameter\s*)?(?:to|of|=|:|is)?\s*{NUM}{UNIT}", t) \
                or re.search(rf"{NUM}{UNIT}\s*{BORE_NOUN}", t)
            if m:
                setp("bore_diameter", _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m.group(0), " ")
            # "no groove" is the tire groove (a wheel's other grooves are named: traction, tread);
            # "no grooves" is both
            if re.search(r"(no|remove|without|delete)\s+(the\s+)?(tire|tyre)\s+groove|\bno\s+grooves?\b", t):
                setp("tire_groove", False)
            elif re.search(r"(tire|tyre|o-?ring|rubber)", t) and re.search(r"groove|recess|channel|seat", t):
                setp("tire_groove", True)
                m = re.search(rf"groove\s*(?:\w+\s+){{0,3}}?{NUM}{UNIT}\s*deep", t)
                if m:
                    setp("tire_groove_depth", _to_mm(float(m.group(1)), m.group(2)))
            if re.search(r"(no|remove|without|delete)\s+(the\s+)?(traction|tread)", t) or (
                    re.search(r"\bno\s+grooves\b", t) and base.get("traction_grooves")):
                setp("traction_grooves", 0)
            elif re.search(r"traction|treads?\b|grip", t):
                n = _count(t, r"(?:traction|tread|grooves)")
                setp("traction_grooves", n or base.get("traction_grooves") or 24,
                     None if n else "Traction groove count not given — used 24 evenly spaced grooves.")
            if re.search(r"(no|remove|without|delete)\s+(the\s+)?mounting holes", t):
                setp("mounting_holes", 0)
            elif re.search(r"mounting holes|bolt holes|screw holes", t):
                n = _count(t, r"(?:mounting|bolt|screw)?\s*holes")
                setp("mounting_holes", n or 4, None if n else "Hole count not given — used 4.")
                if mkey:
                    setp("mounting_hole_diameter", round(METRIC_CLEARANCE[mkey] - 0.2, 2))
                post.append("wheel_mounting")
            if re.search(r"(no|remove|without)\s+lightening", t):
                setp("lightening_holes", 0)
            elif re.search(r"lighten|lightening|reduce (the )?weight|lighter|spokes", t):
                n = _count(t, r"(?:lightening\s+)?(?:holes|spokes|cutouts)")
                setp("lightening_holes", n or 5, None if n else "Used 5 lightening holes.")
                if re.search(r"\bspokes?\b", t):
                    assumptions.append("FORGE's wheel has no spokes: these are round lightening holes in its web.")
                post.append("wheel_lightening")
            if re.search(r"flush web|support[\s-]?free|without supports|no supports", t):
                setp("web_position", "flush")
            if re.search(r"\btpu (tire|tyre)|(separate|printed|flexible) (tpu )?(tire|tyre)|(tire|tyre) (part|component)"
                         r"|\bwith\s+(?:an?\s+)?(?:rubber\s+)?(?:tire|tyre)\b(?!\s+groove)", t):
                setp("include_tire", True)
                setp("tire_groove", True)

        if tid in ("spur_gear", "gear_pair"):
            m = re.search(rf"{NUM}\s*(?:°|deg(?:ree)?s?)\s*(?:helix|helical)|helix\s*(?:angle)?\s*(?:of|=|to)?\s*{NUM}", t)
            if not m and re.search(r"\bhelical\b|\bhelix\b", t) and "pressure" not in t:
                m = re.search(rf"{NUM}\s*(?:°|deg(?:ree)?s?\b)()", t)  # "helical gear, 24 teeth, 15 degrees"
                if m:
                    t = t.replace(m.group(0), " ", 1)
            if m:
                setp("helix_angle", float(m.group(1) or m.group(2)))
                t = t.replace(m.group(0), " helical ")
            elif re.search(r"\bno\s+helix|\bstraight[\s-]cut|\bspur\b", t) and not re.search(r"helical", t):
                if base.get("helix_angle"):
                    setp("helix_angle", 0.0)
            elif re.search(r"\bhelical\b", t) and not base.get("helix_angle"):
                setp("helix_angle", 20.0, "Helix angle not given — used 20° (typical 15–30°).")
            if re.search(r"left[\s-]hand", t):
                setp("helix_hand", "left")
            elif re.search(r"right[\s-]hand", t):
                setp("helix_hand", "right")

        if tid == "threaded_fastener":
            from .threads import SIZES
            m = re.search(r"\bm(\d+(?:\.\d+)?)\b(?:\s*x\s*(\d+(?:\.\d+)?)\b)?", t)
            if m and f"m{m.group(1)}" in SIZES:
                setp("size", f"m{m.group(1)}")
                if m.group(2):
                    setp("length", float(m.group(2)))
                t = t.replace(m.group(0), " ")
            elif m:
                assumptions.append(f"M{m.group(1)} isn't an ISO coarse size FORGE has — kept {base['size'].upper()}.")
            which = refusals.fastener_named(t)  # "a screw for an M4 nut": the screw
            if re.search(r"\bnuts?\b", which):
                setp("kind", "hex_nut")
            elif re.search(r"threaded rod|all[\s-]?thread|\bstuds?\b", which):
                setp("kind", "threaded_rod")
            elif re.search(r"\bbolts?\b|machine screw", which):
                setp("kind", "hex_bolt")
            if re.search(r"fully threaded", t):
                setp("thread_length", 0.0)
            m = re.search(rf"thread(?:ed)?\s*length\s*(?:of)?\s*{NUM}{UNIT}|{NUM}{UNIT}\s*(?:of\s+)?thread\b", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("thread_length", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            clearance = re.search(rf"{NUM}{UNIT}\s*print clearance", t)
            if clearance:
                setp("clearance", to_mm(float(clearance[1]), clearance[2]))
                t = t.replace(clearance[0], " ", 1)
            if re.search(r"nominal|no clearance|exact size|for machining", t):
                setp("clearance", 0.0)
            m = re.search(rf"{NUM}{UNIT}\s*(?:long\s+)?(?:threaded rod|all[\s-]?thread|studs?|bolts?|rod)\b", t)
            if m and "length" not in updates:
                setp("length", _to_mm(float(m.group(1)), m.group(2)))
                if not re.search(r"\blong\b", m.group(0)) and f"m{m.group(1)}" in SIZES and not re.search(r"\b(?:length|long)\b", t):
                    # "a 10mm bolt" could just as well be an M10: said, so the length is not taken for granted
                    lead.append(f"I read {m.group(1)} mm as the length. If you meant a bolt of thread size M{m.group(1)}, say “M{m.group(1)}”.")
                t = t.replace(m.group(0), " ")

        if tid == "spur_gear":
            if re.search(r"double[\s-]?d\b", t):
                setp("bore_type", "double_d")
            elif re.search(r"\bd[\s-]?(shaped|shaft|bore|cut)", t):
                setp("bore_type", "d_shaft")
            elif re.search(r"\bhex", t):
                setp("bore_type", "hex")
            n = _count(t, r"(?:tooth|teeth)\b")
            mt = None if n else (re.search(r"(?<![\d.])(\d+)-(?:tooth|teeth)\b", t)  # "30-tooth"
                                 or re.search(r"(?<![\d.])(\d+)\s*t\b", t))  # "30T"
            if mt:
                n = int(mt.group(1))
                t = t.replace(mt.group(0), " ")
            if n:
                setp("teeth", n)
            m = re.search(rf"(?:module|mod|\bm)\s*(?:of|=)?\s*{NUM}", t)
            if m:
                setp("module", float(m.group(1)))
            m = re.search(rf"{NUM}\s*(?:°|deg(?:ree)?s?)\s*(?:pressure)?", t)
            if m and "pressure" in t:
                setp("pressure_angle", float(m.group(1)))
                t = t.replace(m[0], " ", 1)
            m = re.search(rf"face\s*width\s*(?:of|to)?\s*{NUM}{UNIT}|{NUM}{UNIT}\s*face(?:\s*width)?\b", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("face_width", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            m = re.search(rf"{NUM}{UNIT}\s*(?:{BORE_NOUN}|hole\b)|(?:bore|shaft)\s*(?:to|of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("bore_diameter", _to_mm(float(g[0]), g[1] if len(g) > 1 and not g[1][0].isdigit() else None))
                t = t.replace(m.group(0), " ")
            if re.search(r"\bhub\b", t) and not re.search(r"no hub|remove (the )?hub", t):
                if not base.get("hub_diameter"):
                    bd = updates.get("bore_diameter", base["bore_diameter"])
                    setp("hub_diameter", round(bd * 2.4 + 4, 1), "Added a hub ≈ 2.4× bore + 4 mm.")
            if re.search(r"no hub|remove (the )?hub", t):
                setp("hub_diameter", 0)
            if re.search(r"no\s+lightening", t):
                setp("lightening_holes", 0)
            elif re.search(r"lighten|lightening|reduce (the )?weight|lighter", t):
                n = _count(t, r"(?:lightening\s+)?(?:holes|cutouts)")
                setp("lightening_holes", n or 5, None if n else "Used 5 lightening holes.")
                post.append("gear_lightening")

        if tid == "gear_pair":
            m = re.search(rf"(?:module|mod)\s*(?:of|=)?\s*{NUM}", t)
            if m:
                setp("module", float(m.group(1)))
            mp = re.search(r"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth)\s+pinion", t)
            mg = re.search(r"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth)\s+(?:driven\s+|output\s+)?gear\b", t)
            both = (re.search(r"(?<![\d.])(\d+)(?:[\s-]*(?:tooth|teeth|t)\b)?\s*(?:and|&|/|,)\s*(?:an?\s+)?(\d+)[\s-]*(?:tooth|teeth|t)\b", t)
                    or re.search(r"(?<![\d.])(\d+)\s*:\s*(\d+)(?![\d.])", t))
            if both and min(int(both.group(1)), int(both.group(2))) < 6:
                both = None  # "3:1" is a ratio, "24:48" are tooth counts
            if both and not (mp or mg):  # "18 and 45 teeth": the smaller one is the pinion
                z = sorted((int(both.group(1)), int(both.group(2))))
                setp("pinion_teeth", z[0]), setp("gear_teeth", z[1])
                t = t.replace(both.group(0), " ")
                mg = both
            if mp:
                setp("pinion_teeth", int(mp.group(1)))
            if mg and mg is not both:
                setp("gear_teeth", int(mg.group(1)))
            mr = _ratio(t)
            if mr:
                t = t.replace(mr.group(0), " ratio ")
            if mr and not mg:
                ratio = _ratio_value(mr)
                z1 = updates.get("pinion_teeth", base["pinion_teeth"])
                setp("gear_teeth", int(round(z1 * ratio)),
                     f"Gear teeth = round({z1} × {ratio:g}) = {int(round(z1 * ratio))} for a {ratio:g}:1 ratio.")
            m = re.search(rf"pinion\s*(?:\w+\s+){{0,3}}?(?:on\s+an?\s+)?{NUM}{UNIT}\s*(?:d[\s-]?shaft|shaft|bore)|{NUM}{UNIT}\s*(?:d[\s-]?shaft|shaft)\s*(?:\w+\s+){{0,2}}?pinion", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("pinion_bore", _to_mm(float(g[0]), g[1] if len(g) > 1 and not g[1][0].isdigit() else None))
                # Keep the shaft description for bore type detection below.
                group = 1 if m[1] else 3
                end = m.end(group + 1) if m[group + 1] else m.end(group)
                t = t[:m.start(group)] + " " + t[end:]
            if re.search(r"pinion[^.,]*\bd[\s-]?(shaft|shaped)", t) or re.search(r"\bd[\s-]?shaft[^.,]*pinion", t):
                setp("pinion_bore_type", "d_shaft")
            m = re.search(rf"{NUM}{UNIT}\s*(?:gear\s+)?bore\b(?![^.,]*pinion)", t)
            if m:
                setp("gear_bore", _to_mm(float(m.group(1)), m.group(2)))
                t = t.replace(m[0], " ", 1)
            if re.search(r"(no|without|remove)\s+(the\s+)?(base\s+)?plate", t):
                setp("base_plate", False)
            elif re.search(r"base\s*plate|mounting plate|on a plate", t):
                setp("base_plate", True)

        if tid == "timing_pulley":
            if re.search(r"htd\s*-?\s*5\s*m|\b5m\b|5 ?mm pitch", t):
                setp("profile", "htd5m")
            elif re.search(r"htd\s*-?\s*3\s*m|\b3m\b|3 ?mm pitch", t):
                setp("profile", "htd3m")
            elif re.search(r"\bgt2\b|\b2gt\b", t):
                setp("profile", "gt2")
            other = re.search(r"\b(at?(?:2\.5|5|10)|t(?:2\.5|5|10)|gt3|xl)\b(?=\s*(?:timing|belt|pulley|profile|,|$))", t)
            if other and "profile" not in updates:
                assumptions.append(f"Not available: the {other.group(1).upper()} belt profile. FORGE makes GT2, HTD 3M and HTD 5M "
                                   f"pulleys; this one is {str(base.get('profile', 'gt2')).upper()}.")
                t = t.replace(other.group(0), " ", 1)
            t = re.sub(r"htd\s*-?\s*[35]\s*m\b|\b[35]m\b(?=\s*(?:belt|pulley|profile|,|$))|\bgt2\b|\b2gt\b", " ", t)
            m = re.search(r"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth|t)\b", t)
            if m:
                setp("teeth", int(m.group(1)))
                t = t.replace(m.group(0), " ")
            m = re.search(rf"{NUM}{UNIT}\s*(?:wide\s+)?belt|belt\s*width\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("belt_width", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            if re.search(r"double[\s-]?d\b", t):
                setp("bore_type", "double_d")
            elif re.search(r"\bd[\s-]?(shaped|shaft|bore|cut)", t):
                setp("bore_type", "d_shaft")
            elif re.search(r"\bhex", t):
                setp("bore_type", "hex")
            elif re.search(r"round\s+(?:[\d.]+\s*(?:mm)?\s+)?(?:shaft|bore|hole|axle)", t):
                setp("bore_type", "round")
            m = re.search(rf"{NUM}{UNIT}\s*(?:{BORE_NOUN}|hole\b)|(?:bore|shaft)\s*(?:to|of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("bore_diameter", _to_mm(float(g[0]), g[1] if len(g) > 1 and not g[1][0].isdigit() else None))
                t = t.replace(m.group(0), " ")
            if re.search(r"(no|without)\s+flanges?|flangeless", t):
                setp("flanges", False)
            if re.search(r"\bno\s+(?:set\s*screws?|grub)", t):
                setp("set_screws", 0)
            elif re.search(r"set\s*screws?|grub", t):
                n = _count(t, r"set\s*screws?")
                setp("set_screws", min(n or max(int(base.get("set_screws") or 0), 1), 4))
                if mkey:
                    setp("set_screw_diameter", METRIC_TAP[mkey])
            elif re.search(r"(no|without)\s+(set\s*screws?|hub)", t):
                setp("set_screws", 0)
            if re.search(r"(no|without)\s+hub", t):
                setp("hub_diameter", 0), setp("hub_length", 0), setp("set_screws", 0)

        if tid == "belt_drive":
            if re.search(r"htd\s*-?\s*5\s*m|\b5m\b", t):
                setp("profile", "htd5m")
            elif re.search(r"htd\s*-?\s*3\s*m|\b3m\b", t):
                setp("profile", "htd3m")
            elif re.search(r"\bgt2\b|\b2gt\b", t):
                setp("profile", "gt2")
            t = re.sub(r"htd\s*-?\s*[35]\s*m\b|\b[35]m\b(?=\s*(?:belt|pulley|profile|,|$))|\bgt2\b|\b2gt\b", " ", t)
            m = (re.search(r"(?<![\d.])(\d+)(?:[\s-]*(?:tooth|teeth|t)\b)?\s*(?:and|&|/|to)\s*(?:an?\s+)?(\d+)[\s-]*(?:tooth|teeth|t)\b", t)
                 or next((x for x in [re.search(r"(?<![\d.])(\d+)\s*:\s*(\d+)(?![\d.])", t)]
                          if x and min(int(x.group(1)), int(x.group(2))) >= 6), None)  # "16:48" are tooth counts, "3:1" a ratio
                 or re.search(r"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth|t)\b[^.,]*?(?:driver|motor|input|small)[^.,]*?"
                              r"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth|t)\b", t))
            if m:
                setp("driver_teeth", int(m.group(1))), setp("driven_teeth", int(m.group(2)))
                t = t.replace(m.group(0), " ")
            else:
                # "a 20-tooth driver", or the role first: "driver 20 teeth, driven 60 teeth" (the 60 was dropped)
                def role(words: str):
                    return (re.search(rf"(?<![\d.])(\d+)[\s-]*(?:tooth|teeth|t)\s+(?:{words})", t)
                            or re.search(rf"\b(?:{words})(?:\s+pulley)?\s*(?:has|with|of|:|=)?\s*(\d+)[\s-]*(?:tooth|teeth|t)\b", t))
                md, mn = role("driver|motor|input|small"), role("driven|output|large|big")
                if md:
                    setp("driver_teeth", int(md.group(1)))
                if mn:
                    setp("driven_teeth", int(mn.group(1)))
            mr = _ratio(t)
            if mr:
                t = t.replace(mr.group(0), " ratio ")
            if mr and "driven_teeth" not in updates:
                z1, ratio = updates.get("driver_teeth", base["driver_teeth"]), _ratio_value(mr)
                setp("driven_teeth", int(round(z1 * ratio)),
                     f"Driven teeth = round({z1} × {ratio:g}) for a {ratio:g}:1 ratio.")
            m = re.search(rf"{NUM}{UNIT}\s*(?:apart|centres|centers|between (?:the )?shafts)|(?:centre|center)[\s-]*(?:to[\s-]*(?:centre|center)\s*)?distance\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("centre_distance", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            m = re.search(rf"{NUM}\s*(mm|millimet\w*)\s*(?:wide\s+)?belt|{NUM}{UNIT}\s*wide\s+belt|belt\s*width\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("belt_width", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            if re.search(r"(no|without)\s+(base\s+)?plate", t):
                setp("base_plate", False)
            elif re.search(r"base\s*plate|mounting plate|on a plate", t):
                setp("base_plate", True)

        if tid == "bearing_housing":
            m = re.search(r"\b(625|626|688|608|6000|6001|6002|6200|6201|6202|6204)(?:[\s-]?(?:2rs|zz|rs))?\b", t)
            if m:
                setp("bearing", m.group(1))
            from .templates.bearing_housing import BEARINGS
            # Only the bearing description can select a catalog entry. The following
            # block width is a different dimension.
            bearing_text = re.split(r"\b(?:pillow )?block\s+(?=\d|width)", t)[0]
            od_label = r"(?:od|outer diameter|outside diameter)"
            od = (re.search(rf"{NUM}{UNIT}\s*{od_label}\b", bearing_text)
                  or re.search(rf"\b{od_label}\s*(?:of|is|:|=)?\s*{NUM}{UNIT}", bearing_text))
            width = (re.search(rf"{NUM}{UNIT}\s*(?:wide|width)\b", bearing_text)
                     or re.search(rf"\bwidth\s*(?:of|is|:|=)?\s*{NUM}{UNIT}", bearing_text))
            if od and width and (od.end() <= width.start() or width.end() <= od.start()):
                sizes = (to_mm(float(od[1]), od[2]), to_mm(float(width[1]), width[2]))
                matches = [code for code, dims_mm in BEARINGS.items() if dims_mm[1:] == sizes]
                if len(matches) != 1 or (m and m[1] not in matches):
                    return _refuse("clarify", current, "Which catalog bearing should the housing fit?")
                setp("bearing", matches[0], f"Matched bearing {matches[0]} by outside diameter and width.")
                for match in sorted((od, width), key=lambda item: item.start(), reverse=True):
                    t = t[:match.start()] + " " + t[match.end():]
            lip = re.search(rf"{NUM}{UNIT}\s*(?:through|thru)\s+behind\b", t)
            if lip:
                setp("lip_diameter", to_mm(float(lip[1]), lip[2]))
                t = t.replace(lip[0], " ")
            if re.search(r"\bblock\s+\d|\baxis height\b|above (?:the )?base", t):
                setp("style", "pillow_block", "The block envelope is derived from the bearing, wall and bolt layout.")
            if re.search(r"pillow|plummer", t):
                setp("style", "pillow_block")
            elif re.search(r"square\s+flange|4[\s-]bolt flange|four[\s-]bolt flange", t):
                setp("style", "flange_square")
            elif re.search(r"flange", t):
                setp("style", "flange_round")
            if mkey:
                setp("bolt_diameter", METRIC_CLEARANCE[mkey])
            if re.search(r"\bno\s+(?:[\w-]+\s+)?slot", t):
                setp("slotted", False)  # "without slots", "no mounting slots"
            elif re.search(r"\bslots?\b|slotted|tension", t):
                setp("slotted", True)
            elif re.search(r"\bholes\b", t) and updates.get("style", base.get("style")) == "pillow_block":
                setp("slotted", False)
            n = _count(t, r"(?:bolts?|holes|screws)")
            if n and updates.get("style", base.get("style")) == "flange_round":
                setp("bolt_count", n)
            m = re.search(rf"{NUM}{UNIT}\s*walls?|walls?\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("wall", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")
            t = re.sub(r"\b(625|626|688|608|6000|6001|6002|6200|6201|6202|6204)\b", " ", t)

            if cur_val(updates, base, "style") == "pillow_block":
                axis = re.search(rf"(?:axis height|shaft (?:height|cent(?:er|re))|cent(?:er|re) of (?:the )?shaft)\s*(?:of|is|:)?\s*{NUM}{UNIT}", t)
                if axis and "wall" not in updates:
                    height = to_mm(float(axis[1]), axis[2])
                    pocket = tpl._g({**base, **updates})["pocket"]
                    setp("wall", height - pocket / 2, f"Set the radial wall for a shaft axis {height:g} mm above the base.")
                    t = t.replace(axis[0], " ", 1)

        if tid == "shaft_coupler":
            nm = re.search(r"\bnema\s*-?\s*(17|23)(?:\s+(?:stepper|motor))*(?:\s+shaft)?", t)
            if nm:  # the motor's frame size is not its shaft: "a coupler for a NEMA 17 shaft" bored 17 mm
                d = "5 mm" if nm.group(1) == "17" else "6.35 mm"
                t = t.replace(nm.group(0), f" {d} shaft ", 1)
                assumptions.append(f"NEMA {nm.group(1)} motor: took its usual {d} shaft. Check yours; some differ.")
            m = re.search(rf"{NUM}{UNIT}\s*(?:(?!long|wide|thick|tall|in\b|outer|outside|od\b)\w+\s+){{0,3}}?(?:shaft|bore)?\s*(?:to|and)\s*(?:an?\s+)?{NUM}{UNIT}"
                          r"(?!\s*(?:set|grub|screws?|long|wide|thick|od\b|outer|outside))", t)
            if m:
                setp("bore_a_diameter", _to_mm(float(m.group(1)), m.group(2)))
                setp("bore_b_diameter", _to_mm(float(m.group(3)), m.group(4)))
                od = max(updates["bore_a_diameter"], updates["bore_b_diameter"]) + 10
                if od > base["outer_diameter"]:
                    setp("outer_diameter", round(od, 1), f"Outer diameter set to {od:.1f} mm for ≥ 5 mm walls.")
                t = t.replace(m.group(0), " ")
            m = re.search(rf"(?:\b(?:two|both|2)\s+){NUM}{UNIT}\s*shafts\b|\bfor\s+{NUM}{UNIT}\s*shafts\b", t)
            if m and "bore_a_diameter" not in updates:
                g = [x for x in m.groups() if x]
                v = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                setp("bore_a_diameter", v), setp("bore_b_diameter", v)
                t = t.replace(m.group(0), " ")
            if re.search(r"\bno\s+(?:set\s*screws?|grub)", t):
                setp("set_screws", 0)
            elif re.search(r"set\s*screws?|grub", t):
                n = _count(t, r"set\s*screws?")
                setp("set_screws", min(n or max(int(base.get("set_screws") or 0), 1), 4))
                if mkey:
                    setp("set_screw_diameter", METRIC_TAP[mkey])
            if re.search(r"clamp", t):
                setp("clamp_slot", True)
            if "lead screw" in t and "bore_b_diameter" not in updates:
                setp("bore_b_diameter", 8.0, "Assumed an 8 mm (T8) lead screw.")

        if tid == "bracket":
            if action == "create" and not dims and any(name == "L bracket" for _, name in named):
                assumptions.append("Bracket dimensions use the defaults in the Sizes tab.")
            legs = re.search(rf"\b(?:arms|legs|sides)\s*(?:of|are|=|:)?\s*{NUM}{UNIT}\s*(?:and|&)\s*{NUM}{UNIT}", t)
            if legs:
                setp("base_length", to_mm(float(legs[1]), legs[2] or legs[4]))
                setp("upright_height", to_mm(float(legs[3]), legs[4] or legs[2]))
                t = t.replace(legs[0], " ")
            if re.search(r"\b(?:a|one|1)\s+(?:[\d.]+\s*(?:mm|cm|inch(?:es)?)\s+)?(?:screw\s+)?holes?\b[^,;]*?\beach (?:free )?(?:end|leg|side)", t):
                setp("base_holes", 1)
                setp("upright_holes", 1)
                if re.search(r"from (?:each|the) (?:free )?(?:end|tip)", t):
                    assumptions.append("Hole centers are fixed by the bracket template, so the end offset is not adjustable.")
            m = re.search(rf"{NUM}\s*(mm|cm|in(?:ch(?:es)?)?\b|\")\s*(?:long\s+)?(?:arms?|legs?|sides?)\b"
                          rf"|\b(?:arms?|legs?|sides?)\s*(?:of|are|=)?\s*{NUM}{UNIT}", t)
            if m and "base_length" not in updates:
                g = [x for x in m.groups() if x]
                v = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                setp("base_length", v), setp("upright_height", v)
                t = t.replace(m.group(0), " ")
            # "80 mm tall and 60 mm deep", "50 mm long": the upright and the base leg
            for words, name in ((r"tall|high", "upright_height"), (r"deep|long", "base_length")):
                m = re.search(rf"{NUM}{UNIT}\s*(?:{words})\b(?!\s+(?:slots?|holes?|gussets?|ribs?|screws?|bolts?))", t)
                if m and name not in updates and not re.search(r"%|percent", t[m.end():m.end() + 2]):
                    setp(name, _to_mm(float(m.group(1)), m.group(2)))
                    t = t.replace(m.group(0), " ")
            n = _count(t, r"holes?\s+(?:on|in|per)\s+each\s+(?:leg|side)")
            if n is not None:
                setp("base_holes", n), setp("upright_holes", n)
            elif re.search(r"\b(?:no|without(?: any)?|zero) (?:screw |bolt |mounting )?holes?\b", t):
                setp("base_holes", 0), setp("upright_holes", 0)
            else:
                t = re.sub(rf"(?<![\w.])(\d+|a|{'|'.join(NUM_WORDS)})\s+pairs?\s+of\s+((?:screw |bolt |mounting )?holes?\b)",      # "two pairs of holes" are four
                           lambda m: f"{2 * (int(m[1]) if m[1].isdigit() else NUM_WORDS.get(m[1], 1))} {m[2]}", t)
                legs = (("base_holes", "(?:base|bottom|shelf|horizontal)"), ("upright_holes", "(?:upright|wall|vertical|back)"))
                for name, leg in legs:                           # "2 holes in the base and 1 in the upright"
                    where = re.search(rf"(?<![\w.])(\d+|{'|'.join(NUM_WORDS)})\s+((?:{NUM}\s*mm\s+)?(?:[mM]\d+\s+)?(?:(?:screw |bolt |mounting |clearance )?holes?\s+)?)(?:in|on|at|through)\s+the\s+{leg}\b(?:\s+(?:leg|plate|part|side|flange))?", t)
                    if where and re.search(r"\bholes?\b", t):
                        setp(name, int(where[1]) if where[1].isdigit() else NUM_WORDS[where[1]])
                        t = t.replace(where[0], f" {where[2] or 'holes'} ")
                n = None if {"base_holes", "upright_holes"} & set(updates) or action != "create" or re.search(r"\brows? of\b", t) else _count(t, r"(?:screw |bolt |mounting |clearance )?holes?\b(?!\s+(?:per|(?:(?:in|on|at)\s+)?(?:each|every|both))\b)")
                if n and n <= 20 and not re.search(r"\b(?:base|upright|leg|side|wall|vertical|horizontal|bottom|top) holes?\b", t):      # "with two holes": all of them, shared by the legs
                    setp("upright_holes", n - n // 2)
                    setp("base_holes", n // 2, f"{n} hole{'s' * (n > 1)} in all: {n - n // 2} in the upright, {n // 2} in the base. Say e.g. “{max(2, n)} holes on each leg” for more.")
                    t = re.sub(rf"(?<![\w.])(?:{n}|a|one|single)\s+(?=(?:screw |bolt |mounting |clearance )?hole\b)", "", t)       # "one hole" is no hole of 1 mm
            if mkey:
                setp("hole_diameter", METRIC_CLEARANCE[mkey])
            else:  # "two 5 mm screw holes": the size before the noun is the hole diameter
                m = re.search(rf"{NUM}\s*(mm|cm|in(?:ch(?:es)?)?\b|\")\s*(?:screw|bolt|mounting|clearance|through|diameter|dia\.?)?\s*holes?\b", t)
                if m:
                    setp("hole_diameter", _to_mm(float(m.group(1)), m.group(2)))
                    t = t.replace(m.group(0), " holes ")
            if re.search(r"(no|remove|without)\s+gusset", t):
                setp("gusset", False)
            elif re.search(r"gusset|rib|reinforc|stiff", t):
                many = _count(t, r"(?:gussets?|ribs?)\b") or 1
                setp("gusset", True, f"Not done: {many} of them. This bracket takes one gusset." if many > 1 else None)
            if re.search(r"slot", t):
                setp("slotted_holes", not re.search(r"(no|remove|without)\s+slot", t))

        # a named circuit board ("a box for an Arduino Uno"): taken out of the text here, so its
        # model number isn't read as a size; an enclosure is sized around it below
        board = next(((name, bl, bw) for pat, name, bl, bw in BOARDS if (bm := re.search(pat, t))), None)
        if board:
            t = t.replace(bm.group(0), " ")
        if tid == "enclosure":
            bottom = re.search(rf"{NUM}{UNIT}\s*(?:bottom|floor)\b", t)
            if bottom:
                setp("floor", to_mm(float(bottom[1]), bottom[2]))
                t = t.replace(bottom[0], " ")
            if re.search(r"(no|remove|without)\s+lid|\bopen[\s-]top(?:ped)?\b|\blidless\b", t):
                setp("lid", False)
                if base.get("vent_slots") and not re.search(r"vent|airflow|cooling", t):
                    setp("vent_slots", 0, "The vent slots are cut in the lid, so they go with it.")
            elif re.search(r"\blid\b", t):
                setp("lid", True, "The lid is held by four screws, not by a snap." if re.search(r"\bsnap|\bclick", t) else None)
            if re.search(r"(no|remove|without)\s+(screw\s+)?bosses", t):
                setp("bosses", False)
            elif re.search(r"boss", t):
                setp("bosses", True)
            if mkey and "boss" in t:
                setp("screw_hole_diameter", METRIC_TAP[mkey])
            if re.search(r"(no|remove|without)\s+vent", t):
                setp("vent_slots", 0)
            elif re.search(r"vent|ventilation|airflow|cooling", t):
                n = _count(t, r"(?:vent(?:ilation)?\s+)?(?:slots|vents)")
                if updates.get("lid") is False and not n:  # "remove the lid and the vents"
                    setp("vent_slots", 0, "The vent slots are cut in the lid, so they go with it." if base.get("vent_slots") else None)
                else:
                    setp("vent_slots", n or 8, None if n else "Used 8 vent slots.")
            m = re.search(rf"(?:cable|usb|wire)\s*(?:hole|port|opening|grommet)?\s*(?:of)?\s*{NUM}?{UNIT}", t)
            if not (m and m.group(1)):
                m = re.search(rf"{NUM}{UNIT}\s*(?:cable|usb|wire)(?:\s+[a-z]+)?\s*(?:hole|port|opening|grommet|gland)", t)
            if re.search(r"cable|usb|wire (hole|port)", t):
                d = _to_mm(float(m.group(1)), m.group(2)) if m and m.group(1) else 8.0
                if "usb" in t and not (m and m.group(1)):
                    d = 12.0
                setp("cable_hole_diameter", d)
                if m and m[1]:
                    t = t.replace(m[0], " ", 1)
            m = re.search(rf"{NUM}{UNIT}\s*walls?|walls?\s*(?:to|of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("wall", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")

        if tid == "mounting_plate":
            nema = re.search(r"nema\s*(17|23)", t)
            if nema:
                sq, pilot = (31.0, 22.5) if nema.group(1) == "17" else (47.14, 38.5)
                t = re.sub(rf"\b{re.escape(f'{sq:g}')}\s*mm\s+square(?=\s+nema)", " ", t)
                setp("pattern", "grid"), setp("grid_rows", 2), setp("grid_cols", 2)
                setp("grid_spacing_x", sq), setp("grid_spacing_y", sq)
                setp("pattern_hole_diameter", 3.4 if nema.group(1) == "17" else 5.2)
                setp("center_hole_diameter", pilot,
                     f"NEMA {nema.group(1)}: {sq} mm bolt square, Ø{pilot} mm pilot clearance.")
            if re.search(r"counter\s*sinks?|countersunk", t):
                setp("countersink", True)
            if re.search(r"\b(?:no|without|remove|delete|drop)\s+(?:the\s+|any\s+)?(?:(?:four|4)\s+)?corner\s+holes", t):
                setp("corner_holes", False)
            elif action == "modify" and re.search(r"\b(?:add|with|put\s+back)\s+(?:the\s+)?(?:(?:four|4)\s+)?corner\s+holes", t):
                setp("corner_holes", True)
            if grid and not nema:  # "a 3x3 grid of holes": the longer count runs along the longer side
                L, W = float(cur_val(updates, base, "length")), float(cur_val(updates, base, "width"))
                cols, rows = (max(grid), min(grid)) if L >= W else (min(grid), max(grid))
                edge = max(2 * float(cur_val(updates, base, "corner_hole_inset")), 0.2 * min(L, W))
                sx = round((L - 2 * edge) / (cols - 1), 1) if cols > 1 else 0
                sy = round((W - 2 * edge) / (rows - 1), 1) if rows > 1 else 0
                setp("pattern", "grid"), setp("grid_rows", rows), setp("grid_cols", cols)
                setp("grid_spacing_x", max(sx or sy, 1.0)), setp("grid_spacing_y", max(sy or sx, 1.0))
                assumptions.append(f"Hole grid {cols} × {rows}, spaced {max(sx or sy, 1.0):g} × {max(sy or sx, 1.0):g} mm "
                                   f"to sit {edge:g} mm in from the edges; set the spacing in the Sizes tab.")
                t = re.sub(r"\bgrid\s+holes?\b", " ", t)
            n = _count(t, r"(?:\w+\s+){0,2}holes")
            if re.search(r"(circle|circular|bolt circle|evenly spaced|around)", t) and n:
                setp("pattern", "circular"), setp("circle_count", n)
            elif n and "pattern" not in updates and not re.search(r"corner|counter\s*s[iu]nk|\b(?:more|fewer|less|extra|additional)\b", t):
                # "change it to 8 holes", "plate with 6 holes": a number of holes with no layout named
                pat = cur_val(updates, base, "pattern")
                if pat == "circular":
                    setp("circle_count", n)
                elif pat == "none" and not (action == "create" and n == 4):  # four on a new plate are its corner holes
                    setp("pattern", "circular"), setp("circle_count", n)
                    assumptions.append(f"Put the {n} holes evenly on a {float(cur_val(updates, base, 'circle_pcd')):g} mm bolt "
                                       "circle, besides the corner holes; say “grid” or set the pattern in the Sizes tab for another layout.")
            m = re.search(rf"(?:on|around)\s+an?\s+{NUM}{UNIT}\s*(?:bolt\s+|pitch\s+)?(?:circle|pcd)\b"
                          rf"|{NUM}{UNIT}\s*(?:bolt|pitch)\s+circle|\b(?:pcd|bolt\s+circle)\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m and n:
                g = [x for x in m.groups() if x]
                setp("circle_pcd", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " circle ")
            if mkey:
                setp("corner_hole_diameter", METRIC_CLEARANCE[mkey])
                if "pattern" in updates and not nema:
                    setp("pattern_hole_diameter", METRIC_CLEARANCE[mkey])
            m = re.search(rf"{NUM}{UNIT}\s*(?:center|centre|central|middle)\s*hole"
                          rf"|{NUM}{UNIT}\s*hole\s+(?:in|at|through)\s+the\s+(?:middle|centre|center)\b"
                          rf"|(?:center|centre|central|middle)\s*hole\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = [x for x in m.groups() if x]
                setp("center_hole_diameter", _to_mm(float(g[0]), g[1] if len(g) > 1 else None))
                t = t.replace(m.group(0), " ")

        if tid == "custom":
            feats = list((current or {}).get("features") or []) if action == "modify" else []
            if re.search(r"\bcross[ -]drill", t):
                assumptions.append("The transverse hole is missing. Custom holes run along the vertical axis.")
            m = re.search(rf"{NUM}{UNIT}\s*cube", t)
            if m:
                s = _to_mm(float(m.group(1)), m.group(2))
                setp("base_shape", "box"), setp("length", s), setp("width", s), setp("height", s)
                t = t.replace(m.group(0), " ")
            if re.search(r"\bshaft\b.*\bboth ends\b", t):
                profile = _stepped_profile(t)
                if action != "create" or not profile:
                    return _refuse("clarify", current, "Give the overall length, middle length and diameter, and equal end diameters and lengths.")
                setp("base_shape", "revolve")
                points, t = profile
                feats.append({"op": "revolve", "profile": points})
            if re.search(r"\bround cover\b", t):
                setp("base_shape", "cylinder")
                count = _count(t, r"(?:screws|holes|bolts)")
                if count and re.search(r"evenly|around|circle", t):
                    diameter = METRIC_CLEARANCE[mkey or "m3"]
                    feats.append({"op": "circular_holes", "count": count, "pcd": 30, "diameter": diameter})
                    assumptions.append(f"Used Ø{diameter:g} mm screw holes on a default 30 mm circle.")
                    t = re.sub(r"\b\d+\s+(?:screws|holes|bolts)\b", " ", t)
            if action == "create" and not dims and ("round cover" in t or any(name == "block" for _, name in named)):
                assumptions.append("Unspecified body dimensions use the defaults in the Sizes tab.")
            lofted = swept = False
            # --- loft: "transition from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm"
            SEC = rf"(?:a\s+|an\s+)?(?:{NUM}\s*(?:mm)?\s*x\s*{NUM}{UNIT}\s*(?:rect\w*|square|section|opening)?|(?:ø\s*)?{NUM}{UNIT}\s*(?:circle|round|dia\w*|od)?\b)"
            m = re.search(rf"from\s+(?P<a>{SEC})\s+(?:section\s+)?to\s+(?P<b>{SEC})\s*(?:section\s+)?,?\s*"
                          rf"(?:over|across|in|and)?\s*(?P<h>\d+(?:\.\d+)?)\s*(?P<hu>mm|cm|in(?:ch(?:es)?)?\b)?\s*(?:tall|long|high|length)?", t)
            if m and re.search(r"loft|transition|duct|adapter|taper|nozzle|reducer", t):
                def sec(txt: str, z: float) -> dict:
                    r = re.search(rf"{NUM}\s*(?:mm)?\s*x\s*{NUM}{UNIT}", txt)
                    if r:
                        return {"z": z, "shape": "rect", "length": _to_mm(float(r.group(1)), r.group(3)),
                                "width": _to_mm(float(r.group(2)), r.group(3))}
                    r = re.search(rf"{NUM}{UNIT}", txt)
                    return {"z": z, "shape": "circle", "diameter": _to_mm(float(r.group(1)), r.group(2))}
                hgt = _to_mm(float(m.group("h")), m.group("hu"))
                feats = [f for f in feats if f.get("op") != "loft"] if action == "modify" else feats
                feats.insert(0, {"op": "loft", "sections": [sec(m.group("a"), 0), sec(m.group("b"), hgt)],
                                 "ruled": bool(re.search(r"straight|ruled|linear|taper|cone|conical", t))})
                setp("base_shape", "loft")
                lofted = True
                t = t.replace(m.group(0), " ")
            m = re.search(r"(?:cone|conical|tapered\s+(?:cylinder|rod|peg|pin))\b", t)
            if m and not lofted:
                d1 = re.search(rf"{NUM}{UNIT}\s*(?:base|bottom)|(?:base|bottom)\s*(?:diameter\s*)?(?:of\s+)?{NUM}{UNIT}", t)
                d2 = re.search(rf"{NUM}{UNIT}\s*(?:top|tip)|(?:top|tip)\s*(?:diameter\s*)?(?:of\s+)?{NUM}{UNIT}", t)
                hm = re.search(rf"{NUM}{UNIT}\s*(?:tall|high|long)|(?:height|length)\s*(?:of\s+)?{NUM}{UNIT}", t)
                if d1 and hm:
                    g1, gh = [x for x in d1.groups() if x], [x for x in hm.groups() if x]
                    g2 = [x for x in d2.groups() if x] if d2 else None
                    top = _to_mm(float(g2[0]), g2[1] if len(g2) > 1 else None) if g2 else None
                    if top is None:
                        top = 0.2
                        assumptions.append("Top diameter not given — cone tip blunted to Ø0.2 mm (a true point "
                                           "can't be lofted or printed).")
                    feats = [{"op": "loft", "ruled": True, "sections": [
                        {"z": 0, "shape": "circle", "diameter": _to_mm(float(g1[0]), g1[1] if len(g1) > 1 else None)},
                        {"z": _to_mm(float(gh[0]), gh[1] if len(gh) > 1 else None), "shape": "circle", "diameter": top}]}]
                    setp("base_shape", "loft")
                    lofted = True
                    for mm_ in (d1, d2, hm):
                        if mm_:
                            t = t.replace(mm_.group(0), " ")
            # --- sweep: "bent tube 8 mm OD, 6 mm ID, 90° bend, legs 40 and 50 mm, bend radius 15 mm"
            if not lofted and re.search(r"\bbent\s+(?:tube|pipe|rod)|\belbow\b|\bbend\b|\bsweep|\bswept", t) \
                    and re.search(r"tube|pipe|rod|elbow|sweep|swept", t):
                od = re.search(rf"{NUM}{UNIT}\s*(?:od|outer diameter|outside diameter|diameter|dia\b|tube|pipe|rod)", t)
                idm = re.search(rf"{NUM}{UNIT}\s*(?:id|inner diameter|inside diameter|bore)\b", t)
                legs = re.search(rf"legs?\s*(?:of\s+)?{NUM}{UNIT}\s*(?:and|x|by|,)\s*{NUM}{UNIT}", t)
                br = re.search(rf"{NUM}{UNIT}\s*bend radius|bend radius\s*(?:of\s+)?{NUM}{UNIT}", t)
                ang = re.search(rf"{NUM}\s*(?:°|deg(?:ree)?s?)\s*bend", t)
                D = _to_mm(float(od.group(1)), od.group(2)) if od else 10.0
                if not od:
                    assumptions.append("Tube diameter not given — used Ø10 mm.")
                L1, L2 = ((_to_mm(float(legs.group(1)), legs.group(2)), _to_mm(float(legs.group(3)), legs.group(4)))
                          if legs else (40.0, 40.0))
                if not legs:
                    assumptions.append("Leg lengths not given — used 40 mm each.")
                if br:
                    g = [x for x in br.groups() if x]
                    R = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                else:
                    R = round(max(1.5 * D, D / 2 + 1), 1)
                    assumptions.append(f"Bend radius not given — used {R:g} mm (1.5 × tube diameter).")
                a_deg = float(ang.group(1)) if ang else 90.0
                a = math.radians(a_deg)
                feat = {"op": "sweep", "path": [[0, 0, 0], [0, 0, L1],
                                                [round(L2 * math.sin(a), 4), 0, round(L1 + L2 * math.cos(a), 4)]],
                        "bend_radius": R, "profile": "circle", "diameter": D}
                if idm:
                    feat["inner_diameter"] = _to_mm(float(idm.group(1)), idm.group(2))
                feats = [feat]
                setp("base_shape", "sweep")
                swept = True
                for mm_ in (od, idm, legs, br, ang):
                    if mm_:
                        t = t.replace(mm_.group(0), " ")
            if lofted or swept:
                pass
            elif re.search(r"\btube\b|pipe|spacer|bushing|\bid\b|inner|inside diameter|\bring\b|collar|sleeve", t):
                setp("base_shape", "tube")
            elif re.search(r"cylinder|\bdis[ck]\b|puck|standoff|washer|\brod\b|dowel|\bpeg\b|round bar", t):
                setp("base_shape", "cylinder")
            # the holes' size may be left out ("a row of 4 holes 12 mm apart" made four corner holes and "Not used: 12 mm")
            m = re.search(rf"(?:row|line) of (\w+)\s+(?:(?:{NUM}{UNIT}|m(\d+(?:\.\d+)?)\b)\s*)?(?:through\s+|threaded\s+|tapped\s+)?holes?\s*,?\s*"
                          rf"(?:spaced|at|every)?\s*(?:at\s+)?{NUM}{UNIT}\s*(?:apart|pitch|spacing|on cent(?:er|re)s)?", t)
            if m and not (m.group(2) or m.group(4)) and re.match(r"\s*(?:in\s+)?(?:diameter|dia\b|wide|deep|thick)", t[m.end():]):
                m = None        # "a row of 4 holes 5 mm in diameter": that length is the holes' size, not their spacing
            if m and not (m.group(2) or m.group(4)) and not re.search(r"spaced|\bat\b|every|apart|pitch|spacing|on cent", m.group(0)):
                m = None        # "a row of 4 holes 12 mm": with no size given, a bare length is not taken as the spacing
            n_row = (int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS.get(m.group(1))) if m else None
            if m and n_row and n_row >= 2:
                n = n_row
                if m.group(2):
                    d = _to_mm(float(m.group(2)), m.group(3))
                elif m.group(4):
                    d = METRIC_CLEARANCE.get(f"m{m.group(4)}", float(m.group(4)) + 0.4)
                pitch = _to_mm(float(m.group(5)), m.group(6))
                row_text = m.group(0)
                # the size may come after the pitch: "a row of 4 holes 12 mm apart, 8 mm diameter" (it was dropped,
                # and the row was made with a Ø5 default said to be "not given")
                after = None if (m.group(2) or m.group(4)) else re.match(
                    rf"\s*,?\s*(?:and\s+|with\s+(?:a\s+)?|each\s+)?(?:{NUM}{UNIT}\s*(?:in\s+)?(?:diameter|dia\b\.?)"
                    rf"|(?:diameter|dia\b\.?|ø)\s*(?:of\s+)?{NUM}{UNIT})"
                    # not the size of another set of holes: "..., and diameter 8 mm holes in each corner"
                    r"(?!\s*(?:\w+\s+)?holes?\b)", t[m.end():])
                if after:
                    d = _to_mm(float(after.group(1) or after.group(3)), after.group(2) or after.group(4))
                    row_text += after.group(0)
                elif not (m.group(2) or m.group(4)):
                    # at most half the spacing, so a close row ("4 holes 3 mm apart") still leaves material between them
                    d = round(min(5.0, min(float(cur_val(updates, base, "length")), float(cur_val(updates, base, "width"))) / 6, pitch / 2), 1)
                    assumptions.append(f"Hole size not given: used Ø{d:g} mm.")
                if m.group(4) and re.search(r"threaded|tapped", m.group(0)):
                    feats.append({"op": "threaded_hole", "x": -pitch * (n - 1) / 2, "y": 0,
                                  "size": f"m{m.group(4)}", "depth": 0})
                else:
                    if re.search(r"threaded|tapped", m.group(0)):  # a thread needs its size: "4 tapped holes" made plain ones without a word
                        assumptions.append(f"Tapped holes need a metric thread size (say e.g. “M4 tapped holes”): these are plain Ø{d:g} mm holes.")
                    feats.append({"op": "hole", "x": -pitch * (n - 1) / 2, "y": 0, "diameter": d, "depth": 0})
                feats.append({"op": "linear_pattern", "target": len(feats), "count": n, "dx": pitch, "dy": 0})
                assumptions.append("Hole row is centred on the part along X.")
                t = t.replace(row_text, " ")
            m = re.search(rf"{NUM}\s*(?:mm)?\s*x\s*{NUM}{UNIT}\s*(?:\w+\s+)?(pocket|cutout|recess|window|slot)"
                          rf"(?:\s*,?\s*{NUM}{UNIT}\s*deep)?", t)
            if m:
                L, W = _to_mm(float(m.group(1)), m.group(3)), _to_mm(float(m.group(2)), m.group(3))
                kind = m.group(4)
                depth = _to_mm(float(m.group(5)), m.group(6)) if m.group(5) else None
                x, y = _position(t[m.end():m.end() + 40])
                if kind == "slot":
                    feats.append({"op": "slot", "x": x, "y": y, "length": max(L, W), "width": min(L, W),
                                  "depth": depth or 0})
                else:
                    if depth is None and kind != "window":
                        depth = round(cur_val(updates, base, "height") / 2, 2)
                        assumptions.append(f"Pocket depth not given — used half the part height ({depth:g} mm).")
                    feats.append({"op": "pocket", "x": x, "y": y, "length": L, "width": W,
                                  "depth": depth or cur_val(updates, base, "height")})
                t = t.replace(m.group(0), " ")
            from .threads import SIZES
            for m in list(re.finditer(r"(?:an?\s+)?(?:(?:threaded|tapped)\s+)?m(\d+(?:\.\d+)?)\b(?:\s*x\s*[\d.]+)?\s*"
                                      r"(?:(?:threaded|tapped)\s+holes?|thread(?:ed)?\b|tapped\b(?:\s+holes?)?)"
                                      r"|(?:threaded|tapped)\s+m(\d+(?:\.\d+)?)\s+holes?", t)):
                size = f"m{m.group(1) or m.group(2)}"
                if size not in SIZES:
                    continue
                after = t[m.end():m.end() + 50]
                dm = re.match(rf"\s*,?\s*{NUM}{UNIT}\s*deep", after)
                depth = _to_mm(float(dm.group(1)), dm.group(2)) if dm else 0
                x, y = _position(after[dm.end():] if dm else after)
                feats.append({"op": "threaded_hole", "x": x, "y": y, "size": size, "depth": depth})
                t = t.replace(m.group(0) + (dm.group(0) if dm else ""), " ", 1)
            # several plain holes: "4 holes", "four 5 mm holes", "an 8 mm hole in each corner",
            # "a 3x3 grid of 4 mm holes" → one grid of holes, spaced to fit the block
            n_holes = _count(t, r"holes\b")
            corners = re.search(r"\bholes?\s+(?:in|at|near|on)\s+(?:each|every|all\s+(?:four|4)|the(?:\s+(?:four|4))?)"
                                r"\s+corners?\b|\bcorner\s+holes\b", t)
            if (grid or corners or (n_holes or 0) > 1) and cur_shape(updates, base) == "box":
                L, W = float(cur_val(updates, base, "length")), float(cur_val(updates, base, "width"))
                dm = re.search(rf"{NUM}{UNIT}\s*(?:(?:through|plain|round)\s+)?holes?\b", t)
                if dm and dm.group(2):
                    d = _to_mm(float(dm.group(1)), dm.group(2))
                else:
                    dm, d = None, round(min(5.0, min(L, W) / 6), 1)
                    assumptions.append(f"Hole size not given: used Ø{d:g} mm.")
                if grid:
                    cols, rows = (max(grid), min(grid)) if L >= W else (min(grid), max(grid))
                elif corners or n_holes == 4:
                    cols, rows = 2, 2
                else:
                    cols, rows = (n_holes, 1) if L >= W else (1, n_holes)
                edge = round(max(1.5 * d, 0.12 * min(L, W)), 1)
                sx = round((L - 2 * edge) / (cols - 1), 2) if cols > 1 else 0
                sy = round((W - 2 * edge) / (rows - 1), 2) if rows > 1 else 0
                feats.append({"op": "grid_holes", "rows": rows, "cols": cols, "spacing_x": max(sx or sy, 0.1),
                              "spacing_y": max(sy or sx, 0.1), "diameter": d, "depth": 0})
                where = ("one near each corner" if (cols, rows) == (2, 2) else
                         "in one row along the part" if 1 in (cols, rows) else f"in a {cols} × {rows} grid")
                assumptions.append(f"{cols * rows} holes Ø{d:g} mm {where}, {edge:g} mm in from the edges. "
                                   "Say “a hole at x=10 y=5” to place one yourself.")
                for rx in ((re.escape(dm.group(0)) if dm else None), (re.escape(corners.group(0)) if corners else None),
                           rf"(?<![a-z\d.])(?:\d+|{'|'.join(map(re.escape, sorted(NUM_WORDS, key=len, reverse=True)))})\s+holes\b",
                           r"\bgrid\s+holes?\b"):
                    if rx:
                        t = re.sub(rx, " ", t, count=1)
            m = re.search(rf"{NUM}{UNIT}\s*(?:(?:through|blind|central|center|centre|middle|diameter)\s+)*(?:hole|bore)|(?:hole|bore)\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m and not m.group(2) and not m.group(3) and re.match(r"s\b", t[m.end():]) and "hole" in m.group(0):
                m = None  # "4 holes" is a count, never a 4 mm hole
            if m:
                g = [x for x in m.groups() if x]
                x, y = _position(t[m.end():m.end() + 40])
                depth = 0
                down = re.search(rf"(?:go|drill|cut)\s+down\s+(?:by\s+)?{NUM}{UNIT}|{NUM}{UNIT}\s*deep\b", t[m.end():])
                up = None if down else re.search(rf"{NUM}{UNIT}\s*up\b", t[m.end():])
                if down:
                    depth = to_mm(float(down[1] or down[3]), down[2] or down[4])
                    t = t.replace(down[0], " ", 1)
                elif up:
                    depth = to_mm(float(up[1]), up[2])
                    t = t.replace(up[0], " ", 1)
                hole_d = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                if depth and (up or re.search(r"\b(?:bottom|underside|underneath|from below)\b", t)):
                    # drilled up from the underside: a cut of revolution standing on the bottom face
                    feats.append({"op": "revolve", "mode": "cut", "cx": x, "cy": y, "profile": [
                        [0, 0], [hole_d / 2, 0], [hole_d / 2, depth], [0, depth]]})
                    t = re.sub(r"\b(?:up\s+)?(?:the\s+)?(?:bottom|underside|underneath)\b", " ", t)
                else:
                    feats.append({"op": "hole", "x": x, "y": y, "diameter": hole_d, "depth": depth})
                t = t.replace(m.group(0), " ")
            if re.fullmatch(r"\s*round (?:the )?edges[.!]?\s*", t) and everyday.recipe_of(current):
                t = " 1 mm fillet "
            m = re.search(rf"{NUM}{UNIT}\s*(fillet|round|chamfer)|(fillet|chamfer)s?\s*(?:of)?\s*{NUM}{UNIT}", t)
            if m:
                g = m.groups()
                size = _to_mm(float(g[0] or g[4]), g[1] or g[5])
                kind = "chamfer" if "chamfer" in m.group(0) else "fillet"
                edges = "vertical" if "vertical" in t else "top" if "top" in t else "all"
                feats.append({"op": kind, "edges": edges, "size": size})
                t = t.replace(m.group(0), " ")
            if re.search(r"\bchamfer", t) and not re.search(r"\b(?:no|without)\s+(?:\w+\s+)?chamfer", t):
                lead.append("No chamfer was added: it needs a size (say e.g. “0.5 mm chamfer”).")
            m = re.search(rf"(?:hollow|shell)\w*\b(?:\s+\w+){{0,4}}?\s+{NUM}{UNIT}\s*(?:thick\s*)?walls?"
                          rf"|{NUM}{UNIT}\s*(?:thick\s*)?walls?", t) if re.search(r"hollow|shell", t) else None
            if m:
                g = [x for x in m.groups() if x]
                opening = ("none" if re.search(r"closed|sealed", t) else
                           "both" if re.search(r"both ends|open[\s-]ended|both sides|\bduct\b", t) else
                           "bottom" if "bottom" in t else "top")
                feats.append({"op": "shell", "thickness": _to_mm(float(g[0]), g[1] if len(g) > 1 else None),
                              "open": opening})
                assumptions.append("Shell leaves both end faces open." if opening == "both" else
                                   f"Shell leaves the {opening} face open." if opening != "none"
                                   else "Closed shell: the part has an internal void.")
                t = t.replace(m.group(0), " ")
            updates["__features__"] = feats

        # --- explicit diameter / width / height / thickness / length values
        size_words = "|".join(sorted({re.escape(al) for q in tpl.params if q.kind == "float" for al in q.aliases}
                                     | {"thick", "wide", "long", "tall", "high", "deep", "od", "id", "diameter", "dia"},
                                     key=len, reverse=True))
        for p in tpl.params:
            if p.kind not in ("float",) or p.name in updates:
                continue
            for alias in sorted(p.aliases, key=len, reverse=True):
                if alias in ("thicker", "thinner", "rounded", "round", "fillet", "chamfer"):
                    continue
                a = re.escape(alias)
                after = re.search(rf"\b{a}\b\s*(?:of|to|=|:|is|at)?\s*{NUM}{UNIT}", t)
                before = re.search(rf"{NUM}{UNIT}\s*(?:in\s+)?\b{a}\b", t)
                m = after or before
                if after and before and re.match(rf"\s*,?\s*(?:{size_words})\b", t[after.end():]):
                    m = before  # "15mm long 1.5mm thick": the 1.5 belongs to "thick", so "long" is 15
                if not m:
                    near = re.search(rf"\b{a}\b((?:\s+[a-z][a-z-]*,?){{1,4}}?)\s*,?\s*(?:to|of|=|:|is)?\s*{NUM}"
                                     rf"\s*(mm|cm|millimet\w*|in(?:ch(?:es)?)?\b|\")", t)
                    if near and not re.search(rf"\b(?:{size_words}|and|with|plus|offset|inset|spacing|pitch|distance)\b", near.group(1)) \
                            and not re.match(rf"\s*(?:[a-z0-9.-]+\s+){{0,2}}{_COUNT_NOUNS}", t[near.end():]):
                        setp(p.name, _to_mm(float(near.group(2)), near.group(3)))
                        t = t.replace(near.group(0), " ")
                        break
                if m and m.group(2) is None and m.group(0).rstrip().endswith(alias) and alias.endswith("s") \
                        and m.group(0).lstrip()[0].isdigit():
                    continue  # "3 holes on each leg" — a count, not a 3 mm dimension
                if m and not re.search(r"%|percent", t[m.end():m.end() + 2]):
                    setp(p.name, _to_mm(float(m.group(1)), m.group(2)))
                    t = t.replace(m.group(0), " ")
                    break

        if tid == "custom" and cur_shape(updates, base) in ("cylinder", "tube") \
                and "length" in updates and "height" not in updates:
            setp("height", updates.pop("length"))
        if tid == "custom" and cur_shape(updates, base) == "tube" and "inner_diameter" not in updates:
            m = re.search(rf"{NUM}{UNIT}\s*walls?\b|\bwalls?\s*(?:thickness\s*)?(?:of)?\s*{NUM}{UNIT}", t)
            if m:  # "32 mm OD, 2 mm wall"
                g = [x for x in m.groups() if x]
                w = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                od = updates.get("diameter", base["diameter"])
                setp("inner_diameter", round(od - 2 * w, 3), f"Inner diameter {od:g} − 2 × {w:g} = {od - 2 * w:g} mm.")
                t = t.replace(m.group(0), " ")

        def cur(name: str) -> Any:
            return updates.get(name, base.get(name))

        if "wheel_mounting" in post:
            hub_r, R = cur("hub_diameter") / 2, cur("diameter") / 2
            rim_in = R - cur("rim_thickness")
            pcd = cur("mounting_hole_pcd")
            if not (hub_r + 2 < pcd / 2 < rim_in - 3):
                pcd = round(hub_r + (rim_in - hub_r) * 0.45, 1) * 2
                setp("mounting_hole_pcd", pcd)
                assumptions.append(f"Placed the mounting holes on a Ø{pcd:g} mm bolt circle.")
        if "gear_lightening" in post and "lightening_hole_diameter" not in updates:
            from .templates.gear import gear_geom
            gg = gear_geom(cur("module"), cur("teeth"), cur("pressure_angle"), cur("helix_angle") or 0.0)
            inner = max(cur("hub_diameter"), cur("bore_diameter") + 4) / 2
            outer = gg["rf"] - 1.5 * cur("module")
            n = cur("lightening_holes") or 5
            pcd = (inner + outer) / 2
            d = min((outer - inner) * 0.8, 2 * pcd * math.sin(math.pi / n) - 1.5)
            if d >= 1:
                setp("lightening_hole_diameter", round(d, 1))
            else:
                assumptions.append("This gear has no room for lightening holes between hub and teeth.")
                updates.pop("lightening_holes", None)
        if "wheel_lightening" in post and "lightening_hole_diameter" not in updates:
            hub_r = cur("hub_diameter") / 2
            rim_in = cur("diameter") / 2 - cur("rim_thickness")
            n = cur("lightening_holes") or 5
            setp("lightening_hole_diameter", round(max(min((rim_in - hub_r) * 0.6,
                                                          2 * math.pi * (rim_in + hub_r) / 2 / n * 0.55), 2), 1))

        # --- finishing ops
        fillet_m = re.search(rf"(?:round|fillet|radius)\w*\s*(?:\w+\s+){{0,4}}?(?:by|of|to)?\s*{NUM}{UNIT}|{NUM}{UNIT}\s*(?:fillet|radius|round)", t)
        if tid != "custom":
            fparam = {"wheel": "edge_fillet", "bracket": "edge_fillet", "enclosure": "edge_fillet"}.get(tid)
            inside = tid == "bracket" and bool(re.search(r"\b(?:inside|inner|internal)\s+(?:corner|bend|edge|radius)", t))
            if inside:
                fparam = "bend_radius"  # "round the inside corner": the bend, not the legs' free corners
            cparam = {"wheel": "edge_chamfer", "bracket": "edge_chamfer", "spur_gear": "chamfer",
                      "shaft_coupler": "chamfer", "mounting_plate": "edge_chamfer"}.get(tid)
            if fparam and re.search(r"\bround(ed)?\b|fillet|smooth", t) and not re.search(r"round\s+(?:[\d.]+\s*(?:mm)?\s+)?(?:shaft|bore|hole|axle)", t):
                if fillet_m:
                    g = [x for x in fillet_m.groups() if x]
                    val = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                else:
                    val = 1.0 if tid == "wheel" else 2.0
                    assumptions.append(f"Fillet radius not given — used {val:g} mm.")
                if re.search(r"(no|remove|without)\s+(the\s+)?(fillet|round)", t):
                    val = 0.0
                setp(fparam, val)
                if cparam and cparam in pnames and val and not inside:
                    setp(cparam, 0.0)
                if fillet_m:
                    t = t.replace(fillet_m.group(0), " rounded ")  # that size is used: not the part's main size too
            cm = re.search(rf"{NUM}{UNIT}\s*chamfer|chamfer\s*(?:\w+\s+){{0,3}}?(?:of|to|by)?\s*{NUM}{UNIT}", t)
            if cparam and "chamfer" in t:
                if cm:
                    g = [x for x in cm.groups() if x]
                    val = _to_mm(float(g[0]), g[1] if len(g) > 1 else None)
                else:
                    val, _ = 1.0, assumptions.append("Chamfer size not given — used 1 mm.")
                if re.search(r"(no|remove|without)\s+(the\s+)?chamfer", t):
                    val = 0.0
                setp(cparam, val)
                if fparam and val:
                    setp(fparam, 0.0)
                if cm:
                    t = t.replace(cm.group(0), " chamfer ")

        # --- relative changes: "20% wider", "make it thicker", "increase width by 5 mm"
        zero_note = None
        for word, (dim, sign) in SCALE_WORDS.items():
            if not re.search(rf"\b{word}\b", t):
                continue
            pm = re.search(rf"{NUM}\s*(?:%|percent)\s*{word}", t)
            am = re.search(rf"{NUM}{UNIT}\s*{word}", t)
            # "make the leaves thicker": the leaves are named, but their WIDTH can't be made thicker, so
            # `_named_target` passes over leaf_width and the part's own thickness is what changes
            named, mapped = _named_target(tpl, t, word, dim), DIM_MAP.get(tid, {}).get(dim)
            target = named or mapped
            if not target:
                continue
            names = SCALE_ALL.get(tid, ()) if target == "*" else (target,)
            if not named and action == "modify" and tid != "custom" and (part := _part_it_lacks(tpl, t, word)):
                return Interpretation(DesignAction(action="clarify", explanation=(
                    f"This {tpl.name} has no size called “{part}”, so nothing was changed. Say “make it {word}” for the whole part, or name one of its sizes: "
                    + ", ".join(p.label for p in tpl.params if p.kind == "float")[:160].rsplit(",", 1)[0] + ".")), None, engine="rules")
            for nm in names:
                if nm in updates or nm not in pnames:
                    continue
                cur = float(base[nm])
                if cur == 0 and not am:  # a share of nothing is nothing: ask for an amount
                    zero_note = (f"{tpl.param(nm).label} is 0 mm now, so a percentage of it is still 0: set "
                                 f"{tpl.param(nm).label} in the Sizes tab ({tpl.param(nm).description[:1].lower()}"
                                 f"{tpl.param(nm).description[1:]}).")
                    continue
                if pm:
                    new = cur * (1 + sign * float(pm.group(1)) / 100)
                elif am:
                    new = cur + sign * _to_mm(float(am.group(1)), am.group(2))
                else:
                    new = cur * (1 + sign * 0.25)
                    assumptions.append(f"No amount given for '{word}' — changed {nm} by 25 %.")
                setp(nm, round(new, 3))
        if action == "modify":
            for target, sign, amt, unit in deltas:
                if target not in pnames:
                    continue
                cur = float(base[target])
                new = cur * (1 + sign * amt / 100) if unit == "%" else cur + sign * _to_mm(amt, unit)
                updates[target] = int(round(new)) if tpl.param(target).kind == "int" else round(new, 3)
        for verb, sign in (("increase", 1), ("decrease", -1), ("reduce", -1), ("enlarge", 1)):
            m = re.search(rf"{verb}\s+(?:the\s+)?([a-z ]+?)\s+by\s+{NUM}\s*(%|percent|mm)?", t)
            if m:
                word = m.group(1).strip().split()[-1]
                target = DIM_MAP.get(tid, {}).get(word, word)
                if target in pnames and target not in updates:
                    cur = float(base[target])
                    amt = float(m.group(2))
                    new = cur * (1 + sign * amt / 100) if m.group(3) in ("%", "percent") else cur + sign * amt
                    setp(target, round(new, 3))

        # --- "25% more teeth", "10 percent fewer vent slots": a share of a count, rounded to a whole number
        for m in re.finditer(rf"{NUM}\s*(?:%|percent)\s+(more|extra|additional|fewer|less)\s+([a-z ]{{3,30}})", t):
            sign = -1 if m.group(2) in ("fewer", "less") else 1
            noun = m.group(3)
            for p in tpl.params:
                if p.kind == "int" and any(  # overrides an absolute count read from "50 percent fewer teeth"
                        re.match(rf"{re.escape(a)}\b", noun) for a in (p.name.replace("_", " "), *p.aliases)):
                    cur = int(base[p.name])
                    exact = cur * (1 + sign * float(m.group(1)) / 100)
                    new = int(round(exact))
                    setp(p.name, new, None if abs(exact - new) < 1e-9 else
                         f"{cur} {'+' if sign > 0 else '−'} {float(m.group(1)):g} % = {exact:g}, rounded to {new}.")
                    break

        # --- "add 10 more teeth", "2 fewer vent slots"
        words = "|".join(map(re.escape, sorted(NUM_WORDS, key=len, reverse=True)))
        for m in re.finditer(rf"(?<![\d.])(\d+|{words})\s+(more|extra|additional|fewer|less)\s+([a-z ]{{3,30}})", t):
            k = int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS[m.group(1)]
            sign = -1 if m.group(2) in ("fewer", "less") else 1
            noun = m.group(3)
            for p in tpl.params:
                if p.kind == "int" and any(re.match(rf"{re.escape(a)}\b", noun)
                                           for a in (p.name.replace("_", " "), *p.aliases)):
                    updates[p.name] = int(base[p.name]) + sign * k
                    break

        # --- "add 20 teeth", "remove 4 teeth": on a count the part already has, that many more or fewer
        if action == "modify":
            for m in re.finditer(rf"\b(add|remove|drop|take\s+(?:off|away|out))\s+(?:another\s+)?(\d+|{words})\s+(?!more\b|extra\b|additional\b|fewer\b|less\b)([a-z ]{{3,30}})",
                                 _spelled_numbers(message.lower())):  # the request as typed: "remove" is rewritten in t
                k = int(m.group(2)) if m.group(2).isdigit() else NUM_WORDS[m.group(2)]
                sign = 1 if m.group(1) == "add" else -1
                for p in tpl.params:
                    if p.kind == "int" and int(base[p.name]) > 0 and updates.get(p.name, k) == k and set(updates) <= {p.name} and any(
                            re.match(rf"{re.escape(a)}s?\b", m.group(3)) for a in (p.name.replace("_", " "), *p.aliases)):
                        new = int(base[p.name]) + sign * k
                        updates[p.name] = new
                        assumptions.append(f"{'Added' if sign > 0 else 'Removed'} {k}: {int(base[p.name])} → {new}. "
                                           f"Say “{k} {m.group(3).strip()}” to set the number itself.")
                        break

        if tid == "enclosure" and dims and re.search(
                rf"\b(?:inside|internal|interior|inner)\b[^,;]*?{NUM}{UNIT}\s*(?:by|x)|"
                rf"(?:by|x)\s*{NUM}{UNIT}\s*(?:inside|internal|interior)\b", said):
            interior_done = True
            interior_box = {**base, **updates}
            setp("length", dims[0] + 2 * interior_box["wall"])
            setp("width", dims[1] + 2 * interior_box["wall"])
            if dims[2] is not None:
                setp("height", dims[2] + interior_box["floor"])
            assumptions.append("Used inside dimensions. Base height includes the floor. "
                               + ("The lid sits above the rim. Its lip can reduce clearance. " if interior_box["lid"] else "")
                               + ("Corner bosses can reduce clearance." if interior_box["bosses"] else ""))

        # --- an enclosure for a named board: length and width around it (2 mm clearance; the four
        # lid-screw bosses sit beyond its ends), each unless the request gives it
        if board and tid == "enclosure":
            name, bl, bw = board
            a_name = f"{'an' if name[0] in 'AEIOU' else 'a'} {name} board ({bl:g} × {bw:g} mm)"
            c, w = BOARD_CLEARANCE, float(cur_val(updates, base, "wall"))
            ends = 2 * (float(cur_val(updates, base, "boss_diameter")) - 0.3) if cur_val(updates, base, "bosses") else 0.0
            need_l, need_w = round(bl + 2 * c + ends + 2 * w, 1), round(bw + 2 * c + 2 * w, 1)
            room = (f"{c:g} mm clearance around it" + (", the lid-screw bosses beyond its ends" if ends else ""))
            ports = ("Connectors that stick out past the board's edge (USB, power) need an opening: add a cable "
                     "port or cut one after printing.")
            if "length" in updates and "width" in updates:  # both sizes given: say whether the board fits
                L, W = float(updates["length"]), float(updates["width"])
                assumptions.append(
                    (f"{a_name[0].upper()}{a_name[1:]} fits with {room}." if L >= need_l and W >= need_w else
                     f"{a_name[0].upper()}{a_name[1:]} does not fit this {L:g} × {W:g} mm box with {room}: that takes "
                     f"{need_l:g} × {need_w:g} mm outside. Kept your sizes.") + " " + ports)
            else:
                if "length" not in updates:
                    setp("length", need_l)
                if "width" not in updates:
                    setp("width", need_w)
                assumptions.append(f"Sized for {a_name}: {room}; height left at "
                                   f"{float(cur_val(updates, base, 'height')):g} mm. " + ports)
        elif board:
            assumptions.append(f"Not used: the {board[0]}. Only an enclosure is sized to fit a board "
                               "(“a box for an Arduino Uno”).")

        # --- material
        material = ""
        for w, mid in MATERIAL_WORDS.items():
            if mid and re.search(rf"\b{w}\b", t) and not (w == "tpu" and tid == "wheel"):
                material = mid
                break

        if interior and not interior_done:
            if not all(k in updates for k in ("length", "width", "height")):
                return _refuse("clarify", current, "What inside length, width and depth should the box have?")
            for name in ("length", "width"):
                updates[name] += 2 * updates.get("wall", base["wall"])
            updates["height"] += updates.get("floor", base["floor"])
            assumptions.append("Inside dimensions are wall to wall and floor to rim. Corner bosses and the lid lip occupy some space.")
        if stock:
            updates.update(stock.params)
            updates["__features__"] = stock.features
            if stock.note:
                assumptions.append(stock.note)
        feats = updates.pop("__features__", None)
        # "M3 spacer, 15 mm", "make it 20 mm": one bare size left is the size this part is known by
        prim = tpl.primary_length
        if prim and prim not in updates and updates.get("kind", base.get("kind")) != "hex_nut":
            sizes = list(re.finditer(rf"{NUM}\s*(mm|cm|millimet\w*|in(?:ch(?:es)?)?\b|\")(?!\s*(?:%|x\b|of\s+thread|thread|pitch|"
                                     r"wider|narrower|thicker|thinner|taller|shorter|longer|larger|bigger|smaller|deeper|"
                                     r"shallower|more|less))", t))
            if len(sizes) == 1 and not re.search(r"\b(?:offset|inset|spacing|distance|thread)\s*(?:(?:of|to|be)\s*)?$", t[:sizes[0].start()]):
                v = _to_mm(float(sizes[0].group(1)), sizes[0].group(2))
                setp(prim, v, None if re.search(r"\blong\b|\blength\b", t) else
                     f"Read {v:g} mm as the {tpl.param(prim).label.lower()}.")
                t = t.replace(sizes[0].group(0), " ")
        if action == "modify" and not updates and not material and feats in (None, (current or {}).get("features")):
            # what the part type's own phrases said about the request ("Only NEMA 17 motors are supported…"),
            # instead of the general reply (judge-pass log #67)
            said_why = " ".join(a for a in assumptions if a)
            if another == "detail" and re.search(r"\d", said):  # "a gear with 20 teeth" changed nothing on the gear pair
                return self._start_another(message, current, typos)
            if another in ("detail", "placed") and not said_why and not zero_note:
                return self._ask_which(part, current)
            if not zero_note and not said_why:
                if refusals.asks_for_unknown_thing(t, message, self._pick_template):  # "a cup": not a change either
                    return _refuse("clarify", current, "Nothing was changed on the open part.")
            return Interpretation(DesignAction(
                action="clarify",
                explanation=((zero_note + " (Offline rule-based parser.)") if zero_note else
                             (said_why + " No change made. (Offline rule-based parser.)") if said_why else
                             NO_CHANGE)),
                None, engine="rules")
        ignored = unknown_words(message)
        if ignored:
            assumptions.append("Not understood, so ignored: " + ", ".join(ignored[:8]) + ("…" if len(ignored) > 8 else "") + ".")
        if (action == "create" and tid in refusals.BELT_PARTS and not updates and not material and feats is None
                and refusals.names_only_the_part(said, tid)):  # "a pulley": the one its own checks pass
            start = self.interpret(dict(refusals.catalogue())[tid], None).spec
            for name, value in start["params"].items():
                if value != base[name]:
                    setp(name, value)
            assumptions.append(refusals.belt_note(start))
        if action == "create":
            for name, value, note in tpl.fit_unstated({**base, **updates}, set(updates)):
                if name == "circle_pcd":  # the note on the layout says the fitted circle: the one naming the default goes
                    assumptions[:] = [a for a in assumptions if not a.startswith("Put the ") or "mm bolt circle, besides" not in a]
                setp(name, value, note)
        unused = _unused_numbers(t, fractions)
        if unused:
            assumptions.append("Not used: " + ", ".join(unused) + " — I couldn't tell which size "
                               + ("that is" if len(unused) == 1 else "those are") + ". Say it with its name "
                               "(e.g. “3 mm thick”) or set it in the Sizes tab.")
        act = DesignAction(
            action=action, template=tid,
            name=(tpl.name if action == "create" else ""),
            material=material,
            param_updates=[ParamUpdate(name=k, value=v) for k, v in updates.items()],
            features_json=json.dumps(feats) if feats is not None else "",
            assumptions=assumptions,
        )
        spec, errors = apply_action(act, current)
        if action == "modify" and tid == "custom" and feats and current:
            refused = everyday.check_features(current, spec, errors)
            if refused:
                return refused
        changes = diff_specs(current, spec) if not errors else []
        act.explanation = self._explain(act, tpl, changes, errors)
        if errors and tid == "bearing_housing" and "lip_diameter" in updates:
            return _refuse("clarify", current, " ".join(errors) + " The block envelope depends on bearing size, axis height and bolt layout.")
        if unused and not errors:
            act.explanation = "Some sizes you typed aren’t in the part yet. " + act.explanation
        if lead and not errors:
            act.explanation = " ".join(lead) + " " + act.explanation
            act.assumptions.extend(lead)
        if stock and not errors:
            lost_sizes, lost_words = stock_extra
            if lost_sizes:
                act.assumptions.append("Not used: " + ", ".join(lost_sizes) + " — I couldn't tell which size "
                                       + ("that is" if len(lost_sizes) == 1 else "those are") + ". Say it with its name (e.g. “3 mm thick”).")
                act.explanation = "Some sizes you typed aren’t in the part yet. " + act.explanation
            if lost_words:
                act.assumptions.append("Not made: " + ", ".join(lost_words) + ". The part has only the shape and holes described above.")
                act.explanation = "Not made: " + ", ".join(lost_words) + ". " + act.explanation
            if stock.note:
                act.explanation = stock.note + " " + act.explanation
        return Interpretation(act, spec if not errors else None, errors, "rules", None, 1, changes)

    @staticmethod
    def _ask_which(part: str, current: dict) -> Interpretation:
        """A part of its own, or something on the open one? Nothing changes until the request says."""
        return Interpretation(DesignAction(action="clarify", explanation=refusals.ask_which(
            part, TEMPLATES[current["template"]].name)), None, engine="rules")

    def _start_another(self, message: str, current: dict, typos: list[tuple[str, str]]) -> Interpretation:
        """The request read as on the start screen, with no part open: a part of its own."""
        res = self.interpret(message, None)
        res.action.assumptions[:0] = [f"Read “{a}” as “{b}”." for a, b in typos]
        if res.spec is not None:
            res.action.assumptions.append(refusals.started_another(TEMPLATES[current["template"]].name))
        return res

    @staticmethod
    def _explain(act: DesignAction, tpl, changes: list[dict], errors: list[str]) -> str:
        if errors:  # on a new part nothing is being changed: the reasons follow either sentence
            return "That part can't be built as asked." if act.action == "create" else "That change would make the design invalid."
        if act.action == "create":
            bits = []
            for u in act.param_updates:
                try:
                    prm = tpl.param(u.name)
                    v = prm.coerce(u.value)
                except Exception:
                    continue
                if isinstance(v, bool):  # "tire groove", "no lid": not "tire groove True"
                    bits.append(prm.label.lower() if v else f"no {prm.label.lower()}")
                    continue
                vs = (f"{v:g}" if isinstance(v, float) else str(v).replace("_", " ")) + (f" {prm.unit}" if prm.unit else "")
                bits.append(f"{prm.label.lower()} {vs}")
            n_feat = len(json.loads(act.features_json)) if act.features_json else 0
            if n_feat:
                bits.append(f"{n_feat} feature{'s' if n_feat != 1 else ''}")
            art = "an" if tpl.name[0].lower() in "aeiou" or re.match(r"[FHLMNRSX]-", tpl.name) else "a"  # "an L-Bracket"
            return f"Created {art} {tpl.name}" + (f": {', '.join(bits)}." if bits else " with default parameters.")
        def shown(v: Any) -> Any:  # 76.19999999999999 (3 in) reads 76.2; 15.0 stays 15.0; True reads "on"
            if isinstance(v, bool):
                return "on" if v else "off"
            return round(v, 6) if isinstance(v, float) else v.replace("_", " ") if isinstance(v, str) else v
        parts = [f"{c['label']} {shown(c['from'])} → {shown(c['to'])}{(' ' + c['unit']) if c.get('unit') else ''}"
                 for c in changes if c.get("label") != "Features"]
        if any(c.get("label") == "Features" for c in changes) and act.features_json:
            added = json.loads(act.features_json)[len(json.loads(act.features_json)) - _n_new(act, changes):]
            parts += ["added " + _describe_op(f) for f in added] or ["features changed"]
        if len(parts) == 1 and parts[0].startswith("added "):
            return "Added " + parts[0][6:] + "."
        if parts:
            return "Updated " + "; ".join(parts) + "."
        same = []
        for u in act.param_updates:
            try:
                prm = tpl.param(u.name)
                v = prm.coerce(u.value)
            except Exception:
                continue
            vs = ({True: "on", False: "off"}[v] if isinstance(v, bool) else
                  f"{v:g}{(' ' + prm.unit) if prm.unit else ''}" if isinstance(v, float) else str(v).replace("_", " "))
            same.append(f"{prm.label} is already {vs}")
        return ("Nothing to change: " + "; ".join(same) + ".") if same else "No parameters changed."


from . import everyday  # noqa: E402  everyday objects (forge/everyday.py), tried only where the parser above refuses a request
RuleInterpreter.interpret = everyday.around(RuleInterpreter.interpret)


# ----------------------------------------------------------------------------- orchestration
def check_key(api_key: str, provider: str | None = None) -> dict:
    """Verify a key with a free Models API lookup (no tokens are consumed)."""
    if provider and provider != "anthropic":
        from . import llm_compat

        p = llm_compat.get(provider)
        if p is None:
            return {"ok": False, "error": "This server does not offer that AI provider."}
        return llm_compat.check_key(p, api_key)
    import anthropic

    cfg = llm_config()
    client = outbound.anthropic_client(api_key.strip(), timeout=20.0, max_retries=1)
    try:
        m = client.models.retrieve(cfg["model"])
        return {"ok": True, "model": m.id}
    except anthropic.AuthenticationError:
        return {"ok": False, "error": "Anthropic rejected this key."}
    except anthropic.NotFoundError:
        return {"ok": False, "error": f"This key has no access to {cfg['model']}."}
    except anthropic.APIConnectionError:
        return {"ok": False, "error": "Could not reach Anthropic from the FORGE server."}
    except anthropic.APIStatusError as e:
        return {"ok": False, "error": f"Anthropic returned an error ({e.status_code})."}


def provider_label(provider: str | None) -> str:
    """Short name of the provider that read a request, for the chat ("Claude", "Groq")."""
    from . import llm_compat

    if not provider or provider == "anthropic":
        return "Claude"
    p = llm_compat.get(provider)
    return p.label if p else provider


def interpreter_for(provider: str | None, user_key: str | None):
    """The AI interpreter for one request: the visitor's own key for the provider they chose,
    else the server's own model, else None (the offline rule-based parser is used)."""
    from . import llm_compat

    cfg = llm_config()
    use_user = bool(user_key) and cfg["byok"]
    if use_user and provider and provider != "anthropic":
        p = llm_compat.get(provider)
        if p is None:
            raise LLMError("This server does not offer that AI provider.")
        return llm_compat.CompatInterpreter(p, user_key)
    if use_user or cfg["server_provider"] == "anthropic":
        return LLMInterpreter(user_key if use_user else None)
    if cfg["server_provider"] == "custom":
        return llm_compat.CompatInterpreter(llm_compat.get("custom"), os.environ.get("FORGE_LLM_API_KEY") or None)
    return None


def interpret(message: str, current: dict | None, history: list[dict],
              user_key: str | None = None, provider: str | None = None) -> Interpretation:
    cfg = llm_config()
    use_user = bool(user_key) and cfg["byok"]
    if use_user or cfg["configured"]:
        compat = (provider not in (None, "anthropic")) if use_user else cfg["server_provider"] == "custom"
        try:
            return interpreter_for(provider, user_key).interpret(message, current, history)
        except LLMError as e:
            log.warning("LLM unavailable (%s); falling back to rule-based parser", e)
            res = RuleInterpreter().interpret(message, current, history)
            who = "your API key" if use_user else "the AI service"
            name = provider_label(provider if use_user else cfg["server_provider"]) if compat else "Claude"
            res.action.warnings.append(f"{name} unavailable via {who} ({e}); used the offline rule-based parser.")
            return res
    return RuleInterpreter().interpret(message, current, history)
