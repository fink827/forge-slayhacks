"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowRight, Check, Play } from "lucide-react";
import clsx from "clsx";
import SiteNav from "@/components/SiteNav";
import Soft from "@/components/Soft";
import examples from "@/data/own-model-examples.json";
import got from "@/data/home-results.json";
import results from "@/data/own-model-results.json";
import { MACHINES, type MachineId } from "@/lib/homeMachines";
import { release, type Results } from "@/lib/learned";
import { FEW, MADE, opens } from "@/lib/made";
import type { OwnStatus } from "@/lib/systems";
import { DEMO_VIDEO_URL } from "@/lib/proof";
import { near, startTour } from "@/lib/tour";
import AgentTools from "./AgentTools";
import Ask, { TRY } from "./Ask";
import PartBox from "./PartBox";
import { useLive } from "@/components/made/live";
import LivePicture from "@/components/made/LivePicture";
import Stage, { type Mine } from "./Stage";

/** One of the real pairs of /how-it-learned: what a request says, and what FORGE found on the machine built for it. */
const PROOF = examples.examples.find((e) => e.id === "1007")!;
const FOUND = (PROOF.measured ?? []).filter((r) => r.how === "measured" || r.how === "counted");

function Section({ id, title, children, aside }: { id: string; title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section aria-labelledby={id} className="mx-auto w-full max-w-[1320px] px-4 pt-10 sm:pt-20 lg:px-8">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
        <h2 id={id} className="text-balance text-[24px] font-semibold leading-tight tracking-[-0.01em] text-slate-50 sm:text-[32px]">{title}</h2>
        {aside}
      </div>
      <div className="mt-5 sm:mt-7">{children}</div>
    </section>
  );
}

/** The model missed the line of its sealed exam: it is not released, and the machines below are answers it gave in practice. */
const OUT = !!release(results as Results)?.missed.length;

const more = "hit inline-flex items-center gap-1.5 text-[14px] font-medium text-accent-soft hover:text-slate-50";

function Result({ src, w, h, title, children, paper = false }: { src: string; w: number; h: number; title: string; children: ReactNode; paper?: boolean }) {
  return (
    <figure className="flex overflow-hidden rounded-xl bg-panel ring-1 ring-white/[0.08] md:flex-col">      {/* beside its words on a phone */}
      <Soft src={src} width={w} height={h} loading="lazy" fit={paper ? "cover" : "contain"} className={clsx("aspect-[3/2] h-auto w-[36%] shrink-0 self-center md:w-full", paper ? "bg-white object-cover object-left-top" : "object-contain p-1 md:p-2")} />
      <figcaption className="min-w-0 flex-1 border-l border-white/[0.07] px-3 py-3 md:border-l-0 md:border-t md:px-4 md:py-3.5">
        <h3 className="text-[16px] font-semibold text-slate-50">{title}</h3>
        <p className="mt-1 text-[14px] leading-snug text-slate-400">{children}</p>
      </figcaption>
    </figure>
  );
}

/** "9 of 12 checks pass, 3 need a look, none fails": what became of every check, not only of the ones that pass. */
export function counted(c: Record<"pass" | "warn" | "fail" | "unknown", number>): string {
  const all = c.pass + c.warn + c.fail + c.unknown;
  return [`${c.pass} of ${all} checks pass`, c.warn && `${c.warn} need${c.warn === 1 ? "s" : ""} a look`, c.unknown && `${c.unknown} not checked`,
    c.fail ? `${c.fail} fail${c.fail === 1 ? "s" : ""}` : "none fails"].filter(Boolean).join(", ");
}

