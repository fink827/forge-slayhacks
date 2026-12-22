// App, project, viewer and key state and actions: everything except the per-area slices.
import type { StateCreator } from "zustand";
import { api, setUserKey } from "../api";
import type { Build, Health, Material, Message, Project, ProjectSummary, SavedComponent, Spec, TemplateDef } from "../types";
import type { ForgeState } from "./index";
import { asksDropped, SIM0 } from "./sim";
import { cannotBuild, dropBusy, errorFor, onScreen, reload, show, startBusy, startOpen } from "./current";
import { LS_KEY, KEY_LS, KEY_PROVIDER_LS, lsGet, lsSet, reducedMotion, wait, errOf } from "./util";
import { activeAi, providerById } from "../llm";
import { genOutcome, systemsOutcome } from "../tourWords";
import { begin, ctl, hold, orSkip, release, runShortTour, stopJobs } from "./tour";

export type CameraPreset = "front" | "top" | "right" | "iso" | "fit";
export type RightTab = "assistant" | "parameters" | "features" | "analysis" | "requirements" | "simulate" | "manufacture";
export type SidebarSection = "projects" | "history" | "components" | "templates" | "settings";
export type Tool = "orbit" | "select" | "measure";

export interface ViewSettings {
  camera: "perspective" | "orthographic";
  grid: boolean; axes: boolean; edges: boolean; wireframe: boolean; xray: boolean;
  thinWalls: boolean; dims: boolean; section: boolean; sectionPos: number;
  motion: boolean; rpm: number;
  /** exploded view, 0 (assembled) to 1 */
  explode: number;
}
export interface Selection { component: string; faceId: number }
export interface MeasurePoint { p: [number, number, number] }
export type ListState = "loading" | "ready" | "failed";

/** One change the demo asks of the Systems page, and its answer. `rows`: the change and every linked value that
 *  followed it, as the change card lists them. */
export interface TourSystem {
  phase: "asked" | "running" | "done";
  part: string; param: string;
  /** the value asked for; without it the dimension is made 10 larger */
  value?: number;
  ok?: boolean; rows?: { ref: string; before: unknown; after: unknown }[]; failing?: string[]; errors?: string[];
  /** the step ended without the change card's answer (the system could not be built, the page was left, another
   *  system was opened, or no answer came in time): why, in one sentence */
  unfinished?: string;
}

export interface CoreSlice {
  health: Health | null;
  templates: TemplateDef[];
  materials: Material[];
  projects: ProjectSummary[];
  components: SavedComponent[];
  /** whether each sidebar list has been read; after a failure the last one read stays */
  lists: { projects: ListState; components: ListState };
  project: Project | null;
  build: Build | null;
  busy: null | { kind: "chat" | "build" | "load"; label: string };
  error: { message: string; errors: string[] } | null;
  view: ViewSettings;
  tool: Tool;
  selection: Selection | null;
  measure: MeasurePoint[];
  hidden: Record<string, boolean>;
  units: "mm" | "in";
  rightTab: RightTab;
  sidebar: SidebarSection;
  viewRequest: { preset: CameraPreset; nonce: number };
  highlightParams: string[];
  /** feature-tree node whose faces are highlighted in the viewport */
  featureFocus: string | null;
  setFeatureFocus: (name: string | null) => void;
  drawer: boolean;
  setDrawer: (open: boolean) => void;
  tour: null | { step: number; total: number; caption: string; note?: string; closing?: boolean;
                 /** the short tour (the start screen's first button) or the full one */
                 kind?: "short" | "full";
                 /** it stays on this step until Resume or Next */
                 paused?: boolean;
                 /** what the server is computing for this step, and since when (counted on screen, never estimated) */
                 waiting?: { what: string; since: number } | null;
                 /** Next was pressed while a request that cannot be dropped is out: the demo goes on when it is answered */
                 nextQueued?: boolean;
                 /** Back is offered: the step before can be shown again without computing anything */
                 canBack?: boolean;
                 /** this step is shown again, not computed again */
                 again?: boolean;
                 /** the export step's checked file is held and can be saved: its name */
                 download?: string };
  /** The guided demo's Systems step: "asked" of the Systems page, which opens the robot base, makes the change
   *  (it alone can: the change is its own transaction) and reports what came back with "done". */
  tourSystem: TourSystem | null;
  setTourSystem: (t: TourSystem | null) => void;
  /** Client-side navigation, registered by the page on screen: the demo goes to Systems and back without a
   *  reload, so the demo itself (this store) keeps running. */
  navigate: ((href: string) => void) | null;
  /** which page registered `navigate`: the demo goes on from Systems only once the Parts page is mounted again */
  page: "parts" | "systems" | null;
  setNavigate: (go: ((href: string) => void) | null, page?: "parts" | "systems" | null) => void;
  /** The short tour unless the full one is asked for. */
  runTour: (kind?: "short" | "full") => Promise<void>;
  /** Leaves the demo, and stops what it started and is still running. */
  stopTour: () => void;
  tourNext: () => void;
  tourBack: () => void;
  tourPause: () => void;
  /** Straight to the closing card: what the demo started and is still running is stopped. */
  tourSkip: () => void;
  /** The visitor's own request: it ends the guided demo first, whose next step would otherwise edit their part. */
  ask: (text: string) => Promise<void>;
  compare: null | { versionId: string; number: number; build: Build | null; loading: boolean };
  startCompare: (versionId: string) => Promise<void>;
  endCompare: () => void;
  userKey: string | null;
  /** which provider the key is for ("anthropic", "gemini", "groq", "openrouter", …) */
  keyProvider: string;
  keyRemembered: boolean;
  keyStatus: null | { state: "checking" | "ok" | "error"; message: string };

