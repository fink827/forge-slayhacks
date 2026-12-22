// FEA, convergence and sizing state and actions.
import type { StateCreator } from "zustand";
import { api } from "../api";
import type { ConvergenceResult, ConvergenceRow, FeaEstimate, FeaExtraCase, FeaLoad, FeaResult, LoadDir, ModalResult, OptimizeEval, OptimizeResult, OptimizeStart, Spec } from "../types";
import type { ForgeState } from "./index";
import { addMessages, onScreen, startBusy } from "./current";
import { errOf, reducedMotion } from "./util";
import { inSentence, loadText } from "../format";

export interface SimState {
  component: string | null;
  fixtures: number[];
  /** faces on sliding supports: held against moving in or out, free to slide (a bore becomes a pin) */
  sliders: number[];
  load: FeaLoad;
  quality: "coarse" | "normal" | "fine";
  pick: null | "fixture" | "slider" | "load";
  running: boolean;
  /** the set-up (`setupKey`) the running solve was started with */
  runFor: string | null;
  /** the set-up was changed during a solve, so that solve's result is not shown */
  changed: boolean;
  result: FeaResult | null;
  resultHash: string | null;
  error: string | null;
  setupText: string | null;
  opt: null | { running: boolean; result: OptimizeResult | null; error: string | null;
                /** live search progress: what is being sized, and each FEA run as it finishes */
                start: OptimizeStart | null; runs: OptimizeEval[];
                /** once the result is settled: the version it was saved as, or null when it was not saved */
                saved?: number | null };
  /** self-weight as a body force, in multiples of g (0 = off); acts along −Z */
  gravity: number;
  conv: null | { running: boolean; rows: ConvergenceRow[]; result: ConvergenceResult | null; error: string | null; hash: string };
  field: "stress" | "displacement";
  deform: number; // × the auto exaggeration
  show: boolean;
  /** more loads on the same faces, each analysed on its own (a load-case envelope) */
  extraCases: FeaExtraCase[];
  /** which load case the viewport shows: an index, the envelope, or (null) the governing case */
  caseView: number | "envelope" | null;
  /** static stress analysis, or natural frequencies */
  kind: "static" | "modal";
  /** A strength question asked in the chat, from the moment its solves start: the coarse mesh's first estimate while the
   *  fine check runs, then the written answer (the text the conversation gets). It is words for the user, shown where they
   *  are (`AskCard`): it is never `result`, so nothing is drawn, stored, exported or graded from it. */
  ask: null | { projectId: string; hash: string; loadN: number; startedAt: number;
                estimate: null | { text: string; sf: number; dofs: number; seconds: number };
                /** the fine check's expected time in all, in seconds, from `runs` fine checks timed on the server */
                expected: null | { fineS: number; runs: number };
                /** the fine check did not finish (why), and the normal mesh is being solved to answer from instead */
                fallback?: string;
                answer: string | null; ok: boolean;
                /** the answer was put away on the Strength tab (the question still owns the result's announcement) */
                hidden?: boolean;
                /** the first estimate and the answer give different verdicts: said in the answer too */
                disagree: string | null };
  modal: { running: boolean; result: ModalResult | null; error: string | null; hash: string | null;
           /** as above, for `supportKey` */ runFor: string | null; changed: boolean;
           /** index into result.modes */ selected: number; animate: boolean };
}
export const SIM0: SimState = {
  component: null, fixtures: [], sliders: [], load: { faces: [], force_n: 50, direction: [0, 0, -1] }, quality: "normal",
  pick: null, running: false, runFor: null, changed: false, result: null, resultHash: null, error: null, setupText: null, opt: null, gravity: 0, conv: null,
  field: "stress", deform: 1, show: true, extraCases: [], caseView: null, kind: "static", ask: null,
  modal: { running: false, result: null, error: null, hash: null, runFor: null, changed: false, selected: 0, animate: !reducedMotion() },
};

/** Everything natural frequencies depend on besides the design. */
const supportKey = (s: SimState) => JSON.stringify([s.component, s.fixtures, s.sliders, s.quality]);
/** Everything a stress result depends on besides the design. */
const setupKey = (s: SimState) => JSON.stringify([supportKey(s), s.load, s.gravity, s.extraCases]);
/** A solve and its result are for one set-up. Once `s` differs from what `was` there, a running solve is no
 *  longer waited for and an old result goes (the mesh setting, for one, is shared by both kinds of analysis). */
