// FORGE Systems: several parts as one design (backend/forge/systems, /api/systems/*).
// Everything here is what the server measured or calculated; this file only carries it.
import { ApiError, baseHeaders, patient } from "./api";
import type { ParamDef, ParamValue } from "./types";
import type { Guide } from "./guide";

export interface SysPartSpec {
  id: string; template: string | null; hardware: string | null; name: string; material: string | null;
  params?: Record<string, ParamValue>; features?: unknown[];
  /** The filament of a printed part (one of PAINTS); not there: the colour of its material. */
  color?: string | null;
}
/** The filaments a printed part comes in, as backend/forge/systems/paint.py lists them (a test holds the two together). */
export const PAINTS: { id: string; name: string; hex: string }[] = [
  { id: "orange", name: "Orange", hex: "#f28a2e" }, { id: "red", name: "Red", hex: "#e0454b" }, { id: "yellow", name: "Yellow", hex: "#f2c53d" },
  { id: "green", name: "Green", hex: "#3fb866" }, { id: "blue", name: "Blue", hex: "#3d7de8" }, { id: "purple", name: "Purple", hex: "#8b63e6" },
  { id: "pink", name: "Pink", hex: "#f27fb3" }, { id: "white", name: "White", hex: "#f5f5f1" }, { id: "grey", name: "Grey", hex: "#9aa1ab" },
  { id: "black", name: "Black", hex: "#33363c" },
];
/** Is a part of this material printed (so that it has a colour to choose)? Machined metal and POM are not. */
export const isPrinted = (material: string | null | undefined) => ["pla", "petg", "abs", "asa", "nylon", "tpu", "pc"].includes(material ?? "");
export interface SysDuty {
  kind: "wheeled_base" | "gear_drive" | "gripper" | "arm"; [k: string]: unknown;
}
export interface SysSpec {
  kind: "system"; name: string; ground: string; parts: SysPartSpec[]; duty?: SysDuty | null;
  links: { set: string; to: string; why: string }[]; mates: unknown[]; joints: unknown[];
  [k: string]: unknown;
}
export interface SysMesh {
  positions: string; indices: string; edges: string; vertex_count: number; triangle_count: number;
}
export interface SysComponent { name: string; part: string; kind: "made" | "purchased"; material: string; color: string; /** Drawn in a colour somebody chose. */ painted?: boolean; mesh: SysMesh }
export interface SysPart {
  id: string; kind: "made" | "purchased"; label: string; material: string | null; components: string[];
  placed_by: string | null; source: string | null;
  bought?: boolean;      // modelled with a solid, but a bought part: listed as purchased
  bought_dropped?: string[];   // why a bought_from claim no longer holds: it is made then
}
export type Basis = "measured" | "calculated" | "estimate" | "assumption" | "not checked";
export type SysStatus = "pass" | "warn" | "fail" | "unknown";
export interface SysCheck {
  id: string; title: string; status: SysStatus; basis: Basis; detail: string; formula?: string;
  gate?: boolean; assumptions?: string[];
  /** One plain sentence from the check's own values and status (the server writes it); absent when it has none. */
  plain?: string;
  /** The parts the check's own data names (clashing pairs, mates that don't hold, joints that aren't
   *  ok); empty when it passes. Only the geometry checks carry it. */
  parts?: string[];
  /** Structured numbers some checks carry next to their text: the shaft and bearing checks as `numbers`
   *  (`safety_factor`, `s_mm` along the shaft, `static_safety_factor`), a part's strength as `results`
   *  (`safety_factor_p99` against `target_sf`). The headline reads only these, never the text. */
  numbers?: Record<string, number | string | null>;
  results?: Record<string, unknown>;
}
export interface SysMate { a: string; b: string; kind: string; title: string; placed: boolean; ok: boolean; detail: string }
export interface SysJoint {
  kind: "bolt" | "pass"; title: string; at: string; size?: string; ok?: boolean; notes?: string[]; opening_mm?: number;
  screw?: string; clamp_mm?: number; engagement_mm?: number; engagement_d?: number; minimum_d?: number;
  meets_minimum?: boolean; clearance_hole_mm?: number; tap_drill_mm?: number; into?: string | null;
  /** bolt: the parts clamped under the head. */
  stack?: { part: string; from_mm: number; to_mm: number }[];
  /** pass: the parts the opening is cut in; `lip_mm` when it is a blind seat with a lip behind it. */
  through?: { part: string; from_mm: number; to_mm: number; lip_mm?: number; lip_opening_mm?: number }[];
  /** set screw: the part whose shaft its tip presses on. */
  press_on?: string;
}
export interface SysBomRow {
  item: number; part: string; qty: number; ids: string[]; material: string; volume_cm3: number | null;
  mass_g: number | null; process: string; source: string | null; color?: string;
  /** What a made part's template needs bought with it (a motor mount's motor, an enclosure lid's screws): that part's id.
   *  Such a row's ids name no part of the machine. */
  of?: string;
}
export interface SysDriven { to: string; value: ParamValue; reads: string[]; why: string }
export interface SysBuild {
  spec: SysSpec; driven: Record<string, SysDriven>; parts: SysPart[]; mates: SysMate[]; joints: SysJoint[];
  interference: { pairs_checked: number; clashes: { a: string; b: string; volume_mm3?: number }[] };
  checks: SysCheck[]; duty?: Record<string, unknown> | null;
  mass: { made_g: number; parts: { id: string; mass_g: number | null }[]; without_mass: string[];
          center_of_gravity: [number, number, number] | null; basis: Basis; note: string };
  bbox: { min: [number, number, number]; max: [number, number, number]; size: [number, number, number] };
  components: SysComponent[]; bom: SysBomRow[];
  explode: { component: string; direction: [number, number, number]; distance: number }[];
  motion?: SysMotion | null;
  /** How it runs, worked out from its motors, shafts and gears; null with the reason when that cannot be done. */
  run?: { motion: SysRunMotion | null; reason: string | null };
}
/** How a system moves, from its duty's checks: each group of solids turns about the line through
 *  `origin` along `axis` (world, mm) by `per_unit` degrees for every unit of the motion. */
