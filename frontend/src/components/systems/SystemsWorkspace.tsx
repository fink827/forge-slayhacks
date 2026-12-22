"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, Box, Camera, Check, Crosshair, Download, Eye, Hammer, Layers, Link2, Link2Off, Loader2, Maximize, Package, Play, Plus, Save, Undo2, X } from "lucide-react";
import clsx from "clsx";
import { api, ApiError } from "@/lib/api";
import type { ParamDef, ParamValue, TemplateDef } from "@/lib/types";
import {
  fmtVal, isPrinted, noAnswer, PAINTS, purchasedNames, systems, type ArchResult, type LibraryItem, type SysBuild, type SysChange, type SysCheck, type SysEdit, type SysFixChoice, type SysJoint,
  type SysPart, type SysPartSpec, type SysSaved, type SysSpec, type SysStatus, type SysVerification, type SysWarnChoice,
  type PackageStrength, type StrengthPlan,
} from "@/lib/systems";
import { refusalText } from "@/lib/refusal";
import { useRouter } from "next/navigation";
import { useForge } from "@/lib/store";
import SiteNav from "../SiteNav";
import { machineWaiting, takeChange, takeMachine } from "@/lib/handoff";
import { openMade } from "@/lib/openMade";
import { nearestFirst, type Instead } from "@/lib/nearest";
import { MACHINES } from "@/lib/homeMachines";
import { guideOf, keepSpec, keptSpec } from "@/lib/guide";
import TourCaption from "../TourCaption";
import ViewNote from "../ViewNote";
import { checkName, checkSentence } from "./checkNames";
import { CheckText } from "./CheckHead";
import { PartStrength } from "./PartStrength";
import { PhoneButton, TableButton } from "./OnTable";
import DriveButton from "./DriveIt";
import LooseMotor from "./LooseMotor";
import { looseMotor } from "@/lib/loose";
import PlayBar from "./PlayBar";
import { HowBar, HowButton, useHow } from "./HowItWorks";
import WhySize from "./WhySize";
import { howOf } from "@/lib/how";
import WarnFix from "./WarnFix";
import { PlayClock } from "@/lib/playClock";
import type { DrivePlay } from "@/lib/drive";
import { reducedMotion } from "@/lib/store/util";
import { PoseSlider, RunButton, RunPanel, RunStrip, useMachineRun } from "./RunMachine";
import { DutyEditor, NewDialog, ProposalCard, RECORDED_PROVIDER, RECORDINGS, RUN_AND_STOP, dayOf, isRecording, useKeySettings, type RecordedRun, type RecordingId, type StrengthRun } from "./SystemsDialogs";
import NumberInput from "./NumberInput";
const BuildGuide = dynamic(() => import("./BuildGuide"), { ssr: false, loading: () => <div className="relative h-dvh bg-ground"><ViewNote /></div> });
import SayBar from "./say/SayBar";
import SayCard, { NewWarnings, Rows, SayHistory } from "./say/SayCard";
import { useSay } from "./say/useSay";
import type { Lit } from "./say/LitParts";
import { panelNote, plainRows } from "@/lib/say";
import ShareCard from "./ShareCard";
import { picturePoster } from "./picture";
import { download as keep, type Shot } from "@/lib/poster";
const SystemViewport = dynamic(() => import("./SystemViewport"), { ssr: false, loading: () => <ViewNote /> });

type Tab = "part" | "checks" | "bom";

/** Phone and tablet width (below Tailwind's lg, 1024 px): one column, and the parts list is a tab of the panel. The two side
 *  columns take 624 px; below 1024 the view between them is too narrow for its controls. The server renders the desktop layout. */
const PHONE = "(max-width: 1023px)";
function usePhone() {
  return useSyncExternalStore(
    (cb) => { const m = window.matchMedia(PHONE); m.addEventListener("change", cb); return () => m.removeEventListener("change", cb); },
    () => window.matchMedia(PHONE).matches,
    () => false,
  );
}
/** What became of the last thing asked for. `title` is set when the server did not answer a change
 *  with "applied" or "refused": the request failed, or its answer was lost. */
/** The guided demo's request to this page ended without the change card's answer: say why, and let the demo go on. */
function unfinishedTour(why: string) {
  const { tourSystem: t, setTourSystem } = useForge.getState();
  if (t && t.phase !== "done") setTourSystem({ ...t, phase: "done", ok: false, rows: [], unfinished: why });
}

interface Outcome { ok: boolean; edit: string; rows: SysChange["changed"]; errors: string[]; failing: string[]; parts: string[]; title?: string }
/** A write to the saved system whose answer was lost and which could not be looked up yet. */
interface Unsure { was: SysSaved; op: string; what: string; error: unknown; landed: () => void }
type What = "assembly" | "part" | "package";
type Fmt = "step" | "stl" | "zip";
/** A file being made or delivered, and what it was made from: the screen may have moved on since. */
interface FileJob { key: string; what: What; fmt: Fmt; label: string; spec: string; strength?: boolean }
/** What an open puts on screen. `query` is the address it can be opened from again. */
interface Opened { build: SysBuild; saved?: SysSaved; query?: string; example?: string; shared?: boolean; proposal?: { r: ArchResult; request: string; recorded?: string; instead?: Instead } }

/** The front page's one-click changes to the robot base: one that everything linked follows, and one FORGE refuses. */
const TRY: Record<string, { part: string; param: string; value: number }> = {
  "big-wheel": { part: "wheel_l", param: "diameter", value: 100 },
  "narrow-deck": { part: "deck", param: "width", value: 40 },
};

/** A machine that was not saved, and was changed here or proposed by a model for this visitor: kept when another one replaces it
 *  on screen, or the page is left (`away`), so it can be opened again. `made`: it is such a proposal, its card still open or not. */
interface Left { build: SysBuild; past: SysBuild[]; changes: number; proposal: Opened["proposal"] | null; made: boolean; away?: boolean }
/** What was lost from view by leaving the page, for the next time it opens in this tab. */
let leftBehind: Left | null = null;
const changesOf = (n: number) => `${n} change${n === 1 ? "" : "s"}`;

/** Seconds since this was put on screen: a wait that counts is a wait that is seen to go on. */
function Elapsed() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t0 = Date.now(), id = setInterval(() => setS(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="tabular-nums text-slate-400" data-testid="sys-elapsed">{s} s</span>;
}

/** Parts highlighted in the view because a check or a refused change names them. `key` says which. */
interface Focus { key: string; label: string; parts: string[] }

const newOp = () => Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(36)).join("-");
const isScrew = (id: string) => id.startsWith("screw_");
const msg = (e: unknown) => (e instanceof ApiError ? [e.message, ...e.errors] : [e instanceof Error ? e.message : String(e)]);

const BASIS_NOTE: Record<string, string> = {
  measured: "Measured on the CAD solids",
  calculated: "Calculated from a formula",
  estimate: "An estimate",
  assumption: "An assumption",
  "not checked": "Not checked",
};

const STATUS_WORD: Record<SysStatus, string> = { pass: "Pass", warn: "Warning", fail: "Fail", unknown: "No result" };

function StatusDot({ status }: { status: SysStatus }) {
  return <span role="img" aria-label={STATUS_WORD[status]} className={clsx("inline-block h-2 w-2 shrink-0 rounded-full",
    status === "pass" ? "bg-emerald-400" : status === "warn" ? "bg-amber-400" : status === "unknown" ? "bg-slate-600 ring-1 ring-slate-400" : "bg-red-400")} />;
}

/** One value of a part. A value another part drives is shown with its rule and can't be typed over. */
function Field({ def, value, driven, disabled, onCommit }: {
  def: ParamDef; value: ParamValue; driven?: { to: string; why: string }; disabled: boolean; onCommit: (v: ParamValue) => void;
}) {
  const id = `sys-${def.name}`;
  let input;
  if (driven) {
    input = <div className="rounded-md bg-white/[0.03] px-2 py-1 text-right font-mono text-[13px] text-slate-300 ring-1 ring-white/[0.06]"
      data-testid={`driven-${def.name}`}>{fmtVal(value)}{def.unit && <span className="ml-1 text-[11px] text-slate-500">{def.unit}</span>}</div>;
  } else if (def.kind === "bool") {
    input = <input id={id} type="checkbox" checked={!!value} disabled={disabled} onChange={(e) => onCommit(e.target.checked)} className="justify-self-end" />;
  } else if (def.kind === "enum") {
    input = (
      <select id={id} value={String(value)} disabled={disabled} onChange={(e) => onCommit(e.target.value)}
        className="w-full rounded-md bg-ground px-1.5 py-1 font-mono text-[13px] text-slate-100 ring-1 ring-white/[0.08]">
        {def.options.map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}
      </select>
    );
  } else {
    input = <NumberInput id={id} value={Number(value)} unit={def.unit} whole={def.kind === "int"} disabled={disabled} onCommit={onCommit}
      title={`${def.description}${def.min != null && def.max != null ? ` · range ${def.min}–${def.max}` : ""}`} />;
  }
  return (
    <div className="py-1">
      <div className="grid grid-cols-[1fr_7.5rem] items-center gap-2">
        <label htmlFor={id} className="min-w-0 break-words text-[13px] leading-snug text-slate-300" title={def.description}>{def.label}</label>
        {input}
      </div>
      {driven && (
        <div className="mt-0.5 text-[11px] leading-snug text-slate-500">
          Follows <span className="font-mono text-slate-400">{driven.to}</span>{driven.why && <> · {driven.why}</>}
        </div>
      )}
    </div>
  );
}

function ChangeCard({ out, parts, news, onClose, reveal, showing, where, onShow, onRecheck }: {
  out: Outcome; parts: SysPart[]; news?: React.ReactNode; onClose: () => void; reveal: boolean; showing: boolean; where: string; onShow: () => void; onRecheck?: () => void;
}) {
  const [first, ...rest] = out.rows, rows = plainRows(out.rows, parts), asked = rows.slice(0, 1), more = rows.slice(1);
  const ref = useRef<HTMLDivElement>(null);
  // on a phone the panel is short: the card is above the value that was just edited, so bring it into view
  useEffect(() => { if (reveal) ref.current?.scrollIntoView({ block: "nearest" }); }, [out, reveal]);
  return (
    <div ref={ref} role="status" data-testid="sys-change" className={clsx("m-3 mb-0 rounded-lg p-3 text-[13px] ring-1",
      !out.ok ? "bg-red-500/[0.08] ring-red-500/25" : out.failing.length ? "bg-amber-500/[0.08] ring-amber-500/25" : "bg-emerald-500/[0.06] ring-emerald-500/20")}>
      <div className="flex items-start gap-2">
        {out.ok ? <Check size={15} className="mt-0.5 shrink-0 text-emerald-300" /> : <AlertTriangle size={15} className="mt-0.5 shrink-0 text-red-300" />}
        <div className="min-w-0 flex-1">
          <div className={clsx("font-medium", out.ok ? "text-emerald-100" : "text-red-100")}>
            {out.title ? out.title : !out.ok ? "Change refused; nothing was changed"
              : out.failing.length ? `Change applied; ${out.failing.join(" and ")} now fail${out.failing.length === 1 ? "s" : ""}`
              : "Change applied; no check fails"}
          </div>
          {!first && out.edit && <div className="mt-1 font-mono text-[12px] text-slate-300">{out.edit}</div>}
        </div>
        {!onRecheck && <button onClick={onClose} aria-label="Dismiss" className="text-slate-500 hover:text-slate-200"><X size={14} /></button>}
      </div>
      {news}
      {first && <div className="mt-2 border-t border-white/[0.06] pt-1"><Rows rows={asked} /></div>}
      {more.length > 0 && (
        <details className="mt-1 border-t border-white/[0.06] pt-2" open={more.length <= 4}>
          <summary className="cursor-pointer text-[12px] text-slate-300 hover:text-slate-50">{out.ok ? `${more.length} more followed, because the parts belong together` : `${more.length} more would have followed`}</summary>
          <Rows rows={more} />
        </details>)}
      {first && (
        <details className="mt-1 text-[11px] text-slate-400">
          <summary className="cursor-pointer text-accent-soft">The rules behind it</summary>
          <p className="mt-1 break-words font-mono text-slate-300">{first.ref}: {fmtVal(first.before)} → {fmtVal(first.after)}</p>
          {rest.length > 0 && (
            <ul className="mt-1 space-y-1" data-testid="sys-also-changed">
              {rest.map((r) => (
                <li key={r.ref} className="break-words font-mono leading-snug">
                  <span className="text-slate-300">{r.ref}: {fmtVal(r.before)} → {fmtVal(r.after)}</span>
                  {r.via && <span className="block">= {r.via}</span>}
                </li>))}
            </ul>)}
        </details>)}
      {out.ok && !out.title && rest.length === 0 && <div className="mt-1 text-[12px] text-slate-400">No other value depends on it.</div>}
      {out.errors.length > 0 && (
        <ul className="mt-2 space-y-1 border-t border-white/[0.06] pt-2 text-[12px] leading-snug text-red-200" data-testid="sys-refused">
          {out.errors.map((e) => <li key={e}>{refusalText(e, parts)}</li>)}
        </ul>
      )}
      {onRecheck && (
        <button onClick={onRecheck} data-testid="sys-recheck" className="mt-2 rounded-md px-2 py-1 text-[12px] text-red-100 ring-1 ring-red-400/30 hover:bg-red-500/10">
          Check the saved machine again</button>
      )}
      {!out.ok && out.parts.length > 0 && (
        <button onClick={onShow} aria-pressed={showing} data-testid="sys-show-where"
          className={clsx("mt-2 flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] ring-1 transition-colors",
            showing ? "bg-accent/20 text-slate-50 ring-accent/50" : "text-red-100 ring-red-400/30 hover:bg-red-500/10")}>
          <Crosshair size={13} />{showing ? "Showing where" : "Show where"}
          <span className="text-slate-400">· {out.parts.length} part{out.parts.length === 1 ? "" : "s"} on the current model</span>
        </button>
      )}
      {showing && <p className="mt-1 text-[11px] leading-snug text-slate-300" data-testid="sys-where-names">{where}</p>}
    </div>
  );
}

