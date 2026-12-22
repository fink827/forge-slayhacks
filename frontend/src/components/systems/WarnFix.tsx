"use client";
import { useEffect, useRef, useState } from "react";
import { Loader2, Wrench } from "lucide-react";
import clsx from "clsx";
import { systems, type SysCheck, type SysSpec, type SysWarnChoice, type SysWarnFix } from "@/lib/systems";
import { ApiError } from "@/lib/api";
import { checkName } from "./checkNames";

type State = { state: "idle" } | { state: "searching" } | { state: "done"; fix: SysWarnFix } | { state: "error"; why: string };

const grams = (g: [number, number] | null) => (g ? ` It weighs ${g[0]} g now and would weigh ${g[1]} g.` : "");

/** At a warning of the build: "Find a fix" asks the server (only then) for the changes that clear it, each one built and checked
 *  in full before it is offered; one click makes it as an ordinary change (it can be undone). Ordinary code, no AI. */
export default function WarnFix({ check, spec, request, locked, onApply }: {
  check: SysCheck; spec: SysSpec; request: string | null; locked: boolean; onApply: (c: SysWarnChoice) => void;
}) {
  const [st, setSt] = useState<State>({ state: "idle" });
  const asked = useRef(0);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => { asked.current++; setSt({ state: "idle" }); }, [spec]);       // another machine: what was found is about the old one
  function find() {
    const me = ++asked.current;
    setSt({ state: "searching" });
    systems.warnFix(spec, check.id, request).then(
      (fix) => { if (me === asked.current) { setSt({ state: "done", fix }); requestAnimationFrame(() => first.current?.focus()); } },
      (e) => { if (me === asked.current) setSt({ state: "error", why: e instanceof ApiError ? e.message : String(e) }); });
  }
  const r = st.state === "done" ? st.fix : null;
  return (
    <div className="mt-1.5" data-testid={`sys-warnfix-${check.id}`} data-state={st.state}>
      {(st.state === "idle" || st.state === "error") && (
        <button onClick={find} disabled={locked} data-testid={`sys-warnfix-find-${check.id}`}
          className="hit-44v inline-flex items-center gap-1.5 rounded-md px-2 text-[12px] font-medium text-accent ring-1 ring-accent/40 hover:bg-white/[0.06] disabled:opacity-50">
          <Wrench size={12} aria-hidden />Find a fix<span className="sr-only"> for {checkName(check)}</span>
        </button>)}
      <div role="status" className="text-[12px] leading-snug">
        {st.state === "searching" && (
          <p className="flex items-start gap-2 text-slate-200"><Loader2 size={12} className="mt-0.5 shrink-0 animate-spin text-accent" aria-hidden />
            <span>Looking for a fix…<span className="block text-[11px] text-slate-400">FORGE tries one change, rebuilds the machine and runs every check on it, then the next. Usually under a minute.</span></span></p>)}
        {st.state === "error" && <p className="mt-1 text-slate-200">The search for a fix did not finish: {st.why}</p>}
        {r && <p className={r.choices.length ? "font-medium text-slate-100" : "text-slate-200"} data-testid="sys-warnfix-headline">
          {r.choices.length === 1 ? "One change clears it" : r.choices.length ? "Any one of these clears it" : r.headline}</p>}
      </div>
      {r && r.choices.length > 0 && (
        <>
          <ul className="mt-1.5 space-y-1.5">
            {r.choices.map((c, i) => (
              <li key={c.text}>
                <button ref={i === 0 ? first : undefined} onClick={() => onApply(c)} disabled={locked} data-testid={`sys-warnfix-${check.id}-${i}`}
                  className={clsx("block w-full rounded-md px-2.5 py-1.5 text-left transition-colors disabled:opacity-50",
                    i === 0 ? "bg-accent text-on-accent hover:bg-accent-hover" : "bg-white/[0.04] text-slate-100 ring-1 ring-accent/40 hover:bg-white/[0.08]")}>
                  <span className="block text-[13px] font-semibold">{c.text}</span>
                  <span className={clsx("block text-[11px]", i === 0 ? "" : "text-slate-300")}>{c.result[0].toUpperCase() + c.result.slice(1)}</span>
                </button>
                <p className="mt-0.5 px-2.5 text-[11px] text-slate-400">{c.number}.{grams(c.mass_g)}</p>
              </li>))}
          </ul>
          <p className="mt-1 text-[11px] text-slate-400" data-testid="sys-warnfix-note">
            {r.estimate ? "This check is a first-order estimate, so the number after the change is one too. " : ""}
            Each was built and checked in full; what the machine was asked to do is unchanged. Ordinary code, no AI.</p>
        </>)}
      {r && !r.choices.length && r.none && <p className="mt-1 text-[11px] text-slate-300" data-testid="sys-warnfix-none">{r.none}</p>}
      {r && !r.finished && !r.choices.length && (
        <button onClick={find} className="mt-1 text-[11px] text-accent underline-offset-2 hover:underline">Search again</button>)}
      {r && r.tried.length > 0 && (
        <details className="mt-1 text-[11px] text-slate-400">
          <summary className="cursor-pointer text-accent">What FORGE tried</summary>
          <div className="mt-1 max-h-32 space-y-1 overflow-y-auto pr-1" tabIndex={0} role="group" aria-label="What FORGE tried">
            {r.tried.map((t) => <p key={t.text}><span className="text-slate-200">{t.text}</span>: no. {t.why}.</p>)}
          </div>
        </details>)}
    </div>
  );
}
