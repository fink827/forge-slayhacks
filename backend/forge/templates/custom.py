"""Generic feature-based part: a base body plus an ordered list of allowlisted operations.

This lets the AI describe parts that don't match a template (e.g. "a 50 mm cube with a 10 mm
through hole and filleted vertical edges", or "a revolved knob, shelled to 2 mm") while still
only using deterministic, validated geometry operations — never generated code.

Base bodies: box, cylinder, tube, or `revolve` (the first feature must then be a revolve that
adds material). Operations: hole, circular/grid hole patterns, pocket, slot, boss, revolve
(add or cut), linear pattern of an earlier hole/pocket/slot/boss, shell, fillet and chamfer.
"""
from __future__ import annotations

import math
from typing import Annotated, Any, Literal, Union

import cadquery as cq
from pydantic import BaseModel, Field, TypeAdapter

from ..lettering import TextOp, apply_text
from ..threads import MAX_TURNS, SIMPLIFIED_NOTE, SIZES, countersink_cones, iso, max_thread_mm, mesh_splits, tap_cutter, thread_dims, turns_error
from .base import Check, Component, FeatureNode, History, Param, Template, plain_thickness

Num = Annotated[float, Field(ge=-1000, le=1000)]
Pos = Annotated[float, Field(gt=0, le=1000)]
Depth = Annotated[float, Field(ge=0, le=1000)]


class HoleOp(BaseModel):
    op: Literal["hole"]
    x: Num = 0
    y: Num = 0
    diameter: Pos
    depth: Depth = 0  # 0 = through


class CircularHolesOp(BaseModel):
    op: Literal["circular_holes"]
    count: Annotated[int, Field(ge=2, le=72)]
    pcd: Pos
    diameter: Pos
    depth: Depth = 0
    start_angle: Annotated[float, Field(ge=-360, le=360)] = 0
    cx: Num = 0
    cy: Num = 0


class GridHolesOp(BaseModel):
    op: Literal["grid_holes"]
    rows: Annotated[int, Field(ge=1, le=30)]
    cols: Annotated[int, Field(ge=1, le=30)]
    spacing_x: Pos
    spacing_y: Pos
    diameter: Pos
    depth: Depth = 0


class PocketOp(BaseModel):
    op: Literal["pocket"]
    x: Num = 0
    y: Num = 0
    length: Pos
    width: Pos
    depth: Pos
    corner_radius: Annotated[float, Field(ge=0, le=500)] = 0


class SlotOp(BaseModel):
    op: Literal["slot"]
    x: Num = 0
    y: Num = 0
    length: Pos
    width: Pos
    angle: Annotated[float, Field(ge=-360, le=360)] = 0
    depth: Depth = 0


class BossOp(BaseModel):
    op: Literal["boss"]
    x: Num = 0
    y: Num = 0
    diameter: Pos
    height: Pos
    hole_diameter: Depth = 0


class ThreadedHoleOp(BaseModel):
    """Tapped ISO metric coarse hole from the top face (real helical internal thread);
    depth 0 = through. `clearance` is radial (capped at h/4 to keep ≥ 50 % engagement)."""
    op: Literal["threaded_hole"]
    x: Num = 0
    y: Num = 0
    size: Literal[SIZES]  # type: ignore[valid-type]
    depth: Depth = 0
    clearance: Annotated[float, Field(ge=0, le=0.6)] = 0.15
    countersink: bool = True


def tap_clearance(f: ThreadedHoleOp) -> float:
    t = iso(f.size)
    return min(f.clearance, round(thread_dims(t["d"], t["P"])["depth"] / 4, 3))


class RevolveOp(BaseModel):
    """Closed (r, z) profile revolved about a vertical axis through (cx, cy).

    r is the radial distance from the axis (≥ 0), z the height. `add` unions the revolved body
    with the part (or forms the base when base_shape is `revolve`); `cut` removes it (grooves,
    countersinks, domed recesses)."""
    op: Literal["revolve"]
    profile: Annotated[list[Annotated[list[Annotated[float, Field(ge=-1000, le=1000)]],
                                      Field(min_length=2, max_length=2)]],
                       Field(min_length=3, max_length=64)]
    mode: Literal["add", "cut"] = "add"
    angle: Annotated[float, Field(gt=0, le=360)] = 360
    cx: Num = 0
    cy: Num = 0


class LoftSection(BaseModel):
    """A closed cross-section in a horizontal plane at height z, centred on (x, y)."""
    z: Num
    shape: Literal["circle", "rect"] = "circle"
    diameter: Annotated[float, Field(gt=0, le=1000)] | None = None
    length: Annotated[float, Field(gt=0, le=1000)] | None = None
    width: Annotated[float, Field(gt=0, le=1000)] | None = None
    corner_radius: Annotated[float, Field(ge=0, le=500)] = 0
    x: Num = 0
    y: Num = 0


class LoftOp(BaseModel):
    """Solid through 2–8 horizontal sections at increasing z (circle ↔ rectangle transitions,
    tapers, ducts). `ruled` uses straight lines between sections; otherwise a smooth surface."""
    op: Literal["loft"]
    sections: Annotated[list[LoftSection], Field(min_length=2, max_length=8)]
    ruled: bool = False
    mode: Literal["add", "cut"] = "add"


