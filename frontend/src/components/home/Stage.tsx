"use client";
import { useEffect, useRef, useState, type RefObject } from "react";
import Link from "next/link";
import { ArrowRight, Pause, Play } from "lucide-react";
import clsx from "clsx";
import { LOOKS, MACHINES, type MachineId } from "@/lib/homeMachines";
import type { Stage as Engine } from "@/lib/stage";
import { RUNS } from "@/components/made/live";

/** The machine a visitor has asked for: being written while there is no `file` yet, then its parts, still being checked. */
export interface Mine { parts: number; file: string | null }

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The machine that moves. First its picture, so that there is something to see at once; then, when the page has nothing better
 *  to do, the solids themselves on a canvas that lies behind the whole first screen (`field`), so that nothing is cut off. */
export default function Stage({ field, mine, peek }: { field: RefObject<HTMLElement | null>; mine: Mine | null; peek: { id: MachineId } | null }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const spot = useRef<HTMLDivElement>(null);
  const engine = useRef<Engine | null>(null);
  const [at, setAt] = useState<MachineId>(MACHINES[0].id);
  const [live, setLive] = useState(false);
  const [running, setRunning] = useState(false);
  const wanted = useRef(true);      // the visitor has not paused it
  const inView = useRef(true);

  useEffect(() => {
    let gone = false, undo = () => undefined as void;
    const start = async () => {
      let Stage: typeof import("@/lib/stage").Stage;
      try { ({ Stage } = await import("@/lib/stage")); } catch { return; }        // the picture stays
      if (gone || !canvas.current || !spot.current || !field.current) return;
      const c = canvas.current, box = spot.current, all = field.current;
      let s: Engine;
      try {
        s = new Stage(c, LOOKS, {
          onShown: (id) => { if (id !== "mine") setAt(id as MachineId); },
          onTurn: () => {   // the next of the three, unless the visitor is writing
            if (all.contains(document.activeElement) && document.activeElement instanceof HTMLTextAreaElement) return;
            const i = MACHINES.findIndex((m) => m.id === s.state.id);
            void s.show(MACHINES[(i + 1) % MACHINES.length].id).catch(() => undefined);
          },
        });
      } catch { return; }          // no WebGL: the picture stays
      engine.current = s;
      (c as HTMLCanvasElement & { __forgeStage?: Engine }).__forgeStage = s;       // read by the browser tests and the still pictures
      const place = () => {
        const a = all.getBoundingClientRect(), b = box.getBoundingClientRect();
        s.place(a.width, a.height, { x: b.left - a.left, y: b.top - a.top, w: b.width, h: b.height }, Math.min(window.devicePixelRatio, a.width > 1600 ? 1.5 : 2));
      };
      const sized = new ResizeObserver(place);
      sized.observe(all); sized.observe(box);
      let other = false;       // a machine of the wall further down is moving: one at a time
      const go = () => { const on = wanted.current && inView.current && !document.hidden && !other; if (on) s.play(); else s.pause(); };
      const beside = (e: Event) => { other = (e as CustomEvent<boolean>).detail; go(); };
      window.addEventListener(RUNS, beside);
      const seen = new IntersectionObserver(([e]) => { inView.current = e.isIntersecting; go(); }, { threshold: 0.05 });
      seen.observe(box);
      document.addEventListener("visibilitychange", go);
      undo = () => { sized.disconnect(); seen.disconnect(); document.removeEventListener("visibilitychange", go); window.removeEventListener(RUNS, beside); s.dispose(); engine.current = null; };
      try {
        await s.show(MACHINES[0].id, true);
        if (gone) return;
        place(); setLive(true);
        wanted.current = !still();
        setRunning(wanted.current); go();
      } catch { /* the picture stays */ }
    };
    // after the page can be used: the code and the first machine are about 350 kB
    const idle = window.requestIdleCallback ?? ((f: () => void) => window.setTimeout(f, 300));
    const id = idle(() => void start(), { timeout: 1500 });
    return () => { gone = true; (window.cancelIdleCallback ?? window.clearTimeout)(id); undo(); };
  }, [field]);

  // the picture stays under the scene until that has faded in: with neither, the first thing seen would be a dark shape
  const [over, setOver] = useState(false);
  useEffect(() => {
    if (!live) return;
    const t = window.setTimeout(() => setOver(true), 700);
    return () => window.clearTimeout(t);
  }, [live]);

  // the visitor's own machine takes the place of the examples while it is being made
  const was = useRef(false);
  useEffect(() => {
    const s = engine.current;
    if (!s || !live) return;
    if (mine) {
      was.current = true;
      if (!mine.file) { s.touring = false; return; }       // the machine there stays, dimmed, until theirs has parts
      const bytes = Uint8Array.from(atob(mine.file), (c) => c.charCodeAt(0));
      void s.mine(bytes.buffer).catch(() => undefined);
    } else if (was.current) { was.current = false; void s.show(at).catch(() => undefined); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `at` is only where to go back to
  }, [mine, live]);

  const pick = (id: MachineId) => {
    const s = engine.current;
    if (!s) { setAt(id); return; }
    s.touring = false;
    void s.show(id, !running).catch(() => undefined);
  };
  useEffect(() => {
    if (peek && !mine) pick(peek.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when something is pointed at
  }, [peek]);
  const toggle = () => {
    const s = engine.current;
    if (!s) return;
    wanted.current = !running; setRunning(!running);
    if (running) s.pause(); else s.play();
  };
  const drag = useRef<{ x: number; y: number } | null>(null);
  const m = MACHINES.find((x) => x.id === at)!;

  return (
    <>
      <canvas ref={canvas} aria-hidden data-testid="home-canvas" data-live={live || undefined}
        className={clsx("pointer-events-none absolute inset-0 h-full w-full transition-opacity duration-500 motion-reduce:transition-none [mask-image:linear-gradient(to_bottom,black_82%,transparent)]",
          !live ? "opacity-0" : mine && !mine.file ? "opacity-55" : "opacity-100")} />
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div ref={spot} role="img" data-testid="home-stage" data-machine={mine ? (mine.file ? "mine" : "none") : at}
          aria-label={mine ? (mine.file ? `Your machine, ${mine.parts} ${mine.parts === 1 ? "part" : "parts"}, being checked. Drag to turn it.` : "Your machine will stand here.")
            : `${m.n.name}, ${m.n.parts} parts, drawn from FORGE's own CAD${running ? " and moving as its motors turn it" : ""}. Drag to turn it.`}
          className="relative min-h-0 flex-1 cursor-grab touch-pan-y select-none active:cursor-grabbing"
          onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId); }}
          onPointerMove={(e) => { const d = drag.current; if (!d) return; engine.current?.turn(e.clientX - d.x, e.pointerType === "touch" ? 0 : e.clientY - d.y); drag.current = { x: e.clientX, y: e.clientY }; }}
          onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
          {!over && !mine && (
            // eslint-disable-next-line @next/next/no-img-element -- one small picture of the same solids from the same place, with its size given
            <img src={`/home/${at}.webp`} alt="" width={900} height={900} fetchPriority="high" draggable={false} className="pointer-events-none absolute inset-0 h-full w-full object-contain" />
          )}
        </div>
        <div className="relative flex flex-wrap items-center justify-center gap-x-1 gap-y-1 pb-1 text-[13px]">
          {mine && <p className="py-2 text-slate-300" data-testid="home-mine">{mine.file ? "Your machine. FORGE is checking it now." : "Your machine will stand here."}</p>}
          <div hidden={!!mine} role="group" aria-label="Machine shown" className="flex items-center [&[hidden]]:hidden rounded-lg bg-panel/80 p-0.5 ring-1 ring-white/[0.08]">
            {MACHINES.map((x) => (
              <button key={x.id} onClick={() => pick(x.id)} aria-pressed={x.id === at} data-testid={`home-show-${x.id}`}
                className={clsx("hit-44v whitespace-nowrap rounded-md px-2.5 py-1 transition-colors", x.id === at ? "bg-white/10 text-slate-50" : "text-slate-400 hover:text-slate-100")}>{x.tab}</button>
            ))}
          </div>
          {!mine && <><button onClick={toggle} disabled={!live} aria-label={running ? "Pause the machine" : "Run the machine"} data-testid="home-run"
            className="hit-44v grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:text-slate-100 disabled:opacity-0">{running ? <Pause size={14} /> : <Play size={14} />}</button>
          <Link href={`${m.href}&play=1`} data-testid="home-open" className="hit-44v flex items-center gap-1 rounded-lg px-2 py-1 font-medium text-accent-soft hover:text-slate-50">Open it<ArrowRight size={14} /></Link></>}
        </div>
      </div>
    </>
  );
}
