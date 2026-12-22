"use client";
import clsx from "clsx";
import { useEffect, useRef, useState } from "react";
import { Loader2, X } from "lucide-react";
import { useForge } from "@/lib/store";

/** Seconds since `t0`, counted on screen and kept from a screen reader (it would be read out every second). */
function Since({ t0 }: { t0: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(id); }, []);
  const s = Math.max(0, (now - t0) / 1000);
  return <span aria-hidden className="font-mono text-slate-400" data-testid="ask-elapsed">{s.toFixed(0)} s</span>;
}

/** "about 45 s": a measured time passed on without digits it does not have. */
const about = (s: number) => `about ${s < 20 ? Math.max(1, Math.round(s)) : 5 * Math.round(s / 5)} s`;

/** A strength question asked in the chat ("will it hold 5 kg?"), shown where the user is: in the Strength tab, which the
 *  question opens, and in the conversation. While the fine check runs it gives the coarse mesh's first estimate, named
 *  as one; then the written answer takes its place (in the conversation the answer is the new message itself, so the
 *  card goes). The region is always there (empty and out of sight between questions), so a screen reader hears each
 *  change, as with the tab's other results. */
export function AskCard({ where }: { where: "fea" | "chat" }) {
  const ask = useForge((s) => s.sim.ask), project = useForge((s) => s.project), build = useForge((s) => s.build);
  const setSim = useForge((s) => s.setSim);
  const box = useRef<HTMLDivElement>(null);
  const a = ask && project?.id === ask.projectId && build?.spec_hash === ask.hash ? ask : null;
  const shown = a && !a.hidden && !(where === "chat" && a.answer !== null) ? a : null;
  const stage = !shown ? "none" : shown.answer !== null ? "answer" : shown.fallback ? "fallback" : shown.estimate ? "estimate" : "running";
  // what just arrived is brought into view: the panel may be scrolled down to an older result, and is short on a phone
  useEffect(() => { if (stage !== "none") box.current?.scrollIntoView({ block: "nearest" }); }, [stage]);
  const kg = shown ? (shown.loadN / 9.81).toFixed(1) : "";
  return (
    <div ref={box} role="status" data-testid={`ask-${where}`} data-stage={stage}
      className={clsx("text-[12px] leading-snug", stage === "none" ? "sr-only" : "rounded-md p-2 ring-1", where === "fea" && stage !== "none" && "mb-3",
        stage === "answer" ? (shown!.disagree || !shown!.ok ? "bg-amber-500/10 text-amber-100 ring-amber-500/25" : "bg-white/[0.04] text-slate-200 ring-white/10")
          : "bg-sky-500/10 text-sky-100 ring-sky-500/20")}>
      {shown && stage === "running" && (
        <p className="flex items-start gap-1.5">
          <Loader2 size={12} className="mt-0.5 shrink-0 animate-spin" />
          <span>Checking {shown.loadN.toFixed(0)} N (≈ {kg} kg): a first estimate on a coarse mesh comes first, then the fine check. <Since t0={shown.startedAt} /></span>
        </p>
      )}
      {shown && stage === "fallback" && (
        <p className="flex items-start gap-1.5" data-testid="ask-fallback">
          <Loader2 size={12} className="mt-0.5 shrink-0 animate-spin" />
          <span>The fine check did not finish ({shown.fallback}). The normal mesh is being solved to answer from instead; press Run
            analysis to try the fine mesh again. <Since t0={shown.startedAt} /></span>
        </p>
      )}
      {shown && stage === "estimate" && shown.estimate && (
        <>
          <p data-testid="ask-estimate">
            <span className="font-semibold">First estimate on a coarse mesh, the fine check is running:</span>{" "}
            {shown.estimate.text}, safety factor <span className="font-semibold tabular-nums">{shown.estimate.sf.toFixed(2)}</span> under{" "}
            {shown.loadN.toFixed(0)} N (≈ {kg} kg). The coarse mesh has {shown.estimate.dofs.toLocaleString()} unknowns and took{" "}
            {shown.estimate.seconds.toFixed(0)} s. It is not the result: it is not drawn on the part, stored with the
            version or graded, and the fine mesh can read differently. The answer written into the conversation is the fine
            mesh&apos;s; it will say how this coarse figure compares, and name this verdict if the two differ.
          </p>
          <p className="mt-1 flex items-start gap-1.5 text-sky-200/90">
            <Loader2 size={12} className="mt-0.5 shrink-0 animate-spin" />
            <span>
              Fine check running. <Since t0={shown.startedAt} />
              {shown.expected && (
                <span data-testid="ask-expected"> Expect {about(shown.expected.fineS)} in all: this coarse run&apos;s time, scaled by{" "}
                  {shown.expected.runs === 1 ? "the last fine check" : `the last ${shown.expected.runs} fine checks`} timed on this server.</span>
              )}
            </span>
          </p>
        </>
      )}
      {shown && stage === "answer" && (
        <div className="flex items-start gap-2">
          <p className="flex-1" data-testid="ask-answer">
            <span className="font-semibold">{shown.ok ? "Answer to your question" : "Your question"} ({shown.loadN.toFixed(0)} N ≈ {kg} kg):</span>{" "}
            {shown.answer} <span className="text-slate-400">It is also in the Chat tab.</span>
          </p>
          <button onClick={() => setSim({ ask: { ...shown, hidden: true } })} aria-label="Hide this answer" className="hit shrink-0 text-slate-400 hover:text-slate-100"><X size={12} /></button>
        </div>
      )}
    </div>
  );
}
