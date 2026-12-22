"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { activeAi } from "@/lib/llm";
import { useEffect, useLayoutEffect, useRef } from "react";
import { AlertTriangle, Boxes, ChevronDown, CircleHelp, FileUp, KeyRound, Loader2, PlayCircle, X } from "lucide-react";
import { useState } from "react";
import clsx from "clsx";
import { useForge, type RightTab } from "@/lib/store";
import SiteNav from "./SiteNav";
import Sidebar from "./Sidebar";
import ApiKeySettings from "./ApiKeySettings";
import SketchCard from "./SketchCard";
import Toolbar from "./Toolbar";
import TourCaption from "./TourCaption";
import { LS_KEY, lsGet, reducedMotion } from "@/lib/store/util";
import { SHORT_STEPS } from "@/lib/store/tour";
import ViewNote from "./ViewNote";
import ViewportHud from "./ViewportHud";
import ComparePanel from "./ComparePanel";
import EverydayList from "./EverydayList";
import Assistant, { Elapsed, PromptBox } from "./Assistant";
import Parameters from "./Parameters";
import { AnalysisPanel, FeatureTree, ManufacturePanel } from "./Panels";
import { TemplateIcon } from "./TemplateIcon";
import { FeaLegend } from "./Simulate";
import RequirementsPanel, { ReqBadge, useRequirementsCheck } from "./Requirements";
import { GenLegend, StructuralTab } from "./Generative";
import { panelProps, tabKeys, tabProps } from "@/lib/tabs";
import { partWaiting, takePart } from "@/lib/handoff";
import { START_TILES, TILE_H, TILE_W } from "@/lib/startTiles";

/** "a", "a and b", "a, b and c" (falsy entries left out). */
const listed = (xs: (string | false)[]) => {
  const v = xs.filter(Boolean) as string[];
  return v.length > 1 ? `${v.slice(0, -1).join(", ")} and ${v[v.length - 1]}` : v[0] ?? "";
};

/** Screw sizes the STEP-import API takes (ISO 273 clearance holes). */
const SCREWS = ["m2", "m2.5", "m3", "m4", "m5", "m6", "m8", "m10", "m12"];

/** Import someone else's part as STEP: FORGE lists the holes it found and designs a plate that
 *  bolts onto the chosen bolt pattern, checked against the imported solid. */
