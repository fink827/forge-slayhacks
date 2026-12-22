import time, json
from forge.engine import build_design, export_bytes, drawing_views
from forge.spec import default_spec
for tid in ["wheel","bracket","enclosure","spur_gear","shaft_coupler","mounting_plate","custom"]:
    s=default_spec(tid)
    if tid=="wheel": s["params"].update(traction_grooves=24, include_tire=True)
    t=time.time(); r=build_design(s); dt=time.time()-t
    a=r["analysis"]
    payload=len(json.dumps(r))
    print(f"== {tid}: {dt:.2f}s timing={r['timing_ms']} payload={payload/1e3:.0f}kB tris={[c['mesh']['triangle_count'] for c in r['components']]}")
    print("  vol",round(a["totals"]["volume_mm3"]), "mass",round(a["totals"]["mass_g"],2), "size",[round(x,2) for x in a["totals"]["bbox_size"]], "meshErr%",[round(c["mesh_volume_error_pct"],4) for c in a["components"]])
    print("  wall", a["wall_thickness"] and {k:v for k,v in a["wall_thickness"].items() if k!="thin_points"}, "minhole",a["min_cylinder_diameter"])
    print("  orient", a["orientations"][0]["orientation"], round(a["orientations"][0]["overhang_area"]))
    for c in a["checks"]: print("   ",c["status"],c["title"],"|",c["detail"][:90])
    for fmt in ["stl","step","3mf"]:
        t=time.time(); b,rep=export_bytes(s,fmt); print("  export",fmt,len(b),{k:v for k,v in rep.items() if k not in("entries",)}, f"{time.time()-t:.2f}s")
t=time.time(); d=drawing_views(default_spec("wheel")); print("drawings", {k:(len(v["visible"]),len(v["hidden"])) for k,v in d.items()}, f"{time.time()-t:.2f}s")