  setKey: (key: string, remember: boolean, provider?: string) => Promise<void>;
  clearKey: () => void;
  init: () => Promise<void>;
  refreshLists: () => Promise<void>;
  newDesign: () => Promise<void>;
  openProject: (id: string) => Promise<void>;
  /** the id of the project it opened, or null when it was not made or something else was opened meanwhile */
  startFromTemplate: (tid: string) => Promise<string | null>;
  /** the new project, or null when it was not made or the user has opened something else since */
  startFromSpec: (spec: Spec, name?: string) => Promise<Project | null>;
  sendMessage: (text: string) => Promise<void>;
  /** The number of the version the write created (what the server answered), or false when nothing was saved. */
  commitSpec: (spec: Spec, message: string, source?: "manual" | "solver") => Promise<number | false>;
  /** An everyday object's own sizes, set in Params: its recipe rebuilds the spec, which becomes a version of the project the
   *  edit was made in. The version number, or false when nothing was saved (refused, or the design changed meanwhile). */
  resizeEveryday: (sizes: Record<string, number>, message: string) => Promise<number | false>;
  setHead: (versionId: string) => Promise<void>;
  restore: (versionId: string) => Promise<void>;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  rename: (name: string) => Promise<void>;
  deleteProject: (id: string) => Promise<void>;
  /** false when it was not saved (the page then shows why) */
  saveComponent: () => Promise<boolean>;
  deleteComponent: (id: string) => Promise<void>;
  setView: (v: Partial<ViewSettings>) => void;
  setTool: (t: Tool) => void;
  select: (s: Selection | null) => void;
  addMeasure: (p: [number, number, number]) => void;
  clearMeasure: () => void;
  toggleHidden: (name: string) => void;
  setUnits: (u: "mm" | "in") => void;
  setRightTab: (t: RightTab) => void;
  setSidebar: (s: SidebarSection) => void;
  requestView: (p: CameraPreset) => void;
  setHighlight: (p: string[]) => void;
  clearError: () => void;
}

function interpretingLabel(s: ForgeState): string {
  const ai = activeAi(s.health, s.userKey, s.keyProvider);
  return ai ? `Interpreting with ${ai.name}` : "Interpreting request";
}

/** What belongs to the design on screen and goes when another one takes its place. */
const FRESH = { selection: null, measure: [], hidden: {}, compare: null, featureFocus: null, sim: SIM0 };
/** What another design starts from: a section cut made to look into the last one is not carried over to it. */
const fresh = (view: ViewSettings) => ({ ...FRESH, view: { ...view, section: false } });
let listRun = 0;

/** The start screen is shown again: see init and app/layout.tsx. */
function restored() {
  if (typeof document !== "undefined") document.documentElement.classList.remove("forge-restoring");
}

