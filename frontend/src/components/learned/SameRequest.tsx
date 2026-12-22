"use client";
import { useCallback, useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Check, Pause, Play, RotateCcw, RotateCw, X } from "lucide-react";
import clsx from "clsx";
import { ageSolids, type AgeAnswer, type AgeRequest, type Ages } from "@/lib/learned";
import type { AgesStage } from "./agesStage";

/** From where each request's machines are seen best: degrees round them and above them. */
const LOOKS: Record<string, { az: number; el: number }> = {
  p30: { az: -58, el: 34 }, p09: { az: -62, el: 16 }, p31: { az: -70, el: 38 },
};
const LOOK = { az: -55, el: 26 };

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const mark = (right: boolean, size: number) => right
  ? <Check size={size} strokeWidth={2.5} className="shrink-0 text-emerald-300" aria-hidden />
  : <X size={size} strokeWidth={2.5} className="shrink-0 text-red-300" aria-hidden />;

function verdict(a: AgeAnswer): string {
  if (a.kind === "unread") return "Can’t be read";
  if (a.kind === "unbuilt") return "Can’t be built";
  if (a.kind === "declined") return a.right ? "Right to say no" : "Wrong to say no";
  return a.right ? "Matches" : "Wrong";
}

/** What stands in the window where no machine can: the model's own words. */
function Words({ a, wide }: { a: AgeAnswer; wide: boolean }) {
  if (a.kind === "declined") return (
    <div className="grid h-full place-items-center px-4 text-center">
      <p className="max-w-[24ch] text-[13px] leading-snug text-slate-300 sm:text-[15px]"><span className="block text-[22px] font-semibold text-slate-50 sm:text-[28px]">No.</span>&ldquo;{a.said}&rdquo;</p>
    </div>
  );
  return (
    <div className="h-full overflow-hidden px-3 pt-3 sm:px-4 sm:pt-4">
      <p className={clsx("whitespace-pre-line break-words font-mono text-[11px] leading-[1.6] text-slate-400 sm:line-clamp-[11] sm:text-[12px]", wide ? "line-clamp-[5]" : "line-clamp-[8]")}>{a.text.replace(/\n\s*\n/g, "\n")}{a.cut && "…"}</p>
    </div>
  );
}

