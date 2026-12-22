// The page /how-it-learned: its examples (backend/scripts/ownmodel_story.py makes them), the solids it shows, and the scores.
import type { SysBuild } from "./systems";

export interface Example {
  id: string; title: string; request: string; shorthand: string; kept: boolean; declined: boolean;
  /** Where the request states a number or a name FORGE measures: [start, end]. */
  numbers?: number[][];
  size_mm?: number[];
  parts?: { id: string; label: string }[];
  measured?: { what: string; asked: string; found: string; how: string }[];
  checks?: { id: string; title: string; status: string; plain: string }[];
  /** The failed checks, in FORGE's words. */
  why?: { check: string; detail: string }[];
  focus?: string[];
}

// ---------------------------------------------------------------- the scores (src/data/own-model-results.json)
/** Requests passed, of the exam's total. null: not measured yet. */
export interface Score { designs: number | null; declines: number | null }
export interface Round extends Score {
  /** 0 is the same model before training. */
  round: number;
  /** Request and answer pairs this round was trained on, and how many of them the model wrote itself. */
  lessons: number | null; own_lessons: number | null;
  /** Changes to a machine made right, of `changes_of`: null where the round did not sit that part. */
  changes?: number | null;
  /** Requests right on the model's first answer, of `first_try_of` (machines and refusals together). */
  first_try?: number | null;
  /** The round's first measurement, with the exam's older code, where it was measured again with the code of the last round. */
  earlier?: Score;
  /** One of several versions of the round, picked on lessons set aside from training before any of them sat this exam. */
  picked?: boolean;
}
export interface Results {
  measured_on: string | null;
  model: { name: string; size: string | null; licence: string };
  /** Answers the model may give per request, with FORGE's checks in between. */
  tries: number;
  practice: { designs_of: number; declines_of: number; changes_of?: number; first_try_of?: number; copy_rule: Score; rounds: Round[] };
  /** `round`: the round of training that sat it; `measured_on`: the day it was taken. */
  sealed: { measured_on?: string | null; round?: number | null; designs_of: number; declines_of: number; copy_rule: Score; before: Score; after: Score };
}
/** A score that can be shown: a whole number from 0 to the total. Anything else counts as not measured. */
export const shown = (n: number | null | undefined, of: number): number | null =>
  typeof n === "number" && Number.isInteger(n) && n >= 0 && n <= of ? n : null;

/** What the model must reach on the sealed exam to be released, fixed on 2026-12-19, before any result: a percent of the machines
 *  designed right and of the impossible requests declined, and the points of designs it must gain over the same model before
 *  training. It must also design more machines right than the copying rule, and answer in under a minute on the server. */
export const BAR = { designs: 60, declines: 80, gain: 20 };

export interface Missed { what: "designs" | "declines" | "gain" | "copy"; got: number; need: number }
/** What the sealed exam says about releasing the model, from the results file and BAR alone. null: not measured yet.
 *  `missed`: each condition it fell short of; if any, the model is not released. With none missed the answer time on the server
 *  still decides, which this file does not hold, so nothing more is said. */
export function release(r: Results): { missed: Missed[] } | null {
  const s = r.sealed, d = (x: Score) => shown(x.designs, s.designs_of), after = d(s.after), declines = shown(s.after.declines, s.declines_of);
  const before = d(s.before), copy = d(s.copy_rule);
  if (after === null || declines === null || before === null || copy === null) return null;
  const pct = (n: number, of: number) => (100 * n) / of, need = (p: number, of: number) => Math.ceil((p * of) / 100 - 1e-9);
  const gain = Math.round(pct(after, s.designs_of) - pct(before, s.designs_of));
  const missed: Missed[] = [];
  if (after < need(BAR.designs, s.designs_of)) missed.push({ what: "designs", got: after, need: need(BAR.designs, s.designs_of) });
  if (declines < need(BAR.declines, s.declines_of)) missed.push({ what: "declines", got: declines, need: need(BAR.declines, s.declines_of) });
  if (pct(after, s.designs_of) - pct(before, s.designs_of) < BAR.gain) missed.push({ what: "gain", got: gain, need: BAR.gain });
  if (after <= copy) missed.push({ what: "copy", got: after, need: copy + 1 });
  return { missed };
}

/** What the page may say. `learned` only when the last measured round designs more machines right than both the same model
 *  before training and the copying rule; the lessons only of rounds that have a score: the last round's own, since each round
 *  goes on from the one before it. */
export function progress(r: Results) {
  const p = r.practice, score = (x: Score | undefined) => shown(x?.designs, p.designs_of);
  const last = p.rounds.filter((x) => x.round > 0 && score(x) !== null).sort((a, b) => a.round - b.round).at(-1);
  const now = score(last), before = score(p.rounds.find((x) => x.round === 0)), copy = score(p.copy_rule);
  return { learned: now !== null && before !== null && copy !== null && now > before && now > copy,
    round: last?.round ?? 0, lessons: last?.lessons ?? 0, ownLessons: last?.own_lessons ?? 0 };
}

