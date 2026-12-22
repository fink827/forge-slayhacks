"use client";
import { useEffect, useRef } from "react";
import { AlertTriangle, Check, Crosshair, Loader2, X } from "lucide-react";
import clsx from "clsx";
import { one, type SayNote, type SayRow } from "@/lib/say";
import { refusalText } from "@/lib/refusal";
import type { SysBuild } from "@/lib/systems";
import { Elapsed, saying } from "./SayBar";
import type { Say } from "./useSay";

const who = (by: SayNote["by"], model: string | null) => by === "model" ? `Written by the AI model (${model ?? "a small model trained for FORGE"}), which can be wrong. Built and checked by FORGE's code.`
  : by === "code" ? "Read by FORGE's code. No AI was used." : "Typed into the part's panel.";

/** What changed, as a table: the part and the value, before, after. */
export function Rows({ rows }: { rows: SayRow[] }) {
  return (
    <table className="w-full table-fixed text-left text-[12px] leading-snug">
      <thead className="sr-only"><tr><th>Part and value</th><th>Before</th><th>After</th></tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} className="border-t border-white/[0.06] align-baseline first:border-t-0">
            <th scope="row" className="w-1/2 break-words py-1.5 pr-2 font-normal"><span className="text-slate-100">{r.name}</span><span className="block text-slate-400">{r.what}</span></th>
            <td className="break-words py-1.5 pr-2 text-slate-400">{r.before && <span className={r.after ? "" : "line-through"}>{r.before}</span>}</td>
            <td className="break-words py-1.5 font-medium text-slate-50">{r.after}</td>
          </tr>))}
      </tbody>
    </table>
  );
}

/** The checks that passed before a change and no longer do, without failing: "No check fails" alone would leave them out. */
export function NewWarnings({ was, build }: { was: SysBuild | null | undefined; build: SysBuild }) {
  const before = new Map(was?.checks.map((c) => [c.id, c.status]));
  const worse = build.checks.filter((c) => (c.status === "warn" || c.status === "unknown") && before.get(c.id) === "pass");
  return worse.map((c) => (
    <p key={c.id} className="mt-2 break-words text-[12px] leading-snug text-amber-100" data-testid="sys-new-warning">
      {c.status === "warn" ? "New warning" : "No result any more"}: {c.title}. <span className="text-slate-300">{c.plain ?? c.detail}</span></p>));
}

