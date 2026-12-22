"use client";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, HelpCircle, X } from "lucide-react";
import clsx from "clsx";
import ViewNote from "@/components/ViewNote";
import { machine, type Example } from "@/lib/learned";
import type { SysBuild } from "@/lib/systems";

const SystemViewport = dynamic(() => import("@/components/systems/SystemViewport"), { ssr: false, loading: () => <ViewNote /> });

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const count = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

function Step({ n, title, by, children, className }: { n: number; title: string; by: string; children: ReactNode; className?: string }) {
  return (
    <section className={clsx("min-w-0", className)} aria-label={`Step ${n}: ${title}`}>
      <h3 className="flex items-baseline gap-2 text-[13px] font-semibold text-slate-100">
        <span className="font-mono text-slate-500" aria-hidden>{n}</span>{title}
        <span className="ml-auto whitespace-nowrap text-[11px] font-normal text-slate-500">{by}</span>
      </h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

/** The request, with everything FORGE will measure marked in it. */
function Request({ x }: { x: Example }) {
  const out: ReactNode[] = [];
  let at = 0;
  for (const [a, b] of x.numbers ?? []) {
    if (a < at) continue;
    out.push(x.request.slice(at, a), <mark key={a} className="bg-transparent font-medium text-slate-50 underline decoration-slate-500 decoration-1 underline-offset-[3px]">{x.request.slice(a, b)}</mark>);
    at = b;
  }
  return <p className="text-[14px] leading-relaxed text-slate-300" data-testid="learned-request">&ldquo;{out}{x.request.slice(at)}&rdquo;</p>;
}

function Verdict({ x }: { x: Example }) {
  const [Icon, tone, title, text] = x.declined
    ? [Check, "text-emerald-300", "Kept", "Saying no was the right answer, so it becomes a lesson."] as const
    : x.kept ? [Check, "text-emerald-300", "Kept", "It is what was asked for, so it becomes a lesson."] as const
      : [X, "text-red-300", "Thrown out", "It reads well, but FORGE found a fault. So it is no lesson."] as const;
  return (
    <div data-testid="learned-verdict" className="flex items-start gap-2.5 border-b border-white/[0.08] pb-3">
      <Icon size={22} strokeWidth={2.5} className={clsx("mt-px shrink-0", tone)} aria-hidden />
      <div>
        <p className={clsx("text-[18px] font-semibold leading-tight", tone)}>{title}</p>
        <p className="mt-1 text-[12px] leading-snug text-slate-300">{text}</p>
      </div>
    </div>
  );
}

const STATUS: Record<string, { Icon: typeof Check; tone: string; word: string }> = {
  pass: { Icon: Check, tone: "text-emerald-300", word: "Pass" }, warn: { Icon: AlertTriangle, tone: "text-amber-300", word: "Warning" },
  fail: { Icon: X, tone: "text-red-300", word: "Fail" }, unknown: { Icon: HelpCircle, tone: "text-slate-400", word: "Not checked" },
};

function Checks({ x }: { x: Example }) {
  const checks = x.checks ?? [];
  const n = (s: string) => checks.filter((c) => c.status === s).length;
  const tally = [`${n("pass")} pass`, n("fail") && `${n("fail")} fail`, n("warn") && count(n("warn"), "warning"), n("unknown") && `${n("unknown")} not checked`].filter(Boolean).join(", ");
  return (
    <details className="group mt-3 text-[12px]" data-testid="learned-checks">
      <summary className="cursor-pointer text-slate-300 hover:text-slate-100">FORGE&rsquo;s {checks.length} checks: {tally}</summary>
      <ul className="mt-2 space-y-1.5">
        {checks.map((c) => {
          const { Icon, tone, word } = STATUS[c.status] ?? STATUS.unknown;
          return (
            <li key={c.id} className="flex gap-2 leading-snug">
              <Icon size={13} className={clsx("mt-0.5 shrink-0", tone)} aria-hidden />
              <span className="min-w-0 break-words text-slate-400"><span className="text-slate-200">{c.title}</span> <span className="sr-only">({word})</span> {c.plain}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function Measured({ x }: { x: Example }) {
  if (x.declined) return (
    <p className="mt-3 text-[13px] leading-relaxed text-slate-300">There is nothing to build or measure. A model that made something up here would have drawn a hatch that can&rsquo;t work.</p>
  );
  if (!x.kept) return (
    <div className="mt-3 text-[13px] leading-relaxed" data-testid="learned-why">
      <p className="text-[12px] text-slate-400">FORGE&rsquo;s reason</p>
      {x.why?.map((w) => {
        const plain = x.checks?.find((c) => c.title === w.check)?.plain;
        return (
          <div key={w.check}>
            <p className="mt-1 font-medium text-slate-50">{w.check}</p>
            <p className="mt-0.5 break-words text-slate-200">{plain}</p>
            <details className="mt-2 text-[12px] text-slate-400">
              <summary className="cursor-pointer text-slate-300 hover:text-slate-100">In full</summary>
              <p className="mt-1 break-words leading-relaxed">{w.detail}</p>
            </details>
          </div>
        );
      })}
      <Checks x={x} />
    </div>
  );
  return (
    <>
      <table className="mt-2 w-full border-collapse text-left text-[12px] leading-snug" data-testid="learned-measured">
        <thead className="text-[11px] text-slate-500">
          <tr><th scope="col" className="py-1 pr-2 font-normal">Asked</th><th scope="col" className="py-1 font-normal">FORGE found</th><td /></tr>
        </thead>
        <tbody>
          {x.measured?.map((m) => (
            <tr key={m.what + m.asked} className="border-t border-white/[0.06] align-top">
              <th scope="row" className="py-[5px] pr-2 font-normal text-slate-400"><span className="block text-slate-100">{m.asked}</span>{m.what}</th>
              <td className="py-[5px] text-slate-400"><span className="block font-mono text-slate-100">{m.found}</span>{m.how}</td>
              <td className="w-4 py-[7px]"><Check size={13} className="text-emerald-300" aria-label="matches" /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <Checks x={x} />
    </>
  );
}

/** The solids of one example. They come together from a slightly exploded view (not with reduced motion); after that the
 *  parts a failed check names are drawn in the selection colour. */
function View({ x }: { x: Example }) {
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(true);
  const [got, setGot] = useState<{ id: string; build: SysBuild } | null>(null);
  const [failed, setFailed] = useState(false);
  const [tries, setTries] = useState(0);
  const [explode, setExplode] = useState(0);
  const [apart, setApart] = useState(false);
  const [pose, setPose] = useState(0);
  const [open, setOpen] = useState(false);
  const [fit, setFit] = useState(0);
  const [together, setTogether] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);

  useEffect(() => {
    if (x.declined) return;
    let live = true, frame = 0;
    setFailed(false); setPicked(null); setHovered(null);
    machine(x.id).then((build) => {
      if (!live) return;
      setGot({ id: x.id, build }); setApart(false); setOpen(false); setPose(0); setExplode(0); setFit((n) => n + 1);
      if (still()) { setTogether(true); return; }
      setTogether(false);
      let from = 0;                                  // the view is framed on the whole machine first, then its parts come together
      const step = (t: number) => {
        from ||= t;
        const k = Math.min((t - from) / 900, 1);
        setExplode(0.45 * (1 - k) ** 3);
        if (k < 1) frame = requestAnimationFrame(step); else setTogether(true);
      };
      frame = requestAnimationFrame(step);
    }, () => { if (live) setFailed(true); });
    return () => { live = false; cancelAnimationFrame(frame); };
  }, [x, tries]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    // the page scrolls over the view as anywhere else; only a pinch (or Ctrl and the wheel) zooms the machine
    const wheel = (e: WheelEvent) => { if (!e.ctrlKey && !e.metaKey) e.stopPropagation(); };
    el.addEventListener("wheel", wheel, { capture: true, passive: true });
    // far from the screen nothing is drawn
    const seen = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "600px" });
    seen.observe(el);
    return () => { el.removeEventListener("wheel", wheel, { capture: true }); seen.disconnect(); };
  }, []);

  const motion = got?.build.motion;
  useEffect(() => {                                  // the gripper's fingers go to where they are sent
    if (!motion) return;
    const goal = open ? motion.max : motion.min;
    if (still()) { setPose(goal); return; }
    let frame = 0;
    const step = () => setPose((p) => { const next = Math.abs(goal - p) < 0.2 ? goal : p + (goal - p) * 0.12; if (next !== goal) frame = requestAnimationFrame(step); return next; });
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [open, motion]);

  const ready = got?.id === x.id;
  const name = x.parts?.find((p) => p.id === (hovered ?? picked))?.label;
  const size = x.size_mm?.map((v) => Math.round(v)).join(" × ");
  return (
    <div>
      <div ref={box} data-testid="learned-view" data-shown={ready && together ? x.id : undefined}
        className="view-canvas relative h-[300px] overflow-hidden rounded-lg ring-1 ring-white/[0.08] sm:h-[400px] lg:h-[440px] [&_canvas]:!touch-pan-y">
        {x.declined && (
          <div className="absolute inset-0 z-10 grid place-items-center bg-ground p-6 text-center">
            <p className="max-w-[34ch] text-[14px] leading-relaxed text-slate-300"><span className="block text-[16px] font-semibold text-slate-100">Nothing is built</span>
              FORGE has no gas struts. The right answer names what is missing and stops.</p>
          </div>
        )}
        {failed && !ready && (
          <div role="alert" className="absolute inset-0 z-10 grid place-items-center bg-ground p-6 text-center text-[13px] text-slate-300">
            <p>The 3D model did not load. <button onClick={() => setTries((n) => n + 1)} className="underline underline-offset-2 hover:text-slate-50">Try again</button></p>
          </div>
        )}
        {near && got && (
          // drawn larger than its frame: the machine fills the frame, and the axis cross in the corner falls outside it
          <div className={clsx("absolute -inset-x-[95px] -inset-y-[60px] sm:-inset-x-[120px] sm:-inset-y-[90px] transition-opacity duration-300", ready ? "opacity-100" : "opacity-0")} aria-hidden={x.declined}>
            <SystemViewport build={got.build} selected={picked} hovered={hovered} explode={explode} pose={pose} fitNonce={fit}
              focus={ready && together && !picked && !apart ? x.focus : null} onSelect={setPicked} onHover={setHovered} />
          </div>
        )}
        {!got && !failed && !x.declined && <ViewNote />}
      </div>
      <div className={clsx("mt-2 flex min-h-8 flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-slate-400", x.declined && "invisible")}>
        <button type="button" aria-pressed={apart} disabled={!ready}
          onClick={() => { setApart(!apart); setExplode(apart ? 0 : 0.8); setTogether(true); setFit((n) => n + 1); }}
          className="hit-44v rounded-md px-2.5 py-1 text-slate-200 ring-1 ring-inset ring-white/15 hover:bg-white/[0.05] aria-pressed:bg-white/[0.08]">{apart ? "Put it together" : "Take it apart"}</button>
        {ready && motion && <button type="button" aria-pressed={open} onClick={() => setOpen(!open)} data-testid="learned-open"
          className="hit-44v rounded-md px-2.5 py-1 text-slate-200 ring-1 ring-inset ring-white/15 hover:bg-white/[0.05] aria-pressed:bg-white/[0.08]">{open ? "Close it" : "Open it"}</button>}
        <span>{name ? <span className="text-slate-100">{name}</span> : "Drag to turn it"}</span>
        <span className="ml-auto font-mono text-[11px]">{size} mm, {count(x.parts?.length ?? 0, "part")}</span>
      </div>
    </div>
  );
}

export default function Explorer({ examples }: { examples: Example[] }) {
  const [k, setK] = useState(0);
  const [moved, setMoved] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const row = useRef<HTMLOListElement>(null);
  const x = examples[k];
  const go = useCallback((n: number) => { setK(n); setMoved(true); }, []);

  useEffect(() => {
    if (!moved) return;
    // in the phone's sideways row, the chosen one is brought into sight; the page itself does not move
    const el = row.current?.children[k] as HTMLElement | undefined;
    if (el && row.current) row.current.scrollTo({ left: el.offsetLeft - 16, behavior: still() ? "auto" : "smooth" });
  }, [k, moved]);
  useEffect(() => {     // the next machine is fetched ahead, once the page has nothing better to do
    const n = examples[k + 1];
    if (!n || n.declined) return;
    const t = setTimeout(() => void machine(n.id).catch(() => {}), 1500);
    return () => clearTimeout(t);
  }, [k, examples]);

  const last = k === examples.length - 1;
  return (
    <div ref={top} className="scroll-mt-3 pb-10" data-testid="learned-explorer">
      <ol ref={row} aria-label="Examples" className="relative -mx-4 flex gap-2 overflow-x-auto px-4 pb-3 sm:mx-0 sm:px-0 lg:grid lg:grid-cols-7">
        {examples.map((e, i) => (
          <li key={e.id} className="shrink-0 lg:shrink">
            <button type="button" aria-current={i === k ? "step" : undefined} onClick={() => go(i)} data-testid={`learned-pick-${e.id}`}
              className={clsx("flex h-full w-[148px] items-start gap-2 rounded-md px-2.5 py-2 text-left text-[12px] leading-tight ring-1 ring-inset lg:w-full",
                i === k ? "bg-raised text-slate-50 ring-accent" : "text-slate-300 ring-white/10 hover:bg-white/[0.04] hover:text-slate-100")}>
              {e.kept ? <Check size={14} className="shrink-0 text-emerald-300" aria-hidden /> : <X size={14} className="shrink-0 text-red-300" aria-hidden />}
              <span>{e.title}<span className="sr-only">, {e.kept ? "kept" : "thrown out"}</span></span>
            </button>
          </li>
        ))}
      </ol>
      <p className="sr-only" role="status">{moved ? `Example ${k + 1} of ${examples.length}: ${x.title}. ${x.kept ? "Kept" : "Thrown out"}.` : ""}</p>

      <div className="mt-2 grid gap-x-7 gap-y-7 lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_minmax(0,16rem)] xl:grid-cols-[minmax(0,20rem)_minmax(0,1fr)_minmax(0,20rem)]">
        <div className="grid content-start gap-y-6 md:grid-cols-2 md:gap-x-7 lg:grid-cols-1">
          <Step n={1} title="A request" by="plain words"><Request x={x} /></Step>
          <Step n={2} title="The answer" by="what the model learns">
            <pre data-testid="learned-shorthand" tabIndex={0} aria-label="The answer in shorthand"
              className="max-h-[300px] overflow-y-auto whitespace-pre-wrap rounded-lg bg-panel px-3 py-2.5 font-mono text-[11.5px] leading-[1.6] text-slate-200 ring-1 ring-white/[0.06]">
              {x.shorthand.split("\n").map((l, i) => <span key={i} className="block break-words pl-4 -indent-4">{l}</span>)}
            </pre>
          </Step>
        </div>
        <Step n={3} title="FORGE builds it" by="ordinary code"><View x={x} /></Step>
        <Step n={4} title="FORGE measures it" by="ordinary code"><Verdict x={x} /><Measured x={x} /></Step>
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-white/[0.08] pt-4">
        <div className="flex gap-2">
          <button type="button" onClick={() => go(k - 1)} disabled={k === 0} aria-label="Previous example"
            className="hit-44v grid h-9 w-10 place-items-center rounded-md text-slate-200 ring-1 ring-inset ring-white/15 hover:bg-white/[0.05] disabled:text-slate-700 disabled:ring-white/[0.06]"><ArrowLeft size={16} /></button>
          <button type="button" data-testid="learned-next"
            onClick={() => { go(last ? 0 : k + 1); if ((top.current?.getBoundingClientRect().top ?? 0) < -80) top.current?.scrollIntoView({ behavior: still() ? "auto" : "smooth" }); }}
            className="hit-44v flex h-9 items-center gap-2 rounded-md bg-accent px-3.5 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">{last ? "Start again" : "Next example"}<ArrowRight size={15} /></button>
        </div>
        <p className="min-w-0 flex-1 basis-[280px] text-[12px] leading-relaxed text-slate-400">
          Real examples, picked to show both verdicts. FORGE&rsquo;s generator, ordinary code, wrote these requests and answers as first lessons.
          The trained model writes the same shorthand, and FORGE judges it the same way.
        </p>
      </div>
    </div>
  );
}