// ---------------------------------------------------------------- the solids (public/how-it-learned/<id>.bin)
interface Head {
  bbox: SysBuild["bbox"]; explode: SysBuild["explode"]; motion?: SysBuild["motion"];
  shapes: { lo: number[]; step: number[]; p: [number, number]; i: [number, number]; e: [number, number] }[];
  parts: { name: string; part: string; kind: "made" | "purchased"; material: string; color: string; shape: number; at: number[] }[];
}

function base64(a: ArrayBufferView): string {
  const bytes = new Uint8Array(a.buffer, a.byteOffset, a.byteLength);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** The file's solids in the form the Systems view draws. Only what that view reads is filled in: the checks and the
 *  measurements of the page come from its own data, not from here. */
export function unpack(file: ArrayBuffer): SysBuild {
  const n = new DataView(file).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 4, n))) as Head;
  const u16 = ([at, size]: [number, number]) => new Uint16Array(file, 4 + n + at, size);
  const components = head.parts.map(({ shape, at: m, ...part }) => {
    const s = head.shapes[shape];
    const place = (q: Uint16Array) => {
      const out = new Float32Array(q.length);
      for (let k = 0; k < q.length; k += 3) {
        const x = s.lo[0] + q[k] * s.step[0], y = s.lo[1] + q[k + 1] * s.step[1], z = s.lo[2] + q[k + 2] * s.step[2];
        for (let r = 0; r < 3; r++) out[k + r] = m[4 * r] * x + m[4 * r + 1] * y + m[4 * r + 2] * z + m[4 * r + 3];
      }
      return base64(out);
    };
    return { ...part, mesh: { positions: place(u16(s.p)), indices: base64(Uint32Array.from(u16(s.i))), edges: place(u16(s.e)),
      vertex_count: s.p[1] / 3, triangle_count: s.i[1] / 3 } };
  });
  return { components, bbox: head.bbox, explode: head.explode, motion: head.motion ?? null } as unknown as SysBuild;
}

const loaded = new Map<string, Promise<SysBuild>>();
export function machine(id: string): Promise<SysBuild> {
  let p = loaded.get(id);
  if (!p) {
    p = fetch(`/how-it-learned/${id}.bin`).then(async (r) => {
      if (!r.ok) throw new Error(`status ${r.status}`);
      return unpack(await r.arrayBuffer());
    });
    loaded.set(id, p);
    p.catch(() => loaded.delete(id));     // a failed load can be tried again
  }
  return p;
}

// ---------------------------------------------------------------- the same request at every age of the model
// (src/data/own-model-ages.json and public/how-it-learned/ages/, made by backend/scripts/ownmodel_ages.py)
export interface AgeAnswer {
  age: string; right: boolean;
  /** unread: FORGE can't read it. unbuilt: read, but no machine comes of it. declined: the model said no. */
  kind: "unread" | "unbuilt" | "built" | "declined";
  /** Why, in one line. */
  line: string;
  /** The model's first answer, word for word; `cut`: only its beginning. */
  text: string; cut: boolean;
  /** The grader's own lines. */
  why: string[];
  /** The reason the model gave for saying no. */
  said?: string;
  parts?: number; size_mm?: number[]; focus?: string[]; runs?: boolean;
}
export interface AgeRequest { id: string; title: string; request: string; answers: AgeAnswer[] }
export interface Ages { ages: { id: string; label: string }[]; requests: AgeRequest[] }

export interface AgeSolids {
  bbox: { min: number[]; max: number[] };
  run: { unit_per_s: number | null; groups: { components: string[]; origin: number[]; axis: number[]; per_unit: number }[] } | null;
  shapes: { points: Float32Array; triangles: Uint16Array; lines: Float32Array }[];
  parts: { name: string; part: string; bought: boolean; color: string; shape: number; at: number[] }[];
}
const aged = new Map<string, Promise<AgeSolids>>();
/** The solids of one answer. The file is gzip itself, because servers compress text only. */
export function ageSolids(id: string): Promise<AgeSolids> {
  let p = aged.get(id);
  if (!p) {
    p = fetch(`/how-it-learned/ages/${id}.bin`).then(async (r) => {
      if (!r.ok || !r.body) throw new Error(`status ${r.status}`);
      const file = await new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      const n = new DataView(file).getUint32(0, true);
      const head = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 4, n))) as Omit<Head, "motion"> & { motion: AgeSolids["run"] };
      const u16 = ([at, size]: [number, number]) => new Uint16Array(file, 4 + n + at, size);
      return {
        bbox: head.bbox, run: head.motion,
        shapes: head.shapes.map((s) => {
          const points = (q: Uint16Array) => Float32Array.from(q, (v, k) => s.lo[k % 3] + v * s.step[k % 3]);
          return { points: points(u16(s.p)), triangles: u16(s.i), lines: points(u16(s.e)) };
        }),
        parts: head.parts.map((x) => ({ name: x.name, part: x.part, bought: x.kind === "purchased", color: x.color, shape: x.shape, at: x.at })),
      };
    });
    aged.set(id, p);
    p.catch(() => aged.delete(id));
  }
  return p;
}
