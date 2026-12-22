"use client";

import type { SysCheck } from "@/lib/systems";
import { checkName, checkSentence } from "./checkNames";

const WORD: Record<string, string> = { pass: "Pass", warn: "Warning", fail: "Fail", unknown: "Not checked" };
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const fmt = (v: number) => String(+v.toPrecision(3));

/** One line, built only from the check's structured fields: its status, the safety factor against the
 *  target when the check carries one, and where along the shaft it governs when a field says so.
 *  null when no field gives a safety factor (the card then shows its text as it always did). */
export function checkHeadline(c: SysCheck): string | null {
  if (c.status === "unknown") return null;
  const r = c.results, n = c.numbers;
  const sf = num(r?.safety_factor_governing) ?? num(r?.safety_factor_p99) ?? num(n?.safety_factor) ?? num(n?.static_safety_factor);
  if (sf === null) return null;
  const target = num(r?.target_sf);
  const at = c.id === "shaft_stress" ? num(n?.s_mm) : null;
  return [WORD[c.status] ?? c.status,
    `safety factor ${fmt(sf)}${target !== null ? ` against ${fmt(target)} asked` : ""}`,
    ...(at !== null ? [`worst at ${at.toFixed(1)} mm along the shaft`] : [])].join(" · ");
}

/** The check's text. On top one plain sentence (the server's `plain`, from the check's own values) and,
 *  for a check with a safety factor, the line of figures; the full paragraph, formula and assumptions
 *  sit unchanged under a native "Details" disclosure (keyboard and screen readers can open it). A check
 *  with neither shows its text as before. */
export function CheckText({ c }: { c: SysCheck }) {
  const head = checkHeadline(c);
  const body = (
    <>
      {checkName(c) !== c.title && <p className="mt-1.5 text-[11px] leading-snug text-slate-500">Engineering name: {c.title}</p>}
      <p className="mt-1.5 text-[12px] leading-snug text-slate-300">{c.detail}</p>
      {c.formula && <p className="mt-1.5 font-mono text-[11px] leading-snug text-slate-500">{c.formula}</p>}
      {c.assumptions && c.assumptions.length > 0 && (
        <p className="mt-1.5 text-[11px] leading-snug text-slate-500">Assumes: {c.assumptions.join("; ")}.</p>)}
    </>
  );
  // "Not checked" is said in the sentence itself, whatever the server wrote
  const said = checkSentence(c);
  const plain = said ? (c.status === "unknown" && !/^not checked/i.test(said) ? `Not checked: ${said}` : said) : null;
  if (!head && !plain) return body;
  // inside a clickable card: the disclosure keeps its own click and keys
  const own = { onClick: (e: React.SyntheticEvent) => e.stopPropagation(), onKeyDown: (e: React.KeyboardEvent) => e.stopPropagation() };
  return (
    <>
      {plain && <p className="mt-1.5 text-[13px] leading-snug text-slate-100" data-testid={`sys-check-plain-${c.id}`}>{plain}</p>}
      {head && <p className={plain ? "mt-1 text-[11px] leading-snug text-slate-400" : "mt-1.5 text-[13px] font-medium leading-snug text-slate-100"}
        data-testid={`sys-check-headline-${c.id}`}>{head}</p>}
      <details className="mt-1" data-testid={`sys-check-details-${c.id}`} {...own}>
        <summary className="cursor-pointer text-[11px] text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/60">Details</summary>
        {body}
      </details>
    </>
  );
}
