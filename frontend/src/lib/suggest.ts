// The requests offered as buttons under a part's conversation. No imports that need a browser: a test calls it directly.
type Params = Record<string, unknown>;
/** A request, and when it would change nothing (the part is like that already, or its size does not apply). */
type Chip = string | [text: string, done: (p: Params) => boolean, instead?: string];

const is = (name: string, value: string | number | boolean) => (p: Params) =>
  typeof value === "number" ? Math.abs(Number(p[name]) - value) < 1e-6 : p[name] === value;
const some = (name: string) => (p: Params) => Number(p[name]) > 0;
const ratio = (big: string, small: string, r: number) => (p: Params) => Math.abs(Number(p[big]) / Number(p[small]) - r) < 1e-6;

const SUGGEST: Record<string, Chip[]> = {
  wheel: ["Make the wheel 20% wider", ["Add traction grooves", some("traction_grooves")], ["Change the shaft hole to 6 mm", is("bore_diameter", 6)],
    ["Add six evenly spaced mounting holes", is("mounting_holes", 6)], ["Round the outer edges", some("edge_fillet")], "Print it without supports"],
  bracket: ["Will it hold 5 kg on the shelf?", "Make it as light as possible for 5 kg", "Make the bracket thicker", ["Add a gusset", is("gusset", true)],
    ["Use M5 holes", is("hole_diameter", 5.5)], ["Add slotted holes", is("slotted_holes", true)]],
  enclosure: [["Add ventilation slots", some("vent_slots")], ["Add a USB port", some("cable_hole_diameter")], "Make it 10 mm taller", ["Use 2.5 mm walls", is("wall", 2.5)]],
  spur_gear: [["Make it helical", some("helix_angle")], ["Use 32 teeth", is("teeth", 32)], ["Add a hub", some("hub_diameter")], ["Make it module 2", is("module", 2)],
    ["Add lightening holes", some("lightening_holes")]],
  shaft_coupler: [["Add a clamp slot", is("clamp_slot", true)], ["Use two set screws per side", is("set_screws", 2)], ["Make it 30 mm long", is("length", 30)]],
  mounting_plate: ["Will it take 200 N?", ["Add countersinks", is("countersink", true)], ["Make it 6 mm thick", is("thickness", 6)],
    ["Add a NEMA 17 pattern", (p) => p.pattern === "grid" && Number(p.grid_spacing_x) === 31 && Number(p.grid_spacing_y) === 31]],
  gear_pair: [["Make it a 4:1 ratio", ratio("gear_teeth", "pinion_teeth", 4)], ["Use a 20° helix", is("helix_angle", 20)], ["Use module 2", is("module", 2)],
    ["Remove the base plate", is("base_plate", false)]],
  timing_pulley: [["Use 36 teeth", is("teeth", 36)], ["Use an HTD 3M belt", is("profile", "htd3m")], ["Use a 15 mm belt", is("belt_width", 15)],
    ["Change the bore to 6.35 mm", is("bore_diameter", 6.35)]],
  belt_drive: [["Make it a 3:1 ratio", ratio("driven_teeth", "driver_teeth", 3)], ["Use a 15 mm belt", is("belt_width", 15)], ["Put it on a base plate", is("base_plate", true)],
    ["Use HTD 3M pulleys", is("profile", "htd3m")]],
  bearing_housing: [["Make it a pillow block", is("style", "pillow_block")], ["Use a 6001 bearing", is("bearing", "6001")], "Thicker walls", "Will it hold 300 N?"],
  threaded_fastener: [["Make it M6", is("size", "m6")], ["Make it a nut", is("kind", "hex_nut")],
    ["Make it 40 mm long", (p) => p.kind === "hex_nut" || is("length", 40)(p)], ["Use nominal size, no clearance", is("clearance", 0)]],
  custom: ["Add a 2 mm chamfer", ["Make it 30 mm tall", is("height", 30)], "Add an M5 tapped hole", "Will it hold 10 kg?"],
  motor_mount: [["Use a 6 mm plate", is("plate_thickness", 6)], ["Remove the gussets", is("gussets", false)], ["Make the shaft 100 mm long", is("shaft_length", 100)],
    ["Use a 5 mm shaft", is("shaft_diameter", 5)]],
  sheet_metal_bracket: [["Make it a U-channel", is("form", "u_channel"), "Make it a Z-bracket"], ["Make it 1.5 mm thick", is("thickness", 1.5)], ["Make it 80 mm wide", is("width", 80)]],
  snap_fit: [["Make it 25 mm long", is("length", 25)], ["Make the hook 2 mm deep", is("undercut", 2)], "Make it thicker"],
  hinge: [["Use 7 knuckles", is("knuckles", 7)], "Make the leaves thicker", ["Make it 60 mm long", is("length", 60)], ["Use a 4 mm pin", is("pin_diameter", 4)]],
  standoff: [["Make it 20 mm long", is("length", 20)], ["Make it M4", is("size", "m4")], ["Make it round", is("shape", "round")], ["Make it a spacer", is("kind", "spacer")]],
};

/** What to say next about this part: never the size or the form it already has. */
export function suggestionsFor(template: string, params: Params): string[] {
  return (SUGGEST[template] ?? []).flatMap((c) => {
    if (typeof c === "string") return [c];
    const [text, done, instead] = c;
    return !done(params) ? [text] : instead ? [instead] : [];
  });
}
