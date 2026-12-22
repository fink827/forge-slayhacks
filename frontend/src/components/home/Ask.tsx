"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import Link from "next/link";
import { ArrowRight, ArrowUp, Ban, MoveHorizontal, TriangleAlert } from "lucide-react";
import OwnModelBox from "@/components/systems/OwnModelBox";
import { MACHINES, type MachineId } from "@/lib/homeMachines";
import { giveChange, giveMachine } from "@/lib/handoff";
import { systems, type ArchEvent, type OwnStatus } from "@/lib/systems";

/** One click each: two real changes to the robot base, made live on the page they open, and a language model's recorded
 *  design that FORGE builds again now and finds a fault in by running it. */
export const TRY = [
  { id: "wheel", icon: MoveHorizontal, href: "/systems?try=big-wheel", say: "Make the robot's left wheel 100 mm", then: "The other wheel and both skids follow" },
  { id: "deck", icon: Ban, href: "/systems?try=narrow-deck", say: "Narrow its deck to 40 mm", then: "FORGE refuses, and shows where" },
  { id: "screw", icon: TriangleAlert, href: "/systems?run=dev_arm_90", say: "Watch an arm hit its own screw", then: "Google Gemini designed this arm, and it passed every check standing still. FORGE runs it, finds the hit and offers a fix" },
];

/** The box for a machine in plain words while FORGE's own model answers. Without it, a box that changes the robot base
 *  (FORGE's own code reads the sentence, as on the machine page) and things to open. */
export default function Ask({ own, setOwn, onEvent, onRunning, onPeek }: {
  own: OwnStatus | null; setOwn: Dispatch<SetStateAction<OwnStatus | null>>; onEvent: (e: ArchEvent) => void; onRunning: (on: boolean) => void;
  /** The visitor points at something that is about this machine: the stage shows it. */
  onPeek: (id: MachineId) => void;
}) {
  const router = useRouter();
  useEffect(() => {
    let here = true;
    const none = () => { if (here) setOwn((o) => o ?? { available: false }); };
    const late = window.setTimeout(none, 1500);
    systems.ownStatus().then((s) => { if (here) setOwn(s); }, none);
    return () => { here = false; window.clearTimeout(late); };
  }, [setOwn]);
  const box = useRef<HTMLDivElement>(null);
  const [words, setWords] = useState("");
  const change = (e: FormEvent) => { e.preventDefault(); if (words.trim()) { giveChange(words.trim()); router.push("/systems"); } };
  // on a phone the machine stands above this box: when it arrives, both are brought into view once
  const said = (e: ArchEvent) => {
    onEvent(e);
    if (e.type === "solids" && window.innerWidth < 1024) window.setTimeout(() => box.current?.scrollIntoView({
      block: "end", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }), 60);
  };
  if (own?.available) {
    return (
      <div ref={box} className="scroll-mb-2 rounded-xl bg-panel/90 p-4 ring-1 ring-white/10 sm:p-5" data-testid="home-ask">
        <OwnModelBox large own={own} disabled={false} onRunning={onRunning} onEvent={said} onPeek={(name) => { const m = MACHINES.find((x) => x.name === name); if (m) onPeek(m.id); }}
          onProposal={(r, request) => { giveMachine(r, request); router.push("/systems"); }} />
      </div>
    );
  }
  return (
    <div data-testid="home-try" className={own ? "" : "invisible"}>
      <h2 className="text-[14px] font-semibold text-slate-100"><label htmlFor="home-change">Change the robot base</label></h2>
      <form onSubmit={change} onFocus={() => onPeek("robot_chassis")} className="mt-2 flex items-center gap-2 rounded-xl bg-raised p-1.5 pl-4 ring-1 ring-accent/50 focus-within:ring-2 focus-within:ring-accent-soft">
        <input id="home-change" value={words} onChange={(e) => setWords(e.target.value)} data-testid="home-change" maxLength={300} autoComplete="off" enterKeyHint="go"
          placeholder="make the wheels 100 mm" className="min-w-0 flex-1 bg-transparent py-1.5 text-[16px] text-slate-100 outline-none placeholder:text-slate-500 focus-visible:outline-none" />
        <button type="submit" disabled={!words.trim()} aria-label="Change it" data-testid="home-change-go" className="hit-44 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-accent text-on-accent hover:bg-accent-hover disabled:bg-white/10 disabled:text-slate-500"><ArrowUp size={18} /></button>
      </form>
      <ul className="mt-2 divide-y divide-white/[0.07] overflow-hidden rounded-xl bg-panel/90 ring-1 ring-white/10">
        {TRY.map((t) => (
          <li key={t.id}>
            <Link href={t.href} data-testid={`home-try-${t.id}`} onPointerEnter={() => { if (t.id !== "screw") onPeek("robot_chassis"); }} onFocus={() => { if (t.id !== "screw") onPeek("robot_chassis"); }} className="group flex items-center gap-3 px-4 py-3 transition-colors hover:bg-white/[0.05]">
              <t.icon size={18} className="shrink-0 text-accent" aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block text-[15px] font-medium leading-snug text-slate-50">{t.say}</span>
                <span className="block text-[13px] leading-snug text-slate-400">{t.then}</span>
              </span>
              <ArrowRight size={16} aria-hidden className="shrink-0 text-slate-500 transition-transform group-hover:translate-x-0.5 group-hover:text-slate-200" />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
