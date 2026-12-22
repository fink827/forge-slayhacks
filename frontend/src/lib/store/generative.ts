// Generative design (topology optimisation) state and actions. Supports and loads are shared
// with the Strength tab (`sim.fixtures`, `sim.load`), so a set-up made there is reused here.
import type { StateCreator } from "zustand";
import { ApiError, api, baseHeaders } from "../api";
import type { GenDomain, GenIter, GenMesh, GenPhase, GenPrintDir, GenProblem, GenResolution, GenResult, LoadDir } from "../types";
import type { ForgeState } from "./index";
import { settle, type SimState } from "./sim";
import { errOf, lsGet, lsSet } from "./util";

export interface GenState {
  /** the Strength tab shows Generate instead of Analyse */
  open: boolean;
  /** target mass as a percentage of the original part's mass */
  targetPct: number;
  minMember: number; // mm
  resolution: GenResolution;
  domain: GenDomain;
  /** print direction for a support-free design, or null for no overhang rule */
  printDir: GenPrintDir | null;
  /** mirror plane (through the part's centre, normal along this axis), or null */
  symmetry: "x" | "y" | "z" | null;
  /** further load cases on the same loaded faces: the part must carry each of them on its own */
  extraCases: { force_n: number; direction: LoadDir }[];
  /** "Limit stress": the safety factor to aim for, or null when the limit is off */
  targetSf: number | null;
  running: boolean;
  phase: GenPhase | null;
  /** spec hash of the design this run or result belongs to */
  hash: string | null;
  problem: GenProblem | null;
  iters: GenIter[];
  /** the design as it forms: a small iso-surface every few iterations */
  shape: (GenMesh & { i: number }) | null;
  result: GenResult | null;
  error: string | null;
  /** what the viewport shows once a result exists */
  show: "generated" | "both" | "original";
  stress: boolean;
  exporting: string | null;
  exportNote: null | { ok: boolean; text: string };
  /** the supports, load and targets the current result was generated with (see `genKey`) */
  resultKey: string | null;
}
export const GEN0: GenState = {
  open: false, targetPct: 60, minMember: 2, resolution: "draft", domain: "part", printDir: null, symmetry: null, extraCases: [],
  targetSf: null,
  running: false, phase: null, hash: null, problem: null, iters: [], shape: null, result: null, error: null,
  show: "generated", stress: false, exporting: null, exportNote: null, resultKey: null,
};

/** Everything a result depends on besides the design itself: change any of it and the result is out of date. */
export const genKey = (sim: { fixtures: number[]; load: { faces: number[]; force_n: number; direction: unknown } },
                       gen: Pick<GenState, "targetPct" | "minMember" | "resolution" | "domain" | "printDir" | "symmetry" | "extraCases" | "targetSf">) =>
  JSON.stringify([[...sim.fixtures].sort(), [...sim.load.faces].sort(), sim.load.force_n, sim.load.direction,
                  gen.targetPct, gen.minMember, gen.resolution, gen.domain, gen.printDir, gen.symmetry, gen.extraCases, gen.targetSf]);

/** True while the viewport belongs to generative design (Strength tab, Generate mode). */
export const genActive = (s: { rightTab: string; gen: GenState }) => s.rightTab === "simulate" && s.gen.open;

/** The last result of a project, kept in the browser so a reload can show it again (judge-pass log #58):
 *  its id on the server, the design it belongs to, and the set-up it was generated with. */
type SavedGen = { job: string; hash: string; sim: Pick<SimState, "component" | "fixtures" | "load">;
                  gen: Pick<GenState, "targetPct" | "minMember" | "resolution" | "domain" | "printDir" | "symmetry" | "extraCases" | "targetSf"> };
const savedKey = (projectId: string) => `forge.gen.${projectId}`;

export interface GenSlice {
  gen: GenState;
  setGen: (p: Partial<GenState>) => void;
  runGenerative: () => Promise<void>;
  /** after a project is opened: its last result, if it belongs to the design now shown */
  restoreGenerative: () => Promise<void>;
  cancelGenerative: () => void;
  downloadGenerative: (fmt: "stl" | "3mf" | "step") => Promise<void>;
}

let abort: AbortController | null = null;