export default function SystemsWorkspace() {
  const [build, setBuild] = useState<SysBuild | null>(null);
  const [templates, setTemplates] = useState<TemplateDef[]>([]);
  const [library, setLibrary] = useState<LibraryItem[]>([]);
  const [busy, setBusy] = useState<string | null>("Building the machine");
  const [fatal, setFatal] = useState<string[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [explode, setExplode] = useState(0);
  const [pose, setPose] = useState(0);            // where along the build's motion the view is drawn (0: as built)
  const [fit, setFit] = useState(0);
  const [tab, setTab] = useState<Tab>("part");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [focus, setFocus] = useState<Focus | null>(null);
  const toggleFocus = useCallback((f: Focus) => setFocus((cur) => (cur?.key === f.key ? null : f)), []);
  const [past, setPast] = useState<SysBuild[]>([]);
  const [file, setFile] = useState<(FileJob & { v: SysVerification | null; error?: string }) | null>(null);
  const [exporting, setExporting] = useState<(FileJob & { stop: AbortController }) | null>(null);
  const [unsure, setUnsure] = useState<Unsure | null>(null);
  const [strength, setStrength] = useState<Record<string, StrengthRun>>({});   // by strengthKey
  const [saved, setSaved] = useState<SysSaved | null>(null);
  const [opened, setOpened] = useState(0);         // counts the machines opened: a sentence left in the box was about the one before
  const [sharedView, setSharedView] = useState(false);
  const [link, setLink] = useState<{ url: string; copied: boolean } | null>(null);
  const [dialog, setDialog] = useState(false);
  const [recording, setRecording] = useState<RecordingId | null>(null);   // the recording the box was asked to open on (?recorded=)
  const [picture, setPicture] = useState<string | null>(null);   // a still of the example being built, while there is nothing else to see
  const sayNext = useRef<string | null>(null);     // a sentence from the front page's box, said as soon as the robot base is on screen
  const tryChange = useRef<(typeof TRY)[string] | null>(null);   // a change to make as soon as the robot base is on screen (?try=)
  const [proposal, setProposal] = useState<Opened["proposal"] | null>(null);
  // "Drive it", "Play it": the preview of the program on the machine it was written for, while that machine is on screen
  const [preview, setPreview] = useState<{ build: SysBuild; clock: PlayClock; warning: string | null; still: boolean } | null>(null);
  const [guide, setGuide] = useState(false);      // the machine as steps to build it by hand, in place of this page (BuildGuide.tsx)
  const origin = useRef<string | undefined>(undefined);   // the address that opens what is on screen as it was before any change
  const shot = useRef<Shot | null>(null);        // a clean drawing of the view, for "Save a picture" and the share sheet
  const run = useMachineRun(build, proposal?.request ?? null);   // the machine running in the view; nothing until "Run it" is pressed
  const how = useHow(build, proposal?.request ?? null);   // "How it works": the machine told a step at a time on the 3D view
  const howNext = useRef(false);   // ?how=1: told as soon as the machine the address names is on screen
  const [runOpen, setRunOpen] = useState(false);   // everything about the run, in the panel: asked for, or because two parts collide
  const runNext = useRef(false);   // the next system or change to land is run at once: the visitor asked for that with the same click
  const [pending, setPending] = useState<string | null>(null);   // the change being rebuilt and checked, in the user's words
  const [left, setLeft] = useState<Left | null>(null);
  // changes made and not undone since this system was opened. Not the number of undo steps: those stop at 20,
  // and a change whose undo step fell off the end is still in the model
  const [changes, setChanges] = useState(0);
  const opening = useRef(0);   // opens asked for and not yet on screen: what a change says meanwhile is about a system on its way out
  const panel = useRef<HTMLDivElement>(null);   // the side panel's scrolling box
  const body = useRef<HTMLDivElement>(null);    // in it, the open tab's own content, under the cards about the last change or file
  /** Opens a tab at its own content: under a tall card (a refused change) on a phone, the tab seemed to do nothing. */
  const openTab = (t: Tab) => {
    setTab(t);
    requestAnimationFrame(() => {
      const p = panel.current, b = body.current;
      if (p && b) p.scrollTop += b.getBoundingClientRect().top - p.getBoundingClientRect().top;
    });
  };
  // the 3D code (about 1 MB) is fetched while the server builds, not after it has answered
  useEffect(() => { void import("./SystemViewport").catch(() => undefined); }, []);
  useEffect(() => { systems.ownStatus().catch(() => undefined); }, []);   // is FORGE's own model there? The New box opens with the answer
  // what is on screen, for `show`: it replaces a system, and must know whether that one would be lost
  const now = useRef<Omit<Left, "build" | "made"> & { build: SysBuild | null; kept: boolean; left: Left | null }>({ build: null, past: [], changes: 0, proposal: null, kept: true, left: null });
  now.current = { build, past, changes, proposal, kept: !!saved, left };   // a shared machine is kept too, until it is changed: then the change is only here
  const made = useRef(false);
  // the guided tour's own changes are nobody's work: they are not offered back afterwards
  const touring = useForge((st) => !!st.tour), byTour = useRef(0);
  useEffect(() => { if (touring || !changes) byTour.current = changes; }, [touring, changes]);
  /** The machine on screen, if it exists nowhere but here. */
  const unsaved = useCallback((): Left | null => {
    const { build: b, kept, past, changes, proposal } = now.current;
    return b && !kept && (changes > byTour.current || made.current) ? { build: b, past, changes, proposal, made: made.current } : null;
  }, []);
  useKeySettings();
  const phone = usePhone();
  const fromList = useRef(false);   // a part was picked in the list that the part's panel now replaces: the focus goes with it

  // ---- one thing at a time
  // What replaces the system on screen or writes to the saved one (open, change, save, undo, delete)
  // runs through `exclusive`, one after the other, so no answer can land on another system or
  // overtake a later write. What may run beside them (a share link) asks `stillHere` when its
  // answer arrives: whether the page still shows the system it was asked for.
  const alive = useRef(false);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const waiting = useRef(0);
  const exclusive = useCallback((label: string, op: () => Promise<void>): Promise<void> => {
    waiting.current++;
    const run = queue.current
      .then(async () => { if (alive.current) { setBusy(label); await op(); } })
      .finally(() => { if (--waiting.current === 0) setBusy(null); });
    queue.current = run.catch(() => undefined);
    return run;
  }, []);
  const shown = useRef(0);   // counts the systems put on screen
  const stillHere = useCallback(() => { const n = shown.current; return () => alive.current && shown.current === n; }, []);
  // left alone when it is right already: writing it, even unchanged, makes Next.js drop a move to another page that has begun
  const address = (query?: string) => {
    const to = query ? `/systems?${query}` : "/systems";
    if (window.location.pathname + window.location.search !== to) window.history.replaceState(null, "", to);
  };

  /** Put a system on screen as a fresh start: nothing of the last one stays. */
  const show = useCallback((o: Opened) => {
    if (!alive.current) return;
    shown.current++; setOpened((n) => n + 1);
    // a machine with changes, or one a model proposed, exists nowhere but here: opening another one sets it aside, it does not drop it
    const was = unsaved();
    if (was) setLeft(was);
    made.current = !!o.proposal && !o.proposal.recorded;
    setBuild(o.build); setSaved(o.saved ?? null); setSharedView(!!o.shared); setProposal(o.proposal ?? null);
    setPast([]); setChanges(0); setOutcome(null); setFile(null); setLink(null); setSelected(null); setFocus(null); setUnsure(null); setStrength({}); setFatal(null);
    setPose(0); setExplode(0); setFit((n) => n + 1);
    panel.current?.scrollTo({ top: 0 });   // a new system is read from its top, where a card about the last one would be
    address(o.query);
    origin.current = o.query ?? (o.example && `example=${o.example}`);
  }, [unsaved]);

  /** The saved record is gone: what is on screen stays, as a system that is not saved. */
  const detach = useCallback(() => {
    shown.current++;
    setSaved(null); setLink(null); setUnsure(null);
    address();
  }, []);

  const failed = (title: string, e: unknown, edit = "") =>
    setOutcome({ ok: false, title, edit, rows: [], errors: msg(e), failing: [], parts: [] });

  const loadExample = async (id?: string, keepAddress = false): Promise<Opened> => {
    const ex = await systems.examples();
    const found = ex.examples.find((e) => e.id === id);
    return { build: await systems.build((found ?? ex.examples[0]).spec),
             query: keepAddress && found ? `example=${encodeURIComponent(found.id)}` : undefined, example: (found ?? ex.examples[0]).id };
  };
  const loadSaved = async (id: string): Promise<Opened> => {
    const r = await systems.openSaved(id).catch((e) => {
      if (e instanceof ApiError && e.status === 404) throw new ApiError("Machine not found in this browser. A saved machine opens only where it was saved. To see it elsewhere, use its share link.", [], 404);
      throw e;
    });
    return { build: r.build, saved: r.system, query: `id=${id}` };
  };

  useEffect(() => {
    const q = new URLSearchParams(window.location.search), id = q.get("example") ?? "robot_chassis";
    if (q.get("made") && /^\w+$/.test(q.get("made")!)) setPicture(`made/${q.get("made")}`);
    else if (!q.get("share") && !q.get("id") && !machineWaiting() && MACHINES.some((m) => m.id === id)) setPicture(`home/${id}`);
  }, []);
  useEffect(() => {
    let live = true;
    exclusive("Building the machine", async () => {
      if (!live) return;
      try {
        const [lib, tpls] = await Promise.all([systems.library(), api.templates()]);
        if (!live) return;
        setLibrary(lib.items); setTemplates(tpls);
        const q = new URLSearchParams(window.location.search);
        const token = q.get("share"), id = q.get("id"), example = q.get("example");
        howNext.current = q.has("how") && !q.get("guide");
        // the start screen's two other links: ?recorded=<id> opens the box on that recording of the Architect, and
        // ?try=<a name in TRY> makes one change to the robot base, once it is on screen
        const rec = q.get("recorded");
        if (!token && !id && isRecording(rec)) { setRecording(rec); setDialog(true); }
        if (!token && !id && !example) tryChange.current = TRY[q.get("try") ?? ""] ?? null;
        // ?run=<recording>: that recorded proposal, built again now and run at once
        const runs = q.get("run");
        if (!token && !id && !example && isRecording(runs)) {
          const o = await loadRecorded(await RECORDINGS[runs].load());
          if (live) {
            runNext.current = !q.get("guide"); show({ ...o, query: `run=${runs}` });
            if (q.get("guide")) { setGuide(true); window.history.replaceState(null, "", `/systems?run=${runs}&guide=1`); }
          }
          return;
        }
        // ?made=<id>: a machine of the page /made, with the sentence FORGE's own model got and what FORGE found
        const wall = q.get("made");
        if (!token && !id && !example && wall) {
          const o = await openMade(wall), steps = q.get("guide");
          if (live) {
            // ?tour=1, the one-minute tour (components/tour/): it opens standing, and is not kept as the visitor's when left unchanged
            runNext.current = !steps && !q.has("tour") && !window.matchMedia("(prefers-reduced-motion: reduce)").matches; show(o);
            if (q.has("tour")) made.current = false;
            if (steps) { setGuide(true); window.history.replaceState(null, "", `/systems?${o.query}&guide=1`); }
          }
          return;
        }
        // ?example=<id> (the start screen's links to each example) opens that example and keeps the address;
        // an unknown id opens the first example, as /systems does
        // a machine FORGE's own model proposed on the front page: built and checked there, so it is only shown
        const moves = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const given = window.location.search ? null : takeMachine();
        if (!window.location.search && !given) sayNext.current = takeChange();
        if (given?.r.build) { runNext.current = moves; show((!given.r.ok && await nearestFirst(given.r, given.request)) || { build: given.r.build, proposal: given }); return; }
        // ?guide= opens the steps to build it: of the machine the address names, or of one this browser kept
        const steps = q.get("guide"), kept = steps && !token && !id && !example ? keptSpec(steps) : null, at = window.location.search;
        if (steps && !token && !id && !example && !kept) throw new ApiError("This browser no longer has the machine these steps are for. Open the machine and press Build it again.");
        const o = kept ? { build: await systems.build(kept) } : token ? { build: (await systems.shared(token)).build, query: `share=${token}`, shared: true }
          : id ? await loadSaved(id) : example ? await loadExample(example, true) : await loadExample();
        if (live) { runNext.current = moves && !steps && q.has("play"); show(o); if (steps) { setGuide(true); window.history.replaceState(null, "", `/systems${at}`); } }
      } catch (e) { if (live) setFatal(msg(e)); }
    });
    return () => { live = false; };
    // runs once: what to open is read from the address the page was opened with
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function pick(load: () => Promise<Opened>, failure = "Could not open that machine; this one is unchanged") {
    setDialog(false); setRecording(null);
    unfinishedTour("Another machine was opened before the change was answered.");
    // what was said about the last change is not about the system being opened: it goes at once, not when the build lands
    setOutcome(null); setFocus(null); said.stop();
    opening.current++;
    exclusive("Building the machine", async () => {
      try { const o = await load(); opening.current--; show(o); } catch (e) { opening.current--; failed(failure, e); }
    });
  }

  /** Back to the system that was set aside, with its changes and its undo. What is on screen is set aside in turn if it has changes. */
  function restore() {
    if (!left || waiting.current || unsure) return;
    const back = left;
    setLeft(null);
    show({ build: back.build, proposal: back.proposal ?? undefined });
    setPast(back.past); setChanges(back.changes); made.current = back.made;
  }

  /** A recorded proposal of the Architect, built and checked again now: the proposal is the recording, every number on screen is today's.
   *  `built` is that build when the recording's box has just made it (to say what today's checks find before anybody opens it). */
  async function loadRecorded(run: RecordedRun, built?: SysBuild): Promise<Opened> {
    const b = built ?? await systems.build(run.spec as SysSpec);
    const r: ArchResult = { ok: !b.checks.some((c) => c.status === "fail"), build: b, notes: run.notes, attempts: run.attempts, tokens: run.tokens,
                            stopped_by: null, provider: RECORDED_PROVIDER, model: run.model, error: null };
    return { build: b, proposal: { r, request: run.request, recorded: run.date } };
  }
  /** The recorded proposal that passed its checks and stops on its own screw: built and run in one click. */
  function openStopped() {
    pick(async () => {
      const o = await loadRecorded(await RECORDINGS[RUN_AND_STOP].load());
      runNext.current = true;
      return { ...o, query: `run=${RUN_AND_STOP}` };
    }, "Could not build the recorded proposal; the open machine is unchanged");
  }
  function openRecorded(run: RecordedRun, built?: SysBuild) {
    pick(() => loadRecorded(run, built), "Could not build the recorded proposal; the open machine is unchanged");
  }

  /** The steps to build it by hand. Their address opens them again: the browser's Back leaves them. */
  function openGuide() {
    if (!build) return;
    stopRun();
    const base = saved ? `id=${saved.id}` : changes === 0 ? origin.current : undefined;
    window.history.pushState(null, "", `/systems?${base ? `${base}&guide=1` : `guide=${keepSpec(build.spec)}`}`);
    setGuide(true);
  }
  useEffect(() => {
    const back = () => setGuide((g) => g && new URLSearchParams(window.location.search).has("guide"));
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  function startPlate() {
    pick(async () => ({
      build: await systems.build({
        kind: "system", name: "Mounting plate", ground: "plate",
        parts: [{ id: "plate", name: "Mounting plate", template: "mounting_plate", hardware: null, material: null }],
        links: [], mates: [], joints: [],
      }),
    }), "Could not build the mounting plate. The open machine is unchanged.");
  }

  function save() {
    if (!build || waiting.current) return;
    exclusive("Saving", async () => {
      try {
        const r = await systems.save(build.spec);
        if (!alive.current) return;
        said.note(r.build, said.noteOf(build));       // the server's copy is the same machine: its line of the history stays
        setSaved(r.system); setBuild(r.build); setOutcome(null);
        address(`id=${r.system.id}`);
      } catch (e) {
        failed(noAnswer(e) ? "Saving could not be confirmed: look under New for it before you save again" : "Not saved", e);
      }
    });
  }

  async function share() {
    if (!saved) return;
    const here = stillHere();
    try {
      const { token } = await systems.share(saved.id);
      if (!here()) return;
      const url = `${window.location.origin}/systems?share=${token}`;
      let copied = false;
      try { await navigator.clipboard.writeText(url); copied = true; } catch { /* shown to copy by hand */ }
      if (!here()) return;
      setLink({ url, copied }); setSaved((s) => s && { ...s, shared: true });
    } catch (e) {
      if (here() && !gone(e)) failed("Could not make the share link", e);
    }
  }

  async function stopSharing() {
    if (!saved) return;
    const here = stillHere();
    try {
      await systems.unshare(saved.id);
      if (!here()) return;
      setLink(null); setSaved((s) => s && { ...s, shared: false });
    } catch (e) {
      if (here() && !gone(e)) failed("Sharing may not have stopped, so the link may still work", e);
    }
  }

  const savedId = useRef<string | undefined>(undefined);   // as it is when a queued delete gets its turn
  useEffect(() => { savedId.current = saved?.id; }, [saved]);
  async function remove(id: string) {
    await exclusive("Deleting", async () => {
      try { await systems.deleteSaved(id); } catch (e) { if (!(e instanceof ApiError && e.status === 404)) throw e; }
      if (savedId.current === id) detach();
    });
  }

  /** A 404 for the saved system on screen: it was deleted, here or in another tab. */
  function gone(e: unknown) {
    if (!(e instanceof ApiError && e.status === 404)) return false;
    detach();
    failed("This machine is no longer saved on the server; Save keeps what you see as a new one", e);
    return true;
  }

  /** A change or undo of the saved system ended in an error. When the server may have stored it all
   *  the same, its record decides what is shown; until that can be read, nothing more is written.
   *  A 409 is sure: not stored, because the saved system is no longer the version on screen. When another
   *  write came first or after, the newest version is shown without the undo history: a step back would
   *  take that write with it. */
  async function settle(u: Unsure) {
    if (gone(u.error)) return;
    const stale = u.error instanceof ApiError && u.error.status === 409;
    // a 5xx in FORGE's own words is looked up too: it costs a rebuild, and the record is sure
    if (!stale && u.error instanceof ApiError && u.error.status && u.error.status < 500) { failed(`${u.what} not made; nothing was changed`, u.error); return; }
    try {
      const r = await systems.openSaved(u.was.id);
      if (!alive.current) return;
      setUnsure(null); setSaved(r.system);
      const now = r.system.version, mine = r.system.versions?.find((v) => v.op === u.op)?.number;
      if (mine === now) {
        u.landed(); setBuild(r.build); setFocus(null); setFile(null);
        setOutcome({ ok: true, title: `The answer was lost, but the saved machine is now version ${now}, shown here`,
                     edit: "", rows: [], errors: [], failing: [], parts: [] });
      } else if (now === u.was.version) {
        failed(`${u.what} not saved; the saved machine is still version ${now}`, u.error);
      } else {
        setBuild(r.build); setPast([]); setFocus(null); setFile(null);
        setOutcome({ ok: false, edit: "", rows: [], failing: [], parts: [],
                     title: `${u.what} ${mine ? `saved as version ${mine}, but this machine was changed again` : "not saved: this machine was changed"} somewhere else. Version ${now}, the newest, is now shown`,
                     errors: mine ? [] : ["Another tab or window changed it, or an earlier change of yours arrived late. If you still want this one, make it again here."] });
      }
    } catch (e) {
      if (gone(e) || !alive.current) return;
      setUnsure(u);
      failed(stale ? `${u.what} not saved, and the newer version of this machine could not be loaded` : `${u.what} could not be confirmed: it may or may not be saved`,
        stale ? e : u.error);
    }
  }

  const spec = build?.spec as SysSpec | undefined;
  const partSpec = useMemo(() => new Map((spec?.parts ?? []).map((p) => [p.id, p])), [spec]);

  const specKey = useMemo(() => JSON.stringify(build?.spec ?? null), [build]);

  /** The machine stands still again, as it was built. */
  function stopRun() {
    if (!run.clock) return;
    run.stop(); setPose(0);
  }

  /** The address that opens the machine on screen, when it has one. */
  const home = () => (saved ? `id=${saved.id}` : sharedView || changes === 0 ? origin.current : undefined);
  function openHow() {
    if (!build || build.parts.length < 2) return;
    stopRun(); setSelected(null); setFocus(null); setExplode(0);
    const at = home();
    if (at) address(`${at}&how=1`);
    how.start();
    refit();
  }
  /** On a phone the view changes from lying to upright and back, so the machine is fitted to it again. */
  const refit = () => { if (phone) setTimeout(() => { if (alive.current) setFit((n) => n + 1); }, 150); };
  function closeHow() {
    how.close();
    refit();
    if (new URLSearchParams(window.location.search).has("how")) address(home());
    requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-testid="sys-how"]')?.focus());
  }

  function change(edit: SysEdit | SysEdit[], label: string, fix: boolean | "warning" = false) {
    if (!build || waiting.current || unsure) return;
    how.close();
    // a change the visitor makes while the guided demo is showing this system ends the demo here: it would
    // otherwise go on to Parts over an edit that is not saved. (The demo's own change carries `tourEdit`.)
    if (label !== tourEdit.current && useForge.getState().tourSystem) useForge.getState().stopTour();
    setFile(null); setPending(label); stopRun();
    exclusive("Rebuilding and checking", async () => {
      const op = newOp(), landed = () => { setPast((p) => [...p.slice(-19), build]); setChanges((n) => n + 1); };
      try {
        const r = await systems.change(build.spec, Array.isArray(edit) ? edit : [edit], saved, op, purchasedNames(build));
        // a refused change leaves the model as it was: of the parts its failing checks name, those on it
        const here = new Set(build.parts.map((p) => p.id));
        // with another system already asked for, this answer is not shown: the model it is about is on its way out
        if (!opening.current) setOutcome({ ok: r.ok, edit: label, ...(fix && r.ok ? { title: `Done: ${label}. No check fails` } : {}), rows: r.changed, errors: r.errors,
                     failing: (r.build?.checks ?? []).filter((c) => c.status === "fail").map((c) => c.title),
                     parts: r.ok ? [] : (r.error_parts ?? []).filter((id) => here.has(id)) });
        setFocus(null);
        if (r.ok && r.build) { said.note(r.build, panelNote(label, r.changed, r.build)); landed(); runNext.current = fix === true; setBuild(r.build); }
        if (r.system) setSaved(r.system);
      } catch (e) {
        if (saved) await settle({ was: saved, op, what: "Change", error: e, landed });
        else if (!opening.current) failed("The change could not be made; nothing was changed", e, label);
      }
    }).finally(() => { if (alive.current) setPending(null); });
  }

  /** One of the changes FORGE proved to clear a collision: made like any edit, and the machine is run again. */
  const applyFix = (c: SysFixChoice) => change(c.edit, c.text, true);
  /** One of the changes FORGE proved to clear a warning: made like any edit, as one change; undo takes all of it back. */
  const applyWarnFix = (c: SysWarnChoice) => change(c.edits, c.text, "warning");
  useEffect(() => {
    if (!build) return;
    if (howNext.current) { howNext.current = runNext.current = false; openHow(); return; }
    if (!runNext.current) return;
    runNext.current = false;
    run.start(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for the build that was asked to run
  }, [build]);

  /** Takes back the last change, or the last few. */
  function undo(steps = 1) {
    const prev = past[past.length - steps];
    if (!prev || waiting.current || unsure) return;
    if (useForge.getState().tourSystem) useForge.getState().stopTour();   // the visitor's undo ends the guided demo here
    stopRun();
    const op = newOp(), landed = () => { setPast((p) => p.slice(0, -steps)); setChanges((n) => Math.max(0, n - steps)); };
    const back = (b: SysBuild) => { said.moved(prev, b); landed(); setBuild(b); setOutcome(null); setFile(null); setFocus(null); };
    if (!saved) { back(prev); return; }
    exclusive("Undoing", async () => {   // the saved system goes back too, as a new version; the view follows once it has
      try {
        const r = await systems.putSaved(saved, prev.spec, "Undo", op);
        back(r.build); setSaved(r.system);
      } catch (e) { await settle({ was: saved, op, what: "Undo", error: e, landed }); }
    });
  }

  const speaking = useRef(false);
  // ---- changing the machine by saying it (say/): the line under the view, the card in the panel, and what lights up
  const said = useSay({
    build, past, saved, locked: !!busy || !!unsure, exclusive, newOp, undo,
    take: (next, system) => {
      if (useForge.getState().tourSystem) useForge.getState().stopTour();
      setPast((p) => [...p.slice(-19), build!]); setChanges((n) => n + 1);
      setBuild(next); setOutcome(null); setFocus(null); setFile(null);
      if (system) setSaved(system);
    },
    lost: async (error, op) => {
      if (!saved || error instanceof ApiError && error.status && error.status < 500 && error.status !== 409 && error.status !== 404) return false;
      await settle({ was: saved, op, what: "Change", error, landed: () => { setPast((p) => [...p.slice(-19), build!]); setChanges((n) => n + 1); } });
      return true;
    },
  });
  useEffect(() => {   // a sentence puts away the card about the last typed change: one answer at a time
    if (said.now && !speaking.current) { setOutcome(null); setFocus(null); setFile(null); }
    speaking.current = !!said.now;
  }, [said.now]);
  const lit = useMemo<Lit | null>(() => {
    const rows = said.now?.rows ?? (said.last?.kind === "changed" ? said.last.result?.rows : undefined);
    if (!build || !rows?.length) return null;
    return { build, planned: !!said.now, parts: new Map(rows.filter((x) => x.what !== "colour").reverse().flatMap((x) => x.parts.map((p) => [p, x.how === "set" ? 1 : 0.5] as const))) };
  }, [build, said.now, said.last]);

  // ---- the guided demo's Systems step (lib/store/core.ts, runTour): the demo opens this page on the robot base and
  // asks for one change; this page makes it as if typed into the part's panel, and reports the change card's answer
  const router = useRouter();
  useEffect(() => {
    const go = (href: string) => router.push(href);
    useForge.getState().setNavigate(go, "systems");
    return () => { if (useForge.getState().navigate === go) useForge.getState().setNavigate(null); };
  }, [router]);
  // ?try=: the same change a visitor can type into the part's panel, made
  // once on the robot base as it was opened. The backend answers it now; nothing here knows the answer.
  useEffect(() => {
    const t = tryChange.current;
    if (!t || !build || busy || waiting.current || unsure) return;
    tryChange.current = null;
    if (typeof partSpec.get(t.part)?.params?.[t.param] !== "number") return;
    setSelected(t.part); setTab("part");
    change(t, `${t.part}.${t.param}: ${fmtVal(t.value)}`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [build, busy, unsure]);
  useEffect(() => {
    if (!sayNext.current || !build || busy || unsure) return;
    const words = sayNext.current;
    sayNext.current = null;
    void said.run(words);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [build, busy, unsure]);
  const tourSystem = useForge((st) => st.tourSystem);
  const demo = useForge((st) => !!st.tour);   // the guided demo's caption is up: on a phone it takes a fifth of the screen, so the view and the panel fit under it without scrolling
  const tourEdit = useRef<string | null>(null);
  useEffect(() => {
    const t = tourSystem;
    if (!t || t.phase !== "asked" || !build || busy || waiting.current || unsure) return;
    const set = useForge.getState().setTourSystem;
    const cur = partSpec.get(t.part)?.params?.[t.param];
    if (typeof cur !== "number") { set({ ...t, phase: "done", ok: false, rows: [], errors: [`${build.spec.name} has no ${t.part}.${t.param}.`] }); return; }
    const value = t.value ?? cur + 10;
    set({ ...t, phase: "running" });
    setSelected(t.part); setTab("part");
    tourEdit.current = `${t.part}.${t.param}: ${fmtVal(value)}`;
    change({ part: t.part, param: t.param, value }, tourEdit.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tourSystem, build, busy, unsure]);
  useEffect(() => {
    const t = useForge.getState().tourSystem;
    if (!t || t.phase !== "running" || busy || !outcome || outcome.edit !== tourEdit.current) return;
    // a card with a title is a request that failed (no answer from the transaction), not a refusal: said as that
    if (!outcome.ok && outcome.title) {
      const why = [outcome.title, ...outcome.errors.slice(0, 1)].join(": ").replace(/\.?$/, ".");
      unfinishedTour(`The change to ${t.part}.${t.param} could not be made: ${why}`);
      return;
    }
    useForge.getState().setTourSystem({ ...t, phase: "done", ok: outcome.ok, rows: outcome.rows, failing: outcome.failing, errors: outcome.errors });
  }, [outcome, busy]);
  useEffect(() => { if (build) document.title = `${build.spec.name} · FORGE`; }, [build]);   // the address can go on to another machine without a new page
  // every other way the step can end settles it too, with the reason, so the demo never waits on this page
  useEffect(() => { if (fatal) unfinishedTour(`The robot base could not be built: ${fatal[0] ?? "no reason given"}`); }, [fatal]);
  // a tab opens at its own content, so a card about the link or the package, which stands above it, is brought into view
  const card = (id: string) => panel.current?.querySelector(`[data-testid="${id}"]`)?.scrollIntoView({ block: "nearest" });
  useEffect(() => { if (link) card("sys-link"); }, [link]);
  useEffect(() => { if (exporting?.what === "package") card("sys-exporting"); }, [exporting]);
  useEffect(() => { if (file?.what === "package") card("sys-file"); }, [file]);
  // a collision is opened by itself, with its fix: that is the one answer of a run that asks for something
  const clashed = run.clock && (run.check?.status === "collision" || run.check?.status === "unknown" || !!run.error);
  useEffect(() => { setRunOpen(!!clashed); if (clashed) panel.current?.scrollTo({ top: 0 }); }, [clashed, run.clock]);

  // checked a moment after the clean-up, so a remount (React's development double mount) is not taken for leaving
  useEffect(() => {
    if (leftBehind) { setLeft(leftBehind); leftBehind = null; }
    return () => { setTimeout(() => {
      if (alive.current) return;
      const was = unsaved();
      leftBehind = was ? { ...was, away: true } : now.current.left;
      unfinishedTour("The machine page was left before the change was answered.");
    }, 0); };
  }, [unsaved]);

  async function download(what: What, fmt: Fmt, part?: string, withStrength = false) {
    if (!build || exporting || waiting.current) return;   // not while a change is on its way: the file would miss it
    const name = build.spec.name, of = part && build.parts.find((p) => p.id === part)?.label;
    const job: FileJob = { key: `${what}-${fmt}-${part ?? ""}`, what, fmt, label: of ? `${of}, ${name}` : name, spec: specKey, strength: withStrength };
    const stop = new AbortController();
    setExporting({ ...job, stop }); setFile(null);
    try {
      const v = await systems.download(build.spec, what, fmt, part, withStrength, stop.signal);
      setFile({ ...job, v });
      // a part the package's run reported on gets that result in its own panel, not a bare "Check strength"
      const res = (v as { strength?: PackageStrength | null } | null)?.strength?.results;
      if (res) setStrength((m) => {
        const next = { ...m };
        for (const [id, r] of Object.entries(res)) {
          const key = `${id}:${job.spec}`;
          if (!next[key]?.check && !next[key]?.busy) next[key] = { busy: false, packaged: { status: r.status, safety_factor: r.safety_factor, target_sf: r.target_sf, why: r.why } };
        }
        return next;
      });
    }
    catch (e) { if (!stop.signal.aborted) setFile({ ...job, v: null, error: msg(e).join(" ") }); }
    setExporting(null);
  }

  const strengthKey = (part: string) => `${part}:${specKey}`;
  function runStrength(part: string) {
    const key = strengthKey(part);
    if (!build || strength[key]?.busy) return;
    const put = (r: StrengthRun) => setStrength((m) => ({ ...m, [key]: r }));
    put({ busy: true });
    systems.strength(build.spec, part).then((r) => put({ busy: false, check: r.check }), (e) => put({ busy: false, error: msg(e)[0] }));
  }

  if (fatal) {
    return (
      <div className="relative flex h-dvh items-center justify-center bg-ground p-6">
        <div className="absolute inset-x-0 top-0"><SiteNav /><TourCaption /></div>
        <div role="alert" className="max-w-md rounded-lg bg-red-500/10 p-4 text-[13px] text-red-200 ring-1 ring-red-500/25">
          {fatal.map((m) => <p key={m}>{m}</p>)}
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
            {/* plain links: the page reads what to open from its address once, when it is loaded */}
            <button onClick={() => window.location.reload()} className="text-slate-300 underline">Try again</button>
            {window.location.search && <a href="/systems" className="text-slate-300 underline">Open the two-wheel robot base</a>}
            <Link href="/parts" className="text-slate-300 underline">Back to parts</Link>
          </div>
        </div>
      </div>
    );
  }

  // the machine on screen for a phone: the address that opens it, when it has one that others can open too
  const held = build && { spec: build.spec, saved, onShared: () => setSaved((s) => s && { ...s, shared: true }),
    at: changes === 0 && /^(example|share)=/.test(origin.current ?? "") ? origin.current : undefined };
  if (guide && build && held) return <BuildGuide build={build} phone={<PhoneButton machine={held} />} onClose={() => { setGuide(false); requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-testid="sys-guide"]')?.focus({ preventScroll: true })); address(saved ? `id=${saved.id}` : sharedView || changes === 0 ? origin.current : undefined); }} />;

  const parts = build?.parts ?? [];
  const motion = build?.motion ?? null;
  const shows = preview && preview.build === build ? preview : null;
  const playProgram = (play: DrivePlay, warning: string | null, hold = false) => {
    if (!build) return;
    run.clock?.pause();
    setSelected(null); setFocus(null);
    const clock = new PlayClock(play), still = reducedMotion();
    if (!still && !hold) clock.start();
    setPreview({ build, clock, warning, still });
  };
  const closePreview = () => {
    setPreview(null);
    requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-testid="sys-drive"]')?.focus());
  };
  const sel = parts.find((p) => p.id === selected) ?? null;
  // what a run found is a check like the others, from the moment it is known
  const checks: SysCheck[] = build ? [...(run.row ? [run.row] : []), ...build.checks] : [];
  // nothing was said about the room round its moving parts when it was built: until it has run, the status line says so
  const notRun = !!build?.run?.motion && !spec?.duty && !run.row;
  const count = (st: SysStatus) => checks.filter((c) => c.status === st).length;
  const worst: SysStatus = count("fail") ? "fail" : count("warn") ? "warn" : count("unknown") ? "unknown" : "pass";
  const verdict = count("fail") ? `${count("fail")} of ${checks.length} checks fail`
    : count("warn") || count("unknown")
      ? [`${count("pass")} of ${checks.length} checks pass`, count("warn") && `${count("warn")} warning${count("warn") === 1 ? "" : "s"}`,
         count("unknown") && `${count("unknown")} without a result`].filter(Boolean).join(", ")
    : checks.length === 1 ? "The one check passes" : `All ${checks.length} checks pass`;
  const locked = !!busy || !!unsure;
  /** The poster of the machine as it is on screen now (lib/poster.ts). */
  const picturing = () => (build ? picturePoster(shot.current, { build, proposal, changes, checks, worst, verdict: `${verdict}${notRun ? ", not run yet" : ""}`, explode }) : null);
  const savePicture = () => {
    try { const file = picturing(); if (file) { keep(file); return; } } catch (e) { failed("The picture could not be made", e); return; }
    failed("The picture could not be made", new Error("The 3D view is not drawn yet. Try again in a moment."));
  };
  const motors = parts.some((p) => library.some((i) => i.category === "Motors" && i.id === partSpec.get(p.id)?.hardware));
  const loose = build && motors ? looseMotor(build.spec, (h) => library.some((i) => i.category === "Motors" && i.id === h)) : null;
  /** Parts by name, the named ones first, the same screw once with its count. */
  const names = (ids: string[]) => {
    const n = new Map<string, number>();
    for (const id of [...ids].sort((a, b) => Number(isScrew(a)) - Number(isScrew(b)))) {
      const label = parts.find((p) => p.id === id)?.label ?? id;
      n.set(label, (n.get(label) ?? 0) + 1);
    }
    return [...n].map(([label, k]) => (k > 1 ? `${k} × ${label}` : label)).join(", ");
  };

  const pickPart = (id: string) => { setSelected(id); setFocus(null); openTab("part"); fromList.current = true; };
  // on a phone the quiet ones are icons: the machine's name and the package keep their words
  const quiet = "hit-44v flex items-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1 text-[13px] text-slate-300 ring-1 ring-white/10 hover:bg-white/[0.05] hover:text-slate-50 disabled:opacity-35";
  const word = "hidden lg:inline";
  return (
    <div className="flex h-dvh flex-col bg-ground text-slate-200 short:overflow-y-auto" data-testid="systems">
      {dialog && <NewDialog recording={recording ?? undefined} onClose={() => { setDialog(false); setRecording(null); }} onStartPlate={startPlate}
        onOpenExample={(id) => pick(() => loadExample(id))} onOpenSaved={(id) => pick(() => loadSaved(id))}
        onDelete={remove} onRecorded={openRecorded} onProposal={(r, request) => { const b = r.build; if (b) pick(async () => (!r.ok && await nearestFirst(r, request)) || { build: b, proposal: { r, request } }); }} />}
      <SiteNav />
      {/* ---- top bar */}
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-white/[0.07] bg-panel px-3 py-2 lg:h-12 lg:flex-nowrap lg:py-0">
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
          <h1 title={spec?.name} className="line-clamp-2 min-w-0 max-w-full text-[14px] lg:line-clamp-1 font-semibold text-slate-50 lg:text-[15px]"><span className="sr-only">Machine: </span>{spec ? <span data-testid="sys-name">{spec.name}</span> : "Opening a machine"}</h1>
          {busy && build && <span className="flex items-center gap-1.5 text-[12px] text-slate-400 max-lg:sr-only" data-testid="sys-busy"><Loader2 size={13} className="animate-spin self-center text-accent" />{busy}…</span>}
          {!saved && !sharedView && changes > 0 && <span className="shrink-0 text-[12px] text-amber-200/80" data-testid="sys-unsaved">not saved · {changesOf(changes)}</span>}
          {sharedView && <span className="min-w-0 rounded bg-white/[0.06] px-1.5 py-0.5 text-[12px] leading-snug text-slate-300" data-testid="sys-shared-view">shared view: your changes here are not saved</span>}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 lg:flex-nowrap lg:gap-2">
          <button onClick={() => setDialog(true)} data-testid="sys-new-button" title="New machine" className={quiet}><Plus size={14} aria-hidden /><span className={word}>New</span><span className="sr-only lg:hidden">New</span></button>
          {!sharedView && (saved
            ? <>
                {/* where Save was pressed, it says that it is done; the button that follows is another thing */}
                <span className="flex shrink-0 items-center gap-1 px-1 text-[12px] text-emerald-300"><Check size={14} aria-hidden /><span className="sr-only first-letter:uppercase lg:not-sr-only lg:inline-block" data-testid="sys-saved" title={`Saved · version ${saved.version}`}>saved · version {saved.version}</span></span>
                <button onClick={share} data-testid="sys-share" title="Share a link" className={quiet}><Link2 size={14} aria-hidden /><span className={word}>Share</span><span className="sr-only lg:hidden">Share</span></button>
                {saved.shared && <button onClick={stopSharing} data-testid="sys-share-stop" title="End the share link: it stops working" className={quiet}><Link2Off size={14} aria-hidden /><span className={word}>Stop sharing</span><span className="sr-only lg:hidden">Stop sharing</span></button>}
              </>
            : <button onClick={save} disabled={!build || locked} data-testid="sys-save" title="Save" className={quiet}><Save size={14} aria-hidden /><span className={word}>Save</span><span className="sr-only lg:hidden">Save</span></button>)}
          <button onClick={() => said.undo()} disabled={!past.length || locked} data-testid="sys-undo" title="Undo" className={quiet}><Undo2 size={14} aria-hidden /><span className={word}>Undo</span><span className="sr-only lg:hidden">Undo</span></button>
          <button onClick={() => download("assembly", "step")} disabled={!build || !!exporting || !!busy} data-testid="sys-export-assembly" title="The whole machine as one CAD file (STEP)" className={quiet}>
            {exporting?.what === "assembly" ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} aria-hidden />}<span className={word}>STEP</span><span className="sr-only lg:hidden">STEP</span>
          </button>
          <button onClick={() => download("package", "zip")} disabled={!build || !!exporting || !!busy} data-testid="sys-export-package"
            title="Everything to make it: CAD and print files, drawings, parts list, assembly steps and the report of its checks"
            className="hit-44v flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md bg-white/[0.08] px-2.5 py-1 text-[13px] font-semibold text-slate-50 ring-1 ring-white/20 hover:bg-white/[0.14] disabled:opacity-40">
            {exporting?.what === "package" ? <Loader2 size={14} className="animate-spin" /> : <Package size={14} aria-hidden className="text-accent" />}<span className="lg:hidden">Package</span><span className="hidden lg:inline">Build package</span>
          </button>
        </div>
      </header>
      {/* the guided demo's caption, in the page's flow: it covers neither the view nor the change card */}
      <TourCaption />

      {/* short: a phone held sideways. There the page scrolls, so that the view keeps a height worth looking at */}
      {/* on a phone the view keeps 44 % of the screen (16 rem at the least) and the panel gives way to it; what does not fit scrolls here,
          below the toolbar and the demo's caption, so that scrolling a card into sight never takes the caption out of the window */}
      <div className="flex min-h-0 flex-1 flex-col max-lg:overflow-y-auto short:flex-none short:overflow-visible lg:flex-row">
        {/* ---- 3D view */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col max-lg:min-h-min short:flex-none">
        <main className={clsx("relative min-h-0 min-w-0 flex-1 max-lg:[contain:size] short:h-60 short:min-h-0 short:flex-none", demo ? "max-lg:min-h-[12rem]" : "max-lg:min-h-[max(16rem,44dvh)]")}>
          {build && <SystemViewport build={build} selected={selected} hovered={hovered} explode={shows || how.open ? 0 : explode} pose={motion && !shows && !how.open ? Math.min(pose, motion.max) : 0} fitNonce={fit}
            focus={shows ? null : how.open ? how.step?.parts ?? null : focus?.parts ?? (run.phase === "stopped" ? run.check?.clash?.parts : null)} lit={lit} run={shows ? null : how.open ? how.clock : run.clock} play={shows?.clock} resting={dialog}
            seeInside={shows ? !!build.run?.motion?.groups.some((g) => g.mesh) : run.gears && !run.solid} shot={shot} onSelect={(p) => { setSelected(p); setFocus(null); if (p) setTab("part"); }} onHover={setHovered} />}
          {!build && (
            <div className="relative flex h-full flex-col items-center justify-center p-4 text-[13px] text-slate-400" data-testid="sys-first-wait">
              {/* eslint-disable-next-line @next/next/no-img-element -- the front page's still of the same machine, with its size given */}
              {picture && <img src={`/${picture}.webp`} width={900} height={picture.startsWith("made/") ? 600 : 900} alt="" className="min-h-0 w-full max-w-[620px] flex-1 object-contain opacity-45" />}
              <div className="flex items-center pb-2">
              <Loader2 size={16} className="mr-2 shrink-0 animate-spin text-accent" />
              <div><span role="status">Building the machine…</span> <Elapsed />
                <p className="text-[12px] text-slate-400">Every part is built, then checked. Usually under 30 seconds.</p></div>
              </div>
            </div>
          )}
          {build && (
            <>
              {!shows && !how.open && <RunStrip run={run} open={runOpen} onReset={stopRun}
                onOpen={() => { setRunOpen((o) => !o); panel.current?.scrollTo({ top: 0 }); }}
                className={clsx("absolute left-2 right-2 lg:left-3 lg:right-auto lg:top-3 lg:max-w-[calc(100%-22rem)]", phone ? "bottom-2" : "")} />}
              <div className={clsx("absolute right-2 top-2 flex flex-wrap items-center justify-end gap-x-3 gap-y-1 rounded-lg bg-raised/90 px-2.5 py-1.5 text-[12px] text-slate-300 shadow-lg ring-1 ring-white/[0.08] lg:right-3 lg:top-3 lg:flex-col lg:items-end lg:px-3 lg:py-2", (shows || how.open) && "hidden")}>
                <div className="flex items-center gap-2">
                  <label className="flex items-center gap-2"><Layers size={14} aria-hidden className="text-slate-400" /><span className="max-lg:sr-only">Take apart</span>
                    <input type="range" min={0} max={1} step={0.01} value={explode} onChange={(e) => setExplode(Number(e.target.value))}
                      aria-label="Take apart: exploded view" data-testid="sys-explode" className="w-16 accent-[var(--color-accent)] lg:w-28" />
                  </label>
                  <button onClick={() => setFit((n) => n + 1)} title="Fit the view" aria-label="Fit the view" className="hit text-slate-400 hover:text-slate-100"><Maximize size={14} /></button>
                  <button onClick={savePicture} disabled={locked} title="Save a picture of this view, with its size and checks" data-testid="sys-picture"
                    className="hit flex items-center gap-1.5 text-slate-400 hover:text-slate-100 disabled:opacity-40 lg:hidden"><Camera size={14} aria-hidden /><span className="sr-only">Save a picture</span></button>
                </div>
                <button onClick={savePicture} disabled={locked} title="A PNG of this view, with its name, size, parts and checks" data-testid="sys-picture-wide"
                  className="hit hidden items-center gap-1.5 text-slate-400 hover:text-slate-100 disabled:opacity-40 lg:flex"><Camera size={14} aria-hidden />Save a picture</button>
                {motion && <div className="flex items-center gap-2"><PoseSlider motion={motion} pose={pose} clock={run.clock} onPose={setPose} /></div>}
                {run.gears && <button onClick={() => run.setSolid(!run.solid)} data-testid="sys-run-solid" title={run.solid ? "See inside" : "Draw the still parts solid"} className="hit flex items-center gap-1.5 text-slate-400 hover:text-slate-100">
                  {run.solid ? <Eye size={14} aria-hidden /> : <Box size={14} aria-hidden />}<span className="max-lg:sr-only">{run.solid ? "See inside" : "Draw the still parts solid"}</span></button>}
              </div>
              {held && !phone && !shows && !how.open && <TableButton key={shown.current} machine={held} disabled={locked} className="absolute bottom-3 right-3 flex flex-col-reverse items-end" />}
              {focus && !how.open && (
                <div className="absolute left-2 right-2 top-12 flex items-center gap-2 rounded-lg bg-raised/90 px-2.5 py-1.5 text-[12px] text-slate-200 shadow-lg ring-1 ring-accent/40 lg:left-3 lg:right-auto lg:top-16 lg:max-w-[22rem] lg:px-3 lg:py-2" data-testid="sys-focus">
                  <span className="h-2 w-2 shrink-0 rounded-full bg-accent" />
                  <span className="min-w-0 flex-1 truncate" title={names(focus.parts)}>{focus.label}: {focus.parts.length} part{focus.parts.length === 1 ? "" : "s"}</span>
                  <button onClick={() => setFocus(null)} aria-label="Clear the highlight" data-testid="sys-focus-clear" className="hit text-slate-400 hover:text-slate-100"><X size={14} /></button>
                </div>
              )}
              {/* on a phone the run's verdict takes this place while the machine runs */}
              {/* beside "See it on your table" (bottom right) it stops short of the button, and wraps, so the button is never covered */}
              <div className={clsx("absolute bottom-2 left-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 rounded-lg bg-raised/90 px-2.5 py-1.5 text-[12px] text-slate-300 shadow-lg ring-1 ring-white/[0.08] lg:bottom-3 lg:left-3 lg:gap-x-4 lg:px-3 lg:py-2", held && !phone ? "max-w-[calc(100%-14rem)]" : "max-w-[calc(100%-1rem)]", (phone && run.clock || shows || how.open) && "hidden")} data-testid="sys-summary">
                <button onClick={() => { setSelected(null); openTab("checks"); }} className="hit-44v flex items-center gap-1.5 font-medium text-slate-100 hover:text-white" data-testid="sys-checks-pill">
                  <StatusDot status={worst} />
                  {verdict}{notRun && ", not run yet"}
                </button>
                <span className="tabular-nums">{build.bbox.size.map((v) => fmtVal(v)).join(" × ")} mm</span>
                <span className="tabular-nums" title={build.mass.note}>{build.mass.made_g.toFixed(0)} g{build.mass.without_mass.length > 0 && <><span aria-hidden> + {build.mass.without_mass.length} not weighed</span><span className="sr-only"> without {build.mass.without_mass.map((id) => parts.find((p) => p.id === id)?.label ?? id).join(", ")}</span></>}</span>
                <span className="tabular-nums max-lg:sr-only">{parts.length} {parts.length === 1 ? "part" : "parts"}</span>
              </div>
            </>
          )}
        </main>
        {/* ---- what one can do with it: run it, change it, build it */}
        {shows && <PlayBar spec={shows.build.spec} clock={shows.clock} still={shows.still} warning={shows.warning} onClose={closePreview}
          onClock={(clock) => setPreview((p) => p && { ...p, clock })} />}
        {how.open && !shows && <HowBar view={how} onClose={closeHow} />}
        {build && (
          <div className={clsx((shows || how.open) && "!hidden", "grid shrink-0 items-start gap-2 border-t border-white/[0.07] bg-panel p-2 lg:gap-3 lg:px-3 lg:pb-1.5 lg:pt-3", motors ? "grid-cols-6 lg:grid-cols-[auto_minmax(0,1fr)_auto_auto]" : "grid-cols-3 lg:grid-cols-[auto_minmax(0,1fr)_auto]")} data-testid="sys-verbs">
            <RunButton run={run} pose={motion ? Math.min(pose, motion.max) : 0} still={build.run?.motion ? null : build.run?.reason ?? "Nothing in this machine turns."}
              onPaused={(v) => { if (motion) setPose(v); }} className={build.parts.length > 1 ? clsx(motors && "max-lg:col-span-2") : motors ? "max-lg:col-span-4" : "max-lg:col-span-2"} />
            <SayBar key={opened} build={build} say={said} locked={locked} canUndo={past.length > 0} phone={phone} className={clsx("max-lg:order-last", motors ? "max-lg:col-span-5" : "max-lg:col-span-3")} />
            {build.parts.length > 1 && <button onClick={openGuide} disabled={locked} data-testid="sys-guide" title="How to put it together, step by step"
              onPointerEnter={() => { void import("./BuildGuide"); if (!locked) guideOf(build.spec).catch(() => undefined); }}
              className={clsx("flex h-11 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-raised px-4 text-[14px] font-semibold text-slate-50 ring-1 ring-accent/60 hover:bg-accent/15 disabled:opacity-50", motors && "max-lg:col-span-2")}><Hammer size={16} aria-hidden className="text-accent" />Build it</button>}
            {motors && <DriveButton spec={build.spec} disabled={locked} onPlay={playProgram} className="max-lg:order-last max-sm:flex-col max-sm:gap-0 max-sm:px-0 max-sm:text-[11px] max-sm:leading-tight" />}
            {held && phone && <TableButton key={shown.current} machine={held} disabled={locked} narrow className={clsx("relative", motors && "col-span-2")} />}
            {loose && <LooseMotor id="sys-loose-drive" ask={loose.ask} className="col-span-full text-[12px] max-lg:order-last" />}
          </div>)}
        </div>

        {/* ---- right panel */}
        {/* on a phone a base that is being pointed about needs the floor more than the panel, and the steps of How it works the view */}
        <aside className={clsx("flex h-[40vh] w-full shrink-0 flex-col border-t border-white/[0.07] bg-panel max-lg:shrink short:h-[85dvh] short:shrink-0 lg:h-auto lg:w-[23rem] lg:border-l lg:border-t-0", demo ? "max-lg:min-h-[9rem]" : "max-lg:min-h-[12rem]", (!!shows?.clock.play.ground || how.open) && "max-lg:hidden")}>
          <div role="tablist" aria-label="About this machine" className="flex shrink-0 border-b border-white/[0.07] text-[13px]"
            onKeyDown={(e) => {   // arrow keys, Home and End move between the tabs; Tab leaves the strip from the active one
              const ids = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'));
              const at = ids.findIndex((b) => b === document.activeElement);
              const to = at < 0 ? -1 : e.key === "ArrowRight" ? (at + 1) % ids.length : e.key === "ArrowLeft" ? (at - 1 + ids.length) % ids.length
                : e.key === "Home" ? 0 : e.key === "End" ? ids.length - 1 : -1;
              if (to < 0) return;
              e.preventDefault(); ids[to].focus(); ids[to].click();
            }}>
            {([["part", sel ? "Part" : "Machine"], ["bom", "Parts"], ["checks", "Checks"]] as [Tab, string][]).map(([id, label]) => (
              <button key={id} role="tab" tabIndex={tab === id ? 0 : -1} aria-selected={tab === id} id={`sys-tab-btn-${id}`} aria-controls="sys-panel-body" onClick={() => openTab(id)} aria-current={tab === id || undefined} data-testid={`sys-tab-${id}`}
                className={clsx("flex-1 px-2 py-2.5 transition-colors", tab === id ? "border-b-2 border-accent text-slate-50" : "text-slate-400 hover:text-slate-200")}>
                {label}
              </button>
            ))}
          </div>
          <div ref={panel} role="tabpanel" id="sys-panel-body" aria-labelledby={`sys-tab-btn-${tab}`} className="min-h-0 flex-1 overflow-y-auto" data-testid="sys-panel">
            {exporting && (
              <div className="m-3 mb-0 flex items-start gap-2 rounded-lg bg-white/[0.03] p-2.5 text-[12px] text-slate-300 ring-1 ring-white/[0.08]" data-testid="sys-exporting">
                <span className="min-w-0 flex-1">Making the {exporting.what === "package" ? "build package" : `${exporting.fmt.toUpperCase()} file`}: {exporting.label}
                  <span className="mt-0.5 block text-slate-400">{exporting.what === "package" && exporting.strength
                    ? "A finite-element run for each made part comes first, then the files are written and every CAD file is read back before it is sent. This can take a few minutes."
                    : exporting.what === "package"
                    ? "Writing each part's CAD and print files, the drawings and the reports; every CAD file is read back before it is sent. Usually under a minute."
                    : "The file is written, then read back and compared with the model before it is sent."}</span>
                </span>
                <Elapsed />
                <button onClick={() => exporting.stop.abort()} className="text-accent underline-offset-2 hover:underline">Cancel</button>
              </div>
            )}
            {file && <FileCard file={file} spec={build?.spec ?? null} current={file.spec === specKey} onStrength={() => download("package", "zip", undefined, true)} />}
            {build && <SayCard build={build} was={past[past.length - 1]} say={said} showing={focus?.key ?? null} onShow={(key, label, parts) => toggleFocus({ key, label, parts })} />}
            {run.clock && runOpen && <RunPanel run={run} locked={locked} onApply={applyFix} className="m-3 mb-0" />}
            {pending && build && (
              <div role="status" className="m-3 mb-0 flex items-start gap-2 rounded-lg bg-white/[0.03] p-2.5 text-[12px] text-slate-300 ring-1 ring-white/[0.08]" data-testid="sys-pending">
                <Loader2 size={13} className="mt-0.5 shrink-0 animate-spin text-accent" />
                <span className="min-w-0 flex-1">
                  <span className="font-mono text-[11px] text-slate-100">{pending}</span>
                  <span className="mt-0.5 block text-slate-400">Rebuilding what this reaches, then running all {build.checks.length} checks. If the parts no longer fit together, nothing changes. Usually under 20 seconds.</span>
                </span>
                <Elapsed />
              </div>
            )}
            {outcome && !pending && <ChangeCard out={outcome} news={outcome.ok && outcome.edit && build ? <NewWarnings was={past[past.length - 1]} build={build} /> : null} parts={parts} reveal={phone} showing={focus?.key === "change"} where={names(outcome.parts)}
              onRecheck={unsure ? () => exclusive("Checking the saved machine", () => settle(unsure)) : undefined}
              onClose={() => { setOutcome(null); setFocus((f) => (f?.key === "change" ? null : f)); }}
              onShow={() => toggleFocus({ key: "change", label: "Where the refused change fails", parts: outcome.parts })} />}
            {link && build && <ShareCard url={link.url} copied={link.copied} name={build.spec.name} picture={picturing} onSave={savePicture} />}
            {left && (
              <div className="m-3 mb-0 rounded-lg bg-amber-500/[0.07] p-2.5 text-[12px] text-slate-300 ring-1 ring-amber-400/20" data-testid="sys-left">
                <span className="text-slate-100">{left.build.spec.name}</span>{left.changes ? ` with ${changesOf(left.changes)}` : ", which the model proposed,"} was not saved. It was set aside when {left.away ? "you left this page" : "this machine opened"}.
                <div className="mt-1.5 flex gap-4">
                  <button onClick={restore} disabled={locked} data-testid="sys-left-restore" className="text-accent underline-offset-2 hover:underline disabled:opacity-50">Go back to it</button>
                  <button onClick={() => setLeft(null)} data-testid="sys-left-drop" className="text-slate-400 underline-offset-2 hover:underline">Discard it</button>
                </div>
              </div>
            )}
            <div ref={body} data-testid="sys-tab-body">
            {build && spec && tab === "part" && !sel && (<>
              {!how.open && build.parts.length > 1 && <HowButton onOpen={openHow} disabled={locked || !!shows} onNear={() => { if (!locked) howOf(build.spec, proposal?.request ?? null).catch(() => undefined); }} />}
              {proposal && <ProposalCard r={proposal.r} request={proposal.request} recorded={proposal.recorded} edited={changes} ran={changes ? null : run.row} onClose={() => setProposal(null)}
                instead={proposal.instead} onInstead={(i) => pick(async () => ({ build: i.r.build!, proposal: { r: i.r, request: i.request } }))} />}
              <SayHistory build={build} past={past} say={said} locked={locked} />
              <MachineTab build={build} spec={spec} loose={loose} checks={run.clock && runOpen ? checks.filter((c) => c.id !== "motion") : checks} moved={run.clock && runOpen ? checks.find((c) => c.id === "motion") ?? null : null} busy={locked} asked={!!proposal} request={proposal?.request ?? null} onWarnFix={applyWarnFix} onChange={change} onChecks={() => openTab("checks")} onStopped={proposal || saved || sharedView ? undefined : openStopped} />
            </>)}
            {build && spec && tab === "part" && sel && (
              <PartTab key={sel.id} part={sel} ps={partSpec.get(sel.id)} build={build} templates={templates} library={library}
                busy={locked} exporting={exporting?.key ?? null} onChange={change} onDownload={download}
                request={proposal?.request ?? null} showing={focus?.key ?? null} onShow={(key, label, parts) => toggleFocus({ key, label, parts })}
                strength={strength[strengthKey(sel.id)]} onStrength={() => runStrength(sel.id)} fromList={fromList} onBack={() => setSelected(null)} />
            )}
            {build && tab === "checks" && <ChecksTab build={build} spec={build.spec as SysSpec} request={proposal?.request ?? null} locked={locked} onWarnFix={applyWarnFix} checks={checks} names={names} focus={focus?.key ?? null} onFocus={toggleFocus}
              onRun={build.run?.motion && !run.row ? () => run.start(motion ? Math.min(pose, motion.max) : 0) : undefined} running={!!run.clock && !run.error} />}
            {build && tab === "bom" && <PartsTab build={build} ground={spec?.ground ?? null} selected={selected} onPick={pickPart} onHover={setHovered} />}
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

/** A delivered file: what it was made from, and what FORGE read back from that kind of file. */
function FileCard({ file, spec, current, onStrength }: { file: FileJob & { v: SysVerification | null; error?: string }; spec: SysSpec | null; current: boolean; onStrength: () => void }) {
  const ok = !file.error && file.v?.ok;
  const st = (file.v as { strength?: PackageStrength | null } | null)?.strength;
  const rows = Object.values(st?.parts ?? {}), done = rows.filter((r) => r !== "unknown").length;
  const off = file.v?.volume_deviation;
  const offer = !!ok && file.what === "package" && !st && current;
  // before the run: which parts it will not check, and why, so the wait is no surprise (no solve runs for this)
  const [plan, setPlan] = useState<StrengthPlan | "failed" | null>(null);
  useEffect(() => {
    if (!offer || !spec) return;
    let live = true;
    systems.strengthPlan(spec).then((p) => live && setPlan(p), () => live && setPlan("failed"));
    return () => { live = false; };
  }, [offer, spec]);
  const will = plan && plan !== "failed" ? plan.parts.filter((p) => !p.why_not) : [];
  const wont = plan && plan !== "failed" ? plan.parts.filter((p) => p.why_not) : [];
  const word: Record<string, string> = { pass: "Pass", warn: "Warning", fail: "Fail", unknown: "Not checked" };
  return (
    <div className={clsx("m-3 mb-0 rounded-lg p-2.5 text-[12px] ring-1", ok ? "bg-white/[0.03] text-slate-300 ring-white/[0.08]" : "bg-red-500/10 text-red-200 ring-red-500/25")} data-testid="sys-file">
      <div className="font-medium text-slate-100">{file.label}</div>
      {file.error ?? (!file.v?.ok ? "The file was not verified."
        : file.what === "package" ? "Build package delivered: CAD and print files, drawings, parts list, assembly steps and the report of every check. FORGE read every CAD file in it back before sending, and the zip itself."
        : file.fmt === "stl" ? `File delivered. FORGE read the mesh back before sending: it is watertight${typeof off === "number" ? `, and its volume is within ${(Math.ceil(off * 1e4) / 100).toFixed(2)} % of the model's` : ""}.`
        : "File delivered. FORGE read it back before sending: it holds the same solids and volume as the model.")}
      {!current && <p className="mt-1.5 text-amber-200" data-testid="sys-file-old">Made from an earlier model, not from the one on screen now.</p>}
      {ok && file.what === "package" && (st
        ? <>
            <p className="mt-1.5 text-slate-400" data-testid="sys-file-strength">Its validation report includes strength checks: {done} part{done === 1 ? "" : "s"} analysed, {rows.length - done} not checked (each with the reason).</p>
            {st.results && (
              <ul className="mt-1.5 space-y-1" data-testid="sys-file-strength-rows">
                {Object.entries(st.results).map(([id, r]) => (
                  <li key={id} data-testid={`sys-file-strength-row-${id}`} className="leading-snug">
                    <span className="text-slate-100">{r.label}</span>{" "}
                    <span className={r.status === "pass" ? "font-semibold text-emerald-300" : r.status === "warn" ? "font-semibold text-amber-300"
                      : r.status === "fail" ? "font-semibold text-red-300" : "font-semibold text-slate-300"}>{word[r.status] ?? r.status}</span>
                    {r.status !== "unknown" && r.safety_factor !== null
                      ? <span className="text-slate-400"> · safety factor {+r.safety_factor.toPrecision(3)} against {+r.target_sf.toPrecision(3)} asked</span>
                      : <span className="text-slate-400"> · {r.why ?? "no reason was given"}</span>}
                  </li>))}
              </ul>)}
          </>
        : <div className="mt-1.5 text-slate-400">
            <p className="text-slate-200" data-testid="sys-file-nostrength">Strength was not checked.</p>
            {offer && (plan === "failed"
              ? <p className="mt-1" data-testid="sys-strength-plan">Which parts can be checked is only known when it runs; any that cannot is listed as not checked, never as a pass.</p>
              : plan && (
                <div className="mt-1" data-testid="sys-strength-plan">
                  <p data-testid="sys-strength-plan-note">{will.length
                    ? `${will.length} part${will.length === 1 ? "" : "s"} can be checked in the ${plan.budget_s.toFixed(0)} s the package allows (${will.map((p) => p.label).join(", ")}), and any not finished is listed as not checked, never as a pass.`
                    : "FORGE has no way to check the strength of any of these parts, so none of them counts as passing."}</p>
                  {wont.length > 0 && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/60">
                        {wont.length === 1 ? "1 part is left out: why" : `${wont.length} parts are left out: why`}</summary>
                      <ul className="mt-1 list-disc space-y-0.5 pl-4" data-testid="sys-strength-plan-wont">
                        {wont.map((p) => <li key={p.part} data-testid={`sys-strength-plan-wont-${p.part}`}><span className="text-slate-200">{p.label}</span>: {p.why_not}</li>)}
                      </ul>
                    </details>)}
                </div>))}
            {current && !(plan && plan !== "failed" && !will.length) && <p className="mt-1"><button onClick={onStrength} data-testid="sys-package-strength" className="text-accent underline-offset-2 hover:underline">
              Build it again with strength checks</button> (a finite-element run per part; up to a few minutes).</p>}
          </div>)}
    </div>
  );
}

const H = ({ children }: { children: React.ReactNode }) =>
  <h3 className="mb-1 mt-4 text-[11px] font-semibold uppercase tracking-wide text-slate-500">{children}</h3>;

function MachineTab({ build, spec, loose, checks, moved, busy, asked, request, onWarnFix, onChange, onChecks, onStopped }: {
  build: SysBuild; spec: SysSpec; /** A motor nothing holds (lib/loose.ts). */ loose: { ask: string | null } | null; checks: SysCheck[]; /** The run's own check, shown by the run while it is open and left out of `checks`. */ moved?: SysCheck | null; busy: boolean; /** It was made for a request, which stands above. */ asked: boolean;
  request: string | null; onWarnFix: (c: SysWarnChoice) => void;
  onChange: (e: SysEdit, label: string) => void; onChecks: () => void; onStopped?: () => void;
}) {
  const cg = build.mass.center_of_gravity;
  const rank: Record<SysStatus, number> = { fail: 0, warn: 1, unknown: 2, pass: 3 };
  const open = checks.filter((c) => c.status !== "pass").sort((a, b) => rank[a.status] - rank[b.status]), good = checks.length - open.length;
  return (
    <div className="p-3 text-[13px]">
      <section aria-labelledby="sys-found" data-testid="sys-found">
        <h3 id="sys-found" className="text-[14px] font-semibold text-slate-50">{open.length || loose ? "What to look at before you build it" : moved && moved.status !== "pass" ? "The other checks pass" : "Every check passes"}</h3>
        {loose && <LooseMotor id="sys-loose" ask={loose.ask} className="mt-2" />}
        {open.length > 0 && (
          <ul className="mt-2 space-y-2">
            {open.map((c) => (
              <li key={c.id} className="flex items-start gap-2.5 leading-snug">
                <span className="mt-1"><StatusDot status={c.status} /></span>
                <span className="min-w-0"><span className="block font-medium text-slate-100" title={c.title}>{checkName(c)}</span><span className="text-slate-300">{checkSentence(c) ?? c.plain ?? c.detail}</span>
                  {c.status === "warn" && <WarnFix check={c} spec={spec} request={request} locked={busy} onApply={onWarnFix} />}</span>
              </li>))}
          </ul>)}
        <button onClick={onChecks} className="hit-44v mt-2 inline-flex items-center gap-1 text-accent-soft hover:text-slate-50">{open.length ? `The other ${good} pass: see all ${checks.length}` : checks.length === 1 ? "See it" : `See all ${checks.length}`}<ArrowRight size={13} aria-hidden /></button>
      </section>
      {spec.duty && (
        <section className="mt-4 border-t border-white/[0.07] pt-3">
          <h3 className="text-[14px] font-semibold text-slate-50">What it has to do</h3>
          <p className="mb-1 text-[12px] text-slate-400">Change a number and it is checked again.</p>
          <DutyEditor duty={spec.duty} disabled={busy} onChange={onChange} />
        </section>
      )}
      <p className="mt-4 border-t border-white/[0.07] pt-3 leading-snug text-slate-300">Click any part of the machine to see its sizes and change them. What belongs to it follows.</p>
      {onStopped && (
        <button onClick={onStopped} disabled={busy} data-testid="sys-open-stopped"
          className="group mt-3 flex w-full items-start gap-2.5 rounded-lg bg-accent/10 p-3 text-left ring-1 ring-accent/40 transition-colors hover:bg-accent/15 disabled:opacity-60">
          <Play size={14} fill="currentColor" aria-hidden className="mt-0.5 shrink-0 text-accent" />
          <span><span className="block font-semibold text-slate-50">See a machine stop on its own screw</span>
            <span className="mt-0.5 block text-[12px] leading-snug text-slate-300">An AI model designed it on {dayOf("2026-12-08")}, and it passed every check standing still.</span></span>
        </button>)}
      <details className="mt-4 border-t border-white/[0.07] pt-3" data-testid="sys-details">
        <summary className="cursor-pointer text-slate-300 hover:text-slate-50">Size, weight and the rules between its parts</summary>
        <H>Measured on the model</H>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px] tabular-nums">
          <dt className="text-slate-400">Size</dt><dd className="text-right">{build.bbox.size.map((v) => fmtVal(v)).join(" × ")} mm</dd>
          <dt className="text-slate-400">{build.mass.without_mass.length ? "Mass without " + build.mass.without_mass.map((id) => build.parts.find((p) => p.id === id)?.label ?? id).join(", ") : "Mass"}</dt><dd className="text-right">{build.mass.made_g.toFixed(1)} g</dd>
          {cg && <><dt className="text-slate-400">Centre of gravity</dt><dd className="text-right">{cg.map((v) => (Math.abs(v) < 0.05 ? 0 : v).toFixed(1)).join(", ")} mm</dd></>}
          <dt className="text-slate-400">Fixed part</dt><dd className="text-right">{build.parts.find((p) => p.id === spec.ground)?.label ?? spec.ground}</dd>
        </dl>
        <p className="mt-1 text-[11px] leading-snug text-slate-400">{build.mass.note}</p>
        <H>Rules between parts · {spec.links.length}</H>
        <ul className="space-y-1.5" data-testid="sys-links">
          {spec.links.map((l) => (
            <li key={l.set} className="rounded-md bg-white/[0.03] px-2 py-1.5 ring-1 ring-white/[0.06]">
              <div className="break-words font-mono text-[12px] text-slate-200">{l.set} <span className="text-slate-400">=</span> {l.to}</div>
              {l.why && <div className="text-[11px] leading-snug text-slate-400">{l.why}</div>}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] leading-snug text-slate-400">
          A change that leaves the parts not fitting together is refused. One that only asks more of them than they can do is made, and the check that fails says so.
        </p>
      </details>
      <p className="mt-3 text-[11px] leading-snug text-slate-400">
        {asked ? "Apart from that proposal, everything" : "Everything"} here is built, measured and checked by ordinary code. AI is used only with your own key: for a machine you describe, or a change that code can&apos;t read.
      </p>
    </div>
  );
}

/** The colours a printed part comes in, one to go back to its material's own. */
function Swatches({ current, disabled, label, onPick }: { current: string | null; disabled: boolean; label: string; onPick: (c: string | null) => void }) {
  const chip = "grid size-7 place-items-center rounded-full ring-1 transition-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft disabled:opacity-40";
  return (
    <>
      <H>Colour</H>
      <div role="group" aria-label={`Colour of ${label}`} data-testid="sys-swatches" className="flex flex-wrap items-center gap-2">
        {PAINTS.map((c) => (
          <button key={c.id} type="button" disabled={disabled} aria-pressed={current === c.id} aria-label={c.name} title={c.name} data-testid={`sys-swatch-${c.id}`}
            onClick={() => onPick(current === c.id ? null : c.id)} style={{ backgroundColor: c.hex }}
            className={clsx(chip, current === c.id ? "ring-2 ring-accent-soft ring-offset-2 ring-offset-ground" : "ring-white/20 hover:ring-white/50")} />
        ))}
        <button type="button" disabled={disabled || !current} aria-label="Default colour" title="Default colour" data-testid="sys-swatch-default" onClick={() => onPick(null)}
          className="rounded-md px-2 py-1 text-[12px] text-slate-300 ring-1 ring-white/10 hover:bg-white/[0.05] disabled:opacity-40">Default</button>
      </div>
      <p className="mt-1 text-[11px] leading-snug text-slate-500">The filament it is printed in. It changes nothing that is measured or checked.</p>
    </>
  );
}

/** What a joint does to one part it touches. */
function jointText(j: SysJoint, part: string) {
  if (j.kind === "bolt") return <>{j.screw}{j.engagement_mm != null && <> · {fmtVal(j.engagement_mm)} mm of thread ({fmtVal(j.engagement_d)} × d, minimum {fmtVal(j.minimum_d)})</>}</>;
  const cut = j.through?.find((t) => t.part === part) ?? j.through?.[0];
  if (cut?.lip_mm == null) return "opening cut for a shaft or boss";
  return `blind seat Ø${fmtVal(j.opening_mm)} mm, ${fmtVal(cut.to_mm - cut.from_mm)} mm deep; ${fmtVal(cut.lip_mm)} mm lip behind it${cut.lip_opening_mm ? ` with a Ø${fmtVal(cut.lip_opening_mm)} mm hole` : ""}`;
}

function PartTab({ part, ps, build, templates, library, busy, exporting, onChange, onDownload, request, showing, onShow, strength, onStrength, fromList, onBack }: {
  part: SysPart; ps: SysPartSpec | undefined; build: SysBuild; templates: TemplateDef[]; library: LibraryItem[]; busy: boolean;
  exporting: string | null; onChange: (e: SysEdit, label: string) => void;
  onDownload: (what: What, fmt: Fmt, part?: string) => void;
  /** What the machine was asked to be, and what "Why this size?" lights up. */
  request: string | null; showing: string | null; onShow: (key: string, label: string, parts: string[]) => void; strength: StrengthRun | undefined; onStrength: () => void;
  fromList: React.RefObject<boolean>; onBack: () => void;
}) {
  const head = useRef<HTMLSpanElement>(null);
  useEffect(() => { if (fromList.current) head.current?.focus({ preventScroll: true }); fromList.current = false; }, [fromList]);
  const item = ps?.hardware ? library.find((i) => i.id === ps.hardware) : undefined;
  const tpl = ps?.template ? templates.find((t) => t.id === ps.template) : undefined;
  // every value is listed here, whatever the Custom part's base shape: a link or a feature expression of the system
  // may read one the part's own geometry ignores (single parts have neither, and filter them: Parameters.tsx)
  const defs = item ? item.options : tpl?.params ?? [];
  const same = item ? library.filter((i) => i.category === item.category) : [];
  const mates = build.mates.filter((m) => m.a.split(".")[0] === part.id || m.b.split(".")[0] === part.id);
  const joints = build.joints.filter((j) => [j.at.split(".")[0], j.into, j.press_on, ...(j.stack ?? []).map((t) => t.part), ...(j.through ?? []).map((t) => t.part)].includes(part.id));
  const screw = isScrew(part.id);
  const groupsOf = [...new Set(defs.map((d) => d.group))];
  const mass = build.mass.parts.find((m) => m.id === part.id)?.mass_g;
  return (
    <div className="p-3 text-[13px]" data-testid="sys-part-panel">
      <button onClick={onBack} data-testid="sys-whole" className="hit-44v mb-2 inline-flex items-center gap-1.5 text-accent-soft hover:text-slate-50"><ArrowLeft size={14} aria-hidden />The whole machine</button>
      <div className="flex items-baseline gap-2">
        <span ref={head} tabIndex={-1} role="heading" aria-level={2} data-testid="sys-part-head" className="text-[15px] font-semibold text-slate-50 outline-none">{part.label}</span>
        <span className="font-mono text-[11px] text-slate-500">{part.id}</span>
      </div>
      <div className="mt-0.5 text-[12px] text-slate-400">
        {part.kind === "made" && !part.bought ? <>Made part · {part.material?.toUpperCase()}{mass != null && <> · {mass.toFixed(1)} g</>}</>
          : <>Purchased{mass != null && !screw && (part.bought ? <> · {mass.toFixed(1)} g (from its modelled solid)</> : <> · {mass.toFixed(0)} g (datasheet)</>)}</>}
        {tpl && <> · {tpl.name}</>}
      </div>
      {part.bought_dropped && part.bought_dropped.length > 0 && <p className="mt-2 rounded-md bg-amber-500/10 px-2 py-1.5 text-[12px] leading-snug text-amber-200 ring-1 ring-amber-500/20" data-testid="sys-bought-dropped">Not the cited bought part any more ({part.bought_dropped.join("; ")}): FORGE lists it as made.</p>}
      {part.source && <p className="mt-2 rounded-md bg-white/[0.03] px-2 py-1.5 text-[12px] leading-snug text-slate-300 ring-1 ring-white/[0.06]" data-testid="sys-source">Dimensions from: {part.source}</p>}
      {screw && <p className="mt-2 text-[12px] leading-snug text-slate-400">FORGE picked this screw&apos;s length from the measured material under its head; it changes when the parts it joins change.</p>}

      <WhySize part={part.id} spec={build.spec} request={request} showing={showing} onShow={onShow} />

      {item && same.length > 1 && (
        <>
          <H>Model</H>
          <select value={item.id} disabled={busy} aria-label="Model" onChange={(e) => onChange({ part: part.id, hardware: e.target.value }, `${part.id}: ${e.target.value}`)}
            className="w-full rounded-md bg-ground px-1.5 py-1 text-[13px] text-slate-100 ring-1 ring-white/[0.08]">
            {same.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
        </>
      )}
      {item && (
        <>
          <H>Fixed by its source</H>
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-[12px]">
            {Object.entries(item.props).map(([k, v]) => (
              <div key={k} className="contents"><dt className="text-slate-400">{k.replace(/_/g, " ")}</dt><dd className="text-right font-mono text-slate-200">{fmtVal(v)}</dd></div>
            ))}
          </dl>
          {item.note && <p className="mt-1 text-[11px] leading-snug text-slate-500">{item.note}</p>}
        </>
      )}

      {groupsOf.map((g) => (
        <div key={g}>
          <H>{g || "Values"}</H>
          {defs.filter((d) => d.group === g).map((d) => {
            const dr = build.driven[`${part.id}.${d.name}`];
            const value = dr ? dr.value : ps?.params?.[d.name] ?? d.default;
            return <Field key={d.name} def={d} value={value} driven={dr} disabled={busy}
              onCommit={(v) => onChange({ part: part.id, param: d.name, value: v }, `${part.id}.${d.name}: ${fmtVal(v)}`)} />;
          })}
        </div>
      ))}

      {part.kind === "made" && !part.bought && isPrinted(part.material) && <Swatches current={ps?.color ?? null} disabled={busy} label={part.label}
        onPick={(c) => onChange({ part: part.id, color: c ?? "default" }, `${part.id}: ${c ?? "default colour"}`)} />}

      {part.kind === "made" && (
        <>
          <H>Files for this part</H>
          <div className="flex gap-2">
            {(["stl", "step"] as const).map((f) => (
              <button key={f} disabled={!!exporting || busy} onClick={() => onDownload("part", f, part.id)} data-testid={`sys-part-${f}`}
                className="flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[12px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05] disabled:opacity-40">
                {exporting === `part-${f}-${part.id}` ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}{f.toUpperCase()}
              </button>
            ))}
          </div>
          <p className="mt-1 text-[11px] leading-snug text-slate-500">With the holes its screws and shafts need, in the part&apos;s own coordinates, not at its place in the machine.</p>
          <H>Strength</H>
          <PartStrength run={strength} onRun={onStrength} part={part.label} material={part.material} duty={build.spec.duty?.kind ?? null} />
        </>
      )}

      {mates.length > 0 && (
        <>
          <H>How it is placed · {mates.length}</H>
          <ul className="space-y-1">
            {mates.map((m, i) => (
              <li key={i} className="flex items-start gap-2 text-[12px] leading-snug">
                <span className="mt-1"><StatusDot status={m.ok ? "pass" : "fail"} /></span>
                <span><span className="text-slate-200">{m.title || `${m.a} on ${m.b}`}</span><span className="block text-slate-500">{m.detail}</span></span>
              </li>
            ))}
          </ul>
        </>
      )}
      {joints.length > 0 && (
        <>
          <H>Screws and openings · {joints.length}</H>
          <ul className="space-y-1">
            {joints.map((j, i) => (
              <li key={i} className="flex items-start gap-2 text-[12px] leading-snug">
                <span className="mt-1"><StatusDot status={j.ok === false ? "fail" : j.meets_minimum === false ? "warn" : "pass"} /></span>
                <span>
                  <span className="text-slate-200">{j.title}</span>
                  <span className="block text-slate-500">
                    {jointText(j, part.id)}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function ChecksTab({ build, spec, request, locked, onWarnFix, checks, names, focus, onFocus, onRun, running }: {
  build: SysBuild; spec: SysSpec; request: string | null; locked: boolean; onWarnFix: (c: SysWarnChoice) => void; checks: SysCheck[]; names: (ids: string[]) => string; focus: string | null; onFocus: (f: Focus) => void;
  /** Set while the machine can run and no run has answered yet. */
  onRun?: () => void; running: boolean;
}) {
  const here = new Set(build.parts.map((p) => p.id));
  return (
    <div className="space-y-2 p-3" data-testid="sys-checks">
      {onRun && (
        <div className="rounded-lg border border-dashed border-white/20 p-3" data-testid="sys-check-not-run">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 shrink-0 rounded-full ring-1 ring-slate-500" />
            <span className="text-[13px] font-medium text-slate-100">Interference in motion</span>
            <span className="ml-auto text-[11px] text-slate-300">{running ? "Running" : "Not run yet"}</span>
          </div>
          <p className="mt-1 text-[12px] leading-snug text-slate-400">
            {running ? "FORGE is stepping the solids through the machine's motion." : "The checks below are of the machine standing still. "}
            {!running && <button onClick={onRun} className="text-accent underline-offset-2 hover:underline">Run it</button>}{!running && " to see whether its parts meet on the way."}
          </p>
        </div>)}
      {checks.map((c) => {
        // a check whose own data names parts can show them; one that passes names none
        const parts = (c.parts ?? []).filter((id) => here.has(id));
        const key = `check:${c.id}`, on = focus === key;
        const show = parts.length ? () => onFocus({ key, label: checkName(c), parts }) : undefined;
        return (
        <div key={c.id}>
        <div data-testid={`sys-check-${c.id}`}
          {...(show && { role: "button", tabIndex: 0, "aria-pressed": on, onClick: show,
                         onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); show(); } } })}
          className={clsx("rounded-lg p-3 ring-1", on ? "bg-accent/10 ring-accent/50" : "bg-white/[0.03] ring-white/[0.07]",
            show && "cursor-pointer transition-colors hover:bg-white/[0.05] focus-visible:outline-none focus-visible:ring-accent/60")}>
          <div className="flex items-center gap-2">
            <StatusDot status={c.status} />
            <span className="text-[13px] font-medium text-slate-100" title={c.title}>{checkName(c)}</span>
            <span className="ml-auto text-[11px] text-slate-300" aria-hidden>{STATUS_WORD[c.status]}</span>
            <span className="rounded px-1.5 py-0.5 text-[11px] text-slate-400 ring-1 ring-white/10" title={BASIS_NOTE[c.basis]}>{c.basis}</span>
          </div>
          <CheckText c={c} />
          {show && (
            <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-accent" data-testid={`sys-check-where-${c.id}`}>
              <Crosshair size={12} />{on ? `Shown in the view (${parts.length} part${parts.length === 1 ? "" : "s"}); click again to clear`
                : `Show where: ${parts.length} part${parts.length === 1 ? "" : "s"}`}
            </p>
          )}
          {on && <p className="mt-1 text-[11px] leading-snug text-slate-300" data-testid={`sys-check-names-${c.id}`}>{names(parts)}</p>}
        </div>
        {c.status === "warn" && <div className="px-3 pb-1"><WarnFix check={c} spec={spec} request={request} locked={locked} onApply={onWarnFix} /></div>}
        </div>
        );
      })}
      <div className="rounded-lg p-3 text-[12px] leading-snug text-slate-400 ring-1 ring-white/10">
        <div className="mb-1 font-medium text-slate-300">Not checked by FORGE</div>
        Strength of the assembled parts under load, fatigue and wear, a motor&apos;s torque while it turns (unless its
        check above quotes the maker&apos;s torque curve), and the tolerances of your printer. This design has not been built or tested physically.
      </div>
    </div>
  );
}

/** Every part once: what to make, what to buy, and the screws FORGE chose. Equal parts share a row, and each keeps a button of its own. */
function PartsTab({ build, ground, selected, onPick, onHover }: {
  build: SysBuild; ground: string | null; selected: string | null; onPick: (id: string) => void; onHover: (id: string | null) => void;
}) {
  const label = (id: string) => build.parts.find((p) => p.id === id)?.label ?? id;
  const groups = [
    { title: "To make", rows: build.bom.filter((r) => r.process !== "Purchased") },
    { title: "To buy", rows: build.bom.filter((r) => r.process === "Purchased" && !isScrew(r.ids[0])) },
    { title: "Screws, chosen by FORGE", rows: build.bom.filter((r) => r.process === "Purchased" && isScrew(r.ids[0])) },
  ].filter((g) => g.rows.length);
  const on = (id: string) => ({ onClick: () => onPick(id), onMouseEnter: () => onHover(id), onMouseLeave: () => onHover(null), "data-testid": `sys-part-${id}`, "aria-current": id === selected || undefined });
  return (
    <div className="p-3 text-[13px]" data-testid="sys-bom">
      <div data-testid="sys-parts">
        {groups.map((g) => (
          <section key={g.title} className="mb-4">
            <h3 className="mb-1 text-[12px] font-semibold text-slate-400">{g.title} · {g.rows.reduce((n, r) => n + r.qty, 0)}</h3>
            <ul>
              {g.rows.map((r) => {
                // a template's own purchase (r.of) is named by its row and picks the part it goes with
                const screws = isScrew(r.ids[0]), own = r.of !== undefined, many = r.ids.length > 1 && !screws && !own, has = !!selected && r.ids.includes(selected);
                const name = screws || own ? r.part : build.parts.find((p) => p.id === r.ids[0])?.label ?? r.part;
                return (
                  <li key={r.item} className={clsx("border-t border-white/[0.06] py-2", has && "bg-accent/10")}>
                    <div className="flex items-baseline gap-2">
                      {many ? <span className="min-w-0 flex-1 font-medium text-slate-100">{r.part}</span>
                        : <button {...on(r.of ?? r.ids[0])} data-testid={`sys-part-${r.ids[0]}`} className="hit-44v min-w-0 flex-1 text-left font-medium text-slate-100 hover:text-accent-soft">{name}</button>}
                      {r.qty > 1 && <span className="shrink-0 tabular-nums text-slate-200">× {r.qty}</span>}
                      <span className="w-16 shrink-0 text-right tabular-nums text-slate-400">{r.mass_g != null ? `${r.mass_g.toFixed(1)} g` : ""}</span>
                    </div>
                    {many && <div className="mt-1 flex flex-wrap gap-1.5">{r.ids.map((id) => (
                      <button key={id} {...on(id)} className="hit-44v rounded-md px-2 py-0.5 text-[12px] text-slate-200 ring-1 ring-white/15 hover:bg-white/[0.06]">{label(id)}</button>))}</div>}
                    {!r.source ? <p className="mt-0.5 text-[12px] text-slate-400">{r.process} · {r.material}{r.color && `, ${r.color}`}{r.ids[0] === ground && " · stands still"}</p>
                      : <details className="mt-0.5 text-[12px] leading-snug text-slate-400"><summary className="cursor-pointer hover:text-slate-200">{!many && !screws && r.part !== name ? `${r.part}: where its sizes come from` : "Where its sizes come from"}</summary>{r.source}</details>}
                    {own && <p className="mt-0.5 text-[12px] text-slate-400" data-testid="sys-bom-of">For {label(r.of!)}</p>}
                  </li>);
              })}
            </ul>
          </section>))}
      </div>
      <p className="text-[11px] leading-snug text-slate-400">Weights are for one. No prices: FORGE has no price source it can stand behind.</p>
    </div>
  );
}