export function settle(s: SimState, was: SimState): SimState {
  if (s.result && s.result === was.result && setupKey(s) !== setupKey(was)) s = { ...s, result: null, conv: null };
  if (s.modal.result && s.modal.result === was.modal.result && supportKey(s) !== supportKey(was)) s = { ...s, modal: { ...s.modal, result: null } };
  // a question's estimate and answer are for the set-up it was asked with (a caller that changes both hands in a new `ask`)
  if (s.ask && s.ask === was.ask && setupKey(s) !== setupKey(was)) s = { ...s, ask: null };
  if (s.running && s.runFor !== setupKey(s)) s = { ...s, running: false, runFor: null, changed: true };
  if (s.modal.running && s.modal.runFor !== supportKey(s)) s = { ...s, modal: { ...s.modal, running: false, runFor: null, changed: true } };
  return s;
}
// the newest run of each kind: an older one's answer is not for this panel any more
let solveRun = 0, modalRun = 0, convRun = 0, sizeRun = 0, askRun = 0;
// a chat question that was stopped (`cancelAsk`): its requests are dropped and nothing more is said for it
let askEpoch = 0;
/** Moves on with every `cancelAsk`: a question sent before one must not start its check after it (the server may still be reading the sentence). */
export const asksDropped = () => askEpoch;
let askAbort: AbortController | null = null, solveAbort: AbortController | null = null;

const DIR_NAME: Record<string, string> = { normal: "into face", "0,0,-1": "−Z", "0,0,1": "+Z", "1,0,0": "+X", "-1,0,0": "−X", "0,1,0": "+Y", "0,-1,0": "−Y" };
/** "50 N −Z": how a load case is named in requests, tables and the legend. */
export const caseName = (force_n: number, direction: LoadDir) =>
  `${force_n} N ${DIR_NAME[direction === "normal" ? "normal" : direction.join(",")] ?? "custom"}`;

/** The load cases an analysis will run: the main load, then each extra one on the same faces. */
export function simCases(sim: SimState): { name: string; load: FeaLoad }[] {
  const extra = sim.extraCases.filter((c) => c.force_n !== 0);
  if (!extra.length || !sim.load.faces.length || !sim.load.force_n) return [];
  const out: { name: string; load: FeaLoad }[] = [];
  for (const c of [sim.load, ...extra]) {
    let name = caseName(c.force_n, c.direction);
    for (let k = 2; out.some((o) => o.name === name); k++) name = `${caseName(c.force_n, c.direction)} (${k})`;
    out.push({ name, load: { faces: sim.load.faces, force_n: c.force_n, direction: c.direction } });
  }
  return out;
}

export function feaBody(spec: Spec, sim: SimState) {
  const loads = sim.load.faces.length && sim.load.force_n ? [sim.load] : [];
  const gravity = sim.gravity > 0 ? { g: sim.gravity, direction: [0, 0, -1] as [number, number, number] } : undefined;
  const cases = simCases(sim);
  return { spec, component: sim.component ?? undefined, fixtures: sim.fixtures, sliders: sim.sliders.length ? sim.sliders : undefined,
           loads, quality: sim.quality, gravity,
           // self-weight, when on, acts in every case
           cases: cases.length ? cases.map((c) => ({ name: c.name, loads: [c.load], gravity })) : undefined };
}

/** What the viewport, the legend and the headline tiles show for a static result: one load
 *  case (the governing one unless another is picked) or the envelope of all of them. */
export interface FeaView {
  label: string | null; envelope: boolean;
  von_mises: string; displacement: string | null; displacement_magnitude: string | null; deform_scale: number;
  sf_p99: number; sf_peak: number; p99: number; peak: number; max_disp: number;
  results: FeaResult["results"] | null;
  /** the shown case's own notes, then the sentence on how the cases stand together */
  notes: string[];
  /** how many times the load the stress first reaches the strength, by the lowest of the backend's three measures,
   *  for what is shown: the case's own (`of`, a case name, when the envelope shows the lowest of the cases) */
  load: { factor: number; basis: "smooth" | "section" | "p99"; is: string; of: string | null } | null;
}
/** The load case the verdict rests on: the one with the lowest factor by the backend's own rule (`verdict`), which can
 *  be another case than the one with the lowest 99th-percentile factor. When the envelope decides (`verdict.case` is
 *  null) it is the lowest single case, which is what is shown first; the envelope's row is then marked instead. */