class SweepOp(BaseModel):
    """Circle / rectangle / tube profile swept along a 3-D path through `path` points: a
    polyline with corners rounded to `bend_radius` (0 = mitred), or a smooth spline."""
    op: Literal["sweep"]
    path: Annotated[list[Annotated[list[Annotated[float, Field(ge=-1000, le=1000)]],
                                   Field(min_length=3, max_length=3)]],
                    Field(min_length=2, max_length=32)]
    path_type: Literal["polyline", "spline"] = "polyline"
    bend_radius: Annotated[float, Field(ge=0, le=500)] = 0
    profile: Literal["circle", "rect"] = "circle"
    diameter: Annotated[float, Field(gt=0, le=500)] | None = None
    inner_diameter: Annotated[float, Field(ge=0, le=499)] = 0  # > 0: hollow tube
    width: Annotated[float, Field(gt=0, le=500)] | None = None
    height: Annotated[float, Field(gt=0, le=500)] | None = None
    mode: Literal["add", "cut"] = "add"


class LinearPatternOp(BaseModel):
    """Repeat an earlier hole/pocket/slot/boss feature (1-based `target`) along one or two
    directions: instance (i, j) is offset by i·(dx, dy) + j·(dx2, dy2)."""
    op: Literal["linear_pattern"]
    target: Annotated[int, Field(ge=1, le=64)]
    count: Annotated[int, Field(ge=2, le=50)]
    dx: Num = 0
    dy: Num = 0
    count2: Annotated[int, Field(ge=1, le=50)] = 1
    dx2: Num = 0
    dy2: Num = 0


class ShellOp(BaseModel):
    """Hollow the part to a uniform wall `thickness`, leaving the top, bottom or both end faces
    open (both: a duct / sleeve), or closed (an internal void)."""
    op: Literal["shell"]
    thickness: Pos
    open: Literal["top", "bottom", "both", "none"] = "top"


class EdgeOp(BaseModel):
    op: Literal["fillet", "chamfer"]
    edges: Literal["vertical", "top", "bottom", "all"] = "all"
    size: Pos


Feature = Annotated[Union[TextOp, HoleOp, ThreadedHoleOp, CircularHolesOp, GridHolesOp, PocketOp, SlotOp, BossOp, RevolveOp,
                          LoftOp, SweepOp, LinearPatternOp, ShellOp, EdgeOp],
                    Field(discriminator="op")]
FeatureList = TypeAdapter(list[Feature])
MAX_FEATURES = 24
MAX_PATTERN_INSTANCES = 400
PATTERNABLE = ("hole", "threaded_hole", "pocket", "slot", "boss")


BASE_OPS = ("revolve", "loft", "sweep")


def _section_wire(sec: LoftSection) -> cq.Wire:
    if sec.shape == "circle":
        return cq.Wire.makeCircle(sec.diameter / 2, cq.Vector(sec.x, sec.y, sec.z), cq.Vector(0, 0, 1))
    L, W, r = sec.length, sec.width, min(sec.corner_radius, min(sec.length, sec.width) / 2 - 1e-3)
    x0, y0, z = sec.x, sec.y, sec.z
    if r <= 0:
        pts = [(L / 2, 0), (L / 2, W / 2), (-L / 2, W / 2), (-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, 0)]
        return cq.Wire.makePolygon([cq.Vector(x0 + a, y0 + b, z) for a, b in pts])
    V = lambda a, b: cq.Vector(x0 + a, y0 + b, z)  # noqa: E731
    c = r * (1 - math.sqrt(0.5))
    edges = [
        cq.Edge.makeLine(V(L / 2, 0), V(L / 2, W / 2 - r)),
        cq.Edge.makeThreePointArc(V(L / 2, W / 2 - r), V(L / 2 - c, W / 2 - c), V(L / 2 - r, W / 2)),
        cq.Edge.makeLine(V(L / 2 - r, W / 2), V(-L / 2 + r, W / 2)),
        cq.Edge.makeThreePointArc(V(-L / 2 + r, W / 2), V(-L / 2 + c, W / 2 - c), V(-L / 2, W / 2 - r)),
        cq.Edge.makeLine(V(-L / 2, W / 2 - r), V(-L / 2, -W / 2 + r)),
        cq.Edge.makeThreePointArc(V(-L / 2, -W / 2 + r), V(-L / 2 + c, -W / 2 + c), V(-L / 2 + r, -W / 2)),
        cq.Edge.makeLine(V(-L / 2 + r, -W / 2), V(L / 2 - r, -W / 2)),
        cq.Edge.makeThreePointArc(V(L / 2 - r, -W / 2), V(L / 2 - c, -W / 2 + c), V(L / 2, -W / 2 + r)),
        cq.Edge.makeLine(V(L / 2, -W / 2 + r), V(L / 2, 0)),
    ]
    return cq.Wire.assembleEdges(edges)  # every section starts at +X so lofts don't twist


def loft_solid(f: LoftOp) -> cq.Solid:
    return cq.Solid.makeLoft([_section_wire(s) for s in f.sections], f.ruled)