export interface SysMotionGroup { components: string[]; origin: [number, number, number]; axis: [number, number, number]; per_unit: number }
export interface SysMotion {
  id: string; label: string; kind: "turn"; unit: string; min: number; max: number; of: string; note: string;
  groups: SysMotionGroup[];
}
/** What turns when the machine runs (backend/forge/systems/motion.py): each group of solids about its line, by `per_unit`
 *  degrees for every degree of the part the motion is counted by (`of`). */
export interface SysRunGroup extends SysMotionGroup {
  part: string; label: string; motor: string; motor_label: string; ratio_to_motor: number; mesh: [string, string] | null;
}
export interface SysRunMotion {
  kind: "turn" | "swing"; of: string; of_label: string; groups: SysRunGroup[]; how: string[]; assumed: string[]; still: string[]; parts_moving: number;
  /** Each shaft worth a line: its speed in rev/min, null when the design gives none. */
  speeds: { label: string; rpm: number | null; per_unit: number }[]; speed_from: string;
  /** Motors that would turn something and are not in this motion: drawn still, and not checked. */
  left_out?: { motor: string; labels: string[]; words: string }[];
  /** A wheeled base: the design's speed, degrees a second of `of` at it, and how the ground goes by. */
  speed_m_s?: number; unit_per_s?: number;
  ground?: { direction: [number, number, number]; up: [number, number, number]; mm_per_unit: number };
  /** A gripper: open and closed on the object, in degrees, and a block as wide as the object. */
  open?: number; close?: number; grip_n?: number | null; no_object?: string;
  object?: { width_mm: number; size: [number, number, number]; center: [number, number, number]; axes: [number, number, number][]; note: string } | null;
}
export interface SysRunClash {
  a: string; b: string; a_label: string; b_label: string; parts: string[]; at: number; angle_deg: number; of: string; seen_deg: number; volume_mm3: number;
}
/** What the moving solids met when the server stepped them through the motion. */
export interface SysRunCheck {
  status: "clear" | "collision" | "unknown"; headline: string; lines: string[]; free: [number, number] | null; clash: SysRunClash | null;
  positions: number; tested: number; finished: boolean;
}
/** `row`: the same result as a check of the machine, to stand with those of the build. */
export interface SysRunAnswer { motion: SysRunMotion | null; reason: string | null; check: SysRunCheck | null; row: SysCheck | null }
/** A change of one value that clears a collision in motion: the server rebuilt the machine with it, ran every check and
 *  stepped it through its whole motion again before offering it (backend/forge/systems/motion_fix.py: ordinary code). */