export function governingCase(r: FeaResult): number {
  const own = (r.cases ?? []).map((c) => c.verdict?.safety_factor ?? c.results.safety_factor_p99);
  return own.length ? own.indexOf(Math.min(...own)) : 0;
}

export function feaView(sim: SimState): FeaView | null {
  const r = sim.result;
  if (!r) return null;
  const load = (x: FeaResult["verdict"] | undefined, of: string | null = null) =>
    x ? { factor: x.load_factor, basis: x.load_basis, is: x.load_is, of } : null;
  const of = (label: string | null, x: { results: FeaResult["results"]; von_mises: string; displacement: string; deform_scale: number },
              verdict: FeaResult["verdict"] | undefined): FeaView => ({
    label, envelope: false, von_mises: x.von_mises, displacement: x.displacement, displacement_magnitude: null, deform_scale: x.deform_scale,
    sf_p99: x.results.safety_factor_p99, sf_peak: x.results.safety_factor, p99: x.results.p99_von_mises_mpa,
    peak: x.results.max_von_mises_mpa, max_disp: x.results.max_displacement_mm, results: x.results, load: load(verdict), notes: r.notes });
  if (r.cases && r.envelope) {
    if (sim.caseView === "envelope") {
      const e = r.envelope;
      return { label: "Envelope", envelope: true, von_mises: e.von_mises, displacement: null, displacement_magnitude: e.displacement_magnitude,
               deform_scale: 0, sf_p99: e.safety_factor_p99, sf_peak: e.safety_factor, p99: e.p99_von_mises_mpa, peak: e.max_von_mises_mpa,
               max_disp: e.max_displacement_mm, results: null, notes: r.notes.slice(-1),
               // the lowest of the cases' own factors, with the case it comes from
               load: r.cases.reduce<FeaView["load"]>((lo, c) => (c.verdict && (!lo || c.verdict.load_factor < lo.factor) ? load(c.verdict, c.name) : lo), null) };
    }
    const c = r.cases[typeof sim.caseView === "number" ? sim.caseView : governingCase(r)] ?? r.cases[governingCase(r)];
    return { ...of(c.name, c, c.verdict), notes: [...c.notes, ...r.notes.slice(-1)] };
  }
  return of(null, { results: r.results, von_mises: r.surface.von_mises, displacement: r.surface.displacement, deform_scale: r.deform_scale }, r.verdict);
}

export interface SimSlice {
  sim: SimState;
  setSim: (p: Partial<SimState>) => void;
  toggleSimFace: (component: string, faceId: number) => void;
  autoSim: () => Promise<void>;
  optimizeFromChat: (projectId: string, loadN: number, targetSf: number, maxDeflection?: number) => Promise<void>;
  /** solves the current set-up; the answer is also returned, for a caller whose question was about that set-up.
   *  A run that is not the chat question's own (`asked`) ends that question's card: the result, and its
   *  announcement, are then this run's. */
  runSim: (opts?: { asked?: boolean }) => Promise<{ result: FeaResult | null; error: string | null }>;
  /** the current analysis on coarse, normal and fine meshes, to show the mesh is fine enough */
  runConvergence: () => Promise<void>;
  /** natural frequencies and mode shapes with the current fixed faces (none: free in space) */
  runModal: () => Promise<void>;
  simulateFromChat: (projectId: string, loadN: number) => Promise<void>;
  /** Stops a chat strength question that has no answer yet (the guided demo's, when the demo is left): its requests
   *  are dropped, the panel stops waiting and no answer is written. The estimate's job stops on the server; a fine
   *  solve already in a worker there runs to its own end, unread. */
  cancelAsk: () => void;
}