function StepImportCard() {
  const { imp, importStep, setImport, buildAdapter, busy } = useForge();
  const r = imp.result;
  const a = r?.adapter;
  // the sample is docs/demo/nema17-motor.step, served from public/samples: FORGE's own motor model exported as STEP
  const trySample = async () => {
    // the import is claimed at once: both controls wait while the sample downloads, so a file chosen meanwhile
    // cannot be overwritten by it
    setImport({ busy: true, error: null });
    try {
      const res = await fetch("/samples/nema17-motor.step");
      if (!res.ok) throw new Error(`The sample file could not be loaded (HTTP ${res.status}).`);
      await importStep(new File([await res.blob()], "nema17-motor.step", { type: "model/step" }));
    } catch (e) {
      setImport({ busy: false, result: null, file: null, error: e instanceof Error ? e.message : String(e) });
    }
  };
  return (
    <div className={clsx("min-w-0 max-w-full", (r || imp.error) && "basis-full")} data-testid="step-import">
      <label className={clsx("flex w-fit max-w-full cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-[14px] font-medium text-slate-200 ring-1 ring-white/10 transition-colors focus-within:ring-2 focus-within:ring-accent-soft hover:bg-white/[0.06]",
        (imp.busy || !!busy) && "pointer-events-none opacity-40")}>
        {imp.busy ? <Loader2 size={15} className="shrink-0 animate-spin" /> : <FileUp size={15} className="shrink-0 text-accent-soft" />}
        {imp.busy ? "Reading the file and looking for its holes. It can take a minute or two…" : "Import a STEP part and design a plate that bolts to it"}
        <input type="file" accept=".step,.stp,.STEP,.STP" className="sr-only" data-testid="step-file" disabled={imp.busy || !!busy}
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) importStep(f); }} />
      </label>
      {!r && (
        <button type="button" disabled={imp.busy || !!busy} onClick={trySample} data-testid="step-sample"
          title="A STEP file FORGE exported from its own NEMA 17 motor model, not a manufacturer's file"
          className="mt-1 px-1 text-left text-[12px] text-accent underline-offset-2 hover:underline disabled:opacity-40">
          No STEP file at hand? Try it with a sample NEMA 17 motor<span className="text-slate-500"> (FORGE&apos;s own motor model, exported as STEP)</span>
        </button>
      )}
      {imp.error && <div role="alert" className="mt-2 rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20" data-testid="step-error">{imp.error}</div>}
      {r && (
        <div className="mt-2 rounded-lg bg-white/[0.03] p-3 text-[13px] text-slate-300 ring-1 ring-white/[0.08]" data-testid="step-result">
          {/* a long file name wraps anywhere, so Dismiss stays on screen; on a phone the size goes on a line of its own */}
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="min-w-0 font-medium text-slate-100 [overflow-wrap:anywhere] max-sm:flex-1">{r.file.name}</span>
            <span className="font-mono text-[11px] text-slate-500 max-sm:order-last max-sm:basis-full">{r.part.bbox.size.map((v) => v.toFixed(1)).join(" × ")} mm · {r.part.faces} faces</span>
            <button onClick={() => setImport({ result: null, file: null, error: null })} className="hit ml-auto shrink-0 text-slate-500 hover:text-slate-200" aria-label="Dismiss the import"><X size={13} /></button>
          </div>
          <div className="mt-1 text-[12px] text-slate-400">
            Found {listed([
              `${r.part.holes.length} round hole${r.part.holes.length === 1 ? "" : "s"}`,
              r.part.bosses.length > 0 && `${r.part.bosses.length} round boss${r.part.bosses.length === 1 ? "" : "es"}`,
              (r.part.recesses?.length ?? 0) > 0 &&
                `${r.part.recesses!.length} ring-shaped recess${r.part.recesses!.length === 1 ? "" : "es"} around a hub`,
            ])}
            {r.file.solids > 1 && <> in the largest of {r.file.solids} solid bodies</>}.
          </div>
          {r.part.patterns.length > 0 ? (
            <div className="mt-2 space-y-1">
              {r.part.patterns.map((p, i) => (
                <label key={i} className={clsx("flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 ring-1", i === (a?.pattern ?? imp.pattern) ? "bg-white/[0.06] ring-white/15" : "ring-transparent hover:bg-white/[0.03]")}>
                  <input type="radio" name="step-pattern" checked={i === (a?.pattern ?? imp.pattern)} disabled={imp.busy}
                    onChange={() => { setImport({ pattern: i }); importStep(); }} />
                  <span>{p.description}</span>
                  <span className="ml-auto font-mono text-[11px] text-slate-500">{p.through ? "through" : `blind ${p.depth.toPrecision(3)} mm`}</span>
                </label>
              ))}
            </div>
          ) : <div className="mt-2 text-[12px] text-amber-200/90">{r.no_adapter_reason}</div>}
          {a && (
            <>
              <ul className="mt-2 space-y-1 text-[12px] leading-snug text-slate-400">
                {a.notes.map((n) => <li key={n} className="flex gap-1.5"><span className="text-slate-600">•</span>{n}</li>)}
              </ul>
              <div className={clsx("mt-2 rounded-md px-2 py-1.5 text-[12px] ring-1", a.checks.ok ? "bg-emerald-500/[0.07] text-emerald-200 ring-emerald-500/20" : "bg-red-500/10 text-red-200 ring-red-500/20")} data-testid="step-checks">
                {a.checks.ok
                  ? <>Plate {a.plate.length} × {a.plate.width} × {a.plate.thickness} mm, measured against the imported solid: no overlap, seated on the face, all {a.checks.holes_checked} holes in line.</>
                  : <>The plate does not fit: {a.checks.overlap_mm3.toFixed(2)} mm³ of overlap, largest hole offset {a.checks.worst_axis_offset_mm.toFixed(4)} mm.</>}
              </div>
              <div className="mt-2 flex items-center gap-2">
                <label className="text-[12px] text-slate-500">Screw
                  <select value={imp.screw} disabled={imp.busy} aria-label="Screw size" data-testid="step-screw"
                    onChange={(e) => { setImport({ screw: e.target.value }); importStep(); }}
                    className="ml-1.5 rounded-md bg-white/[0.04] px-1 py-1 font-mono text-[13px] text-slate-100 ring-1 ring-white/10">
                    <option value="">as detected</option>
                    {SCREWS.map((m) => <option key={m} value={m}>{m.toUpperCase()}</option>)}
                  </select>
                </label>
                <label className="text-[12px] text-slate-500">Plate thickness (mm)
                  <input type="number" min={1} max={50} step={0.5} value={imp.thickness} disabled={imp.busy} aria-label="Plate thickness"
                    onChange={(e) => setImport({ thickness: Number(e.target.value) })} onBlur={() => imp.thickness !== a.plate.thickness && importStep()}
                    onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                    className="ml-1.5 w-16 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[13px] text-slate-100 ring-1 ring-white/10" />
                </label>
                <button disabled={imp.busy || !!busy || !a.checks.ok} onClick={buildAdapter} data-testid="step-build"
                  className="ml-auto rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">
                  Build the plate
                </button>
              </div>
            </>
          )}
          <p className="mt-2 text-[11px] leading-snug text-slate-500">
            Geometry recognition by the CAD kernel, not AI: round holes of one size on one axis that open onto the same flat face.
            The file is read in memory and not stored.
          </p>
        </div>
      )}
    </div>
  );
}

