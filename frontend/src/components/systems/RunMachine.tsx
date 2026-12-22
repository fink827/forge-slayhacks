"use client";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Loader2, Pause, Play, Wrench, X } from "lucide-react";
import clsx from "clsx";
import { ApiError } from "@/lib/api";
import { RunClock, shownSpeed } from "@/lib/runClock";
import { fmtVal, systems, type SysBuild, type SysCheck, type SysFix, type SysFixChoice, type SysMotion, type SysRunCheck, type SysRunMotion } from "@/lib/systems";
import { checkName } from "./checkNames";

/** off: as built. waiting: the check comes first. stopped: at the angle where two parts meet. */
export type RunPhase = "off" | "waiting" | "playing" | "paused" | "stopped";
const none = () => () => undefined;

interface Answer { check: SysRunCheck | null; row: SysCheck | null; error?: string }
/** The search for a change that clears a collision. */
export type FixState = { state: "searching" } | { state: "done"; fix: SysFix } | { state: "error"; why: string };
const why = (e: unknown) => (e instanceof ApiError ? e.message : String(e));
/** The last few of something kept by the build it is about: a run's result stays a check of that model after the run. */
const kept = <T,>(m: ReadonlyMap<SysBuild, T>, b: SysBuild, v: T | null) => {
  const n = new Map(m);
  n.delete(b);
  if (v) n.set(b, v);
  return n.size > 21 ? new Map([...n].slice(-21)) : n;
};

/** The machine on screen running: its clock, and what the server found when it stepped the solids through the same motion.
 *  `request`: what the machine was asked to be, when it was: a fix leaves the sizes it states alone. */
export function useMachineRun(build: SysBuild | null, request: string | null = null) {
  const [live, setLive] = useState<{ build: SysBuild; clock: RunClock } | null>(null);
  const [found, setFound] = useState<ReadonlyMap<SysBuild, Answer>>(new Map());
  const [fixes, setFixes] = useState<ReadonlyMap<SysBuild, FixState>>(new Map());
  const clock = live && live.build === build ? live.clock : null;      // another model on screen: it is not running
  const answer = (build && found.get(build)) ?? null;
  const state = useSyncExternalStore<RunPhase>(clock?.subscribe ?? none, () => (!clock ? "off" : clock.playing ? "playing" : clock.stopped ? "stopped" : "paused"), () => "off");
  const on = useRef<RunClock | null>(null);
  useEffect(() => { on.current = clock; return () => { on.current?.pause(); }; }, [clock]);

  const repair = useCallback((b: SysBuild) => {
    setFixes((m) => kept(m, b, { state: "searching" }));
    systems.motionFix(b.spec, request).then((fix) => setFixes((m) => kept(m, b, { state: "done", fix })),
      (e) => setFixes((m) => kept(m, b, { state: "error", why: why(e) })));
  }, [request]);
  const ask = useCallback((b: SysBuild, c: RunClock, first: boolean) => {
    setFound((m) => kept(m, b, null));
    systems.motion(b.spec).then((r) => {
      setFound((m) => kept(m, b, { check: r.check, row: r.row }));
      c.learn(r.check);
      if (r.check?.status === "collision") repair(b);
    }, (e) => setFound((m) => kept(m, b, { check: null, row: null, error: why(e) })))
      .finally(() => { if (first && on.current === c) c.play(); });
  }, [repair]);
  const start = useCallback((from: number) => {
    if (!build?.run?.motion) return;
    if (clock) { clock.play(); return; }
    const c = new RunClock(build.run.motion);
    if (c.motion.kind === "swing") c.value = from;
    setLive({ build, clock: c });
    // a machine with a duty had the room round its turning parts checked when it was built, so it runs at once. Of any
    // other nothing is known yet: it is stepped through first, so that nothing is ever shown passing through a part
    const first = !build.spec.duty;
    if (!first) c.play();
    ask(build, c, first);
  }, [build, clock, ask]);
  const stop = useCallback(() => { setLive(null); }, []);
  // gears turn between plates that hide them, so in a machine that has some the still parts are drawn see-through
  const gears = !!clock?.motion.groups.some((g) => g.mesh);
  const [solid, setSolid] = useState(false);

  useEffect(() => {
    const hide = () => { if (document.hidden) on.current?.pause(); };
    document.addEventListener("visibilitychange", hide);
    return () => document.removeEventListener("visibilitychange", hide);
  }, []);

  const phase: RunPhase = clock && state !== "playing" && !answer && build && !build.spec.duty ? "waiting" : state;
  return { clock, phase, check: answer?.check ?? null, row: answer?.row ?? null, error: answer?.error,
    fix: (build && answer?.check?.status === "collision" && fixes.get(build)) || null, searchAgain: () => { if (build) repair(build); },
    start, stop, gears, solid, setSolid, again: () => { if (clock && build) ask(build, clock, false); } };
}
export type MachineRun = ReturnType<typeof useMachineRun>;

