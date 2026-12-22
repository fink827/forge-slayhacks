"use client";
// Design review: what can be done about a build's warnings and failures, and what the last fix
// run measured. The remedies are engineering rules and a deterministic search on the server
// (backend/forge/review.py); nothing here is AI.
import { AlertTriangle, ArrowRight, CheckCircle2, Loader2, ShieldCheck, Wrench, XCircle } from "lucide-react";
import clsx from "clsx";
import { useForge } from "@/lib/store";
import { Elapsed } from "./Assistant";
import type { Check, FixOption, FixOutcome, ReviewItem } from "@/lib/types";

const TONE: Record<Check["status"], string> = { pass: "text-emerald-400", warn: "text-amber-400", fail: "text-red-400", info: "text-sky-400" };

function verifyNote(o: FixOption) {
  if (o.verify === "search") return "Found by rebuilding and re-measuring, step by step.";
  if (o.verify === "rebuild") return "A measured check: kept only if the rebuilt part passes.";
  return o.reaches === "warn" ? "Gets it from fail to warn; nothing here reaches a pass." : null;
}

/** The fix options of one warning or failure, shown inside its row in the checks list. */
export function FixOptions({ item }: { item: ReviewItem }) {
  const { fixChecks, busy, fixing } = useForge();
  if (!item.options.length) {
    return <div className="mt-1 pl-5 text-[12px] leading-snug text-slate-500" data-testid={`nofix-${item.id}`}>{!item.follows && <span className="text-slate-400">No automatic fix. </span>}{item.reason}</div>;
  }
  return (
    <div className="mt-1.5 space-y-1.5 pl-5" data-testid={`fix-${item.id}`}>
      {item.options.map((o, k) => {
        const note = verifyNote(o);
        return (
          <div key={k} className="flex items-start gap-2">
            <button disabled={!!busy} onClick={() => fixChecks(item.id, k, o.text)} data-testid={`fix-${item.id}-${k}`}
              title={o.ask ? "Changes how the part fits others or what it does, so “Fix all” leaves it to you" : "Apply, rebuild and re-check"}
              className={clsx("mt-px inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-2 text-[12px] font-semibold transition disabled:opacity-40",
                "bg-white/[0.08] text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.14]")}>
              {fixing === item.id ? <Loader2 size={11} className="animate-spin" /> : <Wrench size={11} />}{o.ask ? "Apply" : "Fix"}{fixing === item.id && <Elapsed />}
            </button>
            <div className="min-w-0 text-[12px] leading-snug">
              <span className="font-mono text-[12px] text-slate-200">{o.text}</span>
              {o.ask && <span className="ml-1.5 rounded bg-white/5 px-1 py-px text-[11px] font-medium text-slate-400" title="It changes how the part fits others or what it does">your call</span>}
              {(o.why || note) && <div className="text-[11px] text-slate-500">{o.why ? o.why.charAt(0).toUpperCase() + o.why.slice(1) + "." : ""} {note}</div>}
              {o.side_effects.length > 0 && (
                <div className="text-[11px] text-amber-300/80">Makes worse: {o.side_effects.map((x) => `${x.title} (${x.from} → ${x.to})`).join(", ")}</div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Every check that was or is a warning or failure, before → after, as read from the rebuilt part. */
export function FixTable({ outcome, compact }: { outcome: FixOutcome; compact?: boolean }) {
  return (
    <div className={clsx("space-y-1", compact ? "mt-2" : "mt-2.5")} data-testid="fix-table">
      {outcome.table.map((r) => (
        <div key={r.id} className="flex items-start gap-1.5 text-[12px] leading-snug">
          {r.outcome === "fixed" ? <CheckCircle2 size={12} className="mt-px shrink-0 text-emerald-400" /> : <XCircle size={12} className={clsx("mt-px shrink-0", r.outcome === "worse" ? "text-red-400" : "text-slate-500")} />}
          <div className="min-w-0">
            <span className="text-slate-300">{r.title}</span>{" "}
            <span className="whitespace-nowrap font-mono text-[11px]">
              <span className={TONE[r.before?.status ?? "pass"]}>{r.before?.status ?? "—"}</span>
              <ArrowRight size={9} className="mx-0.5 inline text-slate-600" />
              <span className={TONE[r.after?.status ?? "pass"]}>{r.after?.status ?? "—"}</span>
            </span>
            {!compact && r.after && r.before && r.after.detail !== r.before.detail && <div className="truncate text-[11px] text-slate-500" title={r.after.detail}>{r.after.detail}</div>}
          </div>
        </div>
      ))}
      {outcome.rejected.map((r, i) => (
        <div key={`r${i}`} className="flex items-start gap-1.5 text-[12px] leading-snug text-slate-400" data-testid="fix-rejected">
          <XCircle size={12} className="mt-px shrink-0 text-amber-400" />
          <div>Tried <span className="font-mono text-[11px] text-slate-300">{r.text}</span>, not kept: {r.detail}</div>
        </div>
      ))}
    </div>
  );
}

/** One line for the chat tab: how many checks need attention, and the way to fix them. */
export function ReviewStrip() {
  const { build, busy, fixing, fixChecks, setRightTab } = useForge();
  const r = build?.review;
  if (!r || !r.issues) return null;
  return (
    <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg bg-amber-400/[0.07] px-2.5 py-1.5 text-[12px] text-amber-100/90 ring-1 ring-amber-400/20" data-testid="review-strip">
      <ShieldCheck size={13} className="shrink-0 text-amber-400" />
      <span className="min-w-0 flex-1 basis-52 leading-snug">
        {r.issues} check{r.issues === 1 ? " needs" : "s need"} attention{r.auto > 0 ? `: ${r.auto} can be fixed now` : ""}
      </span>
      <span className="ml-auto flex shrink-0 items-center gap-1">
      {r.auto > 0 && (
        <button disabled={!!busy} onClick={() => fixChecks()} data-testid="strip-fix"
          className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md bg-accent px-2 text-[12px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">
          {fixing === "*" ? <Loader2 size={11} className="animate-spin" /> : <Wrench size={11} />}Fix and re-check{fixing === "*" && <Elapsed />}
        </button>
      )}
      <button onClick={() => setRightTab("analysis")} data-testid="strip-review" className="shrink-0 rounded-md px-1.5 py-1 text-[12px] text-amber-200/80 hover:bg-white/5 hover:text-amber-100">Review</button>
      </span>
    </div>
  );
}

/** Part types the sizing search works on, and the dimension it moves (backend/forge/fea.py, SIZING). */
const SIZED: Record<string, string> = { bracket: "thickness", mounting_plate: "thickness", bearing_housing: "wall", enclosure: "wall", custom: "height" };

/** Strength, when an FEA run exists for exactly this design: the same "fix, then verify" for a
 *  load. The fix is the existing sizing search (repeated FEA, confirmed on the fine mesh). */
function useStrength() {
  const { build, sim } = useForge();
  if (!build || !sim.result || sim.resultHash !== build.spec_hash) return null;
  const { safety_factor: sf, reason, case: inCase } = sim.result.verdict;
  const load = Math.abs(sim.load.force_n);
  if (!(sf < 2) || !(load > 0)) return null;
  return { sf, why: reason && (inCase ? `in "${inCase}", ${reason}` : reason), load, cases: !!sim.result.cases?.length, dim: SIZED[build.spec.template] as string | undefined };
}

function StrengthItem({ s }: { s: NonNullable<ReturnType<typeof useStrength>> }) {
  const { project, busy, sim, optimizeFromChat } = useForge();
  const can = !!s.dim && !s.cases;
  return (
    <div data-testid="review-strength">
      <div className="flex items-center gap-1.5 text-[12px] font-medium text-slate-200">
        {s.sf < 1.2 ? <XCircle size={12} className="shrink-0 text-red-400" /> : <AlertTriangle size={12} className="shrink-0 text-amber-400" />}
        Strength under {s.load.toFixed(0)} N: safety factor {s.sf.toFixed(2)}
      </div>
      <div className="mt-1.5 flex items-start gap-2 pl-5">
        {can && (
          <button disabled={!project || !!busy || sim.opt?.running} onClick={() => project && optimizeFromChat(project.id, s.load, 2)} data-testid="fix-strength"
            className="mt-px inline-flex h-6 shrink-0 items-center gap-1 rounded-md bg-accent px-2 text-[12px] font-semibold text-on-accent transition hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">
            <Wrench size={11} />Size it
          </button>
        )}
        <div className="min-w-0 text-[11px] leading-snug text-slate-500">
          From your finite-element run on this design ({s.why ?? "99th-percentile stress"}); under 2 is a thin margin{s.sf < 1.2 ? ", under 1.2 is likely to fail" : ""}.{" "}
          {can ? `Sizing finds the lightest ${s.dim} with a safety factor of 2 or more by repeated FEA, confirms it on the fine mesh and saves it as a new version.`
            : s.cases ? "Sizing works on one load at a time: size it for the governing case in the Strength tab."
            : "This part type has no sizing dimension: strengthen it yourself and run the strength check again."}
        </div>
      </div>
    </div>
  );
}

/** The design review at the top of the Checks tab: every warning and failure with its fixes,
 *  "Fix all", and what the last fix run measured. */
export function ReviewCard() {
  const { build, project, busy, fixing, fixChecks, lastFix } = useForge();
  const strength = useStrength();
  const r = build?.review;
  if (!build || !r) return null;
  // shown until the design moves on (another edit, undo, a different version)
  const last = lastFix && project && lastFix.projectId === project.id && lastFix.head === project.head_version_id ? lastFix : null;
  if (!r.issues && !last && !strength) return null;
  const decide = r.items.filter((i) => i.options.length > 0 && !i.auto).length;
  const follows = r.items.filter((i) => i.follows).length;
  const none = r.items.filter((i) => !i.options.length && !i.follows).length;
  const parts = [
    r.auto > 0 ? `${r.auto} can be fixed now` : null,
    decide > 0 ? `${decide} need${decide === 1 ? "s" : ""} your decision` : null,
    follows > 0 ? `${follows} ${follows === 1 ? "is a measurement" : "are measurements"} taken again after a fix` : null,
    none > 0 ? `${none} ha${none === 1 ? "s" : "ve"} no automatic fix` : null,
  ].filter(Boolean);
  return (
    <div className="mb-3 rounded-lg bg-white/[0.03] p-2.5 ring-1 ring-white/[0.08]" data-testid="review-card">
      <div className="flex items-center gap-2">
        <ShieldCheck size={13} className={r.issues || strength ? "text-amber-400" : "text-emerald-400"} />
        <span className="text-[13px] font-semibold text-slate-100">Design review</span>
        <span className="ml-auto rounded bg-violet-500/10 px-1.5 py-px text-[11px] font-medium text-violet-300 ring-1 ring-violet-500/25"
          title="Deterministic engineering rules and a search over one dimension; every fix is confirmed by rebuilding the part">Rules, verified</span>
      </div>
      <div className="mt-1.5 text-[12px] leading-snug text-slate-300" data-testid="review-summary">
        {r.issues === 0 ? (strength ? "No check has a warning or failure; the load you analysed is below." : "No warnings or failures are left.")
          : `${r.issues} check${r.issues === 1 ? " needs" : "s need"} attention: ${parts.join(", ")}.`}
      </div>
      {r.auto > 0 && (
        <button disabled={!!busy} onClick={() => fixChecks()} data-testid="fix-all"
          className="mt-2 inline-flex h-7 items-center gap-1.5 rounded-md bg-accent px-2.5 text-[12px] font-semibold text-on-accent transition hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">
          {fixing === "*" ? <Loader2 size={12} className="animate-spin" /> : <Wrench size={12} />}
          {fixing === "*" ? "Fixing, rebuilding, re-checking…" : `Fix ${r.auto === 1 ? "it" : `all ${r.auto}`} and re-check`}{fixing === "*" && <Elapsed />}
        </button>
      )}
      {(r.items.length > 0 || strength) && (
        <div className="mt-2.5 space-y-2.5 border-t border-white/[0.06] pt-2.5">
          {strength && <StrengthItem s={strength} />}
          {r.items.map((i) => (
            <div key={i.id} data-testid={`review-item-${i.id}`}>
              <div className="flex items-center gap-1.5 text-[12px] font-medium text-slate-200">
                {i.status === "fail" ? <XCircle size={12} className="shrink-0 text-red-400" /> : <AlertTriangle size={12} className="shrink-0 text-amber-400" />}
                {i.title}
              </div>
              <FixOptions item={i} />
            </div>
          ))}
        </div>
      )}
      {r.issues > 0 && (
        <p className="mt-2.5 text-[11px] leading-snug text-slate-500">
          Each fix is the smallest change to one dimension that passes its check. The part is rebuilt and every check run again;
          a fix is kept only if its check passes and no other check gets worse. Fixes that change how the part fits others are left to you.
        </p>
      )}
      {last && (
        <div className="mt-2.5 border-t border-white/[0.06] pt-2" data-testid="review-last">
          <div className="text-[12px] font-semibold text-slate-300">
            Last fix{last.version ? <span className="ml-1 font-mono text-slate-400">→ v{last.version}</span> : <span className="ml-1 text-slate-400">: nothing was changed</span>}
          </div>
          {last.outcome.steps.length > 0 && (
            <div className="mt-1 font-mono text-[11px] text-accent-soft">{last.outcome.steps.map((s) => s.text).join(" · ")}</div>
          )}
          <FixTable outcome={last.outcome} />
        </div>
      )}
    </div>
  );
}
