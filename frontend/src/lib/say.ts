// Changing the machine on screen by saying it (backend/forge/routes/systems_say.py). What changed is worked out by the server's code
// from the two machines; this file only carries it.
import { ApiError } from "./api";
import { call, purchasedNames, stream, type SysBuild, type SysChangeRow, type SysSaved, type SysSpec, fmtVal } from "./systems";

/** One difference. `how`: what was asked ("set"), what a rule of the machine carried along ("follows"), a screw FORGE chose ("picked"). */
export interface SayRow { parts: string[]; name: string; what: string; before: string; after: string; how: "set" | "follows" | "picked"; why: string }
export interface SayAttempt { n: number; ok: boolean; built: boolean; problems: string[] }
export interface SayResult {
  kind: "changed" | "refused" | "declined" | "unread" | "same" | "undo";
  by: "code" | "model"; model: string | null; build: SysBuild | null; rows: SayRow[]; errors: string[]; error_parts: string[];
  /** Checks that fail on the changed machine without refusing the change (it is asked to do more than it can). */
  failing: string[];
  /** Sizes of the sentence that nothing got. */
  unmet: string[];
  note: string; why: string; attempts: SayAttempt[]; seconds: number; system?: SysSaved;
  /** A model's "can't": `holds` when its reason names a part FORGE has none of and the sentence asks for it (systems/kind.py); else
   *  `ideas`, changes FORGE's code reads for certain on this machine. */
  holds?: boolean; ideas?: string[];
}
export type SayEvent = { type: "read"; by: "code" | "model" } | { type: "queued"; ahead: number }
  | { type: "working"; n: number; of: number; stage: "writing" | "building"; text: string; rows?: SayRow[] } | ({ type: "attempt" } & SayAttempt)
  | { type: "result"; data: SayResult } | { type: "error"; message: string; status?: number };

/** What is said of a change in the history: its sentence, and what it did. */
export interface SayNote { text: string; by: "code" | "model" | "panel"; model: string | null; rows: SayRow[]; failing: string[]; unmet: string[]; note: string }

export const ideas = (spec: SysSpec) => call<{ ideas: string[]; model: string | null }>("/say/ideas", { spec });

export async function say(build: SysBuild, text: string, saved: SysSaved | null, op: string, onEvent: (e: SayEvent) => void, signal: AbortSignal): Promise<SayResult> {
  let got: SayResult | null = null, wrong: ApiError | null = null;
  const previous = purchasedNames(build);
  await stream<SayEvent>("/say", { spec: build.spec, text, ...(Object.keys(previous).length ? { previous } : {}),
    ...(saved ? { system_id: saved.id, base_version: saved.version, op } : {}) }, false, (e) => {
    if (e.type === "result") got = e.data;
    else if (e.type === "error") wrong = new ApiError(e.message, [], e.status ?? 400);
    else onEvent(e);
  }, signal);
  if (wrong) throw wrong;
  return got!;
}

/** A change typed into a part's panel, as a line of the history. */
export function panelNote(label: string, changed: SysChangeRow[], build: SysBuild): SayNote {
  const name = new Map(build.parts.map((p) => [p.id, p.label]));
  return { text: label, by: "panel", model: null, failing: [], unmet: [], note: "", rows: changed.map((c) => {
    const [part, ...rest] = c.ref.split(".");
    return { parts: [part], name: part === "duty" ? "The job" : name.get(part) ?? part, what: rest.join(".").replace(/_/g, " "), before: fmtVal(c.before), after: fmtVal(c.after),
             how: c.via ? "follows" as const : "set" as const, why: "" };
  }) };
}

/** The rows of a change typed into a part's panel, for reading: values under the parts' own names, and equal screws counted. */
export function plainRows(changed: SysChangeRow[], parts: { id: string; label: string }[]): SayRow[] {
  const out: (SayRow & { n: number })[] = [], name = new Map(parts.map((p) => [p.id, p.label]));
  for (const c of changed) {
    const [part, ...rest] = c.ref.split("."), screw = part.startsWith("screw_") && !rest.length, before = fmtVal(c.before), after = fmtVal(c.after);
    const same = screw && out.find((r) => r.what === "chosen by FORGE" && r.before === before && r.after === after);
    if (same) { same.n++; same.name = `${same.n} screws`; same.parts.push(part); continue; }
    out.push({ n: 1, parts: [part], name: screw ? "1 screw" : part === "duty" ? "The job" : name.get(part) ?? c.ref, what: screw ? "chosen by FORGE" : name.has(part) || part === "duty" ? rest.join(".").replace(/_/g, " ") : "",
               before, after, how: c.via ? "follows" : "set", why: "" });
  }
  return out;
}

const label = (r: SayRow) => r.name === "The job" && r.what ? r.what.charAt(0).toUpperCase() + r.what.slice(1) : `${r.name}${r.what ? `, ${r.what}` : ""}`;
export const one = (r: SayRow) => `${label(r)}${r.before && r.after ? `: ${r.before} → ${r.after}` : r.after ? `: ${r.after}` : r.before ? `: was ${r.before}` : ""}`;
/** The same for a screen reader, which reads an arrow as nothing or as "right arrow". */
export const spoken = (r: SayRow) => one(r).replace(" → ", " to ").replace(/^(.*): (.*) to /, "$1 from $2 to ");
