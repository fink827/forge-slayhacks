import time
from forge.templates import TEMPLATES
cases = {
 "bracket":[{}, {"gusset":True,"slotted_holes":True,"edge_chamfer":1}, {"base_holes":3,"upright_holes":1,"bend_radius":0,"edge_fillet":0}],
 "enclosure":[{}, {"vent_slots":8,"cable_hole_diameter":8,"edge_fillet":1}, {"lid":False,"bosses":False,"corner_radius":0}],
 "spur_gear":[{}, {"teeth":60,"module":1,"hub_diameter":20,"lightening_holes":5,"lightening_hole_diameter":8,"chamfer":0.5}, {"teeth":12,"bore_type":"d_shaft","bore_diameter":3}],
 "shaft_coupler":[{}, {"set_screws":2,"clamp_slot":True}, {"bore_a_type":"hex","bore_a_diameter":6}],
 "mounting_plate":[{}, {"pattern":"grid","center_hole_diameter":22,"countersink":True,"edge_chamfer":1}, {"pattern":"circular","circle_count":8}],
 "custom":[{}, {"base_shape":"cylinder"}, {"base_shape":"tube"}],
}
feats=[{"op":"hole","diameter":10},{"op":"circular_holes","count":4,"pcd":30,"diameter":3},{"op":"fillet","edges":"vertical","size":2}]
for tid, vs in cases.items():
    t=TEMPLATES[tid]
    for v in vs:
        p,err=t.resolve(v)
        s=time.time()
        try:
            if tid=="custom":
                f,fe=t.parse_features(feats if v.get("base_shape")!="tube" else [{"op":"boss","diameter":5,"height":3,"x":15}])
                err+=fe+t.validate_features(p,f); comps=t.build_features(p,f)
            else: comps=t.build(p)
            for c in comps:
                bb=c.shape.BoundingBox()
                print(tid, v, err, c.name, round(c.shape.Volume(),1), c.shape.isValid(), len(c.shape.Solids()), f"bb=({bb.xmin:.1f},{bb.ymin:.1f},{bb.zmin:.1f})-({bb.xmax:.1f},{bb.ymax:.1f},{bb.zmax:.1f})", f"{time.time()-s:.2f}s")
        except Exception as e:
            print("FAIL", tid, v, err, type(e).__name__, e)