def inner_loft(f: LoftOp, t: float, open_: str) -> cq.Shape:
    """The loft's cavity for a shell of wall t (OCC's offset algorithm can't shell B-spline
    lofts): the same loft through every section shrunk by t in its own plane, at the same
    heights (so the interpolation matches the outside), trimmed back by t at closed ends.
    Exact for ruled lofts between like sections; smooth lofts are reported by the measured wall."""
    secs = [s.model_copy(update={"diameter": s.diameter - 2 * t} if s.shape == "circle" else
                         {"length": s.length - 2 * t, "width": s.width - 2 * t,
                          "corner_radius": max(s.corner_radius - t, 0)}) for s in f.sections]
    cavity: cq.Shape = cq.Solid.makeLoft([_section_wire(s) for s in secs], f.ruled)
    z0, z1 = secs[0].z, secs[-1].z
    lo = z0 if open_ in ("bottom", "both") else z0 + t
    hi = z1 if open_ in ("top", "both") else z1 - t
    if (lo, hi) != (z0, z1):
        bb = cavity.BoundingBox()
        keep = cq.Solid.makeBox(bb.xlen + 2, bb.ylen + 2, hi - lo, cq.Vector(bb.xmin - 1, bb.ymin - 1, lo))
        cavity = cavity.intersect(keep)
    return cavity


def _sweep_path(f: SweepOp) -> cq.Wire:
    pts = [cq.Vector(*p) for p in f.path]
    if f.path_type == "spline":
        return cq.Wire.assembleEdges([cq.Edge.makeSpline(pts)])
    edges, start = [], pts[0]
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        u1, u2 = (b - a).normalized(), (c - b).normalized()
        phi = math.acos(max(-1.0, min(1.0, u1.dot(u2))))  # deflection angle
        if f.bend_radius <= 0 or phi < 1e-9:
            edges.append(cq.Edge.makeLine(start, b))
            start = b
            continue
        t = f.bend_radius * math.tan(phi / 2)
        p1, p2 = b - u1 * t, b + u2 * t
        edges.append(cq.Edge.makeLine(start, p1))
        edges.append(cq.Edge.makeTangentArc(p1, u1, p2))
        start = p2
    edges.append(cq.Edge.makeLine(start, pts[-1]))
    return cq.Wire.assembleEdges(edges)


def sweep_solid(f: SweepOp) -> cq.Solid:
    path = _sweep_path(f)
    p0 = path.startPoint()
    t0 = path.tangentAt(0)
    ref = cq.Vector(0, 0, 1) if abs(t0.z) < 0.9 else cq.Vector(1, 0, 0)
    xdir = ref.cross(t0).normalized()
    plane = cq.Plane(origin=p0, xDir=xdir, normal=t0)
    wp = cq.Workplane(plane)
    if f.profile == "circle":
        wp = wp.circle(f.diameter / 2)
        if f.inner_diameter:
            wp = wp.circle(f.inner_diameter / 2)
    else:
        wp = wp.rect(f.width, f.height)
    sharp = f.path_type == "polyline" and f.bend_radius == 0 and len(f.path) > 2
    return wp.sweep(cq.Workplane().add(path), transition="right" if sharp else "transformed").val()


def sweep_problems(f: SweepOp) -> list[str]:
    e = []
    if f.profile == "circle" and not f.diameter:
        return ["a circle profile needs a diameter"]
    if f.profile == "rect" and not (f.width and f.height):
        return ["a rect profile needs width and height"]
    if f.inner_diameter and (f.profile != "circle" or f.inner_diameter >= f.diameter - 0.8):
        e.append("inner diameter must be at least 0.8 mm smaller than the diameter (circle profiles only)")
    pts = [cq.Vector(*p) for p in f.path]
    segs = [(pts[i + 1] - pts[i]).Length for i in range(len(pts) - 1)]
    if min(segs) < 1e-3:
        return e + ["the path has repeated consecutive points"]
    half = (f.diameter if f.profile == "circle" else math.hypot(f.width, f.height)) / 2
    if f.path_type == "polyline" and f.bend_radius > 0:
        for i in range(1, len(pts) - 1):
            u1, u2 = (pts[i] - pts[i - 1]).normalized(), (pts[i + 1] - pts[i]).normalized()
            phi = math.acos(max(-1.0, min(1.0, u1.dot(u2))))
            t = f.bend_radius * math.tan(phi / 2)
            if phi > math.radians(179):
                e.append(f"the path doubles back at point {i + 1}")
            elif t > segs[i - 1] * (0.5 if i > 1 else 1) + 1e-9 or t > segs[i] * (0.5 if i < len(segs) - 1 else 1) + 1e-9:
                e.append(f"bend radius {f.bend_radius:g} mm doesn't fit the segments around point {i + 1}")
        if f.bend_radius <= half:
            e.append(f"bend radius must exceed the profile half-size ({half:.2f} mm) or the sweep folds onto itself")
    elif f.path_type == "spline" and len(pts) >= 3:
        try:
            path = _sweep_path(f)
            kmax = max(path.curvatureAt(i / 60) for i in range(61))
            if kmax * half >= 1:
                e.append(f"the spline bends tighter (radius {1 / kmax:.2f} mm) than the profile half-size "
                         f"({half:.2f} mm) — the sweep would fold onto itself")
        except Exception:
            e.append("the spline path could not be evaluated")
    return e


def loft_problems(f: LoftOp) -> list[str]:
    e = []
    zs = [s.z for s in f.sections]
    if any(b <= a for a, b in zip(zs, zs[1:])):
        e.append("section heights (z) must strictly increase")
    for k, sec in enumerate(f.sections, 1):
        if sec.shape == "circle" and not sec.diameter:
            e.append(f"section {k} (circle) needs a diameter")
        if sec.shape == "rect" and not (sec.length and sec.width):
            e.append(f"section {k} (rect) needs length and width")
    return e


