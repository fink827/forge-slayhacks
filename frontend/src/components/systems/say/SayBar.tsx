"use client";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, ArrowUp, Check, Loader2, Mic, PenLine, Square, Undo2 } from "lucide-react";
import clsx from "clsx";
import { useDictation } from "@/lib/dictation";
import { ideas, one, spoken } from "@/lib/say";
import type { SysBuild } from "@/lib/systems";
import type { Last, Now, Say } from "./useSay";

/** Where a run is, in words. */
export function saying(now: Now): string {
  if (now.ahead) return now.ahead === 1 ? "Waiting for the AI model: one request is ahead" : `Waiting for the AI model: ${now.ahead} requests are ahead`;
  if (now.stage === "reading") return "FORGE is reading it";
  if (now.stage === "building") return now.by === "code" ? "FORGE's code read it. Building and checking the machine" : `Try ${now.n} of ${now.of}: FORGE is building and checking it`;
  return now.n === 1 ? "The AI model is writing the change" : `Try ${now.n} of ${now.of}: the AI model is writing it again, with FORGE's reasons`;
}

/** What came of the last sentence, on one line. The card in the panel has the rest. */
export function ended(l: Last, speak = false): string {
  if (!l.result) return l.message;
  const r = l.result, say = speak ? spoken : one;
  const asked = r.rows.filter((x) => x.how === "set"), more = r.rows.length - asked.length;
  switch (r.kind) {
    case "changed": return (r.failing.length ? `${r.failing.join(" and ")} now fail${r.failing.length === 1 ? "s" : ""}. ` : "") + (asked[0] ? say(asked[0]) : "Changed") + (asked.length > 1 ? `, and ${asked.length - 1} more` : "") + "."
      + (more ? ` ${more} more followed.` : "");
    case "refused": return "Refused; nothing was changed." + (speak && (r.errors[0] || r.why) ? ` ${r.errors[0] || r.why}` : "");
    case "declined": return r.holds === false ? "FORGE can't make this change from these words. Nothing was changed." : "The AI model says this can't be done. Nothing was changed.";
    case "same": return r.why;
    default: return r.why || "FORGE could not read that. Nothing was changed.";
  }
}

export function Elapsed() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t0 = Date.now(), id = setInterval(() => setS(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, []);
  return <span aria-hidden className="shrink-0 tabular-nums text-slate-400">{s} s</span>;
}

