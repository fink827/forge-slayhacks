"use client";
import clsx from "clsx";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, ChevronDown, Hexagon, Loader2, RotateCcw, X } from "lucide-react";
import dynamic from "next/dynamic";
import { Fragment, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { guideOf, keepProgress, layOut, pickUp, progressOf, specKey, type Guide, type GuideScrews, type GuideStep, type LayRow } from "@/lib/guide";
import type { SysBuild } from "@/lib/systems";
import ViewNote from "../ViewNote";
import type { Phase } from "./GuideView";
import { usePartPictures } from "./partPictures";
import { checkName, checkSentence } from "./checkNames";

const GuideView = dynamic(() => import("./GuideView"), { ssr: false, loading: () => <ViewNote /> });

function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (cb) => { const m = window.matchMedia(query); m.addEventListener("change", cb); return () => m.removeEventListener("change", cb); },
    () => window.matchMedia(query).matches, () => false);
}

/** The screen stays on while the guide is open, where the browser allows it. It lets go when the page is hidden, so it is asked again after. */
function useAwake() {
  useEffect(() => {
    let lock: WakeLockSentinel | null = null, open = true;
    const ask = async () => {
      if (document.visibilityState !== "visible" || !("wakeLock" in navigator)) return;
      try { const l = await navigator.wakeLock.request("screen"); if (open) lock = l; else void l.release(); } catch { /* not allowed: the phone's own setting stands */ }
    };
    void ask();
    document.addEventListener("visibilitychange", ask);
    return () => { open = false; document.removeEventListener("visibilitychange", ask); void lock?.release().catch(() => undefined); };
  }, []);
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** "ISO 4762 M3×12" is "M3×12 screw"; the standard stands under it. */
function screwName(part: string): { name: string; standard: string } {
  const m = /^(ISO \d+)\s+(M\S+)$/.exec(part);
  return m ? { name: `${m[2]} ${m[1] === "ISO 4026" ? "set screw" : "screw"}`, standard: m[1] } : { name: part, standard: "" };
}

function Picture({ src, className }: { src?: string; className: string }) {
  // eslint-disable-next-line @next/next/no-img-element -- drawn in this browser from the part's solid (a data URL)
  return <span className={clsx("relative block shrink-0", className)}>{src && <img src={src} alt="" className="absolute inset-0 h-full w-full object-contain" />}</span>;
}

export default function BuildGuide({ build, phone, onClose }: { build: SysBuild; phone?: ReactNode; onClose: () => void }) {
  const key = useMemo(() => specKey(build.spec), [build]);
  return <Guided key={key} id={key} build={build} phone={phone} onClose={onClose} />;
}

function Guided({ id, build, phone, onClose }: { id: string; build: SysBuild; phone?: ReactNode; onClose: () => void }) {
  const [guide, setGuide] = useState<Guide | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [at, setAt] = useState(() => progressOf(id).step);         // 0: the parts laid out; 1…n: the steps; n + 1: built
  const [ticks, setTicks] = useState(() => new Set(progressOf(id).ticks));
  const [phase, setPhase] = useState<Phase>("parts");
  const [run, setRun] = useState(0);
  const still = useMedia("(prefers-reduced-motion: reduce)");
  const pictures = usePartPictures(build);
  const rows = useMemo(() => layOut(build), [build]);
  useAwake();

  useEffect(() => {
    let live = true;
    guideOf(build.spec).then((g) => { if (live) { setGuide(g); setError(null); } }, (e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [build, tries]);
  const steps = useMemo(() => (guide?.found ? guide.steps : []), [guide]);
  const n = steps.length;
  // where to open again: at this step, and from the parts once it is built
  useEffect(() => keepProgress(id, { step: n && at > n ? 0 : at, ticks: [...ticks] }), [id, at, n, ticks]);
  const place = guide ? Math.min(at, n ? n + 1 : 0) : 0;
  const step = place >= 1 && place <= n ? steps[place - 1] : null;

  const sheet = useRef<HTMLDivElement>(null), onward = useRef<HTMLButtonElement>(null);
  // the button that was pressed is gone with the page it was on: the keyboard goes on at the next one
  useEffect(() => { if (document.activeElement === document.body) onward.current?.focus({ preventScroll: true }); }, [place]);
  const go = (to: number) => { setAt(to); setPhase("parts"); setRun((r) => r + 1); sheet.current?.scrollTo({ top: 0 }); };
  const show = (p: Phase) => { setPhase(p); setRun((r) => r + 1); };
  const next = () => { if (n && place <= n) go(place + 1); };
  const back = () => { if (place > 0) go(place - 1); };

  const keys = useRef({ next, back, again: () => undefined as void, onClose });
  useEffect(() => { keys.current = { next, back, again: () => { if (step) show("parts"); }, onClose }; });
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || /^(SELECT|TEXTAREA)$/.test((e.target as HTMLElement).tagName)) return;
      const f = ({ ArrowRight: keys.current.next, ArrowLeft: keys.current.back, r: keys.current.again, Escape: keys.current.onClose } as Record<string, () => void>)[e.key];
      if (f) { e.preventDefault(); f(); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const words = step ? `Step ${place} of ${n}. ${[step.text, ...step.hints, ...step.screws.flatMap((s) => [s.text, ...s.hints])].join(" ")}`
    : place > n && n ? `All ${n} steps done.` : "Lay out your parts.";

  const top = (
    <header className="flex h-12 shrink-0 items-center gap-1 border-b border-white/[0.07] bg-panel pr-3">
      <button onClick={onClose} aria-label="Close the guide" title="Close the guide" data-testid="guide-close" className="grid h-12 w-12 shrink-0 place-items-center text-slate-300 hover:text-slate-50"><X size={20} /></button>
      <h1 className="min-w-0 flex-1 truncate text-[14px] font-semibold text-slate-100"><span className="sr-only">Build it: </span>{build.spec.name}</h1>
      {phone}
      {n > 0 && (
        <label className="relative flex h-11 shrink-0 items-center gap-1 rounded-md px-2 text-[14px] text-slate-200 focus-within:ring-2 focus-within:ring-accent-soft">
          <span aria-hidden data-testid="guide-at">{place === 0 ? "Parts" : place > n ? "Built" : <>Step <b className="font-mono font-semibold tabular-nums">{place}</b> of {n}</>}</span><ChevronDown aria-hidden size={14} className="text-slate-400" />
          <select aria-label="Go to" value={place} onChange={(e) => go(Number(e.target.value))} data-testid="guide-jump" className="absolute inset-0 cursor-pointer opacity-0">
            <option value={0}>Lay out your parts</option>
            {steps.map((s) => <option key={s.n} value={s.n}>{s.n}. {s.title}</option>)}
            <option value={n + 1}>Built</option>
          </select>
        </label>
      )}
    </header>
  );
  const bar = n > 0 && <div aria-hidden className="flex h-1 shrink-0 gap-0.5 bg-panel">{steps.map((s) => <i key={s.n} className={clsx("flex-1", s.n < place ? "bg-slate-400" : s.n === place ? "bg-accent" : "bg-white/10")} />)}</div>;

  if (!step && !(place > n && n)) {
    return (
      <div className="flex h-dvh flex-col bg-ground text-slate-200" data-testid="guide" data-at={0}>
        {top}{bar}
        <p role="status" className="sr-only">{words}</p>
        <LayOut rows={rows} guide={guide} error={error} pictures={pictures} ticks={ticks} onRetry={() => { setError(null); setTries((t) => t + 1); }}
          onTick={(k) => setTicks((t) => { const s = new Set(t); if (!s.delete(k)) s.add(k); return s; })} onStart={() => go(1)} />
      </div>
    );
  }

  return (
    <div className="flex h-dvh flex-col bg-ground text-slate-200" data-testid="guide" data-at={place} data-phase={phase}>
      {top}{bar}
      <p role="status" className="sr-only">{words}</p>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row max-lg:landscape:flex-row">
        <main className="relative min-h-[34vh] min-w-0 flex-1">
          <GuideView build={build} step={step} phase={step ? phase : "done"} run={run} still={still} label={step ? `3D picture of step ${place}: ${step.title}` : `3D picture of the finished machine`}
            onEnd={(p) => setPhase(p === "parts" && step?.screws.length ? "screws" : "done")} />
          {step && (
            <button onClick={() => show(still && phase !== "done" ? "done" : "parts")} data-testid="guide-again"
              className="absolute bottom-3 right-3 flex h-11 items-center gap-2 rounded-lg bg-raised/90 px-3.5 text-[14px] text-slate-100 shadow-lg ring-1 ring-white/10 hover:bg-raised">
              {still ? phase === "done" ? "Show it apart" : "Show it in place" : <><RotateCcw size={16} />Show again</>}
            </button>
          )}
        </main>
        <aside className="flex max-h-[56dvh] shrink-0 flex-col border-t border-white/[0.07] bg-panel max-lg:landscape:max-h-none max-lg:landscape:w-1/2 lg:max-h-none lg:w-[27rem] lg:border-l lg:border-t-0">
          <div ref={sheet} className="min-h-0 flex-1 overflow-y-auto" data-testid="guide-sheet">
            {step ? <StepSheet step={step} pick={pickUp(steps, place - 1)} build={build} looks={guide?.looks ?? {}} rows={rows} pictures={pictures} phase={phase} onShow={show} />
              : <Built build={build} guide={guide!} onAgain={() => go(0)} />}
          </div>
          <div className="flex shrink-0 gap-2 border-t border-white/[0.07] p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
            <button onClick={back} aria-label="Back" data-testid="guide-back" className="flex h-14 w-24 items-center justify-center gap-2 rounded-lg text-[16px] text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05]"><ArrowLeft size={18} />Back</button>
            {step ? <button ref={onward} onClick={next} data-testid="guide-next" className="flex h-14 flex-1 items-center justify-center gap-2 rounded-lg bg-accent text-[17px] font-semibold text-on-accent hover:bg-accent-hover">{place === n ? "Done" : "Next"}<ArrowRight size={19} /></button>
              : <button ref={onward} onClick={onClose} data-testid="guide-finish" className="flex h-14 flex-1 items-center justify-center rounded-lg bg-accent text-[17px] font-semibold text-on-accent hover:bg-accent-hover">Back to the machine</button>}
          </div>
        </aside>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------------- the parts, laid out
function Tile({ k, on, onTick, picture, count, name, look, note }: {
  k: string; on: boolean; onTick: (k: string) => void; picture?: string; count?: number; name: string; look?: string; note?: string;
}) {
  return (
    <label data-testid="guide-tick" className={clsx("relative flex min-h-[76px] cursor-pointer items-center gap-3 rounded-lg px-3 py-1.5 ring-1 transition-colors focus-within:ring-2 focus-within:ring-accent-soft lg:min-h-0 lg:flex-col lg:items-stretch lg:gap-1 lg:p-3",
      on ? "bg-transparent ring-white/[0.06]" : "bg-panel ring-white/10 hover:bg-raised")}>
      <input type="checkbox" checked={on} onChange={() => onTick(k)} className="peer sr-only" />
      <Picture src={picture} className={clsx("h-16 w-16 lg:h-28 lg:w-full", on && "opacity-40")} />
      <span className={clsx("min-w-0 flex-1 text-[15px] leading-tight", on ? "text-slate-500" : "text-slate-100")}>
        {count != null && <><b className="font-mono font-semibold tabular-nums">{count}</b> × </>}{name}
        <span className="mt-0.5 block text-[12.5px] text-slate-400">{look}{look && note && " · "}{note}</span>
      </span>
      <span aria-hidden className={clsx("grid h-7 w-7 shrink-0 place-items-center rounded-md ring-1 lg:absolute lg:right-2.5 lg:top-2.5", on ? "bg-emerald-400/15 text-emerald-300 ring-emerald-400/30" : "text-transparent ring-white/25")}><Check size={17} /></span>
    </label>
  );
}

function Section({ title, children, n }: { title: string; n: number; children: ReactNode }) {
  return n ? (
    <section className="mt-5">
      <h2 className="mb-2 text-[14px] font-semibold text-slate-200">{title}</h2>
      <div className="grid gap-2 lg:grid-cols-5">{children}</div>
    </section>
  ) : null;
}

const HOW: Record<string, string> = { "3D print": "print", "CNC machine": "machine" };

function LayOut({ rows, guide, error, pictures, ticks, onTick, onStart, onRetry }: {
  rows: LayRow[]; guide: Guide | null; error: string | null; pictures: Record<string, string>; ticks: Set<string>;
  onTick: (k: string) => void; onStart: () => void; onRetry: () => void;
}) {
  const tile = (r: LayRow) => {
    const s = r.what === "screw" ? screwName(r.row.part) : null;
    return <Tile key={r.key} k={r.key} on={ticks.has(r.key)} onTick={onTick} picture={pictures[r.row.ids[0]]} count={r.row.qty} name={s ? s.name : r.row.part}
      look={s ? s.standard : guide?.looks[r.row.ids[0]]} note={r.what === "make" ? `${HOW[r.row.process] ?? "make"} in ${r.row.material}` : undefined} />;
  };
  const of = (w: LayRow["what"]) => rows.filter((r) => r.what === w);
  const tools = guide?.found ? guide.tools ?? [] : [];
  const all = rows.length + tools.length, done = [...rows.map((r) => r.key), ...tools.map((t) => `tool|${t}`)].filter((k) => ticks.has(k)).length;
  const n = guide?.steps.length ?? 0;
  return (
    <>
      <div className="min-h-0 flex-1 overflow-y-auto" data-testid="guide-layout">
        <div className="mx-auto max-w-5xl px-3 pb-6 pt-4 lg:px-6 lg:pt-7">
          <h2 className="text-[22px] font-semibold leading-tight text-slate-50 lg:text-[26px]">Lay out your parts</h2>
          {/* the tools are counted with the steps: no count until it is the final one */}
          <p className="mt-1 text-[14px] text-slate-400">Tick each one when it is on the table. {(guide || error) && <span className="font-mono tabular-nums" data-testid="guide-ticked">{done} of {all}</span>}</p>
          {guide?.found && <Checked guide={guide} />}
          <Section title="Made parts" n={of("make").length}>{of("make").map(tile)}</Section>
          <Section title="Parts to buy" n={of("buy").length}>{of("buy").map(tile)}</Section>
          <Section title="Screws" n={of("screw").length}>{of("screw").map(tile)}</Section>
          <Section title="Tools" n={tools.length}>
            {tools.map((t) => {
              const key = /^([\d.]+) mm hex key$/.exec(t);
              return <ToolTile key={t} k={`tool|${t}`} on={ticks.has(`tool|${t}`)} onTick={onTick} name={t} wide={key ? Number(key[1]) : null} />;
            })}
          </Section>
          {guide && <p className="mt-6 max-w-[70ch] text-[12.5px] leading-relaxed text-slate-400">{guide.limits}</p>}
        </div>
      </div>
      <div className="shrink-0 border-t border-white/[0.07] bg-panel p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <div className="mx-auto max-w-5xl lg:px-3">
          {error ? (
            <div role="alert" className="flex items-center gap-3 text-[14px] text-slate-200"><AlertTriangle size={18} className="shrink-0 text-amber-300" /><span className="flex-1">The steps could not be worked out: {error}</span>
              <button onClick={onRetry} className="h-11 rounded-lg px-4 ring-1 ring-white/15">Try again</button></div>
          ) : guide && !guide.found ? (
            <p role="alert" data-testid="guide-none" className="flex items-start gap-2.5 text-[15px] leading-snug text-slate-100"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-amber-300" />{guide.why}</p>
          ) : (
            <button onClick={onStart} disabled={!guide} data-testid="guide-start" className="flex h-14 w-full items-center justify-center gap-2.5 rounded-lg bg-accent text-[17px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:font-normal disabled:text-slate-300 lg:mx-auto lg:w-80">
              {guide ? <>Start: {plural(n, "step")}<ArrowRight size={19} /></> : <><Loader2 size={18} className="animate-spin" />Working out the steps…</>}
            </button>
          )}
        </div>
      </div>
    </>
  );
}

function ToolTile({ k, on, onTick, name, wide }: { k: string; on: boolean; onTick: (k: string) => void; name: string; wide: number | null }) {
  return (
    <label data-testid="guide-tick" className={clsx("relative flex min-h-[60px] cursor-pointer items-center gap-3 rounded-lg px-3 py-2 ring-1 focus-within:ring-2 focus-within:ring-accent-soft", on ? "ring-white/[0.06]" : "bg-panel ring-white/10 hover:bg-raised", !wide && "lg:col-span-2")}>
      <input type="checkbox" checked={on} onChange={() => onTick(k)} className="sr-only" />
      <span className={clsx("grid w-16 shrink-0 place-items-center lg:w-9", on && "opacity-40")}>{wide ? <Hexagon size={10 + 5 * wide} className="text-slate-300" /> : <Hexagon size={20} className="text-slate-500" />}</span>
      <span className={clsx("min-w-0 flex-1 text-[15px] leading-tight", on ? "text-slate-500" : "text-slate-100")}>{name}</span>
      <span aria-hidden className={clsx("grid h-7 w-7 shrink-0 place-items-center rounded-md ring-1", on ? "bg-emerald-400/15 text-emerald-300 ring-emerald-400/30" : "text-transparent ring-white/25")}><Check size={17} /></span>
    </label>
  );
}

/** What was found out about building it, in a line or two: only what the server measured. */
function Checked({ guide }: { guide: Guide }) {
  const r = guide.reach, odd = guide.steps.filter((s) => s.way !== "straight");
  const bad = r ? r.blocked : 0;
  return (
    <ul className="mt-3 space-y-1.5 text-[14px] leading-snug" data-testid="guide-checked">
      {r && r.screws > 0 && (
        <li className="flex items-start gap-2">{bad ? <AlertTriangle size={17} className="mt-px shrink-0 text-amber-300" /> : <Check size={17} className="mt-px shrink-0 text-emerald-300" />}
          <span>{bad ? `A hex key can't reach ${bad} of the ${r.screws} screws.` : r.short ? `A hex key reaches all ${r.screws} screws, ${r.short} of them with its short end.` : `A straight hex key reaches all ${r.screws} screws.`}</span></li>
      )}
      {(guide.moved ?? []).map((m) => <li key={m} className="flex items-start gap-2"><Check size={17} className="mt-px shrink-0 text-emerald-300" /><span>{m}</span></li>)}
      {odd.map((s) => (
        <li key={s.n} className="flex items-start gap-2"><AlertTriangle size={17} className="mt-px shrink-0 text-amber-300" />
          <span>Step {s.n}: the {s.title.toLowerCase()} {s.way === "turned" ? "has to be tipped to get in." : "has no clear way in that FORGE could find."}</span></li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------------------------------------------- one step
function StepSheet({ step, pick, build, looks, rows, pictures, phase, onShow }: {
  step: GuideStep; pick: string[]; build: SysBuild; looks: Record<string, string>; rows: LayRow[]; pictures: Record<string, string>; phase: Phase; onShow: (p: Phase) => void;
}) {
  // the same part several times is one thing to pick up, with its count
  const things = new Map<string, string[]>();
  for (const id of pick) { const k = rows.find((r) => r.row.ids.includes(id))?.key ?? id; things.set(k, [...(things.get(k) ?? []), id]); }
  /** What a bought part is called in the list it was laid out from: "Back bearing" was "Ball bearing 625" there. */
  const bought = (id: string) => rows.find((r) => r.what === "buy" && r.row.ids.includes(id))?.row.part.replace(/\s*\(.*\)$/, "");
  const label = (id: string) => build.parts.find((p) => p.id === id)?.label ?? id;
  return (
    <div className="px-3 pb-3 pt-3 lg:px-5 lg:pt-5">
      <h2 className="sr-only">Step {step.n}: {step.title}</h2>
      <ul aria-label="Pick up" className="flex flex-wrap gap-2 lg:grid lg:grid-cols-2" data-testid="guide-pick">
        {[...things.values()].map((ids) => (
          <Pick key={ids[0]} picture={pictures[ids[0]]} count={ids.length} name={ids.length > 1 ? label(ids[0]).replace(/\s+\d+$/, "") : label(ids[0])} look={bought(ids[0]) ?? looks[ids[0]]} />
        ))}
        {step.screws.map((s) => <Pick key={s.ids[0]} picture={pictures[s.ids[0]]} count={s.ids.length} name={s.name} look={s.kind === "set" ? "set screw" : "screw"} />)}
      </ul>
      {step.in_hand && <p className="mt-2 text-[13px] text-slate-400">On the table, not on the machine yet.</p>}
      <ol className="mt-2.5 space-y-2 lg:mt-4">
        <Do n={1} of={1 + step.screws.length} on={phase === "parts"} onShow={() => onShow("parts")} text={step.text} hints={step.hints} warn={step.way !== "straight"} />
        {step.screws.map((s, i) => (
          <Do key={s.ids[0]} n={2 + i} of={1 + step.screws.length} on={phase === "screws"} onShow={() => onShow("screws")} text={s.text} hints={s.hints} warn={s.reach !== "straight"} foot={<Key s={s} />} />
        ))}
      </ol>
    </div>
  );
}

function Pick({ picture, count, name, look }: { picture?: string; count: number; name: string; look?: string }) {
  return (
    <li className="flex items-center gap-2 rounded-lg bg-ground py-0.5 pl-1.5 pr-3 ring-1 ring-white/[0.07] lg:flex-col lg:items-stretch lg:p-3">
      <Picture src={picture} className="h-12 w-12 lg:h-24 lg:w-full" />
      <span className="text-[14px] leading-tight text-slate-100"><b className="font-mono font-semibold tabular-nums">{count}</b> × {name}<span className="block text-[12px] text-slate-400">{look}</span></span>
    </li>
  );
}

function Do({ n, of, on, text, hints, warn, foot, onShow }: { n: number; of: number; on: boolean; text: string; hints: string[]; warn: boolean; foot?: ReactNode; onShow: () => void }) {
  return (
    <li>
      <button onClick={onShow} aria-label={`Show: ${text}`} className={clsx("flex w-full gap-3 rounded-lg px-2.5 py-2 text-left transition-colors", on ? "bg-accent/[0.12] ring-1 ring-accent/40" : "hover:bg-white/[0.04]")}>
        {of > 1 && <span aria-hidden className={clsx("mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full font-mono text-[13px] font-semibold", on ? "bg-accent text-on-accent" : "bg-white/10 text-slate-200")}>{n}</span>}
        <span className="min-w-0 flex-1 text-[17px] leading-snug text-slate-50 lg:text-[18px]">{text}</span>
      </button>
      {(hints.length > 0 || foot) && (
        <div className={clsx("space-y-1 px-2.5 pt-1 text-[14px] leading-snug text-slate-300", of > 1 && "pl-[2.9rem]")}>
          {foot}
          {hints.map((h, i) => <p key={h} className={clsx(warn && i === hints.length - 1 && "flex items-start gap-2 text-amber-100")}>{warn && i === hints.length - 1 && <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-300" />}{h}</p>)}
        </div>
      )}
    </li>
  );
}

function Key({ s }: { s: GuideScrews }) {
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <span className="flex items-center gap-1.5 font-medium text-slate-100"><Hexagon size={16} className="text-slate-300" />{s.key_mm} mm hex key</span>
      {s.reach === "straight" && <span className="flex items-center gap-1 text-emerald-200"><Check size={15} />reaches {s.ids.length === 1 ? "it" : "them"} straight</span>}
    </p>
  );
}

// ---------------------------------------------------------------------------------------------------- built
function Built({ build, guide, onAgain }: { build: SysBuild; guide: Guide; onAgain: () => void }) {
  const open = build.checks.filter((c) => c.status === "warn" || c.status === "fail" || c.status === "unknown");
  return (
    <div className="px-3 py-4 text-[15px] leading-snug lg:px-5" data-testid="guide-built">
      <h2 className="text-[22px] font-semibold text-slate-50">All {guide.steps.length} steps done</h2>
      {open.length > 0 && (
        <>
          <p className="mt-2 text-slate-300">Before you run it, read {open.length === 1 ? "this open point" : `these ${open.length} open points`} from FORGE&rsquo;s checks:</p>
          <ul className="mt-2 space-y-2">
            {open.map((c) => <li key={c.id} className="flex items-start gap-2"><AlertTriangle size={17} className={clsx("mt-px shrink-0", c.status === "fail" ? "text-red-300" : "text-amber-300")} /><span>{checkSentence(c) ?? <Fragment>{checkName(c)}</Fragment>}</span></li>)}
          </ul>
        </>
      )}
      <button onClick={onAgain} data-testid="guide-restart" className="mt-4 h-11 rounded-lg px-4 text-[14px] text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05]">Back to the parts</button>
    </div>
  );
}
