"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import clsx from "clsx";
import { AlertTriangle, Check, Copy, Cpu, Download, Loader2, MousePointerClick, Play, X } from "lucide-react";
import { ApiError } from "@/lib/api";
import { driveOf, heldPath, holdPath, type DriveAnswer, type DrivePlay, type DriveProgram } from "@/lib/drive";
import { systems, type SysRunAnswer, type SysSpec } from "@/lib/systems";
import { download } from "./DriveThere";

/** `hold`: shown at its start, for a path to be pointed out, not played at once. */
type OnPlay = (play: DrivePlay, warning: string | null, hold?: boolean) => void;

const why = (e: unknown) => (e instanceof ApiError ? [...new Set([e.message, ...(e.errors ?? [])])].join(" ") : "FORGE could not be reached.");

/** "Drive it": the program that runs the motors of the machine on screen, with its wiring. */
export default function DriveButton({ spec, disabled, className, onPlay }: {
  spec: SysSpec; disabled?: boolean; className?: string;
  /** "Play it": show the program on the 3D machine. `warning`: what the motion check found, when parts meet. */
  onPlay: OnPlay;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)} disabled={disabled} data-testid="sys-drive" aria-haspopup="dialog"
        title="The Arduino program that runs these motors, and how to wire them"
        onPointerEnter={() => { if (!disabled) driveOf(spec).catch(() => undefined); }}
        className={clsx("flex h-11 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-raised px-4 text-[14px] font-semibold text-slate-50 ring-1 ring-accent/60 hover:bg-accent/15 disabled:opacity-50", className)}>
        <Cpu size={16} aria-hidden className="text-accent" />Drive it
      </button>
      {open && <DriveDialog spec={spec} onClose={() => setOpen(false)} onPlay={(play, warning, hold) => { setOpen(false); onPlay(play, warning, hold); }} />}
    </>
  );
}

function DriveDialog({ spec, onClose, onPlay }: { spec: SysSpec; onClose: () => void; onPlay: OnPlay }) {
  const box = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => { const d = box.current; d?.showModal(); return () => d?.close(); }, []);
  const [got, setGot] = useState<DriveAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [run, setRun] = useState<SysRunAnswer | "failed" | null>(null);
  const [again, setAgain] = useState(0);
  const [legs, setLegs] = useState(() => heldPath(spec));          // a path pointed out: the box shows its program
  useEffect(() => {
    let alive = true;
    setError(null);
    driveOf(spec, legs).then((a) => { if (alive) setGot(a); }, (e) => { if (alive) setError(why(e)); });
    return () => { alive = false; };
  }, [spec, legs, again]);
  // the same stepping of the solids "Run it" shows: a program for a machine whose parts meet says so
  const written = !!got?.drive;
  useEffect(() => {
    if (!written) return;
    let alive = true;
    systems.motion(spec).then((a) => { if (alive) setRun(a); }, () => { if (alive) setRun("failed"); });
    return () => { alive = false; };
  }, [spec, written]);

  return (
    <dialog ref={box} onKeyDown={(e) => e.stopPropagation()} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === box.current) onClose(); }}
      aria-labelledby="drive-title" data-testid="drive-dialog"
      className="m-auto w-[min(70rem,calc(100vw-1rem))] max-w-none overflow-hidden rounded-2xl bg-panel p-0 text-slate-200 shadow-2xl ring-1 ring-white/10 backdrop:bg-black/60">
      <div className="flex max-h-[calc(100dvh-1.5rem)] flex-col">
        <div className="flex shrink-0 items-start gap-3 border-b border-white/[0.07] px-4 py-3 sm:px-6">
          <div className="min-w-0 flex-1">
            <h2 id="drive-title" className="text-[20px] font-semibold leading-tight text-slate-50">Drive it</h2>
            <p className="mt-0.5 text-[13px] leading-snug text-slate-400">The Arduino program that runs <span className="text-slate-200">{spec.name}</span>. Ordinary code wrote it from the parts and their motion, not AI.</p>
          </div>
          <button onClick={onClose} aria-label="Close" data-testid="drive-close" className="-mr-2 -mt-1 grid h-11 w-11 shrink-0 place-items-center text-slate-400 hover:text-slate-50"><X size={18} /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-6" data-testid="drive-body">
          {!got && !error && <p role="status" className="flex items-center gap-2 py-10 text-[14px] text-slate-300"><Loader2 size={16} aria-hidden className="animate-spin text-accent" />Writing the program. It can take a minute the first time…</p>}
          {error && <p role="alert" className="rounded-lg bg-[#2a1a17] px-3 py-2 text-[13px] text-red-200" data-testid="drive-error">{error} <button onClick={() => setAgain((n) => n + 1)} className="underline underline-offset-2">Try again</button></p>}
          {got && !got.drive && <p className="py-6 text-[14px] leading-relaxed" data-testid="drive-none"><span className="font-semibold text-slate-50">No program for this machine.</span> {got.reason}</p>}
          {got?.drive && <Program out={got.drive} run={run} onPlay={onPlay} onStandard={() => { holdPath(spec, []); setLegs([]); }} />}
        </div>
      </div>
    </dialog>
  );
}

