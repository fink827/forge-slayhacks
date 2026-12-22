"use client";
// The one-minute tour's caption and its controls. It sits in the root layout, so it stays while the tour moves between
// pages. It takes its own strip at the bottom of the screen (tour.css): it covers nothing it talks about.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { usePathname, useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, Loader2, Pause, Play, X } from "lucide-react";
import { endTour, prepare, startTour, tourStore } from "@/lib/tour";
import { Left, STEPS, type Hands, type Picture } from "./steps";
import "./tour.css";

/** Long enough to look and to read at an ordinary pace, whatever the step itself took. */
/** The longest a page the tour opened may take to show, and the longest any one step may take altogether (a server that has never
 *  been asked builds two machines and a guide in it). Past either the step is shown as failed, never waited on. */
const OPENS = 30_000, STEP_LIMIT = 480_000;
const dwell = (words: string) => Math.max(6000, 3000 + 300 * words.split(/\s+/).length);

export default function Tour() {
  const on = useSyncExternalStore(tourStore.subscribe, tourStore.on, () => false);
  // /?tour=1 starts it; the address is put right at once, so a reload after leaving does not start it again
  useEffect(() => {
    if (window.location.pathname === "/" && new URLSearchParams(window.location.search).get("tour") === "1") {
      window.history.replaceState(null, "", "/");
      startTour();
    }
  }, []);
  return on ? <Running /> : null;
}

