"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Check, Loader2, Mic, Square, X } from "lucide-react";
import clsx from "clsx";
import { systems, type ArchAttempt, type ArchEvent, type ArchResult, type OwnStatus } from "@/lib/systems";
import { api } from "@/lib/api";
import { useDictation } from "@/lib/dictation";
import { givenRequest, givePart } from "@/lib/handoff";
import Watch, { NOTHING_YET, watch } from "./Watch";
import Closest from "./Closest";

/** THE ONE PLACE for a measured success rate of FORGE's own model. Null: none has been measured, and the page gives no
 *  figure. Set it only from the sealed exam's result for the model that is being served, as one sentence with the date,
 *  the number of requests and what counted as a pass. */
export const OWN_MODEL_MEASURED: string | null = null;

/** Requests to start from: what the button says, and what it writes into the box. */
export const OWN_EXAMPLES = [
  ["Robot base", "A two-wheel robot base with 80 mm wheels that carries 1.5 kg up a 5° ramp."],
  ["Gear reduction", "A NEMA 17 motor with an 18-tooth pinion that drives a 64-tooth gear."],
  ["Gripper", "A two-finger gripper with 90 mm fingers that holds an object of 120 g."],
  ["Motor and wheel", "A NEMA 17 motor on an L-bracket above a 120 x 80 mm base plate, with a 50 mm wheel on its shaft."],
] as const;

/** What FORGE makes, in the words of its own model's lessons (backend/forge/systems/kind_words.py). */
const MAKES = "It makes stands, shelves, tables and boxes; turntables; robot bases, cars and carts; robot arms, grippers and barriers; gearboxes, winches and reels.";

type Now = { ahead: number } | { n: number; of: number; stage: "writing" | "building" | "comparing" | "mending" };

const verdict = (a: ArchAttempt) => (a.ok ? (a.mended?.length ? "FORGE's code corrected it, and now no check fails" : "built, and no check fails") : a.built ? "built, but FORGE's checks fail" : "FORGE could not build it");
function saying(now: Now) {
  if ("ahead" in now) return now.ahead === 1 ? "Waiting: one request is ahead of yours" : `Waiting: ${now.ahead} requests are ahead of yours`;
  return `Proposal ${now.n} of ${now.of}: ${now.stage === "writing" ? "the model is writing it" : now.stage === "building" ? "FORGE is building and checking it" : now.stage === "mending" ? "FORGE's own code is correcting a slip in it" : "FORGE is comparing it with your words"}`;
}

function Elapsed() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t0 = Date.now(), id = setInterval(() => setS(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, []);
  return <span aria-hidden className="ml-auto shrink-0 pl-2 tabular-nums text-slate-400">{s} s</span>;
}

/** Describe a machine and FORGE's own small model proposes it: no key, on FORGE's own server (backend/forge/systems/own.py).
 *  Rendered only while that model answers. */
/** How long, at least, the visitor sees their machine and its checks on the front page before the page moves to it. */
const SHOWN_MS = 2000;