function CopyButton({ text, label, testid }: { text: string; label: string; testid: string }) {
  const [state, setState] = useState<"" | "copied" | "failed">("");
  useEffect(() => { if (!state) return; const t = setTimeout(() => setState(""), 2500); return () => clearTimeout(t); }, [state]);
  return (
    <button onClick={() => { (navigator.clipboard?.writeText(text) ?? Promise.reject()).then(() => setState("copied"), () => setState("failed")); }} data-testid={testid}
      className="hit-44v flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-[13px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]">
      {state === "copied" ? <Check size={14} aria-hidden className="text-accent" /> : <Copy size={14} aria-hidden />}
      <span aria-live="polite">{state === "copied" ? "Copied" : state === "failed" ? "Select and copy it" : label}</span>
    </button>
  );
}

/** What FORGE found when it stepped the solids through this motion, in a line. */
function Motion({ run }: { run: SysRunAnswer | "failed" | null }) {
  const check = run && run !== "failed" ? run.check : null;
  const bad = check?.status === "collision";
  return (
    <p role="status" data-testid="drive-motion" data-state={check?.status ?? (run === "failed" ? "failed" : "checking")}
      className={clsx("flex items-start gap-2", bad ? "text-red-200" : "text-slate-300")}>
      {!run ? <Loader2 size={14} aria-hidden className="mt-0.5 shrink-0 animate-spin text-accent" />
        : check?.status === "clear" ? <Check size={14} aria-hidden className="mt-0.5 shrink-0 text-emerald-400" />
        : <AlertTriangle size={14} aria-hidden className={clsx("mt-0.5 shrink-0", bad ? "text-red-400" : "text-amber-300")} />}
      <span>{!run ? "Checking that no parts meet when these motors turn…"
        : run === "failed" ? "The motion could not be checked just now. Press Run it on the machine before you power a motor."
        : bad ? `Do not power it as it is. ${check.headline}`
        : check ? `Motion check: ${check.headline}` : "The motion was not checked."}</span>
    </p>
  );
}

const H = "text-[13px] font-semibold text-slate-50";

