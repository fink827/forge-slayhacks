"use client";

import { Loader2 } from "lucide-react";
import { Elapsed } from "../Assistant";
import { checkHeadline } from "./CheckHead";
import type { StrengthRun } from "./SystemsDialogs";

const TONE: Record<string, string> = { pass: "text-emerald-300", warn: "text-amber-300", fail: "text-red-300", unknown: "text-slate-300" };
const WORD: Record<string, string> = { pass: "Pass", warn: "Warning", fail: "Fail", unknown: "Not checked" };

/** A finite-element check of one made part under the loads this system puts on it. It runs only when
 *  asked (seconds to a minute or more). While it runs the panel says what is being solved and counts
 *  seconds; the result opens with a one-line headline and keeps the full text under "Details". */
export function PartStrength({ run, onRun, part, material, duty }: {
  run: StrengthRun | undefined; onRun: () => void; part: string; material: string | null; duty: string | null;
}) {
  const { busy = false, check, error, packaged } = run ?? {};
  const head = check ? checkHeadline(check) : null;
  return (
    <div data-testid="sys-strength">
      <button onClick={onRun} disabled={busy} data-testid="sys-strength-run"
        className="rounded-md px-2.5 py-1 text-[12px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05] disabled:opacity-40">
        {busy ? "Analysing…" : check || (packaged && packaged.status !== "unknown") ? "Check again" : "Check strength"}
      </button>
      {busy && (
        <p role="status" className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[12px] leading-snug text-slate-300" data-testid="sys-strength-progress">
          <Loader2 size={12} className="animate-spin text-accent" />
          <span>Meshing and solving {part}{material ? ` (${material})` : ""} under the loads {duty ? `this ${duty.replace(/_/g, " ")} puts` : "the machine puts"} on it…</span>
          <Elapsed />
        </p>)}
      {!check && packaged && !busy && <PackagedResult p={packaged} />}
      {!check && !packaged && !error && !busy && <p className="mt-1 text-[11px] leading-snug text-slate-500">
        Finite-element analysis of this part under the weights and reactions the machine puts on it. Takes seconds to minutes.</p>}
      {error && <p role="alert" className="mt-1.5 text-[12px] text-red-300">{error}</p>}
      {check && (
        <div className="mt-2 rounded-md bg-white/[0.03] p-2 ring-1 ring-white/[0.06]" data-testid="sys-strength-result">
          <div className="flex items-baseline gap-2 text-[12px]">
            <span className={`font-semibold ${TONE[check.status] ?? "text-slate-300"}`}>{WORD[check.status] ?? check.status}</span>
            <span className="text-slate-500">{check.basis}</span>
          </div>
          {head && <p className="mt-1 text-[13px] font-medium leading-snug text-slate-100" data-testid="sys-strength-headline">{head}</p>}
          {(() => {
            const body = (<>
              <p className="mt-1 text-[12px] leading-snug text-slate-300">{check.detail}</p>
              {check.formula && <p className="mt-1 font-mono text-[11px] leading-snug text-slate-500">{check.formula}</p>}
              {check.assumptions && check.assumptions.length > 0 && (
                <p className="mt-1 text-[11px] leading-snug text-slate-500">Assumes: {check.assumptions.join("; ")}.</p>)}
            </>);
            return head ? (
              <details className="mt-1" data-testid="sys-strength-details">
                <summary className="cursor-pointer text-[11px] text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/60">Details</summary>
                {body}
              </details>) : body;
          })()}
        </div>
      )}
    </div>
  );
}

/** What the build package's strength run said about this part. A part it could not analyse is "Not checked", with the
 *  reason, never a pass; one it did analyse gets the verdict and the safety factor, and the full text is a click away. */
function PackagedResult({ p }: { p: NonNullable<StrengthRun["packaged"]> }) {
  const word = WORD[p.status] ?? p.status;
  const done = p.status !== "unknown" && p.safety_factor !== null;
  return (
    <div className="mt-2 rounded-md bg-white/[0.03] p-2 ring-1 ring-white/[0.06]" data-testid="sys-strength-packaged">
      <div className="flex items-baseline gap-2 text-[12px]">
        <span className={`font-semibold ${TONE[p.status] ?? "text-slate-300"}`}>{word}</span>
        <span className="text-slate-500">from the build package&apos;s strength run</span>
      </div>
      <p className="mt-1 text-[13px] font-medium leading-snug text-slate-100" data-testid="sys-strength-packaged-line">
        {done ? `${word} · safety factor ${+p.safety_factor!.toPrecision(3)} against ${+p.target_sf.toPrecision(3)} asked` : `Not checked: ${p.why ?? "no reason was given"}`}
      </p>
      {done && <p className="mt-1 text-[11px] leading-snug text-slate-500">&ldquo;Check again&rdquo; runs it here and shows the full text.</p>}
    </div>
  );
}
