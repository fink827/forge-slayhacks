"""Run from backend with ID... and optionally --ends for independent size extremes."""
import argparse
import sys
from unittest.mock import patch

sys.path.insert(0, ".")
from forge import engine, everyday


def readings(spec):
    original = engine.wall_thickness
    for overrides in ({}, {"seed": 1}, {"seed": 2}, {"seed": 3}, {"samples": 4000}):
        def measure(*args, **kwargs):
            return original(*args, **{**kwargs, **overrides})

        with patch.object(engine, "wall_thickness", measure):
            analysis = engine.build_design(spec)["analysis"]
        check = next(c for c in analysis["checks"] if c["id"] == "wall_raycast")
        yield f"{check['status']} {analysis['wall_thickness']['min']:.3f}"


def cases(recipe, ends):
    yield "default", recipe.defaults()
    if ends:
        for size in recipe.sizes:
            for value in (size.lo, size.hi):
                yield f"{size.name}={value}", {**recipe.defaults(), size.name: value}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--ends", action="store_true")
    args = parser.parse_args()
    for key in args.ids:
        recipe = everyday.RECIPES[key]
        for label, params in cases(recipe, args.ends):
            _, spec = everyday._spec(recipe, params, "pla")
            print(key, label, " | ".join(readings(spec)), flush=True)
