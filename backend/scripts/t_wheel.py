import time
from forge.templates.wheel import WheelTemplate
t=WheelTemplate()
for vals in [{}, {"traction_grooves":24,"width":18}, {"edge_fillet":1.0,"mounting_holes":6,"lightening_holes":5,"include_tire":True,"traction_grooves":30}, {"tire_groove":False,"edge_chamfer":1,"bore_type":"hex","bore_diameter":6,"traction_grooves":20},{"bore_type":"double_d","bore_diameter":5.4,"flat_depth":0.85}]:
    p,err=t.resolve(vals); print(err)
    s=time.time(); comps=t.build(p)
    for c in comps: print(c.name, round(c.shape.Volume(),1), c.shape.isValid(), len(c.shape.Solids()), f"{time.time()-s:.2f}s")
