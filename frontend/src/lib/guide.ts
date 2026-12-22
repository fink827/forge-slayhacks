// "Build it": the machine on screen as steps for a person with a hex key (backend/forge/systems/guide.py, /api/systems/guide).
// Everything in an answer was measured on the solids there; this file carries it, and remembers in this browser where somebody is.
import { systems, type SysBomRow, type SysBuild, type SysSpec } from "./systems";

type V3 = [number, number, number];
/** One position of a part on its way in: turned about `centre` by the quaternion, then moved. */
export interface GuideKey { move: V3; turn: [number, number, number, number] }
export interface GuideScrews {
  ids: string[]; kind: "socket" | "set"; size: string; length_mm: number; name: string; key_mm: number; axis: V3;
  /** Whether a hex key gets to the heads with everything of this step in place: straight, only with the short end of an L-key, or not. */
  reach: "straight" | "short" | "blocked"; by: string[]; room_mm: number | null;
  /** How far out along the axis the screws start in the picture. */
  travel_mm: number; text: string; hints: string[];
}
export interface GuideStep {
  n: number; parts: string[]; with: string[]; here: string[]; in_hand: boolean; title: string; text: string; hints: string[];
  from: V3; side: string; way: "straight" | "turned" | "none"; path: { centre: V3; keys: GuideKey[] }; screws: GuideScrews[];
}
export interface Guide {
  found: boolean; why: string | null; steps: GuideStep[]; looks: Record<string, string>; ground: string; limits: string;
  tools?: string[]; moved?: string[];
  reach?: { screws: number; straight: number; short: number; blocked: number };
  ways?: { straight: number; turned: number; none: number };
}

export const isScrew = (id: string) => id.startsWith("screw_");

/** A short key for a machine: the same spec gives the same key, so ticks and step come back after a reload. */
export function specKey(spec: SysSpec): string {
  const s = JSON.stringify(spec);
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677);
  }
  return (a >>> 0).toString(36) + (b >>> 0).toString(36);
}

const asked = new Map<string, Promise<Guide>>();
/** The guide of a machine, asked for once. A failure is not kept. */
export function guideOf(spec: SysSpec): Promise<Guide> {
  const key = specKey(spec);
  let p = asked.get(key);
  if (!p) {
    p = systems.guide(spec);
    asked.set(key, p);
    p.catch(() => asked.delete(key));
    if (asked.size > 4) asked.delete(asked.keys().next().value as string);
  }
  return p;
}

// ---- what this browser remembers. Storage can be full or switched off: the guide then works without it.
const AT = "forge.guide.at.", SPEC = "forge.guide.spec.", KEEP = 12;
export interface Progress { step: number; ticks: string[] }

function read<T>(key: string): T | null {
  try { return JSON.parse(localStorage.getItem(key) ?? "null") as T | null; } catch { return null; }
}
function write(prefix: string, key: string, value: object) {
  try {
    localStorage.setItem(prefix + key, JSON.stringify({ ...value, when: Date.now() }));
    const all = Object.keys(localStorage).filter((k) => k.startsWith(prefix))
      .sort((a, b) => (read<{ when?: number }>(b)?.when ?? 0) - (read<{ when?: number }>(a)?.when ?? 0));
    for (const old of all.slice(KEEP)) localStorage.removeItem(old);
  } catch { /* not remembered */ }
}
export function progressOf(key: string): Progress {
  const p = read<Progress>(AT + key);
  return { step: Number.isInteger(p?.step) ? Math.max(0, p!.step) : 0, ticks: Array.isArray(p?.ticks) ? p!.ticks.filter((t) => typeof t === "string") : [] };
}
export const keepProgress = (key: string, p: Progress) => write(AT, key, p);
/** A machine that exists only on this page is kept, so a reload at the workbench opens the same guide. */
export function keepSpec(spec: SysSpec): string { const key = specKey(spec); write(SPEC, key, { spec }); return key; }
export const keptSpec = (key: string) => read<{ spec?: SysSpec }>(SPEC + key)?.spec ?? null;

// ---- the parts as a person lays them out
export interface LayRow { key: string; row: SysBomRow; what: "make" | "buy" | "screw" }
export function layOut(build: SysBuild): LayRow[] {
  return build.bom.map((row) => ({
    key: `${row.part}|${row.ids[0]}`, row,
    what: row.ids.some(isScrew) ? "screw" : row.process === "Purchased" ? "buy" : "make",
  }));
}

/** The parts a step needs in the hand: its own, and the ones it starts from that no step before has touched. */
export function pickUp(steps: GuideStep[], i: number): string[] {
  const seen = new Set(steps.slice(0, i).flatMap((s) => [...s.here, ...s.parts]));
  const s = steps[i];
  return [...s.here.filter((id) => !isScrew(id) && !seen.has(id)), ...s.parts];
}