function Running() {
  const router = useRouter();
  const path = (usePathname() ?? "/").replace(/(.)\/$/, "$1");
  const [at, setAt] = useState(0);
  const [tries, setTries] = useState(0);        // the same step again (after an error)
  const [shown, setShown] = useState<{ at: number; words: string; failed?: boolean; picture?: Picture } | null>(null);
  const [paused, setPaused] = useState(false);
  const [slow, setSlow] = useState(false);
  const expected = useRef(path);
  const was = useRef(path);          // the path this component last saw: a page the tour opened is waited for until it has
  const bar = useRef<HTMLElement>(null), next = useRef<HTMLButtonElement>(null);
  const step = STEPS[at], last = at === STEPS.length - 1;
  const ready = shown?.at === at ? shown : null;

  const go = useCallback((to: number) => { if (to >= 0 && to < STEPS.length) { setShown(null); setSlow(false); setAt(to); } }, []);
  const leave = useCallback(() => {
    const inBar = bar.current?.contains(document.activeElement);
    endTour();
    // the focus was on a button that is gone: it goes to the page's own heading
    if (inBar) requestAnimationFrame(() => { const h1 = document.querySelector<HTMLElement>("h1"); h1?.setAttribute("tabindex", "-1"); h1?.focus({ preventScroll: true }); });
  }, []);

  // a box a step opened does not stay over the next one, or behind a visitor who leaves
  useEffect(() => () => document.querySelector<HTMLElement>('[data-testid="drive-close"]')?.click(), [at]);

  // ---- the step itself
  useEffect(() => {
    let over = false;      // left by Next, Back, Leave: what it was still doing stops at its next wait
    let stuck = false;     // took longer than any step can: it is shown as failed, and what it was doing stops too
    const hands: Hands = {
      ahead: prepare(),
      live: () => { if (over || stuck) throw new Left(); },
      // A page the tour opens is only moved on from once this component has seen it open: a second push made before that
      // would find the first path "not expected" and end the tour (a slow computer saw that, going Back through a machine)
      go: async (href) => {
        const to = href.split("?")[0];
        expected.current = to;
        router.push(href);
        const t0 = Date.now();
        while (was.current !== to) {
          hands.live();
          if (Date.now() - t0 > OPENS) throw new Error("the page did not open");
          await new Promise((r) => setTimeout(r, 30));
        }
      },
    };
    const late = setTimeout(() => setSlow(true), 2000);
    // no step waits for ever: whatever it is waiting for, it is shown as failed when its time is used up
    let cut = 0;
    const watchdog = new Promise<never>((_, no) => { cut = window.setTimeout(() => { stuck = true; no(new Error("the step took too long")); }, STEP_LIMIT); });
    Promise.race([STEPS[at].run(hands), watchdog]).then(
      (got) => { if (!over) setShown(typeof got === "string" ? { at, words: got } : { at, ...got }); },
      (e) => { if (!over && !(e instanceof Left)) setShown({ at, words: "This step could not be shown. The page is still yours: try it again, or go on.", failed: true }); },
    ).finally(() => { clearTimeout(late); clearTimeout(cut); if (!over) setSlow(false); });
    return () => { clearTimeout(late); clearTimeout(cut); over = true; };
  }, [at, tries, router]);

  // ---- moving on by itself, only once the step is on screen; Pause keeps what is left of the reading time
  const left = useRef(0);
  useEffect(() => { left.current = ready ? dwell(ready.words) : 0; }, [ready]);
  const moving = !!ready && !ready.failed && !paused && !last;
  useEffect(() => {
    if (!moving) return;
    const t0 = Date.now();
    const t = setTimeout(() => go(at + 1), left.current);
    return () => { clearTimeout(t); left.current -= Date.now() - t0; };
  }, [moving, at, go]);

  // ---- what the step talks about is outlined; the page is told a tour is on, and how much room its strip takes
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.tour = step.id;
    const mark = () => {
      const now = document.querySelector(step.at);
      document.querySelectorAll("[data-tour-at]").forEach((n) => { if (n !== now) n.removeAttribute("data-tour-at"); });
      now?.setAttribute("data-tour-at", "");
    };
    mark();
    const t = setInterval(mark, 200);
    return () => { clearInterval(t); document.querySelectorAll("[data-tour-at]").forEach((n) => n.removeAttribute("data-tour-at")); };
  }, [step]);
  useEffect(() => {
    const root = document.documentElement, node = bar.current!;
    const size = () => root.style.setProperty("--tour-h", `${node.offsetHeight}px`);
    size();
    const watch = new ResizeObserver(size);
    watch.observe(node);
    next.current?.focus({ preventScroll: true });
    return () => { watch.disconnect(); delete root.dataset.tour; root.style.removeProperty("--tour-h"); };
  }, []);

  // ---- the visitor comes first: Escape leaves, a hand on the page pauses, going elsewhere ends it
  useEffect(() => {
    const ours = (e: Event) => bar.current?.contains(e.target as Node);
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); leave(); return; }
      if (e.isTrusted && !ours(e) && !["Tab", "Shift", "Control", "Alt", "Meta"].includes(e.key)) setPaused(true);
    };
    const hand = (e: Event) => { if (e.isTrusted && !ours(e)) setPaused(true); };
    const hidden = () => { if (document.hidden) setPaused(true); };
    window.addEventListener("keydown", keys, true);
    window.addEventListener("pointerdown", hand, true);
    window.addEventListener("wheel", hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", keys, true);
      window.removeEventListener("pointerdown", hand, true);
      window.removeEventListener("wheel", hand, true);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [leave]);
  useEffect(() => {
    if (path === was.current) return;
    was.current = path;
    if (path !== expected.current) leave();
  }, [path, leave]);

  const words = ready?.words ?? "";
  const view = ready?.picture ? document.querySelector('[data-testid="systems"] main') : null;
  const btn = "hit-44v flex h-9 items-center justify-center gap-1.5 rounded-md px-2.5 text-[13px] text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.06] disabled:opacity-35";
  return (
    <section ref={bar} aria-label="One-minute tour" data-testid="mtour" data-step={at + 1} data-id={step.id} data-state={ready ? (ready.failed ? "failed" : "shown") : "working"} data-paused={paused || undefined}
      onKeyDown={(e) => { if (e.key === "ArrowRight") go(at + 1); else if (e.key === "ArrowLeft") go(at - 1); }}
      className="fixed inset-x-0 bottom-0 z-[60] border-t border-accent/60 bg-raised text-slate-100 shadow-[0_-8px_24px_-12px_rgb(0_0_0/0.7)]">
      <div aria-hidden className="h-[3px] w-full bg-white/[0.07]">
        {ready && !ready.failed && !last && <i key={at} className="mtour-time block h-full origin-left bg-accent"
          style={{ animationDuration: `${dwell(words)}ms`, animationPlayState: paused ? "paused" : "running" }} />}
      </div>
      <div className="mx-auto flex max-w-[1320px] flex-col gap-x-5 gap-y-2 px-3 pb-[max(0.5rem,env(safe-area-inset-bottom))] pt-2 lg:flex-row lg:items-center lg:px-6 lg:py-3">
        <p className="flex min-h-[2.75rem] min-w-0 flex-1 items-center gap-3 text-[15px] leading-snug lg:min-h-0 lg:text-[18px]">
          <span className="shrink-0 font-mono text-[12px] tabular-nums text-slate-400" data-testid="mtour-count">{at + 1}/{STEPS.length}</span>
          <span data-testid="mtour-caption" aria-hidden className="min-w-0 text-pretty">
            {ready ? words : <span className="flex items-center gap-2 text-slate-400">{slow && <><Loader2 size={15} className="animate-spin text-accent motion-reduce:animate-none" />The server is working on it…</>}</span>}
          </span>
        </p>
        <div className="flex shrink-0 items-center justify-end gap-2" role="group" aria-label="Tour controls">
          {paused && !last && <span className="mr-auto text-[12px] text-amber-200 lg:mr-1" data-testid="mtour-paused">Paused</span>}
          <button type="button" onClick={() => go(at - 1)} disabled={at === 0} data-testid="mtour-back" className={btn}><ArrowLeft size={14} aria-hidden />Back</button>
          {!last && <button type="button" onClick={() => setPaused((p) => !p)} data-testid="mtour-pause" className={`${btn} w-[6.25rem]`}>
            {paused ? <Play size={13} aria-hidden /> : <Pause size={13} aria-hidden />}{paused ? "Resume" : "Pause"}</button>}
          {ready?.failed && <button type="button" onClick={() => { setShown(null); setTries(tries + 1); }} data-testid="mtour-again" className={btn}>Try again</button>}
          <button ref={next} type="button" onClick={() => (last ? leave() : go(at + 1))} data-testid="mtour-next"
            className="hit-44v flex h-9 w-[5.5rem] items-center justify-center gap-1.5 rounded-md bg-accent px-3 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">
            {last ? "Done" : <>Next<ArrowRight size={14} aria-hidden /></>}</button>
          <button type="button" onClick={leave} aria-label="Leave the tour" title="Leave the tour (Escape)" data-testid="mtour-leave" className={`${btn} w-9 px-0`}><X size={16} aria-hidden /></button>
        </div>
      </div>
      {view && ready?.picture && createPortal(
        <figure className="absolute inset-0 z-30 flex flex-col bg-ground p-3 lg:p-6" data-testid="mtour-picture">
          {/* eslint-disable-next-line @next/next/no-img-element -- one small picture, made ahead */}
          <img src={ready.picture.src} alt="" width={960} height={640} className="min-h-0 w-full flex-1 object-contain" />
          <figcaption className="text-center">
            <span className="block text-[17px] font-semibold text-slate-50 lg:text-[22px]">{ready.picture.title}</span>
            <span className="mt-1 block text-[13px] text-slate-400">{ready.picture.note}</span>
          </figcaption>
        </figure>, view)}
      <p role="status" aria-live="polite" aria-atomic="true" className="sr-only" data-testid="mtour-said">{ready ? `Tour step ${at + 1} of ${STEPS.length}. ${words}` : ""}</p>
    </section>
  );
}