export default function Home() {
  const first = useRef<HTMLElement>(null);
  const { at, point, watch } = useLive();       // the three of the wall below move when pointed at
  const [own, setOwn] = useState<OwnStatus | null>(null);      // FORGE's own model; null: not asked yet
  const [mine, setMine] = useState<Mine | null>(null);         // the visitor's machine while FORGE makes it
  const [peek, setPeek] = useState<{ id: MachineId } | null>(null);     // pointed at: the stage shows it
  const { strength: s, package: p, print } = got;
  // once the page is idle the rest of its pictures are fetched, so that scrolling meets pictures and not their places
  useEffect(() => {
    if ((navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData) return;
    let gone = false;
    const eager = () => { if (!gone) document.querySelectorAll<HTMLImageElement>('[data-testid="home"] img[loading="lazy"]').forEach((i) => { i.loading = "eager"; }); };
    const soon = () => (window.requestIdleCallback ?? ((f: () => void) => window.setTimeout(f, 300)))(eager);
    if (document.readyState === "complete") soon(); else window.addEventListener("load", soon, { once: true });
    return () => { gone = true; window.removeEventListener("load", soon); };
  }, []);
  return (
    <div className="min-h-dvh overflow-x-clip bg-ground pb-8 text-slate-200 sm:pb-16" data-testid="home">
      <header ref={first} className="relative flex flex-col overflow-hidden lg:min-h-[max(640px,min(86dvh,860px))]">
        <SiteNav clear />
        <div className="mx-auto flex w-full max-w-[1320px] flex-1 flex-col px-4 pb-6 pt-3 lg:flex-row lg:items-stretch lg:gap-8 lg:px-8 lg:pb-8">
          <div className="contents lg:relative lg:z-10 lg:flex lg:w-[440px] lg:shrink-0 lg:flex-col lg:pb-4 lg:pt-[clamp(0.5rem,calc(9dvh-3rem),7rem)] xl:w-[480px]">
            <div className="relative z-10 order-1">
              <h1 className="text-balance text-[30px] font-semibold leading-[1.08] tracking-[-0.02em] text-slate-50 sm:text-[40px] lg:text-[48px]">Change a machine in plain words.</h1>
              <p className="mt-3 max-w-[44ch] text-[15px] font-medium leading-snug text-slate-100 sm:text-[17px] lg:mt-4" data-testid="home-for">For students, makers and robotics teams who don’t know CAD.</p>
              <p className="mt-1.5 max-w-[44ch] text-[15px] leading-snug text-slate-400 sm:text-[17px]">FORGE rebuilds it as real CAD parts that fit and move, and checks it. Free, no sign-in.</p>
              <button type="button" onClick={startTour} onPointerEnter={near} onFocus={near} data-testid="home-tour"
                className="hit-44v mt-3 inline-flex items-center gap-2 rounded-full py-1.5 pl-3 pr-4 text-[14px] font-semibold text-slate-50 ring-1 ring-accent/70 transition-colors hover:bg-accent/15 lg:mt-4">
                <Play size={13} fill="currentColor" aria-hidden className="text-accent" />Watch it work, 1 minute</button>
            </div>
            <div className="relative z-10 order-3 mt-4 lg:mt-5"><Ask own={own} setOwn={setOwn} onPeek={(id) => setPeek({ id })} onRunning={(on) => setMine(on ? { parts: 0, file: null } : null)}
              onEvent={(e) => { if (e.type === "solids") setMine({ parts: e.parts, file: e.file }); else if (e.type === "working" && e.stage === "writing") setMine((m) => (m?.file ? { parts: 0, file: null } : m)); }} /></div>
          </div>
          <div className="order-2 flex h-[42vh] min-h-[300px] min-w-0 flex-col lg:h-[calc(max(640px,min(86dvh,860px))-5.5rem)] lg:flex-1"><Stage field={first} mine={mine} peek={peek} /></div>
        </div>
      </header>

      <main>
        <Section id="machines" title="Open one and change it">
          <ul className="grid gap-3 md:grid-cols-3 md:gap-4 lg:gap-6" data-testid="home-machines">
            {MACHINES.map((m) => (
              <li key={m.id}>
                <Link href={m.href} data-testid={`home-machine-${m.id}`} className="group flex items-center overflow-hidden rounded-xl bg-panel ring-1 ring-white/[0.08] transition hover:bg-raised hover:ring-white/25 md:block">
                  <Soft src={`/home/${m.id}-card.webp`} width={960} height={640} loading="lazy" className="block aspect-[3/2] h-auto w-[40%] shrink-0 object-contain transition-transform duration-300 group-hover:scale-[1.03] motion-reduce:transition-none md:w-full md:[mask-image:linear-gradient(to_bottom,black_80%,transparent)]" />
                  <span className="flex min-w-0 flex-1 items-end justify-between gap-3 py-3 pr-4 md:px-5 md:pb-4 md:pt-0">
                    <span>
                      <span className="block text-[18px] font-semibold text-slate-50">{m.name}</span>
                      <span className="mt-0.5 block text-[14px] text-slate-400">{m.does}</span>
                      <span className="mt-0.5 block text-[14px] text-slate-400">{m.n.parts} parts, {counted(m.n.checks)}</span>
                    </span>
                    <ArrowRight size={20} aria-hidden className="mb-1 shrink-0 text-slate-500 transition-transform group-hover:translate-x-1 group-hover:text-accent-soft" />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {own?.available && (      // with the model's box above, what stands there without it is here
            <ul className="mt-5 flex flex-wrap gap-x-7 gap-y-3" data-testid="home-try">
              {TRY.map((t) => <li key={t.id}><Link href={t.href} title={t.then} data-testid={`home-try-${t.id}`} className={more}><t.icon size={15} aria-hidden />{t.say}</Link></li>)}
            </ul>)}
        </Section>

        <Section id="parts" title="Or make one part"><PartBox /></Section>

        <Section id="made" title="One sentence in. Our own AI designed these." aside={<Link href="/made" className={more} data-testid="home-made-all">See all {MADE.length}<ArrowRight size={15} aria-hidden /></Link>}>
          {OUT && <p className="-mt-1 mb-5 max-w-[62ch] text-[15px] leading-snug text-slate-400 sm:-mt-2" data-testid="home-made-not-released">
            Answers it gave in practice. It missed the line set for its sealed exam, so the model is not released, and this site doesn&rsquo;t use it.{" "}
            <Link href="/how-it-learned#scores" className="font-medium text-accent-soft hover:text-slate-50">See the scores</Link></p>}
          <ul className="grid gap-x-4 gap-y-4 md:grid-cols-3 md:gap-y-8 lg:gap-x-6" data-testid="home-made">
            {FEW.map((m) => (
              <li key={m.id}>
                <Link href={opens(m.id)} prefetch={false} data-testid={`home-made-${m.id}`} className="group flex items-center gap-3 rounded-xl md:block" {...point(m.id)}>
                  <LivePicture id={m.id} live={at === m.id} watch={watch} className="w-[40%] shrink-0 ring-white/[0.08] md:w-full" />
                  <span className="block min-w-0 text-pretty text-[14px] leading-snug text-slate-100 group-hover:text-white md:mt-3 md:text-[16px]">&ldquo;{m.request}&rdquo;</span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>

        <Section id="measured" title="An AI can be wrong. So FORGE measures.">
          <div className="grid gap-6 rounded-xl bg-panel p-5 ring-1 ring-white/[0.08] sm:p-8 lg:grid-cols-2 lg:gap-12">
            <div>
              <p className="text-[19px] leading-snug text-slate-100 sm:text-[23px]">&ldquo;{PROOF.request}&rdquo;</p>
              <p className="mt-5 max-w-[46ch] text-[15px] leading-snug text-slate-400">One of our own model&rsquo;s lessons. FORGE built the solids and measured what the words ask for. Answers that miss are thrown out.</p>
              <Link href="/how-it-learned" data-testid="home-learned" className={`${more} mt-5 text-[15px]`}>See how it learned<ArrowRight size={15} aria-hidden /></Link>
            </div>
            <table className="w-full self-center text-left text-[15px]" data-testid="home-proof">
              <thead><tr className="text-[13px] text-slate-400"><th className="pb-2 font-normal" scope="col"><span className="sr-only">What</span></th><th className="pb-2 font-normal" scope="col">Asked</th><th className="pb-2 font-normal" scope="col">FORGE found</th></tr></thead>
              <tbody>
                {FOUND.map((r) => (
                  <tr key={r.what + r.asked} className="border-t border-white/[0.08]">
                    <th scope="row" className="py-2.5 pr-3 font-normal text-slate-300">{r.what}</th>
                    <td className="py-2.5 pr-3 font-mono text-[14px] text-slate-300">{r.asked}</td>
                    <td className="py-2.5 font-mono text-[14px] text-slate-50"><span className="flex items-start gap-2"><Check size={15} aria-hidden className="mt-0.5 shrink-0 text-emerald-400" />{r.found}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        <Section id="agents" title="Your AI agent can use it too"><AgentTools /></Section>

        <Section id="results" title="Then build it" aside={<Link href="/systems?example=gripper&guide=1" className={more} data-testid="home-guide">This is the gripper. Build it step by step<ArrowRight size={15} aria-hidden /></Link>}>
          <div className="grid gap-3 md:grid-cols-3 md:gap-4 lg:gap-6" data-testid="home-results">
            <Result src="/home/finger.webp" w={960} h={640} title={`${s.safety_factor.toFixed(1)}× margin at the weakest point`}>
              Stress in one finger, with {s.load_factor === 2 ? "twice" : `${s.load_factor} times`} the motor&rsquo;s full grip. FORGE asks for {s.asked}×.
            </Result>
            <Result src="/home/drawing.webp" w={1100} h={778} title={`${p.sheets} drawing sheets, parts list, steps`} paper>
              One click gives a build package of {p.files} files. Every CAD file in it is read back and checked.
            </Result>
            <Result src="/home/print.webp" w={960} h={640} title={`${print.pieces} pieces ready to print`}>
              Already turned the right way up. About {print.filament_g} g of filament{print.supports ? "" : ", no supports"}.
            </Result>
          </div>
        </Section>

        <Section id="held" title="We printed one. It held 13 lb."
          aside={DEMO_VIDEO_URL ? <a href={DEMO_VIDEO_URL} data-testid="home-demo-video" className={more} target="_blank" rel="noreferrer">Watch the demo video<ArrowRight size={15} aria-hidden /></a> : undefined}>
          <div className="grid gap-6 rounded-xl bg-panel p-5 ring-1 ring-white/[0.08] sm:p-8 md:grid-cols-[minmax(0,1fr)_minmax(0,300px)] md:gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,340px)]" data-testid="home-held">
            <div className="self-center">
              <p className="max-w-[52ch] text-[19px] leading-snug text-slate-100 sm:text-[22px]">FORGE designed this shelf bracket and checked it for 5 kg. We printed it on a 3D printer in PLA, screwed it to a board and hung a bag from it.</p>
              <p className="mt-4 max-w-[52ch] text-[16px] leading-snug text-slate-300">We added weight to the bag: 2, 5, 8, then 13 lb (5.9 kg). It held about a minute at each, with no bend, crack or loose screw that we could see.</p>
              <p className="mt-4 max-w-[52ch] text-[14px] leading-snug text-slate-400" data-testid="home-held-limit">This was one test of one bracket, and it doesn&rsquo;t prove FORGE&rsquo;s safety factor. FORGE&rsquo;s stress check was for PETG, and printed parts are weaker across their layers.</p>
            </div>
            <figure className="mx-auto w-full max-w-[300px] md:max-w-none">
              <Soft src="/home/proof-bracket.webp" width={720} height={900} loading="lazy" className="aspect-[4/5] h-auto w-full rounded-lg object-cover ring-1 ring-white/[0.08]"
                alt="An orange 3D-printed shelf bracket screwed to the end of a board, with a shopping bag hanging from it. A 40 lb kettlebell holds the board down." />
              <figcaption className="mt-2 text-[13px] leading-snug text-slate-400">The printed bracket with 13 lb hanging from it.</figcaption>
            </figure>
          </div>
        </Section>
      </main>
      <footer className="mx-auto mt-10 sm:mt-16 w-full max-w-[1320px] px-4 lg:px-8"><p className="border-t border-white/[0.08] pt-5 text-[13px] leading-relaxed text-slate-400">FORGE&rsquo;s checks are calculations and CAD measurements. These three machines have not been built. Only the shelf bracket above was load-tested, once.</p></footer>
    </div>
  );
}
