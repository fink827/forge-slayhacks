"use client";
import clsx from "clsx";
import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Pause, Play, SkipForward, Square } from "lucide-react";
import { useForge } from "@/lib/store";
import { saveTourFile } from "@/lib/store/tour";

/** Seconds since `t0`, counted on screen (a real count, never an estimate) and kept from a screen reader. */
function Since({ t0 }: { t0: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(id); }, []);
  return <span aria-hidden className="font-mono tabular-nums" data-testid="tour-elapsed">{Math.max(0, (now - t0) / 1000).toFixed(0)} s</span>;
}

/** The guided demo's caption and its controls, on the Parts page and, for the Systems step, on the Systems page.
 *  It stands in the page's flow, between the toolbar and the view, so it never lies over what a step is about.
 *  Every control is a button: Tab reaches it, Enter or Space presses it. The first one takes the focus when the
 *  caption appears, so the keyboard is on the controls from the start. */
export default function TourCaption() {
  const { tour, stopTour, newDesign, tourNext, tourBack, tourPause, tourSkip } = useForge();
  const fine = useForge((s) => (s.tour?.kind === "short" && s.sim.ask ? (s.sim.ask.answer === null ? "running" : s.sim.ask.ok ? "done" : "failed") : null));
  const first = useRef<HTMLButtonElement>(null);
  const shown = !!tour;
  const closing = !!tour?.closing;
  useEffect(() => {     // the closing card does not take the focus from a field the visitor is typing in: a space would press New design
    const at = document.activeElement;
    if (shown && !(closing && (at instanceof HTMLTextAreaElement || at instanceof HTMLInputElement))) first.current?.focus({ preventScroll: true });
  }, [shown, closing]);
  if (!tour) return null;
  const leave = () => {
    const { page, navigate } = useForge.getState();
    stopTour();
    if (page === "systems") navigate?.("/parts");
    void newDesign();
  };
  const btn = "hit-44v flex h-7 shrink-0 items-center gap-1 rounded px-1.5 text-[12px] sm:px-2 font-medium ring-1 ring-white/10 transition-colors";
  const quiet = clsx(btn, "text-slate-200 hover:bg-white/[0.08]");
  return (
    <div className="pointer-events-auto relative z-30 shrink-0 border-b border-white/10 bg-raised px-3 py-2 text-[13px] text-slate-100 shadow-lg"
         data-testid="tour-caption" data-kind={tour.kind ?? "full"} data-paused={tour.paused ? "true" : "false"}>
      <div className="mx-auto flex max-w-[1100px] flex-col gap-2 md:flex-row md:items-start md:gap-3">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <span className="mt-px shrink-0 rounded bg-accent px-1.5 py-0.5 font-mono text-[12px] font-semibold text-on-accent" data-testid="tour-step">{tour.closing ? "Done" : `${tour.step}/${tour.total}`}</span>
          <span className="min-w-0 flex-1">
            {/* announced by TourAnnouncer (root layout), which outlives the move between pages; this copy is for the eye */}
            <span aria-hidden="true" data-testid="tour-text">{tour.caption}</span>
            {tour.note && <span className="mt-1 block text-[12px] text-slate-400" data-testid="tour-note" aria-live="off">{tour.note}</span>}
            {tour.waiting && !tour.closing && (
              <span className="mt-1 block text-[12px] text-sky-200" data-testid="tour-wait" aria-live="off">
                Computing on the server now: {tour.waiting.what}. <Since t0={tour.waiting.since} /> so far.
              </span>
            )}
            {tour.nextQueued && !tour.closing && (
              <span className="mt-1 block text-[12px] text-slate-400" data-testid="tour-next-queued">Next is pressed: the demo goes on as soon as the server has answered this request, which cannot be dropped.</span>
            )}
            {tour.paused && !tour.closing && (
              <span className="mt-1 block text-[12px] text-amber-200" data-testid="tour-paused">Paused on this step. A request already sent still finishes; nothing new starts until Resume or Next.</span>
            )}
            {tour.closing && fine === "running" && (
              <span className="mt-1 block text-[12px] text-sky-200" data-testid="tour-fine">The fine strength check is still running; its answer will appear in the Strength tab. Closing this card stops it.</span>
            )}
            {tour.closing && fine === "failed" && (
              <span className="mt-1 block text-[12px] text-amber-200" data-testid="tour-fine">The fine strength check did not finish; the reason is in the conversation.</span>
            )}
            {tour.closing && fine === "done" && (
              <span className="mt-1 block text-[12px] text-slate-400" data-testid="tour-fine">The fine strength check has finished: its answer is in the Strength tab and in the conversation.</span>
            )}
          </span>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1 sm:gap-1.5" role="group" aria-label="Guided demo controls">
          {tour.download && (
            <button onClick={saveTourFile} data-testid="tour-download" className={quiet} title={`Saves ${tour.download}, the file this step checked`}>
              <Download size={12} />Download STEP
            </button>
          )}
          {tour.closing ? (
            <>
              <button ref={first} onClick={leave} data-testid="tour-new"
                      className={clsx(btn, "bg-accent text-on-accent ring-0 hover:bg-accent-hover")}>New design</button>
              <button onClick={stopTour} className={quiet}><Square size={11} />Close</button>
            </>
          ) : (
            <>
              <button onClick={tourBack} disabled={!tour.canBack} data-testid="tour-back" className={clsx(quiet, "disabled:opacity-40 disabled:hover:bg-transparent")}
                      title={tour.canBack ? "Shows the step before again, without computing it again" : "Back is not offered here: the step before cannot be shown again without computing it again, or a request is still out"}>
                <ChevronLeft size={13} />Back
              </button>
              <button ref={first} onClick={tourPause} data-testid="tour-pause" className={quiet}
                      title={tour.paused ? "Goes on with the demo" : "Stays on this step until Resume or Next"}>
                {tour.paused ? <Play size={12} /> : <Pause size={12} />}{tour.paused ? "Resume" : "Pause"}
              </button>
              <button onClick={tourNext} data-testid="tour-next" className={quiet} title="Goes on to the next step now">
                Next<ChevronRight size={13} />
              </button>
              <button onClick={tourSkip} data-testid="tour-skip" className={quiet} title="Shows the closing card; a strength check the demo started is stopped">
                <SkipForward size={12} />Skip to the end
              </button>
              <button onClick={stopTour} data-testid="tour-stop" className={clsx(btn, "text-slate-300 hover:bg-white/[0.08] hover:text-slate-100")}
                      title="Leaves the demo; a strength check it started is stopped, a part being built is still finished"><Square size={11} />Stop</button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
