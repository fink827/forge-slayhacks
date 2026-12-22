"""Minimal DXF (AutoCAD R12 ASCII) writer and reader for 2D cut patterns.

Only what a laser or waterjet shop needs: LINE, CIRCLE and ARC entities on named layers, in
millimetres. R12 is the oldest and most widely read flavour; every CAM package opens it.
`read` parses the same subset back, which is how exports are verified (and tested) without
trusting the writer.
"""
from __future__ import annotations

import math

LAYERS = {"CUT": 7, "BEND": 1, "NOTE": 3}  # layer → AutoCAD colour index (white, red, green)


def _f(v: float) -> str:
    return f"{v:.6f}"


def write(entities: list[dict]) -> str:
    """entities: {type: line, a: (x, y), b: (x, y), layer} | {type: circle, c: (x, y), r, layer}
    | {type: arc, c, r, start_deg, end_deg, layer} (counter-clockwise from start to end)."""
    used = sorted({e.get("layer", "CUT") for e in entities} | {"0"})
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "0", "ENDSEC",
           "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(used))]
    for name in used:
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(LAYERS.get(name, 7)), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for e in entities:
        layer = e.get("layer", "CUT")
        if e["type"] == "line":
            out += ["0", "LINE", "8", layer, "10", _f(e["a"][0]), "20", _f(e["a"][1]), "30", "0.0",
                    "11", _f(e["b"][0]), "21", _f(e["b"][1]), "31", "0.0"]
        elif e["type"] == "circle":
            out += ["0", "CIRCLE", "8", layer, "10", _f(e["c"][0]), "20", _f(e["c"][1]), "30", "0.0", "40", _f(e["r"])]
        elif e["type"] == "arc":
            out += ["0", "ARC", "8", layer, "10", _f(e["c"][0]), "20", _f(e["c"][1]), "30", "0.0", "40", _f(e["r"]),
                    "50", _f(e["start_deg"]), "51", _f(e["end_deg"])]
        else:
            raise ValueError(f"Unsupported DXF entity '{e['type']}'")
    out += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(out) + "\n"


def read(text: str) -> list[dict]:
    """Parse the LINE, CIRCLE and ARC entities of an ASCII DXF back into `write`'s form."""
    lines = [ln.strip() for ln in text.splitlines()]
    pairs = [(int(lines[i]), lines[i + 1]) for i in range(0, len(lines) - 1, 2)]
    ents, cur, inside = [], None, False
    for code, val in pairs:
        if code == 2 and val == "ENTITIES":
            inside = True
            continue
        if not inside:
            continue
        if code == 0:
            if cur is not None:
                ents.append(cur)
            cur = {"_t": val} if val in ("LINE", "CIRCLE", "ARC") else None
            if val == "ENDSEC":
                break
        elif cur is not None:
            cur[code] = val
    out = []
    for e in ents:
        g = lambda k: float(e[k])  # noqa: E731
        layer = e.get(8, "0")
        if e["_t"] == "LINE":
            out.append({"type": "line", "a": (g(10), g(20)), "b": (g(11), g(21)), "layer": layer})
        elif e["_t"] == "CIRCLE":
            out.append({"type": "circle", "c": (g(10), g(20)), "r": g(40), "layer": layer})
        else:
            out.append({"type": "arc", "c": (g(10), g(20)), "r": g(40), "start_deg": g(50), "end_deg": g(51), "layer": layer})
    return out


def summary(entities: list[dict]) -> dict:
    """Bounding box of the CUT layer, the cut length, hole count and the bend-line positions."""
    xs, ys, cut = [], [], 0.0
    holes = 0
    bends = []
    for e in entities:
        layer = e.get("layer", "CUT")
        if e["type"] == "line":
            if layer == "BEND":
                bends.append(e)
                continue
            if layer != "CUT":
                continue
            xs += [e["a"][0], e["b"][0]]
            ys += [e["a"][1], e["b"][1]]
            cut += math.dist(e["a"], e["b"])
        elif e["type"] == "circle" and layer == "CUT":
            holes += 1
            cut += 2 * math.pi * e["r"]
        elif e["type"] == "arc" and layer == "CUT":
            sweep = (e["end_deg"] - e["start_deg"]) % 360 or 360
            cut += math.radians(sweep) * e["r"]
            xs += [e["c"][0] - e["r"], e["c"][0] + e["r"]]
            ys += [e["c"][1] - e["r"], e["c"][1] + e["r"]]
    return {"width": (max(xs) - min(xs)) if xs else 0.0, "height": (max(ys) - min(ys)) if ys else 0.0,
            "cut_length": cut, "holes": holes, "bend_lines": len(bends),
            "bend_x": sorted({round(b["a"][0], 6) for b in bends if abs(b["a"][0] - b["b"][0]) < 1e-9})}