export const createGenSlice: StateCreator<ForgeState, [], [], GenSlice> = (set, get) => ({
  gen: GEN0,
  setGen: (p) => set({ gen: { ...get().gen, ...p } }),

  runGenerative: async () => {
    const { build, sim, gen } = get();
    if (!build || gen.running) return;
    const hash = build.spec_hash;
    const upd = (p: Partial<GenState>) => {
      if (get().gen.hash === hash) set({ gen: { ...get().gen, ...p } });
    };
    const key = genKey(sim, gen);
    const pid = get().project?.id;  // the result is remembered for the project it was started in
    abort = new AbortController();
    const mine = abort;
    set({ sim: { ...sim, pick: null },
          gen: { ...gen, running: true, phase: "voxelise", hash, problem: null, iters: [], shape: null, result: null,
                 error: null, stress: false, exportNote: null } });
    try {
      const loads = sim.load.faces.length && sim.load.force_n ? [sim.load] : [];
      const result = await api.generativeStream({
        spec: build.spec, component: sim.component ?? undefined, fixtures: sim.fixtures, loads,
        target_fraction: gen.targetPct / 100, min_member_mm: gen.minMember, resolution: gen.resolution, domain: gen.domain,
        overhang: gen.printDir ?? undefined, symmetry: gen.symmetry ?? undefined, target_sf: gen.targetSf ?? undefined,
        extra_cases: gen.extraCases.filter((c) => c.force_n !== 0).length ? gen.extraCases.filter((c) => c.force_n !== 0) : undefined,
      }, (e) => {
        if (e.type === "phase") upd({ phase: e.phase });
        else if (e.type === "voxelise") upd({ problem: e });
        else if (e.type === "iter") upd({ iters: [...get().gen.iters, e] });
        else if (e.type === "shape") upd({ shape: e });
      }, mine.signal);
      upd({ running: false, phase: null, result, show: "generated", resultKey: key });
      if (pid) {
        const { targetPct, minMember, resolution, domain, printDir, symmetry, extraCases, targetSf } = gen;
        const saved: SavedGen = { job: result.job, hash, sim: { component: sim.component, fixtures: sim.fixtures, load: sim.load },
                                  gen: { targetPct, minMember, resolution, domain, printDir, symmetry, extraCases, targetSf } };
        lsSet(savedKey(pid), JSON.stringify(saved));
      }
    } catch (e) {
      // a cancelled run is not an error; anything else is shown
      const msg = mine.signal.aborted ? null : e instanceof ApiError || e instanceof Error ? errOf(e).message : String(e);
      upd({ running: false, phase: null, error: msg, shape: mine.signal.aborted ? null : get().gen.shape });
    } finally {
      if (abort === mine) abort = null;
    }
  },

  restoreGenerative: async () => {
    const { project, build, gen } = get();
    if (!project || !build || gen.running) return;
    let saved: SavedGen | null = null;
    try { saved = JSON.parse(lsGet(savedKey(project.id)) || "null"); } catch { /* not ours */ }
    if (!saved || saved.hash !== build.spec_hash || (gen.result?.job === saved.job && gen.hash === saved.hash)) return;
    try {
      const result = await api.generativeResult(saved.job);
      const now = get();
      if (now.project?.id !== project.id || now.build?.spec_hash !== saved.hash || now.gen.running) return;
      const sim = settle({ ...now.sim, ...saved.sim }, now.sim);
      const g: GenState = { ...now.gen, ...saved.gen, hash: saved.hash, result, iters: result.optimisation.history,
                            problem: result.problem, shape: null, error: null, phase: null, show: "generated",
                            stress: false, exporting: null, exportNote: null, resultKey: null };
      set({ sim, gen: { ...g, resultKey: genKey(sim, g) } });
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) lsSet(savedKey(project.id), null);  // gone from the server
    }
  },

  cancelGenerative: () => {
    abort?.abort();
  },

  downloadGenerative: async (fmt) => {
    const r = get().gen.result;
    if (!r) return;
    const upd = (p: Partial<GenState>) => set({ gen: { ...get().gen, ...p } });
    upd({ exporting: fmt, exportNote: null });
    try {
      const res = await fetch(api.generativeExportUrl(r.job, fmt), { headers: baseHeaders() });
      if (!res.ok) {
        let b: { error?: string; detail?: string } = {};
        try { b = await res.json(); } catch { /* not json */ }
        throw new Error(b.error || b.detail || `Export failed (${res.status})`);
      }
      let rep: { triangles?: number; watertight?: boolean; ok?: boolean; faces?: number; flat_faces?: number;
        reimported_solids?: number; all_valid?: boolean; closed?: boolean; volume_error_pct?: number;
        deviation_max_mm?: number; deviation_back_max_mm?: number; deviation_mean_mm?: number } = {};
      try { rep = JSON.parse(res.headers.get("X-Forge-Verification") || "{}"); } catch { /* header missing */ }
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || `generative.${fmt}`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      const size = `${name} · ${(blob.size / 1e6).toFixed(2)} MB · re-read after writing: `;
      // STEP: a faceted solid made from the mesh; the server measured how far it is from the mesh
      const far = Math.max(rep.deviation_max_mm ?? NaN, rep.deviation_back_max_mm ?? NaN);
      const text = fmt === "step"
        ? size + `${rep.reimported_solids ?? "?"} solid, ${rep.all_valid && rep.closed ? "valid and closed" : "NOT valid"}, ` +
          `${rep.faces?.toLocaleString() ?? "?"} planar faces (${rep.flat_faces ?? 0} of them whole flat faces), volume ` +
          `${rep.volume_error_pct?.toFixed(2) ?? "?"} % from the mesh, at most ${Number.isFinite(far) ? far.toFixed(3) : "?"} mm ` +
          `from it (mean ${rep.deviation_mean_mm?.toFixed(3) ?? "?"} mm). Faceted solid: planar faces approximating the ` +
          `generated surface, not smooth NURBS.`
        : size + `${rep.triangles?.toLocaleString() ?? "?"} triangles, ` +
          `${rep.watertight ? "watertight" : "NOT watertight"}. Triangle mesh, not B-rep.`;
      upd({ exporting: null, exportNote: { ok: !!rep.ok, text } });
    } catch (e) {
      upd({ exporting: null, exportNote: { ok: false, text: errOf(e).message } });
    }
  },
});
