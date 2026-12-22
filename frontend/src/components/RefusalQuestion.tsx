"use client";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { useForge } from "@/lib/store";
import { reducedMotion } from "@/lib/store/util";
import type { RefusalHelp } from "@/lib/types";
import EverydayList from "./EverydayList";

/** The offline parser matched no part: what FORGE makes, one question, and for each answer two or three parts
 *  that build from one click. A fixed list from the server (backend/forge/refusals.py), not a model's reply. */
export default function RefusalQuestion({ help }: { help: RefusalHelp }) {
  const { busy, ask, stopTour, health, userKey } = useForge();
  const [job, setJob] = useState<string | null>(help.jobs[0]?.id ?? null);
  const [all, setAll] = useState(false);
  const chosen = help.jobs.find((j) => j.id === job);
  const parts = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const show = (el: HTMLElement | null) => el?.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  const touched = useRef(false);   // the first list is open from the start: don't scroll the question away for it
  useEffect(() => { if (job && touched.current) show(parts.current); }, [job]);
  useEffect(() => { if (all) show(list.current); }, [all]);
  return (
    // answering ends the guided demo: its next step would change or replace the visitor's part
    <div id="refusal-question" data-testid="refusal-question" onClickCapture={stopTour} className="scroll-mt-3 rounded-lg bg-raised p-3 ring-1 ring-accent/40">
      {help.reason && <p id="refusal-reason" className="mb-2 text-[13px] text-slate-300 [overflow-wrap:anywhere]">{help.reason}</p>}
      <p className="text-[13px] text-slate-200">{help.makes}</p>
      {help.question && <p id="refusal-ask" className="mt-2 text-[15px] font-semibold text-slate-50">{help.question}</p>}
      <div role="group" aria-labelledby={help.question ? "refusal-ask" : "refusal-reason"} className="mt-2 flex flex-wrap gap-1.5">
        {help.jobs.map((j) => (
          <button key={j.id} type="button" aria-pressed={job === j.id} disabled={!!busy} onClick={() => { touched.current = true; setJob(job === j.id ? null : j.id); }}
            className={clsx("min-h-9 rounded-md px-3 py-1.5 text-[13px] font-medium ring-1 transition-colors disabled:opacity-40 max-md:min-h-11",
              job === j.id ? "bg-accent text-on-accent ring-accent" : "text-slate-100 ring-white/15 hover:bg-white/[0.07]")}>{j.label}</button>
        ))}
      </div>
      {chosen && (
        <div ref={parts} data-testid="refusal-parts" className="mt-3 scroll-mb-3">
          <p className="text-[12px] text-slate-400">FORGE makes these. Click one to build it, then change any size.</p>
          <div className="mt-1.5 space-y-1.5">
            {chosen.parts.map((p) => (
              <button key={p.label} type="button" disabled={!!busy} onClick={() => ask(p.prompt)}
                className="flex min-h-11 w-full items-center gap-2 rounded-md bg-white/[0.04] px-2.5 py-2 text-left ring-1 ring-white/10 transition-colors hover:bg-white/[0.08] disabled:opacity-40">
                <span className="min-w-0 flex-1">
                  <span className="block text-[13px] font-medium text-slate-100">{p.label}</span>
                  <span className="block text-[12px] leading-snug text-slate-400">{p.prompt}</span>
                </span>
                <ChevronRight size={14} className="shrink-0 text-accent-soft" />
              </button>
            ))}
          </div>
        </div>
      )}
      {help.catalogue && <button type="button" aria-expanded={all} onClick={() => setAll(!all)}
        className="hit-44v mt-3 flex items-center gap-1 text-[12px] text-slate-300 hover:text-slate-50">
        <ChevronDown size={13} className={clsx("transition-transform", all && "rotate-180")} />See everything FORGE makes
      </button>}
      {all && help.catalogue && (
        <div ref={list} data-testid="refusal-all" className="mt-2 flex scroll-mb-3 flex-wrap gap-1.5">
          {help.catalogue.map((t) => (
            <button key={t.id} type="button" disabled={!!busy} onClick={() => ask(t.prompt)} title={t.prompt}
              className="rounded-md px-2 py-1 text-[12px] text-slate-300 ring-1 ring-white/10 transition-colors hover:bg-white/[0.06] hover:text-slate-50 disabled:opacity-40 max-md:min-h-11">{t.label}</button>
          ))}
        </div>
      )}
      {all && help.catalogue && <EverydayList />}
      {/* not when a key is already in use (its provider may have failed) or this server takes none */}
      {!userKey && health?.llm.byok && !health.llm.configured && <p className="mt-3 text-[12px] leading-snug text-slate-500">{help.hint}</p>}
    </div>
  );
}
