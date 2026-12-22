"""ends_all.py SHARD NSHARDS: every everyday object, each of its sizes at its smallest and largest (the rest at default):
one valid solid standing on the bed, no failing check, watertight STL; walls under 0.8 mm reported"""
import sys
sys.path.insert(0, ".")
from forge import ai, everyday as E
from forge.engine import build_design, build_components, export_bytes
assert ai.RuleInterpreter  # importing ai loads every everyday module
k, n = int(sys.argv[1]), int(sys.argv[2])
ids = sorted(E.RECIPES)[k::n]
print(len(ids), "objects", flush=True)
for i in ids:
    r = E.RECIPES[i]
    for s in r.sizes:
        for end in (("default",) if s is r.sizes[0] else ()) + ("lo", "hi"):
            p = dict(r.defaults()); p[s.name] = p[s.name] if end == "default" else getattr(s, end)
            try:
                _, spec = E._spec(r, p, "pla")
                an = build_design(spec)["analysis"]
                bad = {c["id"]: c["status"] for c in an["checks"] if c["status"] == "fail"}
                w = an.get("wall_thickness") or {}
                shape = build_components(spec)[1][0].shape
                ok = shape.isValid() and len(shape.Solids()) == 1
                rep = export_bytes(spec, "stl")[1]
                warn = {c["id"] for c in an["checks"] if c["status"] == "warn"} & {"wall_raycast"}
                if bad or warn or not ok or not rep.get("watertight") or (w and w["min"] < .8):
                    print("ISSUE", i, s.name, end, p[s.name], "fail" if bad else "", bad, "valid" if ok else "INVALID",
                          "watertight" if rep.get("watertight") else "NOT-WATERTIGHT", "min", round(w.get("min", 0), 2), "p05", round(w.get("p05", 0), 2), flush=True)
            except Exception as e:
                print("ERROR", i, s.name, end, repr(e)[:200], flush=True)
print("end", flush=True)