/** The line under the view: say a change to this machine, and it is made. */
export default function SayBar({ build, say, locked, canUndo, phone, className }: { build: SysBuild; say: Say; locked: boolean; canUndo: boolean; phone: boolean; className?: string }) {
  const [text, setText] = useState("");
  const [here, setHere] = useState<{ spec: SysBuild["spec"]; ideas: string[]; model: string | null } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const voice = useDictation(text, setText);
  const { now, last } = say;
  const running = now !== null;

  useEffect(() => {
    let live = true;
    ideas(build.spec).then((r) => { if (live) setHere({ spec: build.spec, ...r }); }, () => undefined);      // without them the line works as well
    return () => { live = false; };
  }, [build.spec]);

  async function go(sentence: string) {
    if (locked || running || !sentence.trim()) return;
    if (voice.listening) voice.toggle();
    if (phone) input.current?.blur();              // the keyboard goes, so that the machine can be seen changing
    if (await say.run(sentence.trim())) setText("");
  }
  const submit = (e: FormEvent) => { e.preventDefault(); if (running) say.stop(); else void go(text); };

  const good = (last?.kind === "changed" && !last.result?.failing.length) || last?.kind === "undone" || last?.kind === "same";
  // only ideas worked out for the machine on screen: the last one's would offer what has just been done
  const ideasNow = here && here.spec === build.spec ? here.ideas : [];
  const first: string | undefined = ideasNow[0];
  // the row of ideas can be wider than the line: it fades out at the edge while there is more of it that way
  const [row, setRow] = useState<HTMLDivElement | null>(null);
  const [more, setMore] = useState(false);
  const measure = useCallback(() => { setMore(!!row && row.scrollWidth - row.clientWidth - row.scrollLeft > 4); }, [row]);
  useEffect(() => {
    if (!row) return;
    const watch = new ResizeObserver(measure);
    watch.observe(row);
    return () => watch.disconnect();
  }, [row, measure, here]);
  return (
    <section aria-label="Change this machine" data-testid="say-bar" className={clsx("min-w-0", className)}>
      <form onSubmit={submit} className={clsx("flex items-center gap-1 rounded-lg bg-ground pl-3 pr-1 ring-1 transition focus-within:ring-2 focus-within:ring-accent-soft", running ? "ring-accent/60" : "ring-accent/35 hover:ring-accent/60")}>
        <label htmlFor="say-text" className="flex shrink-0 items-center gap-2 text-[14px] font-semibold text-slate-50"><PenLine size={15} aria-hidden className="text-accent" />Change it</label>
        {/* 16 px on a phone: Safari zooms into a smaller field */}
        <input id="say-text" ref={input} value={text} onChange={(e) => setText(e.target.value)} maxLength={300} readOnly={running} autoComplete="off" enterKeyHint="go"
          placeholder={voice.listening ? "Listening…" : first && !phone ? first.charAt(0).toLowerCase() + first.slice(1) : "in your words"} aria-describedby="say-hint" data-testid="say-text"
          className="h-11 min-w-0 flex-1 bg-transparent pl-2 text-[16px] text-slate-50 outline-none placeholder:text-slate-500 lg:text-[15px]" />
        {voice.supported && !running && (
          <button type="button" onClick={voice.toggle} disabled={locked} aria-pressed={voice.listening} aria-label={voice.listening ? "Stop listening" : "Speak your change"} data-testid="say-voice"
            title="Your browser turns the speech into text (in Chrome the audio goes to Google's speech service). FORGE gets only the text, and nothing changes until you send it."
            className={clsx("grid h-11 w-11 shrink-0 place-items-center rounded-md disabled:opacity-40 lg:h-8 lg:w-8", voice.listening ? "bg-red-500/20 text-red-300 ring-1 ring-red-500/40" : "text-slate-400 hover:bg-white/5 hover:text-slate-100")}>
            {voice.listening ? <Square size={13} aria-hidden /> : <Mic size={16} aria-hidden />}
          </button>
        )}
        {/* one button for both, so the focus stays on it when a run starts or ends */}
        <button type="submit" disabled={!running && (locked || !text.trim())} aria-label={running ? "Stop" : "Change the machine"} data-testid="say-go"
          className={clsx("grid h-9 w-10 shrink-0 place-items-center rounded-md lg:h-8 lg:w-9", running ? "text-slate-100 ring-1 ring-inset ring-white/20 hover:bg-white/[0.06]"
            : "bg-accent text-on-accent hover:bg-accent-hover disabled:bg-white/[0.08] disabled:text-slate-500")}>
          {running ? <Square size={12} aria-hidden /> : <ArrowUp size={17} aria-hidden />}
        </button>
      </form>
      <span id="say-hint" className="sr-only">Say one change in your own words{first ? `, for example “${first}”` : ""}. FORGE builds and checks the machine before it changes.</span>
      <p role="status" className="sr-only" data-testid="say-said">{now ? `${saying(now)}.` : last ? ended(last, true) : voice.error ?? ""}</p>

      {/* one line, always there, so nothing jumps: what is going on, what came of it, or what one could say */}
      <div className="mt-1 flex min-h-8 items-center gap-2 text-[13px] leading-snug">
        {now ? (
          <><Loader2 size={14} aria-hidden className="shrink-0 animate-spin text-accent" /><span aria-hidden className="min-w-0 flex-1 text-slate-200" data-testid="say-now">{saying(now)}</span><Elapsed /></>
        ) : last ? (
          <>
            {good ? <Check size={14} aria-hidden className="shrink-0 text-emerald-300" /> : <AlertTriangle size={14} aria-hidden className="shrink-0 text-amber-300" />}
            <span aria-hidden className={clsx("line-clamp-2 min-w-0 flex-1", good ? "text-slate-200" : "text-amber-100")} data-testid="say-ended">{ended(last)}</span>
            {last.kind === "changed" && canUndo && (
              <button type="button" onClick={() => { say.undo(); input.current?.focus({ preventScroll: true }); }} disabled={locked} data-testid="say-undo"
                className="hit-44v flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-slate-100 ring-1 ring-white/20 hover:bg-white/[0.06] disabled:opacity-50"><Undo2 size={13} aria-hidden />Undo</button>)}
            <button type="button" onClick={() => { say.clear(); input.current?.focus({ preventScroll: true }); }} className="hit-44v shrink-0 rounded-md px-2 py-1.5 text-slate-400 hover:text-slate-100" data-testid="say-more">Ideas</button>
          </>
        ) : voice.error ? <span className="text-amber-100">{voice.error}</span>
        : ideasNow.length > 0 && (
          <div ref={setRow} onScroll={measure} role="group" aria-label="Changes that fit this machine" data-testid="say-ideas" tabIndex={locked ? 0 : undefined /* its buttons are off: the keys can still scroll it */}
            className={clsx("-mx-2 flex min-w-0 items-center gap-2 overflow-x-auto px-2 py-1 [scrollbar-width:none] lg:mx-0 lg:px-0", more && "[mask-image:linear-gradient(to_right,black_calc(100%-4rem),transparent)]")}>
            {ideasNow.map((t) => (
              <button key={t} type="button" disabled={locked} onClick={() => { setText(t); void go(t); }}
                className="hit-44v shrink-0 whitespace-nowrap rounded-full px-3 py-1 text-slate-300 ring-1 ring-white/15 hover:bg-white/[0.05] hover:text-slate-50 disabled:opacity-50">{t}</button>))}
          </div>)}
      </div>
    </section>
  );
}
