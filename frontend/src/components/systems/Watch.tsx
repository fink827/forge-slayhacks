"use client";
import { useEffect, useRef } from "react";
import { AlertTriangle, Check, CircleHelp, X } from "lucide-react";
import clsx from "clsx";
import type { ArchEvent, SysStatus } from "@/lib/systems";
import { checkName } from "./checkNames";

export type CheckEvent = Extract<ArchEvent, { type: "check" }>;
/** One proposal as it happens: what the model has written, how many parts stand in place, and the checks that have ended. */
export interface Watched { n: number; text: string; parts: number; checks: CheckEvent[] }
export const NOTHING_YET: Watched = { n: 1, text: "", parts: 0, checks: [] };

/** The server sends the model's text as printable characters and line ends only (backend own.plain_text); the same once more
 *  here, so a direction or control character can never reach the page, whatever the server is. */
const plain = (t: string) => t.replace(/[\u0000-\u0009\u000B-\u001F\u007F-\u009F\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]/g, "");

export function watch(w: Watched, e: ArchEvent): Watched {
  if (e.type === "working" && e.stage === "writing") return { ...NOTHING_YET, n: e.n ?? 1 };
  if (e.type === "text") return { ...w, text: plain(e.text) };
  if (e.type === "solids") return { ...w, parts: e.parts };
  if (e.type === "check") return { ...w, checks: [...w.checks, e] };
  return w;
}

const MARK: Record<SysStatus, [typeof Check, string, string]> = {
  pass: [Check, "text-emerald-300", "passes"], warn: [AlertTriangle, "text-amber-300", "warning"],
  fail: [X, "text-red-300", "fails"], unknown: [CircleHelp, "text-slate-400", "not checked"],
};

/** What the box above the model's text says: who writes it, which try it is, and why there is another. A try after the first
 *  comes only when FORGE's code turned the one before it down (backend own.run). */
export function caption(n: number, of: number, writing: boolean): string {
  if (!writing) return `What FORGE's own model wrote, try ${n} of ${of}`;
  return n > 1 ? `FORGE's code rejected proposal ${n - 1}, so the model is trying again: try ${n} of ${of}. FORGE's own model is writing…` : "FORGE's own model is writing…";
}

/** The model's own lines while it writes them, then FORGE's work on them. Every line here has just happened. The text box keeps
 *  one height from the first moment to the last, so nothing below it moves while the model writes or when it stops. */
export default function Watch({ now, writing, large, of = 3 }: { now: Watched; writing: boolean; large: boolean; of?: number }) {
  const paper = useRef<HTMLPreElement>(null), list = useRef<HTMLUListElement>(null);
  useEffect(() => { paper.current?.scrollTo({ top: writing ? paper.current.scrollHeight : 0 }); }, [now.text, writing]);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight }); }, [now.checks]);
  return (
    <div className="mt-2 text-[13px] leading-snug" data-testid="own-watch">
      <p id="own-caption" data-testid="own-caption" className="mb-1 text-[12px] leading-snug text-slate-400">{caption(now.n, of, writing)}</p>
      <pre ref={paper} data-testid="own-text" aria-labelledby="own-caption" tabIndex={0}
        className={clsx("h-[8.3rem] overflow-auto whitespace-pre-wrap break-words rounded-md bg-ground px-3 py-2 font-mono text-[12.5px] leading-[1.55] ring-1 ring-white/[0.06]",
          writing ? "text-slate-100" : "text-slate-400")}>
        {now.text}{writing && <span aria-hidden className="ml-0.5 inline-block h-[1.05em] w-[0.5em] translate-y-[0.18em] bg-accent motion-safe:animate-pulse" />}
      </pre>
      {now.parts > 0 && <p className="mt-2 flex items-center gap-2 text-slate-200"><Check size={14} aria-hidden className="shrink-0 text-emerald-300" />{now.parts} {now.parts === 1 ? "part" : "parts"} built and put together</p>}
      {(now.checks.length > 0 || (large && now.parts > 0)) && (
        <ul ref={list} aria-label="Checks that have ended" data-testid="own-checks" className={clsx("mt-1.5 space-y-1 overflow-y-auto", large ? "h-[max(8.5rem,calc(100dvh-51.5rem))]" : "max-h-[13.5rem]")}>
          {now.checks.map((c) => {
            const [Icon, tone, said] = MARK[c.status];
            return (
              <li key={c.id} title={c.text} className="flex items-center gap-2 text-slate-300 motion-safe:animate-[arrive_.35s_ease-out]">
                <Icon size={14} aria-hidden className={clsx("shrink-0", tone)} /><span className="min-w-0 truncate"><span className="text-slate-100">{checkName(c)}</span><span className="sr-only">: {said}.</span> <span className="text-slate-400">{c.text}</span></span>
              </li>);
          })}
        </ul>)}
    </div>
  );
}
