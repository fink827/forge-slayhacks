"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import clsx from "clsx";
import SiteNav from "@/components/SiteNav";
import { giveRequest } from "@/lib/handoff";
import { EXAM, MADE, opens, score, verdict, type MadeMachine } from "@/lib/made";
import { systems } from "@/lib/systems";
import { useLive } from "./live";
import LivePicture from "./LivePicture";

const more = "hit font-medium text-accent-soft hover:text-slate-50";

function Machine({ m, first, live, point, watch, asks }: {
  m: MadeMachine; first: boolean; live: boolean; point: ReturnType<typeof useLive>["point"]; watch: ReturnType<typeof useLive>["watch"]; asks: boolean;
}) {
  return (
    <li className="flex flex-col" data-testid="made-machine" data-id={m.id} data-live={live || undefined}>
      <Link href={opens(m.id)} prefetch={false} data-testid={`made-open-${m.id}`} className="group block rounded-xl" {...point(m.id)}>
        <LivePicture id={m.id} live={live} eager={first} watch={watch} className="ring-white/[0.07]" />
        <span className="mt-3 block whitespace-pre-line text-pretty text-[16px] leading-snug text-slate-100 group-hover:text-white">&ldquo;{m.request}&rdquo;</span>
      </Link>
      <div className="mt-1.5 flex items-baseline justify-between gap-4 text-[13px] leading-snug text-slate-400">
        <span>{m.parts} parts, {verdict(m)}</span>
        {asks && <Link href="/" onClick={() => giveRequest(m.request)} className={clsx(more, "shrink-0")} data-testid={`made-ask-${m.id}`}>Ask for your own<span className="sr-only">, starting from: {m.request}</span></Link>}
      </div>
    </li>
  );
}

/** Machines FORGE's own model designed, each with the sentence that asked for it. Every picture is of the solids FORGE built; pointed
 *  at, or in the middle of a phone's screen, the same solids move in its place. One click opens the machine. */
export default function Made() {
  const { at, point, watch } = useLive();
  const [asks, setAsks] = useState(false);        // FORGE's own model is there to be asked
  useEffect(() => { systems.ownStatus().then((s) => setAsks(s.available), () => undefined); }, []);
  const s = score();
  return (
    <div className="min-h-dvh bg-ground pb-16 text-slate-200" data-testid="made">
      <SiteNav />
      <main className="mx-auto w-full max-w-[1480px] px-4 lg:px-8">
        <div className="flex flex-col gap-x-12 gap-y-3 pb-6 pt-7 sm:pb-8 sm:pt-10 lg:flex-row lg:items-end lg:justify-between">
          <h1 className="shrink-0 text-[30px] font-semibold leading-[1.08] tracking-[-0.02em] text-slate-50 sm:text-[44px]">One sentence in.<br />Our own AI<br className="max-sm:hidden lg:max-xl:block xl:hidden" /> designed these.</h1>
          <div className="max-w-[62ch] text-[15px] leading-relaxed text-slate-300">
            <p>It is Qwen3.5 0.8B, a small open model that we trained further on one laptop. It had not been trained on any of these sentences, and each machine is its first answer, unedited. FORGE&rsquo;s ordinary code built it, checked it and measured it against the sentence.</p>
            {s && <p className="mt-2" data-testid="made-score">{s.wall ? <>We picked these from the right answers of round {s.wall.round} of its training. On the practice exam its latest round, round {s.round}, got <strong className="font-semibold text-slate-50">{s.right} of {s.of}</strong> machines right, with up to {s.tries} tries each. Round {s.wall.round} got {s.wall.right}.</>
              : <>We picked these from its right answers. On its {s.exam} exam it got <strong className="font-semibold text-slate-50">{s.right} of {s.of}</strong> machines right, with up to {s.tries} tries each.</>}
              {s.sealed && <> On the sealed exam, taken once, {s.sealed.round ? `round ${s.sealed.round}` : "it"} got <strong className="font-semibold text-slate-50">{s.sealed.right} of {s.sealed.of}</strong>{s.sealed.missed?.what === "designs" ? `, short of the ${s.sealed.missed.need} it needed` : ""}.
                {s.sealed.missed && <span data-testid="made-not-released"> {s.sealed.missed.what === "designs" ? "So" : "It missed the line, so"} the model is not released, and this site doesn&rsquo;t use it.</span>}</>}{" "}<Link href="/how-it-learned#scores" className={clsx(more, "inline-flex items-center gap-1 whitespace-nowrap")}>See the scores<ArrowRight size={14} aria-hidden /></Link></p>}
          </div>
        </div>
        <ul className="grid gap-x-6 gap-y-9 sm:grid-cols-2 lg:grid-cols-3" aria-label="Machines">
          {MADE.map((m, i) => <Machine key={m.id} m={m} first={i < 6} live={at === m.id} asks={asks} point={point} watch={watch} />)}
        </ul>
      </main>
      <footer className="mx-auto mt-14 w-full max-w-[1480px] px-4 lg:px-8">
        <p className="border-t border-white/[0.08] pt-5 text-[13px] leading-relaxed text-slate-400">{MADE.length - EXAM > 0 && <>FORGE&rsquo;s ordinary code made up {EXAM ? `${MADE.length - EXAM} of these sentences` : "these sentences"}, odd spelling included, to test the model. </>}{EXAM > 0 && <>{MADE.length - EXAM ? `The other ${EXAM}` : "These sentences"} are from its practice exam. </>}FORGE&rsquo;s checks are calculations and CAD measurements. None of these machines has been built in the real world. Where a plate would hide what moves, the picture shows it see-through.</p>
      </footer>
    </div>
  );
}
