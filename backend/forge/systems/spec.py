"""The SystemSpec: several parts, the links between their parameters and the mates between
their interfaces. Like a DesignSpec it is plain data, and everything is derived from it."""
from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import AfterValidator, BaseModel, Field, model_serializer, model_validator

from ..materials import MATERIALS
from ..templates import TEMPLATES
from .library import LIBRARY

SYSTEM_VERSION = 1
MAX_PARTS = 40
ID = r"^[a-z][a-z0-9_]{0,31}$"
REF = r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,47}$"

# a name or title is one line: with a line break in it, it could add a heading of its own to the reports
Line = Annotated[str, AfterValidator(lambda s: " ".join(s.split()) if len(s.splitlines()) > 1 else s)]


class PartSpec(BaseModel):
    """One part: a FORGE template with parameters (made), or a library item (bought)."""
    id: str = Field(pattern=ID)
    template: str | None = None
    hardware: str | None = None
    name: Line | None = Field(default=None, max_length=80)
    material: str | None = None
    params: dict[str, float | int | bool | str] = Field(default_factory=dict)
    # a feature's value may be an expression, written with a leading "=": "=shaft.diameter / 2"
    features: list[dict[str, Any]] = Field(default_factory=list)
    # a made-geometry part that is bought, not made: a key of forge/systems/bought.py (FORGE's own record of the cited part).
    # Its solid and material are modelled (the checks read them); while the solid is the cited one it is listed as purchased,
    # with no fabrication sheet or print file. Free text is refused: nobody's own words become a sourced item
    bought_from: str | None = None
    # the filament a printed made part is shown and exported in: a key of systems/paint.py. Not set: the colour of its material.
    # Left out of the spec's text when it is not set, so a machine without colours is written exactly as it always was
    color: str | None = None

    @model_serializer(mode="wrap")
    def _no_unset_color(self, handler):
        out = handler(self)
        if isinstance(out, dict) and out.get("color") is None:
            out.pop("color", None)
        return out

    @model_validator(mode="after")
    def _one_kind(self):
        if self.bought_from is not None:
            from .bought import BOUGHT
            if self.bought_from not in BOUGHT:
                raise ValueError(f"Part '{self.id}': bought_from must be one of {', '.join(sorted(BOUGHT))}, not {self.bought_from[:60]!r}.")
            if not self.template:
                raise ValueError(f"Part '{self.id}': bought_from marks a modelled part as bought, so it needs a template.")
        if bool(self.template) == bool(self.hardware):
            raise ValueError(f"Part '{self.id}' needs either a template or a hardware item, not both.")
        if self.template and self.template not in TEMPLATES:
            raise ValueError(f"Part '{self.id}': unknown template '{self.template}'.")
        if self.hardware and self.hardware not in LIBRARY:
            raise ValueError(f"Part '{self.id}': '{self.hardware}' is not in the hardware library.")
        if self.material is not None and self.material not in MATERIALS:
            raise ValueError(f"Part '{self.id}': unknown material '{self.material}'.")
        if self.hardware and (self.material or self.features):
            raise ValueError(f"Part '{self.id}' is purchased hardware: it takes no material or features.")
        if self.color is not None:
            from .paint import PALETTE, listed, printed
            if self.color not in PALETTE:
                raise ValueError(f"Part '{self.id}': {self.color[:30]!r} is not a colour FORGE has (there are: {listed()}).")
            if self.hardware or self.bought_from or not printed(self.made_of):
                raise ValueError(f"Part '{self.id}' is bought or not printed, so it has no colour to choose: it comes as it comes.")
        return self

    @property
    def made_of(self) -> str | None:
        """The material a made part is built from: its own, or its template's default."""
        return (self.material or TEMPLATES[self.template].default_material) if self.template else None


class LinkSpec(BaseModel):
    """`set` (a parameter, as part.parameter) follows `to` (an expression over other parts' values)."""
    set: str = Field(pattern=REF)
    to: str | float | int = Field(union_mode="left_to_right")
    why: Line = Field(default="", max_length=200)


class MateSpec(BaseModel):
    """Interface `b` is put on interface `a` (each written part.interface). "align": the two z
    directions agree (a shaft in a bore). "against": they oppose (face on face). `offset` moves b
    along a's z; `angle` turns it about that z. Both may be expressions."""
    a: str = Field(pattern=REF)
    b: str = Field(pattern=REF)
    kind: Literal["align", "against"] = "align"
    offset: str | float | int = Field(default=0.0, union_mode="left_to_right")
    dx: str | float | int = Field(default=0.0, union_mode="left_to_right")  # across a's face, along its x
    dy: str | float | int = Field(default=0.0, union_mode="left_to_right")  # and along its y
    angle: str | float | int = Field(default=0.0, union_mode="left_to_right")
    title: Line = Field(default="", max_length=120)


