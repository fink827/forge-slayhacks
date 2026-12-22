/** "Drive it": the Arduino program that runs a machine's motors, as backend/forge/systems/drive.py writes it (ordinary
 *  code, no model). Nothing is worked out here: the page shows what came back. */
import { call, type SysSpec } from "./systems";

export interface DriveWire {
  motor: string; model: string; step: number; dir: number; en: number;
  /** clockwise or counter-clockwise, seen from the end of the shaft: what `turns_column` says it is for. */
  turns: string;
  full_steps: number; steps_per_turn: number;
  /** FORGE's library gives no step angle for this motor: the steps are a number to check. */
  assumed_steps: boolean;
}
/** One line of the program's setup() at work: a move (each motor's steps, signed, and the ramp) or a wait. */
export interface DriveMove { line: string; at: number; s: number; steps: number[] | null; rate?: number; accel?: number }
/** What the program does as numbers, for the preview on the 3D machine. */
export interface DrivePlay {
  moves: DriveMove[]; total_s: number; motors: string[];
  /** Solids that turn: about `axis` through `origin`, by `per_step` degrees for each step of motor `motor`. */
  groups: { components: string[]; part: string; origin: [number, number, number]; axis: [number, number, number]; motor: number; per_step: number }[];
  /** A base on wheels: how far each motor's wheel goes for a step (forward is positive), and on which side it is. */
  ground: { ahead: [number, number, number]; up: [number, number, number]; pivot: [number, number, number];
    track_mm: number; side: number[]; mm_per_step: number[] } | null;
  /** A base given a path: where each leg leaves it, mm ahead and to the left of its start, and its heading (degrees). */
  path: { ahead: number; left: number; heading: number }[] | null;
  /** The object a gripper closes on. */
  object: { center: [number, number, number]; axes: [number, number, number][]; size: [number, number, number]; width_mm: number } | null;
}
/** A leg of a path: a point to drive to (whole mm ahead and left of the start), or a turn and a distance (positive: left). */
export type DriveLeg = { ahead: number; left: number } | { turn: number; forward: number };
/** How a leg went into the program; `off_mm`: how far from the pointed point the whole steps leave the base. */
export interface DriveLegDone { turn: number; forward: number; end: { ahead: number; left: number; heading: number }; off_mm: number | null }
export const PATH_LEGS = 12;

export interface DriveProgram {
  play: DrivePlay;
  /** The legs of the path this program drives; none in the standard program. */
  path?: DriveLegDone[];
  file: string; code: string; wiring: DriveWire[]; wiring_md: string; turns_column: string; microsteps: number;
  facts: { label: string; value: string; note?: string }[];
  does: string[]; calls: string[]; warnings: string[]; left_out: string[]; safety: string[]; untested: string;
}
export type DriveAnswer = { drive: DriveProgram; reason: null } | { drive: null; reason: string };

const kept = new Map<string, Promise<DriveAnswer>>();
const paths = new Map<string, DriveLeg[]>();

/** The path pointed out for this machine, kept while the page is open. */
export const heldPath = (spec: SysSpec): DriveLeg[] => paths.get(JSON.stringify(spec)) ?? [];
export function holdPath(spec: SysSpec, legs: DriveLeg[]) {
  if (legs.length) paths.set(JSON.stringify(spec), legs);
  else paths.delete(JSON.stringify(spec));
}

/** The program for this machine, or with legs for that path; the last few asked for are kept, so opening the box again is at once. */
export function driveOf(spec: SysSpec, legs: DriveLeg[] = []): Promise<DriveAnswer> {
  const key = JSON.stringify([spec, legs]);
  let p = kept.get(key);
  if (!p) {
    p = call<DriveAnswer>("/drive", legs.length ? { spec, path: legs } : { spec });
    kept.set(key, p);
    p.catch(() => kept.delete(key));
    if (kept.size > 8) kept.delete(kept.keys().next().value as string);
  }
  return p;
}
