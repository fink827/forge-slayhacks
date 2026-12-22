"use client";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, Loader2, Square, Trash2, X } from "lucide-react";
import Link from "next/link";
import clsx from "clsx";
import { api, setUserKey } from "@/lib/api";
import { providerById } from "@/lib/llm";
import { useForge } from "@/lib/store";
import { KEY_LS, KEY_PROVIDER_LS, lsGet } from "@/lib/store/util";
import ApiKeySettings from "../ApiKeySettings";
import { fmtVal, ownLast, systems, type ArchAttempt, type ArchResult, type SysBuild, type SysCheck, type SysDuty, type SysEdit, type SysSaved, type SysSpec } from "@/lib/systems";
import AskedMeasured, { plainRenamed } from "./AskedMeasured";
import Closest from "./Closest";
import NumberInput from "./NumberInput";
import { failures, type Instead } from "@/lib/nearest";
import OwnModelBox from "./OwnModelBox";
import { checkName } from "./checkNames";

const REQUESTS = [
  "A two-wheel robot base driven by two NEMA 17 stepper motors that carries 1 kg up a 5° ramp.",
  "A small two-wheel robot base, about 140 mm long, with 70 mm wheels on StepperOnline 17HS19-2004S1 motors, to carry 0.5 kg.",
  "A stand that holds one NEMA 17 motor on an L-bracket above a base plate, with a 60 mm wheel on its shaft.",
];

/** One run of the Systems Architect as it was saved on the day it was measured: a copy of a file of
 *  docs/evidence/systems/architect_runs/heldout (a test holds the two equal). Shown to a visitor without a key,
 *  always under the word "recording". */
export interface RecordedRun {
  id: string; request: string; date: string; model: string; tokens: number; seconds: number;
  attempts: ArchAttempt[]; notes: string[]; spec: unknown;
  /** The checks FORGE ran on the accepted proposal on that day. Today's code may run more. */
  checks?: { id: string; status: string }[];
}
export const RECORDED_PROVIDER = "Google Gemini";
/** The recordings a visitor without a key can open. Each is a byte-for-byte copy of its evidence file
 *  (backend/tests/test_systems_judge_1211.py holds them equal); `about` says which run it is and how its set went. */
export const RECORDINGS = {
  h2_inspection_bridge: {
    load: () => import("./recorded/h2_inspection_bridge.json").then((m) => m.default as unknown as RecordedRun),
    about: (id: string) => <>It is request <span className="font-mono text-[11px]">{id}</span> of the second held-out set, each request sent once: 11 of its 13 designs
      passed FORGE&apos;s checks and the numbers the request states, and 5 of the 13, this one among them, also had every part
      where the request put it, measured afterwards by a grader written after the outputs were seen.</>,
  },
  held_gears_5: {
    load: () => import("./recorded/held_gears_5.json").then((m) => m.default as unknown as RecordedRun),
    about: (id: string) => <>It is the held-out request <span className="font-mono text-[11px]">{id}</span>, one of the 8 of 12 that
      passed the checks FORGE had on that day (see below for the 4 that did not).</>,
  },
  dev_arm_90: {
    load: () => import("./recorded/dev_arm_90.json").then((m) => m.default as unknown as RecordedRun),
    about: (id: string) => <>It is request <span className="font-mono text-[11px]">{id}</span> of the development set. FORGE&apos;s code was changed until
      that set passed, so it says nothing about how often a model succeeds. Its checks looked at the machine standing still; run it to see what they missed.</>,
  },
};
/** The recording whose machine passed and stops on its own screw when it is run (backend/tests/test_systems_motion_fix.py
 *  holds the file equal to its evidence, and the fault and its fix to what geometry gives). */
export const RUN_AND_STOP = "dev_arm_90" as const;
export type RecordingId = keyof typeof RECORDINGS;
export const isRecording = (id: string | null): id is RecordingId => !!id && Object.prototype.hasOwnProperty.call(RECORDINGS, id);
export const dayOf = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

/** What FORGE answered to each proposal. With `day` they are answers of that day, said in the past tense and
 *  dated on every line: a verdict of then is not read as one of now. */
function Attempts({ list, testid, day }: { list: ArchAttempt[]; testid: string; day?: string }) {
  return (
    <ol className="mt-3 space-y-1.5" data-testid={testid}>
      {list.map((a) => (
        <li key={a.n} className="rounded-md bg-white/[0.03] px-2.5 py-1.5 text-[12px] ring-1 ring-white/[0.06]">
          <span className={a.ok ? (day ? "text-slate-200" : "text-emerald-300") : "text-amber-200"}>
            {day
              ? `Proposal ${a.n}, on ${day}: ${a.ok ? "built, no check failed" : a.built ? "built, but FORGE's checks failed" : "FORGE could not build it"}`
              : `Proposal ${a.n}: ${a.ok ? "built, no check fails" : a.built ? "built, but FORGE's checks fail" : "FORGE could not build it"}`}
          </span>
          {a.problems.slice(0, 3).map((p) => <span key={p} className="mt-0.5 block leading-snug text-slate-400">{p}</span>)}
        </li>
      ))}
    </ol>
  );
}