class JointSpec(BaseModel):
    """Something FORGE makes room for after the parts are placed, so holes follow the hardware.

    "bolt": a socket screw on the axis of interface `at`, whose origin is where the thread starts
    and whose z points toward the screw's head. Every part in `through` gets an ISO 273 clearance
    hole; `into` (a made part behind the origin) gets a tap-drill hole. When `at` is a tapped hole
    of purchased hardware there is no `into`. The screw length is chosen from ISO 4762.
    "pass": the shaft or boss at `at` goes through the parts in `through`: each gets an opening
    `clearance` larger than it. With `depth` (mm, or an expression) the opening is a blind seat
    instead: that deep from the part's face on the +z side of `at` (`reverse`: the −z side), so a
    lip is left behind it; `opening` is the diameter of the hole that goes on through the lip
    (0: none).
    "set_screw": a headless ISO 4026 screw through the wall of a hub, its tip pressed on the shaft
    inside. `at` is the hub's bore; the screw crosses its axis `along` mm up the bore's z, pointing
    along the bore's y (where a D-shaped bore has its flat) turned by `angle` degrees. `into` (the
    hub) gets the tap-drill hole; `onto` is the part whose shaft the tip meets. No `through`. With
    `access`, whatever of the hub's part lies further out on that line (a wheel's rim) gets a hole
    as wide as a socket head, so that a thread-cutting screw, the set screw and its key go straight in.
    `dx`, `dy` move the joint across the interface's own x and y (numbers or expressions), so
    several screws can share one face. `reverse` is for a face seen from behind: the interface's z
    points away from the screw's head (the underside of a part that lies on the one it is screwed to)."""
    kind: Literal["bolt", "pass", "set_screw"]
    at: str = Field(pattern=REF)
    dx: str | float | int = Field(default=0.0, union_mode="left_to_right")
    dy: str | float | int = Field(default=0.0, union_mode="left_to_right")
    reverse: bool = False
    through: list[str] = Field(default_factory=list, max_length=6)   # bolt, pass: at least one
    into: str | None = None
    onto: str | None = None                    # set_screw: the part its tip presses on
    along: str | float | int = Field(default=0.0, union_mode="left_to_right")   # set_screw: mm along the bore
    angle: str | float | int = Field(default=0.0, union_mode="left_to_right")   # set_screw: degrees from the bore's y
    access: bool = False                       # set_screw: a hole through the rim for the key
    size: str | None = None                    # "M3"; None: the thread the interface names
    fit: Literal["fine", "medium", "coarse"] = "medium"
    clearance: float = Field(default=0.4, ge=0, le=5)   # pass: diametral
    depth: str | float | int | None = Field(default=None, union_mode="left_to_right")   # pass: a blind seat
    opening: str | float | int = Field(default=0.0, union_mode="left_to_right")         # pass: hole through the lip
    title: Line = Field(default="", max_length=120)

    @model_validator(mode="after")
    def _complete(self):
        name = self.title or self.at
        if self.kind == "set_screw":
            if not (self.into and self.onto and self.size) or self.through:
                raise ValueError(f"The set screw '{name}' needs `into` (the hub it threads into), `onto` (the part its "
                                 "tip presses on) and a `size`, and goes through nothing else.")
        elif not self.through:
            raise ValueError(f"The joint '{name}' needs at least one part in `through`.")
        return self


class DriveSpec(BaseModel):
    """One driven wheel: the motor part and the wheel part on its shaft."""
    motor: str = Field(pattern=ID)
    wheel: str = Field(pattern=ID)


class DutySpec(BaseModel):
    """What the system has to do, so it can be checked against it (forge/systems/validate.py).

    "wheeled_base": a vehicle that stands on its driven wheels and `supports`, carries `payload_kg`
    centred `payload_height` mm above the interface `payload_on`, and must climb `slope_deg` at
    `speed_m_s`. `up` is an interface whose z points away from the ground (default: the grounded
    part's +z). `rolling_resistance` is an assumption, shown as one."""
    kind: Literal["wheeled_base"] = "wheeled_base"
    drives: list[DriveSpec] = Field(min_length=1, max_length=8)
    supports: list[str] = Field(default_factory=list, max_length=8)
    up: str | None = Field(default=None, pattern=REF)
    payload_kg: float = Field(default=0.0, ge=0, le=100)
    payload_on: str | None = Field(default=None, pattern=REF)
    payload_height: float = Field(default=0.0, ge=0, le=1000)
    slope_deg: float = Field(default=0.0, ge=0, le=45)
    speed_m_s: float = Field(default=0.3, gt=0, le=10)
    accel_m_s2: float = Field(default=0.5, ge=0, le=20)
    rolling_resistance: float = Field(default=0.03, ge=0, le=0.5)

    def twice(self) -> str | None:
        """Why the drives cannot be judged: a motor or wheel in more than one of them (the torque each motor must give
        is the total over the number of drives). A failed check, not a refusal, so that a system saved before it was
        noticed still opens and can be corrected. None when each is in one."""
        ids = [x for d in self.drives for x in (d.motor, d.wheel)]
        twice = sorted({x for x in ids if ids.count(x) > 1})
        return (f"{', '.join(twice)} {'is' if len(twice) == 1 else 'are each'} in more than one drive: each motor turns one wheel, "
                "and each wheel has one motor") if twice else None

    def part_ids(self) -> list[str]:
        return [x for d in self.drives for x in (d.motor, d.wheel)] + self.supports