export interface SysFixChoice { edit: SysEdit; text: string; result: string; number: string; mm: number; also: string | null }
export interface SysFix {
  headline: string; choices: SysFixChoice[];
  /** Only a size the request states, or a rule of the design fixes, would clear it: said, not offered. */
  stated: { text: string; result: string; number: string; why: string } | null;
  tried: { text: string; why: string }[]; looked: number; rebuilt: number; finished: boolean; seconds: number;
  /** The checks that fail as it was built, before any change. */
  failing: string[];
}
/** One change that clears a warning of the build: the server made it, rebuilt the machine and ran every check before offering it
 *  (backend/forge/systems/warn_fix.py: ordinary code). `edits` are made together, as one change. */
export interface SysWarnChoice { edits: SysEdit[]; text: string; result: string; number: string; mass_g: [number, number] | null }
export interface SysWarnFix {
  check: string; title: string; headline: string; choices: SysWarnChoice[];
  /** Said when nothing is offered: why no change helps, or what FORGE has no part for. */
  none: string | null;
  tried: { text: string; why: string }[]; rebuilt: number; finished: boolean; seconds: number;
  /** The check is a calculation with assumptions (a first-order estimate): the fix is only as good as that estimate. */
  estimate: boolean;
}
export interface SysChangeRow { ref: string; before: ParamValue; after: ParamValue; via: string | null }
export interface SysSaved {
  id: string; name: string; version: number; updated_at: number; shared: boolean;
  summary: { size_mm: number[]; mass_g: number; parts: number; checks: Record<string, SysStatus> } | null;
  /** False: the stored design is damaged, and opening it gives an error that says so. */
  readable?: boolean;
  /** Not in the list. `op`: the id the request that made this version came with. */
  versions?: { number: number; message: string; op: string | null }[];
}
export interface SysChange {
  ok: boolean; spec: SysSpec; changed: SysChangeRow[]; errors: string[]; build: SysBuild | null; system?: SysSaved;
  /** Refused after building: the parts the failing checks of the refused build name. */
  error_parts?: string[];
}
/** `mended`: FORGE's ordinary code (backend systems/mend.py, no model) corrected the model's proposal, in these sentences, and the corrected one is
 *  what was built and passed. `model_problems`: what was wrong with the model's own text; `model_text` and `mended_text`: the two texts. */