export const createCoreSlice: StateCreator<ForgeState, [], [], CoreSlice> = (set, get) => ({
  health: null, templates: [], materials: [], projects: [], components: [], lists: { projects: "loading", components: "loading" },
  project: null, build: null, busy: null, error: null,
  view: { camera: "perspective", grid: true, axes: true, edges: true, wireframe: false, xray: false,
          thinWalls: false, dims: true, section: false, sectionPos: 0.5, motion: false, rpm: 30, explode: 0 },
  tool: "orbit", selection: null, measure: [], hidden: {}, units: "mm",
  rightTab: "assistant", sidebar: "projects", viewRequest: { preset: "iso", nonce: 0 }, highlightParams: [], featureFocus: null,
  userKey: null, keyProvider: "anthropic", keyRemembered: false, keyStatus: null,
  compare: null,
  drawer: false,
  setDrawer: (drawer) => set({ drawer }),
  tour: null,
  stopTour: () => { release(get); set({ tour: null, tourSystem: null }); },
  tourNext: () => {
    const t = get().tour;
    if (!t || t.closing) return;
    ctl.next = true;
    // a request that is out cannot be dropped: the demo goes on the moment it is answered, and says so meanwhile
    set({ tour: { ...t, paused: false, nextQueued: t.kind === "full" ? !!(get().busy || get().sim.running) : !!t.waiting } });
  },
  tourBack: () => { if (get().tour?.canBack) ctl.back = true; },
  tourPause: () => { const t = get().tour; if (t && !t.closing) set({ tour: { ...t, paused: !t.paused } }); },
  tourSkip: () => { const t = get().tour; if (t && !t.closing) { ctl.skip = true; set({ tour: { ...t, paused: false } }); } },
  ask: (text) => { if (text.trim() && !get().busy) get().stopTour(); return get().sendMessage(text); },
  tourSystem: null,
  setTourSystem: (tourSystem) => set({ tourSystem }),
  navigate: null,
  page: null,
  setNavigate: (navigate, page = null) => set({ navigate, page: navigate ? page : null }),
  runTour: async (kind = "short") => {
    if (kind === "short") return runShortTour(set, get);
    const on = begin(get);
    /** still this run, not stopped and not skipped to its end */
    const ok = () => on() && !ctl.skip;
    /** a deliberate pause: Pause holds it, Next ends it */
    const pause = (ms: number) => hold(get, on, ms);
    // Each caption stays long enough to be read (about 3 s plus a third of a second a word), whatever the step took.
    const dwell = async (since: number, caption: string) => {
      await pause(Math.max(0, since + 3000 + 330 * caption.split(/\s+/).length - Date.now()));
    };
    // The long step: say what the optimiser is doing, as it does it, and how long it has been going.
    const GEN_SAYS: Record<string, string> = {
      voxelise: "It divides the part's bounding box into small cubes; material is kept around the supports, the load and the holes, and the bolt holes stay clear.",
      optimise: "Topology optimisation (SIMP): it moves material to where it makes the part stiffest under this load, aiming at the mass you asked for.",
      reconstruct: "It turns the remaining cubes back into a smooth surface mesh.",
      verify: "It is checking the result with a finite-element analysis. The outcome is a mesh, not an editable part.",
    };
    const GEN_NAME: Record<string, string> = { voxelise: "Voxelising", optimise: "Optimising", reconstruct: "Building the mesh", verify: "Verifying with FEA" };
    const genProgress = (t0: number) => {
      const tick = () => {
        const t = get().tour;
        const g = get().gen;
        if (!t || !g.running || !ok()) return;
        if (ctl.next) { get().cancelGenerative(); return; }   // Next: the run is stopped, and the caption says so
        const s = Math.round((Date.now() - t0) / 1000);
        const ph = g.phase ?? "voxelise";
        const it = ph === "optimise" && g.iters.length ? ` · iteration ${g.iters[g.iters.length - 1].i}` : "";
        set({ tour: { ...t, note: `${GEN_NAME[ph]}${it} · running for ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}. ${GEN_SAYS[ph]}` } });
      };
      tick();
      return setInterval(tick, 1000);
    };
    // A guided demo that drives the real app: every step is an actual request to the kernel.
    // A step's caption says what is being done while it runs. When it returns, `caption` replaces it with what the
    // result shows (numbers read from the result), and `credit` is what the closing card may say was shown.
    type Done = void | { caption?: string; credit?: string };
    let bracket: string | null = null;   // the project the FEA step opened: the generative step runs on it only
    const steps: [string, () => Promise<Done>][] = [
      ["Plain language → validated parametric spec → OpenCascade B-rep", async () => {
        await get().newDesign();
        await get().sendMessage("Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.");
        if (get().build) return { credit: "a wheel built from one sentence" };
      }],
      ["Edit in conversation — only what you asked changes; the D-shaft stays put", async () => {
        const before = get().project?.versions.length ?? 0;
        await get().sendMessage("Make the wheel 20% wider and add traction grooves");
        if (get().build && (get().project?.versions.length ?? 0) > before) return { credit: "an edit made in conversation" };
      }],
      ["Every number is measured on the exact geometry, or labelled as an estimate", async () => {
        set({ rightTab: "analysis" });
        get().setView({ thinWalls: true });
        await pause(4500);
        get().setView({ thinWalls: false });
      }],
      // design review (lib/store/agent.ts): the wheel's centred web hangs in mid-air when printed flat
      ["Design review: fixing the print warning with one dimension, then measuring the rebuilt part again…", async () => {
        set({ rightTab: "analysis" });
        await get().fixChecks();
        await pause(5500);
        const o = get().lastFix?.outcome;
        if (!o?.applied) return { caption: "Design review: no fix was kept, so the part is unchanged. The card lists what was tried." };
        const n = (c: { warn: number; fail: number }) => c.warn + c.fail;
        return { credit: "a design review",
                 caption: `Design review: a fix was kept and the rebuilt part measured again. Checks with a warning or failure: ${n(o.counts.before)} before, ${n(o.counts.after)} after.` };
      }],
      ["Features map to faces: the traction grooves, traced through the build history", async () => {
        set({ rightTab: "features", featureFocus: "Traction grooves" });
        await pause(4000);
        set({ featureFocus: null });
      }],
      ["Assemblies that move: a belt drive with a whole-tooth belt, at the exact ratio", async () => {
        await get().newDesign();
        await get().sendMessage("Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.");
        get().setView({ motion: !reducedMotion() });
        await pause(6000);
        get().setView({ motion: false });
        if (get().build) return { credit: "a belt drive that moves" };
      }],
      // a whole machine, on the Systems page: the left wheel 10 mm larger, and every value linked to it follows.
      // The Systems page makes the change (SystemsWorkspace, the tourSystem effect); the caption is read from its answer.
      ["A whole machine: the robot base's left wheel made 10 mm larger. Every value linked to it follows, or the change is refused…", async () => {
        const go = get().navigate;
        if (!go) return;
        set({ tourSystem: { phase: "asked", part: "wheel_l", param: "diameter" } });
        go("/systems?example=robot_chassis");
        // the Systems page settles the request on every path (answer, refusal, build failure, page left, another
        // system opened); this limit only guards against a page that never answers
        const limit = Date.now() + 240_000;
        while (ok() && !ctl.next && get().tourSystem?.phase !== "done" && Date.now() < limit) await wait(250);
        const t = get().tourSystem;
        if (ok() && t && t.phase !== "done")
          set({ tourSystem: { ...t, phase: "done", ok: false,
                              unfinished: ctl.next ? "Next was pressed before the machine page answered." : "No answer came from the machine page within 4 minutes." } });
        const r = get().tourSystem;
        if (!ok() || !r) { if (on()) set({ tourSystem: null }); return; }
        const caption = systemsOutcome(r);
        set({ tour: { ...get().tour!, caption } });
        await dwell(Date.now(), caption);
        if (!on()) return;
        set({ tourSystem: null });
        if (!ok()) return;
        // back to Parts, and on only once that page is mounted: its start-up must not race the bracket the next step opens
        get().navigate?.("/parts");
        const back = Date.now() + 30_000;
        while (ok() && get().page !== "parts" && Date.now() < back) await wait(100);
        if (!ok()) return;
        if (get().page !== "parts") { get().stopTour(); return; }
        return r.ok && (r.rows?.length ?? 0) > 1 ? { credit: "one change to the robot base carried through the machine" } : undefined;
      }],
      ["Real finite-element analysis — “will this bracket hold 5 kg?”", async () => {
        const opened = await get().startFromTemplate("bracket");
        if (!ok()) return; // stopped: the next question would go to whatever is open now
        // the question goes only to the bracket this step created and put on screen, and only while it is still
        // there: never to the design left on screen when that failed. (A failed list refresh is not this.)
        if (!opened || get().project?.id !== opened || !get().build) {
          // the reason is announced once, by the page's own error alert; the caption points to it
          // pointing to the page's alert only when there is one to point to
          const caption = get().error
            ? "Real finite-element analysis: this step did not finish. The bracket could not be opened; the reason is shown on the page. The demo stops here."
            : "Real finite-element analysis: this step did not finish. The bracket is no longer open; the demo stops here.";
          set({ tour: { ...get().tour!, caption } });
          await dwell(Date.now(), caption);
          if (on()) get().stopTour();
          return;
        }
        bracket = opened;
        ctl.ask = true;   // stopped with the demo, if the demo is left before the answer
        await get().sendMessage("Will it hold 5 kg on the shelf?");
        if (!ok()) return;
        ctl.ask = false;
        await pause(3500);
        if (get().sim.result) return { credit: "a finite-element check of a bracket" };
      }],
      // the same supports and 5 kg load, now driving a real (draft-resolution) optimiser run. "bbox" (Box): material may
      // grow anywhere in the bracket's bounding box, so the optimiser can find a stiffer shape; "part" could only
      // remove material from the bracket as it is, which leaves it less stiff at 60 % of its mass
      ["Generative design: the stiffest shape it can find, targeting 60 % of the bracket's mass, free to grow within its bounding box, then re-checked…", async () => {
        // on the bracket of the step before, or not at all
        if (!bracket || get().project?.id !== bracket)
          return { caption: "Generative design: this step did not finish. The bracket of the step before is not the design on screen, so nothing was run." };
        get().setGen({ open: true, resolution: "draft", targetPct: 60, domain: "bbox", printDir: null,
                       symmetry: null, extraCases: [], targetSf: null });
        set({ rightTab: "simulate" });
        const timer = genProgress(Date.now());
        ctl.gen = true;   // stopped with the demo, if the demo is left while it runs
        try { await get().runGenerative(); } finally { clearInterval(timer); }
        if (!ok()) return;
        ctl.gen = false;
        if (ctl.next && !get().gen.result) return { caption: "Generative design: stopped when Next was pressed, before it had a result." };
        await pause(1500);
        const r = get().gen.result;
        if (!r || get().gen.error) return { caption: "Generative design did not return a result." };
        return genOutcome(r);
      }],
    ];
    const credits: string[] = [];
    const total = steps.length;
    let skipped = false;
    for (let i = 0; i < total; i++) {
      if (i > 0 && !on()) return; // stopped
      if (ctl.skip) { skipped = true; break; }
      ctl.next = false;
      const at = (caption: string) => ({ kind: "full" as const, paused: get().tour?.paused, step: i + 1, total, caption });
      set({ tour: at(steps[i][0]) });
      const began = Date.now();
      const done = await orSkip(on, steps[i][1]());
      if (!on()) return;
      if (ctl.skip) { skipped = true; break; }
      if (get().error) { get().stopTour(); return; }
      let caption = steps[i][0];
      if (done && done.credit) credits.push(done.credit);
      if (done && done.caption) { caption = done.caption; set({ tour: at(caption) }); }
      // a result caption is read from the moment it appears
      await dwell(caption === steps[i][0] ? began : Date.now(), caption);
    }
    if (!on()) return; // stopped
    if (skipped) { stopJobs(get); set({ tourSystem: null }); }
    // The closing card stays until it is closed. It names only what was shown.
    const shown = credits.length > 1 ? `${credits.slice(0, -1).join(", ")} and ${credits[credits.length - 1]}` : credits[0] ?? "nothing that finished";
    set({ tour: { kind: "full", step: total, total, closing: true,
                  caption: `${skipped ? "The demo was skipped to its end. It showed" : "That was the demo:"} ${shown}. Next: describe your own part, ask “will it hold 5 kg?”, or open the robot base from the start screen.` } });
  },

  startCompare: async (versionId) => {
    const p = get().project;
    const v = p?.versions.find((x) => x.id === versionId);
    if (!p || !v) return;
    set({ compare: { versionId, number: v.number, build: null, loading: true } });
    try {
      const { build } = await api.projectBuild(p.id, versionId);
      if (get().compare?.versionId === versionId) set({ compare: { versionId, number: v.number, build, loading: false } });
    } catch (e) {
      if (get().compare?.versionId === versionId) set({ compare: null, error: errOf(e) });
    }
  },
  endCompare: () => set({ compare: null }),

  setKey: async (key, remember, provider = "anthropic") => {
    key = key.trim();
    if (!key) return;
    const p = providerById(get().health, provider);
    setUserKey(key, p.id);
    set({ userKey: key, keyProvider: p.id, keyRemembered: remember,
          keyStatus: { state: "checking", message: `Verifying with ${p.id === "anthropic" ? "Anthropic" : p.label}…` } });
    try {
      const r = await api.checkKey();
      if (r.ok) {
        set({ keyStatus: { state: "ok", message: `Key works — ${r.model} available.` } });
        lsSet(KEY_LS, remember ? key : null);
        lsSet(KEY_PROVIDER_LS, remember ? p.id : null);
      } else {
        setUserKey(null);
        set({ userKey: null, keyStatus: { state: "error", message: r.error || "Key rejected." } });
      }
    } catch (e) {
      setUserKey(null);
      set({ userKey: null, keyStatus: { state: "error", message: errOf(e).message } });
    }
  },
  clearKey: () => {
    setUserKey(null);
    lsSet(KEY_LS, null);
    lsSet(KEY_PROVIDER_LS, null);
    set({ userKey: null, keyRemembered: false, keyStatus: null });
  },

  init: async () => {
    // the start screen waits (hidden, app/layout.tsx) only until this has opened the last design or decided not to
    try { await init(); } finally { restored(); }
    async function init() {
      // the page is opened again within the same visit (back from Systems, as the guided demo does): what is on
      // screen and a running demo stay; the last design is not opened over them
      const visit = !!(get().project || get().build || get().tour);
      // a visit's later mounts claim nothing: a design being opened meanwhile (the demo's next step) keeps its answer
      const latest = visit ? () => false : startOpen();
      try {
        const [health, templates, materials] = await Promise.all([api.health(), api.templates(), api.materials()]);
        set({ health, templates, materials });
      } catch (e) { set({ error: errOf(e), lists: { projects: "failed", components: "failed" } }); return; }
      await get().refreshLists();
      const saved = lsGet(KEY_LS);
      if (saved) {
        const pid = providerById(get().health, lsGet(KEY_PROVIDER_LS) || "anthropic").id;
        setUserKey(saved, pid);
        set({ userKey: saved, keyProvider: pid, keyRemembered: true, keyStatus: { state: "ok", message: "Using your saved key." } });
      }
      const u = lsGet("forge.units");
      if (u === "in" || u === "mm") set({ units: u });
      const last = lsGet(LS_KEY);
      // not over something the user has started meanwhile
      if (!visit && latest() && last && get().projects.some((p) => p.id === last)) await get().openProject(last);
    }
  },

  refreshLists: async () => {
    const mine = ++listRun;
    const read = async <K extends "projects" | "components">(k: K, load: () => Promise<CoreSlice[K]>) => {
      let got: Partial<ForgeState>, state: ListState = "ready";
      try { got = { [k]: await load() }; } catch (e) { got = { error: errOf(e) }; state = "failed"; }
      if (mine === listRun) set({ ...got, lists: { ...get().lists, [k]: state } });
    };
    await Promise.all([read("projects", api.projects), read("components", api.components)]);
  },

  newDesign: async () => {
    restored();
    startOpen();
    dropBusy(set);
    set({ ...fresh(get().view), project: null, build: null, rightTab: "assistant", error: null });
    lsSet(LS_KEY, null);
  },

  openProject: async (id) => {
    // the design on screen stays, whole, until the other one is here, whole
    const latest = startOpen();
    const busy = startBusy(set, { kind: "load", label: "Opening project" });
    set({ error: null });
    try {
      const project = await api.project(id);
      let build: Build | null = null;
      let error: CoreSlice["error"] = null;
      if (project.head_version_id && latest()) {
        busy.label({ kind: "build", label: "Regenerating geometry" });
        try {
          build = (await api.projectBuild(id, project.head_version_id)).build;
        } catch (e) {
          // a version that cannot be built still opens, with no model to edit: its history has the others
          if (!cannotBuild(e)) throw e;
          const why = errOf(e);
          error = { ...why, message: `${project.name} can't be shown: ${why.message}` };
        }
      }
      const now = get().project;
      if (latest() && !(now?.id === id && now.updated_at > project.updated_at)) {
        set({ ...fresh(get().view), project, build, error });
        lsSet(LS_KEY, id);
        if (build) {
          get().requestView("fit");
          void get().restoreGenerative();
        }
      }
    } catch (e) { if (latest()) set({ error: errOf(e) }); }
    busy.done();
  },

  startFromTemplate: async (tid) => {
    const latest = startOpen();
    const busy = startBusy(set, { kind: "build", label: "Generating template geometry" });
    set({ error: null });
    try {
      const { project, build } = await api.createProject({ template: tid, preset: true });
      if (latest()) {
        set({ ...fresh(get().view), project, build, rightTab: "parameters" });
        lsSet(LS_KEY, project.id);
        get().requestView("fit");
      }
      await get().refreshLists();
      busy.done();
      return latest() && get().project?.id === project.id ? project.id : null;
    } catch (e) { if (latest()) set({ error: errOf(e) }); }
    busy.done();
    return null;
  },

  startFromSpec: async (spec, name) => {
    const latest = startOpen();
    const busy = startBusy(set, { kind: "build", label: "Loading component" });
    set({ error: null });
    let made: Project | null = null;
    try {
      const { project, build } = await api.createProject({ spec, name: name || spec.name });
      if (latest()) {
        made = project;
        set({ ...fresh(get().view), project, build, rightTab: "parameters" });
        lsSet(LS_KEY, project.id);
        get().requestView("fit");
      }
      await get().refreshLists();
    } catch (e) { if (latest()) set({ error: errOf(e) }); }
    busy.done();
    return made;
  },

  sendMessage: async (text) => {
    text = text.trim();
    if (!text || get().busy) return;
    const asked = asksDropped();
    set({ error: null, rightTab: "assistant" });
    let project = get().project;
    const busy = startBusy(set, { kind: "chat", label: project ? interpretingLabel(get()) : "Creating project" });
    try {
      if (!project) {
        const latest = startOpen();
        project = (await api.createProject({})).project;
        if (latest()) {
          set({ project });
          lsSet(LS_KEY, project.id);
        }
        busy.label({ kind: "chat", label: interpretingLabel(get()) });
      }
      const pid = project.id;
      if (onScreen(get, pid)) {
        const temp: Message = { id: `tmp-${Date.now()}`, role: "user", content: text, version_id: null, meta: null,
                                created_at: Date.now() / 1000, pending: true };
        set({ project: { ...project, messages: [...project.messages, temp] } });
      }
      const res = await api.chat(pid, text);
      const hadBuild = !!get().build;
      const { action, load_n, target_sf, max_deflection_mm } = res.reply.meta ?? {};
      // the geometry goes on screen with the project it belongs to, or not at all
      const shown = show(set, get, res.project, res.build ? { build: res.build, selection: null, measure: [],
        highlightParams: (res.reply.meta?.changes || []).map((c) => c.param) } : {});
      if ((action === "simulate" || action === "optimize") && (get().build || !onScreen(get, pid))) {
        busy.done();
        if (action === "simulate") { if (asked === asksDropped()) await get().simulateFromChat(pid, load_n || 50); }
        else await get().optimizeFromChat(pid, load_n || 50, target_sf || 2, max_deflection_mm || undefined);
        return;
      }
      if (shown && res.build) {
        if (!hadBuild) get().requestView("fit");
        setTimeout(() => get().setHighlight([]), 2600);
      }
      await get().refreshLists();
    } catch (e) {
      set({ error: project ? errorFor(get, project, e) : errOf(e) });
      if (project && onScreen(get, project.id)) { try { await reload(set, get, project.id); } catch { /* ignore */ } }
    }
    busy.done();
  },

  commitSpec: async (spec, message, source) => {
    const p = get().project;
    if (!p) return false;
    const busy = startBusy(set, { kind: "build", label: "Rebuilding geometry" });
    set({ error: null });
    let ok: number | false = false;
    try {
      const res = await api.newVersion(p.id, spec, message, source);
      ok = res.version.number;
      show(set, get, res.project, { build: res.build, selection: null, measure: [] });
      await get().refreshLists();
    } catch (e) { set({ error: errorFor(get, p, e) }); }
    busy.done();
    return ok;
  },

  resizeEveryday: async (sizes, message) => {
    // The project, its head and the spec are taken before anything is awaited, and the edit is busy from its first
    // request: no second edit or undo starts under it. An answer that comes back after the user opened another project
    // or version is dropped, never written into what is open now (Codex R5, finding 3).
    const p = get().project, b = get().build;
    if (!p || !b || get().busy) return false;
    const head = p.head_version_id, hash = b.spec_hash;
    const still = () => get().project?.id === p.id && get().project?.head_version_id === head && get().build?.spec_hash === hash;
    const busy = startBusy(set, { kind: "build", label: "Rebuilding geometry" });
    set({ error: null });
    let ok: number | false = false;
    try {
      const r = await api.resizeEveryday(b.spec, sizes);
      if (still()) {
        const res = await api.newVersion(p.id, r.spec, message);
        ok = res.version.number;
        show(set, get, res.project, { build: res.build, selection: null, measure: [] });
        await get().refreshLists();
      }
    } catch (e) { if (still()) set({ error: errOf(e) }); }
    busy.done();
    return ok;
  },

  setHead: async (versionId) => {
    const p = get().project;
    if (!p) return;
    const busy = startBusy(set, { kind: "build", label: "Loading version" });
    set({ error: null });
    try {
      const res = await api.setHead(p.id, versionId);
      show(set, get, res.project, { build: res.build, selection: null, measure: [] });
    } catch (e) { set({ error: errorFor(get, p, e) }); }
    busy.done();
  },

  restore: async (versionId) => {
    const p = get().project;
    if (!p) return;
    const busy = startBusy(set, { kind: "build", label: "Restoring version" });
    set({ error: null });
    try {
      const res = await api.restore(p.id, versionId);
      show(set, get, res.project, { build: res.build, selection: null, measure: [] });
      await get().refreshLists();
    } catch (e) { set({ error: errorFor(get, p, e) }); }
    busy.done();
  },

  undo: async () => {
    const p = get().project;
    if (!p || !p.head_version_id || get().busy) return;
    const vs = [...p.versions].sort((a, b) => a.number - b.number);
    const i = vs.findIndex((v) => v.id === p.head_version_id);
    if (i > 0) await get().setHead(vs[i - 1].id);
  },
  redo: async () => {
    const p = get().project;
    if (!p || !p.head_version_id || get().busy) return;
    const vs = [...p.versions].sort((a, b) => a.number - b.number);
    const i = vs.findIndex((v) => v.id === p.head_version_id);
    if (i >= 0 && i < vs.length - 1) await get().setHead(vs[i + 1].id);
  },

  rename: async (name) => {
    const p = get().project;
    if (!p || !name.trim()) return;
    try {
      const { name: saved } = await api.rename(p.id, name.trim());
      const now = get().project;
      if (now?.id === p.id) set({ project: { ...now, name: saved } });
      await get().refreshLists();
    } catch (e) { set({ error: errorFor(get, p, e) }); }
  },

  deleteProject: async (id) => {
    try {
      await api.deleteProject(id);
      if (get().project?.id === id) { set({ ...fresh(get().view), project: null, build: null }); lsSet(LS_KEY, null); }
      await get().refreshLists();
    } catch (e) { set({ error: errOf(e) }); }
  },

  saveComponent: async () => {
    const b = get().build;
    if (!b) return false;
    try {
      await api.saveComponent(get().project?.name || b.spec.name, b.spec);
      await get().refreshLists();
      set({ sidebar: "components" });
      return true;
    } catch (e) { set({ error: errOf(e) }); return false; }
  },
  deleteComponent: async (id) => {
    try { await api.deleteComponent(id); await get().refreshLists(); } catch (e) { set({ error: errOf(e) }); }
  },

  setView: (v) => set({ view: { ...get().view, ...v } }),
  setTool: (tool) => set({ tool, measure: tool === "measure" ? [] : get().measure }),
  select: (selection) => set({ selection }),
  addMeasure: (p) => {
    const m = get().measure;
    set({ measure: m.length >= 2 ? [{ p }] : [...m, { p }] });
  },
  clearMeasure: () => set({ measure: [] }),
  toggleHidden: (name) => set({ hidden: { ...get().hidden, [name]: !get().hidden[name] } }),
  setUnits: (units) => { lsSet("forge.units", units); set({ units }); },
  setRightTab: (rightTab) => set({ rightTab }),
  setSidebar: (sidebar) => set({ sidebar }),
  requestView: (preset) => set({ viewRequest: { preset, nonce: get().viewRequest.nonce + 1 } }),
  setHighlight: (highlightParams) => set({ highlightParams }),
  setFeatureFocus: (featureFocus) => set({ featureFocus }),
  clearError: () => set({ error: null }),
});

export function fmtLen(mm: number, units: "mm" | "in", digits = 2) {
  return units === "in" ? `${(mm / 25.4).toFixed(digits + 1)} in` : `${mm.toFixed(digits)} mm`;
}
export function fmtVol(mm3: number, units: "mm" | "in") {
  return units === "in" ? `${(mm3 / 16387.064).toFixed(3)} in³` : `${(mm3 / 1000).toFixed(2)} cm³`;
}
export function fmtArea(mm2: number, units: "mm" | "in") {
  return units === "in" ? `${(mm2 / 645.16).toFixed(2)} in²` : `${(mm2 / 100).toFixed(2)} cm²`;
}