def _segments_cross(a, b, c, d) -> bool:
    """Proper intersection of segments ab and cd (shared endpoints excluded)."""
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) < 1e-12 else (1 if v > 0 else -1)
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def profile_problems(pts: list[list[float]]) -> list[str]:
    e = []
    if any(r < 0 for r, _ in pts):
        e.append("radius values must be ≥ 0 (the profile may touch but not cross the axis)")
    area = 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))
    if abs(area) < 1e-3:
        e.append("the profile encloses no area")
    n = len(pts)
    for i in range(n):
        if math.dist(pts[i], pts[(i + 1) % n]) < 1e-6:
            e.append("the profile has repeated consecutive points")
            break
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segments_cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                e.append("the profile edges cross each other")
                return e
    return e


def _half_size(f: Any) -> tuple[float, float]:
    """Axis-aligned half extents of a patternable feature's footprint (conservative for slots)."""
    if f.op in ("hole", "boss"):
        return f.diameter / 2, f.diameter / 2
    if f.op == "threaded_hole":
        r = iso(f.size)["d"] / 2 + f.clearance + (iso(f.size)["P"] if f.countersink else 0)
        return r, r
    if f.op == "pocket":
        return f.length / 2, f.width / 2
    return f.length / 2, f.length / 2  # slot at any angle stays within its half length


def _web(f: Any, vx: float, vy: float) -> float:
    """Material left between two neighbouring instances offset by (vx, vy)."""
    step = math.hypot(vx, vy)
    if f.op in ("hole", "boss"):
        return step - f.diameter
    if f.op == "threaded_hole":
        return step - 2 * _half_size(f)[0]
    if f.op == "pocket":  # rectangle extent along the step direction
        ux, uy = (abs(vx) / step, abs(vy) / step) if step else (1, 0)
        return step - (f.length * ux + f.width * uy)
    return step - f.length  # slot: conservative


