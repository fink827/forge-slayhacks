"""Template framework: every parametric part is a Template with typed, bounded parameters.

Geometry is produced only by deterministic CadQuery/OpenCascade code in each template's
`build` method. AI layers may only choose a template and parameter values; they can never
inject geometry code.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal

import cadquery as cq

if TYPE_CHECKING:
    from ..parsing import ParseContext

ParamKind = Literal["float", "int", "bool", "enum"]


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    kind: ParamKind
    default: Any
    min: float | None = None
    max: float | None = None
    unit: str = ""
    group: str = "General"
    description: str = ""
    options: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()  # natural-language synonyms for the rule-based parser

    def coerce(self, value: Any) -> Any:
        """Coerce + bound-check a value. Raises ValueError with a human message."""
        if self.kind == "bool":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return bool(value)
            if isinstance(value, str) and value.lower() in ("true", "yes", "on", "1"):
                return True
            if isinstance(value, str) and value.lower() in ("false", "no", "off", "0"):
                return False
            raise ValueError(f"{self.label} must be true/false")
        if self.kind == "enum":
            v = str(value).strip().lower().replace(" ", "_").replace("-", "_")
            if v not in self.options:
                raise ValueError(f"{self.label} must be one of {', '.join(self.options)}")
            return v
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{self.label} must be a number") from None
        if num != num or num in (float("inf"), float("-inf")):
            raise ValueError(f"{self.label} must be finite")
        if self.kind == "int":
            if abs(num - round(num)) > 1e-9:
                raise ValueError(f"{self.label} must be a whole number")
            num = int(round(num))
        if self.min is not None and num < self.min:
            raise ValueError(f"{self.label} must be ≥ {self.min:g} {self.unit}".strip())
        if self.max is not None and num > self.max:
            raise ValueError(f"{self.label} must be ≤ {self.max:g} {self.unit}".strip())
        return num

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "default": self.default,
            "min": self.min,
            "max": self.max,
            "unit": self.unit,
            "group": self.group,
            "description": self.description,
            "options": list(self.options),
        }


@dataclass
class Check:
    """A parametric engineering check. `kind` distinguishes verified geometry from estimates."""

    id: str
    title: str
    status: Literal["pass", "warn", "fail", "info"]
    detail: str
    formula: str = ""
    kind: Literal["geometric", "estimate", "rule"] = "rule"
    plain: str = ""     # one plain sentence for the top of the card, from the check's own values; "" when it has none

    def to_json(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "plain" or v}


def plain_thickness(what: str, t: float, asked: float, least: float | None = None) -> str:
    """The sentence of a thickness check that passes from `asked` mm up and, with `least`, fails under it."""
    if t >= asked:
        return f"{what} is {t:.2f} mm thick; {asked:g} mm or more is asked."
    if least is not None and t < least:
        return f"{what} is {t:.2f} mm thick, under the {least:g} mm at which this check fails; {asked:g} mm or more is asked."
    return f"{what} is {t:.2f} mm thick, under the {asked:g} mm asked."


@dataclass
class FeatureNode:
    name: str
    type: str
    detail: str = ""
    params: list[str] = field(default_factory=list)
    enabled: bool = True

    def to_json(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Component:
    name: str
    shape: cq.Shape
    material: str | None = None  # None → use design material
    quantity: int = 1
    # Build history for feature → face attribution: (feature-tree node name, solid after that
    # step). Faces of the final solid are assigned to the latest step that created them.
    history: list[tuple[str, cq.Shape]] = field(default_factory=list)
    # Feature-tree node that owns the whole component when there is no history (assemblies).
    feature: str | None = None
    # Mesh coarsening for the viewer/STL (helical threads mesh into 100k+ triangles otherwise).
    mesh_scale: float = 1.0
    # Cut every face into this many strips (along v) before meshing; 0 = mesh it whole. Set for
    # long helical threads (threads.mesh_splits): one long helical face meshes 5–30× slower than
    # the same face in pieces. Only the mesh changes; the solid, its faces and its STEP don't.
    mesh_splits: int = 0
    # engine.split_for_mesh's cached result (the cut copy and its faces per original face).
    mesh_split: Any = field(default=None, repr=False, compare=False)
    # Feature-tree nodes whose faces are excluded as ray-cast wall-thickness origins (thread
    # teeth are thin by design; their printability is judged by a dedicated check).
    wall_exclude: tuple[str, ...] = ()
    # Stand-in for hidden-line drawings/thumbnails (e.g. threads simplified per ISO 6410).
    display_shape: cq.Shape | None = None
    drawing_note: str = ""
    # Volume by adaptive integration (engine.volume): set for shapes whose linear-extrusion faces
    # OpenCascade's fixed Gauss rule integrates poorly (GT2 pulley grooves: up to 0.4 % high).
    adaptive_volume: bool = False
    # Bought, not made: listed in the BOM as "Purchased".
    purchased: bool = False
    # The geometry is a mounting envelope (e.g. a motor), not the real part: no mass is reported.
    reference: bool = False
    # BOM line for this component; components sharing one are counted together, "" hides the
    # component from the BOM (it belongs to another line). None → the component's own name.
    bom_name: str | None = None


@dataclass
class Mate:
    """One assembly constraint, to be measured.

    coaxial:   a cylinder of radius `ra` on part `a` shares its axis with one of radius `rb` on `b`
    fit:       coaxial, and the bore (`rb`) is larger than the shaft (`ra`) by the expected clearance
    contact:   the parts touch (minimum distance 0) without overlapping
    clearance: the smallest gap between the parts is `expect`
    """
    kind: Literal["coaxial", "fit", "contact", "clearance"]
    a: str
    b: str
    title: str
    ra: float | None = None
    rb: float | None = None
    expect: float = 0.0  # fit: diametral clearance; clearance: gap


class History:
    """Records the solid after each named feature step (names must match FeatureNode names)."""

    def __init__(self) -> None:
        self.steps: list[tuple[str, cq.Shape]] = []

    def __call__(self, name: str, body: "cq.Workplane | cq.Shape"):
        shape = body.val() if isinstance(body, cq.Workplane) else body
        if self.steps and self.steps[-1][0] == name:
            self.steps[-1] = (name, shape)  # several operations of one feature
        else:
            self.steps.append((name, shape))
        return body


class Template:
    id: str = ""
    name: str = ""
    description: str = ""
    category: str = ""
    keywords: tuple[str, ...] = ()
    default_material: str = "pla"
    params: tuple[Param, ...] = ()
    example_prompt: str = ""
    # The one size a part is known by, for a request that gives a single bare size ("M3 spacer,
    # 15 mm", "make it 20 mm"). None where a lone number would be ambiguous.
    primary_length: str | None = None

    # ---- offline request parsing ---------------------------------------------
    def parse_text(self, ctx: ParseContext) -> str:
        """Hook for the offline parser: read this family's own phrases from `ctx.text` (e.g.
        "M3 standoff 10 mm long"), set parameters with `ctx.set(...)`, remove what you used with
        `ctx.consume(match)`, and return `ctx.text`. Runs before generic dimension matching
        ("80 mm wide", "3 mm thick"), which already handles parameters named like `width`,
        `length`, `height`, `thickness`, `diameter`. The default does nothing. `keywords`
        decide when this template is picked. See forge/parsing.py."""
        return ctx.text

    # ---- parameter handling -------------------------------------------------
    def param(self, name: str) -> Param:
        for p in self.params:
            if p.name == name:
                return p
        raise KeyError(name)

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def resolve(self, values: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """Merge values onto defaults, coerce, bound check and cross-validate."""
        errors: list[str] = []
        out = self.defaults()
        known = {p.name for p in self.params}
        for k, v in (values or {}).items():
            if k not in known:
                errors.append(f"Unknown parameter '{k}' for {self.name}")
                continue
            try:
                out[k] = self.param(k).coerce(v)
            except ValueError as e:
                errors.append(str(e))
        if not errors:
            errors.extend(self.validate(out))
        return out, errors

    # ---- to implement --------------------------------------------------------
    def fit_unstated(self, p: dict[str, Any], stated: set[str]) -> list[tuple[str, Any, str]]:
        """Offline parser, new parts only: when a stated size makes a default that wasn't stated
        impossible (thin hinge leaves and the default pin, short flanges and the default holes),
        return (parameter, value that fits, note for the user). The default changes nothing."""
        return []

    def validate(self, p: dict[str, Any]) -> list[str]:
        return []

    def build(self, p: dict[str, Any]) -> list[Component]:
        raise NotImplementedError

    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        return []

    def checks(self, p: dict[str, Any]) -> list[Check]:
        return []

    def derived(self, p: dict[str, Any]) -> dict[str, Any]:
        """Template-specific derived engineering values (e.g. gear pitch diameter)."""
        return {}

    # ---- assemblies ------------------------------------------------------------
    # Check every pair of components for overlapping volume after the build (forge/assembly.py).
    check_interference: bool = False
    # Pairs of component names that are meant to touch along curved surfaces and are skipped.
    interference_skip: tuple[tuple[str, str], ...] = ()

    def mates(self, p: dict[str, Any]) -> list:
        """Assembly constraints (forge.assembly.Mate) to measure on the built solids."""
        return []

    def explode(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """Exploded view: per component, a direction and how far it moves at full explosion."""
        return []

    def kinematics(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """Rigid rotations for the viewer's motion preview: per component, a pivot point, an
        axis and a speed ratio relative to the input (negative = opposite direction)."""
        return []

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "default_material": self.default_material,
            "example_prompt": self.example_prompt,
            "params": [p.to_json() for p in self.params],
        }


# --------------------------------------------------------------------------------------
# Shared geometry helpers
# --------------------------------------------------------------------------------------

def bore_profile(wp: cq.Workplane, kind: str, diameter: float, flat_depth: float,
                 key_width: float = 0.0) -> cq.Workplane:
    """Return a 2D closed wire on `wp` for a shaft bore (round, D-shaft, double-D, hex)."""
    r = diameter / 2.0
    if kind == "round":
        return wp.circle(r)
    if kind == "hex":
        # `diameter` is the across-flats size for hex shafts
        return wp.polygon(6, diameter * 2.0 / (3 ** 0.5))  # circumscribed dia
    if kind in ("d_shaft", "double_d"):
        c = r - flat_depth  # flat distance from centre
        half = math.sqrt(max(r * r - c * c, 1e-9))
        if kind == "d_shaft":
            # arc from (half, c) round the bottom to (-half, c), flat across top
            return (
                wp.moveTo(-half, c)
                .lineTo(half, c)
                .threePointArc((0, -r), (-half, c))
                .close()
            )
        return (
            wp.moveTo(-half, c)
            .lineTo(half, c)
            .threePointArc((r, 0), (half, -c))
            .lineTo(-half, -c)
            .threePointArc((-r, 0), (-half, c))
            .close()
        )
    raise ValueError(f"Unsupported bore type {kind}")


def bore_reach(kind: str, diameter: float) -> float:
    """How far a `bore_profile` reaches from its centre. A hex is given across its flats: its corners are
    at A/√3. The flats of a D or double-D leave arcs of the full circle."""
    return diameter / 3 ** 0.5 if kind == "hex" else diameter / 2


def rounded_rect_inside(x: float, y: float, length: float, width: float, radius: float) -> float:
    """Distance from (x, y) to the outline of a centred rectangle with rounded corners; negative outside."""
    qx, qy = abs(x) - length / 2 + radius, abs(y) - width / 2 + radius
    return radius - math.hypot(max(qx, 0.0), max(qy, 0.0)) - min(max(qx, qy), 0.0)


def safe_fillet(wp: cq.Workplane, selector: str, radius: float) -> cq.Workplane:
    if radius <= 0:
        return wp
    return wp.edges(selector).fillet(radius)


def safe_chamfer(wp: cq.Workplane, selector: str, size: float) -> cq.Workplane:
    if size <= 0:
        return wp
    return wp.edges(selector).chamfer(size)


BuildFn = Callable[[dict[str, Any]], list[Component]]
