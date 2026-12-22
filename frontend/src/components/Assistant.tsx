"use client";
import { AlertTriangle, ArrowUp, Cpu, Info, Loader2, Mic, Sparkles, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { useForge } from "@/lib/store";
import ApiKeySettings from "./ApiKeySettings";
import { activeAi } from "@/lib/llm";
import { useDictation } from "@/lib/dictation";
import { reducedMotion } from "@/lib/store/util";
import { suggestionsFor } from "@/lib/suggest";
import type { Change, Message, ParamValue } from "@/lib/types";
import RefusalQuestion from "./RefusalQuestion";
import { FixTable, ReviewStrip } from "./Review";
import { AskCard } from "./AskCard";
import { PrintCard } from "./PrintCard";

/** Honest progress: elapsed seconds since the indicator appeared. For the eye only: inside a status
 *  region a screen reader would read out every second. */
export function Elapsed() {
  const [t0] = useState(() => Date.now());
  const [now, setNow] = useState(t0);
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(id); }, []);
  const s = (now - t0) / 1000;
  return s >= 1 ? <span aria-hidden className="font-mono text-slate-500">{s.toFixed(0)} s</span> : null;
}

function fmtVal(v: ParamValue | null | undefined) {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(+v.toFixed(3));
  if (typeof v === "boolean") return v ? "on" : "off";
  return String(v ?? "—").replace(/_/g, " ").replace(/^m(?=\d)/, "M");
}

export function ChangeChips({ changes: all }: { changes: Change[] }) {
  // "custom" is FORGE's own name for a shape that is no named part type: it tells a reader nothing
  const changes = all.filter((c) => !(c.param === "template" && c.to === "custom"));
  if (!changes.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1">
      {changes.map((c) => (
        <span key={c.param} className="inline-flex items-center gap-1 rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[11px] text-slate-300 ring-1 ring-white/[0.07]">
          <span className="text-slate-500">{c.label}</span>
          {c.from !== null && c.from !== undefined && <span className="text-slate-500 line-through decoration-slate-600">{fmtVal(c.from)}</span>}
          <span className="font-medium text-slate-50">{fmtVal(c.to)}</span>{c.unit ? <span className="text-slate-500">{c.unit}</span> : null}
        </span>
      ))}
    </div>
  );
}

/** The strength question a reply's notes tell the user to ask ("Ask “will it hold 10 kg?” …"), as a button that asks it. */
function NextQuestion({ notes }: { notes?: string[] }) {
  const busy = useForge((s) => !!s.busy);
  const ask = useForge((s) => s.sendMessage);
  const question = notes?.map((n) => /[Aa]sk “(will it hold [^”]{1,24}\?)”/.exec(n)?.[1]).find(Boolean);
  if (!question) return null;
  return (
    <button type="button" disabled={busy} onClick={() => ask(question)}
      className="mt-2 min-h-7 rounded-md px-2.5 py-1 text-[12px] text-slate-200 ring-1 ring-white/10 transition-colors hover:bg-white/[0.06] hover:text-slate-50 disabled:opacity-40 max-md:min-h-11">
      {question[0].toUpperCase() + question.slice(1)}
    </button>
  );
}

