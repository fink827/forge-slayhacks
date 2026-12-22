from forge.ai import RuleInterpreter
R=RuleInterpreter()
cur=None
def run(msg):
    global cur
    r=R.interpret(msg,cur,[])
    print(f"\n> {msg}\n  [{r.action.action}/{r.action.template}] {r.action.explanation}")
    if r.action.assumptions: print("  assumptions:", r.action.assumptions)
    if r.errors: print("  ERRORS:", r.errors)
    if r.spec: cur=r.spec
seq=["Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
"Make the wheel 20% wider.","Add traction grooves","Change the shaft hole to 6 mm.","Add six evenly spaced mounting holes.","Round the outer edges.","Add a 2 mm chamfer.","make it out of PETG","print it without supports","add lightening holes","remove the traction grooves"]
for s in seq: run(s)
print("\n\n=== bracket"); cur=None
for s in ["Create an L-shaped mounting bracket 40 mm by 50 mm, 30 mm wide and 4 mm thick with two M4 holes on each leg and a gusset.","Make the bracket thicker.","make it 6 mm thick","add slotted holes"]: run(s)
cur=None
for s in ["Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, four M3 screw bosses, a lid and ventilation slots.","add a usb port","make it 10 mm taller"]: run(s)
cur=None
for s in ["Generate a module 1.5 spur gear with 24 teeth, 8 mm face width and a 5 mm D-shaft bore.","use 30 teeth","add a hub"]: run(s)
cur=None
for s in ["Design a rigid shaft coupler from a 5 mm motor shaft to an 8 mm lead screw, 25 mm long with M3 set screws.","add a clamp slot"]: run(s)
cur=None
for s in ["Make a 100 x 60 x 4 mm mounting plate with M3 corner holes and a NEMA 17 bolt pattern.","add countersinks","make it 6 mm thick"]: run(s)
cur=None
for s in ["A 50 mm cube with a 10 mm through hole and 3 mm fillets on the vertical edges.", "design a spaceship", "make it better"]: run(s)
