"use client";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { AlertTriangle, Pause, Play, RotateCcw, StepForward, X } from "lucide-react";
import type { PlayClock } from "@/lib/playClock";
import type { SysSpec } from "@/lib/systems";
import DriveThere from "./DriveThere";

/** Longer than this at the program's own speed, and a quicker setting is offered. */
const LONG_S = 12;

/** The controls of the preview, where the machine's buttons were: the line of the program at work, each motor's steps
 *  counted as they go, and play, pause, again and close. */
export default function PlayBar({ spec, clock, still, warning, onClock, onClose }: {
  spec: SysSpec; clock: PlayClock;
  /** A path was pointed out: its preview. */
  onClock: (clock: PlayClock) => void;
  /** Reduced motion: the moves are stepped through, nothing runs by itself. */
  still: boolean;
  /** What the motion check found, when parts meet. */
  warning: string | null; onClose: () => void;
}) {
  const [, draw] = useState(0);
  useEffect(() => {
    let last = 0;
    return clock.subscribe(() => {
      const t = performance.now();
      if (clock.playing && t - last < 80) return;
      last = t;
      draw((n) => n + 1);
    });
  }, [clock]);
  useEffect(() => {
    const hide = () => { if (document.hidden) clock.pause(); };
    document.addEventListener("visibilitychange", hide);
    // nothing is paused on the way out: React mounts twice in development, and a closed preview's clock is dropped
    return () => document.removeEventListener("visibilitychange", hide);
  }, [clock]);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => { first.current?.focus(); }, []);          // once: a new path must not take the focus from its controls

  const now = clock.now(), { play } = clock;
  const state = clock.playing ? "playing" : clock.done ? "done" : "paused";
  const waits = !now.move.steps;
  const small = "hit-44v flex h-9 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[13px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]";
  return (
    <div role="group" aria-label="Preview of the program" data-testid="play-bar" data-state={state} data-t={clock.t.toFixed(2)}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}
      className="shrink-0 border-t border-white/[0.07] bg-panel">
      <div className="h-0.5 bg-white/[0.06]" aria-hidden><div className="h-full bg-accent" style={{ width: `${(100 * clock.t) / play.total_s}%` }} /></div>
      <div className="flex flex-col gap-2 p-2 lg:px-3 lg:pb-2 lg:pt-2.5">
        {warning && <p role="alert" className="flex items-start gap-2 text-[12px] text-red-200" data-testid="play-warning"><AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0 text-red-400" />Parts meet when these motors turn, and the preview draws them passing through: {warning}</p>}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex gap-2">
            {still
              ? <button ref={first} onClick={() => clock.step()} data-testid="play-step" className="hit-44v flex h-9 items-center gap-1.5 whitespace-nowrap rounded-md bg-accent px-3 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">
                  <StepForward size={14} aria-hidden />{clock.done ? "From the start" : "Next move"}</button>
              : <button ref={first} onClick={() => (clock.playing ? clock.pause() : clock.start())} data-testid="play-toggle" className="hit-44v flex h-9 w-24 items-center justify-center gap-1.5 rounded-md bg-accent text-[13px] font-semibold text-on-accent hover:bg-accent-hover">
                  {clock.playing ? <><Pause size={14} aria-hidden />Pause</> : <><Play size={14} aria-hidden />Play</>}</button>}
            {!still && <button onClick={() => clock.again(true)} data-testid="play-again" className={small}><RotateCcw size={14} aria-hidden />Again</button>}
            {!still && play.total_s > LONG_S && <button onClick={() => clock.setSpeed(clock.speed === 1 ? 3 : 1)} aria-pressed={clock.speed !== 1} data-testid="play-speed" title="Play quicker than the machine would go"
              className={clsx(small, clock.speed !== 1 && "bg-accent/15 ring-accent/60")}>3× speed</button>}
          </div>
          <p className="order-last min-w-0 basis-full text-[13px] sm:order-none sm:basis-0 sm:grow" aria-live="polite">
            <code className="font-mono text-[14px] text-slate-50" data-testid="play-line">{now.move.line}</code>
            <span className="ml-2 text-[12px] text-slate-400">{clock.done ? <>then <code className="font-mono">stop();</code> finished</> : waits ? "waiting" : ""}</span>
          </p>
          <button onClick={onClose} data-testid="play-close" className={clsx(small, "ml-auto")}><X size={14} aria-hidden />Close</button>
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-0.5 text-[12px] text-slate-400" aria-label="Motor steps in this move" data-testid="play-steps">
          {play.motors.map((name, i) => (
            <li key={name} className="tabular-nums">{name} {now.of[i]
              ? <><span className="font-mono text-slate-100">{now.sent[i].toLocaleString("en-US")}</span> of {now.of[i].toLocaleString("en-US")} steps</>
              : "still"}</li>))}
        </ul>
        {!!play.ground?.track_mm && <DriveThere spec={spec} clock={clock} still={still} onClock={onClock} />}
        <p className="text-[11px] leading-snug text-slate-400">A preview of the program on screen, worked out from its numbers. Not a test on electronics: no slip, no load.</p>
      </div>
    </div>
  );
}