class GearDutySpec(BaseModel):
    """A motor turning an output through one pair of spur gears: `pinion` is on `motor`'s shaft and
    meshes with `gear`, which turns `output` (the shaft part it sits on, if there is one). The
    output has to deliver `load_torque_ncm`. `efficiency` of the mesh is an assumption, shown as one."""
    kind: Literal["gear_drive"]
    motor: str = Field(pattern=ID)
    pinion: str = Field(pattern=ID)
    gear: str = Field(pattern=ID)
    output: str | None = Field(default=None, pattern=ID)
    load_torque_ncm: float = Field(default=0.0, ge=0, le=100000)
    efficiency: float = Field(default=0.9, gt=0, le=1)

    def part_ids(self) -> list[str]:
        return [self.motor, self.pinion, self.gear] + ([self.output] if self.output else [])


class GripperDutySpec(BaseModel):
    """Two fingers that swing apart: `motor` turns `drive_gear` on its shaft, which meshes with
    `driven_gear`; `finger_a` is fastened to the drive gear and `finger_b` to the driven gear. The
    system is built closed. `open_deg` is how far the drive gear turns to open it. The fingers
    press on the object `contact_from_tip` mm back from their tips and must hold `payload_kg`
    by friction; `object_width` is the widest thing to be gripped. `friction` (finger on object)
    and `efficiency` (of the mesh) are assumptions, shown as such."""
    kind: Literal["gripper"]
    motor: str = Field(pattern=ID)
    drive_gear: str = Field(pattern=ID)
    driven_gear: str = Field(pattern=ID)
    finger_a: str = Field(pattern=ID)
    finger_b: str = Field(pattern=ID)
    open_deg: float = Field(default=30.0, gt=0, le=120)
    contact_from_tip: float = Field(default=10.0, ge=0, le=500)
    object_width: float = Field(default=0.0, ge=0, le=1000)
    payload_kg: float = Field(default=0.0, ge=0, le=100)
    friction: float = Field(default=0.3, gt=0, le=2)
    efficiency: float = Field(default=0.9, gt=0, le=1)

    def part_ids(self) -> list[str]:
        return [self.motor, self.drive_gear, self.driven_gear, self.finger_a, self.finger_b]


class ArmDutySpec(BaseModel):
    """An arm that has to hold itself and a load still: `payload_kg` hangs at its tool end, which is the interface
    `payload_on` when one is given and otherwise the point of the last link furthest from its joint's axis. Which
    motors carry what is read from the machine, so the duty names no parts. `tilt_deg` is how far the whole machine
    may be tipped from how it is drawn, whichever way is worst: 0 when it stands as drawn, 90 when it hangs on a wall
    (every joint's axis can then lie level). Checked by forge/systems/arm.py."""
    kind: Literal["arm"]
    payload_kg: float = Field(default=0.0, ge=0, le=100)
    payload_on: str | None = Field(default=None, pattern=REF)
    tilt_deg: float = Field(default=0.0, ge=0, le=90)

    def part_ids(self) -> list[str]:
        return [self.payload_on.split(".", 1)[0]] if self.payload_on else []


class SystemSpec(BaseModel):
    kind: Literal["system"] = "system"
    spec_version: int = SYSTEM_VERSION
    name: Line = Field(default="Untitled system", max_length=120)
    units: Literal["mm"] = "mm"
    ground: str | None = None  # the part that stays where it is; None: the first part
    parts: list[PartSpec] = Field(min_length=1, max_length=MAX_PARTS)
    links: list[LinkSpec] = Field(default_factory=list, max_length=200)
    mates: list[MateSpec] = Field(default_factory=list, max_length=200)
    joints: list[JointSpec] = Field(default_factory=list, max_length=200)
    duty: Annotated[Union[DutySpec, GearDutySpec, GripperDutySpec, ArmDutySpec], Field(discriminator="kind")] | None = None

    @model_validator(mode="before")
    @classmethod
    def _duty_kind(cls, data):
        if isinstance(data, dict) and isinstance(data.get("duty"), dict) and "kind" not in data["duty"]:
            data = {**data, "duty": {**data["duty"], "kind": "wheeled_base"}}
        return data

    @model_validator(mode="after")
    def _ids(self):
        ids = [p.id for p in self.parts]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"Two parts share the id '{dup[0]}'.")
        if self.ground is not None and self.ground not in ids:
            raise ValueError(f"The grounded part '{self.ground}' is not in the system.")
        if self.duty is not None:
            for pid in self.duty.part_ids():
                if pid not in ids:
                    raise ValueError(f"The duty names '{pid}', which is not a part of the system.")
        return self

    def part(self, pid: str) -> PartSpec | None:
        return next((p for p in self.parts if p.id == pid), None)


def is_system(spec: Any) -> bool:
    return isinstance(spec, dict) and spec.get("kind") == "system"