export interface ArchAttempt {
  n: number; ok: boolean; built: boolean; problems: string[]; parts: number;
  mended?: string[]; model_problems?: string[]; model_text?: string; mended_text?: string;
  /** The words FORGE's code (backend own.next_try, no model) asked the model in for this proposal, when they are not the request's:
   *  its last two proposals were another kind of thing than asked, and the request's first word ("something") named no kind. */
  asked_as?: string;
}
export interface ArchResult {
  ok: boolean; build: SysBuild | null; notes: string[]; attempts: ArchAttempt[]; tokens: number;
  stopped_by: string | null; provider: string; model: string; error: string | null;
  /** Only from FORGE's own model: `declined` is its sentence when it says the parts can't make this; `cached`: this exact
   *  request was answered before and the answer kept. */
  own?: boolean; declined?: string | null; cached?: boolean; seconds?: number;
  /** What FORGE's own code (not the model) changed in the model's proposal to make it pass; empty or missing: nothing. */
  mended?: string[];
  /** What kind of thing the machine is next to what was asked (backend systems/kind.py, ordinary code). */
  kind?: Kind | null;
  /** It passes the checks, but it is not what was asked: the nearest of the proposals. */
  nearest?: boolean;
  /** The model's name for the machine named a part or a kind it doesn't have, so FORGE's code named it by what it is (backend asked.misnamed). */
  renamed?: Renamed | null;
  /** Declined from FORGE's own list of what it can't make, before any model was asked. */
  listed?: { what: string; lacks: string; why: string } | null;
  /** The model's refusal, weighed: `holds` when it names a part FORGE has none of and the request needs; `can`: what FORGE makes of this kind. */
  refusal?: { holds: boolean; lacks: string | null; why: string | null; can: string | null } | null;
  /** A machine of the page /made: the day the model gave this answer. */
  made?: string;
}
/** FORGE's own small model (backend/forge/systems/own.py). Not there when it is switched off or down. */
export type OwnStatus = { available: false } | { available: true; model: string; min: number; max: number };
/** One number of the request next to what FORGE found on the built machine (backend/forge/systems/asked.py: ordinary code). */
export interface AskedRow {
  quote: string; asked: string; thing: string; measured: string | null; status: "matches" | "differs" | "not compared";
  basis: string | null; why: string;
}
/** A part or feature the request says the machine has, and it has not (backend asked.py `lacking`, ordinary code). `absent`: FORGE makes
 *  such a part, this machine has none; `unavailable`: FORGE has no such part at all, and `why` says what it lacks. */
export interface AskedMissing { quote: string; what: string; why: string; kind: "absent" | "unavailable" }
export interface Asked { rows: AskedRow[]; left_out: number; summary: Record<AskedRow["status"], number>; kind?: Kind; missing?: AskedMissing[] }
/** "no": it is another kind of thing than asked; "unknown": FORGE can't tell. `asked` and `got` in a few plain words. */
export interface Kind { answer: "yes" | "no" | "unknown"; asked: string | null; got: string | null }
/** `said`: the model's name; `lacks`: the parts it names that the machine doesn't have; `is`: what the machine is, and `name`, that as its name. */
export interface Renamed { said: string; lacks: { what: string; why: string }[]; is: string; name: string }
export type ArchEvent = { type: "working"; text: string; n?: number; of?: number; stage?: "writing" | "building" | "comparing" | "mending" }
  /** For watching a proposal as it happens: the model's text so far; the placed parts as a file to draw (backend systems/solids.py), not
   *  checked yet; one check that has ended. */
  | { type: "text"; n: number; text: string } | { type: "solids"; n: number; parts: number; file: string }
  | { type: "check"; n: number; id: string; title: string; status: SysStatus; text: string }
  | { type: "queued"; ahead: number } | ({ type: "attempt" } & ArchAttempt)
  | { type: "result"; data: ArchResult } | { type: "error"; message: string };
/** `mate`: its place in the spec's list; what is changed is how far it holds its part off (`offset`, `dx`, `dy`). */
export type SysEdit = { part: string; param: string; value: ParamValue } | { part: string; hardware: string }
  | { part: string; material: string }  // a key of FORGE's materials: a made part is made of another
  | { part: string; color: string }     // "default": back to the colour of its material
  | { mate: number; param: string; value: ParamValue };
export interface LibraryItem {
  id: string; name: string; category: string; source: string; props: Record<string, number>;
  options: ParamDef[]; note: string;
}
export interface SysVerification { ok: boolean; [k: string]: unknown }
export interface StrengthPlan { load_factor: number; budget_s: number; parts: { part: string; label: string; why_not: string | null }[] }
/** The strength entry of a package's read-back report: each part's verdict, and why for one not checked. */
export interface PackageStrength {
  target_sf: number; parts: Record<string, string>;
  results?: Record<string, { label: string; status: string; safety_factor: number | null; target_sf: number; why: string | null }>;
}