/** The clock's value for text: about ten times a second while it runs, at once when it stops. */
function useShown(clock: RunClock | null): number {
  const last = useRef({ at: 0, value: clock?.value ?? 0 });
  const read = () => {
    if (!clock) return 0;
    const t = performance.now();
    if (!clock.playing || t - last.current.at > 90) last.current = { at: t, value: clock.value };
    return last.current.value;
  };
  return useSyncExternalStore(clock?.subscribe ?? none, read, () => 0);
}

/** "Run it", "Pause": the first of the three things to do with a machine. Without a motion it says why there is nothing to run. */
export function RunButton({ run, pose, still, onPaused, className }: {
  run: MachineRun; pose: number; /** Why this machine has nothing that turns. */ still?: string | null; onPaused: (value: number) => void; className?: string;
}) {
  const { phase, clock } = run;
  const playing = phase === "playing", waiting = phase === "waiting";
  return (
    <button onClick={() => { if (playing && clock) { clock.pause(); onPaused(clock.value); } else run.start(pose); }} disabled={waiting || !!still} data-testid="sys-run" title={still ?? undefined}
      className={clsx("flex h-11 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-4 text-[14px] font-semibold transition-colors",
        still ? "bg-white/[0.05] text-slate-500" : phase === "off" ? "bg-accent text-on-accent hover:bg-accent-hover" : "bg-raised text-slate-50 ring-1 ring-accent/60 hover:bg-accent/15", className)}>
      {waiting ? <Loader2 size={16} className="animate-spin text-accent" /> : playing ? <Pause size={16} className="text-accent" fill="currentColor" />
        : <Play size={16} fill="currentColor" className={phase === "off" ? "" : "text-accent"} />}
      {waiting ? "Checking" : playing ? "Pause" : "Run it"}
    </button>
  );
}

const named = (label: string) => (/^ISO \d/.test(label) ? "A screw" : label);
/** Nothing met, but a motor was left out of the motion: that is no "clear". */
const partly = (check: SysRunCheck) => check.status === "unknown" && check.headline.startsWith("What was turned ran into nothing");
/** What the run found, in a few words: the whole sentence is in the panel, one click away. */
function verdict(check: SysRunCheck | null, error: string | undefined, waiting: boolean, still: SysRunMotion["left_out"] = []): string {
  if (check?.status === "clear") return "It runs: no part hits another";
  if (check?.status === "collision") return check.clash ? `${named(check.clash.a_label)} hits ${named(check.clash.b_label).replace(/^A screw$/, "a screw")}` : "Two parts collide";
  if (check && partly(check) && still.length) return still.length === 1 ? `${still[0].labels[0]} was not turned` : `${still.length} motors were not turned`;
  if (check) return "Not settled";
  if (error) return "Motion not checked";
  return waiting ? "Checking the way before it moves" : "Checking that no parts meet";
}
/** What the verdict holds for, when that is less than one would think. */
function limit(check: SysRunCheck | null, still: SysRunMotion["left_out"] = []): string | null {
  if (check && partly(check) && still.length) return "What was turned hit nothing";
  return check?.status === "clear" && /every motor by the same angle/.test(check.headline) ? "With every motor turned by the same angle" : null;
}
/** How fast, in one figure, and whether it is shown at that speed. */
function pace(m: SysRunMotion): string | null {
  const { slower } = shownSpeed(m), last = [...m.speeds].reverse().find((s) => s.rpm != null);
  const at = m.ground && m.speed_m_s != null ? `${fmtVal(m.speed_m_s)} m/s` : last ? `${last.label} ${rpm(last.rpm!)} rev/min` : null;
  return at && (slower === 1 ? `${at}, real speed` : slower ? `${at}, shown ${slower}× slower` : at);
}