/** In the panel: what FORGE is doing with a sentence, what changed (before and after), why not if not, and the changes so far. */
export default function SayCard({ build, was, say, showing, onShow }: {
  build: SysBuild; was?: SysBuild; say: Say; showing: string | null; onShow: (key: string, label: string, parts: string[]) => void;
}) {
  const { now, last, attempts } = say;
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (last && last.kind !== "undone" || now) box.current?.scrollIntoView({ block: "nearest" }); }, [last, now !== null]);      // eslint-disable-line react-hooks/exhaustive-deps
  const r = last?.result;
  const asked = r?.rows.filter((x) => x.how === "set") ?? [], rest = r?.rows.filter((x) => x.how !== "set") ?? [];
  const here = new Set(build.parts.map((p) => p.id));
  const changed = [...new Set(r?.rows.flatMap((x) => x.parts) ?? [])].filter((p) => here.has(p));
  const where = r?.error_parts.filter((p) => here.has(p)) ?? [];
  const tries = now ? attempts : r?.kind === "changed" ? [] : r?.attempts ?? [];
  const ok = r?.kind === "changed";
  if (!now && (!r || r.kind === "same")) return null;      // "that is so already" is said once, on the line under the view
  return (
        <div ref={box} data-testid="say-card" className={clsx("m-3 mb-0 rounded-lg p-3 text-[13px] ring-1", now ? "bg-white/[0.03] ring-white/[0.08]"
          : !ok ? "bg-amber-500/[0.07] ring-amber-500/25" : r?.failing.length ? "bg-amber-500/[0.08] ring-amber-500/25" : "bg-emerald-500/[0.06] ring-emerald-500/20")}>
          <div className="flex items-start gap-2">
            {now ? <Loader2 size={15} aria-hidden className="mt-0.5 shrink-0 animate-spin text-accent" /> : ok && !r?.failing.length ? <Check size={15} aria-hidden className="mt-0.5 shrink-0 text-emerald-300" />
              : <AlertTriangle size={15} aria-hidden className="mt-0.5 shrink-0 text-amber-300" />}
            <div className="min-w-0 flex-1">
              <p className="break-words font-medium text-slate-50">“{now ? say.text : last!.text}”</p>
              <p className="mt-0.5 text-[12px] leading-snug text-slate-300" data-testid="say-head">{now ? saying(now) : r!.kind === "changed" ? (r!.failing.length
                ? `Changed, but the parts can't do all of it: ${r!.failing.join(" and ")} now fail${r!.failing.length === 1 ? "s" : ""}.` : "Changed. No check fails.")
                : r!.kind === "refused" ? "FORGE refused it. Nothing was changed." : r!.kind === "declined" ? (r!.holds === false ? "FORGE can't make this change from these words. Nothing was changed." : "The AI model says this can't be done. Nothing was changed.")
                : "Nothing was changed."}</p>
            </div>
            {now ? <Elapsed /> : <button onClick={say.clear} aria-label="Dismiss" className="hit-44 text-slate-400 hover:text-slate-100"><X size={14} /></button>}
          </div>
          {now && now.rows.length > 0 && (
            <div className="mt-2 border-t border-white/[0.06] pt-2" data-testid="say-plan">
              <p className="text-[12px] text-slate-400">What will change, if FORGE finds that it holds. Those parts are tinted on the machine meanwhile.</p>
              <Rows rows={now.rows.filter((x) => x.how === "set")} />
              {now.rows.some((x) => x.how !== "set") && <p className="border-t border-white/[0.06] pt-1.5 text-[12px] text-slate-400">and {now.rows.filter((x) => x.how !== "set").length} more that follow</p>}
            </div>)}
          {tries.length > 0 && (
            <ol className="mt-2 space-y-1.5 border-t border-white/[0.06] pt-2 text-[12px] leading-snug" aria-label="What was tried" data-testid="say-tries">
              {tries.map((a) => (
                <li key={a.n}><span className={a.ok ? "text-emerald-300" : "text-amber-200"}>Try {a.n}: {a.ok ? "it holds" : a.built ? "built, but turned down" : "could not be built"}</span>
                  {a.problems[0] && <span className="line-clamp-2 break-words text-slate-400">{refusalText(a.problems[0], build.parts)}</span>}</li>))}
            </ol>)}
          {r && !now && (
            <>
              {r.kind === "changed" && <NewWarnings was={was} build={build} />}
              {asked.length > 0 && <div className="mt-2 border-t border-white/[0.06] pt-1" data-testid="say-rows"><Rows rows={asked} /></div>}
              {rest.length > 0 && (
                <details className="group mt-1 border-t border-white/[0.06] pt-2" open={rest.length <= 4} data-testid="say-followed">
                  <summary className="cursor-pointer text-[12px] text-slate-300 hover:text-slate-50">{rest.length} more followed, because the parts belong together</summary>
                  <Rows rows={rest} />
                </details>)}
              {r.note && <p className="mt-2 text-[12px] leading-snug text-slate-300">{r.note}</p>}
              {r.unmet.length > 0 && <p className="mt-2 text-[12px] leading-snug text-amber-100" data-testid="say-unmet">FORGE did not find {r.unmet.map((x) => `“${x}”`).join(" or ")} in what changed. Look at the list above, and undo it if it isn&apos;t what you meant.</p>}
              {r.kind === "refused" && (
                <ul className="mt-2 space-y-1 border-t border-white/[0.06] pt-2 text-[12px] leading-snug text-amber-100" data-testid="say-why">
                  {(r.errors.length ? r.errors : [r.why]).slice(0, 4).map((e) => <li key={e} className="break-words">{refusalText(e, build.parts)}</li>)}</ul>)}
              {r.kind === "declined" && (r.holds === false
                ? <p className="mt-2 text-[12px] leading-snug text-slate-300" data-testid="say-why">It can change the sizes, materials and colours of the parts named in the list of parts.
                  {r.ideas?.length ? <> For example: {r.ideas.slice(0, 2).map((x) => `“${x}”`).join(" or ")}.</> : null}</p>
                : <p className="mt-2 text-[12px] leading-snug text-slate-300" data-testid="say-why">Its words: <q className="text-slate-100">{r.why}</q> It can be wrong.</p>)}
              {r.kind === "unread" && <p className="mt-2 text-[12px] leading-snug text-slate-200" data-testid="say-why">{r.why}</p>}
              <div className="mt-2 flex flex-wrap gap-2">
                {(r.kind === "changed" ? changed : where).length > 0 && (
                  <button onClick={() => onShow("say", r.kind === "changed" ? "What changed" : "Where it fails", r.kind === "changed" ? changed : where)} aria-pressed={showing === "say"} data-testid="say-show"
                    className={clsx("hit-44v flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] ring-1", showing === "say" ? "bg-accent/20 text-slate-50 ring-accent/50" : "text-slate-100 ring-white/20 hover:bg-white/[0.06]")}>
                    <Crosshair size={13} aria-hidden />{r.kind === "changed" ? "Show what changed" : "Show where"}</button>)}
              </div>
              {(r.kind === "changed" || r.kind === "refused") && <p className="mt-2 text-[11px] leading-snug text-slate-400" data-testid="say-who">{who(r.by, r.model)}</p>}
            </>)}
        </div>
  );
}

/** Every change so far, newest first, each with a way back to it. */
export function SayHistory({ build, past, say, locked }: { build: SysBuild; past: SysBuild[]; say: Say; locked: boolean }) {
  if (!past.length) return null;
  // the machines from the first to the one on screen, each with the change that made it
  const steps = [...past, build];
  return (
        <section aria-label="Changes so far" className="m-3 mb-0 rounded-lg bg-white/[0.03] p-3 text-[12px] ring-1 ring-white/[0.08]" data-testid="say-history">
          <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">Changes so far</h2>
          <ol className="mt-1.5">
            {steps.map((b, i) => ({ b, i, n: i ? say.noteOf(b) : undefined })).reverse().map(({ b, i, n }) => (
              <li key={i} className="flex items-start gap-2 border-t border-white/[0.06] py-1.5 first:border-t-0" aria-current={b === build ? "step" : undefined}>
                <div className="min-w-0 flex-1 break-words leading-snug">
                  <span className={b === build ? "text-slate-50" : "text-slate-300"}>{i ? (n ? (n.by === "panel" ? n.text : `“${n.text}”`) : "A change") : past.length >= 20 ? "The oldest step kept" : "As it was opened"}</span>
                  {n && n.by !== "panel" && n.rows[0] && <span className="block text-slate-400">{one(n.rows[0])}</span>}
                </div>
                {b === build ? <span className="shrink-0 text-slate-400">On screen</span>
                  : <button onClick={() => say.undo(past.length - i)} disabled={locked} aria-label={`Go back to: ${i ? n?.text ?? `change ${i}` : "as it was opened"}`} data-testid={`say-back-${i}`}
                      className="hit-44v shrink-0 rounded-md px-2 py-0.5 text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.06] disabled:opacity-50">Go back</button>}
              </li>))}
          </ol>
        </section>
  );
}