class CustomPartTemplate(Template):
    id = "custom"
    name = "Custom Part (feature-based)"
    category = "General"
    description = (
        "Generic part: a box, cylinder, tube, revolved, lofted or swept base body followed by an "
        "ordered list of features — holes, tapped holes, circular/grid hole patterns, pockets, slots, "
        "bosses, raised or cut block text, lofts and sweeps (add or cut), revolves (add or "
        "cut), linear patterns of earlier features, shell, fillets and chamfers. Hole, pocket, slot "
        "and boss features work from the top face (+Z)."
    )
    keywords = ("block", "cube", "cylinder", "tube", "spacer", "standoff", "puck", "disc", "disk",
                "revolved", "lathe", "turned part", "hollow box", "tray", "washer", "bar", "strip",
                "rod", "bushing", "shim", "slab", "pipe", "dowel", "peg", "duct", "cone",
                "elbow", "bent tube", "bent pipe", "bent rod", "loft", "transition piece", "nozzle",
                "ring", "collar", "sleeve")
    default_material = "pla"
    supports_features = True
    example_prompt = "A 50 mm cube with a 10 mm through hole in the middle and 3 mm fillets on the vertical edges."
    params = (
        Param("base_shape", "Base shape", "enum", "box", group="Base",
              description="Primitive body, or `revolve` / `loft` / `sweep` to use the first feature "
                          "(of that type, mode add) as the base",
              options=("box", "cylinder", "tube", "revolve", "loft", "sweep")),
        Param("length", "Length", "float", 50.0, 1, 1000, "mm", "Base", "Box length (X)",
              aliases=("length", "long")),
        Param("width", "Width", "float", 50.0, 1, 1000, "mm", "Base", "Box width (Y)",
              aliases=("width", "wide")),
        Param("height", "Height", "float", 20.0, 0.5, 1000, "mm", "Base", "Height (Z)",
              aliases=("height", "tall", "thick", "thickness", "high")),
        Param("diameter", "Diameter", "float", 40.0, 1, 1000, "mm", "Base",
              "Outer diameter for cylinder/tube",
              aliases=("diameter", "od", "outer diameter", "outside diameter", "across", "outer", "outside")),
        Param("inner_diameter", "Inner diameter", "float", 20.0, 0.5, 999, "mm", "Base",
              "Inner diameter for tube", aliases=("id", "inner diameter", "inside diameter", "inner", "inside")),
    )

    # ------------------------------------------------------------------ parsing / validation
    def parse_features(self, raw: list[dict] | None) -> tuple[list[Any], list[str]]:
        raw = raw or []
        if len(raw) > MAX_FEATURES:
            return [], [f"At most {MAX_FEATURES} features are supported."]
        try:
            return FeatureList.validate_python(raw), []
        except Exception as e:  # pydantic ValidationError
            msgs = []
            for err in getattr(e, "errors", lambda: [])():
                loc = ".".join(str(x) for x in err.get("loc", ()))
                msgs.append(f"Feature {loc}: {err.get('msg')}")
            return [], msgs or [str(e)]

    def validate(self, p):
        e = []
        if p["base_shape"] == "tube" and p["inner_diameter"] >= p["diameter"] - 1.0:
            e.append("Tube inner diameter must be at least 1 mm smaller than the outer diameter.")
        return e

    def _frame(self, p, feats) -> dict[str, float]:
        """Footprint half-extents and Z range of the base body."""
        if p["base_shape"] == "loft" and feats and feats[0].op == "loft":
            secs = feats[0].sections
            ext = lambda s: ((s.diameter or 0) / 2, (s.diameter or 0) / 2) if s.shape == "circle" else ((s.length or 0) / 2, (s.width or 0) / 2)  # noqa: E731
            return {"ex": max(abs(s.x) + ext(s)[0] for s in secs), "ey": max(abs(s.y) + ext(s)[1] for s in secs),
                    "z0": secs[0].z, "z1": secs[-1].z}
        if p["base_shape"] == "sweep" and feats and feats[0].op == "sweep":
            f = feats[0]
            half = ((f.diameter or 0) if f.profile == "circle" else math.hypot(f.width or 0, f.height or 0)) / 2
            xs, ys, zs = zip(*f.path)
            return {"ex": max(map(abs, xs)) + half, "ey": max(map(abs, ys)) + half,
                    "z0": min(zs) - half, "z1": max(zs) + half}
        if p["base_shape"] == "revolve" and feats and feats[0].op == "revolve":
            f = feats[0]
            rmax = max(r for r, _ in f.profile)
            zs = [z for _, z in f.profile]
            return {"ex": rmax + abs(f.cx), "ey": rmax + abs(f.cy), "z0": min(zs), "z1": max(zs)}
        if p["base_shape"] == "box":
            return {"ex": p["length"] / 2, "ey": p["width"] / 2, "z0": 0.0, "z1": p["height"]}
        return {"ex": p["diameter"] / 2, "ey": p["diameter"] / 2, "z0": 0.0, "z1": p["height"]}

    @staticmethod
    def _offsets(f: LinearPatternOp) -> list[tuple[float, float]]:
        return [(i * f.dx + j * f.dx2, i * f.dy + j * f.dy2)
                for j in range(f.count2) for i in range(f.count) if (i, j) != (0, 0)]

    def validate_features(self, p, feats) -> list[str]:
        e = []
        if p["base_shape"] in BASE_OPS:
            b = p["base_shape"]
            if not feats or feats[0].op != b or feats[0].mode != "add":
                return [f"With base shape '{b}', the first feature must be a {b} with mode 'add' "
                        "— it defines the base body."]
        fr = self._frame(p, feats)
        ex, ey, h = fr["ex"], fr["ey"], fr["z1"] - fr["z0"]
        if sum(f.op == "text" for f in feats) > 1:
            e.append("Use one text feature per part.")
        instances = 0
        for i, f in enumerate(feats, 1):
            if f.op in PATTERNABLE:
                if abs(f.x) > ex or abs(f.y) > ey:
                    e.append(f"Feature {i} ({f.op}) centre lies outside the part.")
            if f.op == "threaded_hole":
                hx, _ = _half_size(f)
                if abs(f.x) + hx > ex or abs(f.y) + hx > ey:
                    e.append(f"Feature {i}: {f.size.upper()} threaded hole breaks out of the side of the part.")
                if f.depth and f.depth < 3 * iso(f.size)["P"]:
                    e.append(f"Feature {i}: thread depth must be at least three pitches ({3 * iso(f.size)['P']:g} mm).")
                P = iso(f.size)["P"]   # the tap tool runs one pitch past the thread (two for a through hole)
                if why := turns_error((f.depth or h + P) + P, P):
                    e.append(f"Feature {i}: the {f.size.upper()} thread is too deep: {why}. Make it a blind hole at most "
                             f"{max_thread_mm(P, MAX_TURNS - 1):g} mm deep.")
            if f.op in ("hole", "threaded_hole", "circular_holes", "grid_holes", "slot") and f.depth > h:
                e.append(f"Feature {i} ({f.op}) depth exceeds part height; use 0 for through.")
            if f.op == "pocket" and f.depth >= h:
                e.append(f"Feature {i}: pocket depth must be less than the height (it would split the part).")
            if f.op == "circular_holes" and f.pcd / 2 + f.diameter / 2 > min(ex, ey):
                e.append(f"Feature {i}: bolt circle extends beyond the part.")
            if f.op == "grid_holes":
                gx = (f.cols - 1) * f.spacing_x / 2 + f.diameter / 2
                gy = (f.rows - 1) * f.spacing_y / 2 + f.diameter / 2
                if gx > ex or gy > ey:
                    e.append(f"Feature {i}: hole grid extends beyond the part.")
            if f.op == "revolve":
                for msg in profile_problems(f.profile):
                    e.append(f"Feature {i} (revolve): {msg}.")
            if f.op == "loft":
                for msg in loft_problems(f):
                    e.append(f"Feature {i} (loft): {msg}.")
            if f.op == "sweep":
                for msg in sweep_problems(f):
                    e.append(f"Feature {i} (sweep): {msg}.")
            if f.op == "linear_pattern":
                if f.target >= i:
                    e.append(f"Feature {i}: linear pattern must reference an earlier feature (target < {i}).")
                    continue
                tgt = feats[f.target - 1]
                if tgt.op not in PATTERNABLE:
                    e.append(f"Feature {i}: can only pattern a hole, threaded hole, pocket, slot or boss "
                             f"(feature {f.target} is a {tgt.op}).")
                    continue
                if abs(f.dx) + abs(f.dy) < 1e-6 or (f.count2 > 1 and abs(f.dx2) + abs(f.dy2) < 1e-6):
                    e.append(f"Feature {i}: pattern spacing must be non-zero.")
                    continue
                offs = self._offsets(f)
                instances += len(offs)
                hx, hy = _half_size(tgt)
                if any(abs(tgt.x + ox) + hx > ex or abs(tgt.y + oy) + hy > ey for ox, oy in offs):
                    e.append(f"Feature {i}: pattern instances run past the edge of the part.")
                for vx, vy, n in ((f.dx, f.dy, f.count), (f.dx2, f.dy2, f.count2)):
                    if n > 1 and _web(tgt, vx, vy) <= 0:
                        e.append(f"Feature {i}: pattern spacing {math.hypot(vx, vy):g} mm makes the "
                                 f"{tgt.op} instances overlap.")
            if f.op == "shell" and p["base_shape"] == "loft" and feats and feats[0].op == "loft":
                for k, sec in enumerate(feats[0].sections, 1):
                    small = (sec.diameter or 0) if sec.shape == "circle" else min(sec.length or 0, sec.width or 0)
                    if small - 2 * f.thickness < 0.8:
                        e.append(f"Feature {i}: a {f.thickness:g} mm shell leaves no cavity in loft section {k}.")
            if f.op == "shell":
                lim = min(h, 2 * ex, 2 * ey) / 2
                if f.thickness >= lim:
                    e.append(f"Feature {i}: shell thickness {f.thickness:g} mm must be < {lim:.2f} mm for this part.")
            if f.op == "fillet" or f.op == "chamfer":
                if f.edges == "vertical" and p["base_shape"] not in ("box",):
                    e.append(f"Feature {i}: a {p['base_shape']} base has no vertical edges — use "
                             "'top', 'bottom' or 'all'.")
                if f.size >= min(h, 2 * min(ex, ey)) / 2:
                    e.append(f"Feature {i}: {f.op} size {f.size:g} mm is too large for the part.")
        if instances > MAX_PATTERN_INSTANCES:
            e.append(f"Linear patterns create {instances} instances; the limit is {MAX_PATTERN_INSTANCES}.")
        return e

    # ------------------------------------------------------------------ geometry
    @staticmethod
    def _revolve_solid(f: RevolveOp) -> cq.Workplane:
        prof = cq.Workplane("XZ").polyline([tuple(pt) for pt in f.profile]).close()
        return prof.revolve(f.angle, (0, 0, 0), (0, 1, 0)).translate((f.cx, f.cy, 0))

    def _apply(self, body: cq.Workplane | None, f: Any, fr: dict, dx: float = 0.0, dy: float = 0.0):
        """Apply one operation (optionally shifted by dx, dy for pattern instances)."""
        z0, z1 = fr["z0"], fr["z1"]
        h = z1 - z0

        def drill(pts, d, depth):
            if depth == 0:
                tool = (cq.Workplane("XY").workplane(offset=z0 - 1).pushPoints(pts)
                        .circle(d / 2).extrude(h + 2))
            else:
                tool = (cq.Workplane("XY").workplane(offset=z1 - depth).pushPoints(pts)
                        .circle(d / 2).extrude(depth + 1))
            return body.cut(tool)

        if f.op == "text":
            return apply_text(body, f)
        if f.op == "hole":
            return drill([(f.x + dx, f.y + dy)], f.diameter, f.depth)
        if f.op == "threaded_hole":
            return cq.Workplane().add(body.val().cut(self._tap_tool(f, fr, [(dx, dy)])))
        if f.op == "circular_holes":
            pts = [(f.cx + f.pcd / 2 * math.cos(math.radians(f.start_angle + 360 * k / f.count)),
                    f.cy + f.pcd / 2 * math.sin(math.radians(f.start_angle + 360 * k / f.count)))
                   for k in range(f.count)]
            return drill(pts, f.diameter, f.depth)
        if f.op == "grid_holes":
            pts = [((i - (f.cols - 1) / 2) * f.spacing_x, (j - (f.rows - 1) / 2) * f.spacing_y)
                   for i in range(f.cols) for j in range(f.rows)]
            return drill(pts, f.diameter, f.depth)
        if f.op == "pocket":
            cut = (cq.Workplane("XY").workplane(offset=z1 - f.depth).center(f.x + dx, f.y + dy)
                   .rect(f.length, f.width).extrude(f.depth + 1))
            if f.corner_radius > 0:
                cut = cut.edges("|Z").fillet(min(f.corner_radius, min(f.length, f.width) / 2 - 0.01))
            return body.cut(cut)
        if f.op == "slot":
            zs, dz = (z0 - 1, h + 2) if f.depth == 0 else (z1 - f.depth, f.depth + 1)
            return body.cut(cq.Workplane("XY").workplane(offset=zs).center(f.x + dx, f.y + dy)
                            .slot2D(f.length, f.width, f.angle).extrude(dz))
        if f.op == "boss":
            boss = (cq.Workplane("XY").workplane(offset=z1 - 0.01).center(f.x + dx, f.y + dy)
                    .circle(f.diameter / 2).extrude(f.height + 0.01))
            body = body.union(boss)
            if f.hole_diameter > 0:
                body = body.cut(cq.Workplane("XY").workplane(offset=z1).center(f.x + dx, f.y + dy)
                                .circle(f.hole_diameter / 2).extrude(f.height + 1))
            return body
        if f.op in BASE_OPS:
            solid = (self._revolve_solid(f) if f.op == "revolve" else
                     cq.Workplane().add(loft_solid(f) if f.op == "loft" else sweep_solid(f)))
            if body is None:
                return solid
            return body.union(solid) if f.mode == "add" else body.cut(solid)
        if f.op == "shell":
            if self._base_loft is not None:
                return body.cut(cq.Workplane().add(inner_loft(self._base_loft, f.thickness, f.open)))
            if f.open == "none":
                return body.shell(-f.thickness)
            return body.faces({"top": ">Z", "bottom": "<Z", "both": ">Z or <Z"}[f.open]).shell(-f.thickness)
        if f.op in ("fillet", "chamfer"):
            sel = {"vertical": body.edges("|Z"), "top": body.faces(">Z").edges(),
                   "bottom": body.faces("<Z").edges(), "all": body.edges()}[f.edges]
            return sel.fillet(f.size) if f.op == "fillet" else sel.chamfer(f.size)
        raise ValueError(f"Unsupported operation {f.op}")

    _display = False
    _base_loft: LoftOp | None = None

    def _tap_tool(self, f: ThreadedHoleOp, fr: dict, offsets: list[tuple[float, float]]) -> cq.Shape:
        """One cutting tool for every instance (a single boolean is far faster than one per hole).
        In display mode: the ISO 6410 simplified hole at the major diameter."""
        t, c = iso(f.size), tap_clearance(f)
        z0, z1 = fr["z0"], fr["z1"]
        through = f.depth == 0
        zb = z0 - t["P"] if through else z1 - f.depth
        tools = []
        for dx, dy in offsets:
            ctr = (f.x + dx, f.y + dy)
            if self._display:
                tools.append(cq.Solid.makeCylinder(t["d"] / 2 + c, z1 - zb + 1, cq.Vector(ctr[0], ctr[1], zb)))
                if f.countersink:
                    tools += countersink_cones(t["d"], t["P"], c, z1, z0 if through else None, ctr)
            else:
                tools.append(tap_cutter(t["d"], t["P"], zb, z1, c, ctr, f.countersink, through))
        return tools[0] if len(tools) == 1 else cq.Compound.makeCompound(tools)

    def build_features(self, p: dict[str, Any], feats: list[Any], display: bool = False) -> list[Component]:
        threaded = [i for i, f in enumerate(feats, 1) if f.op == "threaded_hole" or (
            f.op == "linear_pattern" and feats[f.target - 1].op == "threaded_hole")]
        self._display = display
        try:
            comps = self._build_features(p, feats)
        finally:
            self._display = False
        if threaded and not display:
            c = comps[0]
            c.mesh_scale = 3.0
            fr = self._frame(p, feats)
            h = fr["z1"] - fr["z0"]
            taps = [feats[i - 1] if feats[i - 1].op == "threaded_hole" else feats[feats[i - 1].target - 1] for i in threaded]
            c.mesh_splits = mesh_splits(max(((f.depth or h + iso(f.size)["P"]) + iso(f.size)["P"]) / iso(f.size)["P"]
                                            for f in taps))
            c.wall_exclude = tuple(self.node_name(i, feats[i - 1]) for i in threaded)
            c.display_shape = self.build_features(p, feats, display=True)[0].shape
            c.drawing_note = SIMPLIFIED_NOTE
        return comps

    def _build_features(self, p: dict[str, Any], feats: list[Any]) -> list[Component]:
        h = p["height"]
        fr = self._frame(p, feats)
        hist = History()
        start = 0
        self._base_loft = feats[0] if p["base_shape"] == "loft" else None
        if p["base_shape"] in BASE_OPS:
            body = self._apply(None, feats[0], fr)
            hist(self.node_name(1, feats[0]), body)
            start = 1
        else:
            if p["base_shape"] == "box":
                body = cq.Workplane("XY").rect(p["length"], p["width"]).extrude(h)
            elif p["base_shape"] == "cylinder":
                body = cq.Workplane("XY").circle(p["diameter"] / 2).extrude(h)
            else:
                body = (cq.Workplane("XY").circle(p["diameter"] / 2).circle(p["inner_diameter"] / 2)
                        .extrude(h))
            hist(f"Base {p['base_shape']}", body)
        for i, f in enumerate(feats[start:], start + 1):
            if f.op == "linear_pattern":
                tgt = feats[f.target - 1]
                if tgt.op == "threaded_hole":
                    body = cq.Workplane().add(body.val().cut(self._tap_tool(tgt, fr, self._offsets(f))))
                else:
                    for ox, oy in self._offsets(f):
                        body = self._apply(body, tgt, fr, ox, oy)
            else:
                body = self._apply(body, f, fr)
            hist(self.node_name(i, f), body)
        return [Component("Part", body.val().clean(), history=hist.steps)]

    # ------------------------------------------------------------------ metadata
    @staticmethod
    def node_name(i: int, f: Any) -> str:
        return f"{i}. {f.op.replace('_', ' ')}"

    @staticmethod
    def _detail(f: Any) -> str:
        if f.op == "text":
            return f"“{f.text}” in capitals · {f.mode} · {f.height:g} mm tall × {f.depth:g} mm deep"
        if f.op == "revolve":
            rs = [r for r, _ in f.profile]
            zs = [z for _, z in f.profile]
            return (f"{f.mode} · {len(f.profile)}-point profile r {min(rs):g}–{max(rs):g}, "
                    f"z {min(zs):g}–{max(zs):g} · {f.angle:g}°")
        if f.op == "loft":
            def sec(x):
                return f"Ø{x.diameter:g}" if x.shape == "circle" else f"{x.length:g}×{x.width:g}"
            return (f"{f.mode} · {' → '.join(sec(x) for x in f.sections)} · z {f.sections[0].z:g}–"
                    f"{f.sections[-1].z:g}" + (" · ruled" if f.ruled else " · smooth"))
        if f.op == "sweep":
            prof = (f"Ø{f.diameter:g}" + (f"/Ø{f.inner_diameter:g} tube" if f.inner_diameter else "")
                    if f.profile == "circle" else f"{f.width:g}×{f.height:g}")
            return (f"{f.mode} · {prof} along {len(f.path)}-point {f.path_type}"
                    + (f", bends R{f.bend_radius:g}" if f.path_type == "polyline" and f.bend_radius else ""))
        if f.op == "linear_pattern":
            s = f"feature {f.target} × {f.count} @ ({f.dx:g}, {f.dy:g})"
            if f.count2 > 1:
                s += f" × {f.count2} @ ({f.dx2:g}, {f.dy2:g})"
            return s
        d = f.model_dump()
        d.pop("op")
        return ", ".join(f"{k}={v:g}" if isinstance(v, (int, float)) else f"{k}={v}" for k, v in d.items())

    def feature_tree_features(self, p, feats) -> list[FeatureNode]:
        nodes = []
        if p["base_shape"] not in BASE_OPS:
            base = {"box": f"{p['length']:g} × {p['width']:g} × {p['height']:g} mm",
                    "cylinder": f"Ø{p['diameter']:g} × {p['height']:g} mm",
                    "tube": f"Ø{p['diameter']:g}/Ø{p['inner_diameter']:g} × {p['height']:g} mm"}[p["base_shape"]]
            nodes.append(FeatureNode(f"Base {p['base_shape']}", "extrude", base,
                                     ["base_shape", "length", "width", "height", "diameter", "inner_diameter"]))
        for i, f in enumerate(feats, 1):
            ntype = {"linear_pattern": "linear pattern", "threaded_hole": "tapped hole",
                     **({f.op: f"{f.op}-{f.mode}"} if f.op in BASE_OPS else {})}
            nodes.append(FeatureNode(self.node_name(i, f), ntype.get(f.op) or f.op, self._detail(f)))
        return nodes

    def checks(self, p):
        h = p["height"]
        out = []
        if p["base_shape"] not in BASE_OPS:
            out.append(Check("height", "Base thickness", "pass" if h >= 1.2 else "warn", f"{h:.2f} mm", "h", "geometric",
                             plain_thickness("The base", h, 1.2)))
        if p["base_shape"] == "tube":
            w = (p["diameter"] - p["inner_diameter"]) / 2
            out.append(Check("tube", "Tube wall", "pass" if w >= 1.6 else "warn" if w >= 1.2 else "fail",
                             f"{w:.2f} mm", "(D − d)/2", "geometric", plain_thickness("The tube's wall", w, 1.6, 1.2)))
        return out

    def checks_features(self, p, feats) -> list[Check]:
        out: list[Check] = []
        for i, f in enumerate(feats, 1):
            if f.op == "shell":
                t = f.thickness
                out.append(Check(f"shell_{i}", f"Shell wall (feature {i})",
                                 "pass" if t >= 1.2 else "warn" if t >= 0.8 else "fail",
                                 (f"{t:.2f} mm wall set in each defining loft section; between sections and "
                                  "normal to a taper the wall differs — trust the measured wall. "
                                  if p["base_shape"] == "loft" else "")
                                 + f"{t:.2f} mm nominal wall, "
                                 + {"none": "closed (internal void — needs a drain hole for resin/powder processes)",
                                    "both": "both end faces open"}.get(f.open, f"{f.open} face open"),
                                 "t_shell", "geometric", plain_thickness("The shell's wall", t, 1.2, 0.8)))
            if f.op == "linear_pattern":
                tgt = feats[f.target - 1]
                web = min(_web(tgt, vx, vy) for vx, vy, n in ((f.dx, f.dy, f.count), (f.dx2, f.dy2, f.count2))
                          if n > 1)
                d = tgt.diameter if tgt.op == "hole" else 1.2
                out.append(Check(f"pattern_{i}", f"Web between pattern instances (feature {i})",
                                 "pass" if web >= d else "warn" if web >= 0.8 else "fail",
                                 f"{web:.2f} mm between neighbouring {tgt.op}s"
                                 + (" (rule of thumb: ≥ 1 × hole Ø)" if tgt.op == "hole" else ""),
                                 "w = |Δ| − size", "rule",
                                 f"{web:.2f} mm of material is left between neighbouring {tgt.op}s"
                                 + (f"; the rule of thumb is one hole diameter, {d:g} mm, or more." if tgt.op == "hole" else ".")))
            if f.op == "threaded_hole":
                t = iso(f.size)
                c = tap_clearance(f)
                out.append(Check(f"thread_{i}", f"Tapped hole {f.size.upper()} (feature {i})",
                                 "pass" if t["P"] >= 1.0 else "warn" if t["P"] >= 0.7 else "fail",
                                 f"{f.size.upper()}×{t['P']:g}, radial clearance {c:g} mm"
                                 + (f" (capped from {f.clearance:g})" if c < f.clearance else "")
                                 + ". FDM threads finer than ~1 mm pitch print poorly — for these use a "
                                   "heat-set insert or tap the hole after printing.",
                                 "P ≥ 1 mm for printed threads", "rule",
                                 (f"{f.size.upper()} has a {t['P']:g} mm pitch; threads of 1 mm pitch or more print well." if t["P"] >= 1.0 else
                                  f"{f.size.upper()} has a {t['P']:g} mm pitch, finer than the 1 mm that prints well. "
                                  "Use a heat-set insert or tap the hole after printing.")))
            if f.op == "revolve" and f.angle < 360:
                out.append(Check(f"revolve_{i}", f"Partial revolve (feature {i})", "info",
                                 f"{f.angle:g}° sweep starting on the +X side of the axis.", "", "rule"))
        return out
