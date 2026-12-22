// A motor that nothing holds: no mate of the machine places it on another part, so it would turn itself as much as what it drives.
// FORGE fails no check for it; the page says so in plain words, with a request FORGE's own model is taught to answer with a motor
// screwed down (the turntable and motor-stand lessons of backend/forge/ownmodel/daily.py; backend/tests/test_systems_kind.py reads
// both sentences as those designs). Ordinary code, no model.
import type { SysSpec } from "./systems";

type Mate = { a: string; b: string };
const partOf = (end: string) => end.split(".")[0];

/** null: every motor is held. `ask`: a request to start again from, or null when FORGE has none it can stand behind. */
export function looseMotor(spec: SysSpec, isMotor: (hardware: string) => boolean): { ask: string | null } | null {
  const mates = (spec.mates ?? []) as Mate[];
  const motor = spec.parts.find((p) => p.hardware && isMotor(p.hardware)
    && mates.some((m) => partOf(m.a) === p.id) && !mates.some((m) => partOf(m.b) === p.id));
  if (!motor) return null;
  const on = mates.filter((m) => m.a === `${motor.id}.shaft`).map((m) => spec.parts.find((p) => p.id === partOf(m.b))).find(Boolean);
  const d = typeof on?.params?.diameter === "number" ? Math.round(on.params.diameter) : null;
  if (on?.template === "wheel") return { ask: `A motor with a wheel on a stand${d ? `, the wheel ${d} mm across` : ""}.` };
  if (on?.template === "custom" && on.params?.base_shape === "cylinder") return { ask: `A motorized turntable${d ? ` with a ${d} mm disc` : ""}.` };
  return { ask: null };
}
