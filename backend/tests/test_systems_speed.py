"""Regression checks and an offline comparison of uncached Systems builds."""
from collections import defaultdict
import hashlib
import json
import sys
from time import perf_counter

import cadquery as cq
import numpy as np

from forge import engine
from forge.systems import build, examples, graph, joints, view


def test_bolt_contact_outside_probe_avoids_boolean(monkeypatch):
    upper = build.Placed("upper", "made", "Upper", None, [], {})
    lower = build.Placed("lower", "made", "Lower", None, [], {})
    shape = cq.Workplane("XY").box(2, 2, 2).val()
    upper.world = [build.Component("upper", shape)]
    lower.world = [build.Component("lower", shape.translate((0, 0, -2)))]
    probe = shape.translate((10, 0, 0))

    def unexpected_intersection(*args, **kwargs):
        raise AssertionError("a separated probe cannot clip any material")

    monkeypatch.setattr(cq.Shape, "intersect", unexpected_intersection)
    assert joints._rests(upper, lower, np.array([0.0, 0.0, 1.0]), probe) == 0.0


def _digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _solid(shape):
    bb = engine.exact_bbox(shape)
    return [shape.isValid(), len(shape.Faces()), len(shape.Edges()), len(shape.Vertices()),
            shape.Volume(), shape.Center().toTuple(),
            [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax]]


CASES = (
    (examples.gripper, None),
    (examples.gear_reduction, None),
    (examples.robot_chassis, None),
    (examples.gripper, ("gear_a", "teeth", 30)),
    (examples.gripper, ("finger_a", "height", 8)),
    (examples.gripper, ("finger_a", "width", 40)),
    (examples.gripper, ("duty", "open_deg", 40)),
    (examples.gripper, ("duty", "payload_kg", 1)),
    (examples.gear_reduction, ("gear", "teeth", 47)),
    (examples.gear_reduction, ("pinion", "module", 1.25)),
    (examples.gear_reduction, ("duty", "load_torque_ncm", 100)),
    (examples.robot_chassis, ("deck", "thickness", 4)),
    (examples.robot_chassis, ("deck", "width", 84)),
)


def compare():
    for example, edit in CASES:
        if edit:
            part, param, value = edit
            change = graph.apply_change(example(), [{"part": part, "param": param, "value": value}],
                                        build.check_for_change)
            built = change.result
            edit_result = [change.ok, change.spec, change.changed, change.errors]
        else:
            built = build.assemble(example())
            edit_result = None
        solids = {pid: [[_solid(s) for s in c.shape.Solids()]
                        for c in p.components + p.world] for pid, p in built.parts.items()}
        clashes = [[_solid(s) for s in c["_shape"].Solids()] for c in built.interference["clashes"]]
        validation = [edit_result, built.summary()]
        print(example.__name__, edit, [c["id"] for c in built.checks if c["status"] == "fail"],
              _digest(validation), _digest([solids, clashes]), flush=True)


def profile():
    steps = {
        build.resolve: "Resolve",
        build._build_part: "Build parts",
        joints.plan: "Plan joints",
        build.asm.verify_mates: "Measure mates",
        build.asm.interference: "Check closed interference",
        joints.recheck: "Recheck bolt stacks and contact",
        build.retention.press: "Check set-screw tips",
        build.validate.run: "Validate duty",
        build.retention.check: "Check axial retention",
        view.view: "Tessellate and prepare view",
    }
    by_code = {fn.__code__: label for fn, label in steps.items()}
    for example in (examples.gripper, examples.gear_reduction):
        started, elapsed = {}, defaultdict(float)

        def record(frame, event, arg):
            label = by_code.get(frame.f_code)
            # Motion interference is already included in duty validation.
            if frame.f_code is build.asm.interference.__code__ and frame.f_back.f_code is not build.assemble.__code__:
                return
            if label and event == "call":
                started[frame] = perf_counter()
            elif label and event == "return":
                elapsed[label] += perf_counter() - started.pop(frame)

        start = perf_counter()
        sys.setprofile(record)
        try:
            result = view.build_view(example())
        finally:
            sys.setprofile(None)
        total = perf_counter() - start
        print(example.__name__, {label: round(elapsed[label], 3) for label in steps.values()},
              "Other", round(total - sum(elapsed.values()), 3), "Total", round(total, 3),
              "View", _digest(result), flush=True)


if __name__ == "__main__":
    {"compare": compare, "profile": profile}[sys.argv[1]]()
