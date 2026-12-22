// Design-agent, vision and design-review types.
import type { Change, Check } from "./common";

/** One way to cure a check (backend/forge/review.py). `verify` says how much is known before
 *  the rebuild: "checked" = the parametric check passes with this change, "rebuild" = a measured
 *  check that only the rebuilt part can confirm, "search" = a measured check whose value is found
 *  by rebuilding step by step. `ask` = it changes how the part fits others, so "fix all" leaves it. */
export interface FixOption {
  text: string; changes: Change[]; reaches: "pass" | "warn"; ask: boolean; why: string;
  verify: "checked" | "rebuild" | "search";
  side_effects: { id: string; title: string; from: Check["status"]; to: Check["status"] }[];
  also_fixes: string[];
}
export interface ReviewItem {
  id: string; title: string; status: "warn" | "fail"; measured: boolean; auto: boolean;
  options: FixOption[]; reason?: string;
  /** a measurement with no fix of its own that is taken again after the other fixes */
  follows?: boolean;
}
/** What can be done about a build's warnings and failures. Computed with every build. */
export interface Review { issues: number; fixable: number; auto: number; items: ReviewItem[] }

export interface FixStep extends FixOption { id: string; title: string }
export interface FixRow {
  id: string; title: string;
  before: { status: Check["status"]; detail: string } | null;
  after: { status: Check["status"]; detail: string } | null;
  outcome: "fixed" | "improved" | "open" | "worse";
}
/** A fix run: what was kept, what was tried and not kept, and every check before → after,
 *  all read from the rebuilt part. */
export interface FixOutcome {
  applied: boolean; steps: FixStep[]; rejected: (FixStep & { result: string; detail: string })[];
  table: FixRow[]; counts: { before: Record<"pass" | "warn" | "fail", number>; after: Record<"pass" | "warn" | "fail", number> };
  changes: Change[];
}
