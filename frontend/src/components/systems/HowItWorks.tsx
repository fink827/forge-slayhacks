"use client";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ArrowLeft, ArrowRight, Lightbulb, Loader2, Pause, Play, X } from "lucide-react";
import clsx from "clsx";
import { howOf, type How, type HowStep, type HowWord } from "@/lib/how";
import { RunClock } from "@/lib/runClock";
import { reducedMotion } from "@/lib/store/util";
import { systems, type SysBuild } from "@/lib/systems";

const none = () => () => undefined;

/** The machine on screen being explained: which step, and the clock that turns it while a step says so. */
export function useHow(build: SysBuild | null, request: string | null) {
  const [open, setOpen] = useState<{ build: SysBuild; how: How | null; clock: RunClock | null; ready: boolean; met: boolean; error?: string } | null>(null);
  const [at, setAt] = useState(0);
  const on = open && open.build === build ? open : null;      // another machine on screen: it is closed
  const step: HowStep | null = on?.how?.steps[at] ?? null;
  const clock = on?.clock ?? null, ready = !!on?.ready;
  const current = useRef<RunClock | null>(null);

  const start = useCallback(() => {
    if (!build) return;
    setAt(0);
    setOpen({ build, how: null, clock: null, ready: false, met: false });
    const put = (v: Partial<NonNullable<typeof open>>) => setOpen((o) => (o && o.build === build ? { ...o, ...v } : o));
    howOf(build.spec, request).then((how) => {
      const own = build.run?.motion ?? null, motion = own ?? how.hand;
      if (!motion) { put({ how, ready: true }); return; }
      const c = new RunClock(motion);
      if (motion.kind === "swing") c.value = motion.open ?? 0;
      // as with "Run it": a machine with a duty had the room round its turning parts checked when it was built, and one turned
      // by hand has it checked with the steps. Any other is stepped through first, so nothing is shown passing through a part
      if (!own || build.spec.duty) { put({ how, clock: c, ready: true }); return; }
      put({ how, clock: c });
      systems.motion(build.spec).then((r) => { c.learn(r.check); put({ ready: true, met: r.check?.status === "collision" }); },
        () => put({ clock: null, ready: true }));
    }, (e) => put({ error: e instanceof Error ? e.message : String(e) }));
  }, [build, request]);
  const close = useCallback(() => setOpen(null), []);

  // it turns by itself on the steps that are about turning, and waits on the others
  const move = !!step?.move;
  useEffect(() => {
    if (!clock || !ready) return;
    if (move && !reducedMotion()) clock.play(); else clock.pause();
  }, [clock, ready, move, at]);
  useEffect(() => { current.current = clock; return () => { current.current?.pause(); }; }, [clock]);
  useEffect(() => {
    const hide = () => { if (document.hidden) current.current?.pause(); };
    document.addEventListener("visibilitychange", hide);
    return () => document.removeEventListener("visibilitychange", hide);
  }, []);
  const n = on?.how?.steps.length ?? 0;
  const go = useCallback((to: number) => setAt(Math.min(Math.max(to, 0), Math.max(n - 1, 0))), [n]);
  return { open: !!on, how: on?.how ?? null, error: on?.error, step, at, n, clock, ready, met: !!on?.met, start, close, go };
}
export type HowView = ReturnType<typeof useHow>;

/** The way in, at the top of the Machine tab. */
export function HowButton({ onOpen, disabled, onNear }: { onOpen: () => void; disabled: boolean; onNear: () => void }) {
  return (
    <div className="border-b border-white/[0.07] p-2 lg:p-3">
      <button onClick={onOpen} onPointerEnter={onNear} disabled={disabled} data-testid="sys-how"
        className="flex w-full items-center gap-3 rounded-lg bg-white/[0.04] px-3 py-2 text-left ring-1 ring-white/10 hover:bg-white/[0.08] disabled:opacity-50">
        <Lightbulb size={18} aria-hidden className="shrink-0 text-accent" />
        <span className="min-w-0 flex-1">
          <span className="block text-[14px] font-semibold text-slate-50">How it works</span>
          <span className="hidden text-[12px] leading-snug text-slate-400 lg:block">A few short steps on the 3D view, from what turns first to what holds it together</span>
        </span>
        <ArrowRight size={16} aria-hidden className="shrink-0 text-slate-400" />
      </button>
    </div>
  );
}

export function Words({ words }: { words: HowWord[] }) {
  if (!words.length) return null;
  return (
    <dl className="space-y-0.5 text-[12px] leading-snug text-slate-400" data-testid="how-words">
      {words.map((w) => <div key={w.word}><dt className="inline font-semibold text-slate-200">{w.word}:</dt> <dd className="inline">{w.means}</dd></div>)}
    </dl>
  );
}