export default function OwnModelBox({ own, disabled, large = false, onRunning, onProposal, onEvent, onPeek }: {
  own: Extract<OwnStatus, { available: true }>; disabled: boolean;
  /** On the front page, where this is the first thing to do. */
  large?: boolean;
  onRunning: (on: boolean) => void; onProposal: (r: ArchResult, request: string) => void;
  /** Everything the server says about a run, as it comes: the front page draws the machine from it. */
  onEvent?: (e: ArchEvent) => void;
  /** The example the visitor points at or has taken. */
  onPeek?: (name: string) => void;
}) {
  const [text, setText] = useState<string>(large ? givenRequest() ?? OWN_EXAMPLES[0][1] : "");      // on the front page one click is enough to see it work
  const [now, setNow] = useState<Now | null>(null);        // set while a run goes on
  const [attempts, setAttempts] = useState<ArchAttempt[]>([]);
  const [seen, setSeen] = useState(NOTHING_YET);
  const [end, setEnd] = useState<{ kind: "error" | "none" | "declined" | "stopped"; text: string; r?: ArchResult } | null>(null);
  const [asked, setAsked] = useState("");
  const [offer, setOffer] = useState<{ label: string; words: string } | null>(null);      // what was typed is one part, which needs no model
  const router = useRouter();
  const abort = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const asking = useRef(false);
  const voice = useDictation(OWN_EXAMPLES.some(([, r]) => r === text) ? "" : text, (t) => { setText(t); setOffer(null); });      // spoken words take the place of an example
  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => { if (large && givenRequest()) input.current?.focus(); }, [large]);     // brought from /made: to be changed
  const told = useRef<HTMLDivElement>(null);
  useEffect(() => { told.current?.scrollIntoView({ block: "nearest" }); }, [end]);     // why it ended without a machine is never off the screen
  const running = now !== null;
  const ready = !disabled && text.trim().length >= own.min;

  /** One part named in plain words is made by FORGE's own rules in a second: offered before the model is asked for a machine. */
  async function ask() {
    const words = text.trim();
    const part = OWN_EXAMPLES.some(([, r]) => r === words) ? null
      : await Promise.race([api.partOffer(words).then((r) => r.part, () => null), new Promise<null>((r) => setTimeout(() => r(null), 6000))]);
    if (!input.current) return;
    if (part) { setEnd(null); setAttempts([]); setOffer({ label: part.label, words }); } else void run();
  }

  async function run() {
    setOffer(null);
    const stop = abort.current = new AbortController();
    const request = text.trim();
    setAsked(request);
    let got: ArchResult | null = null, wrong: string | null = null, n = 0, shownAt = 0;
    setEnd(null); setAttempts([]); setSeen(NOTHING_YET); setNow({ n: 1, of: 3, stage: "writing" }); onRunning(true);
    try {
      await systems.own(request, (e) => {
        onEvent?.(e); setSeen((w) => watch(w, e));
        if (e.type === "solids") shownAt = Date.now();
        if (e.type === "queued") setNow({ ahead: e.ahead });
        else if (e.type === "working") setNow({ n: e.n ?? 1, of: e.of ?? 3, stage: e.stage ?? "writing" });
        else if (e.type === "attempt") { n = e.n; setAttempts((a) => [...a, e]); }
        else if (e.type === "error") wrong = e.message;
        else if (e.type === "result") got = e.data;
      }, stop.signal);
    } catch (e) { wrong = e instanceof Error ? e.message : String(e); }
    if (stop.signal.aborted && !input.current) return;      // the box was closed
    // A machine that was built and checked fast arrives with its checks and its result in one read of the stream, and the page would leave
    // before it had drawn them. The visitor sees their machine and its checks for at least SHOWN_MS from the moment it came, whatever the
    // timing; a slower build has used that time already. (The build itself is not delayed.)
    if (large && shownAt && !wrong && !stop.signal.aborted)
      await new Promise<void>((done) => {
        const t = window.setTimeout(done, Math.max(0, SHOWN_MS - (Date.now() - shownAt)));
        stop.signal.addEventListener("abort", () => { window.clearTimeout(t); done(); }, { once: true });
      });
    if (stop.signal.aborted && !input.current) return;
    setNow(null); onRunning(false);
    const r = got as ArchResult | null;
    if (stop.signal.aborted) setEnd({ kind: "stopped", text: "Stopped. Nothing was changed." });
    else if (wrong) setEnd({ kind: "error", text: wrong });
    else if (r?.build) onProposal(r, request);
    else if (r?.declined) setEnd({ kind: "declined", text: r.declined, r });
    else if (r) setEnd({ kind: "none", text: `The model reached ${r.stopped_by}${n ? "" : " before its first proposal was ready"}. FORGE could not build a machine from what it wrote. Try fewer parts or simpler words, or start from one of the examples.` });
  }

  function submit(e?: FormEvent) {
    e?.preventDefault();
    if (running) abort.current?.abort();
    else if (ready && !asking.current) { asking.current = true; void ask().finally(() => { asking.current = false; }); }
  }

  const last = attempts[attempts.length - 1];
  const Title = large ? "h2" : "h3";
  return (
    <section aria-labelledby="own-title" data-testid="own-model" className={large ? "relative" : "mt-4"}>
      <Title id="own-title" className={clsx("font-semibold text-slate-50", large ? "text-[17px]" : "text-[14px]")}>Describe a machine</Title>
      <p id="own-what" className={clsx(large && running && "sr-only", "mt-1 leading-snug text-slate-400", large ? "text-[13px]" : "text-[12px]")}>
        {large ? <>FORGE&apos;s own small AI model proposes it and can be wrong. FORGE then builds it and checks it, with ordinary code.</> : <>
        No key needed. A small AI model trained for FORGE, running on FORGE&apos;s own server, proposes the machine, and it can be
        wrong. FORGE then builds it and checks it. Those checks are ordinary code, not AI.</>}
        {OWN_MODEL_MEASURED && <> <span data-testid="own-measured">{OWN_MODEL_MEASURED}</span></>}
      </p>
      <form onSubmit={submit}>
        <div className="relative mt-2">
          <textarea ref={input} value={text} onChange={(e) => { setText(e.target.value); setOffer(null); }} onFocus={(e) => { if (large && text === OWN_EXAMPLES[0][1]) e.target.select(); }} readOnly={running} rows={large && running ? 2 : 3} maxLength={own.max}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if (!running) submit(); } }}
            placeholder="What should it do? How big, and what must it carry?" aria-labelledby="own-title" aria-describedby="own-what" data-testid="own-request"
            className={clsx("block w-full rounded-lg bg-ground outline-none", voice.supported && !running && "pr-12", large ? "resize-none p-3.5 text-[17px] leading-snug" : "resize-y p-2.5 text-[14px]", "ring-1 ring-white/10 placeholder:text-slate-600 focus:ring-2 focus:ring-accent-soft",
              running ? "text-slate-300" : "text-slate-100")} />
          {voice.supported && !running && (
            <button type="button" onClick={voice.toggle} disabled={disabled} aria-pressed={voice.listening} aria-label={voice.listening ? "Stop listening" : "Say it instead of typing"} data-testid="own-mic"
              title="Your browser turns the speech into text (in Chrome the audio goes to Google's speech service). FORGE gets only the text, and nothing is sent until you press Build it."
              className={clsx("absolute bottom-1 right-1 grid h-11 w-11 place-items-center rounded-lg", voice.listening ? "bg-red-500/15 text-red-300" : "text-slate-400 hover:bg-white/[0.06] hover:text-slate-100")}>
              {voice.listening ? <Square size={14} aria-hidden /> : <Mic size={18} aria-hidden />}
            </button>)}
        </div>
        {voice.error && <p role="status" className="mt-1.5 text-[12px] text-amber-200">{voice.error}</p>}
        {offer && (
          <div data-testid="own-part" className="mt-3 rounded-lg bg-white/[0.04] p-3 ring-1 ring-white/10">
            <p className={clsx("font-medium text-slate-50", large ? "text-[15px]" : "text-[13px]")}>{offer.label}: that is one part.</p>
            <p className={clsx("mt-0.5 leading-snug text-slate-400", large ? "text-[13px]" : "text-[12px]")}>FORGE&apos;s own rules make it right away, without AI.</p>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2">
              <button type="button" autoFocus data-testid="own-part-make" onClick={() => { givePart(offer.words); router.push("/parts"); }}
                className="hit-44v flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">Make the part<ArrowRight size={14} aria-hidden /></button>
              <button type="button" data-testid="own-part-machine" onClick={() => void run()} className="hit-44v text-[13px] text-slate-300 underline decoration-white/30 underline-offset-4 hover:text-slate-50">No, a machine</button>
            </div>
          </div>)}
        <div role="group" aria-label="Example requests" className={clsx("mt-2 flex flex-wrap items-center gap-x-2 gap-y-3", (offer || (large && (running || end?.kind === "declined"))) && "hidden")}>
          {!large && <span aria-hidden className="text-[12px] text-slate-500">Try</span>}
          {OWN_EXAMPLES.map(([name, request]) => (
            <button key={name} type="button" disabled={running || disabled} title={request} aria-label={`${name}: writes “${request}” into the box`}
              onPointerEnter={() => onPeek?.(name)}
              onClick={() => { onPeek?.(name); setText(request); setOffer(null); setEnd(null); setAttempts([]); input.current?.focus(); }}
              className={clsx("hit-44v rounded-full py-1 text-slate-300 ring-1 ring-white/15 hover:bg-white/[0.05] hover:text-slate-100 disabled:opacity-50", large ? "px-2 text-[13px] sm:px-[0.55rem]" : "px-2.5 text-[12px]")}>{name}</button>
          ))}
        </div>
        <div className={clsx("flex flex-wrap items-center gap-x-3 gap-y-1.5", large && running ? "absolute right-0 top-0" : "mt-3", offer && "hidden")}>
          {/* one button for both, so the focus stays on it when a run starts or ends */}
          <button type="submit" disabled={!running && !ready} data-testid="own-go"
            className={clsx("hit-44v flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md", large && !running ? "px-5 py-2.5 text-[15px]" : "px-3 py-1 text-[13px]",
              running ? "text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05]"
                : "bg-accent font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500")}>
            {running ? <><Square size={12} aria-hidden />Stop</> : "Build it"}
          </button>
          <span className={clsx("min-w-0 text-[12px] leading-snug text-slate-500", large && running && "hidden")}>Up to three proposals. Model: {own.model}.</span>
        </div>
      </form>
      {/* said to a screen reader as it happens, without the seconds */}
      <p role="status" className="sr-only" data-testid="own-said">
        {now && `${last ? `Proposal ${last.n}: ${verdict(last)}. ` : ""}${saying(now)}.`}{end?.kind === "stopped" && end.text}
        {offer && `${offer.label}: that is one part. FORGE's own rules make it right away, without AI.`}
      </p>
      {(running || attempts.length > 0) && (
        <ol className={clsx("mt-3 space-y-1.5", large ? "text-[13px]" : "text-[12px]")} aria-label="Proposals" data-testid="own-progress">
          {attempts.map((a) => (
            <li key={a.n} className="flex gap-2 rounded-md bg-white/[0.03] px-2.5 py-2 ring-1 ring-white/[0.06]">
              {a.ok ? <Check size={14} aria-hidden className="mt-px shrink-0 text-emerald-300" /> : <X size={14} aria-hidden className="mt-px shrink-0 text-amber-300" />}
              <div className="min-w-0 flex-1 break-words leading-snug">
                <span className={a.ok ? "text-emerald-300" : "text-amber-200"}>Proposal {a.n} of 3: {verdict(a)}</span>
                {a.asked_as && (
                  <span className="mt-0.5 block text-slate-300" data-testid="own-asked-as">
                    The model&apos;s earlier proposals were another kind of thing, so FORGE&apos;s code (not the model) asked it in other words: <q>{a.asked_as}</q>.
                  </span>)}
                {a.mended && a.mended.length > 0 && (
                  <span className="mt-0.5 block text-slate-300" data-testid="own-mended">
                    The model wrote it with {a.model_problems?.[0] ? <q className="text-slate-400">{a.model_problems[0]}</q> : "a slip"}.
                    {" "}FORGE&apos;s code (not the model) corrected it: {a.mended.join(" ")}
                  </span>)}
                {a.problems.slice(0, large && running ? 1 : 2).map((p) => <span key={p} className={clsx("mt-0.5 text-slate-400", large && running ? "line-clamp-1" : "line-clamp-2")}>{p}</span>)}
                {a.problems.length > 2 && !(large && running) && <span className="mt-0.5 block text-slate-500">and {a.problems.length - 2} more</span>}
              </div>
            </li>
          ))}
          {now && (
            <li className="flex items-start gap-2 rounded-md bg-white/[0.03] px-2.5 py-2 leading-snug text-slate-200 ring-1 ring-white/[0.06]">
              <Loader2 size={14} aria-hidden className="mt-px shrink-0 animate-spin text-accent" />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline"><span className="min-w-0 flex-1">{saying(now)}</span><Elapsed /></div>
                {/* from the server's first word of a try (never for a request FORGE declines without asking the model): the box is there
                    before the model's first word, and keeps its height */}
                {"stage" in now && seen !== NOTHING_YET && <Watch now={seen} writing={now.stage === "writing"} large={large} of={now.of} />}
              </div>
            </li>)}
        </ol>)}
      {end?.kind === "stopped" && <p aria-hidden className="mt-2 text-[12px] text-slate-400">{end.text}</p>}
      {end?.kind === "declined" && (
        <div ref={told} role="alert" data-testid="own-declined" className="mt-3 rounded-lg bg-white/[0.04] p-3 leading-snug text-slate-300 ring-1 ring-white/10">
          {end.r?.listed ? <>
            <p className={clsx("font-medium text-slate-50", large ? "text-[15px]" : "text-[13px]")}>FORGE can&apos;t make {end.r.listed.what}.</p>
            <p className={clsx("mt-0.5 text-slate-400", large ? "text-[13px]" : "text-[12px]")} data-testid="own-listed">{end.r.listed.why} This comes from FORGE&apos;s own list of what it can
              make, not from the AI model, which was not asked. {MAKES}</p>
          </> : end.r?.refusal && !end.r.refusal.holds ? <>
            <p className={clsx("font-medium text-slate-50", large ? "text-[15px]" : "text-[13px]")}>FORGE can&apos;t make this from your words.</p>
            <p className={clsx("mt-0.5 text-slate-400", large ? "text-[13px]" : "text-[12px]")} data-testid="own-refused">The AI model turned it down{end.r.refusal.can
              ? `, though FORGE can make ${end.r.refusal.can}` : ""}. Try other words. {MAKES}</p>
          </> : <>
            <p className={clsx("font-medium text-slate-50", large ? "text-[15px]" : "text-[13px]")}>Not with the parts FORGE has, says the model.</p>
            <p className={clsx("mt-0.5 text-slate-400", large ? "text-[13px]" : "text-[12px]")}>Its reason: <q className="text-slate-300">{end.text}</q>. It can be wrong, so try other words.</p>
          </>}
          <Closest request={asked} large={large} />
        </div>)}
      {end?.kind === "none" && (       /* every proposal failed: a machine that works comes first, what went wrong second */
        <div className="mt-3 rounded-lg bg-white/[0.04] p-3 text-[12px] ring-1 ring-white/10" data-testid="own-none-close">
          <Closest request={asked} large={large} n={1} title="This one is close and passes: open it" /></div>)}
      {(end?.kind === "error" || end?.kind === "none") && (
        <div ref={told} role="alert" data-testid="own-error" className={clsx("mt-3 rounded-md p-2.5 text-[12px] leading-snug ring-1",
          end.kind === "error" ? "bg-red-500/10 text-red-200 ring-red-500/25" : "bg-amber-500/[0.08] text-amber-100 ring-amber-500/25")}>{end.text}</div>)}
    </section>
  );
}