/** What today's code makes of the recorded proposal: FORGE's own build and checks, asked for when the recording is
 *  opened. No model is involved. */
type Today = { state: "checking" } | { state: "done"; build: SysBuild } | { state: "error"; why: string };
const failsOf = (t: Today | null) => (t?.state === "done" ? t.build.checks.filter((c) => c.status === "fail") : []);
const listed = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);
/** The number a failing check turns on, when its own text states one in the usual words. */
function shortOf(c: SysCheck) {
  const m = /safety factor (\d+(?:\.\d+)?)\. (\d+(?:\.\d+)?) or more is asked/.exec(c.detail);
  return m ? `safety factor ${m[1]}; ${m[2]} or more is asked.` : "fails; the Checks tab says why once it is built.";
}

function Seconds() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t0 = Date.now(), id = setInterval(() => setS(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="tabular-nums text-slate-400" data-testid="sys-recorded-elapsed">{s} s</span>;
}

/** Said before anybody builds the recording: it passed on its day, and this is what today's checks say. */
function RecordedToday({ run, today }: { run: RecordedRun; today: Today }) {
  const n = run.attempts.length, day = dayOf(run.date);
  const then = run.attempts[n - 1]?.ok ? `It passed on ${day}.` : `On ${day} it did not pass.`;
  if (today.state === "checking") return (
    <div role="status" data-testid="sys-recorded-today" className="mt-2 flex items-start gap-2 rounded-md bg-white/[0.03] px-2.5 py-2 leading-snug text-slate-300 ring-1 ring-white/[0.08]">
      <Loader2 size={13} className="mt-0.5 shrink-0 animate-spin text-accent" />
      <span>{then} FORGE is building proposal {n} again and running today&apos;s checks on it. No model is asked. <Seconds /></span>
    </div>);
  if (today.state === "error") return (
    <div role="alert" data-testid="sys-recorded-today" className="mt-2 rounded-md bg-red-500/10 px-2.5 py-2 leading-snug text-red-200 ring-1 ring-red-500/25">
      {then} FORGE could not check it against today&apos;s code just now ({today.why}), so what today&apos;s checks say is not known. Building it runs them.
    </div>);
  const checks = today.build.checks, fails = failsOf(today), warns = checks.filter((c) => c.status === "warn").length;
  const ran = new Set((run.checks ?? []).map((c) => c.id));
  const since = run.checks ? checks.filter((c) => !ran.has(c.id)).map(checkName) : [];
  const grown = since.length > 0 && `${listed(since)} ${since.length === 1 ? "is" : "are"} not among the ${run.checks?.length} checks FORGE ran on ${day}.`;
  if (!fails.length) return (
    <div data-testid="sys-recorded-today" className="mt-2 rounded-md bg-white/[0.03] px-2.5 py-2 leading-snug text-slate-300 ring-1 ring-white/[0.08]">
      <span className="text-emerald-300">{then} Today&apos;s code agrees: built again just now, proposal {n} fails none of today&apos;s {checks.length} checks{warns ? ` (${warns} with a warning)` : ""}.</span>
      {grown && <span className="mt-1 block text-slate-400">{grown}</span>}
    </div>);
  return (
    <div data-testid="sys-recorded-today" className="mt-2 rounded-md bg-amber-500/[0.08] px-2.5 py-2 leading-snug text-slate-300 ring-1 ring-amber-500/25">
      <span className="font-medium text-amber-200">{then} Today&apos;s code finds a problem: {fails.length} of {checks.length} checks fail{fails.length === 1 ? "s" : ""}.</span>
      <ul className="mt-1 space-y-0.5">
        {fails.map((c) => <li key={c.id}><span className="text-slate-100" title={c.title}>{checkName(c)}:</span> {shortOf(c)}</li>)}
      </ul>
      <span className="mt-1 block text-slate-400">
        {grown} Built again just now by FORGE, the same specification; no model was asked. In a live run FORGE sends a failing check back to the model for another proposal; a recording ends here.
      </span>
    </div>);
}

/** The key settings live in the main app's store. Opened directly, this page loads what they need. */
export function useKeySettings() {
  useEffect(() => {
    const st = useForge.getState();
    if (st.health) return;
    api.health().then((health) => {
      const saved = lsGet(KEY_LS);
      if (saved) {
        const pid = providerById(health, lsGet(KEY_PROVIDER_LS) || "anthropic").id;
        setUserKey(saved, pid);
        useForge.setState({ health, userKey: saved, keyProvider: pid, keyRemembered: true,
                            keyStatus: { state: "ok", message: "Using your saved key." } });
      } else useForge.setState({ health });
    }).catch(() => { /* the page works without AI */ });
  }, []);
}

/** New or open: start with a plate, describe a machine, or open an example or a saved system. */
export function NewDialog({ onClose, onStartPlate, onProposal, onRecorded, onOpenExample, onOpenSaved, onDelete, recording }: {
  /** Opened for one recording (the start screen's link): the box shows that recording first, and the rest on request. */
  recording?: RecordingId;
  /** `built`: today's build of the recorded specification, when the box already has it (it asks for one to say what
   *  today's checks find), so that opening it does not make the server build the same thing again. */
  onStartPlate: () => void; onRecorded: (run: RecordedRun, built?: SysBuild) => void;
  onClose: () => void; onProposal: (r: ArchResult, request: string) => void; onOpenExample: (id: string) => void;
  onOpenSaved: (id: string) => void; onDelete: (id: string) => Promise<void>;
}) {
  // the browser's own modal dialog: focus moves in, stays in and goes back, and Escape closes it
  const box = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => { const d = box.current; d?.showModal(); return () => d?.close(); }, []);
  const userKey = useForge((s) => s.userKey);
  const keyProvider = useForge((s) => s.keyProvider);
  const [text, setText] = useState("");
  const [running, setRunning] = useState(false);
  const [working, setWorking] = useState("");
  const [attempts, setAttempts] = useState<ArchAttempt[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [recorded, setRecorded] = useState<RecordedRun | null>(null);
  const [today, setToday] = useState<Today | null>(null);
  const shown = useRef(true);
  useEffect(() => { shown.current = true; return () => { shown.current = false; }; }, []);
  // the recording is opened together with today's verdict on it: nobody builds it believing it still passes
  const [only, setOnly] = useState(!!recording);
  const openRecorded = (id: RecordingId) => RECORDINGS[id].load().then((run) => {
    setRecorded(run); setToday({ state: "checking" });
    systems.build(run.spec as SysSpec).then(
      (build) => { if (shown.current) setToday({ state: "done", build }); },
      (e) => { if (shown.current) setToday({ state: "error", why: text1(e) }); });
  }, () => undefined);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the recording the box was opened for
  useEffect(() => { if (recording) openRecorded(recording); }, []);
  const abort = useRef<AbortController | null>(null);
  const examples = useList(useCallback(() => systems.examples().then((r) => r.examples as { id: string; name: string }[]), []));
  const saved = useList<SysSaved>(useCallback(() => systems.saved().then((r) => r.systems), []));
  const [deleting, setDeleting] = useState<string | null>(null);
  const [notDeleted, setNotDeleted] = useState<{ id: string; why: string } | null>(null);
  const remove = async (id: string) => {
    setDeleting(id); setNotDeleted(null);
    try { await onDelete(id); } catch (e) { setNotDeleted({ id, why: text1(e) }); }
    setDeleting(null);
    saved.load();   // the server's list says what is left, also after an answer that got lost
  };
  useEffect(() => () => abort.current?.abort(), []);
  const claude = !!userKey && keyProvider === "anthropic";
  // FORGE's own model, when this server has one and it answers: then it is the first thing in the box, and a visitor's own
  // key is the way to a bigger one. Otherwise nothing here says a word about it
  const [own, setOwn] = useState(ownLast);
  useEffect(() => { let live = true; systems.ownStatus().then((o) => { if (live) setOwn(o); }, () => undefined); return () => { live = false; }; }, []);
  const [ownRunning, setOwnRunning] = useState(false);
  const [biggerOpen, setBiggerOpen] = useState(!!userKey);

  async function run() {
    if (running || text.trim().length < 8) return;
    setRunning(true); setError(null); setAttempts([]); setWorking("Sending the request");
    abort.current = new AbortController();
    let got: ArchResult | null = null;
    try {
      await systems.architect(text, (e) => {
        if (e.type === "working") setWorking(e.text);
        else if (e.type === "attempt") setAttempts((a) => [...a, e]);
        else if (e.type === "error") setError(e.message);
        else if (e.type === "result") got = e.data;
      }, abort.current.signal);
    } catch (e) {
      if (!abort.current.signal.aborted) setError(text1(e));
    }
    setRunning(false); setWorking("");
    const res = got as ArchResult | null;
    if (res?.build) onProposal(res, text);
    else if (res) setError(res.error || `The model reached ${res.stopped_by} without a machine FORGE could build.`);
  }

  const withKey = (
    <>
      <p className="mt-1 text-[12px] leading-snug text-slate-400">
        A language model, through your own key, writes the machine&apos;s specification: which parts, which purchased hardware,
        how they attach. FORGE&apos;s CAD kernel then builds it and runs the checks, and sends failures back to the model,
        for up to six proposals. Every number you see afterwards is FORGE&apos;s, not the model&apos;s.
      </p>
      <textarea value={text} onChange={(e) => setText(e.target.value)} disabled={running} rows={3} maxLength={2000}
        placeholder="What should it do? What must it carry, how big, which motors?" aria-label="Describe the machine" data-testid="sys-request"
        className="mt-2 w-full resize-y rounded-lg bg-ground p-2.5 text-[13px] text-slate-100 outline-none ring-1 ring-white/10 placeholder:text-slate-600 focus:ring-accent/50" />
      <div className="mt-1 space-y-0.5">
        {REQUESTS.map((r) => (
          <button key={r} disabled={running} onClick={() => setText(r)}
            className="block w-full truncate rounded px-1 py-0.5 text-left text-[12px] text-slate-500 hover:bg-white/[0.04] hover:text-slate-200">{r}</button>
        ))}
      </div>
      <div className="mt-3 rounded-lg bg-white/[0.03] p-3 ring-1 ring-white/[0.07]">
        <ApiKeySettings compact without="anthropic" />
        {(claude || !userKey) && (
          <p className={clsx("mt-2 text-[12px]", claude ? "text-amber-200/90" : "text-slate-500")} data-testid="sys-arch-providers">
            This does not work with a Claude key yet: use a Gemini, Groq or OpenRouter key.
          </p>)}
      </div>
      <div className="mt-3 flex items-center gap-3">
        {running
          ? <button onClick={() => abort.current?.abort()} className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05]"><Square size={12} />Stop</button>
          : <button onClick={run} disabled={!userKey || claude || ownRunning || text.trim().length < 8} data-testid="sys-design"
              className="shrink-0 whitespace-nowrap rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">Design it</button>}
        {running && <span className="flex min-w-0 items-center gap-1.5 text-[12px] text-slate-400"><Loader2 size={13} className="shrink-0 animate-spin text-accent" /><span className="truncate">{working}…</span></span>}
        {!running && !userKey && <span className="text-[12px] text-slate-500">Needs your own key, above. The machines at the top need none.</span>}
      </div>
      {attempts.length > 0 && <Attempts list={attempts} testid="sys-attempts" />}
    </>
  );
  const measured = (
    <p className="mt-2 text-[11px] leading-snug text-slate-500">
      Measured on 8 December 2026, against the checks FORGE had on that day, with a free Gemini model (gemini-3.5-flash-lite), each request sent once. Held-out
      set, written before any change and run once: 8 of 12 passed, being 7 of 11 designs and one impossible request
      correctly declined. Development set: 8 of 8, but the code was changed until these passed, so that is not a success
      rate. Most passing designs carry warnings. Expect failures for machines unlike the examples.
      Second held-out set, 9 December 2026, same model, run once: 11 of 13 designs passed FORGE&apos;s checks and the stated numbers; 5 of
      13 also had every part where the request put it (that grader was written after the outputs were seen, so it is not a held-out score); 3 of 3 impossible requests were declined.
    </p>
  );

  return (
    <dialog ref={box} tabIndex={-1} onCancel={(e) => { e.preventDefault(); onClose(); }} aria-label="New machine" data-testid="sys-new"
      className="fixed inset-0 m-0 flex h-full max-h-none w-full max-w-none items-start justify-center overflow-y-auto bg-black/60 p-3 text-slate-200 md:p-6">
      <div className="w-full max-w-2xl rounded-xl bg-panel p-4 shadow-2xl md:p-5 ring-1 ring-white/10">
        <div className="flex items-center">
          <h2 className="text-[16px] font-semibold text-slate-50">{only ? "An AI designing an assembly: a recording" : "New machine"}</h2>
          <button onClick={onClose} aria-label="Close" className="ml-auto text-slate-500 hover:text-slate-200"><X size={16} /></button>
        </div>

        {!only && own.available && <OwnModelBox own={own} disabled={running} onRunning={setOwnRunning} onProposal={onProposal} />}
        {!only && <>

        <h3 className={clsx("mt-4 text-[13px] font-semibold text-slate-200", own.available && "border-t border-white/[0.07] pt-4")}>{own.available ? "Or open" : "Open"}</h3>
        <p className="text-[12px] leading-snug text-slate-400" data-testid="sys-example-origin">The three examples are built in: written into the app during development with Claude Code, not generated by the in-app model.</p>
        <div className="mt-1.5 space-y-0.5">
          {examples.items?.map((ex, i) => (
            <button key={ex.id} onClick={() => onOpenExample(ex.id)} data-testid={i === 0 ? "sys-open-example" : `sys-open-example-${ex.id}`}
              className="flex w-full flex-wrap items-baseline gap-x-2 rounded-md px-2 py-1.5 text-left text-[13px] text-slate-200 hover:bg-white/[0.05]">
              {ex.name}<span className="text-[11px] text-slate-400">built-in example</span>
            </button>
          ))}
          <ListState list={examples} what="examples" />
          {saved.items?.map((s) => (
            <div key={s.id}>
              <div className="flex items-center rounded-md hover:bg-white/[0.05]">
                <button onClick={() => onOpenSaved(s.id)} disabled={deleting === s.id} className="flex min-w-0 flex-1 items-baseline gap-2 px-2 py-1.5 text-left text-[13px] text-slate-200 disabled:opacity-50">
                  <span className="truncate">{s.name}</span>
                  <span className="shrink-0 text-[11px] text-slate-500">saved · version {s.version} · {new Date(s.updated_at * 1000).toLocaleDateString()}{s.readable === false && <span className="text-red-300"> · damaged, cannot be opened</span>}</span>
                </button>
                <button aria-label={`Delete ${s.name}`} disabled={!!deleting} className="px-2 text-slate-600 hover:text-red-300" onClick={() => remove(s.id)}>
                  {deleting === s.id ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                </button>
              </div>
              {notDeleted?.id === s.id && <p role="alert" data-testid="sys-not-deleted" className="px-2 text-[12px] text-red-300">The delete was not confirmed: {notDeleted.why}</p>}
            </div>
          ))}
          {saved.items?.length === 0 && <p className="px-2 py-1 text-[12px] text-slate-500">You have no saved machines in this browser.</p>}
          <ListState list={saved} what="saved machines" />
        </div>
        </>}
        {!only && <>
        <div className="mt-4 flex flex-wrap items-baseline gap-x-2.5 gap-y-1.5 border-t border-white/[0.07] pt-4">
          <button onClick={onStartPlate} disabled={running}
            className="rounded-md px-3 py-1.5 text-[13px] font-medium text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05] disabled:opacity-50">
            Start with a mounting plate
          </button>
          <span className="text-[12px] text-slate-400">Single-part starter, no AI needed</span>
        </div>

        {own.available ? (
          <details open={biggerOpen || running} onToggle={(e) => setBiggerOpen(e.currentTarget.open)} data-testid="sys-bigger" className="mt-5 border-t border-white/[0.07] pt-4">
            <summary className="cursor-pointer text-[13px] font-semibold text-slate-200">Use a bigger model, with your own key</summary>
            {withKey}
            {measured}
          </details>
        ) : <>
          <h3 className="mt-5 border-t border-white/[0.07] pt-4 text-[13px] font-semibold text-slate-200">Describe the machine</h3>
          {withKey}
        </>}
        </>}
        {only && (
          <p className="mt-1 text-[12px] leading-snug text-slate-400" data-testid="sys-recorded-intro">
            A language model wrote this assembly&apos;s specification from one request. FORGE built each proposal, checked it and sent the
            failures back. Replayed here: the request, the proposals and FORGE&apos;s answers of that day. Computed now: the build and today&apos;s checks.
          </p>)}
        {!running && attempts.length === 0 && (recorded ? (
          <div className="mt-3 rounded-lg bg-white/[0.03] p-3 text-[12px] ring-1 ring-white/[0.07]" data-testid="sys-recorded">
            <div className="text-[13px] font-medium text-slate-100">A recording, not a live run</div>
            <p className="mt-0.5 leading-snug text-slate-400">
              Saved on {dayOf(recorded.date)} from {RECORDED_PROVIDER} ({recorded.model}), exactly as the model and FORGE answered then.
              {" "}{isRecording(recorded.id) && RECORDINGS[recorded.id].about(recorded.id)} Nothing is sent to a model now.
            </p>
            <p className="mt-2 leading-snug text-slate-300">&ldquo;{recorded.request}&rdquo;</p>
            <Attempts list={recorded.attempts} testid="sys-recorded-attempts" day={dayOf(recorded.date)} />
            <p className="mt-2 leading-snug text-slate-400">{recorded.tokens.toLocaleString()} tokens and {Math.round(recorded.seconds)} seconds on the day.</p>
            {today && <RecordedToday run={recorded} today={today} />}
            {today?.state === "done" && <AskedMeasured spec={today.build.spec} request={recorded.request} by />}
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
              <button onClick={() => onRecorded(recorded, today?.state === "done" ? today.build : undefined)} disabled={today?.state === "checking"} data-testid="sys-recorded-build"
                className="shrink-0 rounded-md px-3 py-1.5 text-[13px] font-medium text-slate-100 ring-1 ring-white/15 hover:bg-white/[0.05] disabled:text-slate-500 disabled:hover:bg-transparent">
                {failsOf(today).length ? `Build it and see the failing check${failsOf(today).length === 1 ? "" : "s"}` : "Build what it proposed"}
              </button>
              <span className="text-slate-500">
                {today?.state === "checking" ? "Ready once today's checks have answered."
                  : today?.state === "done" ? "Opens the build FORGE has just made of the recorded specification, with today's checks."
                  : "FORGE builds the recorded specification again and opens it with today's checks."}
              </span>
            </div>
          </div>
        ) : (
          <div className="mt-2 flex flex-col items-start gap-1 text-[12px]">
            <button onClick={() => openRecorded("h2_inspection_bridge")} data-testid="sys-recorded-open" className="text-left text-accent underline-offset-2 hover:underline">
              No key? See a recorded run: what the model proposed and what FORGE answered
            </button>
            <button onClick={() => openRecorded("held_gears_5")} data-testid="sys-recorded-open-gears" className="text-left text-slate-400 underline-offset-2 hover:text-slate-200 hover:underline">
              Another recording: a gear reduction that passed on its day and fails a check FORGE has added since
            </button>
          </div>
        ))}
        {error && <div role="alert" className="mt-3 rounded-md bg-red-500/10 p-2.5 text-[12px] text-red-200 ring-1 ring-red-500/25" data-testid="sys-arch-error">{error}</div>}
        {(only || !own.available) && measured}
        {only && (
          <button onClick={() => setOnly(false)} data-testid="sys-recorded-more" className="mt-3 rounded-md px-3 py-1.5 text-[13px] font-medium text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.05]">
            Run it live with your own key, or open another machine
          </button>)}
      </div>
    </dialog>
  );
}

const text1 = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface List<T> { items: T[] | null; error: string | null; load: () => void }
/** A list from the server: its rows once they are here, or why they are not. */
function useList<T>(get: () => Promise<T[]>): List<T> {
  const [items, setItems] = useState<T[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => { setError(null); get().then(setItems).catch((e) => setError(text1(e))); }, [get]);
  useEffect(load, [load]);
  return { items, error, load };
}

function ListState({ list, what }: { list: List<unknown>; what: string }) {
  if (list.error) return (
    <p role="alert" data-testid="sys-list-error" className="px-2 py-1 text-[12px] text-red-300">
      Could not load the {what}: {list.error} <button onClick={list.load} className="underline underline-offset-2 hover:text-red-100">Try again</button>
    </p>);
  return list.items ? null : <p className="px-2 py-1 text-[12px] text-slate-500">Loading the {what}…</p>;
}

type DutyFieldDef = { key: string; label: string; unit: string; note?: string };
const DUTY_FIELDS: Record<SysDuty["kind"], DutyFieldDef[]> = {
  wheeled_base: [
    { key: "payload_kg", label: "Payload", unit: "kg" },
    { key: "payload_height", label: "Payload centre above the deck", unit: "mm" },
    { key: "slope_deg", label: "Slope to climb", unit: "°" },
    { key: "speed_m_s", label: "Speed", unit: "m/s" },
    { key: "accel_m_s2", label: "Acceleration", unit: "m/s²" },
    { key: "rolling_resistance", label: "Rolling resistance", unit: "", note: "an assumption" },
  ],
  gripper: [
    { key: "open_deg", label: "Each finger opens by", unit: "°" },
    { key: "object_width", label: "Width of the object", unit: "mm" },
    { key: "payload_kg", label: "Mass of the object", unit: "kg" },
    { key: "contact_from_tip", label: "Grip point, from the fingertip", unit: "mm" },
    { key: "friction", label: "Friction, finger on object", unit: "", note: "an assumption" },
    { key: "efficiency", label: "Efficiency of the mesh", unit: "", note: "an assumption" },
  ],
  gear_drive: [
    { key: "load_torque_ncm", label: "Torque the output must deliver", unit: "N·cm" },
    { key: "efficiency", label: "Efficiency of the mesh", unit: "", note: "an assumption" },
  ],
  arm: [
    { key: "payload_kg", label: "Load at the tool end", unit: "kg" },
    { key: "tilt_deg", label: "Tipped from how it is drawn", unit: "°", note: "90: on a wall" },
  ],
};

/** What the system has to do. Changing a number re-runs the checks against it. */
export function DutyEditor({ duty, disabled, onChange }: { duty: SysDuty; disabled: boolean; onChange: (e: SysEdit, label: string) => void }) {
  return (
    <div data-testid="sys-duty">
      {(DUTY_FIELDS[duty.kind] ?? []).map((f) => <DutyField key={f.key} f={f} value={Number(duty[f.key])} disabled={disabled}
        onCommit={(v) => onChange({ part: "duty", param: f.key, value: v }, `duty.${f.key}: ${fmtVal(v)}`)} />)}
    </div>
  );
}

function DutyField({ f, value, disabled, onCommit }: { f: DutyFieldDef; value: number; disabled: boolean; onCommit: (v: number) => void }) {
  return (
    <div className="grid grid-cols-[1fr_7.5rem] items-center gap-2 py-1">
      <label htmlFor={`duty-${f.key}`} className="min-w-0 text-[13px] leading-snug text-slate-300">
        {f.label}{f.note && <span className="ml-1 text-[11px] text-slate-500">({f.note})</span>}
      </label>
      <NumberInput id={`duty-${f.key}`} value={value} unit={f.unit} disabled={disabled} onCommit={onCommit} />
    </div>
  );
}

/** Who proposed the system on screen, and what FORGE made of each proposal. */
/** What the model proposed and what FORGE made of it. `edited` counts the changes made to it here since:
 *  from the first one, the verdict is about the proposal, not about the model on screen. */
export function ProposalCard({ r, request, recorded, edited = 0, ran = null, onClose, instead, onInstead }: {
  r: ArchResult; request: string; recorded?: string; edited?: number; onClose: () => void;
  /** The motion's check, once the proposal itself has been run. */
  ran?: SysCheck | null;
  /** Every proposal failed a check, so this machine, the nearest that passes, leads; `instead` is the failed attempt, one click away. */
  instead?: Instead; onInstead?: (i: Instead) => void;
}) {
  const lost = instead ? failures(instead.r.build) : null;
  return (
    <div className="border-b border-white/[0.07] p-3 text-[12px]" data-testid="sys-proposal">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          {recorded && <p className="mb-1.5 text-[12px] font-medium text-amber-200">Recording of {dayOf(recorded)}, not a live run</p>}
          <h3 className="text-[12px] text-slate-400">You asked for</h3>
          <p className="mt-0.5 break-words text-[15px] font-medium leading-snug text-slate-50">&ldquo;{instead?.request ?? request}&rdquo;</p>
        </div>
        <button onClick={onClose} aria-label="Dismiss" className="hit text-slate-400 hover:text-slate-100"><X size={14} /></button>
      </div>
      {instead && lost && (
        <div role="alert" data-testid="sys-instead" className="mt-2 rounded-md bg-amber-500/[0.08] p-2.5 leading-snug text-amber-100 ring-1 ring-amber-500/25">
          <p className="text-[14px] font-semibold text-amber-50">This is not what you asked for.</p>
          <p className="mt-1">FORGE&apos;s AI tried {instead.r.attempts.length} times and none of its proposals passes every check
            {lost.failed ? ` (${lost.failed} of ${lost.of} checks fail in the last one)` : ""}. On screen is the nearest machine it has designed that passes
            all its checks. It was designed for another request: <q className="text-amber-50">{request}</q></p>
          <button type="button" onClick={() => onInstead?.(instead)} data-testid="sys-instead-failed"
            className="hit-44v mt-1.5 text-accent-soft underline underline-offset-2 hover:text-slate-50">Show the failed attempt</button>
        </div>)}
      {edited > 0 && (
        <p className="mt-2 text-amber-200" data-testid="sys-proposal-edited">You have changed it since ({edited} change{edited === 1 ? "" : "s"}).</p>
      )}
      {/* when every proposal failed, a machine that works comes first, the failed one second */}
      {!r.ok && !recorded && !edited && <div className="mt-2 rounded-md bg-white/[0.04] p-2.5 ring-1 ring-white/10" data-testid="sys-proposal-close"><Closest request={request} large={false} n={1} title="This one is close and passes: open it" /></div>}
      {/* measured on the proposal: after a change it is about a machine that is no longer on screen, so it folds away */}
      {r.build && !instead && (edited > 0
        ? <details className="mt-1"><summary className="cursor-pointer text-accent-soft">What the model&apos;s proposal measured</summary><AskedMeasured spec={r.build.spec} request={request} edited /></details>
        : <AskedMeasured spec={r.build.spec} request={request} tried={r.own ? r.attempts.length : undefined} nearest={r.nearest} others={r.ok} />)}
      {!r.ok && <p className="mt-2 flex items-start gap-2 text-amber-100"><AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0 text-amber-300" />
        {recorded ? "Built again just now, it fails a check of today's code; Checks says which."
          : `None of its ${r.attempts.length} proposals passes every check. This is the last one FORGE could build; Checks says what fails.`}</p>}
      {ran?.status === "fail" && (
        <p className="mt-2 flex items-start gap-2 text-red-200" data-testid="sys-proposal-ran"><AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0 text-red-300" /><span>{r.ok ? "Those numbers are of it standing still. Run, it fails" : "Run, it fails too"}: {ran.plain?.split(/; |\. /)[0].replace(/\.$/, "")}.</span></p>
      )}
      <p className="mt-2 leading-snug text-slate-300">{recorded ? "Proposed" : "Designed"} by {r.own ? "FORGE's own AI model" : r.provider}, which can be wrong. Built and checked by FORGE&apos;s code.</p>
      {r.renamed && <p className="mt-1 leading-snug text-slate-300" data-testid="sys-renamed">{plainRenamed(r.renamed)}</p>}
      {r.attempts.filter((a) => a.asked_as).map((a) => (
        <p key={a.n} className="mt-1 leading-snug text-slate-300" data-testid="sys-proposal-asked-as">
          Its proposals before number {a.n} were another kind of thing, so FORGE&apos;s code (not the model) asked it for <q>{a.asked_as}</q>. What
          it made is still compared with your own words.
        </p>))}
      {r.made && <p className="mt-1 leading-snug text-slate-300" data-testid="sys-proposal-made">This is its first answer, from {dayOf(r.made)}, unedited. <Link href="/made" className="text-accent-soft underline underline-offset-2 hover:text-slate-50">See more it made</Link></p>}
      <details className="mt-1 text-[12px] leading-snug text-slate-400" data-testid="sys-proposal-how">
        <summary className="cursor-pointer text-accent-soft">How it was made</summary>
        <p className="mt-1">Proposed by {r.provider} · {r.model}; built and checked by FORGE{recorded && (edited ? " again when it was opened here" : " again now")}.</p>
        {recorded ? (
          <p className="mt-1" data-testid="sys-proposal-recorded">
            Not a live run: the model was not asked now. On the day FORGE accepted proposal {r.attempts.length} of {r.attempts.length}.
            {" "}{edited
              ? (r.ok ? "Built again when it was opened here, the recorded specification failed no check." : "Built again when it was opened here, it failed a check of today's code.")
              : (r.ok ? "Built again just now, the same specification fails no check." : "Built again just now, it fails a check of today's code; the Checks tab says which.")}
            {" "}{r.tokens.toLocaleString()} tokens were used on the day, none now.
          </p>
        ) : <p className="mt-1">
          {r.ok ? `Accepted on proposal ${r.attempts.length} of ${r.attempts.length}.`
                : `Each of ${r.attempts.length} proposals failed a check or could not be built.`}
          {" "}{r.own
            ? <>No key was used.{r.cached && " This exact request was answered before, and this is the kept answer."}</>
            : <>{r.tokens.toLocaleString()} tokens of your key were used.</>}
        </p>}
        {r.mended && r.mended.length > 0 && (
          <div className="mt-1" data-testid="sys-proposal-mended">
            <p>The model wrote a proposal with a slip that FORGE&apos;s ordinary code (no model) can correct. FORGE&apos;s code changed it, and built and checked the changed
              proposal exactly as it checks the model&apos;s own:</p>
            <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-slate-300">{r.mended.map((m) => <li key={m}>{m}</li>)}</ul>
          </div>
        )}
        <p className="mt-1">The comparison above is found by ordinary code, not by the model. A number it can&apos;t tie to one definite thing is left as not compared.</p>
        {r.notes.length > 0 && (
          <div className="mt-2">
            <div className="font-medium text-slate-300">The model&apos;s own notes (not checked by FORGE)</div>
            <ul className="mt-1 space-y-0.5">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </div>
        )}
      </details>
    </div>
  );
}

/** One part's strength check, on one spec. The workspace keeps them, so a run goes on and its
 *  result stays while other parts and tabs are looked at. `packaged`: the verdict the build package's
 *  strength run reported for this part (its own figures, not the full text). */
export interface PackagedStrength { status: string; safety_factor: number | null; target_sf: number; why: string | null }
export interface StrengthRun { busy: boolean; check?: SysCheck; error?: string; packaged?: PackagedStrength }