/** One step at a time, where the machine's buttons were. */
export function HowBar({ view, onClose }: { view: HowView; onClose: () => void }) {
  const { how, error, step, at, n, clock, ready, met, go } = view;
  const playing = useSyncExternalStore(clock?.subscribe ?? none, () => !!clock?.playing, () => false);
  const stopped = useSyncExternalStore(clock?.subscribe ?? none, () => !!clock?.stopped, () => false);
  const head = useRef<HTMLHeadingElement>(null), box = useRef<HTMLDivElement>(null);
  useEffect(() => { head.current?.focus({ preventScroll: true }); }, [how]);
  useEffect(() => { box.current?.scrollTo({ top: 0 }); }, [at]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || t?.closest("input, textarea, select, [role=tablist], [role=dialog]")) return;
      if (e.key === "ArrowRight") go(at + 1);
      else if (e.key === "ArrowLeft") go(at - 1);
      else if (e.key === "Escape") onClose();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [at, go, onClose]);

  const small = "hit-44v flex h-9 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-3 text-[13px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]";
  const last = at === n - 1;
  return (
    <section aria-label="How it works" data-testid="how-bar" data-at={how ? at + 1 : 0} data-step={step?.id} className="shrink-0 border-t border-white/[0.07] bg-panel">
      <div className="flex gap-1 px-2 pt-2 lg:px-3" aria-hidden>
        {how?.steps.map((s, i) => <span key={s.id} className={clsx("h-1 flex-1 rounded-full", i <= at ? "bg-accent" : "bg-white/10")} />)}
      </div>
      {/* on a desktop the text keeps one height, so the machine above it doesn't jump from step to step */}
      <div ref={box} className="max-h-[38vh] overflow-y-auto px-3 pb-1 pt-2 lg:h-[11.5rem] lg:max-h-none lg:px-4" tabIndex={-1}>
        {error ? <p role="alert" className="py-2 text-[14px] text-red-200">The steps could not be made: {error} <button onClick={view.start} className="text-accent underline-offset-2 hover:underline">Try again</button></p>
          : !step ? <p role="status" className="flex items-center gap-2 py-2 text-[14px] text-slate-300"><Loader2 size={14} aria-hidden className="animate-spin text-accent" />Looking at how this machine works…</p>
          : <div className="mx-auto max-w-[46rem]">
              <div aria-live="polite" aria-atomic="true">
                <h2 ref={head} tabIndex={-1} data-testid="how-title" className="text-[17px] font-semibold leading-snug text-slate-50 outline-none">
                  <span className="mr-2 align-[1px] text-[12px] font-normal tabular-nums text-slate-400">{at + 1} of {n}<span className="sr-only">: </span></span>{step.title}</h2>
                <div className="mt-1 space-y-1 text-[14px] leading-snug text-slate-200" data-testid="how-say">{step.say.map((t) => <p key={t}>{t}</p>)}</div>
                {step.words.length > 0 && <div className="mt-2 border-l-2 border-white/15 pl-2.5"><Words words={step.words} /></div>}
              </div>
              {step.move && met && stopped && <p className="mt-2 text-[13px] text-amber-200" data-testid="how-met">It stops here because two parts meet. Close this and press Run it to see which.</p>}
            </div>}
      </div>
      <div className="flex items-center gap-2 p-2 lg:px-3">
        <button onClick={onClose} data-testid="how-close" className={small}><X size={14} aria-hidden />Close</button>
        {step?.move && clock && (
          <button onClick={() => (playing ? clock.pause() : clock.play())} disabled={!ready} data-testid="how-play" className={clsx(small, "w-[6.5rem]")}>
            {!ready ? <><Loader2 size={14} aria-hidden className="animate-spin" />Checking</> : playing ? <><Pause size={14} aria-hidden />Pause</> : <><Play size={14} aria-hidden />Turn it</>}</button>)}
        <div className="ml-auto flex gap-2">
          <button onClick={() => go(at - 1)} disabled={!at} aria-label="Previous step" data-testid="how-back" className={clsx(small, "disabled:opacity-35")}><ArrowLeft size={14} aria-hidden /><span className="max-sm:hidden">Back</span></button>
          <button onClick={() => (last ? onClose() : go(at + 1))} disabled={!step} data-testid="how-next"
            className="hit-44v flex h-9 w-24 items-center justify-center gap-1.5 rounded-md bg-accent text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-50">
            {last ? "Done" : <>Next<ArrowRight size={14} aria-hidden /></>}</button>
        </div>
      </div>
    </section>
  );
}