export const createSimSlice: StateCreator<ForgeState, [], [], SimSlice> = (set, get) => {
  /** Put an engineering answer in the conversation of the project it was asked in. */
  const say = async (projectId: string, text: string) => {
    try { addMessages(set, get, (await api.note(projectId, text)).project); } catch { /* it is still in the Strength tab */ }
  };
  return {
  sim: SIM0,
  // a set-up change that invalidates the result (result: null) also invalidates a convergence study
  setSim: (p) => set({ sim: settle({ ...get().sim, ...("result" in p && p.result === null ? { conv: null } : {}), ...p }, get().sim) }),
  toggleSimFace: (component, faceId) => {
    const sim = get().sim;
    if (!sim.pick) return;
    const comp = sim.component ?? get().build?.components[0]?.name ?? null;
    if (component !== comp) return; // analyses run on one component at a time
    const flip = (arr: number[]) => (arr.includes(faceId) ? arr.filter((f) => f !== faceId) : [...arr, faceId]);
    const drop = (arr: number[]) => arr.filter((f) => f !== faceId);
    // a face is fixed, sliding or loaded: picking it for one role takes it out of the others
    const fixtures = sim.pick === "fixture" ? flip(sim.fixtures) : drop(sim.fixtures);
    const sliders = sim.pick === "slider" ? flip(sim.sliders) : drop(sim.sliders);
    const faces = sim.pick === "load" ? flip(sim.load.faces) : drop(sim.load.faces);
    const supportsChanged = fixtures.length !== sim.fixtures.length || sliders.length !== sim.sliders.length;
    get().setSim({ component: comp, fixtures, sliders, load: { ...sim.load, faces }, result: null, setupText: null,
                   modal: supportsChanged ? { ...sim.modal, result: null, error: null } : sim.modal });
  },
  autoSim: async () => {
    // Physically sensible preset from the backend (e.g. a bracket bolted to a wall through its
    // upright holes with the load on the shelf; a bearing housing loaded through its pocket).
    const b = get().build;
    if (!b) return;
    try {
      const g = await api.feaSuggest(b.spec);
      if (get().build?.spec_hash !== b.spec_hash) return;  // face numbers of another design
      get().setSim({ component: g.component, fixtures: g.fixtures, sliders: [],
                     load: { faces: g.load_faces, force_n: get().sim.load.force_n || 50, direction: g.direction },
                     setupText: g.description, pick: null, result: null, error: null,
                     modal: { ...get().sim.modal, result: null, error: null } });
    } catch (e) {
      if (get().build?.spec_hash === b.spec_hash) set({ sim: { ...get().sim, error: errOf(e).message } });
    }
  },
  optimizeFromChat: async (projectId, loadN, targetSf, maxDeflection) => {
    const b = get().build;
    if (!b || !onScreen(get, projectId)) {
      await say(projectId, "Sizing didn't start: another design was opened first.");
      return;
    }
    const mine = ++sizeRun;
    const busy = startBusy(set, { kind: "build", label: "Sizing with repeated FEA" });
    set({ rightTab: "simulate", gen: { ...get().gen, open: false }, sim: { ...get().sim, kind: "static", result: null, load: { ...get().sim.load, force_n: loadN },      // the panel shows the load it sizes for
                                         opt: { running: true, result: null, error: null, start: null, runs: [] } } });
    let text: string;
    let n = 0;
    const live = (p: Partial<NonNullable<SimState["opt"]>>) => {
      const o = get().sim.opt;
      if (o && mine === sizeRun) set({ sim: { ...get().sim, opt: { ...o, ...p } } });
    };
    try {
      const r = await api.optimizeStream({ spec: b.spec, load_n: loadN, target_sf: targetSf,
                                           max_deflection_mm: maxDeflection || undefined }, (e) => {
        if (e.type === "start") live({ start: e });
        else if (e.type === "eval" && e.valid) {
          live({ runs: [...(get().sim.opt?.runs ?? []), e] });
          busy.label({ kind: "build", label: `Sizing with repeated FEA · run ${++n}` });
        }
      });
      live({ running: false, result: r, error: null });
      busy.done();
      const msg = `Sized for ${loadN.toFixed(0)} N at safety factor ≥ ${targetSf}${maxDeflection ? ` and ≤ ${maxDeflection} mm deflection` : ""}: ` +
        `${inSentence(r.label)} ${r.from} → ${r.to} ${r.unit}`;
      // the size was found for the design it started from: it is saved only while that one is still open
      const still = onScreen(get, projectId) && get().build?.spec_hash === b.spec_hash;
      const committed = still && await get().commitSpec(r.spec, msg);
      live({ saved: committed || null });   // the number the write answered with, not whatever is the head by now
      const rows = r.evaluations.filter((e) => e.valid).map((e) =>
        `  ${String(e.value).padEnd(6)} ${e.unit_hint ?? r.unit}  SF ${e.sf!.toFixed(2).padStart(6)}  ${e.mass_g!.toFixed(1).padStart(7)} g${e.quality === "fine" ? (e.sf! >= targetSf ? "  (confirmed on the fine mesh)" : "  (too low on the fine mesh)") : e.quality === "normal" ? "  (checked on the normal mesh)" : ""}`);
      text = `${r.label} ${r.from} → ${r.to} ${r.unit}: mass ${r.mass_change_pct >= 0 ? "+" : ""}${r.mass_change_pct.toFixed(1)} % ` +
        `(${r.start.mass_g!.toFixed(1)} → ${r.final.mass_g!.toFixed(1)} g), safety factor ${r.final.sf!.toFixed(2)} ≥ ${targetSf} under ` +
        `${loadN.toFixed(0)} N (≈ ${(loadN / 9.81).toFixed(1)} kg), max deflection ${r.final.max_disp_mm!.toPrecision(3)} mm` +
        `${maxDeflection ? ` (limit ${maxDeflection} mm)` : ""}. ${r.note} Under more load, ${r.final.load_is} at ≈ ` +
        `${loadText(loadN * r.final.load_factor!)}. ${r.setup}` +
        (!maxDeflection && r.final.max_disp_mm! > 0.05 * r.size_mm
          ? `\n\nHeads-up: it deflects ${r.final.max_disp_mm!.toPrecision(2)} mm (${(100 * r.final.max_disp_mm! / r.size_mm).toFixed(0)} % of its size) — strong enough, ` +
            `but likely too flexible. Ask again with a deflection limit, e.g. "…and deflect less than 1 mm".`
          : "") +
        `\n\n${r.evaluations.length} finite-element runs:\n${rows.join("\n")}` +
        (committed ? "" : still ? "\n\n(The new size couldn't be saved as a version.)"
          : "\n\n(Not saved as a version: the design was changed or closed while this ran.)");
      if (committed && onScreen(get, projectId)) {
        set({ sim: { ...get().sim, fixtures: [], sliders: [], load: { ...get().sim.load, faces: [], force_n: loadN } } });
        await get().autoSim();
        set({ rightTab: "simulate", gen: { ...get().gen, open: false } });
        await get().runSim();
      }
    } catch (e) {
      live({ running: false, result: null, error: errOf(e).message });
      busy.done();
      text = `Sizing didn't finish: ${errOf(e).message}`;
    }
    await say(projectId, text);
  },
  simulateFromChat: async (projectId, loadN) => {
    const b = get().build;
    if (!b || !onScreen(get, projectId)) {
      await say(projectId, "The analysis didn't run: another design was opened first.");
      return;
    }
    const mine = ++askRun;
    const head = get().project?.head_version_id;
    const current = () => mine === askRun && onScreen(get, projectId) &&
      get().project?.head_version_id === head && get().build?.spec_hash === b.spec_hash;
    const before = solveRun;
    const sim = get().sim;
    // keep supports the user already picked for this design; otherwise use the suggestion
    const keep = sim.fixtures.length > 0 && sim.load.faces.length > 0;
    get().setSim({ load: { ...sim.load, force_n: loadN }, result: null });
    if (!keep) await get().autoSim();
    if (!current() || solveRun !== before) return;
    // The answer comes from the fine mesh (shown and stored in the Strength tab). A coarse-mesh solve runs
    // alongside: it is the first estimate (`sim.ask`), words for the user while the fine check runs and never
    // a result, and it says how much the answer depends on the mesh (on the default bracket the coarse mesh
    // reads the safety factor about 5 % higher than the fine one). The normal mesh is solved only when the
    // fine one does not finish, as the answer to fall back on.
    get().setSim({ kind: "static", quality: "fine", load: { ...get().sim.load, force_n: loadN } });
    set({ rightTab: "simulate", gen: { ...get().gen, open: false } });
    const used = get().sim;
    const abort = askAbort = new AbortController();   // “Stop” in the guided demo ends this question's requests
    const asked: NonNullable<SimState["ask"]> = { projectId, hash: b.spec_hash, loadN, startedAt: Date.now(), estimate: null, expected: null,
                                                  answer: null, ok: false, disagree: null };
    set({ sim: { ...get().sim, ask: asked } });
    // this question's card, while it is still the one on the panel (`settle` drops it when the set-up changes)
    const card = () => { const a = get().sim.ask; return a && current() && a.startedAt === asked.startedAt ? a : null; };
    let first: FeaEstimate | null = null;
    const coarseRun = api.feaEstimate(feaBody(b.spec, used), abort.signal).then(({ data: e, expected }) => {
      first = e;
      const a = card();
      if (a && a.answer === null) {   // an estimate that comes after the answer is not shown
        set({ sim: { ...get().sim, ask: { ...a, expected: expected && { fineS: expected.fine_s, runs: expected.runs },
          estimate: { text: e.verdict.text, sf: e.verdict.safety_factor, dofs: e.mesh.dofs, seconds: e.timing_ms.total / 1000 } } } });
      }
    }).catch(() => undefined);
    const fine = get().runSim({ asked: true });
    const solve = solveRun;
    const active = () => solve === solveRun && !get().sim.running && card() && setupKey(get().sim) === setupKey(used);
    const run = await fine;
    if (!active()) return;
    let normal: FeaResult | null = null;
    let fellBack = "";
    if (!run.result) {  // the fine mesh didn't finish or was refused: answer from the normal one, and say so
      const a = card();
      if (a) set({ sim: { ...get().sim, ask: { ...a, fallback: run.error || "unknown error" } } });
      await coarseRun;  // one job of this question at a time from here on
      if (!active()) return;
      normal = await api.fea(feaBody(b.spec, { ...used, quality: "normal" }), abort.signal).catch(() => null);
    }
    if (!active()) return;
    if (!run.result && normal) {
      fellBack = run.error || "unknown error";
      const a = card();
      if (!a) return;
      get().setSim({ quality: "normal", result: normal, resultHash: b.spec_hash, show: true, error: null, caseView: null, ask: { ...a } });
    }
    const answer = run.result ?? normal;
    let text: string;
    let disagree: string | null = null;
    if (answer) {
      const r = answer.results;
      const sf = r.safety_factor_p99;
      const v = answer.verdict;
      const verdict = v.text[0].toUpperCase() + v.text.slice(1);
      const cap = loadN * v.load_factor;
      const est = first as FeaEstimate | null;
      const csf = est?.results.safety_factor_p99;   // the same figure of the coarse mesh
      const mesh = fellBack
        ? ` This is the normal mesh: the fine-mesh check didn't finish (${fellBack}).`
        : csf ? ` From the fine mesh; the coarse mesh gives ${csf.toFixed(2)}` +
                (Math.abs(csf / sf - 1) < 0.005 ? ", the same to within 0.5 %." :
                 ` (${Math.abs(100 * (csf / sf - 1)).toFixed(0)} % ${csf > sf ? "higher" : "lower"}), so the mesh moves the answer by about that much.`)
        : " From the fine mesh.";
      text = `${verdict}: safety factor ${sf.toFixed(2)} against ${answer.material.name}'s ${answer.material.strength_kind} strength ` +
        `(${answer.material.strength_mpa} MPa) under ${loadN.toFixed(0)} N (≈ ${(loadN / 9.81).toFixed(1)} kg)${v.reason ? `, but ${v.reason}` : ""}.${mesh} ` +
        `99th-percentile von Mises ${r.p99_von_mises_mpa.toPrecision(3)} MPa, peak ${r.max_von_mises_mpa.toPrecision(3)} MPa, ` +
        `max deflection ${r.max_displacement_mm.toPrecision(3)} mm. The analysis is linear, so ${v.load_is} at ≈ ` +
        `${loadText(cap)} with ${keep ? "your" : "the suggested"} supports` +
        `${!keep && used.setupText ? ` (${used.setupText.replace(/\.$/, "").toLowerCase()})` : ""}` +
        `${answer.notes.some((n) => n.startsWith("FDM")) ? " — less if the load pulls the printed layers apart" : ""}. ` +
        `Reactions balance the load to ${r.equilibrium_error.toExponential(0)}.`;
      if (est && est.verdict.text !== v.text) {
        disagree = `The first estimate on the coarse mesh said “${est.verdict.text}” (safety factor ${est.verdict.safety_factor.toFixed(2)}); ` +
          `the ${fellBack ? "normal" : "fine"} mesh says “${v.text}” (${v.safety_factor.toFixed(2)}), and that is the answer.`;
        text += ` ${disagree}`;
      }
    } else {
      text = `The analysis didn't run: ${run.error || "unknown error"}`;
    }
    const a = card();
    if (!a || solve !== solveRun) return;
    set({ sim: { ...get().sim, ask: { ...a, answer: text, ok: !!answer, disagree } } });
    await say(projectId, text);
  },
  /** End the question: its requests are dropped, and nothing is said or shown for it (askRun and solveRun have moved on). */
  cancelAsk: () => {
    const s = get().sim;
    askEpoch++; askRun++;
    if (!s.ask || s.ask.answer !== null) return;
    solveRun++;
    askAbort?.abort(); solveAbort?.abort();
    set({ sim: { ...s, ask: null, running: false, runFor: null } });
  },
  runSim: async (opts) => {
    const { build, sim, project } = get();
    if (!build) return { result: null, error: null };
    const mine = ++solveRun;
    const abort = solveAbort = new AbortController();
    const current = () => mine === solveRun && get().sim.running;  // still this set-up (`settle`) and this design
    set({ sim: { ...sim, running: true, runFor: setupKey(sim), changed: false, error: null, pick: null,
                 ask: opts?.asked === true ? sim.ask : null } });
    try {
      const result = await api.fea({ ...feaBody(build.spec, sim),
                                     project_id: project?.id, version_id: project?.head_version_id ?? undefined,
                                     description: sim.setupText ? sim.setupText + (sim.gravity ? ` Plus self-weight at ${sim.gravity} g.` : "") : undefined },
                                   abort.signal);
      if (current()) set({ sim: { ...get().sim, running: false, result, resultHash: build.spec_hash, show: true, caseView: null } });
      return { result, error: null };
    } catch (e) {
      const error = errOf(e).message;
      if (current()) set({ sim: { ...get().sim, running: false, error } });
      return { result: null, error };
    }
  },

  runModal: async () => {
    const { build, sim } = get();
    if (!build) return;
    const hash = build.spec_hash;
    const mine = ++modalRun;
    const current = () => mine === modalRun && get().sim.modal.running;
    set({ sim: { ...sim, pick: null, modal: { ...sim.modal, running: true, runFor: supportKey(sim), changed: false, error: null, hash,
                                                 result: sim.modal.hash === hash ? sim.modal.result : null } } });
    try {
      const result = await api.feaModal({ spec: build.spec, component: sim.component ?? undefined, fixtures: sim.fixtures,
                                          sliders: sim.sliders.length ? sim.sliders : undefined,
                                          quality: sim.quality, modes: 6 });
      if (current()) set({ sim: { ...get().sim, show: true, modal: { ...get().sim.modal, running: false, result, hash, selected: 0 } } });
    } catch (e) {
      if (current()) set({ sim: { ...get().sim, modal: { ...get().sim.modal, running: false, result: null, error: errOf(e).message } } });
    }
  },

  runConvergence: async () => {
    const { build, sim } = get();
    if (!build) return;
    const hash = build.spec_hash;
    const mine = ++convRun;
    const upd = (p: Partial<NonNullable<SimState["conv"]>>) => {
      const c = get().sim.conv;
      if (c && c.hash === hash && mine === convRun) set({ sim: { ...get().sim, conv: { ...c, ...p } } });
    };
    set({ sim: { ...sim, conv: { running: true, rows: [], result: null, error: null, hash } } });
    try {
      const result = await api.feaConvergence(feaBody(build.spec, sim),
        (row) => upd({ rows: [...(get().sim.conv?.rows ?? []), row] }));
      upd({ running: false, result });
    } catch (e) {
      upd({ running: false, error: errOf(e).message });
    }
  },
};
};