/** On the view while the machine runs: the verdict, never cut short, and in small what it holds for or how fast it runs. Everything else about the run opens in the panel, beside the machine. */
export function RunStrip({ run, open, onOpen, onReset, className }: { run: MachineRun; open: boolean; onOpen: () => void; onReset: () => void; className?: string }) {
  const { clock, phase, check, error } = run;
  if (!clock) return null;
  const still = clock.motion.left_out, holds = limit(check, still), fast = check?.status === "collision" ? null : pace(clock.motion);
  return (
    <div data-testid="sys-run-strip" className={clsx("flex items-center gap-1 rounded-lg bg-raised/90 pl-3 pr-1 text-[13px] text-slate-200 shadow-lg ring-1", check?.status === "collision" ? "ring-red-400/50" : "ring-white/[0.08]", className)}>
      <p role="status" data-testid="sys-run-check" data-status={check?.status ?? (error ? "error" : "waiting")} className="flex min-w-0 flex-auto items-start gap-2 py-1.5 leading-snug">
        {check || error ? <span aria-hidden className={clsx("mt-[5px] h-2 w-2 shrink-0 rounded-full", check ? DOT[check.status] : DOT.unknown)} /> : <Loader2 size={13} aria-hidden className="mt-0.5 shrink-0 animate-spin text-accent" />}
        <span className="min-w-0">
          <span aria-hidden={!!check || undefined} data-testid="sys-run-verdict" className={clsx("block break-words font-medium", check?.status === "collision" ? "text-red-200" : "text-slate-50")}>{verdict(check, error, phase === "waiting", still)}</span>
          {holds ? <span aria-hidden className="block text-[12px] text-slate-400">{holds}</span>
            : fast && <span className="hidden text-[12px] text-slate-400 sm:block">{fast}</span>}
        </span>
        {check && <span className="sr-only">{check.status === "collision" ? "Parts collide: " : ""}{check.headline}</span>}
      </p>
      <button onClick={onOpen} aria-expanded={open} data-testid="sys-run-more" className="hit-44v shrink-0 rounded-md px-2 py-1 text-[12px] text-accent-soft hover:text-slate-50">{open ? "Less" : "Details"}</button>
      <button onClick={onReset} title="Stop, and show it as built" aria-label="Stop, and show it as built" data-testid="sys-run-reset"
        className="hit-44v grid h-8 w-7 shrink-0 place-items-center rounded-md text-slate-400 hover:text-slate-50"><X size={14} /></button>
    </div>
  );
}

/** The gripper's range by hand. While the machine runs the slider goes with it; taking hold of it pauses the machine. */
export function PoseSlider({ motion, pose, clock, onPose }: { motion: SysMotion; pose: number; clock: RunClock | null; onPose: (v: number) => void }) {
  const running = useShown(clock);
  const at = Math.min(clock ? running : pose, motion.max);
  return (
    <>
      <label className="flex items-center gap-2" title={motion.note}>{motion.label}
        {/* no step while it runs: the angle where the fingers touch lies between two of them, and the browser would
            round the thumb to one and take the fingers off the object again */}
        <input type="range" min={motion.min} max={motion.max} step={clock ? "any" : motion.max / 100} value={at}
          onChange={(e) => { const v = Number(e.target.value); clock?.set(v); onPose(clock ? clock.value : v); }}
          aria-label={motion.label} data-testid="sys-pose" className="w-20 lg:w-28 accent-[var(--color-accent)]" />
      </label>
      <span className="w-10 text-right font-mono tabular-nums text-slate-400" data-testid="sys-pose-value">{clock ? at.toFixed(1) : fmtVal(at)}{motion.unit}</span>
    </>
  );
}

const rpm = (x: number) => (x >= 100 ? x.toFixed(0) : x.toFixed(1));