/** No answer, part of one, or an error FORGE did not word itself (a proxy, a crash; `send` gives it status 0): whether the
 *  server did what was asked is not known. */
export const noAnswer = (e: unknown) => !(e instanceof ApiError) || e.status === 0;

const CUT_OFF = "The connection to the FORGE server was lost before its answer arrived.";

/** Every request of this page: what goes wrong leaves as an ApiError in the server's own words
 *  when it gave any. An aborted request throws the browser's AbortError. */
async function send(path: string, init: RequestInit, withKey = false): Promise<Response> {
  let res: Response;
  try {
    res = await patient(`/api/systems${path}`, { ...init, headers: { "Content-Type": "application/json", ...baseHeaders(withKey) } });
  } catch (e) {
    if (init.signal?.aborted) throw e;
    throw new ApiError("Cannot reach the FORGE server.");
  }
  if (!res.ok) {
    const b: { error?: string; errors?: string[]; detail?: unknown } = await res.json().catch(() => ({}));
    const detail = Array.isArray(b.detail) ? b.detail.map((d: { msg?: string }) => d?.msg).filter(Boolean).join("; ")
      : typeof b.detail === "string" ? b.detail : "";
    const said = b.error || detail;
    throw new ApiError(said || `Request failed (${res.status})`, b.errors || [], said || res.status < 500 ? res.status : 0);
  }
  return res;
}

/** Reads a body; one that breaks off is a lost answer, not a parser's error message. */
async function whole<T>(read: Promise<T>, signal?: AbortSignal): Promise<T> {
  try { return await read; } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(CUT_OFF);
  }
}

export async function call<T>(path: string, body?: unknown, method?: string): Promise<T> {
  const res = await send(path, { method: method ?? (body === undefined ? "GET" : "POST"), body: body === undefined ? undefined : JSON.stringify(body) });
  return whole(res.json() as Promise<T>);
}

/** The purchased parts of a build by id and designation: sent with the next edit, so the server can list the parts that
 *  edit swapped without building the old system again. */
export function purchasedNames(b: SysBuild): Record<string, string> {
  const out: Record<string, string> = {};
  for (const r of b.bom) if (r.process === "Purchased") for (const id of r.ids) out[id] = r.part;
  return out;
}

/** Whether FORGE's own model was there when last asked: the New box opens with it, not a moment later. */
let ownSeen: OwnStatus = { available: false };
export const ownLast = () => ownSeen;

/** Posts a request and hands on each line of the answer as it arrives (NDJSON). A run ends with `result` or `error`. */
export async function stream<E extends { type: string } = ArchEvent>(path: string, body: object, withKey: boolean, onEvent: (e: E) => void, signal: AbortSignal): Promise<void> {
  const res = await send(path, { method: "POST", body: JSON.stringify(body), signal }, withKey);
  if (!res.body) throw new ApiError(CUT_OFF);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "", ended = false;
  const line = (text: string) => {
    if (!text.trim()) return;
    let e: E;
    try { e = JSON.parse(text) as E; } catch { throw new ApiError("The FORGE server sent something this page cannot read. The run has ended without a result."); }
    ended ||= e.type === "result" || e.type === "error";
    onEvent(e);
  };
  for (;;) {
    const { value, done } = await whole(reader.read(), signal);
    buf += dec.decode(value, { stream: !done });
    let i: number;
    while ((i = buf.indexOf("\n")) >= 0) {
      const text = buf.slice(0, i);
      buf = buf.slice(i + 1);
      line(text);
    }
    if (done) break;
  }
  // a run ends with its result or an error; a last line without its line break may be half of one
  if (!ended && buf.trim()) { try { JSON.parse(buf); } catch { buf = ""; } line(buf); }
  if (!ended) throw new ApiError("The connection ended before the run did, so there is no result.");
}

/** The last comparisons, by request and specification: the box of a recording and the card it opens ask for the same one. */
const askedKept = new Map<string, Promise<Asked>>();

