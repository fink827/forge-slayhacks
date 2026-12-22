/** "How it works" and "Why this size?": the steps and reasons backend/forge/systems/explain.py works out from the finished
 *  machine (ordinary code, no model). Nothing is worked out here: the page shows what came back. */
import { call, type SysRunMotion, type SysSpec } from "./systems";

export interface HowWord { word: string; means: string }
export interface HowStep {
  id: string; title: string; say: string[];
  /** The parts this step is about: they light up, the others dim. */
  parts: string[];
  /** Whether the machine moves while this is told. */
  move: boolean;
  /** Technical words met here for the first time. */
  words: HowWord[];
}
/** Where a size comes from: the request said it, says something else, or has the number without it being sure what for; another
 *  size decides it; FORGE's usual value; chosen in the design; made to fit a part or a screw; fixed on a bought part. */
export type SizeKind = "asked" | "differs" | "unsure" | "linked" | "default" | "design" | "fit" | "bought";
export interface SizeWhy {
  label: string; param: string | null; value: string; why: string[]; kind: SizeKind;
  /** The design's own words about it, as whoever designed the machine left them. */
  note: string;
  /** The sizes that change with it, in words, and the parts they are on. */
  follow: string; parts: string[];
}
export interface PartSizes { intro: string; rows: SizeWhy[]; words: HowWord[] }
/** `hand`: the motion of a machine without a motor, turned by hand, where there is room for it. */
export interface How { steps: HowStep[]; hand: SysRunMotion | null; sizes: Record<string, PartSizes> }

const kept = new Map<string, Promise<How>>();

/** For this machine; the last few asked for are kept, so every part opened after the first has its reasons at once. */
export function howOf(spec: SysSpec, request: string | null): Promise<How> {
  const key = JSON.stringify([spec, request]);
  let p = kept.get(key);
  if (!p) {
    p = call<How>("/explain", { spec, request: request?.slice(0, 2000) });
    kept.set(key, p);
    p.catch(() => kept.delete(key));
    if (kept.size > 4) kept.delete(kept.keys().next().value as string);
  }
  return p;
}