/** The numbers of the running machine. They change all the time, so a screen reader is not told of each. */
function Live({ m, clock, phase, free }: { m: SysRunMotion; clock: RunClock; phase: RunPhase; free: boolean }) {
  const value = useShown(clock);
  const { perSecond, slower } = useMemo(() => shownSpeed(m), [m]);
  if (m.kind === "swing") {
    return (
      <div data-testid="sys-run-live">
      <div className="flex items-baseline justify-between gap-3 font-mono tabular-nums">
        <span className="font-sans text-slate-300">{clock.closed && m.object ? `On the ${fmtVal(m.object.width_mm)} mm object` : clock.closed ? "Closed" : "Fingers open by"}</span>
        <span className="text-slate-100">{value.toFixed(1)}°{clock.closed && m.object && m.grip_n ? ` · ${m.grip_n.toFixed(1)} N` : ""}</span>
      </div>
      <p className="mt-0.5 text-[11px] text-slate-400">{m.speed_from}</p>
      </div>
    );
  }
  return (
    <div data-testid="sys-run-live">
      {m.speeds.map((s) => {
        const deg = value * s.per_unit;
        return (
          <div key={s.label} className="flex items-baseline justify-between gap-3 font-mono tabular-nums">
            <span className="min-w-0 truncate font-sans text-slate-300">{s.label}
              {s.rpm == null && Math.abs(s.per_unit - 1) > 1e-9 && <span className="text-slate-400"> · {s.per_unit < 1 ? `1 turn for ${fmtVal(1 / s.per_unit)}` : `${fmtVal(s.per_unit)} turns for 1`}</span>}</span>
            <span className="shrink-0 text-slate-100">
              {s.rpm != null && <>{rpm(s.rpm)} rev/min<span className="text-slate-500"> · </span></>}
              {free ? `${Math.abs(deg).toFixed(1)}°` : `${Math.abs(deg / 360).toFixed(s.rpm == null ? 2 : 1)} turns`}
            </span>
          </div>
        );
      })}
      {m.ground && m.speed_m_s != null && (
        <div className="flex items-baseline justify-between gap-3 font-mono tabular-nums">
          <span className="font-sans text-slate-300">Drives at</span>
          <span className="text-slate-100">{fmtVal(m.speed_m_s)} m/s<span className="text-slate-500"> · </span>{Math.abs(value * m.ground.mm_per_unit / 1000).toFixed(2)} m</span>
        </div>
      )}
      <p className="mt-0.5 text-[11px] text-slate-400" data-testid="sys-run-speed">
        {slower === 1 ? "Shown at its real speed" : slower ? `Shown ${slower}× slower than it runs`
          : phase === "stopped" || free ? "The design gives no speed" : `The design gives no speed; shown with ${m.of_label} at ${fmtVal(Math.round(perSecond / 6 * 10) / 10)} rev/min`}
      </p>
    </div>
  );
}

const DOT = { clear: "bg-emerald-400", collision: "bg-red-400", unknown: "bg-slate-600 ring-1 ring-slate-400" };

