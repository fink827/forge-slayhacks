// The page /made: machines FORGE's own model designed. backend/scripts/made_machines.py writes the data, the pictures and the solids
// from the model's recorded answers; here is only what the page says with them.
import data from "@/data/made-machines.json";
import results from "@/data/own-model-results.json";
import { release, shown, type Missed, type Results } from "./learned";
import type { Look } from "./stage";

export interface MadeMachine {
  id: string; request: string; name: string; parts: number; size_mm: number[];
  checks: Record<"pass" | "warn" | "fail" | "unknown", number>;
  /** The titles of the checks that warn. */
  warnings: string[];
  moves: "drives" | "turns" | "grips" | null;
  look: Look;
  /** Where its sentence comes from. */
  from: "practice exam" | "requests set aside";
}
export const MADE = data.machines as unknown as MadeMachine[];
export const LOOKS = Object.fromEntries(MADE.map((m) => [m.id, m.look])) as Record<string, Look>;
/** Who wrote the sentences: the practice exam's are its examiner's, the others FORGE's generator made up. */
export const EXAM = MADE.filter((m) => m.from === "practice exam").length;
export const opens = (id: string) => `/systems?made=${encodeURIComponent(id)}`;

/** Three for the front page: unlike each other, every number their sentences name is compared and met, and nothing on them is loose. */
const PICKED = ["m2100438", "m2102671", "m2103453"];
const THERE = new Set(["Two-finger gripper", "Two-wheel robot base", "Single-stage gear reduction"]);
export const FEW = PICKED.map((id) => MADE.find((m) => m.id === id)).filter((m): m is MadeMachine => !!m);

/** What its checks say, in the words of the front page's cards. A warning is named. */
export function verdict({ checks: c, warnings }: MadeMachine): string {
  const all = c.pass + c.warn + c.fail + c.unknown;
  if (c.pass === all) return `all ${all} checks pass`;
  const named = warnings.length === 1 ? `1 warns: ${warnings[0].toLowerCase()}` : warnings.length ? `${warnings.length} warn` : "";
  return [`${c.pass} of ${all} checks pass`, named, c.unknown ? `${c.unknown} without a result` : ""].filter(Boolean).join(", ");
}

/** The round of training whose answers the wall shows, from the model's name as made_machines.py wrote it ("..., round 2"). */
export const WALL_ROUND: number | null = Number(/\bround (\d+)$/.exec((data as { model?: string }).model ?? "")?.[1] ?? NaN) || null;

/** How often the model is right. The wall's machines are answers of practice, so the practice exam leads: its last round measured
 *  there (`round`), and `wall`, what the round that wrote the wall's answers got on it, when that is another round. `sealed`, once
 *  measured: what the round that sat the sealed exam got there, and `missed`, the first condition of the line it fell short of, if
 *  any: then the model is not released. */
export function score(r: Results = results as Results, made: number | null = WALL_ROUND): {
  right: number; of: number; exam: "practice"; tries: number; round?: number; wall?: { round: number; right: number };
  sealed?: { round: number | null; right: number; of: number; missed: Missed | null };
} | null {
  const measured = r.practice.rounds.filter((x) => x.round > 0 && shown(x.designs, r.practice.designs_of) !== null).sort((a, b) => a.round - b.round);
  const last = measured.at(-1), wall = measured.find((x) => x.round === made && x !== last);
  const right = shown(r.sealed.after.designs, r.sealed.designs_of), v = release(r);
  const sealed = right === null ? undefined : { round: r.sealed.round ?? null, right, of: r.sealed.designs_of, missed: v?.missed[0] ?? null };
  return last ? { right: last.designs!, of: r.practice.designs_of, exam: "practice", tries: r.tries, round: last.round,
    ...(wall && { wall: { round: wall.round, right: wall.designs! } }), ...(sealed && { sealed }) } : null;
}

/** What a request is about, and how the sentences and names of the wall speak of it. */
const ABOUT: [asked: RegExp, has: RegExp][] = [
  [/turn ?table|lazy susan|rotat|revolv|spin|carousel|merry|platter|display|record player|pottery/i, /platter|spindle|disc\b|vertical/i],
  [/\b(car|rover|vehicle|robot|buggy|truck|tank|bot|kart|drive|wheeled|roomba|vacuum|lawn|mower)s?\b/i, /robot base/i],
  [/drone|copter|quad|propell|\bfan|\bfly|plane|rocket|spaceship|\bboat|helicopter|blade/i, /four stepper motors|plate with motors|plates with motors/i],
  [/\barm\b|crane|lever|swing|wave|flipper|catapult|wiper|barrier|gate\b|hinge/i, /\barm\b|\blever/i],
  [/grip|grab|claw|pick(s|ing)? up|hand\b|tong|clamp|pinch|hold an|finger/i, /gripper/i],
  [/gear|clock|winch|hoist|torque|reduc|watch\b|mill\b|lift|elevator|pulley|belt|conveyor/i, /gear reduction|pulley|gears?\b/i],
  [/shel(f|ves)|rack|table|stand\b|tower|bridge|desk|bench|stack|tier|level|bookcase|chair|stool/i, /plates above|plates on legs|shel(f|ves)|rack/i],
  [/axle|shaft|bearing|roller|trolley|cart\b|wheelbarrow|skate/i, /shaft in bearings/i],
];
/** Machines of the wall nearest to what was asked, for a visitor whose request the model turned down. Ordinary matching of words:
 *  it may find none, and then they are three of different kinds. */
export function closest(request: string, n = 3): { found: boolean; machines: MadeMachine[] } {
  // what is named first is what is wanted: "a car driven by a clock spring" is a car
  const about = ABOUT.map(([asked, has]) => ({ at: request.search(asked), has })).filter((x) => x.at >= 0).sort((a, b) => a.at - b.at).map((x) => x.has);
  const ranked = MADE.map((m) => ({ m, hits: about.reduce((sum, has, i) => sum + (has.test(m.name) ? 3 : has.test(m.request) ? 2 : 0) / 4 ** i, 0) }))
    .filter((x) => x.hits > 0).sort((a, b) => b.hits - a.hits || a.m.request.length - b.m.request.length).map((x) => x.m);
  const out: MadeMachine[] = [];
  for (const m of [...ranked, ...MADE.filter((x) => THERE.has(x.name)), ...MADE]) if (out.length < n && !out.some((o) => o.name === m.name)) out.push(m);
  return { found: ranked.length > 0, machines: out };
}