const Viewport = dynamic(() => import("./Viewport"), { ssr: false, loading: () => <ViewNote /> });

const TABS: { id: RightTab; label: string }[] = [
  { id: "assistant", label: "Chat" },
  { id: "parameters", label: "Sizes" },
  { id: "features", label: "Steps" },
  { id: "analysis", label: "Checks" },
  { id: "requirements", label: "Goals" },
  { id: "simulate", label: "Strength" },
  { id: "manufacture", label: "Print" },
];

const EXAMPLES = [
  "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
  "Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, M3 screw bosses, a lid and ventilation slots.",
  "Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.",
  "Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.",
  "Make a 24-tooth HTD 5M pulley for a 15 mm belt with an 8 mm D-shaft bore and two M4 set screws.",
  "Make an M8 x 30 hex bolt.",
  "Generate a module 1.5 spur gear with 24 teeth, 8 mm face width and a 5 mm D-shaft bore.",
  "Design a rigid shaft coupler from a 5 mm motor shaft to an 8 mm lead screw, 25 mm long with M3 set screws.",
  "Design a pillow block for a 608 bearing with M5 mounting slots.",
  "Make a 60 x 30 x 8 mm bar with a row of 4 M5 tapped holes 12 mm apart.",
  "Design a 3:1 helical gear pair, module 1.5, 20° helix.",
  "Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.",
  "Make a snap-fit clip 20 mm long, 2 mm thick and 8 mm wide with a 1.5 mm hook in PETG.",
  "Make a hinge 40 mm long with 25 mm leaves, 3 mm thick, 5 knuckles and a 3 mm pin.",
  "Make an M4 hex standoff 12 mm long.",
  "Make a 1/4-20 bolt 1 inch long.",
];

const CAPS = ["Sizes are measured on the finished solid, not guessed", "Files: STEP, STL, 3MF, and DXF for sheet metal", "Real ISO and inch threads", "Stress and vibration analysis, checked against textbook cases",
              "Generative design, checked by the same stress analysis", "Gears and belt drives that move"];

/** The start screen, laid out like the site's other pages: the heading, one box, pictures of parts to start from.
 *  The other ways in (a sketch, a STEP file, everyday things, templates) are under it. */