/** One request and the model's first answer to it at every age, side by side in 3D. One canvas lies behind all of them. */
export default function SameRequest({ data, notes, children }: { data: Ages; /** Per age, beside its name. */ notes: (string | null)[]; children?: ReactNode }) {
  const [k, setK] = useState(0);
  const [moved, setMoved] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const [failed, setFailed] = useState<"solids" | "view" | null>(null);
  const [tries, setTries] = useState(0);
  const [near, setNear] = useState(false);
  const [seen, setSeen] = useState(false);
  const [playing, setPlaying] = useState(true);
  const row = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const windows = useRef<(HTMLDivElement | null)[]>([]);
  const stage = useRef<AgesStage | null>(null);
  const x: AgeRequest = data.requests[k];

  const place = useCallback(() => {
    const el = row.current;
    if (!el || !stage.current) return;
    const o = el.getBoundingClientRect();
    stage.current.place(o.width, o.height, windows.current.map((w) => {
      if (!w) return null;
      const r = w.getBoundingClientRect();
      return { x: r.left - o.left, y: r.top - o.top, w: r.width, h: r.height };
    }));
  }, []);

  useEffect(() => {
    if (still()) setPlaying(false);
    const el = row.current!;
    const close = new IntersectionObserver(([e]) => { if (e.isIntersecting) setNear(true); }, { rootMargin: "600px" });
    const on = new IntersectionObserver(([e]) => setSeen(e.isIntersecting));      // off the screen nothing is drawn
    const size = new ResizeObserver(place);
    close.observe(el); on.observe(el); size.observe(el);
    return () => { close.disconnect(); on.disconnect(); size.disconnect(); stage.current?.dispose(); stage.current = null; };
  }, [place]);

  useEffect(() => {
    if (!near) return;
    let live = true;
    setFailed(null);
    void (async () => {
      let solids;
      try {
        solids = await Promise.all(x.answers.map(async (a) => (a.kind === "built" ? { solids: await ageSolids(`${x.id}-${a.age}`), focus: a.focus ?? [] } : null)));
      } catch { if (live) setFailed("solids"); return; }
      try {
        const { AgesStage } = await import("./agesStage");
        if (!live || !canvas.current) return;
        stage.current ??= new AgesStage(canvas.current);
        (canvas.current as HTMLCanvasElement & { __ages?: AgesStage }).__ages = stage.current;      // the browser tests read it
        stage.current.show(solids, LOOKS[x.id] ?? LOOK);
        place();
        setShown(x.id);
      } catch { if (live) setFailed("view"); }
    })();
    return () => { live = false; };
  }, [near, x, tries, place]);

  const ready = shown === x.id;
  useEffect(() => {
    if (playing && seen && ready) stage.current?.play(); else stage.current?.pause();
  }, [playing, seen, ready]);
  useEffect(() => {          // the next request's machines are fetched ahead
    const next = data.requests[k + 1];
    if (!ready || !next) return;
    const t = setTimeout(() => next.answers.forEach((a) => { if (a.kind === "built") void ageSolids(`${next.id}-${a.age}`).catch(() => {}); }), 1200);
    return () => clearTimeout(t);
  }, [ready, k, data]);

  const drag = (e: PointerEvent<HTMLDivElement>) => { if (e.buttons & 1 && e.currentTarget.hasPointerCapture(e.pointerId)) stage.current?.turn(e.movementX * 0.5); };
  const wide = (i: number) => i === 0 && data.ages.length % 2 === 1;      // on a phone, two beside each other: an odd one gets a row
  const solid = x.answers.some((a) => a.kind === "built");
  const small = "hit-44v grid h-8 w-9 place-items-center rounded-md text-slate-200 ring-1 ring-inset ring-white/15 hover:bg-white/[0.05]";
  return (
    <div data-testid="ages" data-shown={ready ? x.id : undefined}>
      <ul aria-label="Requests" className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:px-0">
        {data.requests.map((r, i) => (
          <li key={r.id} className="shrink-0">
            <button type="button" aria-pressed={i === k} onClick={() => { setK(i); setMoved(true); }} data-testid={`ages-pick-${r.id}`}
              className={clsx("hit-44v flex items-center gap-2.5 rounded-md px-3 py-2 text-[13px] leading-tight ring-1 ring-inset",
                i === k ? "bg-raised text-slate-50 ring-accent" : "text-slate-300 ring-white/10 hover:bg-white/[0.04] hover:text-slate-100")}>
              {r.title}<span className="flex gap-0.5" aria-hidden>{r.answers.map((a) => <span key={a.age}>{mark(a.right, 12)}</span>)}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="sr-only" role="status">{moved ? `${x.title}. ${x.answers.map((a, i) => `${data.ages[i].label}: ${verdict(a)}`).join(". ")}.` : ""}</p>
      <p className="mt-4 max-w-[90ch] text-[16px] leading-snug text-slate-50 sm:text-[18px]" data-testid="ages-request">&ldquo;{x.request}&rdquo;</p>

      <div ref={row} className="relative mt-4 overflow-hidden rounded-lg ring-1 ring-white/[0.08]">
        <canvas ref={canvas} aria-hidden className={clsx("pointer-events-none absolute inset-0 h-full w-full transition-opacity duration-200", ready && solid ? "opacity-100" : "opacity-0")} />
        <ol className={clsx("relative grid grid-cols-2", data.ages.length === 3 ? "lg:grid-cols-3" : "lg:grid-cols-4")}>
          {x.answers.map((a, i) => (
            <li key={a.age} data-testid={`ages-${a.age}`} data-right={a.right}
              className={clsx("flex min-w-0 flex-col border-white/[0.08]", i > 0 && "lg:border-l", i > 0 && i % 2 !== data.ages.length % 2 && "border-l", i > (data.ages.length % 2 ? 0 : 1) && "border-t lg:border-t-0",
                wide(i) && "col-span-2 lg:col-span-1")}>
              <h3 className="px-3 pt-3 text-[13px] font-semibold text-slate-100 sm:px-4 sm:text-[15px]">{data.ages[i].label}
                {notes[i] && <span className="block text-[11px] font-normal text-slate-400 sm:ml-2 sm:inline sm:text-[12px]">{notes[i]}</span>}</h3>
              <div ref={(el) => { windows.current[i] = el; }}
                {...(a.kind === "built" ? { role: "img", "aria-label": `3D view: ${a.parts} ${a.parts === 1 ? "part" : "parts"}, ${a.size_mm?.join(" by ")} mm. ${verdict(a)}. ${a.line}` } : {})}
                onPointerDown={(e) => { if (a.kind === "built") e.currentTarget.setPointerCapture(e.pointerId); }} onPointerMove={drag}
                className={clsx("touch-pan-y sm:h-[244px]", wide(i) && a.kind !== "built" ? "h-[112px]" : "h-[170px]", a.kind === "built" && "cursor-grab select-none active:cursor-grabbing")}>
                {a.kind !== "built" && <Words a={a} wide={wide(i)} />}
              </div>
              <div className="px-3 pb-3 pt-1.5 sm:px-4 sm:pb-4" data-testid="ages-verdict">
                <p className={clsx("flex items-center gap-1.5 text-[15px] font-semibold leading-tight sm:text-[18px]", a.right ? "text-emerald-300" : "text-red-300")}>{mark(a.right, 20)}{verdict(a)}</p>
                <p className="mt-1 text-[12px] leading-snug text-slate-300 sm:text-[13px]">{a.line}</p>
              </div>
            </li>
          ))}
        </ol>
        {failed && (
          <p role="alert" className="border-t border-white/[0.08] px-4 py-2.5 text-[13px] text-slate-300">
            {failed === "view" ? "This browser can’t draw the 3D models. " : "The 3D models did not load. "}
            <button type="button" onClick={() => setTries((n) => n + 1)} className="underline underline-offset-2 hover:text-slate-50">Try again</button>
          </p>
        )}
      </div>

      <div className="mt-3 flex flex-wrap items-start gap-x-5 gap-y-3 sm:flex-row-reverse">
        <div className={clsx("flex gap-2", !solid && "max-sm:hidden sm:invisible")} role="group" aria-label="The 3D views">
          <button type="button" className={small} onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause the machines" : "Run the machines"} data-testid="ages-play">{playing ? <Pause size={14} /> : <Play size={14} />}</button>
          <button type="button" className={small} onClick={() => stage.current?.turn(-30)} aria-label="Turn all to the left"><RotateCw size={14} /></button>
          <button type="button" className={small} onClick={() => stage.current?.turn(30)} aria-label="Turn all to the right"><RotateCcw size={14} /></button>
        </div>
        <p className="min-w-0 flex-1 basis-[300px] text-[12px] leading-relaxed text-slate-400">{children}</p>
      </div>
      <details className="mt-3 text-[12px]" data-testid="ages-answers">
        <summary className="cursor-pointer text-slate-300 hover:text-slate-100">Read the answers, word for word</summary>
        <div className={clsx("mt-3 grid gap-4 sm:grid-cols-2", data.ages.length === 3 ? "lg:grid-cols-3" : "lg:grid-cols-4")}>
          {x.answers.map((a, i) => (
            <div key={a.age} className="min-w-0">
              <p className="font-semibold text-slate-100">{data.ages[i].label}</p>
              <pre tabIndex={0} aria-label={`The answer, ${data.ages[i].label.toLowerCase()}`} className="mt-2 max-h-[260px] overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-panel px-3 py-2.5 font-mono text-[11.5px] leading-[1.6] text-slate-200 ring-1 ring-white/[0.06]">{a.text}{a.cut && "…"}</pre>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}