/** `last`: the newest message, whose question can still be answered; an older one is plain text. */
function Bubble({ m, last }: { m: Message; last: boolean }) {
  const versions = useForge((s) => s.project?.versions || []);
  const v = m.version_id ? versions.find((x) => x.id === m.version_id) : null;
  if (m.role === "system") {
    return (
      <div className="flex items-start gap-2 px-1 text-[12px] text-slate-500">
        <Info size={12} className="mt-0.5 shrink-0" /><div>{m.content}{v && <span className="ml-1 font-mono text-slate-600">→ v{v.number}</span>}
        {m.meta?.changes && <ChangeChips changes={m.meta.changes} />}</div>
      </div>
    );
  }
  const user = m.role === "user";
  const meta = m.meta;
  return (
    <div className={clsx("flex", user && "justify-end")}>
      <div className={clsx("text-[13px] leading-relaxed", user ? "max-w-[88%] rounded-lg bg-white/[0.07] px-3 py-2 text-slate-100" : "w-full px-1 text-slate-200", m.pending && "opacity-70")}>
        {last && meta?.help ? <RefusalQuestion help={meta.help} />
          : <div className="whitespace-pre-wrap [overflow-wrap:anywhere]">{m.content}</div>}
        {meta?.changes && <ChangeChips changes={meta.changes} />}
        {meta?.review && <FixTable outcome={meta.review} compact />}
        {!!meta?.assumptions?.length && (
          <ul className="mt-2 space-y-0.5 text-[12px] text-slate-400">
            {meta.assumptions.map((a, i) => <li key={i} className="flex gap-1.5"><span className="text-slate-600">•</span>{a}</li>)}
          </ul>
        )}
        {last && !user && <NextQuestion notes={meta?.assumptions} />}
        {!!meta?.errors?.length && (
          <ul className="mt-2 space-y-1 rounded-lg bg-red-500/[0.08] p-2 text-[12px] text-red-300 ring-1 ring-red-500/20">
            {meta.errors.map((a, i) => <li key={i} className="flex gap-1.5"><AlertTriangle size={11} className="mt-0.5 shrink-0" />{a}</li>)}
          </ul>
        )}
        {!!meta?.warnings?.length && (
          <ul className="mt-2 space-y-0.5 text-[12px] text-amber-300/90">
            {meta.warnings.map((a, i) => <li key={i} className="flex gap-1.5"><AlertTriangle size={11} className="mt-0.5 shrink-0" />{a}</li>)}
          </ul>
        )}
        {!user && meta && (
          <div className="mt-2 flex items-center gap-2 text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1 rounded bg-white/5 px-1.5 py-0.5">
              {meta.engine === "llm" ? <Sparkles size={9} /> : <Cpu size={9} />}
              {meta.engine === "llm" ? `${meta.provider && meta.provider !== "anthropic" ? meta.provider_label || meta.provider : "Claude"} · ${meta.model}${meta.key_source === "user" ? " · your key" : ""}` : meta.engine === "rules" ? "Rule-based parser" : meta.engine === "fea" ? "FEA · gmsh + scikit-fem" : meta.engine === "import" ? "STEP import · OpenCascade" : meta.engine === "measure" ? "Measured · OpenCascade B-rep" : meta.engine === "requirements" ? "Requirements · read by rules, measured" : meta.engine === "review" ? "Design review · rules, verified by rebuild" : meta.engine}
            </span>
            {meta.action === "requirements" ? <button onClick={() => useForge.getState().setRightTab("requirements")} className="underline hover:text-slate-200">Open Goals</button>
              : meta.action && <span className="capitalize">{meta.action}</span>}
            {(meta.attempts || 1) > 1 && <span>{meta.attempts} attempts (validated repair)</span>}
            {v && <span className="ml-auto font-mono">→ v{v.number}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

// While the page loads, a keyboard user may already have moved to a button: the box then leaves the focus there.
let firstBox = true;

export function PromptBox({ autoFocus, large }: { autoFocus?: boolean; large?: boolean }) {
  const [text, setText] = useState("");
  const { ask, busy, build } = useForge();
  const ref = useRef<HTMLTextAreaElement>(null);
  const voice = useDictation(text, setText);
  useEffect(() => {
    if (!autoFocus) return;
    const first = firstBox;
    firstBox = false;
    const at = document.activeElement;
    if (first && at && at !== document.body) return;
    ref.current?.focus();
  }, [autoFocus]);
  const submit = async () => {
    const t = text.trim();
    if (!t || busy) return;
    setText("");
    await ask(t);
    // it never arrived (an error, and the conversation does not have it): the words go back into the box, unless
    // something else is being typed there
    const { error, project } = useForge.getState();
    const mine = project?.messages.filter((m) => m.role === "user").pop();
    if (error && !(mine?.content === t && !mine.pending)) setText((now) => now || t);
  };
  return (
    <div className="relative rounded-xl bg-raised ring-1 ring-white/10 transition focus-within:ring-2 focus-within:ring-accent-soft">
      <textarea ref={ref} value={text} onChange={(e) => setText(e.target.value)} rows={large ? 3 : 2} aria-label="Describe your part or change"
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
        placeholder={build ? "Describe a change… e.g. “make it 20% wider and add traction grooves”"
          : large ? "Say what you want to make, e.g. “a phone stand” or “a 65 mm wheel, 15 mm wide, 4 mm D-shaft”"
          : "Say what you want to make, e.g. “a phone stand” or “a 65 mm wheel”" /* two lines in the panel: a third would run under the hint */}
        className={clsx("block w-full resize-none bg-transparent px-3.5 pt-3 pb-10 text-slate-100 outline-none placeholder:text-slate-600", large ? "text-[16px]" : "text-[13px]")} />
      <div className="absolute inset-x-2 bottom-2 flex items-center">
        <span className="px-1.5 text-[11px] text-slate-500" data-testid="prompt-hint">
          {voice.listening ? "Listening… speak your request, then check it and press Enter" : voice.error ?? "Enter to send · Shift+Enter for newline"}
        </span>
        {voice.supported && (
          <button onClick={voice.toggle} disabled={!!busy} data-testid="voice-button" aria-pressed={voice.listening}
            aria-label={voice.listening ? "Stop listening" : "Speak your request"}
            title="Speak your request. Your browser turns the speech into text (in Chrome the audio goes to Google's speech service); FORGE receives only the text, and nothing is sent until you press Enter."
            className={clsx("hit-44 ml-auto mr-4 grid h-7 w-7 place-items-center rounded-md transition disabled:opacity-40",
              voice.listening ? "bg-red-500/20 text-red-300 ring-1 ring-red-500/40" : "text-slate-400 hover:bg-white/5 hover:text-slate-100")}>
            {voice.listening ? <Square size={12} /> : <Mic size={14} />}
          </button>
        )}
        <button onClick={submit} disabled={!text.trim() || !!busy} aria-label="Send"
          className={clsx(!voice.supported && "ml-auto", large ? "h-9 w-9 rounded-lg" : "h-7 w-7 rounded-md", "hit-44 grid place-items-center bg-accent text-on-accent transition hover:bg-accent-hover disabled:bg-white/10 disabled:text-slate-500")}>
          {busy?.kind === "chat" ? <Loader2 size={14} className="animate-spin" /> : <ArrowUp size={15} />}
        </button>
      </div>
    </div>
  );
}

export default function Assistant() {
  const { project, build, busy, ask, health, userKey, keyProvider } = useForge();
  const ai = activeAi(health, userKey, keyProvider);
  const [own, setOwn] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const msgs = project?.messages || [];
  const asks = !!msgs[msgs.length - 1]?.meta?.help;
  useEffect(() => {  // a refusal's question is read from its top: on a phone it can be taller than the panel
    const to = (asks && document.getElementById("refusal-question")) || end.current;
    to?.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "nearest" });
  }, [msgs.length, busy, asks]);
  const sugg = build ? build.recipe?.try ?? suggestionsFor(build.spec.template, build.spec.params ?? {}) : [];      // an everyday object names its own
  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1 space-y-3.5 overflow-y-auto px-3 py-3">
        {msgs.length === 0 && (
          <div className="px-1 py-1 text-[13px] leading-relaxed text-slate-400">
            <div className="mb-1 font-medium text-slate-200">Chat</div>
            Say what to make, or what to change. CAD code builds the shape; no AI draws it.
            <div className="mt-2 text-[12px] text-slate-500">
              {ai ? `Your words are read by ${ai.name} (${ai.model}${ai.yours ? ", your key" : ""}).` : "Your words are read by fixed rules, not AI."}
            </div>
            {!userKey && !health?.llm.configured && health?.llm.byok && (
              <div className="mt-3 border-t border-white/[0.06] pt-3">
                <button type="button" aria-expanded={own} onClick={() => setOwn(!own)} className="hit-44v text-[12px] text-slate-300 underline decoration-white/30 underline-offset-2 hover:text-slate-50">
                  Use your own AI key (optional)
                </button>
                {own && <div className="mt-2"><ApiKeySettings compact /></div>}
              </div>
            )}
          </div>
        )}
        {/* a new reply is read out; another project's conversation is a new log, which is not */}
        <div key={project?.id} role="log" aria-label="Conversation" className="space-y-3.5 empty:hidden">{msgs.map((m, i) => <Bubble key={m.id} m={m} last={i === msgs.length - 1} />)}</div>
        {busy?.kind === "chat" && (
          <div role="status" className="flex items-center gap-2 px-1 text-[12px] text-slate-500"><Loader2 size={12} className="animate-spin text-accent" />{busy.label}… <Elapsed /></div>
        )}
        {/* a strength question under way: its first estimate, for a user who came back to this tab */}
        <AskCard where="chat" />
        {/* how to print the part just built: figures the build already has */}
        {msgs.length > 0 && <PrintCard key={JSON.stringify([project?.id, project?.head_version_id])} />}
        <div ref={end} />
      </div>
      <div className="border-t border-white/[0.06] p-3">
        <ReviewStrip />
        {sugg.length > 0 && (
          <div data-testid="suggestions" className="mb-2 flex gap-1 p-px max-md:overflow-x-auto max-md:pb-1 md:flex-wrap">{/* one scrolling row on a phone, so the conversation keeps its room */}
            {sugg.slice(0, 6).map((s) => (
              <button key={s} disabled={!!busy} onClick={() => ask(s)}
                className="shrink-0 whitespace-nowrap rounded-md px-2 py-1 text-[12px] text-slate-300 ring-1 ring-white/10 transition-colors hover:bg-white/[0.06] hover:text-slate-50 disabled:opacity-40">{s}</button>
            ))}
          </div>
        )}
        <PromptBox />
      </div>
    </div>
  );
}