function Program({ out, run, onPlay, onStandard }: { out: DriveProgram; run: SysRunAnswer | "failed" | null; onPlay: OnPlay; onStandard: () => void }) {
  const meet = run && run !== "failed" && run.check?.status === "collision" ? run.check.headline : null;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {/* not before the motion check has answered: parts that meet are said before anything is shown moving */}
        <button onClick={() => onPlay(out.play, meet)} disabled={!run} data-testid="drive-play"
          className="flex h-11 items-center gap-2 whitespace-nowrap rounded-lg bg-accent px-4 text-[14px] font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-50">
          <Play size={16} aria-hidden />{meet ? "Play it anyway" : "Play it"}
        </button>
        {!!out.play.ground?.track_mm && (
          <button onClick={() => onPlay(out.play, meet, true)} disabled={!run} data-testid="drive-there-open"
            className="flex h-11 items-center gap-2 whitespace-nowrap rounded-lg bg-raised px-4 text-[14px] font-semibold text-slate-50 ring-1 ring-accent/60 hover:bg-accent/15 disabled:opacity-50">
            <MousePointerClick size={16} aria-hidden className="text-accent" />Drive it there
          </button>)}
        <p className="min-w-0 flex-1 basis-48 text-[13px] text-slate-400">{out.play.ground?.track_mm
          ? "Watch the machine on screen run this program, or click points on the floor and take home the program that drives to them."
          : "Watch the machine on screen do what this program does when it is powered."}</p>
      </div>

      {out.path && <p className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-accent/10 px-3 py-2 text-[13px] ring-1 ring-accent/40" data-testid="drive-path-note">
        <span className="min-w-0 flex-1">This program drives the path you pointed out ({out.path.length} move{out.path.length === 1 ? "" : "s"}).</span>
        <button onClick={onStandard} data-testid="drive-standard" className="hit-44v text-[13px] font-semibold text-slate-50 underline underline-offset-2">Show the standard program</button>
      </p>}

      <div className="flex flex-col gap-2 rounded-lg bg-white/[0.03] p-3 text-[13px] leading-snug ring-1 ring-white/[0.08]">
        <Motion run={run} />
        <p className="flex items-start gap-2 text-slate-300" data-testid="drive-untested"><AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0 text-amber-300" />
          <span>{out.untested} {out.safety[0]}</span></p>
        {out.warnings.map((w) => <p key={w} className="flex items-start gap-2 text-amber-200" data-testid="drive-warning"><AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0" /><span>{w}</span></p>)}
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <section aria-labelledby="drive-code-h" className="flex min-w-0 flex-col">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="drive-code-h" className={H}>The program <span className="ml-1 font-mono text-[12px] font-normal text-slate-400" data-testid="drive-file">{out.file}</span></h3>
            <div className="flex gap-2">
              <CopyButton text={out.code} label="Copy" testid="drive-copy" />
              <button onClick={() => download(out.file, out.code)} data-testid="drive-download"
                className="hit-44v flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-[13px] font-semibold text-slate-50 ring-1 ring-accent/60 hover:bg-accent/15">
                <Download size={14} aria-hidden />Download .ino
              </button>
            </div>
          </div>
          <pre tabIndex={0} aria-label={`Source of ${out.file}`} data-testid="drive-code"
            className="mt-2 max-h-[18rem] overflow-auto rounded-lg bg-ground p-3 font-mono text-[11.5px] leading-[1.55] text-slate-200 ring-1 ring-white/[0.08] max-sm:whitespace-pre-wrap max-sm:[overflow-wrap:anywhere] lg:max-h-[34rem]">{out.code}</pre>
          <p className="mt-2 text-[12px] text-slate-400">No libraries to install: open it in the Arduino IDE and upload. You call {out.calls.map((c, i) => (
            <span key={c}>{i > 0 && (i === out.calls.length - 1 ? " and " : ", ")}<code className="font-mono text-slate-200">{c}</code></span>))}. The build package has {out.path ? "the standard program, not your path" : "the same file"}.</p>
        </section>

        <div className="flex min-w-0 flex-col gap-5">
          <section aria-labelledby="drive-wiring-h">
            <div className="flex items-center justify-between gap-2">
              <h3 id="drive-wiring-h" className={H}>Wiring</h3>
              <CopyButton text={out.wiring_md} label="Copy wiring" testid="drive-copy-wiring" />
            </div>
            <table className="mt-2 w-full text-[13px]" data-testid="drive-wiring">
              <caption className="sr-only">The pin of the board for each motor driver&apos;s STEP, DIR and EN</caption>
              <thead><tr className="border-b border-white/[0.1] text-left text-[12px] text-slate-400">
                <th scope="col" className="py-1 pr-2 font-medium">Motor</th>
                {["STEP", "DIR", "EN"].map((h) => <th key={h} scope="col" className="w-12 py-1 text-right font-medium">{h}</th>)}
              </tr></thead>
              <tbody>
                {out.wiring.map((w) => (
                  <tr key={w.motor} className="border-b border-white/[0.05] align-top">
                    <th scope="row" className="py-1.5 pr-2 text-left font-normal text-slate-100">{w.motor}
                      <span className="block text-[11px] text-slate-400">{out.turns_column}: {w.turns}</span></th>
                    {[w.step, w.dir, w.en].map((p, i) => <td key={i} className="py-1.5 text-right font-mono tabular-nums text-slate-100">{p}</td>)}
                  </tr>))}
              </tbody>
            </table>
            <ul className="mt-2 list-disc space-y-1 pl-4 text-[12px] text-slate-400">{out.safety.slice(1).map((s) => <li key={s}>{s}</li>)}</ul>
          </section>

          <section aria-labelledby="drive-does-h">
            <h3 id="drive-does-h" className={H}>What it does when you power it</h3>
            <ol className="mt-1.5 list-decimal space-y-1 pl-4 text-[13px]" data-testid="drive-does">{out.does.map((d) => <li key={d}>{d}</li>)}</ol>
          </section>

          <section aria-labelledby="drive-facts-h">
            <h3 id="drive-facts-h" className={H}>Numbers from this machine <span className="font-normal text-slate-400">at {out.microsteps} microsteps</span></h3>
            <dl className="mt-1.5 text-[13px]" data-testid="drive-facts">
              {out.facts.map((f) => (
                <div key={f.label} className="flex items-baseline justify-between gap-3 border-b border-white/[0.05] py-1">
                  <dt className="text-slate-400">{f.label}</dt>
                  <dd className="text-right tabular-nums text-slate-100">{f.value}{f.note && <span className="block text-[11px] text-slate-400">{f.note}</span>}</dd>
                </div>))}
            </dl>
            {out.left_out.map((l) => <p key={l} className="mt-2 text-[12px] text-amber-200">{l}</p>)}
          </section>
        </div>
      </div>
    </div>
  );
}