/** After a collision: the changes that were proven to clear it, one click each; or that none was found. */
function Fix({ fix, locked, onApply, onAgain }: { fix: FixState; locked: boolean; onApply: (c: SysFixChoice) => void; onAgain: () => void }) {
  const r = fix.state === "done" ? fix.fix : null;
  return (
    <div className="mt-2 border-t border-white/[0.07] pt-2" data-testid="sys-fix" data-state={fix.state}>
      <div role="status">
        {fix.state === "searching" && (
          <p className="flex items-start gap-2 text-slate-200"><Loader2 size={12} className="mt-0.5 shrink-0 animate-spin text-accent" />
            <span>Looking for a fix…<span className="block text-[11px] text-slate-400">FORGE changes one number at a time, rebuilds the machine, runs every check and turns it all the way again. Usually under a minute.</span></span></p>)}
        {fix.state === "error" && <p className="text-slate-200">The search for a fix did not finish: {fix.why} <button onClick={onAgain} className="text-accent underline-offset-2 hover:underline">Search again</button></p>}
        {r && <p className={r.choices.length ? "flex items-center gap-1.5 font-medium text-slate-100" : "text-slate-200"} data-testid="sys-fix-headline">
          {r.choices.length > 0 && <Wrench size={13} className="text-accent" />}{r.choices.length === 1 ? "Fix it" : r.choices.length ? "Fix it: any one of these clears it" : r.headline}</p>}
      </div>
      {r && r.choices.length > 0 && (
        <ul className="mt-1.5 space-y-1.5">
          {r.choices.map((c, i) => (
            <li key={c.text + c.number}>
              <button onClick={() => onApply(c)} disabled={locked} data-testid={`sys-fix-${i}`}
                className={clsx("block w-full rounded-md px-2.5 py-1.5 text-left transition-colors disabled:opacity-50",
                  i === 0 ? "bg-accent text-on-accent hover:bg-accent-hover" : "bg-white/[0.04] text-slate-100 ring-1 ring-accent/40 hover:bg-white/[0.08]")}>
                <span className="block text-[13px] font-semibold">{c.text}</span>
                <span className={clsx("block text-[11px]", i === 0 ? "" : "text-slate-300")}>{c.result[0].toUpperCase() + c.result.slice(1)}</span>
              </button>
              <p className="mt-0.5 px-2.5 text-[11px] text-slate-400">{c.number}{c.also && `. ${c.also}`}</p>
            </li>))}
        </ul>)}
      {r?.stated && (
        <p className="mt-1 text-slate-300" data-testid="sys-fix-stated">{r.stated.text} would do it ({r.stated.number}), but {r.stated.why}. FORGE does not change that: it is yours to decide.</p>)}
      {r && !r.choices.length && r.failing.length > 0 && (
        <p className="mt-1 text-[11px] text-slate-400" data-testid="sys-fix-failing">It already fails {r.failing.join(", ")} as it stands, and a change would have to clear that too.</p>)}
      {r && !r.finished && !r.choices.length && <button onClick={onAgain} className="mt-1 text-[11px] text-accent underline-offset-2 hover:underline">Search again</button>}
      {r && (
        <details className="mt-1 text-[11px] text-slate-400" data-testid="sys-fix-details">
          <summary className="cursor-pointer text-accent">What FORGE tried</summary>
          <div className="mt-1 max-h-32 space-y-1 overflow-y-auto pr-1" tabIndex={0} role="group" aria-label="What FORGE tried">
            <p>{r.looked} number{r.looked === 1 ? "" : "s"} of this design looked at; {r.rebuilt} change{r.rebuilt === 1 ? "" : "s"} rebuilt and checked. Ordinary code, no AI.</p>
            {r.tried.map((t) => <p key={t.text}><span className="text-slate-200">{t.text}</span>: no. {t.why}.</p>)}
          </div>
        </details>)}
    </div>
  );
}

/** Everything about the run: what turns and how fast, what the solids met on the way, and the fix when two of them collide. */
export function RunPanel({ run, locked, onApply, className }: { run: MachineRun; locked: boolean; onApply: (c: SysFixChoice) => void; className: string }) {
  const { clock, phase, check, error } = run;
  if (!clock) return null;
  const m = clock.motion;
  return (
    <section aria-label="The machine running" data-testid="sys-run-panel"
      className={clsx("rounded-lg bg-white/[0.03] p-3 text-[12px] leading-snug text-slate-300 ring-1 ring-white/[0.08]", className)}>
      <p className={clsx("text-[13px]", check?.status === "collision" ? "text-red-200" : "text-slate-100")}>
        {check ? check.headline
          : error ? <>The motion was not checked: {error} <button onClick={run.again} className="text-accent-soft underline-offset-2 hover:underline">Check it again</button></>
          : "FORGE steps the solids through this motion to see whether any two meet."}
      </p>
      {run.fix && phase !== "waiting" && <Fix fix={run.fix} locked={locked} onApply={onApply} onAgain={run.searchAgain} />}
      {phase !== "waiting" && <div className="mt-2 border-t border-white/[0.07] pt-2"><Live m={m} clock={clock} phase={phase} free={!!check?.free} /></div>}
      {m.assumed.map((a) => <p key={a} className="mt-1 text-[11px] text-amber-200" data-testid="sys-run-assumed">{a}</p>)}
      {check && (
        <details className="mt-1.5 text-[11px] text-slate-400" data-testid="sys-run-details">
          <summary className="cursor-pointer text-accent-soft">How this was found</summary>
          <div className="mt-1 max-h-60 space-y-1 overflow-y-auto pr-1" tabIndex={0} role="group" aria-label="How this was found">
            {[...new Set([...check.lines, ...m.how, m.speed_from, ...m.still, ...(m.object ? [m.object.note] : m.no_object ? [m.no_object] : [])])].map((l) => <p key={l}>{l}</p>)}
            <p>Worked out from the parts&apos; shapes and how they are joined, then measured on the solids. It is listed under Checks as &ldquo;{run.row && checkName(run.row)}&rdquo;.</p>
          </div>
        </details>
      )}
    </section>
  );
}