function EmptyState({ side }: { side: boolean }) {
  const { templates, startFromTemplate, ask, busy, health, userKey, keyProvider, runTour } = useForge();
  // Toolbar names an open project in its own (screen-reader) h1: one page heading only
  const Head = useForge((s) => (s.project ? "h2" : "h1")) as "h1" | "h2";
  const ai = activeAi(health, userKey, keyProvider);
  const [more, setMore] = useState(false);
  const [open, setOpen] = useState<"key" | "how" | null>(null);
  const opened = useRef<HTMLDivElement>(null);
  useEffect(() => { opened.current?.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" }); }, [open]);
  const asks = useForge((s) => !s.busy && !!s.project?.messages?.[s.project.messages.length - 1]?.meta?.help);
  const h2 = "mt-10 text-[19px] font-semibold tracking-[-0.01em] text-slate-50 sm:mt-12 sm:text-[22px]";
  const quiet = "hit-44v inline-flex items-center gap-1.5 whitespace-nowrap py-1 text-[14px] text-slate-300 underline-offset-4 transition-colors hover:text-slate-50 hover:underline disabled:opacity-40";
  const trouble = !health ? null : (health.db ?? "ok") !== "ok" ? "This server cannot save designs right now" : health.cad !== "ok" ? "This server cannot build parts right now" : null;
  return (
    <div className="absolute inset-0 overflow-y-auto" data-landing>
      <div className="mx-auto w-full max-w-[1080px] px-4 pb-16 pt-3 sm:px-8 sm:pt-8">
        <Head className="text-[30px] font-semibold leading-[1.08] tracking-[-0.02em] text-slate-50 sm:text-[44px]">
          From plain words to a part you can make.
        </Head>
        <p className="mt-3 max-w-[72ch] text-[14px] leading-snug text-slate-400 sm:text-[17px]" data-testid="what-forge-makes">
          Makes mechanical parts: brackets, gears, enclosures, wheels, pulleys, fasteners, hinges. Also simple things for the home or desk: a phone stand, a wall hook, a knob, a drawer handle.
        </p>
        {trouble && <p role="status" className={clsx("mt-3 text-[14px] text-red-300", side && "lg:hidden")}>{trouble}</p>}
        <div className="mt-4 sm:mt-6"><PromptBox autoFocus large /></div>
        {asks && (
          <button type="button" data-testid="refusal-pointer" onClick={() => {
            useForge.getState().setRightTab("assistant");
            requestAnimationFrame(() => document.querySelector<HTMLButtonElement>("#refusal-question button")?.focus());
          }} className="mt-2 flex w-full items-center gap-2 rounded-lg bg-accent/10 px-3 py-2 text-left text-[13px] text-slate-100 ring-1 ring-accent/40 transition-colors hover:bg-accent/15">
            <CircleHelp size={15} className="shrink-0 text-accent-soft" />
            <span>That didn&apos;t match a part FORGE makes. <span className="underline decoration-white/30 underline-offset-2">Choose what your part needs to do</span> in the Chat tab.</span>
          </button>
        )}
        {/* what FORGE makes, in pictures: each tile sends its request (lib/startTiles.ts); the box above stays the main way in */}
        <p className="mt-4 text-[13px] text-slate-400 sm:mt-6 sm:text-[14px]" id="start-tiles-label">Or start with one of these. Each is built when you click it.</p>
        {/* six in a row only where this column is wide enough for their names: beside the menu and the panel it is not */}
        <div className="@container">
        <ul aria-labelledby="start-tiles-label" data-testid="start-tiles" className="mt-2 grid grid-cols-3 gap-2 sm:gap-3 @2xl:grid-cols-6">
          {START_TILES.map((t) => (
            <li key={t.id} className="min-w-0">
              <button type="button" disabled={!!busy} onClick={() => ask(t.ask)} data-testid={`tile-${t.id}`} title={t.does}
                className="block w-full overflow-hidden rounded-xl bg-white/[0.03] text-left ring-1 ring-white/10 transition-colors hover:bg-white/[0.07] hover:ring-white/25 disabled:opacity-40">
                {/* eslint-disable-next-line @next/next/no-img-element -- a 240 × 180 file of a few kB with its size given: nothing to optimise, no layout shift */}
                <img src={`/start/${t.id}.webp`} width={TILE_W} height={TILE_H} alt={`${t.label}: ${t.does}`} decoding="async"
                  className="block aspect-[4/3] h-auto w-full bg-ground object-cover" />
                <span aria-hidden className="flex h-9 items-center bg-panel px-2 text-[12px] font-medium leading-tight text-slate-100 sm:h-11 sm:px-3 sm:text-[14px]">{t.label}</span>
              </button>
            </li>))}
        </ul>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2">
          {!!health?.llm.byok && !!userKey && (
            <button type="button" aria-expanded={open === "key"} onClick={() => setOpen(open === "key" ? null : "key")} className={quiet} data-testid="own-key">
              <KeyRound size={14} className="text-accent-soft" />Using your {ai?.name ?? "AI"} key
            </button>)}
          <button type="button" disabled={!!busy} onClick={() => runTour()} className={quiet} data-testid="tour-short"
            title={`The short tour: ${SHORT_STEPS} steps, about a minute and a half when the server is free, longer when it is busy. Real requests, nothing pre-recorded.`}>
            <PlayCircle size={14} className="text-accent-soft" />Run the guided demo
          </button>
          <button type="button" aria-expanded={open === "how"} onClick={() => setOpen(open === "how" ? null : "how")} className={quiet} data-testid="how-it-works">
            <CircleHelp size={14} className="text-accent-soft" />How it works
          </button>
        </div>
        {open === "key" && <div ref={opened} className="mt-3 max-w-md rounded-xl bg-panel p-4 ring-1 ring-white/10"><ApiKeySettings /></div>}
        {open === "how" && (
          <div ref={opened} className="mt-3 max-w-[72ch] rounded-xl bg-panel p-4 text-[14px] leading-relaxed text-slate-300 ring-1 ring-white/10" data-testid="how-it-works-text">
            <p>{ai ? `Your words are read by ${ai.name}, an AI model ${ai.yours ? "you gave a key for" : "set up on this server"}.` : "Your words are read by FORGE’s own fixed rules, not by AI. With your own key, an AI model reads them instead."}
              {" "}The shape is always built by CAD code (OpenCascade), never drawn by AI.</p>
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-slate-400">{CAPS.map((c) => <li key={c}>{c}</li>)}</ul>
            <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2">
              <button type="button" disabled={!!busy} onClick={() => runTour("full")} className={quiet} data-testid="tour-full"
                title="The full tour: nine steps, with a belt drive and a generative redesign. Allow five minutes or more.">
                <PlayCircle size={14} className="text-accent-soft" />Run the full tour (five minutes or more)</button>
              {!!health?.llm.byok && !userKey && (
                <button type="button" onClick={() => setOpen("key")} className={quiet} data-testid="own-key">
                  <KeyRound size={14} className="text-accent-soft" />Use your own AI key
                </button>)}
            </div>
          </div>
        )}

        <h2 className={h2}>Start from a file</h2>
        <div className="mt-3 flex flex-wrap items-start gap-2"><SketchCard /><StepImportCard /></div>
        <EverydayList short title="Everyday things: click one to make it" />
        <h2 className={h2}>Or try a longer request</h2>
        <div className="mt-2 border-t border-white/[0.07]">
          {(more ? EXAMPLES : EXAMPLES.slice(0, 4)).map((e) => (
            <button key={e} disabled={!!busy} onClick={() => ask(e)}
              className="block w-full text-pretty border-b border-white/[0.07] px-1 py-2 text-left text-[14px] text-slate-400 transition-colors hover:bg-white/[0.03] hover:text-slate-100 disabled:opacity-40">
              {e}
            </button>
          ))}
          {!more && EXAMPLES.length > 4 && (
            <button onClick={() => setMore(true)} className="hit-44v flex items-center gap-1 px-1 py-2 text-[13px] text-slate-400 hover:text-slate-100">
              <ChevronDown size={13} />{EXAMPLES.length - 4} more examples
            </button>
          )}
        </div>
        <h2 className={h2}>Or start from a template</h2>
        <div className="mt-2 grid grid-cols-2 gap-x-2 sm:grid-cols-3 md:grid-cols-4">
          {templates.filter((t) => t.id !== "custom").concat(templates.filter((t) => t.id === "custom")).map((t) => (
            <button key={t.id} disabled={!!busy} onClick={() => startFromTemplate(t.id)}
              className="flex min-w-0 items-center gap-2.5 rounded-lg px-1.5 py-2 text-left transition-colors hover:bg-white/[0.05] disabled:opacity-40">
              <TemplateIcon id={t.id} size={17} className="shrink-0 text-slate-400" />
              <span className="min-w-0">
                <span className="block text-[14px] font-medium leading-snug text-slate-200">{t.name}</span>
                <span className="block text-[12px] leading-snug text-slate-500">{t.category} · {t.params.length} sizes</span>
              </span>
            </button>
          ))}
        </div>
        <p className="mt-10 border-t border-white/[0.08] pt-4 text-[14px] text-slate-400">
          Several parts as one machine?{" "}
          <Link href="/systems?recorded=h2_inspection_bridge" className="hit text-slate-200 underline decoration-white/30 underline-offset-4 hover:text-slate-50" data-testid="open-recorded"
            title="A saved run of a Gemini model from 9 December 2026: its proposals and FORGE's answers are replayed, the build and the checks are made again now. No key, no model call.">
            See how an AI designed an assembly<span className="ml-1.5 rounded bg-white/[0.08] px-1.5 py-0.5 text-[11px] text-slate-300">recorded</span>
          </Link>
        </p>
      </div>
    </div>
  );
}

/** The sidebar on a small screen. The browser's own modal dialog: it takes the focus, keeps the page
 *  behind it out of reach, closes on Escape and gives the focus back. */
function Drawer() {
  // React's development mode runs the effect twice: the first run's "close" event arrives when the dialog is open again
  const setDrawer = useForge((s) => s.setDrawer);
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  useEffect(() => {  // a wide window has the sidebar itself
    const wide = window.matchMedia("(min-width: 1024px)");
    const h = () => { if (wide.matches) setDrawer(false); };
    wide.addEventListener("change", h);
    return () => wide.removeEventListener("change", h);
  }, [setDrawer]);
  return (
    <dialog ref={ref} aria-label="Menu" onClose={(e) => { if (!e.currentTarget.open) setDrawer(false); }} className="fixed inset-0 m-0 h-full max-h-none w-full max-w-none bg-transparent text-slate-200 backdrop:bg-transparent">
      <div className="flex h-full">
        <div className="h-full shadow-2xl"><Sidebar /></div>
        <button aria-label="Close menu" className="flex-1 bg-black/60 focus-visible:-outline-offset-4" onClick={() => setDrawer(false)} />
      </div>
    </dialog>
  );
}

export default function Workspace() {
  const s = useForge();
  // the guided demo goes to Systems and back without a reload (lib/store/core.ts, runTour)
  const router = useRouter();
  useEffect(() => {
    const go = (href: string) => router.push(href);
    useForge.getState().setNavigate(go, "parts");
    return () => { if (useForge.getState().navigate === go) useForge.getState().setNavigate(null); };
  }, [router]);
  useRequirementsCheck();
  // Until there is a part (or a conversation) the page is an ordinary page of the site: no toolbar of greyed buttons
  // and no panel. The sidebar is there once there is something of the visitor's to list, or when asked for.
  const blank = !s.build && !s.project?.messages?.length;
  const mine = s.projects.some((p) => p.versions > 0) || s.components.length > 0 || s.lists.projects === "failed" || s.lists.components === "failed";
  const [wanted, setWanted] = useState(false);
  // once a design has been on screen the list stays: "New design" must not take it away with it
  if (!blank && !wanted) setWanted(true);
  const side = !blank || mine || wanted;
  const menu = () => { if (window.matchMedia("(min-width: 1024px)").matches) setWanted((v) => !v); else s.setDrawer(true); };
  // reached from another page with a last design to open: the start screen waits, as on a load (app/layout.tsx)
  useLayoutEffect(() => {
    const st = useForge.getState();
    if (!st.project && !st.build && !partWaiting() && lsGet(LS_KEY)) document.documentElement.classList.add("forge-restoring");
  }, []);
  useEffect(() => {
    const words = takePart();      // asked for on the front page: a new design, not a change to the last one
    void (async () => {
      if (words) await s.newDesign();
      await s.init();
      if (words) await useForge.getState().ask(words);
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // the 3D code (about 1 MB) is fetched while the visitor reads the start screen, so the first part is drawn at once
  useEffect(() => { const t = setTimeout(() => void import("./Viewport").catch(() => undefined), 800); return () => clearTimeout(t); }, []);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const st = useForge.getState();
      if (st.drawer) return;  // the keys belong to the menu
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) st.redo(); else st.undo(); return; }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "o") st.setTool("orbit");
      else if (k === "s") st.setTool("select");
      else if (k === "m") st.setTool("measure");
      else if (k === "f") st.requestView("fit");
      else if (k === "1") st.requestView("iso");
      else if (k === "2") st.requestView("front");
      else if (k === "3") st.requestView("top");
      else if (k === "4") st.requestView("right");
      else if (k === "escape") { st.select(null); st.clearMeasure(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // the Params tab lists the errors of a refused edit itself, but only while there is a design in it
  const showError = s.error && !(s.build && s.rightTab === "parameters" && s.error.errors.length);

  return (
    <div className="flex h-dvh w-screen flex-col overflow-hidden bg-ground text-slate-200">
      <SiteNav />
      <div className="flex min-h-0 flex-1">
      {side && <div className="hidden lg:flex"><Sidebar /></div>}
      {s.drawer && <Drawer />}
      <div className="flex min-w-0 flex-1 flex-col">
        <Toolbar blank={blank && !s.project} menuless={mine} onMenu={menu} />
        {/* in the page's flow, above the view and the panel: it takes its own room and covers nothing */}
        <TourCaption />
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          {/* on a phone the view gives up the 40 px of the site's own row, not the panel */}
          <main className="relative min-h-[calc(38vh-40px)] min-w-0 flex-1 md:min-h-[38vh]">
            {s.build ? (
              <>
                <div className="absolute inset-0"><Viewport /></div>
                <div className="pointer-events-none absolute inset-0"><ViewportHud /><ComparePanel /><FeaLegend /><GenLegend /></div>
              </>
            ) : <EmptyState side={side} />}
            {!s.build && !s.busy && (
              <div data-restoring-note data-testid="restoring" className="absolute inset-0 place-items-center">
                <div role="status" className="flex items-center gap-3 rounded-lg bg-raised px-4 py-3 text-[13px] text-slate-300 ring-1 ring-white/10">
                  <Boxes size={16} className="animate-pulse text-accent" />Opening your last design…
                </div>
              </div>
            )}
            {s.busy && !s.build && (
              <div className="absolute inset-0 grid place-items-center bg-ground/70">
                <div role="status" className="flex items-center gap-3 rounded-lg bg-raised px-4 py-3 text-[13px] text-slate-300 ring-1 ring-white/10">
                  <Boxes size={16} className="shrink-0 animate-pulse text-accent" />
                  <span>{s.busy.label}… <Elapsed /><span className="block text-[12px] text-slate-500">Usually a few seconds; an assembly takes longer.</span></span>
                </div>
              </div>
            )}
            {showError && (
              <div role="alert" className="absolute left-1/2 top-3 z-30 w-[min(560px,90%)] -translate-x-1/2 rounded-lg bg-[#2a1a17] p-3 text-[13px] text-red-200 shadow-2xl ring-1 ring-red-500/30">
                <div className="flex items-start gap-2">
                  <AlertTriangle size={14} className="mt-0.5 shrink-0 text-red-400" />
                  <div className="flex-1">
                    <div className="font-semibold">{s.error!.message}</div>
                    {s.error!.errors.length > 0 && <ul className="mt-1 list-disc space-y-0.5 pl-4 text-red-300/90">{s.error!.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
                  </div>
                  <button onClick={s.clearError} aria-label="Dismiss error" className="hit text-red-300/60 hover:text-red-200"><X size={14} /></button>
                </div>
              </div>
            )}
          </main>
          {/* the start screen has the whole page (it has its own request box); the panel comes with the first reply */}
          {/* on a phone an open design's name has a 37 px row of its own in the header (Toolbar): the panel gives it up, not the view */}
          {!blank && (
            <aside className={clsx("flex h-[52vh] min-h-0 w-full flex-col md:shrink-0 border-t border-white/[0.06] bg-panel md:h-auto md:w-[340px] md:border-l md:border-t-0 xl:w-[392px]",
              s.project && "max-sm:h-[calc(52vh-37px)]")}>
              {/* seven labels must fit the 340/392 px panel and a 390 px phone: text only, sized to their label; 44 px high
                  (plus the border), and on a phone of 375 px or more at least 44 px wide each (they all fit) */}
              <div role="tablist" aria-label="Design panels" onKeyDown={tabKeys} className="flex h-[45px] shrink-0 items-stretch border-b border-white/[0.06] px-1">
                {TABS.map((t) => (
                  <button key={t.id} {...tabProps(t.id, s.rightTab === t.id)} onClick={() => s.setRightTab(t.id)} aria-label={t.label} title={t.label}
                    aria-describedby={t.id === "analysis" && s.build?.review?.issues ? "review-badge" : t.id === "requirements" ? "req-badge" : undefined}
                    className={clsx("relative flex flex-auto items-center justify-center whitespace-nowrap px-0.5 text-[12px] font-medium transition-colors max-md:min-[375px]:min-w-11",
                      s.rightTab === t.id ? "text-slate-50" : "text-slate-500 hover:text-slate-200")}>
                    <span>{t.label}</span>
                    {s.rightTab === t.id && <i aria-hidden className="absolute inset-x-1 -bottom-px h-0.5 bg-accent" />}
                    {/* design review: how many checks need attention; absolute, so the labels keep their width */}
                    {t.id === "analysis" && !!s.build?.review?.issues && (
                      <span id="review-badge" data-testid="review-badge" title={`${s.build.review.issues} check${s.build.review.issues === 1 ? "" : "s"} with a warning or failure`}
                        aria-label={`${s.build.review.issues} check${s.build.review.issues === 1 ? "" : "s"} with a warning or failure`}
                        className="pointer-events-none absolute right-0 top-1 grid h-[14px] min-w-[14px] place-items-center rounded-full bg-amber-400 px-[3px] font-mono text-[10px] font-bold leading-none text-on-accent">{s.build.review.issues}</span>
                    )}
                    {t.id === "requirements" && <ReqBadge />}
                  </button>
                ))}
              </div>
              <div {...panelProps(s.rightTab)} className="min-h-0 flex-1">
                {s.rightTab === "assistant" && <Assistant />}
                {s.rightTab === "parameters" && <Parameters />}
                {s.rightTab === "features" && <FeatureTree />}
                {s.rightTab === "analysis" && <AnalysisPanel />}
                {s.rightTab === "requirements" && <RequirementsPanel />}
                {s.rightTab === "simulate" && <StructuralTab />}
                {s.rightTab === "manufacture" && <ManufacturePanel />}
              </div>
            </aside>
          )}
        </div>
      </div>
      </div>
    </div>
  );
}