const motionKept = new Map<string, Promise<SysRunAnswer>>();
const warnKept = new Map<string, Promise<SysWarnFix>>();
const fixKept = new Map<string, Promise<SysFix>>();

/** A machine of the page /made as the server keeps it: the model's answer with what FORGE built, compared and ran (systems/made.py). */
export interface Made { id: string; request: string; answer: string; model: string; date: string; asked: Asked | null; build: SysBuild; motion: SysRunAnswer }
const madeKept = new Map<string, Promise<Made>>();

export const systems = {
  /** Pointing at a machine fetches it, so that it opens at once. What its page asks next is in the same answer. */
  made: (id: string) => {
    let p = madeKept.get(id);
    if (!p) {
      p = call<Made>(`/made/${encodeURIComponent(id)}`);
      madeKept.set(id, p);
      p.catch(() => madeKept.delete(id));
      if (madeKept.size > 4) madeKept.delete(madeKept.keys().next().value as string);
    }
    return p.then((m) => {
      if (m.asked) askedKept.set(JSON.stringify([m.request, m.build.spec]), Promise.resolve(m.asked));
      motionKept.set(JSON.stringify(m.build.spec), Promise.resolve(m.motion));
      return m;
    });
  },
  examples: () => call<{ examples: { id: string; name: string; spec: SysSpec }[] }>("/examples"),
  library: () => call<{ items: LibraryItem[] }>("/library"),
  build: (spec: SysSpec) => call<SysBuild>("/build", { spec }),
  /** The steps to build the system by hand, each measured on the solids (lib/guide.ts). */
  guide: (spec: SysSpec) => call<Guide>("/guide", { spec }),
  /** Every number of `request` next to what FORGE measures on the system built from `spec`. No model is asked. */
  asked: (spec: SysSpec, request: string) => {
    const key = JSON.stringify([request, spec]);
    let p = askedKept.get(key);
    if (!p) {
      p = call<Asked>("/asked", { spec, request });
      askedKept.set(key, p);
      p.catch(() => askedKept.delete(key));      // a failure is not kept: the next one asks again
      if (askedKept.size > 4) askedKept.delete(askedKept.keys().next().value as string);
    }
    return p;
  },
  /** Steps the solids through the machine's motion and tests them against each other. Seconds to about a minute. */
  motion: (spec: SysSpec) => {
    const key = JSON.stringify(spec);
    let p = motionKept.get(key);
    if (!p) {
      p = call<SysRunAnswer>("/motion", { spec });
      motionKept.set(key, p);
      p.then((r) => { if (r.check && !r.check.finished) motionKept.delete(key); }, () => motionKept.delete(key));
      if (motionKept.size > 4) motionKept.delete(motionKept.keys().next().value as string);
    }
    return p;
  },
  /** After a collision in motion: which change of one value clears it, each tried for real. Seconds to two minutes. */
  motionFix: (spec: SysSpec, request: string | null) => {
    const key = JSON.stringify([request, spec]);
    let p = fixKept.get(key);
    if (!p) {
      p = call<SysFix>("/motion/fix", { spec, ...(request ? { request } : {}) });
      fixKept.set(key, p);
      p.then((r) => { if (!r.finished) fixKept.delete(key); }, () => fixKept.delete(key));
      if (fixKept.size > 4) fixKept.delete(fixKept.keys().next().value as string);
    }
    return p;
  },
  /** For one warning of the build: at most three changes that clear it, each tried for real. Seconds to two minutes. */
  warnFix: (spec: SysSpec, check: string, request: string | null) => {
    const key = JSON.stringify([request, check, spec]);
    let p = warnKept.get(key);
    if (!p) {
      p = call<SysWarnFix>("/warnings/fix", { spec, check, ...(request ? { request } : {}) });
      warnKept.set(key, p);
      p.then((r) => { if (!r.finished) warnKept.delete(key); }, () => warnKept.delete(key));
      if (warnKept.size > 6) warnKept.delete(warnKept.keys().next().value as string);
    }
    return p;
  },
  /** Finite-element check of one made part under the loads the system puts on it. Seconds to minutes. */
  strength: (spec: SysSpec, part: string) => call<{ part: string; check: SysCheck }>("/strength", { spec, part, field: false }),
  /** Before a strength run: for each made part whether it will be analysed and, if not, why (no solve runs). */
  strengthPlan: (spec: SysSpec) => call<StrengthPlan>("/strength-plan", { spec }),
  /** With `saved`, an accepted change is stored as its next version; 409 when the server's version is not `saved.version`.
   *  `op` is this write's own id, by which the stored version can be recognised when the answer gets lost. */
  change: (spec: SysSpec, edits: SysEdit[], saved: SysSaved | null, op: string, previous?: Record<string, string>) =>
    call<SysChange>("/change", { spec, edits, ...(previous && Object.keys(previous).length ? { previous } : {}),
                                 ...(saved ? { system_id: saved.id, base_version: saved.version, op } : {}) }),
  saved: () => call<{ systems: SysSaved[] }>("/saved"),
  save: (spec: SysSpec) => call<{ system: SysSaved; build: SysBuild }>("/saved", { spec }),
  openSaved: (id: string) => call<{ system: SysSaved; build: SysBuild }>(`/saved/${encodeURIComponent(id)}`),
  putSaved: (saved: SysSaved, spec: SysSpec, message: string, op: string) =>
    call<{ system: SysSaved; build: SysBuild }>(`/saved/${encodeURIComponent(saved.id)}`, { spec, message, base_version: saved.version, op }, "PUT"),
  deleteSaved: (id: string) => call<{ deleted: string }>(`/saved/${encodeURIComponent(id)}`, undefined, "DELETE"),
  share: (id: string) => call<{ token: string }>(`/saved/${encodeURIComponent(id)}/share`, {}),
  /** Ends the system's share link: it answers 404 from then on. */
  unshare: (id: string) => call<{ shared: boolean }>(`/saved/${encodeURIComponent(id)}/share`, undefined, "DELETE"),
  shared: (token: string) => call<{ name: string; build: SysBuild }>(`/share/${encodeURIComponent(token)}`),
  /** The visitor's own model proposes a system; FORGE builds and checks each proposal. The key
   *  goes with this request only. Aborting the signal stops the run. */
  architect: (request: string, onEvent: (e: ArchEvent) => void, signal: AbortSignal) => stream("/architect", { request }, true, onEvent, signal),
  /** Is FORGE's own model there? Switched off and down look the same. */
  ownStatus: () => call<OwnStatus>("/own").then((s) => (ownSeen = s)),
  /** FORGE's own small model proposes a system; no key is sent. Aborting the signal stops the run or leaves the line. */
  own: (request: string, onEvent: (e: ArchEvent) => void, signal: AbortSignal) => stream("/own", { request }, false, onEvent, signal),
  /** Downloads the file and returns the server's read-back report on it. Aborting the signal drops it. */
  async download(spec: SysSpec, what: "assembly" | "part" | "package", fmt: "step" | "stl" | "zip", part: string | undefined,
                 strength: boolean, signal: AbortSignal): Promise<SysVerification | null> {
    const res = await send(`/export/${what}/${fmt}${part ? `?part=${encodeURIComponent(part)}` : ""}`,
      { method: "POST", body: JSON.stringify(strength ? { spec, strength: true } : { spec }), signal });
    const v = res.headers.get("X-Forge-Verification");
    const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || `forge.${fmt}`;
    const url = URL.createObjectURL(await whole(res.blob(), signal));
    const a = document.createElement("a");
    a.href = url; a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    return v ? (JSON.parse(v) as SysVerification) : null;
  },
};

/** 12.50 → "12.5", 8.350000000000001 → "8.35"; text and booleans as they are. */
export function fmtVal(v: ParamValue | undefined): string {
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  if (typeof v === "boolean") return v ? "yes" : "no";
  return v == null ? "" : String(v);
}
